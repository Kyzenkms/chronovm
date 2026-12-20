"""Independent tests for ChronoVM v2 innovations: CAS, POR soundness, and conflict tracing."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from chronovm import VM

ROOT_DIR = Path(__file__).resolve().parent.parent
INC = [["load", 0, 0], ["add", 0, 1], ["store", 0, 0], ["halt"]]
SPIN_INC = [
    ["set", 1, 0], ["set", 2, 1], ["cas", 1, 2, 1], ["jnz", 1, 0],
    ["load", 0, 0], ["add", 0, 1], ["store", 0, 0],
    ["set", 2, 0], ["store", 2, 1], ["halt"],
]


class V2InnovationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_cas_semantics_and_validation(self):
        prog = [[
            ["set", 0, 5], ["set", 1, 9], ["cas", 0, 1, 2],
            ["set", 2, 7], ["cas", 2, 1, 2], ["halt"],
        ]]
        vm = VM.create(self.dir / "cas.db", prog, [0, 0, 5] + [0] * 13, 0)
        try:
            n = vm.root
            for _ in range(6):
                n = vm.step(n, 0)
            st = vm.state(n)
            self.assertEqual(st["mem"][2], 9)
            self.assertEqual(st["regs"][0][0], 5)
            self.assertEqual(st["regs"][0][2], 9)
            self.assertTrue(vm.verify(n))
        finally:
            vm.close()
        for bad in ([[["cas", 0, 1], ["halt"]]], [[["cas", 0, 4, 0], ["halt"]]],
                    [[["cas", True, 1, 0], ["halt"]]], [[["cas", 0, 1, 16], ["halt"]]]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                VM.create(self.dir / f"bad_{hash(str(bad))}.db", bad, [0] * 16, 0)

    def test_cas_spinlock_proves_lost_update_fixed(self):
        vm = VM.create(self.dir / "mutex.db", [SPIN_INC, SPIN_INC], [0] * 16, 2)
        try:
            full = vm.explore(vm.root, max_depth=64, max_states=10000, por=False)
            reduced = vm.explore(vm.root, max_depth=64, max_states=10000, por=True)
            self.assertEqual(full["status"], "safe")
            self.assertEqual(reduced["status"], "safe")
            self.assertLess(reduced["visited"], full["visited"])
        finally:
            vm.close()

    def test_por_soundness_and_reduction_multi_thread(self):
        for threads in (2, 3, 4):
            vm = VM.create(self.dir / f"lu_{threads}.db", [INC] * threads, [0] * 16, threads)
            try:
                full = vm.explore(vm.root, max_depth=32, max_states=10000, por=False)
                red = vm.explore(vm.root, max_depth=32, max_states=10000, por=True)
                self.assertEqual(full["status"], "fail")
                self.assertEqual(red["status"], "fail")
                self.assertTrue(vm.verify(red["node"]))
                self.assertNotEqual(vm.state(red["node"])["mem"][0], threads)
                self.assertLessEqual(red["visited"], full["visited"])
            finally:
                vm.close()

    def test_por_cycle_proviso_with_local_infinite_loop(self):
        # Thread 0 loops purely locally forever; Thread 1 writes mem[0] = 1 (violates expected=0).
        loop = [["set", 0, 1], ["jnz", 0, 0], ["halt"]]
        writer = [["set", 0, 1], ["store", 0, 0], ["halt"]]
        vm = VM.create(self.dir / "proviso.db", [loop, writer], [0] * 16, 0)
        try:
            # Terminal state unreachable (T0 never halts), so both full and POR must terminate safely (no hang).
            full = vm.explore(vm.root, max_depth=16, max_states=200, por=False)
            red = vm.explore(vm.root, max_depth=16, max_states=200, por=True)
            self.assertEqual(full["status"], "safe")
            self.assertEqual(red["status"], "safe")
        finally:
            vm.close()

    def test_trace_deltas_and_conflict_detection(self):
        vm = VM.create(self.dir / "trace.db", [INC, INC], [0] * 16, 2)
        try:
            bad = vm.root
            for tid in [0, 1, 0, 1, 0, 1, 0, 1]:
                bad = vm.step(bad, tid)
            info = vm.trace(bad)
            self.assertTrue(info["terminal"])
            self.assertEqual(info["mem0"], 1)
            self.assertEqual(info["expected"], 2)
            self.assertEqual(len(info["steps"]), 8)
            kinds = [s["conflict"]["kind"] for s in info["steps"] if s["conflict"]]
            # T0 load, T1 load, T0 store (RW), T1 store (WW)
            self.assertEqual(kinds, ["RW", "WW"])
            self.assertEqual(info["conflicts"], 2)
        finally:
            vm.close()

    def test_trace_on_tampered_node_rejected(self):
        import sqlite3
        db = self.dir / "tamper.db"
        vm = VM.create(db, [INC], [0] * 16, 1)
        n = vm.step(vm.root, 0)
        vm.close()
        conn = sqlite3.connect(str(db))
        conn.execute("UPDATE nodes SET state = '{}' WHERE id = ?", (n,))
        conn.commit()
        conn.close()
        vm = VM(db)
        try:
            self.assertFalse(vm.verify(n))
            with self.assertRaises(ValueError):
                vm.trace(n)
        finally:
            vm.close()

    def test_cli_trace_and_por_flags(self):
        db = self.dir / "cli_v2.db"
        demo = subprocess.run([sys.executable, str(ROOT_DIR / "chronovm.py"), "demo", str(db)],
                              capture_output=True, text=True, check=True)
        payload = json.loads(demo.stdout)
        self.assertIn("explore_por", payload)
        self.assertIn("conflicts", payload)
        self.assertEqual(payload["explore_por"]["status"], "fail")

        human = subprocess.run([sys.executable, str(ROOT_DIR / "chronovm.py"), "trace", str(db),
                                payload["failing_node"]], capture_output=True, text=True, check=True)
        self.assertIn("conflict mem[0]", human.stdout)
        self.assertIn("FAIL", human.stdout)

        as_json = subprocess.run([sys.executable, str(ROOT_DIR / "chronovm.py"), "trace", str(db),
                                  payload["failing_node"], "--json"], capture_output=True, text=True, check=True)
        parsed = json.loads(as_json.stdout)
        self.assertEqual(parsed["mem0"], 1)

        mutex_db = self.dir / "mutex_cli.db"
        init = subprocess.run([sys.executable, str(ROOT_DIR / "chronovm.py"), "init", str(mutex_db),
                               str(ROOT_DIR / "examples" / "mutex_fixed.json")],
                              capture_output=True, text=True, check=True)
        root = json.loads(init.stdout)["root"]
        exp = subprocess.run([sys.executable, str(ROOT_DIR / "chronovm.py"), "explore", str(mutex_db),
                              root, "--depth", "64", "--states", "10000", "--por"],
                             capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(exp.stdout)["status"], "safe")


if __name__ == "__main__":
    unittest.main()
