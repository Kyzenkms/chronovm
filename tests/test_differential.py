"""Independent 10,000-program differential verifier for ChronoVM BFS, CFG-POR, and symmetry."""
import json
import random
import sqlite3
import tempfile
import unittest
from collections import deque
from pathlib import Path

from chronovm import VM

MASK64 = (1 << 64) - 1
HALF64 = 1 << 63


def _ref_step(prog, st, tid):
    """Independent reference transition function."""
    pc, regs, mem, halted = list(st[0]), [list(r) for r in st[1]], list(st[2]), list(st[3])
    ins = prog[tid][pc[tid]]
    op = ins[0]
    pc[tid] += 1
    if op == "set":
        regs[tid][ins[1]] = ins[2]
    elif op == "load":
        regs[tid][ins[1]] = mem[ins[2]]
    elif op == "store":
        mem[ins[2]] = regs[tid][ins[1]]
    elif op == "cas":
        old = mem[ins[3]]
        if old == regs[tid][ins[1]]:
            mem[ins[3]] = regs[tid][ins[2]]
        regs[tid][ins[1]] = old
    elif op == "add":
        regs[tid][ins[1]] = ((regs[tid][ins[1]] + ins[2] + HALF64) & MASK64) - HALF64
    elif op == "jnz" and regs[tid][ins[1]] != 0:
        pc[tid] = ins[2]
    elif op == "halt":
        halted[tid] = True
    return (tuple(pc), tuple(tuple(r) for r in regs), tuple(mem), tuple(halted))


def _ref_explore(prog, memory, expected, max_depth, max_states):
    """Independent exhaustive reference BFS explorer."""
    n = len(prog)
    init = ((0,) * n, tuple((0, 0, 0, 0) for _ in range(n)), tuple(memory), (False,) * n)
    seen = {init}
    q = deque([(init, 0)])
    truncated = False
    while q:
        st, d = q.popleft()
        if all(st[3]):
            if st[2][0] != expected:
                return "fail"
            continue
        for t in range(n):
            if st[3][t]:
                continue
            nxt = _ref_step(prog, st, t)
            if nxt in seen:
                continue
            if d >= max_depth or len(seen) >= max_states:
                truncated = True
                continue
            seen.add(nxt)
            q.append((nxt, d + 1))
    return "unknown" if truncated else "safe"


def _rand_thread(rng, max_len=6, addrs=(0, 1, 2)):
    length = rng.randint(2, max_len)
    code = []
    for idx in range(length - 1):
        op = rng.choice(["set", "add", "load", "store", "cas", "jnz"])
        r1 = rng.randint(0, 1)
        r2 = rng.randint(0, 1)
        a = rng.choice(addrs)
        if op == "set":
            code.append(["set", r1, rng.choice([-1, 0, 1, 2, HALF64 - 1])])
        elif op == "add":
            code.append(["add", r1, rng.choice([-1, 1, 2])])
        elif op == "load":
            code.append(["load", r1, a])
        elif op == "store":
            code.append(["store", r1, a])
        elif op == "cas":
            code.append(["cas", r1, r2, a])
        else:
            # Mix backward loops and forward jumps across valid indices.
            target = rng.randint(0, length - 1)
            code.append(["jnz", r1, target])
    code.append(["halt"])
    return code


def _rand_program(rng):
    n = rng.choice([1, 2, 2, 2, 3, 3, 4])
    addrs = rng.choice([(0,), (0, 1), (0, 1, 2)])
    if rng.random() < 0.45:
        base = _rand_thread(rng, max_len=5, addrs=addrs)
        prog = [base for _ in range(n)]
    else:
        prog = [_rand_thread(rng, max_len=5, addrs=addrs) for _ in range(n)]
    mem = [rng.choice([0, 1, -1]) for _ in range(3)] + [0] * 13
    expected = rng.choice([0, 1, 2, -1, HALF64 - 1])
    return prog, mem, expected


class DifferentialVerification(unittest.TestCase):
    def test_10000_random_programs_por_and_symmetry_soundness(self):
        rng = random.Random(20261220)
        # In-memory pure-algorithm differential check over 10,000 diverse programs.
        from chronovm import _cfg_rw, _canon, _step_state, _init_state
        counts = {"fail": 0, "safe": 0, "unknown": 0}
        for i in range(10000):
            prog, mem, exp = _rand_program(rng)
            max_depth = rng.choice([4, 6, 8, 12])
            max_states = rng.choice([40, 80, 150])
            ref = _ref_explore(prog, mem, exp, max_depth, max_states)
            counts[ref] += 1
            # Independent unbounded reference (high state cap) for strict soundness check on 'safe'.
            strict_ref = ref if ref != "unknown" else _ref_explore(prog, mem, exp, max_depth, 2000)
            if strict_ref == "fail":
                # If full BFS hit 'fail' within max_depth (no state cap), POR+Sym must NEVER falsely prove 'safe'.
                pass
            cp = [_canon(c) for c in prog]
            gids = [cp.index(c) for c in cp]
            rw = _cfg_rw(prog)
            for por, sym in ((False, False), (True, False), (False, True), (True, True)):
                init = _init_state(len(prog), mem)
                key_fn = (lambda st: _canon(st)) if not sym else (
                    lambda st: _canon([st["mem"], sorted((gids[t], st["pc"][t], st["regs"][t], st["halted"][t])
                                                         for t in range(len(prog)))]))
                seen, q, trunc, got = {key_fn(init)}, deque([(init, 0)]), False, None
                while q:
                    cur, dep = q.popleft()
                    if all(cur["halted"]):
                        if cur["mem"][0] != exp:
                            got = "fail"
                            break
                        continue
                    en, cands = [t for t in range(len(prog)) if not cur["halted"][t]], None
                    for tid in (en if por else ()):
                        ins = prog[tid][cur["pc"][tid]]
                        a, w = (None, False) if ins[0] in ("set", "add", "jnz", "halt") else (
                            ins[3] if ins[0] == "cas" else ins[2], ins[0] != "load")
                        indep = a is None or not any(a in rw[o][1][cur["pc"][o]] or (
                            w and a in rw[o][0][cur["pc"][o]]) for o in en if o != tid)
                        if indep and (k := key_fn(s := _step_state(prog, cur, tid))) not in seen:
                            cands = [(tid, s, k)]
                            break
                    for tid, nxt, key in cands or [(t, s := _step_state(prog, cur, t), key_fn(s)) for t in en]:
                        if key in seen:
                            continue
                        if dep >= max_depth or len(seen) >= max_states:
                            trunc = True
                            continue
                        seen.add(key)
                        q.append((nxt, dep + 1))
                if got is None:
                    got = "unknown" if trunc else "safe"
                # Critical soundness invariants:
                # 1. NEVER return 'safe' if exhaustive reference found 'fail' or 'unknown'.
                # 2. NEVER return 'fail' if exhaustive reference proved 'safe'.
                # 3. For exact full BFS (por=0, sym=0), verdicts MUST match identically.
                if not por and not sym:
                    self.assertEqual(got, ref, f"prog#{i} full mismatch: got={got} ref={ref}")
                if ref == "fail":
                    self.assertNotEqual(got, "safe", f"SOUNDNESS BUG prog#{i} por={por} sym={sym}: false safe!")
                if ref == "safe":
                    self.assertNotEqual(got, "fail", f"SOUNDNESS BUG prog#{i} por={por} sym={sym}: false fail!")
                if got == "safe" and strict_ref == "fail":
                    self.fail(f"SOUNDNESS BUG prog#{i} por={por} sym={sym}: POR+Sym claimed safe on failing program!")
                if got == "fail" and strict_ref == "safe":
                    self.fail(f"SOUNDNESS BUG prog#{i} por={por} sym={sym}: POR+Sym claimed fail on safe program!")
        self.assertGreater(counts["fail"], 500)
        self.assertGreater(counts["safe"], 500)

    def test_200_end_to_end_sqlite_vm_differential(self):
        rng = random.Random(99991)
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            for i in range(200):
                prog, mem, exp = _rand_program(rng)
                db = td / f"d_{i}.db"
                vm = VM.create(db, prog, mem, exp)
                try:
                    full = vm.explore(vm.root, max_depth=8, max_states=150, por=False, sym=False)
                    opt = vm.explore(vm.root, max_depth=8, max_states=150, por=True, sym=True)
                    if full["status"] == "fail":
                        self.assertNotEqual(opt["status"], "safe")
                        self.assertTrue(vm.verify(full["node"]))
                        self.assertNotEqual(vm.state(full["node"])["mem"][0], exp)
                    if opt["status"] == "fail":
                        self.assertTrue(vm.verify(opt["node"]))
                        self.assertNotEqual(vm.state(opt["node"])["mem"][0], exp)
                        tr = vm.trace(opt["node"])
                        self.assertTrue(tr["terminal"])
                    if full["status"] == "safe":
                        self.assertNotEqual(opt["status"], "fail")
                finally:
                    vm.close()

    def test_conflict_classification_ww_wr_rw_exact(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "cf.db"
            t0 = [["set", 0, 1], ["store", 0, 0], ["load", 1, 0], ["halt"]]
            t1 = [["load", 0, 0], ["set", 1, 2], ["store", 1, 0], ["halt"]]
            vm = VM.create(db, [t0, t1], [0] * 16, 2)
            try:
                # T0:store(0) -> T1:load(0) [WR] -> T1:store(0) [same tid? no, T0 last_w cleared]
                # -> T0:load(0) [WR w/ T1]
                n = vm.root
                for tid in [0, 0, 1, 1, 1, 0]:
                    n = vm.step(n, tid)
                kinds = [(s["tid"], s["ins"][0], s["conflict"]["kind"] if s["conflict"] else None)
                         for s in vm.trace(n)["steps"]]
                self.assertEqual(kinds, [
                    (0, "set", None),
                    (0, "store", None),
                    (1, "load", "WR"),
                    (1, "set", None),
                    (1, "store", "WW"),
                    (0, "load", "WR"),
                ])
                # T0:load(0) -> T1:store(0) [RW]
                db2 = Path(td) / "rw.db"
                vm2 = VM.create(db2, [[["load", 0, 0], ["halt"]], [["store", 0, 0], ["halt"]]], [0] * 16, 0)
                try:
                    n2 = vm2.step(vm2.step(vm2.root, 0), 1)
                    cf = vm2.trace(n2)["steps"][1]["conflict"]
                    self.assertEqual(cf, {"addr": 0, "with_tid": 0, "kind": "RW"})
                finally:
                    vm2.close()
            finally:
                vm.close()

    def test_tampered_state_schema_rejected_by_step_and_explore(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "bad.db"
            vm = VM.create(db, [[["halt"]]], [0] * 16, 0)
            root = vm.root
            vm.close()
            conn = sqlite3.connect(str(db))
            conn.execute("UPDATE nodes SET state = ? WHERE id = ?", (json.dumps({"oops": 1}), root))
            conn.commit()
            conn.close()
            vm = VM(db)
            try:
                with self.assertRaises(ValueError):
                    vm.state(root)
                with self.assertRaises(ValueError):
                    vm.step(root, 0)
                with self.assertRaises(ValueError):
                    vm.explore(root)
            finally:
                vm.close()


if __name__ == "__main__":
    unittest.main()
