# ChronoVM

**Two workers see one ticket left. Can both sell it?** ChronoVM finds the order of operations that drives inventory to −1. Replay the failure, then check the atomic fix.

[**Download the Python build**](https://raw.githubusercontent.com/Kyzenkms/chronovm/4473ca09038c5f9c71807c36f07d5bb288026f52/dist/chronovm.pyz) · [Replay walkthrough](DEMO_SCRIPT.md) · [Test results](EVIDENCE.md) · [CI runs](https://github.com/Kyzenkms/chronovm/actions/workflows/ci.yml)

## Discipline

**Code Olympics Winter 2026 · Sprint** — 300 counted lines in [one Python file](chronovm.py), standard library only. Stress real Python scripts or search small shared-memory models for a failing thread schedule.

## How to run

Use Python 3.11–3.13 with SQLite. No package installation is needed. From a fresh folder, run these commands individually. If your interpreter is named `python3`, use that throughout.

```sh
git clone https://github.com/Kyzenkms/chronovm.git
cd chronovm
python chronovm.py check examples/ticket_broken.json --por --sym
python chronovm.py check examples/ticket_fixed.json --por --sym
```

| Model | Expected verdict | Final inventory | States visited | Exit |
|---|---|---|---:|---:|
| Separate check and decrement | `fail` | −1 on the reported schedule | 28 | 3 |
| Atomic compare-and-swap | `safe` | 0 at every reachable terminal state | 7 | 0 |

**Exit 3 is intentional.** Look at `trace.steps` in the first report. Both workers pass the availability check before either writes. The model checks inventory only. Confirming which buyer got the ticket would require another property.

**Run a Python test twice** — `python chronovm.py stress --runs 2 tests/test_acceptance.py`. For a threaded example, try the [lost-update test](SPEC.md#try-a-lost-update). Use trusted scripts only, since each run repeats their side effects.

**Build only** — Download `chronovm.pyz` above and run `python chronovm.pyz demo demo.db` in a fresh folder. It creates a database with passing and failing schedules for a built-in counter example. Use a new database name on repeat runs.

**Verify the checkout** — Run `python sprint_count.py` and `python -m unittest discover -s tests -q`. Expect 300 counted lines and 56 passing tests.

## Key decisions

- **Real scripts and models answer different questions.** [Stress mode](SPEC.md#stress-a-real-program) adds scheduling opportunities in Python worker threads. A clean run means no observed failure. The model checker returns `unknown` if limits cut the search short without finding a failure. A `safe` verdict covers the final inventory condition, not termination.
- **Keep the failing schedule.** Pass `--db` to save a SQLite execution tree. ChronoVM replays the path from the root and checks the stored states and hashes before showing a trace.
- **Skip equivalent work.** Partial-order reduction and thread symmetry reduced the four-worker leader-election search from [5,265 states to 56](EVIDENCE.md) with the same verdict.

## AI use

We used ChatGPT and Codex to develop and revise the checker, write test cases, investigate failures, package the CLI and prepare documentation. The [test suite](tests/) compares search strategies, injects defects and checks replay. [Verification details](EVIDENCE.md) distinguish model tests from real-script trials.
