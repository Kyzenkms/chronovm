"""Exercise the public CLI across process boundaries."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from chronovm import _in_tx

ROOT = Path(__file__).resolve().parents[1]
BROKEN = ROOT / "examples/ticket_broken.json"
FIXED = ROOT / "examples/ticket_fixed.json"


class CheckCLI(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.cwd = Path(scratch.name)

    def cli(self, code, *args):
        proc = subprocess.run([sys.executable, ROOT / "chronovm.py", *args], cwd=self.cwd,
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)
        if code in (1, 2):
            self.assertTrue(proc.stderr)
            self.assertFalse(proc.stdout)
        else:
            return json.loads(proc.stdout)

    def test_persist_and_replay(self):
        report = self.cli(3, "check", BROKEN, "--db", "race.db", "--por", "--sym")
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["trace"]["mem0"], -1)
        self.assertEqual(report["trace"], self.cli(0, "trace", "race.db", report["node"], "--json"))
        node = report["root"]
        for tid in report["trace"]["schedule"]:
            node = self.cli(0, "step", "race.db", node, str(tid))["node"]
        self.assertEqual(node, report["node"])

    def test_fixed(self):
        for flags in [(), ("--por",), ("--sym",), ("--por", "--sym")]:
            result = self.cli(0, "check", FIXED, *flags)
            self.assertEqual(result["status"], "safe")
            self.assertIsNone(result["trace"])
        self.assertFalse(list(self.cwd.iterdir()))

    def test_cutoffs(self):
        for flag, limit in [("--depth", "0"), ("--states", "1")]:
            result = self.cli(4, "check", BROKEN, flag, limit)
            self.assertEqual(result["status"], "unknown")
            self.assertIsNone(result["trace"])

    def test_invalid(self):
        (self.cwd / "bad.json").write_text("null")
        self.cli(1, "check", "bad.json")
        self.cli(2, "check", FIXED, "--states", "0", "--db", "bad.db")
        self.assertFalse((self.cwd / "bad.db").exists())

    def test_keep_evidence(self):
        self.cli(3, "check", BROKEN, "--db", "keep.db")
        before = (self.cwd / "keep.db").read_bytes()
        self.cli(1, "check", FIXED, "--db", "keep.db")
        self.assertEqual(before, (self.cwd / "keep.db").read_bytes())

    def test_atomic_rollback(self):
        db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(db.close)
        db.execute("CREATE TABLE t (n INTEGER PRIMARY KEY)")
        with self.assertRaises(sqlite3.IntegrityError):
            _in_tx(db, [("INSERT INTO t VALUES (?)", [(1,), (1,)])])
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("SELECT * FROM t").fetchall(), [])
