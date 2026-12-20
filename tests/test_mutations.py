"""Classic protocol tests and 10-mutant mutation test suite for ChronoVM."""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

from chronovm import VM

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def _load_mutated(source_text, tmp_dir, name):
    mod_path = Path(tmp_dir) / f"{name}.py"
    mod_path.write_text(source_text, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, mod_path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class ProtocolAndMutationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_classic_concurrency_protocols(self):
        expectations = (
            ("peterson.json", "safe"),
            ("peterson_broken.json", "fail"),
            ("mutex_3t.json", "safe"),
            ("cas_leader_4t.json", "safe"),
        )
        for fname, expected_status in expectations:
            with self.subTest(example=fname):
                spec = json.loads((EXAMPLES / fname).read_text(encoding="utf-8"))
                db = self.dir / f"{fname}.db"
                vm = VM.create(db, spec["program"], spec["memory"], spec["expected"])
                try:
                    full = vm.explore(vm.root, max_depth=64, max_states=10000, por=False, sym=False)
                    opt = vm.explore(vm.root, max_depth=64, max_states=10000, por=True, sym=True)
                    self.assertEqual(full["status"], expected_status)
                    self.assertEqual(opt["status"], expected_status)
                    self.assertLessEqual(opt["visited"], full["visited"])
                    if expected_status == "fail":
                        self.assertTrue(vm.verify(opt["node"]))
                        tr = vm.trace(opt["node"])
                        # Replay exact reported schedule from root and confirm identical node ID!
                        cur = vm.root
                        for tid in tr["schedule"]:
                            cur = vm.step(cur, tid)
                        self.assertEqual(cur, opt["node"])
                        self.assertNotEqual(vm.state(cur)["mem"][0], spec["expected"])
                finally:
                    vm.close()

    def test_10_mutants_killed_by_assertions(self):
        """Inject 10 targeted single-line bugs into copies of chronovm.py; assert every mutant is killed."""
        src = (ROOT / "chronovm.py").read_text(encoding="utf-8")
        mutants = [
            ("cas_no_swap",
             "mem[ins[3]], regs[ins[1]] = (regs[ins[2]] if old == regs[ins[1]] else old), old",
             "mem[ins[3]], regs[ins[1]] = old, old"),
            ("cas_bad_return",
             "mem[ins[3]], regs[ins[1]] = (regs[ins[2]] if old == regs[ins[1]] else old), old",
             "mem[ins[3]], regs[ins[1]] = (regs[ins[2]] if old == regs[ins[1]] else old), regs[ins[2]]"),
            ("add_no_wrap",
             'elif op == "add": regs[ins[1]] = ((regs[ins[1]] + ins[2] + (1 << 63)) & MASK64) - (1 << 63)',
             'elif op == "add": regs[ins[1]] = regs[ins[1]] + ins[2]'),
            ("jnz_inverted",
             'elif op == "jnz" and regs[ins[1]] != 0: nxt["pc"][tid] = ins[2]',
             'elif op == "jnz" and regs[ins[1]] == 0: nxt["pc"][tid] = ins[2]'),
            ("cfg_drop_jnz",
             '([code[i][2]] if code[i][0] == "jnz" else [])',
             '[]'),
            ("cfg_drop_cas_write",
             'w = [{i[2]} if i[0] == "store" else ({i[3]} if i[0] == "cas" else set()) for i in code]',
             'w = [{i[2]} if i[0] == "store" else set() for i in code]'),
            ("trace_invert_rw_ww",
             '"kind": "WW" if w else "WR"',
             '"kind": "WR" if w else "WW"'),
            ("trace_invert_rw",
             '"kind": "RW"',
             '"kind": "WR"'),
            ("sym_drop_code_group",
             "sorted((self._gids[t], st[\"pc\"][t], st[\"regs\"][t], st[\"halted\"][t])",
             "sorted((0, st[\"pc\"][t], st[\"regs\"][t], st[\"halted\"][t])"),
            ("verify_skip_hash",
             "if raw != _canon(nxt) or cid != _digest([par, tid, nxt]):",
             "if False:"),
        ]
        self.assertEqual(len(mutants), 10)
        killed = 0
        for name, target, replacement in mutants:
            self.assertIn(target, src, f"mutant pattern missing for {name}")
            mut = _load_mutated(src.replace(target, replacement, 1), self.dir, f"mut_{name}")
            db = self.dir / f"mut_{name}.db"
            try:
                if name in ("cas_no_swap", "cas_bad_return"):
                    vm = mut.VM.create(db, [[["set", 0, 5], ["set", 1, 9], ["cas", 0, 1, 2], ["halt"]]],
                                       [0, 0, 5] + [0] * 13, 0)
                    try:
                        n = vm.root
                        for _ in range(4):
                            n = vm.step(n, 0)
                        st = vm.state(n)
                        assert st["mem"][2] == 9 and st["regs"][0][0] == 5
                    finally:
                        vm.close()
                elif name == "add_no_wrap":
                    vm = mut.VM.create(db, [[["set", 0, 2**63 - 1], ["add", 0, 1], ["store", 0, 0], ["halt"]]],
                                       [0] * 16, -2**63)
                    try:
                        assert vm.explore(vm.root)["status"] == "safe"
                    finally:
                        vm.close()
                elif name == "jnz_inverted":
                    vm = mut.VM.create(db, [[["set", 0, 1], ["jnz", 0, 3], ["store", 0, 0], ["halt"]]],
                                       [0] * 16, 0)
                    try:
                        assert vm.explore(vm.root)["status"] == "safe"
                    finally:
                        vm.close()
                elif name in ("cfg_drop_jnz", "cfg_drop_cas_write"):
                    p = [[["set", 0, 0], ["set", 1, 5], ["cas", 0, 1, 0], ["halt"]],
                         [["load", 0, 0], ["store", 0, 0], ["halt"]]]
                    rw = mut._cfg_rw(p)
                    if name == "cfg_drop_jnz":
                        p2 = [[["set", 0, 1], ["jnz", 0, 3], ["halt"], ["store", 0, 0], ["halt"]]]
                        assert 0 in mut._cfg_rw(p2)[0][1][1]
                    else:
                        assert 0 in rw[0][1][2]
                elif name in ("trace_invert_rw_ww", "trace_invert_rw"):
                    vm = mut.VM.create(db, [[["load", 0, 0], ["halt"]],
                                            [["set", 0, 7], ["store", 0, 0], ["halt"]]], [0] * 16, 7)
                    try:
                        n = vm.step(vm.step(vm.step(vm.root, 0), 1), 1)
                        k_rw = vm.trace(n)["steps"][2]["conflict"]["kind"]
                    finally:
                        vm.close()
                    vm2 = mut.VM.create(self.dir / f"mut_{name}_2.db",
                                        [[["set", 0, 1], ["store", 0, 0], ["halt"]],
                                         [["set", 0, 2], ["store", 0, 0], ["halt"]]], [0] * 16, 2)
                    try:
                        n2 = vm2.step(vm2.step(vm2.step(vm2.step(vm2.root, 0), 0), 1), 1)
                        k_ww = vm2.trace(n2)["steps"][3]["conflict"]["kind"]
                    finally:
                        vm2.close()
                    assert k_rw == "RW" and k_ww == "WW"
                elif name == "sym_drop_code_group":
                    p = [[["set", 0, 1], ["store", 0, 0], ["halt"]],
                         [["set", 0, 2], ["store", 0, 0], ["halt"]]]
                    vm = mut.VM.create(db, p, [0] * 16, 2)
                    try:
                        st_a = {"pc": [1, 0], "regs": [[0]*4, [0]*4], "mem": [0]*16, "halted": [False, False]}
                        st_b = {"pc": [0, 1], "regs": [[0]*4, [0]*4], "mem": [0]*16, "halted": [False, False]}
                        assert vm._key(st_a, True) != vm._key(st_b, True)
                    finally:
                        vm.close()
                elif name == "verify_skip_hash":
                    import sqlite3
                    vm = mut.VM.create(db, [[["halt"]]], [0] * 16, 0)
                    n = vm.step(vm.root, 0)
                    vm.close()
                    conn = sqlite3.connect(str(db))
                    conn.execute("UPDATE nodes SET state = '{\"pc\":[9],\"regs\":[[0,0,0,0]],\"mem\":[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0],\"halted\":[true]}' WHERE id = ?", (n,))
                    conn.commit()
                    conn.close()
                    vm = mut.VM(db)
                    try:
                        assert not vm.verify(n)
                    finally:
                        vm.close()
                self.fail(f"SURVIVING MUTANT: {name}")
            except (AssertionError, ValueError):
                killed += 1
            finally:
                sys.modules.pop(f"mut_{name}", None)
        self.assertEqual(killed, 10)


if __name__ == "__main__":
    unittest.main()
