<div align="center">

# ChronoVM

**Stress real scripts. Find and replay failing schedules in concurrency models. 300 lines of standard-library Python.**

[![CI](https://github.com/Kyzenkms/chronovm/actions/workflows/ci.yml/badge.svg?style=flat-square)](https://github.com/Kyzenkms/chronovm/actions/workflows/ci.yml)
[![Sprint](https://img.shields.io/badge/sprint-300%20%2F%20300%20lines-2ea043?style=flat-square)](sprint_count.py)
[![Tests](https://img.shields.io/badge/tests-56%20passing-2ea043?style=flat-square)](tests/)
[![Dependencies](https://img.shields.io/badge/dependencies-none%20%28stdlib%29-0969da?style=flat-square)](chronovm.py)

[How to Run](#how-to-run) · [Build](https://github.com/Kyzenkms/chronovm/releases/tag/v1.0.0) · [Key Decisions](#key-decisions) · [Benchmarks](#benchmarks) · [Verification](#verification) · [AI Use](#ai-use)

<br />

<img src="docs/demo.svg" alt="ChronoVM animated terminal demo" width="820" />

</div>

<br />

ChronoVM executes 1–4 thread shared-memory programs into an immutable, **SHA-256 content-addressed SQLite DAG** (`WAL` · `FULL` · `FK`). You can **reproduce** any interleaving, **rewind and fork** alternate schedules, **verify** root-to-node integrity on every read/write/explore, **trace** `WW` / `WR` / `RW` conflicts with replayable schedules, and cut state-space explosion by **up to 98.94% (54.6× smaller DB)** with static **CFG-POR + thread-symmetry reduction**.

## Stress a real program

Use **stress** for an existing test or script and **check** for an exhaustive search of a small model within explicit bounds.

```sh
python chronovm.py stress --runs 20 --timeout 10 path/to/test.py
python chronovm.py stress --runs 5 --exec ./my-compiled-test
```

Pass ChronoVM options before the file or executable. Arguments after it go to the target. Run only trusted, repeatable tests. Each run has your permissions and repeats file, network and other side effects. The timeout is per immediate child process. Descendants can outlive it.

Python mode starts a fresh interpreter each time, adds the script directory to the import path and requests a scheduler yield before source lines in the entry script executed by new `threading` workers. Join workers before returning. Uncaught exceptions from joined threads propagate to the runner. Use explicit assertions or a failing exit code for wrong answers. Imported helpers, native code, the main thread and asyncio tasks receive no extra yields. Programs that replace tracing or thread exception hooks can bypass these checks.

With `--exec`, ChronoVM simply repeats the specified command without a shell or tracing. This works for a compiled C++ test or a Java invocation. In both modes stdout and stderr remain visible. Exit 3 indicates a nonzero target exit, 4 a timeout, 1 a launch error and 2 invalid options. Exit 0 means all trials returned zero. **Stress runs do not prove safety or support deterministic replay.**

### Try a lost update

Save this Python test as `race.py` outside the checkout. Compare `python race.py` with `python chronovm.py stress --runs 10 race.py`. The timing is nondeterministic. A failed assertion gives the actual count. Protect the read and write together with one shared lock and repeat.

```python
import threading
count = 0
def worker():
    global count
    for _ in range(100):
        old = count
        count = old + 1

workers = [threading.Thread(target=worker) for _ in range(2)]
for t in workers: t.start()
for t in workers: t.join()
assert count == 200, f"lost update: {count} of 200"
```

## Check a model in one command

Two workers see one ticket left. Both pass the availability check. One worker can decrement the count after the other has already sold the ticket. Can inventory go negative?

Run each command independently from the current source checkout. The first deliberately exits 3.

```sh
python chronovm.py check examples/ticket_broken.json --por --sym --db ticket.db
python chronovm.py check examples/ticket_fixed.json --por --sym
```

The broken model reaches **−1** instead of **0** in 28 visited states. The fixed model uses a single atomic compare-and-swap from 1 to 0. Its search finishes in 7 states. This checks final inventory only. A ticketing system also needs a separate guarantee that exactly one buyer gets a confirmation.

| Exit | Meaning | Action |
|---|---|---|
| 0 | safe | All reachable terminal states satisfy the expected value under this model. |
| 3 | fail | Read `trace.schedule` and `trace.steps` in stdout. |
| 4 | unknown | Raise `--depth` (default 32) or `--states` (default 10000) and repeat. |
| 1 / 2 | Input, database or usage error | Read stderr and correct the command. |

Only exit 0 should pass a CI job. The JSON report includes the root, status, visited count and failing node if found. Use a fresh `--db` filename to preserve the search. Without it the database is temporary. To see a saved failure as text, replace NODE with the report's node ID and run `python chronovm.py trace ticket.db NODE`. Existing nonempty files are protected.

### Write your own model

Copy [the fixed example](examples/ticket_fixed.json). Set `memory` to 16 signed 64-bit integers and `expected` to the required final value of slot 0. Each entry in `program` is one thread. Local registers 0–3 start at zero. Each instruction is atomic. End each thread with `["halt"]`.

| Instruction | Effect |
|---|---|
| `["set", r, n]` / `["add", r, n]` | Assign or add a signed integer with 64-bit wrap. |
| `["load", r, a]` / `["store", r, a]` | Read slot a into register r or write r to slot a. |
| `["jnz", r, i]` | Jump to zero-based instruction i if r is nonzero. |
| `["cas", r, s, a]` | If slot a equals r, write s to it. Always return the previous value in r. |

Run `python chronovm.py check my_model.json` for a full search within the limits. Add `--por --sym` for reduction. A safe result says nothing about termination or code outside the model. The older `explore` command retains its original exit convention.

## Discipline

**Code Olympics Winter Championship 2026 — Sprint** (`300 / 300` counted lines · `0` lines > 120 chars · `0` semicolons · `0` multi-imports · Python 3.11+ standard library only).

---

## How to Run

From a fresh clone with Python 3.11+:

```sh
git clone https://github.com/Kyzenkms/chronovm.git
cd chronovm
python chronovm.py demo demo.db
python sprint_count.py
python -m unittest discover -s tests -v
```

**Earlier v1.0.0 build** (predates `stress` and `check`, use the current source for these commands). Download [`chronovm.pyz`](https://github.com/Kyzenkms/chronovm/releases/tag/v1.0.0) (18 KB, SHA-256 `e1bab546084f905746b6f5ecd71b72b811559b9c34428347815101f5323905d6`) and run `python chronovm.pyz demo demo.db`.

`demo` creates a 2-thread lost-update program, walks both passing and failing branches, verifies both SHA-256 lineages from root, compares Full BFS against `--por` and `--por --sym`, and prints conflict counts in one JSON object.

<details>
<summary><b>Protocol examples</b> — Peterson's mutex, broken reorder, 4-thread CAS leader</summary>

```sh
# Check the final counter in the Peterson model
python chronovm.py init peterson.db examples/peterson.json
python chronovm.py explore peterson.db <ROOT> --depth 64 --states 10000 --por --sym

# Catch 1-line reordered Peterson's bug with WW / WR / RW conflict trace
python chronovm.py init pbroken.db examples/peterson_broken.json
python chronovm.py explore pbroken.db <ROOT> --depth 64 --states 10000 --por --sym
python chronovm.py trace pbroken.db <FAILING_NODE>
python chronovm.py verify pbroken.db <FAILING_NODE>

# 4-thread lock-free CAS leader election: 5,265 -> 56 states (-98.94%)
python chronovm.py init leader.db examples/cas_leader_4t.json
python chronovm.py explore leader.db <ROOT> --depth 64 --states 10000 --por --sym
```

</details>

Optional walkthrough script for live recording: [DEMO_SCRIPT.md](DEMO_SCRIPT.md).

---

## Benchmarks

<div align="center">
  <img src="docs/benchmarks.svg" alt="ChronoVM Full BFS vs POR+Symmetry benchmark chart" width="820" />
</div>

<sub>Measured with full lineage & persisted-row verification enabled · Python 3.13.3 (AMD64) · SQLite 3.49.1 · Windows 11 · `max_depth=64`, `max_states=10000` · 5-run median · closed DB total bytes in KiB (bytes / 1024).</sub>

| Protocol | Verdict | Full BFS | POR + Sym | Reduction | Time | DB Size |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: |
| `cas_leader_4t.json` | `safe` | 5,265 | **56** | **-98.94%** | 299.77 → **16.96 ms** | 1,964.0 → **36.0 KiB** |
| `lost_update_4t.json` | `fail` | 9,681 | **153** | **-98.42%** | 515.92 → **23.50 ms** | 3,580.0 → **76.0 KiB** |
| `mutex_3t.json` | `safe` | 1,659 | **90** | **-94.58%** | 83.73 → **19.01 ms** | 592.0 → **52.0 KiB** |
| `lost_update_3t.json` | `fail` | 533 | **46** | **-91.37%** | 34.62 → **15.49 ms** | 204.0 → **36.0 KiB** |
| `mutex_fixed.json` | `safe` | 137 | **34** | **-75.18%** | 19.80 → **15.12 ms** | 68.0 → **32.0 KiB** |
| `lost_update.json` | `fail` | 41 | **15** | **-63.41%** | 15.02 → **14.79 ms** | 32.0 → **20.0 KiB** |
| `peterson.json` | `safe` | 333 | **195** | **-41.44%** | 25.33 → **21.43 ms** | 128.0 → **88.0 KiB** |
| `peterson_broken.json` | `fail` | 602 | **364** | **-39.53%** | 34.71 → **26.40 ms** | 220.0 → **140.0 KiB** |
| `bounded_counter.json` | `fail` | 159 | **97** | **-38.99%** | 21.34 → **19.53 ms** | 72.0 → **56.0 KiB** |

---

## Key Decisions

```mermaid
flowchart LR
    A["Program JSON<br/>1-4T · 7 opcodes incl. cas"] --> B["Static Analysis<br/>CFG fixpoint · symmetry groups"]
    B --> C["BFS Explorer<br/>--por + cycle proviso · --sym"]
    C --> D["SQLite WAL + FULL + FK<br/>SHA-256 node DAG"]
    D --> E["Lineage Verifier<br/>replay from root · trace WW/WR/RW"]
```

- **Never trust stored state:** Every node ID is `sha256(canon([parent_id, tid, next_state]))`. `state()`, `verify()`, `trace()`, `step()`, and `explore()` reconstruct and replay from step 0 via `_lineage()` — corrupted roots, ancestors, metadata, BLOBs, or poisoned child rows raise `ValueError` instead of returning `safe` or an invalid witness.
- **Persistent verification:** `_persist()` verifies every `(parent, tid, state)` row after `INSERT OR IGNORE`, closing silent corruption across all 4 `(por, sym)` modes.
- **Sound reduction in minimal code:** Static backward CFG reachability (`_cfg_rw`) gives a conservative ample-set independence check with a BFS cycle proviso; `--sym` canonicalizes thread local states within identical bytecode groups.
- **Hardware-style atomics:** Signed 64-bit two's-complement arithmetic and atomic `cas` enable real spinlocks, Peterson's mutex, and lock-free leader election in 7 opcodes.

Full specification: [SPEC.md](SPEC.md) · Measurements & changelog: [EVIDENCE.md](EVIDENCE.md).

---

## Verification

Every push runs a **6-job CI matrix** (Ubuntu & Windows × Python 3.11, 3.12, 3.13): official `sprint_count.py`, stdlib-only / `<= 120`-char / zero-semicolon checks, all **56 unit tests**, standalone `zipapp` `.pyz` build, and live CLI protocol checks.

| Suite | Tests | Scope |
| :--- | :---: | :--- |
| [`test_stress.py`](tests/test_stress.py) | 8 | Real scripts, extra yields, arguments, exceptions, CLI exits, timeout, zipapp and external programs |
| [`test_check.py`](tests/test_check.py) | 6 | CI exits, replay, file protection and transaction rollback |
| [`test_acceptance.py`](tests/test_acceptance.py) | 7 | Unmodified original contract suite |
| [`test_adversarial.py`](tests/test_adversarial.py) | 14 | Bool rejection, 64-bit wrap, tampering/cycles, `os._exit(0)` crash durability, CLI exits |
| [`test_v2_innovations.py`](tests/test_v2_innovations.py) | 7 | `cas` semantics, spinlock proof, multi-thread POR, cycle proviso, conflict traces |
| [`test_differential.py`](tests/test_differential.py) | 4 | **40,000 runs** (10,000 random 1–4T programs × 4 modes) vs exhaustive BFS + 200 DB checks |
| [`test_mutations.py`](tests/test_mutations.py) | 2 | Classic protocols + **10 / 10** targeted code mutants killed |
| [`test_v6_integrity.py`](tests/test_v6_integrity.py) | 8 | Corrupted root/ancestor/child/witness/BLOB/closed-DB regressions + **2 / 2** integrity mutants killed |

---

## Prior Art

| System | Focus | Difference vs ChronoVM |
| :--- | :--- | :--- |
| [SPIN](https://spinroot.com/) / [Harmony](https://harmony.cs.cornell.edu/) | Full model checkers | Richer languages & liveness; no SHA-256 SQLite time-travel DAG |
| [Coyote](https://microsoft.github.io/coyote/) / [Frontrun](https://github.com/lucaswiman/frontrun) | Runtime interleaving | Test real .NET/Python code; no persistent content-addressed proof tree |
| [rr](https://rr-project.org/) / [Antithesis](https://antithesis.com/) | Record/replay & fuzz | Production binaries; heavy platform infrastructure |
| **ChronoVM** | **Persistent model checker** | **300 readable stdlib lines uniting SQLite WAL+FULL+FK, replay-verified SHA-256 DAG, `cas`, CFG-POR, symmetry, and `WW`/`WR`/`RW` tracing** |

---

## Limitations

- Deterministic 7-opcode register VM (`1–4` threads, `1–64` instructions/thread, `16` signed 64-bit memory slots); not a native OS debugger or live Python thread interceptor.
- `trace` tracks per-address last-writer / last-reader `WW` / `WR` / `RW` conflicts along one trace (not lock-aware Lamport vector-clock happens-before).
- `--por` uses conservative static CFG reachability (no dynamic DPOR sleep sets or wakeup trees); `--sym` groups only identical canonical thread bytecode.
- `safe` verifies terminal invariant `mem[0] == expected` only, not liveness or termination.
- Single-writer SQLite only; SHA-256 catches corruption and partial tampering, not consistent rewriting of both `meta` and every hash.
- Crash durability test checks post-commit `os._exit(0)`, not physical power-loss durability.

---

## AI Use

ChronoVM (`chronovm.py`), example JSON protocols, test suites (`tests/`), SVG visuals (`docs/`), CI workflow (`.github/workflows/ci.yml`), and documentation were developed with AI coding assistance during the Code Olympics Winter 2026 competition window. Timing and storage measurements are from v6. See Actions for checks on the current revision.

<div align="center"><sub>Code Olympics Winter Championship 2026 · Sprint Lane · Commit history tracks the full build window</sub></div>
