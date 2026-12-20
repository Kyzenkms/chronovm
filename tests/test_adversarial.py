"""Independent adversarial tests for ChronoVM."""

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from chronovm import MAX_I64, MIN_I64, VM

REPO = Path(__file__).resolve().parent.parent
CLI = [sys.executable, str(REPO / "chronovm.py")]
INC = [["load", 0, 0], ["add", 0, 1], ["store", 0, 0], ["halt"]]


def run_cli(*args):
    return subprocess.run(CLI + list(args), capture_output=True, text=True, cwd=str(REPO))


class AdversarialTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def db_path(self, name="vm.db"):
        return self.dir / name

    def make_vm(self, name="vm.db", program=None, memory=None, expected=2):
        prog = [INC, INC] if program is None else program
        mem = [0] * 16 if memory is None else memory
        vm = VM.create(self.db_path(name), prog, mem, expected)
        self.addCleanup(vm.close)
        return vm

    def count_nodes(self, path):
        conn = sqlite3.connect(str(path))
        try:
            return conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
        finally:
            conn.close()

    def test_bool_rejections_everywhere(self):
        bad_programs = [
            [[["set", True, 0], ["halt"]]],
            [[["set", 0, False], ["halt"]]],
            [[["add", 0, True], ["halt"]]],
            [[["load", False, 0], ["halt"]]],
            [[["load", 0, True], ["halt"]]],
            [[["store", 0, False], ["halt"]]],
            [[["jnz", True, 0], ["halt"]]],
            [[["jnz", 0, False], ["halt"]]],
        ]
        for i, prog in enumerate(bad_programs):
            with self.subTest(prog=prog), self.assertRaises(ValueError):
                VM.create(self.db_path(f"b{i}.db"), prog, [0] * 16, 0)
            self.assertFalse(self.db_path(f"b{i}.db").exists())

        with self.assertRaises(ValueError):
            VM.create(self.db_path("bmem.db"), [[["halt"]]], [True] + [0] * 15, 0)
        with self.assertRaises(ValueError):
            VM.create(self.db_path("bexp.db"), [[["halt"]]], [0] * 16, False)

        vm = self.make_vm()
        with self.assertRaises(ValueError):
            vm.step(vm.root, False)
        with self.assertRaises(ValueError):
            vm.explore(vm.root, max_depth=True)
        with self.assertRaises(ValueError):
            vm.explore(vm.root, max_states=True)
        with self.assertRaises(ValueError):
            vm.explore(vm.root, max_depth=False)

    def test_i64_bounds_and_twos_complement_wrap(self):
        for i, val in enumerate([MAX_I64 + 1, MIN_I64 - 1]):
            with self.assertRaises(ValueError):
                VM.create(self.db_path(f"ov{i}.db"), [[["set", 0, val], ["halt"]]], [0] * 16, 0)
            with self.assertRaises(ValueError):
                VM.create(self.db_path(f"ova{i}.db"), [[["add", 0, val], ["halt"]]], [0] * 16, 0)
            with self.assertRaises(ValueError):
                VM.create(self.db_path(f"ovm{i}.db"), [[["halt"]]], [val] + [0] * 15, 0)
            with self.assertRaises(ValueError):
                VM.create(self.db_path(f"ove{i}.db"), [[["halt"]]], [0] * 16, val)

        prog = [
            [["set", 0, MAX_I64], ["add", 0, 1], ["store", 0, 0],
             ["add", 0, -1], ["store", 0, 1], ["halt"]]
        ]
        vm = self.make_vm("wrap.db", prog, [0] * 16, MIN_I64)
        node = vm.root
        for _ in range(6):
            node = vm.step(node, 0)
        st = vm.state(node)
        self.assertEqual(st["mem"][0], MIN_I64)
        self.assertEqual(st["mem"][1], MAX_I64)
        self.assertTrue(vm.verify(node))
        self.assertEqual(vm.explore(vm.root)["status"], "safe")

    def test_corrupt_db_tampering_and_cycles(self):
        def build_child(name):
            vm = self.make_vm(name)
            c1 = vm.step(vm.root, 0)
            c2 = vm.step(c1, 0)
            vm.close()
            return self.db_path(name), vm.root, c1, c2

        def tamper(path, sql, params=()):
            conn = sqlite3.connect(str(path))
            conn.execute(sql, params)
            conn.commit()
            conn.close()

        # Tampered state value
        p, root, c1, c2 = build_child("t_state.db")
        before = self.count_nodes(p)
        bad_state = json.dumps({"halted": [False, False], "mem": [99] + [0] * 15,
                                "pc": [1, 0], "regs": [[0, 0, 0, 0], [0, 0, 0, 0]]},
                               sort_keys=True, separators=(",", ":"))
        tamper(p, "UPDATE nodes SET state = ? WHERE id = ?", (bad_state, c1))
        with _Closing(VM(p)) as vm_check:
            self.assertFalse(vm_check.verify(c2))
            self.assertFalse(vm_check.verify(c1))
        self.assertEqual(self.count_nodes(p), before)

        # Non-canonical JSON whitespace in stored state
        p, root, c1, c2 = build_child("t_ws.db")
        with _Closing(VM(p)) as vm_check:
            spaced = json.dumps(vm_check.state(c1))
        tamper(p, "UPDATE nodes SET state = ? WHERE id = ?", (spaced, c1))
        with _Closing(VM(p)) as vm_check:
            self.assertFalse(vm_check.verify(c1))

        # Tampered node id
        p, root, c1, c2 = build_child("t_id.db")
        tamper(p, "PRAGMA foreign_keys = OFF")
        conn = sqlite3.connect(str(p))
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("UPDATE nodes SET id = 'fake' WHERE id = ?", (c2,))
        conn.commit()
        conn.close()
        with _Closing(VM(p)) as vm_check:
            self.assertFalse(vm_check.verify("fake"))

        # Tampered tid
        p, root, c1, c2 = build_child("t_tid.db")
        tamper(p, "UPDATE nodes SET tid = 1 WHERE id = ?", (c2,))
        with _Closing(VM(p)) as vm_check:
            self.assertFalse(vm_check.verify(c2))

        # Tampered metadata expected after open
        p, root, c1, c2 = build_child("t_meta.db")
        vm_open = VM(p)
        self.addCleanup(vm_open.close)
        tamper(p, "UPDATE meta SET value = '999' WHERE key = 'expected'")
        self.assertFalse(vm_open.verify(c2))
        self.assertFalse(vm_open.verify(root))

        # Tampered cycle: c1 -> c2 -> c1
        p, root, c1, c2 = build_child("t_cycle.db")
        conn = sqlite3.connect(str(p))
        conn.execute("UPDATE nodes SET parent = ? WHERE id = ?", (c2, c1))
        conn.commit()
        conn.close()
        with _Closing(VM(p)) as vm_check:
            self.assertFalse(vm_check.verify(c2))
            self.assertFalse(vm_check.verify(c1))

        # Self-cycle on root
        p, root, c1, c2 = build_child("t_self.db")
        tamper(p, "UPDATE nodes SET parent = ? WHERE id = ?", (root, root))
        with _Closing(VM(p)) as vm_check:
            self.assertFalse(vm_check.verify(root))

    def test_program_and_bounds_validation(self):
        invalid_programs = [
            [],
            [INC] * 5,
            [[]],
            [[["set", 0, 0]] * 64 + [["halt"]]],
            [[["set", 0, 0]]],
            [[["halt", 1]]],
            [[["jnz", 0, -1], ["halt"]]],
            [[["jnz", 0, 2], ["halt"]]],
            [["not-a-list"]],
            [[[123]]],
            [[["load", 0, 16], ["halt"]]],
            [[["store", 0, -1], ["halt"]]],
            [[["set", -1, 0], ["halt"]]],
        ]
        for i, prog in enumerate(invalid_programs):
            p = self.db_path(f"inv_{i}.db")
            with self.subTest(i=i, prog=prog), self.assertRaises(ValueError):
                VM.create(p, prog, [0] * 16, 0)
            self.assertFalse(p.exists())

        for i, mem in enumerate([[0] * 15, [0] * 17, "bad", [0.5] * 16]):
            with self.subTest(mem=mem), self.assertRaises(ValueError):
                VM.create(self.db_path(f"imem_{i}.db"), [INC], mem, 0)

        vm = self.make_vm()
        for bad_depth in [-1, "1", 1.5, None]:
            with self.assertRaises(ValueError):
                vm.explore(vm.root, max_depth=bad_depth)
        for bad_states in [0, -5, "10", 2.5, None]:
            with self.assertRaises(ValueError):
                vm.explore(vm.root, max_states=bad_states)

    def test_loop_dedup_and_safe_exact_cycle(self):
        # 3 distinct states: (pc=0,r0=0), (pc=1,r0=1), (pc=0,r0=1); edge (pc=0,r0=1)->(pc=1,r0=1) loops back
        spin = [[["set", 0, 1], ["jnz", 0, 0], ["halt"]]]
        vm = self.make_vm("spin.db", spin, [0] * 16, 0)
        res = vm.explore(vm.root, max_depth=10, max_states=20)
        self.assertEqual(res["status"], "safe")
        self.assertIsNone(res["node"])
        self.assertEqual(res["visited"], 3)

        # At depth=2, all 3 states are admitted and the only outgoing edge from (pc=0,r0=1) is already seen!
        res2 = vm.explore(vm.root, max_depth=2, max_states=3)
        self.assertEqual(res2["status"], "safe")
        self.assertEqual(res2["visited"], 3)

        # At depth=1, (pc=0,r0=1) is unseen and excluded by depth -> unknown
        res3 = vm.explore(vm.root, max_depth=1, max_states=3)
        self.assertEqual(res3["status"], "unknown")
        self.assertEqual(res3["visited"], 2)

    def test_explore_fail_wins_over_truncated_branch(self):
        # Thread 0 loads mem[0]; if 0 it halts immediately (2 steps total),
        # if nonzero it enters a long 10-iteration countdown that truncates at max_depth=5.
        # Thread 1 stores 1 to mem[0] and halts (3 steps). Expected = 0.
        # Interleaving (t0 loads 0, t0 halts, t1 sets+stores+halts) hits failing terminal at depth 5,
        # while the branch where t1 runs first truncates in t0's countdown -> fail MUST still win!
        prog = [
            [["load", 0, 0], ["jnz", 0, 3], ["halt"], ["set", 2, 10], ["add", 2, -1], ["jnz", 2, 4], ["halt"]],
            [["set", 1, 1], ["store", 1, 0], ["halt"]],
        ]
        vm = self.make_vm("failwins.db", prog, [0] * 16, 0)
        self.assertEqual(vm.explore(vm.root, max_depth=5, max_states=100)["status"], "unknown")
        res = vm.explore(vm.root, max_depth=6, max_states=100)
        self.assertEqual(res["status"], "fail")
        self.assertTrue(vm.verify(res["node"]))
        self.assertEqual(vm.state(res["node"])["mem"][0], 1)
        self.assertEqual(vm.state(res["node"])["halted"], [True, True])
        # Also test real truncation before failure: tighten max_states so a branch hits state budget,
        # and make sure when fail isn't reached we return unknown.
        self.assertEqual(vm.explore(vm.root, max_depth=6, max_states=5)["status"], "unknown")

    def test_explore_nonterminal_mismatch_not_failure(self):
        # mem[0] starts at 0, expected is 5; thread 0 stores 5 before halting.
        prog = [[["set", 0, 5], ["store", 0, 0], ["halt"]]]
        vm = self.make_vm("nt.db", prog, [0] * 16, 5)
        self.assertEqual(vm.explore(vm.root, max_depth=1)["status"], "unknown")
        self.assertEqual(vm.explore(vm.root, max_depth=2)["status"], "unknown")
        self.assertEqual(vm.explore(vm.root, max_depth=3)["status"], "safe")

    def test_determinism_across_dbs(self):
        vm1 = self.make_vm("det1.db")
        vm2 = self.make_vm("det2.db")
        self.assertEqual(vm1.root, vm2.root)
        r1 = vm1.explore(vm1.root)
        r2 = vm2.explore(vm2.root)
        self.assertEqual(r1, r2)

    def test_rewind_fork_and_idempotent_step(self):
        vm = self.make_vm()
        s1 = vm.step(vm.root, 0)
        s1_again = vm.step(vm.root, 0)
        self.assertEqual(s1, s1_again)
        self.assertEqual(self.count_nodes(vm.path), 2)
        s2 = vm.step(s1, 0)
        branch_a = vm.step(s2, 0)
        branch_b = vm.step(s2, 1)
        self.assertNotEqual(branch_a, branch_b)
        self.assertEqual(vm.parent(branch_a), s2)
        self.assertEqual(vm.parent(branch_b), s2)
        self.assertEqual(vm.parent(s2), s1)
        self.assertEqual(vm.parent(s1), vm.root)
        self.assertIsNone(vm.parent(vm.root))
        self.assertTrue(vm.verify(branch_a))
        self.assertTrue(vm.verify(branch_b))

    def test_detached_state_nested_mutations(self):
        vm = self.make_vm()
        st = vm.state(vm.root)
        st["pc"][0] = 99
        st["regs"][0][0] = 123
        st["regs"][1].append(456)
        st["mem"][0] = 789
        st["halted"][0] = True
        fresh = vm.state(vm.root)
        self.assertEqual(fresh["pc"], [0, 0])
        self.assertEqual(fresh["regs"], [[0, 0, 0, 0], [0, 0, 0, 0]])
        self.assertEqual(fresh["mem"], [0] * 16)
        self.assertEqual(fresh["halted"], [False, False])

    def test_second_user_program_bounded_counter(self):
        # Two threads each decrement a shared counter at mem[1] twice, adding to mem[0]
        # Safe when strictly serialized (mem[0]=4), let's verify a single-thread countdown sums 1+2+3=6
        sum_prog = [
            [["set", 0, 3], ["set", 1, 0], ["load", 2, 0], ["add", 2, 1],
             ["store", 2, 0], ["add", 1, 1], ["add", 0, -1], ["jnz", 0, 2], ["halt"]]
        ]
        # Computes 0 + 1 + 2 = 3 in mem[0]
        vm = self.make_vm("sum.db", sum_prog, [0] * 16, 3)
        res = vm.explore(vm.root, max_depth=64, max_states=200)
        self.assertEqual(res["status"], "safe")
        self.assertIsNone(res["node"])
        self.assertGreater(res["visited"], 10)

    def test_fresh_process_reopen_and_crash_durability(self):
        p = self.db_path("crash.db")
        writer = (
            "import os, sys; sys.path.insert(0, %r); from chronovm import VM; "
            "vm = VM.create(%r, [[['load',0,0],['add',0,1],['store',0,0],['halt']]], [0]*16, 1); "
            "c = vm.step(vm.root, 0); c = vm.step(c, 0); c = vm.step(c, 0); c = vm.step(c, 0); "
            "print(c, flush=True); os._exit(0)" % (str(REPO), str(p))
        )
        proc = subprocess.run([sys.executable, "-c", writer], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cid = proc.stdout.strip()
        reader = (
            "import json, sys; sys.path.insert(0, %r); from chronovm import VM; "
            "vm = VM(%r); out = {'valid': vm.verify(%r), 'mem0': vm.state(%r)['mem'][0]}; "
            "vm.close(); print(json.dumps(out))" % (str(REPO), str(p), cid, cid)
        )
        rproc = subprocess.run([sys.executable, "-c", reader], capture_output=True, text=True)
        self.assertEqual(rproc.returncode, 0, rproc.stderr)
        data = json.loads(rproc.stdout)
        self.assertTrue(data["valid"])
        self.assertEqual(data["mem0"], 1)

    def test_cli_end_to_end_and_error_handling(self):
        demo_db = self.db_path("demo.db")
        r = run_cli("demo", str(demo_db))
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["explore"]["status"], "fail")
        self.assertTrue(data["verified"]["failing"])
        self.assertTrue(data["verified"]["successful"])
        self.assertEqual(data["paths"]["failing"], [0, 1, 0, 1, 0, 1, 0, 1])
        self.assertEqual(data["paths"]["successful"], [0, 0, 0, 0, 1, 1, 1, 1])

        # Re-running demo on existing DB fails without destroying it
        r_dup = run_cli("demo", str(demo_db))
        self.assertNotEqual(r_dup.returncode, 0)
        self.assertNotIn("Traceback", r_dup.stderr)

        # inspect, verify (pass & fail), explore (unknown)
        r_ins = run_cli("inspect", str(demo_db), data["failing_node"])
        self.assertEqual(r_ins.returncode, 0)
        self.assertEqual(json.loads(r_ins.stdout)["mem"][0], 1)

        r_ver_ok = run_cli("verify", str(demo_db), data["successful_node"])
        self.assertEqual(r_ver_ok.returncode, 0)
        self.assertTrue(json.loads(r_ver_ok.stdout)["valid"])

        r_ver_bad = run_cli("verify", str(demo_db), "nonexistent")
        self.assertNotEqual(r_ver_bad.returncode, 0)
        self.assertFalse(json.loads(r_ver_bad.stdout)["valid"])

        r_exp = run_cli("explore", str(demo_db), data["root"], "--depth", "0", "--states", "10")
        self.assertEqual(r_exp.returncode, 0)
        self.assertEqual(json.loads(r_exp.stdout)["status"], "unknown")

        # init, step, parent
        prog_json = self.db_path("prog.json")
        prog_json.write_text(json.dumps({"program": [INC], "memory": [0] * 16, "expected": 1}), encoding="utf-8")
        custom_db = self.db_path("custom.db")
        r_init = run_cli("init", str(custom_db), str(prog_json))
        self.assertEqual(r_init.returncode, 0, r_init.stderr)
        root = json.loads(r_init.stdout)["root"]
        r_step = run_cli("step", str(custom_db), root, "0")
        self.assertEqual(r_step.returncode, 0)
        child = json.loads(r_step.stdout)["node"]
        r_par = run_cli("parent", str(custom_db), child)
        self.assertEqual(r_par.returncode, 0)
        self.assertEqual(json.loads(r_par.stdout)["parent"], root)

        # Error cases: no tracebacks, nonzero exits
        for bad_args in [
            ("inspect", str(self.db_path("missing.db")), "x"),
            ("step", str(custom_db), root, "9"),
            ("explore", str(custom_db), root, "--depth", "-1"),
            ("explore", str(custom_db), root, "--states", "0"),
            ("init", str(custom_db), str(prog_json)),
        ]:
            res = run_cli(*bad_args)
            self.assertNotEqual(res.returncode, 0, bad_args)
            self.assertNotIn("Traceback", res.stderr, bad_args)

    def test_closed_vm_and_fk_enforcement(self):
        vm = self.make_vm("fk.db")
        root = vm.root
        vm.close()
        vm.close()  # idempotent
        self.assertFalse(vm.verify(root))
        with self.assertRaises(ValueError):
            vm.state(root)
        with self.assertRaises(ValueError):
            vm.step(root, 0)
        with self.assertRaises(ValueError):
            vm.parent(root)
        conn = sqlite3.connect(str(self.db_path("fk.db")))
        conn.execute("PRAGMA foreign_keys = ON")
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO nodes VALUES ('orphan', 'nope', 0, '{}')")
        conn.close()


class _Closing:
    def __init__(self, obj):
        self.obj = obj

    def __enter__(self):
        return self.obj

    def __exit__(self, *_):
        self.obj.close()


if __name__ == "__main__":
    unittest.main()
