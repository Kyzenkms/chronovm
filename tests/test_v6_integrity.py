"""v6 integrity regression tests: ensure corrupted DBs never yield SAFE, valid steps, or witnesses."""

import importlib.util
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from chronovm import VM

REPO = Path(__file__).resolve().parent.parent
CLI = [sys.executable, str(REPO / "chronovm.py")]
INC = [["load", 0, 0], ["add", 0, 1], ["store", 0, 0], ["halt"]]


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _sql(path, stmt, params=()):
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(stmt, params)
        conn.commit()
    finally:
        conn.close()


def _cli(*args):
    return subprocess.run(CLI + list(args), capture_output=True, text=True, cwd=str(REPO))


def _load_mutated(source_text, tmp_dir, name):
    mod_path = Path(tmp_dir) / f"{name}.py"
    mod_path.write_text(source_text, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, mod_path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class V6IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def _make(self, name, prog, expected, mem=None):
        p = self.dir / name
        vm = VM.create(p, prog, [0] * 16 if mem is None else mem, expected)
        self.addCleanup(vm.close)
        return p, vm

    def test_corrupted_root_rejected_by_all_methods_never_safe(self):
        # Single-thread program that would otherwise be SAFE.
        # Tamper root state to valid JSON with matching schema, wrong mem[0].
        p, vm = self._make("root_bad.db", [[["halt"]]], 0)
        root = vm.root
        bad_root = _canon({"pc": [0], "regs": [[0, 0, 0, 0]], "mem": [42] + [0] * 15, "halted": [False]})
        vm.close()
        _sql(p, "UPDATE nodes SET state = ? WHERE id = ?", (bad_root, root))

        vm2 = VM(p)
        self.addCleanup(vm2.close)
        self.assertFalse(vm2.verify(root))
        for fn in (
            lambda: vm2.state(root),
            lambda: vm2.step(root, 0),
            lambda: vm2.explore(root),
            lambda: vm2.explore(root, por=True, sym=True),
            lambda: vm2.trace(root),
        ):
            with self.assertRaises(ValueError):
                fn()

        # Also check CLI exits nonzero without traceback on all read/explore commands.
        for args in (
            ("inspect", str(p), root),
            ("step", str(p), root, "0"),
            ("explore", str(p), root),
            ("trace", str(p), root),
            ("verify", str(p), root),
        ):
            r = _cli(*args)
            self.assertNotEqual(r.returncode, 0, args)
            self.assertNotIn("Traceback", r.stderr, args)

    def test_corrupted_root_tid_parent_and_meta_types(self):
        p, vm = self._make("root_tid.db", [[["halt"]]], 0)
        root = vm.root
        vm.close()
        _sql(p, "UPDATE nodes SET tid = 0 WHERE id = ?", (root,))
        vm2 = VM(p)
        self.addCleanup(vm2.close)
        self.assertFalse(vm2.verify(root))
        with self.assertRaises(ValueError):
            vm2.explore(root)

        # Tampered meta.expected after open must block state/step/explore/trace.
        p2, vmo = self._make("meta_after.db", [[["halt"]]], 0)
        r2 = vmo.root
        _sql(p2, "UPDATE meta SET value = '99' WHERE key = 'expected'")
        self.assertFalse(vmo.verify(r2))
        for fn in (lambda: vmo.state(r2), lambda: vmo.step(r2, 0), lambda: vmo.explore(r2), lambda: vmo.trace(r2)):
            with self.assertRaises(ValueError):
                fn()

        # Non-string meta value (SQLite BLOB bypasses TEXT affinity) must raise ValueError cleanly (not TypeError).
        p3, vm3 = self._make("meta_blob.db", [[["halt"]]], 0)
        vm3.close()
        _sql(p3, "UPDATE meta SET value = X'30' WHERE key = 'expected'")
        with self.assertRaises(ValueError):
            vm3b = VM(p3)
            vm3b.close()

        # Corrupted meta.root on disk must fail verify/state/explore.
        p4, vm4 = self._make("meta_root.db", [[["halt"]]], 0)
        r4 = vm4.root
        vm4.close()
        _sql(p4, "UPDATE meta SET value = 'deadbeef' WHERE key = 'root'")
        vm4b = VM(p4)
        self.addCleanup(vm4b.close)
        self.assertFalse(vm4b.verify(r4))
        with self.assertRaises(ValueError):
            vm4b.state(r4)
        with self.assertRaises(ValueError):
            vm4b.explore(r4)

    def test_corrupted_ancestor_blocks_untouched_descendant(self):
        # Root is valid, c2 row itself is untouched, only ancestor c1 is tampered.
        p, vm = self._make("anc.db", [INC], 1)
        c1 = vm.step(vm.root, 0)
        c2 = vm.step(c1, 0)
        bad_c1 = _canon({"pc": [1], "regs": [[99, 0, 0, 0]], "mem": [0] * 16, "halted": [False]})
        vm.close()
        _sql(p, "UPDATE nodes SET state = ? WHERE id = ?", (bad_c1, c1))

        vm2 = VM(p)
        self.addCleanup(vm2.close)
        self.assertFalse(vm2.verify(c2))
        for fn in (
            lambda: vm2.state(c2),
            lambda: vm2.step(c2, 0),
            lambda: vm2.explore(c2),
            lambda: vm2.trace(c2),
        ):
            with self.assertRaises(ValueError):
                fn()

    def test_corrupted_existing_child_row_rejected_by_step_and_safe_explore(self):
        # Root is 100% clean, pre-existing child row has matching id with tampered state.
        p, vm = self._make("child_safe.db", [INC], 1)
        root = vm.root
        c1 = vm.step(root, 0)
        bad_c1 = _canon({"pc": [1], "regs": [[777, 0, 0, 0]], "mem": [0] * 16, "halted": [False]})
        vm.close()
        _sql(p, "UPDATE nodes SET state = ? WHERE id = ?", (bad_c1, c1))

        vm2 = VM(p)
        self.addCleanup(vm2.close)
        self.assertTrue(vm2.verify(root))
        self.assertFalse(vm2.verify(c1))
        # step() MUST NOT return the poisoned existing row.
        with self.assertRaises(ValueError):
            vm2.step(root, 0)
        # explore() MUST NOT ignore the poisoned child via INSERT OR IGNORE and return SAFE.
        for por in (False, True):
            for sym in (False, True):
                with self.subTest(por=por, sym=sym), self.assertRaises(ValueError):
                    vm2.explore(root, por=por, sym=sym)

    def test_corrupted_existing_child_tid_rejected(self):
        p, vm = self._make("child_tid.db", [INC, INC], 2)
        root = vm.root
        c1 = vm.step(root, 0)
        vm.close()
        _sql(p, "UPDATE nodes SET tid = 1 WHERE id = ?", (c1,))
        vm2 = VM(p)
        self.addCleanup(vm2.close)
        with self.assertRaises(ValueError):
            vm2.step(root, 0)
        with self.assertRaises(ValueError):
            vm2.explore(root)

    def test_corrupted_failure_witness_rejected_by_explore(self):
        # First find the legitimate failing witness for lost update, then tamper ONLY that witness row.
        p, vm = self._make("bad_witness.db", [INC, INC], 2)
        root = vm.root
        res = vm.explore(root)
        self.assertEqual(res["status"], "fail")
        bad_node = res["node"]
        self.assertTrue(vm.verify(bad_node))
        poisoned = _canon({"pc": [4, 4], "regs": [[0] * 4, [0] * 4], "mem": [99] + [0] * 15, "halted": [True, True]})
        vm.close()
        _sql(p, "UPDATE nodes SET state = ? WHERE id = ?", (poisoned, bad_node))

        vm2 = VM(p)
        self.addCleanup(vm2.close)
        self.assertTrue(vm2.verify(root))
        self.assertFalse(vm2.verify(bad_node))
        with self.assertRaises(ValueError):
            vm2.explore(root)
        with self.assertRaises(ValueError):
            vm2.trace(bad_node)

    def test_closed_vm_raises_value_error_on_all_methods(self):
        p, vm = self._make("closed.db", [INC], 1)
        root = vm.root
        vm.close()
        self.assertFalse(vm.verify(root))
        for fn in (
            lambda: vm.state(root),
            lambda: vm.step(root, 0),
            lambda: vm.explore(root),
            lambda: vm.trace(root),
            lambda: vm.parent(root),
        ):
            with self.assertRaises(ValueError):
                fn()

    def test_integrity_mutants_killed(self):
        # Prove these tests catch reverting state() to raw JSON or skipping _persist row checks.
        src = (REPO / "chronovm.py").read_text(encoding="utf-8")
        mutants = [
            (
                "state_bypass_lineage",
                "def state(self, node): return self._lineage(node)[2]",
                'def state(self, node): return json.loads(self._row("state", node)[0])',
            ),
            (
                "persist_skip_row_check",
                'if self._row("parent,tid,state", nid) != (par, tid, raw): raise ValueError(f"corrupt node: {nid!r}")',
                "pass",
            ),
        ]
        for name, target, replacement in mutants:
            self.assertIn(target, src)
            mut = _load_mutated(src.replace(target, replacement, 1), self.dir, f"v6mut_{name}")
            try:
                p = self.dir / f"{name}.db"
                if name == "state_bypass_lineage":
                    vm = mut.VM.create(p, [[["halt"]]], [0] * 16, 0)
                    r = vm.root
                    vm.close()
                    _sql(p, "UPDATE nodes SET state = ? WHERE id = ?",
                         (_canon({"pc": [0], "regs": [[0] * 4], "mem": [42] + [0] * 15, "halted": [False]}), r))
                    vm2 = mut.VM(p)
                    try:
                        with self.assertRaises(ValueError):
                            vm2.explore(r)
                    finally:
                        vm2.close()
                else:
                    vm = mut.VM.create(p, [INC], [0] * 16, 1)
                    r = vm.root
                    c1 = vm.step(r, 0)
                    vm.close()
                    _sql(p, "UPDATE nodes SET state = ? WHERE id = ?",
                         (_canon({"pc": [1], "regs": [[777, 0, 0, 0]], "mem": [0] * 16, "halted": [False]}), c1))
                    vm2 = mut.VM(p)
                    try:
                        with self.assertRaises(ValueError):
                            vm2.step(r, 0)
                    finally:
                        vm2.close()
                self.fail(f"SURVIVING INTEGRITY MUTANT: {name}")
            except AssertionError:
                pass
            finally:
                sys.modules.pop(f"v6mut_{name}", None)


if __name__ == "__main__":
    unittest.main()
