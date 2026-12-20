# ChronoVM

**Lane:** Code Olympics Winter 2026 — **Sprint** (`296 / 300` official counted source lines, Python 3.11+ standard library only, zero external runtime dependencies, zero lines over 120 characters).

ChronoVM is a persistent, deterministic schedule debugger and bounded model checker for concurrent shared-memory programs. It stores an immutable, SHA-256 content-addressed execution tree in SQLite so engineers can **reproduce** lost updates, **rewind and fork** alternate thread schedules, **verify** full lineage integrity from the reconstructed root, **inspect verified delta traces with `WW`/`WR`/`RW` conflict markers**, **prove mutex fixes safe** via atomic compare-and-swap (`cas`), and crush state-space explosion using **CFG-independence Partial-Order Reduction (`--por`) + Thread-Symmetry Reduction (`--sym`)** — achieving **98.42% fewer states and 18.28× speedup** on the 4-thread benchmark.

## What Changed From Baseline (Audit-Driven Engineering)

- **Real bug discovered and fixed in `trace()`**: Baseline v2 had inverted `WR`/`RW` conflict labels and overwrote writers on reads. ChronoVM v3 tracks per-address `last_w` and `last_r` sets and classifies `WW` (W→W), `WR` (W→R), and `RW` (R→W) accurately (verified by unit tests).
- **Upgraded POR from local-only to CFG-independence ample sets**: Precomputes per-`(thread, pc)` reachable shared memory read/write sets (`_cfg_rw`) and commutes local ops, shared reads with no reachable competing write, and writes/CAS with no reachable competing access — guarded by an explicit BFS cycle proviso (`key not in seen`).
- **Added Thread-Symmetry Reduction (`--sym`)**: Canonicalizes identical-code thread states strictly for the `seen` deduplication key while persisting real un-permuted `(parent, tid, state)` witness rows so `verify(node)` always replays real thread IDs.
- **Schema validation on `state()`**: Corrupted SQLite state JSON raises clean `ValueError` inside `state()`, `step()`, and `explore()`.
- **Large-scale independent differential proof**: Verified across **10,000 randomized 1–4 thread programs × 4 modes (40,000 runs)** against a separate exhaustive reference explorer plus 200 end-to-end SQLite DB differential checks — **zero false `safe` or false `fail` verdicts**.

## Live Demo Output (First 30 Seconds)

```text
$ python chronovm.py trace demo.db <FAILING_NODE>
 0  T0@0   load 0 0        
 1  T1@0   load 0 0        
 2  T0@1   add 0 1         r0:0->1
 3  T1@1   add 0 1         r0:0->1
 4  T0@2   store 0 0       mem[0]:0->1  <-- RW conflict mem[0] w/ T1
 5  T1@2   store 0 0       mem[0]:1->1  <-- WW conflict mem[0] w/ T0
 6  T0@3   halt            
 7  T1@3   halt            
RESULT: mem[0]=1 (exp 2) -> FAIL [2 conflicts]
```

## Ablation Benchmark (5-Run Median, `time.perf_counter`, Closed DB Total Bytes)

Environment: Python 3.13.3 (AMD64), SQLite 3.49.1, Windows 11 (`Windows-11-10.0.26300-SP0`), `Intel64 Family 6 Model 151 Stepping 2`. Bounds: `max_depth=64`, `max_states=10000`.

| Program | Mode | Verdict | Visited | Median (ms) | Max (ms) | DB Size |
|---|---|---|---:|---:|---:|---:|
| `lost_update.json` (2T) | Full BFS | `fail` | 41 | 15.32 | 16.07 | 32,768 B |
| `lost_update.json` (2T) | `--por` | `fail` | 30 | 15.20 | 16.63 | 28,672 B |
| `lost_update.json` (2T) | `--sym` | `fail` | 23 | 14.83 | 16.01 | 28,672 B |
| `lost_update.json` (2T) | **`--por --sym`** | `fail` | **15** (-63%) | **14.02** | 15.33 | **20,480 B** |
| `lost_update_3t.json` (3T) | Full BFS | `fail` | 533 | 36.54 | 148.50 | 208,896 B |
| `lost_update_3t.json` (3T) | `--por` | `fail` | 261 | 24.69 | 26.26 | 118,784 B |
| `lost_update_3t.json` (3T) | `--sym` | `fail` | 113 | 19.25 | 20.80 | 61,440 B |
| `lost_update_3t.json` (3T) | **`--por --sym`** | `fail` | **46** (-91%) | **16.86** | 21.18 | **36,864 B** |
| `lost_update_4t.json` (4T) | Full BFS | `fail` | 9,681 | 478.77 | 597.51 | 3,665,920 B |
| `lost_update_4t.json` (4T) | `--por` | `fail` | 3,184 | 186.92 | 302.07 | 1,216,512 B |
| `lost_update_4t.json` (4T) | `--sym` | `fail` | 583 | 52.02 | 53.89 | 241,664 B |
| `lost_update_4t.json` (4T) | **`--por --sym`** | `fail` | **153** (-98.4%) | **26.19** | 26.60 | **77,824 B** |
| `mutex_fixed.json` (2T `cas`) | Full BFS | `safe` | 137 | 21.33 | 23.69 | 69,632 B |
| `mutex_fixed.json` (2T `cas`) | **`--por --sym`** | `safe` | **34** (-75%) | **18.13** | 19.01 | **32,768 B** |
| `bounded_counter.json` (asym) | Full BFS | `fail` | 159 | 22.99 | 24.47 | 73,728 B |
| `bounded_counter.json` (asym) | **`--por --sym`** | `fail` | **97** (-39%) | **22.61** | 25.82 | **57,344 B** |

*(Note: `bounded_counter.json` has asymmetric thread code, so `--sym` safely yields zero reduction while `--por` reduces 39%.)*

## Prior Art & Differentiation

- [Harmony](https://harmony.cs.cornell.edu/), [SPIN](https://spinroot.com/), [Microsoft Coyote](https://microsoft.github.io/coyote/), [Frontrun](https://github.com/lucaswiman/frontrun), [dpor-concurrency-model-checker](https://github.com/Aly700/dpor-concurrency-model-checker), [rr](https://rr-project.org/), [Antithesis](https://antithesis.com/).

ChronoVM does **not** invent deterministic replay, CAS, POR, or symmetry reduction. Its contribution is combining persistent SQLite branching, replay-from-root integrity verification, atomic `cas` synchronization, CFG-independence POR, thread-symmetry reduction, and accurate `WW`/`WR`/`RW` conflict tracing inside **296 readable stdlib-only lines**.

## Quickstart Commands

```powershell
# 1. Two-thread lost-update demo (BFS + POR + POR+Sym + conflict count)
python chronovm.py demo demo.db

# 2. Human-readable verified conflict trace (--json for machine output)
python chronovm.py trace demo.db <FAILING_NODE>

# 3. Prove CAS spinlock fix safe (34 states vs 137 full BFS)
python chronovm.py init mutex.db examples/mutex_fixed.json
python chronovm.py explore mutex.db <ROOT_ID> --depth 64 --states 10000 --por --sym

# 4. Observe 98.4% reduction / 18.3x speedup on 4-thread lost update
python chronovm.py init lu4.db examples/lost_update_4t.json
python chronovm.py explore lu4.db <ROOT_ID> --depth 64 --states 10000
python chronovm.py explore lu4.db <ROOT_ID> --depth 64 --states 10000 --por --sym

# 5. Official Sprint counter & full 32-test suite (incl. 10,000-program differential proof)
python sprint_count.py
python -m unittest discover -s tests -v
```

## Honest Limitations

- Models a deterministic 7-opcode register VM (1–4 threads, 1–64 instructions/thread, 16 signed 64-bit memory slots), not native OS processes, Python threads, or distributed systems.
- `trace` annotates per-address last-writer / last-reader `WW`/`WR`/`RW` conflicts along one trace, not full Lamport vector-clock happens-before across locks (so lock-protected accesses can still display conflict markers).
- `--por` uses static per-`(thread, pc)` CFG reachability (conservative; no dynamic DPOR sleep sets or wakeup trees); `--sym` only groups threads with identical canonical code.
- `safe` checks terminal invariant `mem[0] == expected` only, not liveness or termination of spin loops.
- Single-writer SQLite only; SHA-256 content IDs detect corruption/partial tampering, not consistent rewriting of both `meta` and every hash.
- Crash durability test checks post-commit `os._exit(0)`, not physical power-loss durability.

## AI Disclosure

ChronoVM v1–v3 (`chronovm.py`), example JSON programs, adversarial/innovation/differential tests (`tests/test_adversarial.py`, `tests/test_v2_innovations.py`, `tests/test_differential.py`), `README.md`, and `EVIDENCE.md` were developed with AI assistance during the competition window and independently verified against unmodified `tests/test_acceptance.py` and official `sprint_count.py`.
