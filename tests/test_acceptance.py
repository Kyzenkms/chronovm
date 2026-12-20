"""External black-box contract tests; no production logic here."""
import tempfile
import unittest
from pathlib import Path

from chronovm import VM

INC = [["load", 0, 0], ["add", 0, 1], ["store", 0, 0], ["halt"]]


class Acceptance(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "vm.db"
        self.vm = VM.create(self.path, [INC, INC], [0] * 16, 2)
        self.addCleanup(lambda: self.vm.close())

    def run_schedule(self, schedule, node=None):
        node = self.vm.root if node is None else node
        for tid in schedule:
            node = self.vm.step(node, tid)
        return node

    def test_fork_replay_persistence(self):
        root = self.vm.root
        shared = self.vm.step(root, 0)
        self.assertEqual(shared, self.vm.step(root, 0))
        bad = self.run_schedule([1, 0, 1, 0, 1, 0, 1], shared)
        good = self.run_schedule([0, 0, 0, 1, 1, 1, 1], shared)
        self.assertNotEqual(bad, good)
        self.assertEqual(self.vm.state(bad)["mem"][0], 1)
        self.assertEqual(self.vm.state(good)["mem"][0], 2)
        self.assertEqual(self.vm.state(root)["mem"][0], 0)
        self.assertEqual(self.vm.parent(shared), root)
        self.assertIsNone(self.vm.parent(root))
        self.vm.close()
        self.vm = VM(self.path)
        self.assertEqual(self.vm.root, root)
        self.assertTrue(self.vm.verify(bad))
        self.assertTrue(self.vm.verify(good))
        self.assertEqual(self.vm.state(good)["halted"], [True, True])

    def test_search(self):
        r = self.vm.explore(self.vm.root)
        self.assertEqual(r["status"], "fail")
        self.assertTrue(self.vm.verify(r["node"]))
        self.assertEqual(self.vm.state(r["node"])["mem"][0], 1)
        self.assertEqual(self.vm.explore(self.vm.root, max_depth=0)["status"], "unknown")
        limited = self.vm.explore(self.vm.root, max_states=1)
        self.assertEqual(limited["status"], "unknown")
        self.assertLessEqual(limited["visited"], 1)

    def test_invalid_steps_and_detached_state(self):
        root = self.vm.root
        with self.assertRaises(ValueError):
            self.vm.step(root, -1)
        with self.assertRaises(ValueError):
            self.vm.step(root, True)
        with self.assertRaises(ValueError):
            self.vm.step("missing", 0)
        terminal = self.run_schedule([0] * 4)
        with self.assertRaises(ValueError):
            self.vm.step(terminal, 0)
        state = self.vm.state(root)
        state["mem"][0] = 999
        self.assertEqual(self.vm.state(root)["mem"][0], 0)
        self.assertFalse(self.vm.verify("missing"))

    def test_safe_from_terminal(self):
        good = self.run_schedule([0] * 4 + [1] * 4)
        self.assertEqual(self.vm.explore(good, max_depth=0)["status"], "safe")

    def test_single_thread_and_wrap(self):
        other = VM.create(Path(self.tmp.name) / "single.db",
                          [[["set", 0, 2**63-1], ["add", 0, 1],
                            ["store", 0, 0], ["halt"]]], [0]*16, -2**63)
        try:
            self.assertEqual(other.explore(other.root)["status"], "safe")
            node = other.root
            for _ in range(4):
                node = other.step(node, 0)
            self.assertEqual(other.state(node)["mem"][0], -2**63)
        finally:
            other.close()

    def test_validation(self):
        for i, program in enumerate([[[["wat"]]], [[["load", 4, 0], ["halt"]]],
                                     [[["jnz", 0, 9], ["halt"]]], [[]]]):
            with self.subTest(program=program), self.assertRaises(ValueError):
                VM.create(Path(self.tmp.name) / f"invalid{i}.db", program, [0]*16, 0)

    def test_existing_db_not_destroyed(self):
        root = self.vm.root
        with self.assertRaises(ValueError):
            VM.create(self.path, [INC], [0]*16, 1)
        self.assertEqual(self.vm.root, root)
        self.assertTrue(self.vm.verify(root))


if __name__ == "__main__":
    unittest.main()
