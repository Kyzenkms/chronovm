"""ChronoVM: persistent deterministic schedule debugger with CAS, POR, and conflict tracing."""

import argparse, hashlib, json, sqlite3, sys
from collections import deque
from pathlib import Path

MIN_I64, MAX_I64, MASK64 = -(1 << 63), (1 << 63) - 1, (1 << 64) - 1
I64, MEM, REG = (MIN_I64, MAX_I64), (0, 15), (0, 3)
LOCAL_OPS = ("set", "add", "jnz", "halt")
DEMO_INC = [["load", 0, 0], ["add", 0, 1], ["store", 0, 0], ["halt"]]


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _req_int(v, lo, hi, label):
    if not _is_int(v) or (lo is not None and v < lo) or (hi is not None and v > hi):
        raise ValueError(f"invalid {label}: {v!r}")
    return v


def _init_state(n, mem):
    return {"pc": [0] * n, "regs": [[0] * 4 for _ in range(n)], "mem": list(mem), "halted": [False] * n}


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _digest(obj):
    return hashlib.sha256(_canon(obj).encode("utf-8")).hexdigest()


def _validate_program(program):
    if not isinstance(program, list) or not (1 <= len(program) <= 4):
        raise ValueError("program must contain 1 to 4 threads")
    cleaned = []
    for code in program:
        if not isinstance(code, list) or not (1 <= len(code) <= 64):
            raise ValueError("each thread must contain 1 to 64 instructions")
        specs = {"halt": (), "set": (REG, I64), "add": (REG, I64), "load": (REG, MEM),
                 "store": (REG, MEM), "jnz": (REG, (0, len(code) - 1)), "cas": (REG, REG, MEM)}
        thread = []
        for ins in code:
            if not isinstance(ins, list) or not ins or not isinstance(ins[0], str) or ins[0] not in specs:
                raise ValueError(f"invalid instruction: {ins!r}")
            op, bounds = ins[0], specs[ins[0]]
            if len(ins) - 1 != len(bounds):
                raise ValueError(f"invalid arity for {op}: {ins!r}")
            thread.append([op] + [_req_int(x, lo, hi, op) for x, (lo, hi) in zip(ins[1:], bounds)])
        if thread[-1] != ["halt"]:
            raise ValueError("each thread must end in halt")
        cleaned.append(thread)
    return cleaned


def _validate_memory(memory):
    if not isinstance(memory, list) or len(memory) != 16:
        raise ValueError("memory must be a list of exactly 16 integers")
    return [_req_int(v, MIN_I64, MAX_I64, "memory") for v in memory]


def _apply_step(program, st, tid):
    _req_int(tid, 0, len(program) - 1, "thread id")
    if st["halted"][tid]:
        raise ValueError(f"thread {tid} is halted")
    code, pc = program[tid], st["pc"][tid]
    if not _is_int(pc) or not (0 <= pc < len(code)):
        raise ValueError(f"pc out of range: {pc!r}")
    nxt = {"pc": st["pc"][:], "regs": [r[:] for r in st["regs"]], "mem": st["mem"][:], "halted": st["halted"][:]}
    regs, mem, ins = nxt["regs"][tid], nxt["mem"], code[pc]
    op, nxt["pc"][tid] = ins[0], pc + 1
    if op == "set":
        regs[ins[1]] = ins[2]
    elif op == "load":
        regs[ins[1]] = mem[ins[2]]
    elif op == "store":
        mem[ins[2]] = regs[ins[1]]
    elif op == "cas":
        old = mem[ins[3]]
        mem[ins[3]], regs[ins[1]] = (regs[ins[2]] if old == regs[ins[1]] else old), old
    elif op == "add":
        regs[ins[1]] = ((regs[ins[1]] + ins[2] + (1 << 63)) & MASK64) - (1 << 63)
    elif op == "jnz" and regs[ins[1]] != 0:
        nxt["pc"][tid] = ins[2]
    elif op == "halt":
        nxt["halted"][tid] = True
    return nxt


def _open_conn(path):
    conn = sqlite3.connect(str(path), isolation_level=None)
    for pragma in ("foreign_keys = ON", "journal_mode = WAL", "synchronous = FULL"):
        try:
            conn.execute(f"PRAGMA {pragma}")
        except sqlite3.OperationalError:
            if pragma != "journal_mode = WAL":
                raise
    return conn


def _parse_meta(conn):
    rows = dict(conn.execute("SELECT key, value FROM meta").fetchall())
    if set(rows) != {"program", "memory", "expected", "root"}:
        raise ValueError("invalid database metadata")
    prog, mem = _validate_program(json.loads(rows["program"])), _validate_memory(json.loads(rows["memory"]))
    exp = _req_int(json.loads(rows["expected"]), MIN_I64, MAX_I64, "expected")
    if (rows["program"], rows["memory"], rows["expected"]) != (_canon(prog), _canon(mem), _canon(exp)):
        raise ValueError("non-canonical database metadata")
    return prog, mem, exp, rows["root"]


def _in_tx(conn, stmts):
    conn.execute("BEGIN IMMEDIATE")
    try:
        for sql, params in stmts:
            (conn.executemany if isinstance(params, list) else conn.execute)(sql, params)
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


class VM:
    """SQLite-backed deterministic execution tree for concurrent programs."""

    def __init__(self, path):
        self.path = Path(path)
        if not self.path.is_file():
            raise ValueError(f"database not found: {self.path}")
        self._conn, self._closed = _open_conn(self.path), False
        try:
            self._program, self._memory, self._expected, self.root = _parse_meta(self._conn)
        except Exception as exc:
            self.close()
            raise ValueError(f"invalid database: {exc}") from exc

    @classmethod
    def create(cls, path, program, memory, expected):
        prog, mem = _validate_program(program), _validate_memory(memory)
        exp, target = _req_int(expected, MIN_I64, MAX_I64, "expected"), Path(path)
        if target.exists() and (target.is_dir() or target.stat().st_size > 0):
            raise ValueError(f"refusing to overwrite existing path: {target}")
        init = _init_state(len(prog), mem)
        root = _digest([prog, exp, init])
        meta = [("program", _canon(prog)), ("memory", _canon(mem)), ("expected", _canon(exp)), ("root", root)]
        conn = _open_conn(target)
        try:
            _in_tx(conn, [("CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)", ()),
                ("CREATE TABLE nodes(id TEXT PRIMARY KEY,parent REFERENCES nodes(id),tid INT,state TEXT NOT NULL)", ()),
                ("INSERT INTO meta VALUES(?,?)", meta),
                ("INSERT INTO nodes VALUES(?,NULL,NULL,?)", (root, _canon(init)))])
        finally:
            conn.close()
        return cls(target)

    def close(self):
        if not self._closed:
            self._closed = True
            self._conn.close()

    def _row(self, cols, node):
        if self._closed or not isinstance(node, str):
            raise ValueError(f"invalid node or closed VM: {node!r}")
        row = self._conn.execute(f"SELECT {cols} FROM nodes WHERE id = ?", (node,)).fetchone()
        if row is None:
            raise ValueError(f"unknown node: {node!r}")
        return row

    def _save(self, rows):
        if rows:
            _in_tx(self._conn, [("INSERT OR IGNORE INTO nodes VALUES (?, ?, ?, ?)", rows)])

    def state(self, node):
        try:
            return json.loads(self._row("state", node)[0])
        except json.JSONDecodeError as exc:
            raise ValueError(f"corrupt state for node: {node!r}") from exc

    def parent(self, node):
        return self._row("parent", node)[0]

    def step(self, node, tid):
        nxt = _apply_step(self._program, self.state(node), tid)
        cid = _digest([node, tid, nxt])
        self._save([(cid, node, tid, _canon(nxt))])
        return cid

    def _lineage(self, node):
        """Verify metadata, parent chain, hashes, and replay every step from root."""
        if not isinstance(node, str) or self._closed:
            raise ValueError(f"invalid node or closed VM: {node!r}")
        prog, mem, exp, meta_root = _parse_meta(self._conn)
        init = _init_state(len(prog), mem)
        root = _digest([prog, exp, init])
        if meta_root != root or meta_root != self.root:
            raise ValueError("root metadata mismatch")
        chain, seen, cur = [], set(), node
        while cur is not None:
            if cur in seen:
                raise ValueError("parent cycle detected")
            seen.add(cur)
            row = self._row("parent, tid, state", cur)
            chain.append((cur, *row))
            cur = row[0]
        chain.reverse()
        if chain[0] != (root, None, None, _canon(init)):
            raise ValueError("corrupt root node")
        state, prev, entries = init, root, []
        for cid, par, tid, raw in chain[1:]:
            if par != prev or not _is_int(tid):
                raise ValueError("corrupt node link")
            nxt = _apply_step(prog, state, tid)
            if raw != _canon(nxt) or cid != _digest([par, tid, nxt]):
                raise ValueError("node hash or state mismatch")
            entries.append((cid, tid, state, nxt, prog[tid][state["pc"][tid]]))
            state, prev = nxt, cid
        return entries, exp, state

    def verify(self, node):
        """Return True iff full lineage from reconstructed root replays cleanly."""
        try:
            self._lineage(node)
            return True
        except (ValueError, sqlite3.Error, json.JSONDecodeError, TypeError):
            return False

    def trace(self, node):
        """Return verified step-by-step trace with deltas and cross-thread memory conflicts."""
        entries, exp, final = self._lineage(node)
        last_acc, steps = {}, []
        for idx, (cid, tid, prev, nxt, ins) in enumerate(entries):
            op, conflict = ins[0], None
            delta = {f"r{r}": [prev["regs"][tid][r], nxt["regs"][tid][r]]
                     for r in range(4) if prev["regs"][tid][r] != nxt["regs"][tid][r]}
            if op in ("load", "store", "cas"):
                addr, is_w = (ins[3] if op == "cas" else ins[2]), op != "load"
                if prev["mem"][addr] != nxt["mem"][addr] or is_w:
                    delta[f"mem[{addr}]"] = [prev["mem"][addr], nxt["mem"][addr]]
                if (pa := last_acc.get(addr)) and pa[0] != tid and (is_w or pa[1]):
                    conflict = {"addr": addr, "with_tid": pa[0],
                                "kind": "WW" if is_w and pa[1] else ("WR" if is_w else "RW")}
                last_acc[addr] = (tid, is_w)
            steps.append({"step": idx, "tid": tid, "pc": prev["pc"][tid], "ins": ins,
                          "node": cid, "delta": delta, "conflict": conflict})
        return {"node": node, "terminal": all(final["halted"]), "mem0": final["mem"][0], "expected": exp,
                "conflicts": sum(1 for s in steps if s["conflict"]), "steps": steps}

    def explore(self, node, max_depth=32, max_states=10000, *, por=False):
        """Deterministic BFS; optional sound local-step ample-set POR with cycle proviso."""
        _req_int(max_depth, 0, None, "max_depth")
        _req_int(max_states, 1, None, "max_states")
        start = self.state(node)
        seen, queue, pending, truncated = {_canon(start)}, deque([(node, start, 0)]), [], False
        while queue:
            cur_id, cur, depth = queue.popleft()
            if all(cur["halted"]):
                if cur["mem"][0] != self._expected:
                    self._save(pending)
                    return {"status": "fail", "node": cur_id, "visited": len(seen)}
                continue
            enabled = [t for t in range(len(self._program)) if not cur["halted"][t]]
            # Commutative local ops can fire alone iff the successor avoids closing a cycle.
            local = next((t for t in enabled if self._program[t][cur["pc"][t]][0] in LOCAL_OPS), None) if por else None
            picked = [(local, ls, lk)] if (local is not None and (lk := _canon(
                ls := _apply_step(self._program, cur, local))) not in seen) else []
            for tid, nxt, key in picked or [(t, s := _apply_step(self._program, cur, t), _canon(s)) for t in enabled]:
                if key in seen:
                    continue
                if depth >= max_depth or len(seen) >= max_states:
                    truncated = True
                    continue
                seen.add(key)
                cid = _digest([cur_id, tid, nxt])
                pending.append((cid, cur_id, tid, key))
                queue.append((cid, nxt, depth + 1))
        self._save(pending)
        return {"status": "unknown" if truncated else "safe", "node": None, "visited": len(seen)}


def _format_trace(info):
    rows = [f"{s['step']:>2}  T{s['tid']}@{s['pc']:<2}  {' '.join(map(str, s['ins'])):<14}  "
            + ", ".join(f"{k}:{v[0]}->{v[1]}" for k, v in s["delta"].items())
            + (f"  <-- {c['kind']} conflict mem[{c['addr']}] w/ T{c['with_tid']}" if (c := s["conflict"]) else "")
            for s in info["steps"]]
    verdict = ("PASS" if info["mem0"] == info["expected"] else "FAIL") if info["terminal"] else "INCOMPLETE"
    return "\n".join(rows + [f"RESULT: mem[0]={info['mem0']} (exp {info['expected']}) -> {verdict}"
                             f" [{info['conflicts']} conflicts]"])


def _run_demo(path):
    vm = VM.create(path, [DEMO_INC, DEMO_INC], [0] * 16, 2)
    try:
        good_p, bad_p, good, bad = [0, 0, 0, 0, 1, 1, 1, 1], [0, 1, 0, 1, 0, 1, 0, 1], vm.root, vm.root
        for g, b in zip(good_p, bad_p):
            good, bad = vm.step(good, g), vm.step(bad, b)
        found, por_found = vm.explore(vm.root), vm.explore(vm.root, por=True)
        return {"root": vm.root, "failing_node": bad, "successful_node": good,
                "verified": {"failing": vm.verify(bad), "successful": vm.verify(good)},
                "paths": {"failing": bad_p, "successful": good_p,
                          "explored_fail": [s["tid"] for s in vm.trace(found["node"])["steps"]]},
                "explore": found, "explore_por": por_found, "conflicts": vm.trace(bad)["conflicts"]}
    finally:
        vm.close()


def main(argv=None):
    try:
        p = argparse.ArgumentParser(prog="chronovm", description="Persistent schedule debugger")
        sub, spec_cli = p.add_subparsers(dest="cmd", required=True), {
            "demo": (), "init": ("program",), "inspect": ("node",), "verify": ("node",), "parent": ("node",),
            "trace": ("node", "--json"), "explore": ("node", "--depth", "--states", "--por"), "step": ("node", "tid")}
        for name, flags in spec_cli.items():
            sp = sub.add_parser(name)
            sp.add_argument("path")
            for f in flags:
                kw = ({"type": int} if f == "tid" else {"action": "store_true"} if f in ("--json", "--por")
                      else {"type": int, "default": 32 if f == "--depth" else 10000} if f.startswith("--") else {})
                sp.add_argument(f, **kw)
        a = p.parse_args(argv)
        if a.cmd == "demo":
            print(json.dumps(_run_demo(a.path), indent=2))
            return 0
        if a.cmd == "init":
            spec = json.loads(Path(a.program).read_text(encoding="utf-8"))
            if not isinstance(spec, dict) or set(spec) != {"program", "memory", "expected"}:
                raise ValueError("program JSON must contain program, memory, expected")
            vm = VM.create(a.path, spec["program"], spec["memory"], spec["expected"])
        else:
            vm = VM(a.path)
        try:
            dispatch = {
                "init": lambda: {"root": vm.root}, "inspect": lambda: vm.state(a.node),
                "verify": lambda: {"node": a.node, "valid": vm.verify(a.node)},
                "trace": lambda: vm.trace(a.node), "step": lambda: {"node": vm.step(a.node, a.tid)},
                "explore": lambda: vm.explore(a.node, a.depth, a.states, por=a.por),
                "parent": lambda: {"node": a.node, "parent": vm.parent(a.node)}}
            out = dispatch[a.cmd]()
        finally:
            vm.close()
        print(_format_trace(out) if a.cmd == "trace" and not a.json else json.dumps(out, indent=2))
        return 1 if a.cmd == "verify" and not out["valid"] else 0
    except (ValueError, OSError, sqlite3.Error, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
