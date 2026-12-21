"""Run real Python files in fresh interpreters, without a VM input model."""
import subprocess
import sys
import tempfile
import unittest
import zipapp
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "chronovm.py"


class StressCLI(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.script = self.root / "test worker.py"

    def run_target(self, source, code, *options, app=SOURCE, args=()):
        self.script.write_text(source, encoding="utf-8")
        result = subprocess.run([sys.executable, app, "stress", *options, self.script.name, *args],
                                capture_output=True, cwd=self.root, timeout=25, text=True)
        self.assertEqual(code, result.returncode, result.stderr)
        return result

    def test_script_arguments_and_sibling_import(self):
        (self.root / "helper.py").write_text("value = 17")
        result = self.run_target("import sys, helper\nprint(helper.value, sys.argv[1])", 0,
                                 "--runs", "3", args=["--user-option"])
        self.assertEqual(result.stdout.splitlines(), ["17 --user-option"] * 3)
        self.assertIn("stress 3/3", result.stderr)
        self.assertNotIn("safe", result.stderr.lower())

    def test_assertion_in_thread(self):
        result = self.run_target("""import threading
def worker():
    raise AssertionError("bad inventory")
t = threading.Thread(target=worker)
t.start()
t.join()
""", 3)
        self.assertIn("bad inventory", result.stderr)
        self.assertNotIn("stress 2/", result.stderr)

    def test_failure_stops_at_first_run(self):
        result = self.run_target("raise SystemExit(17)", 3, "--runs", "3")
        self.assertNotIn("stress 2/", result.stderr)

    def test_timeout(self):
        result = self.run_target("import time\ntime.sleep(20)", 4, "--timeout", "1")
        self.assertIn("timeout", result.stderr)

    def test_invalid_budget(self):
        self.run_target("raise AssertionError()", 2, "--runs", "0")

    def test_zipapp_injects_yields(self):
        pkg = self.root / "package"
        pkg.mkdir()
        (pkg / "__main__.py").write_bytes(SOURCE.read_bytes())
        app = self.root / "check.pyz"
        zipapp.create_archive(pkg, app)
        result = self.run_target("""import threading, time
calls = []
time.sleep = calls.append
def worker():
    value = 1
    value += 1
t = threading.Thread(target=worker)
t.start()
t.join()
assert 0 in calls
print("yielded")
""", 0, "--runs", "1", app=app)
        self.assertIn("yielded", result.stdout)

    def test_external_program(self):
        cmd = [sys.executable, SOURCE, "stress", "--runs", "2", "--exec", sys.executable, "-c", "print(42)"]
        run = subprocess.run(cmd, cwd=self.root, capture_output=True, text=True, timeout=20)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.splitlines(), ["42", "42"])

    def test_thread_error_with_clean_main_exit(self):
        result = self.run_target("""import threading
t = threading.Thread(target=lambda: 1 / 0)
t.start()
t.join()
raise SystemExit(0)
""", 3)
        self.assertIn("ZeroDivisionError", result.stderr)
