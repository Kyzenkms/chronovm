"""ChronoVM: persistent deterministic schedule debugger for shared-memory interleavings."""

import argparse
import hashlib
import json
import sqlite3
import sys
from collections import deque
from pathlib import Path

MIN_I64, MAX_I64, MASK64 = -(1 << 63), (1 << 63) - 1, (1 << 64) - 1
I64, MEM_LIM = (MIN_I64, MAX_I64), (0, 15)
DEMO_INC = [["load", 0, 0], ["add", 0, 1], ["store", 0, 0], ["halt"]]


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _req_int(value, low, high, label):
    if not _is_int(value) or (low is not None and value < low) or (high is not None and value > high):
        raise ValueError(f"invalid {label}: {value!r}")
    return value


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _digest(obj):
    return hashlib.sha256(_canon(obj).encode("utf-8")).hexdigest()


def _init_state(n, memory):
    return {"pc": [0] * n, "regs": [[0] * 4 for _ in range(n)], "mem": list(memory), "halted": [False] * n}


def _validate_program(program):
    if not isinstance(program, list) or not (1 <= len(program) <= 4):
        raise ValueError("program must contain 1 to 4 threads")
    cleaned = []
    for code in program:
        if not isinstance(code, list) or not (1 <= len(code) <= 64):
            raise ValueError("each thread must contain 1 to 64 instructions")
        limits = {"set": I64, "add": I64, "load": MEM_LIM, "store": MEM_LIM, "jnz": (0, len(code) - 1)}
        thread = []
        for ins in code:
            if not isinstance(ins, list) or not ins or not isinstance(ins[0], str):
                raise ValueError(f"invalid instruction: {ins!r}")
            op = ins[0]
            if op == "halt" and len(ins) == 1:
                thread.append(["halt"])
            elif op in limits and len(ins) == 3:
                lo, hi = limits[op]
                thread.append([op, _req_int(ins[1], 0, 3, "reg"), _req_int(ins[2], lo, hi, op)])
            else:
                raise ValueError(f"invalid instruction: {ins!r}")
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
    nxt = dict(pc=list(st["pc"]), regs=[list(r) for r in st["regs"]], mem=list(st["mem"]), halted=list(st["halted"]))
    regs, ins = nxt["regs"][tid], code[pc]
    op, nxt["pc"][tid] = ins[0], pc + 1
    if op == "set":
        regs[ins[1]] = ins[2]
    elif op == "load":
        regs[ins[1]] = nxt["mem"][ins[2]]
    elif op == "store":
        nxt["mem"][ins[2]] = regs[ins[1]]
    elif op == "add":
        regs[ins[1]] = ((regs[ins[1]] + ins[2] + (1 << 63)) & MASK64) - (1 << 63)
    elif op == "jnz" and regs[ins[1]] != 0:
        nxt["pc"][tid] = ins[2]
    elif op == "halt":
        nxt["halted"][tid] = True
    return nxt


def _open_conn(path):
    conn = sqlite3.connect(str(path), isolation_level=None)
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        conn.execute("PRAGMA journal_mode = WAL")
    except sqlite3.OperationalError:
        pass
    conn.execute("PRAGMA synchronous = FULL")
    return conn


def _parse_meta(conn):
    rows = dict(conn.execute("SELECT key, value FROM meta").fetchall())
    if set(rows) != {"program", "memory", "expected", "root"}:
        raise ValueError("invalid database metadata")
    program = _validate_program(json.loads(rows["program"]))
    memory = _validate_memory(json.loads(rows["memory"]))
    expected = _req_int(json.loads(rows["expected"]), MIN_I64, MAX_I64, "expected")
    if (rows["program"], rows["memory"], rows["expected"]) != (_canon(program), _canon(memory), _canon(expected)):
        raise ValueError("non-canonical database metadata")
    return program, memory, expected, rows["root"]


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
    """SQLite-backed deterministic execution tree for small concurrent programs."""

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
        exp = _req_int(expected, MIN_I64, MAX_I64, "expected")
        target = Path(path)
        if target.exists() and (target.is_dir() or target.stat().st_size > 0):
            raise ValueError(f"refusing to overwrite existing path: {target}")
        init = _init_state(len(prog), mem)
        root = _digest([prog, exp, init])
        meta = [("program", _canon(prog)), ("memory", _canon(mem)), ("expected", _canon(exp)), ("root", root)]
        conn = _open_conn(target)
        try:
            _in_tx(conn, [
                ("CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)", ()),
                ("CREATE TABLE nodes(id TEXT PRIMARY KEY,parent REFERENCES nodes(id),tid INT,state TEXT NOT NULL)", ()),
                ("INSERT INTO meta VALUES(?,?)", meta),
                ("INSERT INTO nodes VALUES(?,NULL,NULL,?)", (root, _canon(init))),
            ])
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

    def _save_nodes(self, rows):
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
        self._save_nodes([(cid, node, tid, _canon(nxt))])
        return cid

    def verify(self, node):
        if not isinstance(node, str) or self._closed:
            return False
        try:
            prog, mem, exp, meta_root = _parse_meta(self._conn)
            init = _init_state(len(prog), mem)
            root = _digest([prog, exp, init])
            if meta_root != root or meta_root != self.root:
                return False
            chain, seen, cur = [], set(), node
            while cur is not None:
                if not isinstance(cur, str) or cur in seen:
                    return False
                seen.add(cur)
                row = self._conn.execute("SELECT parent, tid, state FROM nodes WHERE id = ?", (cur,)).fetchone()
                if row is None:
                    return False
                chain.append((cur, *row))
                cur = row[0]
            chain.reverse()
            if chain[0] != (root, None, None, _canon(init)):
                return False
            state, prev = init, root
            for cid, par, tid, raw in chain[1:]:
                if par != prev or not _is_int(tid):
                    return False
                nxt = _apply_step(prog, state, tid)
                if raw != _canon(nxt) or cid != _digest([par, tid, nxt]):
                    return False
                state, prev = nxt, cid
            return True
        except (ValueError, sqlite3.Error, json.JSONDecodeError, TypeError):
            return False

    def explore(self, node, max_depth=32, max_states=10000):
        _req_int(max_depth, 0, None, "max_depth")
        _req_int(max_states, 1, None, "max_states")
        start = self.state(node)
        seen, queue, pending, truncated = {_canon(start)}, deque([(node, start, 0)]), [], False
        while queue:
            cur_id, cur, depth = queue.popleft()
            if all(cur["halted"]):
                if cur["mem"][0] != self._expected:
                    self._save_nodes(pending)
                    return {"status": "fail", "node": cur_id, "visited": len(seen)}
                continue
            for tid in range(len(self._program)):
                if cur["halted"][tid]:
                    continue
                nxt = _apply_step(self._program, cur, tid)
                key = _canon(nxt)
                if key in seen:
                    continue
                if depth >= max_depth or len(seen) >= max_states:
                    truncated = True
                    continue
                seen.add(key)
                cid = _digest([cur_id, tid, nxt])
                pending.append((cid, cur_id, tid, key))
                queue.append((cid, nxt, depth + 1))
        self._save_nodes(pending)
        return {"status": "unknown" if truncated else "safe", "node": None, "visited": len(seen)}


def _run_demo(path):
    vm = VM.create(path, [DEMO_INC, DEMO_INC], [0] * 16, 2)
    try:
        good_p, bad_p = [0, 0, 0, 0, 1, 1, 1, 1], [0, 1, 0, 1, 0, 1, 0, 1]
        good = bad = vm.root
        for g, b in zip(good_p, bad_p):
            good, bad = vm.step(good, g), vm.step(bad, b)
        found, tids = vm.explore(vm.root), []
        cur = found["node"]
        while cur is not None and (par := vm._row("parent, tid", cur))[0] is not None:
            tids.append(par[1])
            cur = par[0]
        paths = {"failing": bad_p, "successful": good_p, "explored_fail": tids[::-1] if found["node"] else None}
        return {"root": vm.root, "failing_node": bad, "successful_node": good,
                "verified": {"failing": vm.verify(bad), "successful": vm.verify(good)},
                "paths": paths, "explore": found}
    finally:
        vm.close()


def main(argv=None):
    try:
        parser = argparse.ArgumentParser(prog="chronovm", description="Persistent schedule debugger")
        sub = parser.add_subparsers(dest="cmd", required=True)
        for name in ("demo", "init", "inspect", "verify", "explore", "step", "parent"):
            p = sub.add_parser(name)
            p.add_argument("path")
            if name != "demo":
                p.add_argument("program" if name == "init" else "node")
            if name == "step":
                p.add_argument("tid", type=int)
            if name == "explore":
                p.add_argument("--depth", type=int, default=32)
                p.add_argument("--states", type=int, default=10000)
        args = parser.parse_args(argv)
        if args.cmd == "demo":
            print(json.dumps(_run_demo(args.path), indent=2))
            return 0
        if args.cmd == "init":
            spec = json.loads(Path(args.program).read_text(encoding="utf-8"))
            if not isinstance(spec, dict) or set(spec) != {"program", "memory", "expected"}:
                raise ValueError("program JSON must contain program, memory, expected")
            vm = VM.create(args.path, spec["program"], spec["memory"], spec["expected"])
        else:
            vm = VM(args.path)
        try:
            dispatch = {
                "init": lambda: {"root": vm.root},
                "inspect": lambda: vm.state(args.node),
                "verify": lambda: {"node": args.node, "valid": vm.verify(args.node)},
                "explore": lambda: vm.explore(args.node, args.depth, args.states),
                "step": lambda: {"node": vm.step(args.node, args.tid)},
                "parent": lambda: {"node": args.node, "parent": vm.parent(args.node)},
            }
            out = dispatch[args.cmd]()
        finally:
            vm.close()
        print(json.dumps(out, indent=2))
        return 1 if args.cmd == "verify" and not out["valid"] else 0
    except (ValueError, OSError, sqlite3.Error, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
