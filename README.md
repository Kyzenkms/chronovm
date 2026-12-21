# ChronoVM

![ChronoVM terminal demo](assets/hero-terminal.svg)

**Two buyers. One ticket. Can both win?**

ChronoVM checks possible thread interleavings within a small shared-memory model, finds the exact schedule that breaks it, and replays that failure step by step. It can also stress real Python scripts with extra thread switches.

> **Code Olympics Winter 2026 · Sprint** — 300 counted lines, one Python file, standard library only, 10 CLI commands, 56 tests.

[Download the Python build](https://raw.githubusercontent.com/Kyzenkms/chronovm/main/dist/chronovm.pyz) · [Demo video](assets/chronovm-terminal-demo.mp4) · [Demo script](docs/DEMO_SCRIPT.md) · [Evidence](docs/EVIDENCE.md) · [CI](https://github.com/Kyzenkms/chronovm/actions/workflows/ci.yml)

---

## The problem

![Ticket race](assets/ticket-race.svg)

Race bugs hide in timing. Run the program 100 times and it passes; run it once in production and inventory goes to **−1**. Normal testing samples schedules. ChronoVM explores them.

## The solution

![Architecture](assets/architecture.svg)

1. **Model** concurrent threads as small JSON programs, or point `stress` at a real Python script.
2. **Explore** interleavings with BFS, partial-order reduction (POR) and thread symmetry.
3. **Record** every state in SQLite with a SHA-256 lineage chain.
4. **Verdict:** `fail` with a replayable counterexample, `safe` within the model, or `unknown` if limits cut the search short.
5. **Replay** the failing schedule with conflict annotations (RW / WW / WR).

## Try it in 30 seconds

Python 3.11–3.13, no installs.

```sh
git clone https://github.com/Kyzenkms/chronovm.git
cd chronovm
python chronovm.py check examples/ticket_broken.json --por --sym
python chronovm.py check examples/ticket_fixed.json --por --sym
```

| Model | Verdict | Inventory | States visited | Exit |
|---|---|---:|---:|---:|
| Separate check + decrement | `fail` | −1 | 28 | 3 |
| Atomic compare-and-swap | `safe` | 0 | 7 | 0 |

Exit **3 is intentional** — it means ChronoVM found the bug. Inspect `trace.steps` in the JSON report: both buyers pass the availability check before either writes.

## Why it's fast

![Benchmark](assets/benchmark.svg)

POR skips schedules that cannot change the outcome; symmetry collapses identical threads. On the 4-thread CAS leader election: **5,265 → 56 states (−98.94%)**, same verdict.

## Commands

```text
check    prove / refute a model          stress   shake a real Python script
demo     built-in failing + safe demo    trace    replay a saved failure
init     create an execution database    step     advance one thread
explore  search from a saved state       inspect  show a stored state
parent   walk lineage backwards          verify   check hash lineage
```

```sh
python chronovm.py stress --runs 3 race.py     # flags before the script
python chronovm.py demo demo.db                 # fresh db name each run
python dist/chronovm.pyz demo demo.db           # packaged build
```

## Verify the checkout

```sh
python sprint_count.py                      # expect 300 / 300
python -m unittest discover -s tests -q     # expect 56 tests OK
```

## Honest limitations

- `check` proves properties **within the model**: 1–4 threads, 16 memory cells, final `mem[0]` condition. It does not prove termination, and a livelock/infinite loop can read `safe` on that condition.
- `stress` is a shake-out, not a proof. A clean run means no failure was observed; it can miss races and large loops can hit its timeout.
- Sequential-consistency interleavings only — no weak-memory model.
- Use trusted scripts with `stress`: each run repeats their side effects.

## AI use

ChatGPT and Codex were used to develop and revise the checker, write tests, investigate failures, package the CLI and prepare documentation. The test suite compares search strategies, injects defects and checks replay; see [Evidence](docs/EVIDENCE.md).
