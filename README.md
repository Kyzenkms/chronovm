# ChronoVM

**Time-travel concurrency debugger & bounded model checker — in 299 readable lines of pure Python.**

[![CI](https://github.com/Kyzenkms/chronovm/actions/workflows/ci.yml/badge.svg)](https://github.com/Kyzenkms/chronovm/actions/workflows/ci.yml)
[![Sprint Count](https://img.shields.io/badge/Sprint-299%20%2F%20300%20lines-3fb950)](sprint_count.py)
[![Python](https://img.shields.io/badge/Python-3.11%2B%20stdlib%20only-3776AB)](chronovm.py)
[![Differential Checks](https://img.shields.io/badge/Differential%20runs-40%2C000%20%280%20false%20verdicts%29-a371f7)](tests/test_differential.py)
[![Mutants](https://img.shields.io/badge/Mutants%20killed-10%20%2F%2010-d29922)](tests/test_mutations.py)

**Discipline:** Code Olympics Winter Championship 2026 — **Sprint** (`299 / 300` officially counted lines, `0` lines > 120 chars, `0` semicolons, `0` multi-imports, zero external dependencies).

ChronoVM stores every explored thread interleaving inside an immutable, **SHA-256 content-addressed SQLite execution tree (WAL + FULL + FK)** so you can **reproduce** concurrency bugs deterministically, **rewind and fork** alternate schedules, **verify** full root-to-node lineage against tampering, **inspect `WW`/`WR`/`RW` conflict traces with exact replayable schedules**, **prove classic protocols safe** (CAS spinlock, Peterson's mutex, 4-thread CAS leader election), and slash state-space explosion by **up to 98.94% / 54.6× smaller DB** via **CFG-independence Partial-Order Reduction (`--por`) + Thread-Symmetry Canonicalization (`--sym`)**.

![ChronoVM animated terminal demo](docs/demo.svg)

## Run in 10 Seconds (Clean Checkout)

```sh
python chronovm.py demo demo.db
python sprint_count.py
python -m unittest discover -s tests -v
```

`demo` creates a 2-thread lost-update program in `demo.db`, explores both passing (`[0,0,0,0,1,1,1,1]`) and failing (`[0,1,0,1,0,1,0,1]`) branches, verifies both SHA-256 lineages from root, compares Full BFS vs `--por` vs `--por --sym`, and reports exact conflict counts in one JSON payload. See [DEMO_SCRIPT.md](DEMO_SCRIPT.md) for the full 75-second live demo.

## State-Space Reduction (Real Verified Benchmarks)

![ChronoVM Full BFS vs POR+Symmetry chart](docs/benchmarks.svg)

Environment: Python 3.13.3 (AMD64), SQLite 3.49.1, Windows 11 (`Windows-11-10.0.26300-SP0`), `Intel64 Family 6 Model 151 Stepping 2`. Bounds: `max_depth=64`, `max_states=10000`, 5-run median (`time.perf_counter`, closed DB total bytes).

| Program | Verdict | Full BFS | **POR + Sym** | Reduction | Time (Full → POR+Sym) | DB Size (Full → POR+Sym) |
|---|---|---:|---:|---:|---:|---:|
| `cas_leader_4t.json` (4T lock-free CAS) | `safe` | 5,265 | **56** | **-98.94%** | 269.39 → **16.95 ms** (15.9×) | 2.01 MB → **36.9 KB** (54.6×) |
| `lost_update_4t.json` (4T data race) | `fail` | 9,681 | **153** | **-98.42%** | 478.77 → **26.19 ms** (18.3×) | 3.67 MB → **77.8 KB** (47.1×) |
| `mutex_3t.json` (3T CAS spinlock) | `safe` | 1,659 | **90** | **-94.58%** | 80.53 → **20.82 ms** (3.9×) | 606 KB → **53.2 KB** (11.4×) |
| `lost_update_3t.json` (3T data race) | `fail` | 533 | **46** | **-91.37%** | 36.54 → **16.86 ms** (2.2×) | 209 KB → **36.9 KB** (5.7×) |
| `mutex_fixed.json` (2T CAS spinlock) | `safe` | 137 | **34** | **-75.18%** | 21.33 → **18.13 ms** | 69.6 KB → **32.8 KB** |
| `lost_update.json` (2T data race) | `fail` | 41 | **15** | **-63.41%** | 15.32 → **14.02 ms** | 32.8 KB → **20.5 KB** |
| `peterson.json` (Peterson's mutex) | `safe` | 333 | **195** | **-41.44%** | 24.98 → **22.08 ms** | 131 KB → **90.1 KB** |
| `peterson_broken.json` (reordered bug) | `fail` | 602 | **364** | **-39.53%** | 37.15 → **27.63 ms** | 225 KB → **143 KB** |
| `bounded_counter.json` (asymmetric) | `fail` | 159 | **97** | **-38.99%** | 22.99 → **22.61 ms** | 73.7 KB → **57.3 KB** |

## Architecture

```mermaid
flowchart LR
    P["Program JSON (1-4 threads, 7 opcodes incl. cas)"] --> V["Strict Validator (no bool, 64-bit bounds)"]
    V --> CFG["Backward CFG Fixpoint (_cfg_rw)"]
    V --> SYM["Canonical Bytecode Groups (_gids)"]
    V --> DB["SQLite WAL + FULL + FK (SHA-256 DAG)"]
    CFG --> EXP["BFS Explorer (--por + cycle proviso, --sym orbit key)"]
    SYM --> EXP
    EXP --> DB
    DB --> LIN["Root-to-Node Replay Verifier (_lineage)"]
    LIN --> TR["Trace Renderer (delta + WW/WR/RW + schedule)"]
```

Every node ID is `sha256(canon([parent_id, tid, next_state]))` rooted at `sha256(canon([program, expected, init_state]))`. Neither `verify` nor `trace` trusts stored hashes or JSON blobs: `_lineage()` validates canonical metadata, checks for parent cycles, reconstructs the root, and deterministically replays every instruction from step 0.

## Verification Rigor (Zero Production Logic in Tests)

CI runs every commit across **Ubuntu & Windows × Python 3.11, 3.12, 3.13** (6 jobs): `sprint_count.py`, stdlib-only & `<= 120`-char check, full 34-test suite, standalone `zipapp` `.pyz` build, and live CLI verification on `demo`, `peterson_broken.json`, and `cas_leader_4t.json`.

- **`tests/test_acceptance.py`** (`7/7`): unmodified original contract suite.
- **`tests/test_adversarial.py`** (`14/14`): bool rejections, 64-bit wrap, SQLite tampering & cycles, post-commit `os._exit(0)` crash durability, CLI error exit codes.
- **`tests/test_v2_innovations.py`** (`7/7`): `cas` semantics, spinlock proof, multi-thread POR, cycle proviso, conflict tracing, tampered trace rejection.
- **`tests/test_differential.py`** (`4/4`): **10,000 randomized 1–4 thread programs × 4 modes (40,000 runs)** against an independent exhaustive BFS reference + 200 end-to-end SQLite DB differential checks (**zero false `safe` or `fail` verdicts**).
- **`tests/test_mutations.py`** (`2/2`): classic protocol suite (`peterson`, `peterson_broken`, `mutex_3t`, `cas_leader_4t` with exact schedule replay) + **10 / 10 targeted code mutants killed**.

Full raw evidence and methodology: [EVIDENCE.md](EVIDENCE.md) and [SPEC.md](SPEC.md).

## Copy-Paste Protocol Commands

```sh
# Prove classic Peterson's Mutual Exclusion SAFE
python chronovm.py init peterson.db examples/peterson.json
python chronovm.py explore peterson.db <ROOT> --depth 64 --states 10000 --por --sym

# Catch 1-line reordered Peterson's bug + WW/WR/RW conflict trace + replay schedule
python chronovm.py init pbroken.db examples/peterson_broken.json
python chronovm.py explore pbroken.db <ROOT> --depth 64 --states 10000 --por --sym
python chronovm.py trace pbroken.db <FAILING_NODE>
python chronovm.py verify pbroken.db <FAILING_NODE>

# 4-thread lock-free CAS leader election: 5,265 -> 56 states (-98.94%)
python chronovm.py init leader.db examples/cas_leader_4t.json
python chronovm.py explore leader.db <ROOT> --depth 64 --states 10000 --por --sym
```

## Prior Art & Differentiation

| System | Focus | Size / Dependencies | Key Difference vs ChronoVM |
|---|---|---|---|
| [SPIN](https://spinroot.com/) / [Harmony](https://harmony.cs.cornell.edu/) | Full model checkers | Large C/Python systems | Richer languages & liveness; no built-in SHA-256 SQLite time-travel DAG |
| [Coyote](https://microsoft.github.io/coyote/) / [Frontrun](https://github.com/lucaswiman/frontrun) | Runtime interleaving | Libraries / runtimes | Test real .NET/Python code; no persistent content-addressed proof tree |
| [rr](https://rr-project.org/) / [Antithesis](https://antithesis.com/) | Record/replay / fuzz | OS/hypervisor infra | Production binaries; heavy platform requirements |
| **ChronoVM** | **Persistent model checker** | **299 lines, stdlib only** | **Combines SQLite WAL+FULL+FK, SHA-256 replay-verified DAG, `cas`, CFG-POR + cycle proviso, thread symmetry, and `WW`/`WR`/`RW` conflict tracing in one readable file** |

## Honest Limitations

- Deterministic 7-opcode register VM (`1–4` threads, `1–64` instructions/thread, `16` signed 64-bit memory slots); not a native OS debugger, live Python thread interceptor, or distributed model checker.
- `trace` tracks per-address last-writer / last-reader `WW`/`WR`/`RW` conflicts along one trace (not full lock-aware Lamport vector-clock happens-before).
- `--por` uses static CFG reachability (conservative; no dynamic DPOR sleep sets or wakeup trees); `--sym` groups only identical canonical thread code.
- `safe` checks terminal invariant `mem[0] == expected` only, not liveness or spin-loop termination.
- Single-writer SQLite only; SHA-256 detects corruption and partial tampering, not consistent rewriting of both `meta` and every hash.
- Crash durability test checks post-commit `os._exit(0)`, not physical power-loss durability.

## AI Disclosure

ChronoVM (`chronovm.py`), example JSON protocols, verification/differential/mutation test suites (`tests/`), SVG demos (`docs/`), CI workflow (`.github/workflows/ci.yml`), `README.md`, `EVIDENCE.md`, and `DEMO_SCRIPT.md` were developed with AI coding assistance during the Code Olympics Winter 2026 competition window. All code, line counts, differential proofs, mutation scores, demos, and benchmarks were executed and verified directly.
