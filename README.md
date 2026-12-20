# ChronoVM

**Time-travel concurrency debugger & bounded model checker — in 297 readable lines of pure Python.**

[![CI](https://github.com/Kyzenkms/chronovm/actions/workflows/ci.yml/badge.svg)](https://github.com/Kyzenkms/chronovm/actions/workflows/ci.yml)
[![Sprint Count](https://img.shields.io/badge/Sprint-297%20%2F%20300%20lines-3fb950)](sprint_count.py)
[![Python](https://img.shields.io/badge/Python-3.11%2B%20stdlib%20only-3776AB)](chronovm.py)
[![Tests](https://img.shields.io/badge/Tests-42%20passing-3fb950)](tests/)
[![Differential Checks](https://img.shields.io/badge/Differential%20runs-40%2C000%20%280%20false%20verdicts%29-a371f7)](tests/test_differential.py)
[![Mutants](https://img.shields.io/badge/Mutants%20killed-12%20%2F%2012-d29922)](tests/)

**Discipline:** Code Olympics Winter Championship 2026 — **Sprint** (**v6**, `297 / 300` officially counted lines, `0` lines > 120 chars, `0` semicolons, `0` multi-imports, zero external dependencies).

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

Environment: Python 3.13.3 (AMD64), SQLite 3.49.1, Windows 11 (`Windows-11-10.0.26300-SP0`). Bounds: `max_depth=64`, `max_states=10000`, 5-run median (`time.perf_counter`, closed DB total bytes in KiB = bytes/1024). **Measured on v6 with full lineage & persisted-row verification enabled.**

| Program | Verdict | Full BFS | **POR + Sym** | Reduction | Time (Full → POR+Sym) | DB Size (Full → POR+Sym) |
|---|---|---:|---:|---:|---:|---:|
| `cas_leader_4t.json` (4T lock-free CAS) | `safe` | 5,265 | **56** | **-98.94%** | 299.77 → **16.96 ms** (17.7×) | 1,964.0 → **36.0 KiB** (54.6×) |
| `lost_update_4t.json` (4T data race) | `fail` | 9,681 | **153** | **-98.42%** | 515.92 → **23.50 ms** (22.0×) | 3,580.0 → **76.0 KiB** (47.1×) |
| `mutex_3t.json` (3T CAS spinlock) | `safe` | 1,659 | **90** | **-94.58%** | 83.73 → **19.01 ms** (4.4×) | 592.0 → **52.0 KiB** (11.4×) |
| `lost_update_3t.json` (3T data race) | `fail` | 533 | **46** | **-91.37%** | 34.62 → **15.49 ms** (2.2×) | 204.0 → **36.0 KiB** (5.7×) |
| `mutex_fixed.json` (2T CAS spinlock) | `safe` | 137 | **34** | **-75.18%** | 19.80 → **15.12 ms** | 68.0 → **32.0 KiB** |
| `lost_update.json` (2T data race) | `fail` | 41 | **15** | **-63.41%** | 15.02 → **14.79 ms** | 32.0 → **20.0 KiB** |
| `peterson.json` (Peterson's mutex) | `safe` | 333 | **195** | **-41.44%** | 25.33 → **21.43 ms** | 128.0 → **88.0 KiB** |
| `peterson_broken.json` (reordered bug) | `fail` | 602 | **364** | **-39.53%** | 34.71 → **26.40 ms** | 220.0 → **140.0 KiB** |
| `bounded_counter.json` (asymmetric) | `fail` | 159 | **97** | **-38.99%** | 21.34 → **19.53 ms** | 72.0 → **56.0 KiB** |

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

Every node ID is `sha256(canon([parent_id, tid, next_state]))` rooted at `sha256(canon([program, expected, init_state]))`. **`state()`, `verify()`, `trace()`, `step()`, and `explore()` never trust raw stored JSON blobs or hashes:** `state()` reconstructs via `_lineage()` from step 0, `_persist()` checks every persisted row after `INSERT OR IGNORE` (blocking poisoned pre-existing child rows even on `SAFE` returns), `step()` verifies the persisted node before returning it, `explore()` verifies the starting lineage on entry, every `fail` witness before returning it, and the root lineage again before returning `safe`.

## Verification Rigor (Zero Production Logic in Tests)

CI runs every commit across **Ubuntu & Windows × Python 3.11, 3.12, 3.13** (6 jobs): `sprint_count.py` (`297 / 300`), stdlib-only & `<= 120`-char & zero-semicolon check, full **42-test** suite, standalone `zipapp` `.pyz` build, and live CLI verification on `demo`, `peterson_broken.json`, and `cas_leader_4t.json`.

- **`tests/test_acceptance.py`** (`7/7`): unmodified original contract suite.
- **`tests/test_adversarial.py`** (`14/14`): bool rejections, 64-bit wrap, SQLite tampering & cycles, post-commit `os._exit(0)` crash durability, CLI error exit codes.
- **`tests/test_v2_innovations.py`** (`7/7`): `cas` semantics, spinlock proof, multi-thread POR, cycle proviso, conflict tracing, tampered trace rejection.
- **`tests/test_differential.py`** (`4/4`): **10,000 randomized 1–4 thread programs × 4 modes (40,000 runs)** against an independent exhaustive BFS reference + 200 end-to-end SQLite DB differential checks (**zero false `safe` or `fail` verdicts**).
- **`tests/test_mutations.py`** (`2/2`): classic protocol suite (`peterson`, `peterson_broken`, `mutex_3t`, `cas_leader_4t` with exact schedule replay) + **10 / 10 targeted code mutants killed**.
- **`tests/test_v6_integrity.py`** (`8/8`): regression tests for corrupted roots, corrupted `tid`/metadata/BLOB values, corrupted ancestors blocking untouched descendants, pre-existing corrupted child rows rejected by `step()` and all 4 `(por, sym)` modes of `explore()`, corrupted failure witnesses rejected before return, closed-DB `ValueError` on all methods, and **2 / 2 v6 integrity mutants killed** (**12 / 12 total mutants killed**).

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
| **ChronoVM** | **Persistent model checker** | **297 lines, stdlib only** | **Combines SQLite WAL+FULL+FK, SHA-256 replay-verified DAG (on every read/step/explore), `cas`, CFG-POR + cycle proviso, thread symmetry, and `WW`/`WR`/`RW` conflict tracing in one readable file** |

## Honest Limitations

- Deterministic 7-opcode register VM (`1–4` threads, `1–64` instructions/thread, `16` signed 64-bit memory slots); not a native OS debugger, live Python thread interceptor, or distributed model checker.
- `trace` tracks per-address last-writer / last-reader `WW`/`WR`/`RW` conflicts along one trace (not full lock-aware Lamport vector-clock happens-before).
- `--por` uses static CFG reachability (conservative; no dynamic DPOR sleep sets or wakeup trees); `--sym` groups only identical canonical thread code.
- `safe` checks terminal invariant `mem[0] == expected` only, not liveness or spin-loop termination.
- Single-writer SQLite only; SHA-256 detects corruption and partial tampering, not consistent rewriting of both `meta` and every hash.
- Crash durability test checks post-commit `os._exit(0)`, not physical power-loss durability.

## AI Disclosure

ChronoVM (`chronovm.py`), example JSON protocols, verification/differential/mutation test suites (`tests/`), SVG demos (`docs/`), CI workflow (`.github/workflows/ci.yml`), `README.md`, `EVIDENCE.md`, and `DEMO_SCRIPT.md` were developed with AI coding assistance during the Code Olympics Winter 2026 competition window. All code, line counts, differential proofs, mutation scores, demos, and benchmarks were executed and verified directly.
