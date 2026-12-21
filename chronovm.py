"""ChronoVM: persistent schedule debugger with CAS, CFG-POR, symmetry, and conflict tracing."""

import argparse
import hashlib
import json
import sqlite3
import sys
import runpy
import subprocess
import threading
import time
import tempfile
from contextlib import closing
from contextlib import ExitStack
from collections import deque
from pathlib import Path

MIN_I64, MAX_I64, MASK64 = -(1 << 63), (1 << 63) - 1, (1 << 64) - 1
I64, MEM, REG = (MIN_I64, MAX_I64), (0, 15), (0, 3)
DEMO_INC = [["load", 0, 0], ["add", 0, 1], ["store", 0, 0], ["halt"]]
OPS = {"halt": (), "set": (REG, I64), "add": (REG, I64), "load": (REG, MEM), "store": (REG, MEM),
       "cas": (REG, REG, MEM)}


def _canon(obj): return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _digest(obj): return hashlib.sha256(_canon(obj).encode("utf-8")).hexdigest()


def _req_int(v, lo, hi, lbl):
    # Require a plain integer because bool is an int subclass.
    if type(v) is not int or v < lo or (hi is not None and v > hi): raise ValueError(f"invalid {lbl}: {v!r}")
    return v


def _check_mem(mem):
    if not isinstance(mem, list) or len(mem) != 16: raise ValueError("memory must be 16 ints")
    return [_req_int(v, MIN_I64, MAX_I64, "memory") for v in mem]


def _check_prog(prog):
    if not isinstance(prog, list) or not 1 <= len(prog) <= 4: raise ValueError("expected 1-4 threads")
    for code in prog:
        if not isinstance(code, list) or not 1 <= len(code) <= 64 or code[-1] != ["halt"]:
            raise ValueError("expected 1-64 instructions ending in halt")
        for ins in code:
            if not isinstance(ins, list) or not ins or not isinstance(ins[0], str):
                raise ValueError(f"invalid instruction: {ins!r}")
            bounds = (REG, (0, len(code) - 1)) if ins[0] == "jnz" else OPS.get(ins[0])
            if bounds is None or len(ins) != len(bounds) + 1: raise ValueError(f"invalid instruction: {ins!r}")
            for x, (lo, hi) in zip(ins[1:], bounds): _req_int(x, lo, hi, ins[0])
    return prog


def _init_state(n, mem):
    return {"pc": [0] * n, "regs": [[0] * 4 for _ in range(n)], "mem": list(mem), "halted": [False] * n}


def _step_state(prog, st, tid):
    _req_int(tid, 0, len(prog) - 1, "thread id")
    code, pc = prog[tid], st["pc"][tid]
    if st["halted"][tid] or isinstance(pc, bool) or not isinstance(pc, int) or not (0 <= pc < len(code)):
        raise ValueError(f"invalid step for thread {tid} at pc {pc!r}")
    nxt = {"pc": st["pc"][:], "regs": [r[:] for r in st["regs"]], "mem": st["mem"][:], "halted": st["halted"][:]}
    regs, mem, ins, op = nxt["regs"][tid], nxt["mem"], code[pc], code[pc][0]
    nxt["pc"][tid] = pc + 1
    if op == "set": regs[ins[1]] = ins[2]
    elif op == "load": regs[ins[1]] = mem[ins[2]]
    elif op == "store": mem[ins[2]] = regs[ins[1]]
    elif op == "cas":
        # Atomic compare-and-swap writes new value iff mem matches expected. Always returns old value.
        old = mem[ins[3]]
        mem[ins[3]], regs[ins[1]] = (regs[ins[2]] if old == regs[ins[1]] else old), old
    # Signed 64-bit two's-complement wrap keeps arithmetic deterministic across runtimes.
    elif op == "add": regs[ins[1]] = ((regs[ins[1]] + ins[2] + (1 << 63)) & MASK64) - (1 << 63)
    elif op == "jnz" and regs[ins[1]] != 0: nxt["pc"][tid] = ins[2]
    elif op == "halt": nxt["halted"][tid] = True
    return nxt


def _cfg_rw(prog):
    # Backward CFG fixpoint: conservative sets of memory slots reachable by each thread from each pc.
    res = []
    for code in prog:
        r = [{i[2]} if i[0] == "load" else ({i[3]} if i[0] == "cas" else set()) for i in code]
        w = [{i[2]} if i[0] == "store" else ({i[3]} if i[0] == "cas" else set()) for i in code]
        dirty = True
        while dirty:
            dirty = False
            for i in range(len(code) - 1, -1, -1):
                for s in ([i + 1] if code[i][0] != "halt" else []) + ([code[i][2]] if code[i][0] == "jnz" else []):
                    if not (r[s] <= r[i] and w[s] <= w[i]):
                        r[i], w[i], dirty = r[i] | r[s], w[i] | w[s], True
        res.append((r, w))
    return res


def _parse_meta(conn):
    rows = dict(conn.execute("SELECT key, value FROM meta").fetchall())
    if set(rows) != {"program", "memory", "expected", "root"} or not all(isinstance(v, str) for v in rows.values()):
        raise ValueError("invalid metadata")
    prog, mem = _check_prog(json.loads(rows["program"])), _check_mem(json.loads(rows["memory"]))
    exp = _req_int(json.loads(rows["expected"]), MIN_I64, MAX_I64, "expected")
    # Require canonical JSON text so whitespace or key reordering cannot bypass hash/meta checks.
    if (rows["program"], rows["memory"], rows["expected"]) != (_canon(prog), _canon(mem), _canon(exp)):
        raise ValueError("non-canonical metadata")
    return prog, mem, exp, rows["root"]


def _in_tx(conn, stmts):
    # The connection context commits or rolls back the explicit transaction.
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        for sql, params in stmts:
            (conn.executemany if isinstance(params, list) else conn.execute)(sql, params)


class VM:
    """SQLite-backed content-addressed execution tree for concurrent programs."""

    def __init__(self, path):
        self.path = Path(path)
        if not self.path.is_file(): raise ValueError(f"database not found: {self.path}")
        self._conn, self._closed = sqlite3.connect(str(self.path), isolation_level=None), False
        try:
            # Enforce FK lineage integrity, durable commits, and WAL crash consistency.
            for pr in ("foreign_keys=ON", "synchronous=FULL", "journal_mode=WAL"): self._conn.execute(f"PRAGMA {pr}")
            self._program, self._memory, self._expected, self.root = _parse_meta(self._conn)
        except Exception as exc:
            self.close()
            raise ValueError(f"invalid database: {exc}") from exc
        # Group threads with identical canonical bytecode for exact thread-symmetry reduction.
        cp = [_canon(c) for c in self._program]
        self._gids, self._rw = [cp.index(c) for c in cp], _cfg_rw(self._program)

    @classmethod
    def create(cls, path, program, memory, expected):
        prog, mem = _check_prog(program), _check_mem(memory)
        exp, target = _req_int(expected, MIN_I64, MAX_I64, "expected"), Path(path)
        if target.is_dir() or (target.exists() and target.stat().st_size): raise ValueError(f"not empty: {target}")
        init, root = (s := _init_state(len(prog), mem)), _digest([prog, exp, s])
        meta = [("program", _canon(prog)), ("memory", _canon(mem)), ("expected", _canon(exp)), ("root", root)]
        with closing(sqlite3.connect(str(target), isolation_level=None)) as conn:
            conn.execute("PRAGMA synchronous=FULL")
            _in_tx(conn, [("CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)", ()),
                          ("CREATE TABLE nodes(id TEXT PRIMARY KEY,parent REFERENCES nodes(id),tid INT,"
                           "state TEXT NOT NULL)", ()), ("INSERT INTO meta VALUES(?,?)", meta),
                          ("INSERT INTO nodes VALUES(?,NULL,NULL,?)", (root, _canon(init)))])
        return cls(target)

    def close(self):
        if not self._closed: self._closed, _ = True, self._conn.close()

    def _row(self, cols, node):
        row = None if self._closed or not isinstance(node, str) else (
            self._conn.execute(f"SELECT {cols} FROM nodes WHERE id=?", (node,)).fetchone())
        if row is None: raise ValueError(f"unknown node: {node!r}")
        return row

    def _key(self, st, sym):
        if not sym: return _canon(st)
        # Orbit canonicalization: sort thread local states within identical bytecode groups.
        return _canon([st["mem"], sorted((self._gids[t], st["pc"][t], st["regs"][t], st["halted"][t])
                                         for t in range(len(self._program)))])

    # Always reconstruct via _lineage so corrupted roots, ancestors, or states can never leak out.
    def state(self, node): return self._lineage(node)[2]

    def parent(self, node): return self._row("parent", node)[0]

    def _persist(self, pend):
        if self._closed: raise ValueError("database closed")
        if not pend: return
        _in_tx(self._conn, [("INSERT OR IGNORE INTO nodes VALUES(?,?,?,?)", pend)])
        for nid, par, tid, raw in pend:
            if self._row("parent,tid,state", nid) != (par, tid, raw): raise ValueError(f"corrupt node: {nid!r}")

    def step(self, node, tid):
        nxt = _step_state(self._program, self.state(node), tid)
        cid = _digest([node, tid, nxt])
        self._persist([(cid, node, tid, _canon(nxt))])
        self._lineage(cid)
        return cid

    def _lineage(self, node):
        if self._closed: raise ValueError("database closed")
        # Reconstruct and replay the entire root-to-node history instead of trusting stored hashes.
        prog, mem, exp, meta_root = _parse_meta(self._conn)
        init, root = (s := _init_state(len(prog), mem)), _digest([prog, exp, s])
        if meta_root != root or meta_root != self.root: raise ValueError("root mismatch")
        chain, seen, cur = [], set(), node
        while cur is not None:
            if cur in seen: raise ValueError("parent cycle")
            seen.add(cur)
            chain.append((cur, *self._row("parent,tid,state", cur)))
            cur = chain[-1][1]
        if chain[-1] != (root, None, None, _canon(init)): raise ValueError("corrupt root")
        state, prev, entries = init, root, []
        for cid, par, tid, raw in reversed(chain[:-1]):
            if par != prev or isinstance(tid, bool) or not isinstance(tid, int): raise ValueError("corrupt link")
            nxt = _step_state(prog, state, tid)
            if raw != _canon(nxt) or cid != _digest([par, tid, nxt]):
                raise ValueError("hash mismatch")
            entries.append((cid, tid, state, nxt, prog[tid][state["pc"][tid]]))
            state, prev = nxt, cid
        return entries, exp, state

    def verify(self, node):
        try: return bool(self._lineage(node))
        except (ValueError, sqlite3.Error, TypeError): return False

    def trace(self, node):
        entries, exp, final = self._lineage(node)
        lw, lr, steps = {}, {}, []
        for idx, (cid, tid, prev, nxt, ins) in enumerate(entries):
            op, cf = ins[0], None
            d = {f"r{r}": [prev["regs"][tid][r], nxt["regs"][tid][r]]
                 for r in range(4) if prev["regs"][tid][r] != nxt["regs"][tid][r]}
            if op in ("load", "store", "cas"):
                a, w = (ins[3] if op == "cas" else ins[2]), op != "load"
                if prev["mem"][a] != nxt["mem"][a] or w: d[f"mem[{a}]"] = [prev["mem"][a], nxt["mem"][a]]
                # Chronological conflict classification: WW (write->write), WR (write->read), RW (read->write).
                pw, prs = lw.get(a), [r for r in lr.get(a, ()) if r != tid]
                if pw is not None and pw != tid: cf = {"addr": a, "with_tid": pw, "kind": "WW" if w else "WR"}
                elif w and prs: cf = {"addr": a, "with_tid": max(prs), "kind": "RW"}
                lw[a], lr[a] = (tid, set()) if w else (pw, lr.get(a, set()) | {tid})
            steps.append({"step": idx, "tid": tid, "pc": prev["pc"][tid], "ins": ins,
                          "node": cid, "delta": d, "conflict": cf})
        return {"node": node, "terminal": all(final["halted"]), "mem0": final["mem"][0], "expected": exp,
                "conflicts": sum(1 for s in steps if s["conflict"]), "schedule": [s["tid"] for s in steps],
                "steps": steps}

    def explore(self, node, max_depth=32, max_states=10000, *, por=False, sym=False):
        _req_int(max_depth, 0, None, "max_depth")
        _req_int(max_states, 1, None, "max_states")
        start = self.state(node)
        seen, q, pend, trunc = {self._key(start, sym)}, deque([(node, start, 0)]), [], False
        while q:
            cid, cur, dep = q.popleft()
            if all(cur["halted"]):
                if cur["mem"][0] != self._expected:
                    self._persist(pend)
                    self._lineage(cid)
                    return {"status": "fail", "node": cid, "visited": len(seen)}
                continue
            en, cands = [t for t in range(len(self._program)) if not cur["halted"][t]], None
            for tid in (en if por else ()):
                ins = self._program[tid][cur["pc"][tid]]
                a, w = (None, False) if ins[0] in ("set", "add", "jnz", "halt") else (
                    ins[3] if ins[0] == "cas" else ins[2], ins[0] != "load")
                indep = a is None or not any(a in self._rw[o][1][cur["pc"][o]] or (
                    w and a in self._rw[o][0][cur["pc"][o]]) for o in en if o != tid)
                # Static ample-set POR with BFS cycle proviso: skip singleton reduction if target already in seen.
                if indep and (k := self._key(s := _step_state(self._program, cur, tid), sym)) not in seen:
                    cands = [(tid, s, k)]
                    break
            for tid, nxt, key in cands or [(t, s := _step_state(self._program, cur, t), self._key(s, sym)) for t in en]:
                if key in seen: continue
                if dep >= max_depth or len(seen) >= max_states:
                    trunc = True
                    continue
                seen.add(key)
                nid = _digest([cid, tid, nxt])
                pend.append((nid, cid, tid, _canon(nxt)))
                q.append((nid, nxt, dep + 1))
        self._persist(pend)
        if not trunc: self._lineage(node)
        return {"status": "unknown" if trunc else "safe", "node": None, "visited": len(seen)}


def _fmt_trace(info):
    rows = [f"{s['step']:>2}  T{s['tid']}@{s['pc']:<2}  {' '.join(map(str, s['ins'])):<14}  "
            + ", ".join(f"{k}:{v[0]}->{v[1]}" for k, v in s["delta"].items())
            + (f"  <-- {c['kind']} conflict mem[{c['addr']}] w/ T{c['with_tid']}" if (c := s["conflict"]) else "")
            for s in info["steps"]]
    verdict = ("PASS" if info["mem0"] == info["expected"] else "FAIL") if info["terminal"] else "INCOMPLETE"
    return "\n".join(rows + [f"RESULT: mem[0]={info['mem0']} (exp {info['expected']}) -> {verdict}"
                             f" [{info['conflicts']} conflicts] schedule={info['schedule']}"])


def _run_demo(path):
    with closing(VM.create(path, [DEMO_INC, DEMO_INC], [0] * 16, 2)) as vm:
        good, bad = vm.root, vm.root
        serial, race = [0] * 4 + [1] * 4, [0, 1] * 4
        for g, b in zip(serial, race): good, bad = vm.step(good, g), vm.step(bad, b)
        found = vm.explore(vm.root)
        return {"root": vm.root, "failing_node": bad, "successful_node": good,
                "verified": {"failing": vm.verify(bad), "successful": vm.verify(good)},
                "paths": {"failing": race, "successful": serial,
                          "explored_fail": vm.trace(found["node"])["schedule"]},
                "explore": found, "explore_por": vm.explore(vm.root, por=True),
                "explore_por_sym": vm.explore(vm.root, por=True, sym=True), "conflicts": vm.trace(bad)["conflicts"]}


def main(argv=None):
    try:
        p = argparse.ArgumentParser(prog="chronovm")
        sub = p.add_subparsers(dest="cmd", required=True)
        stress = sub.add_parser("stress", help="repeat trusted Python scripts with extra thread switches")
        for key, n in (("--runs", 10), ("--timeout", 30)): stress.add_argument(key, type=int, default=n)
        stress.add_argument("--exec", action="store_true", help="run a command directly without Python tracing")
        stress.add_argument("script", nargs=argparse.REMAINDER)
        limits = ("--depth", "--states", "--por", "--sym")
        for name, flags in (("demo", ()), ("init", ("program",)), ("inspect", ("node",)), ("verify", ("node",)),
                            ("parent", ("node",)), ("trace", ("node", "--json")), ("step", ("node", "tid")),
                            ("explore", ("node", *limits)), ("check", (*limits, "--db"))):
            sp = sub.add_parser(name, help="check a JSON model and emit a CI verdict" if name == "check" else None)
            sp.add_argument("program" if name == "check" else "path")
            for f in flags:
                if f in ("--json", "--por", "--sym"): sp.add_argument(f, action="store_true")
                elif f in limits: sp.add_argument(f, type=int, default=32 if f == "--depth" else 10000)
                else: sp.add_argument(f, type=int if f == "tid" else str)
        a = p.parse_args(argv)
        if a.cmd == "stress":
            if not a.script or min(a.runs, a.timeout) < 1: p.error("need a script and positive runs/timeout")
            command = a.script if a.exec else [sys.executable, sys.argv[0], "_worker", *a.script]
            for trial in range(1, a.runs + 1):
                print(f"stress {trial}/{a.runs}", file=sys.stderr, flush=True)
                try: subprocess.run(command, timeout=a.timeout, check=True)
                except subprocess.TimeoutExpired: p.exit(4, f"timeout after {a.timeout}s\n")
                except subprocess.CalledProcessError as exc: p.exit(3, f"target exited {exc.returncode}\n")
            print(f"{a.runs} runs completed without a nonzero exit", file=sys.stderr)
            return 0
        if a.cmd == "check" and (a.depth < 0 or a.states < 1): p.error("need depth >= 0 and states >= 1")
        if a.cmd == "demo": return print(json.dumps(_run_demo(a.path), indent=2))
        with ExitStack() as stack:
            if a.cmd == "check": a.path = a.db or Path(stack.enter_context(tempfile.TemporaryDirectory())) / "run.db"
            spec = json.loads(Path(a.program).read_text(encoding="utf-8-sig")) if hasattr(a, "program") else {}
            if hasattr(a, "program") and (not isinstance(spec, dict) or set(spec) != {"program", "memory", "expected"}):
                raise ValueError("program JSON requires program, memory, expected")
            vm = stack.enter_context(closing(VM.create(a.path, **spec) if spec else VM(a.path)))
            if a.cmd in ("check", "explore"):
                out = vm.explore(getattr(a, "node", vm.root), a.depth, a.states, por=a.por, sym=a.sym)
                if a.cmd == "check": out.update(root=vm.root, trace=vm.trace(out["node"]) if out["node"] else None)
            elif a.cmd == "init": out = {"root": vm.root}
            elif a.cmd == "inspect": out = vm.state(a.node)
            elif a.cmd == "verify": out = {"node": a.node, "valid": vm.verify(a.node)}
            elif a.cmd == "step": out = {"node": vm.step(a.node, a.tid)}
            elif a.cmd == "parent": out = {"node": a.node, "parent": vm.parent(a.node)}
            else: out = vm.trace(a.node)
        print(_fmt_trace(out) if a.cmd == "trace" and not a.json else json.dumps(out, indent=2))
        if a.cmd == "check": return {"safe": 0, "fail": 3, "unknown": 4}[out["status"]]
        return int(a.cmd == "verify" and not out["valid"])
    except (ValueError, OSError, sqlite3.Error) as exc: p.exit(1, f"error: {exc}\n")


def _switch(frame, event, arg):
    # Yield between source lines in threads started by the script.
    if event == "line" and frame.f_code.co_filename == target: time.sleep(0)
    return _switch


if __name__ == "__main__" and sys.argv[1:2] == ["_worker"]:
    target, sys.argv = sys.argv[2], sys.argv[2:]
    sys.path.insert(0, str(Path(target).resolve().parent))
    errors = []
    threading.excepthook = errors.append
    threading.settrace(_switch)
    try: runpy.run_path(sys.argv[0], run_name="__main__")
    finally:
        if errors: raise errors[0].exc_value
elif __name__ == "__main__": raise SystemExit(main())
