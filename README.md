# ChronoVM

**Lane:** Code Olympics Winter 2026 — **Sprint** (`299 / 300` official counted source lines, Python 3.11+ standard library only, zero external runtime dependencies, zero lines over 120 characters, zero semicolons, zero `lambda` assignments).

ChronoVM is a persistent, deterministic schedule debugger and bounded model checker for concurrent shared-memory programs. It stores an immutable, SHA-256 content-addressed execution tree in SQLite so engineers can **reproduce** concurrency bugs, **rewind and fork** alternate thread schedules, **verify** full lineage integrity from the reconstructed root, **inspect verified delta traces with `WW`/`WR`/`RW` conflict markers and exact replay schedules**, **prove classic mutual-exclusion and lock-free protocols safe** (`cas` spinlock, Peterson's algorithm, 4-thread CAS leader election), and slash state-space explosion by **up to 98.94% / 54.6× smaller DB** using **CFG-independence Partial-Order Reduction (`--por`) + Thread-Symmetry Reduction (`--sym`)**.

## Headline Verified Benchmarks (5-Run Median, `time.perf_counter`, Closed DB Total Bytes)

Environment: Python 3.13.3 (AMD64), SQLite 3.49.1, Windows 11 (`Windows-11-10.0.26300-SP0`), `Intel64 Family 6 Model 151 Stepping 2`. Bounds: `max_depth=64`, `max_states=10000`.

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

## Live Trace Example — Reordered Peterson's Algorithm (`peterson_broken.json`)

Swapping `store flag; store turn` to `store turn; store flag` breaks mutual exclusion. ChronoVM automatically finds the failing interleaving, prints every register/memory delta, marks `WW`/`WR`/`RW` conflicts, and emits a replayable `schedule=[...]`:

```text
 0  T0@0   set 1 1         r1:0->1
 ...
 3  T0@1   store 1 3       mem[3]:0->1
 4  T1@2   store 3 3       mem[3]:1->0  <-- WW conflict mem[3] w/ T0
 5  T1@3   store 1 2       mem[2]:0->1
 ...
 9  T0@2   store 1 1       mem[1]:0->1  <-- RW conflict mem[1] w/ T1
10  T0@3   load 2 2        r2:0->1      <-- WR conflict mem[2] w/ T1
12  T0@6   load 2 3        r2:1->0      <-- WR conflict mem[3] w/ T1
 ...
18  T0@10  store 0 0       mem[0]:0->1  <-- RW conflict mem[0] w/ T1
22  T1@12  store 0 0       mem[0]:1->1  <-- WW conflict mem[0] w/ T0
RESULT: mem[0]=1 (exp 2) -> FAIL [7 conflicts] schedule=[0,1,1,0,1,1,1,1,1,0,0,0,0,0,0,0,1,1,0,0,0,0,1,1,1,1]
```

## Verification Rigor (Zero Production Logic in Tests)

- **`tests/test_acceptance.py`** (`7/7`): unmodified original contract suite.
- **`tests/test_adversarial.py`** (`14/14`): bool rejections, 64-bit wrap, SQLite tampering & cycles, crash durability (`os._exit(0)`), CLI error exit codes.
- **`tests/test_v2_innovations.py`** (`7/7`): `cas` semantics, spinlock proof, multi-thread POR, cycle proviso, conflict tracing, tampered trace rejection.
- **`tests/test_differential.py`** (`4/4`): **10,000 randomized 1–4 thread programs × 4 modes (40,000 runs)** against an independent exhaustive BFS reference + 200 end-to-end SQLite DB differential checks (**zero false `safe` or `fail` verdicts**).
- **`tests/test_mutations.py`** (`2/2`): classic protocol suite (`peterson`, `peterson_broken`, `mutex_3t`, `cas_leader_4t` with exact schedule replay check) + **10 / 10 targeted code mutants killed**.

## Quickstart Commands

See [DEMO_SCRIPT.md](DEMO_SCRIPT.md) for the 75-second live demo script.

```powershell
# 1. Official Sprint line counter & full test suite
python sprint_count.py
python -m unittest discover -s tests -v

# 2. Lost-update demo (BFS + POR + POR+Sym + verified conflict trace)
python chronovm.py demo demo.db
python chronovm.py trace demo.db <FAILING_NODE>

# 3. Classic mutual exclusion & lock-free CAS protocols
python chronovm.py init peterson.db examples/peterson.json
python chronovm.py explore peterson.db <ROOT> --depth 64 --states 10000 --por --sym

python chronovm.py init pbroken.db examples/peterson_broken.json
python chronovm.py explore pbroken.db <ROOT> --depth 64 --states 10000 --por --sym
python chronovm.py trace pbroken.db <FAILING_NODE>

python chronovm.py init leader.db examples/cas_leader_4t.json
python chronovm.py explore leader.db <ROOT> --depth 64 --states 10000 --por --sym
```

## Architecture & Prior Art

- **Prior art:** [Harmony](https://harmony.cs.cornell.edu/), [SPIN](https://spinroot.com/), [Microsoft Coyote](https://microsoft.github.io/coyote/), [Frontrun](https://github.com/lucaswiman/frontrun), [dpor-concurrency-model-checker](https://github.com/Aly700/dpor-concurrency-model-checker), [rr](https://rr-project.org/), [Antithesis](https://antithesis.com/).
- **Differentiation:** Combines SQLite WAL+FULL+FK persistence, SHA-256 content-addressed DAG with replay-from-root integrity verification, hardware-style `cas`, static CFG-independence ample-set POR with BFS cycle proviso, thread-symmetry canonicalization, and accurate `WW`/`WR`/`RW` conflict tracing with replayable schedules in **299 readable stdlib-only lines**.

## Honest Limitations

- Deterministic 7-opcode register VM (1–4 threads, 1–64 instructions/thread, 16 signed 64-bit memory slots); not a native OS process debugger, Python thread interceptor, or distributed model checker.
- `trace` tracks per-address last-writer / last-reader `WW`/`WR`/`RW` conflicts along one trace (not full lock-aware Lamport vector-clock happens-before).
- `--por` uses static CFG reachability (conservative; no dynamic DPOR sleep sets or wakeup trees); `--sym` groups only identical canonical thread code.
- `safe` checks terminal invariant `mem[0] == expected` only, not liveness or spin-loop termination.
- Single-writer SQLite only; SHA-256 detects corruption/partial tampering, not consistent rewriting of both `meta` and every hash.
- Crash durability test checks post-commit `os._exit(0)`, not physical power-loss durability.

## AI Disclosure

ChronoVM (`chronovm.py`), example JSON protocols, verification/differential/mutation test suites (`tests/`), `README.md`, `EVIDENCE.md`, and `DEMO_SCRIPT.md` were developed with AI coding assistance during the Code Olympics Winter 2026 competition window. All code, line counts, differential proofs, mutation scores, demos, and benchmarks were executed and verified directly on Python 3.13.3.
