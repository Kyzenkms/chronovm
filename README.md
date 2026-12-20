# ChronoVM

**Lane:** Code Olympics Winter 2026 — **Sprint** (`298 / 300` official counted source lines, Python 3.11+ standard library only, zero external runtime dependencies, max line length 120).

ChronoVM is a persistent, deterministic schedule debugger and bounded model checker for concurrent shared-memory programs. It stores an immutable, SHA-256 content-addressed execution tree in SQLite so engineers can **reproduce** lost updates, **rewind and fork** alternate thread schedules, **verify** full lineage integrity from the reconstructed root, **inspect human-readable delta traces with cross-thread conflict markers**, **prove mutex fixes safe** using hardware-style atomic compare-and-swap (`cas`), and accelerate multi-thread search with **sound local-step Partial-Order Reduction (`--por`)**.

## Why ChronoVM Stands Out in Sprint (298 Lines)

1. **Bug-to-Fix Proof (`cas` opcode)**: Model both the broken unsynchronized program (`examples/lost_update.json` → `fail`) and the fixed spinlock mutex (`examples/mutex_fixed.json` → exhaustively verified `safe`).
2. **Partial-Order Reduction (`--por`)**: Commutative thread-local ops (`set`, `add`, `jnz`, `halt`) fire as a single ample-set step when the successor avoids closing a cycle (cycle proviso), cutting 4-thread state space, runtime, and SQLite DB size roughly in half (`9,681 → 4,676` states, `359 ms → 181 ms`, `3.67 MB → 1.78 MB`).
3. **Human-Readable Conflict Tracing (`trace`)**: Re-verifies lineage from root, prints per-step register/memory deltas, and flags adjacent cross-thread `WR`/`WW`/`RW` memory conflicts — turning raw SHA-256 node IDs into an immediately actionable debugging timeline.
4. **Tamper-Evident Persistence**: SQLite with `WAL`, `synchronous = FULL`, foreign keys, explicit `BEGIN IMMEDIATE`/`COMMIT` transactions, canonical JSON, and full replay-from-root verification.

## Prior Art & Differentiation

- [Harmony](https://harmony.cs.cornell.edu/) — model checker and concurrency teaching language.
- [rr](https://rr-project.org/) — record-and-replay debugger for native Linux processes.
- [Antithesis](https://antithesis.com/) — deterministic simulation testing platform.
- Partial-order reduction literature (Godefroid, Peled, SPIN).

ChronoVM does not claim to invent deterministic replay, CAS, or partial-order reduction. Its contribution is combining persistent content-addressed branching, atomic `cas` synchronization, sound local-step POR, and verified conflict tracing into a single readable **298-line** stdlib-only tool.

## Live Demo Output

```text
$ python chronovm.py trace demo.db <FAILING_NODE>
 0  T0@0   load 0 0        
 1  T1@0   load 0 0        
 2  T0@1   add 0 1         r0:0->1
 3  T1@1   add 0 1         r0:0->1
 4  T0@2   store 0 0       mem[0]:0->1  <-- WR conflict mem[0] w/ T1
 5  T1@2   store 0 0       mem[0]:1->1  <-- WW conflict mem[0] w/ T0
 6  T0@3   halt            
 7  T1@3   halt            
RESULT: mem[0]=1 (exp 2) -> FAIL [2 conflicts]
```

## Supported Scope

- Deterministic register VM: 1–4 threads, 1–64 instructions/thread, 4 signed 64-bit registers/thread, 16 shared signed 64-bit memory slots.
- Opcodes (atomic, declarative spec): `["set", r, imm]`, `["load", r, a]`, `["store", r, a]`, `["add", r, imm]` (signed 64-bit two's-complement wrap), `["jnz", r, target]`, `["cas", r_exp, r_new, a]` (x86 `CMPXCHG`-style: swaps `mem[a]` with `regs[r_new]` if equal to `regs[r_exp]`, always stores old `mem[a]` in `regs[r_exp]`), `["halt"]`.
- Every thread must end in `["halt"]`; jumps stay within `0..len(thread)-1`; booleans are rejected wherever integers are required.
- SQLite persistence (`PRAGMA foreign_keys = ON`, `PRAGMA synchronous = FULL`, `PRAGMA journal_mode = WAL` with fallback guard), explicit transactions, canonical JSON, SHA-256 IDs.
- Shared `_lineage(node)` helper verifies metadata canonicality, root reconstruction, cycle-free parent chain, canonical state JSON, replay accuracy, and SHA-256 IDs for both `verify(node)` and `trace(node)` without mutating the DB.
- `explore(node, max_depth=32, max_states=10000, *, por=False)`: deterministic BFS in ascending thread ID order with full-state dedup, optional local-step ample-set POR with cycle proviso, returning `fail` (wins even if other branches truncated), `safe` (only when exhaustive within bounds), or conservative `unknown`.

## Unsupported Cases & Limitations

- Not a native process debugger, security sandbox, OS, distributed system, unbounded model checker, or formal proof tool.
- `trace` flags **adjacent cross-thread memory access conflicts** (`WR`/`WW`/`RW`) along a single trace, not full vector-clock happens-before analysis (so lock-protected accesses on distinct steps can still show adjacent markers if interleaved).
- `--por` only reduces commutative thread-local instructions (`set`, `add`, `jnz`, `halt`) when the successor does not hit an already-seen state; it does not implement full DPOR sleep sets or dynamic memory-address independence.
- `safe` covers terminal invariant `mem[0] == expected` only (not liveness/termination of spin loops).
- Single-writer/process SQLite only; SHA-256 IDs detect accidental or partial tampering, not consistent rewriting of both metadata and all hashes.
- Crash durability test verifies post-commit `os._exit(0)`, not physical power-loss durability.
- One program per database; refuses to overwrite existing non-empty files.

## Quickstart Commands

Run from repository root (no installation, no third-party packages):

```powershell
# 1. Two-thread lost-update demo (creates fresh DB, runs BFS + POR + conflict count)
python chronovm.py demo demo.db

# 2. Human-readable execution trace + WR/WW conflict markers (--json for machine output)
python chronovm.py trace demo.db <FAILING_NODE>
python chronovm.py trace demo.db <FAILING_NODE> --json

# 3. Prove the bug is fixed using a CAS spinlock mutex
python chronovm.py init mutex.db examples/mutex_fixed.json
python chronovm.py explore mutex.db <ROOT_ID> --depth 64 --states 10000 --por   # status: safe (68 states)

# 4. Observe POR state-space reduction on 4-thread lost update
python chronovm.py init lu4.db examples/lost_update_4t.json
python chronovm.py explore lu4.db <ROOT_ID> --depth 64 --states 10000          # 9681 states
python chronovm.py explore lu4.db <ROOT_ID> --depth 64 --states 10000 --por    # 4676 states

# 5. Rewind/fork, inspect, verify, and conservative bounded search
python chronovm.py init counter.db examples/bounded_counter.json
python chronovm.py explore counter.db <ROOT_ID> --depth 2 --states 10000       # status: unknown
python chronovm.py inspect demo.db <NODE_ID>
python chronovm.py verify demo.db <NODE_ID>
python chronovm.py step demo.db <NODE_ID> 0
python chronovm.py parent demo.db <NODE_ID>

# 6. Official Sprint line counter & full test suite (one command each)
python sprint_count.py
python -m unittest discover -s tests -v
```

Expected errors print concise `error: ...` to `stderr` and exit nonzero without tracebacks.

## Measured Results

Environment: Python 3.13.3 (AMD64), SQLite 3.49.1, Windows 11 (`Windows-11-10.0.26300-SP0`), Intel64 Family 6 Model 151 Stepping 2 (12 cores).

- **Official counter (`python sprint_count.py`)**: **`298 / 300`** (`chronovm.py`), zero lines over 120 characters, zero external runtime dependencies.
- **Test suite (`python -m unittest discover -s tests -v`)**: **`28 / 28` passing** (`3.789s`):
  - `tests/test_acceptance.py`: 7 / 7 (unmodified original contract tests)
  - `tests/test_adversarial.py`: 14 / 14 (tampering, cycles, bools, i64 wrap, crash durability, CLI errors)
  - `tests/test_v2_innovations.py`: 7 / 7 (`cas` semantics, spinlock proof, 2T/3T/4T POR soundness, cycle proviso, conflict tracing, tampered trace rejection, CLI `--por`/`trace`)

**5-run `time.perf_counter` Benchmark (Standard BFS vs `--por`):**

| Program | Mode | Verdict | Visited States | Median (ms) | Max (ms) | DB Size |
|---|---|---|---:|---:|---:|---:|
| `lost_update.json` (2T) | Standard | `fail` | 41 | 17.81 | 20.12 | 32,768 B |
| `lost_update.json` (2T) | `--por` | `fail` | **29** (-29%) | 18.00 | 19.25 | 28,672 B |
| `lost_update_3t.json` (3T) | Standard | `fail` | 533 | 32.90 | 33.00 | 208,896 B |
| `lost_update_3t.json` (3T) | `--por` | `fail` | **295** (-45%) | **25.88** | 29.74 | 126,976 B |
| `lost_update_4t.json` (4T) | Standard | `fail` | 9,681 | 359.14 | 491.68 | 3,665,920 B |
| `lost_update_4t.json` (4T) | `--por` | `fail` | **4,676** (-52%) | **180.84** | 245.43 | 1,777,664 B |
| `mutex_fixed.json` (2T `cas`) | Standard | `safe` | 137 | 19.83 | 21.21 | 69,632 B |
| `mutex_fixed.json` (2T `cas`) | `--por` | `safe` | **68** (-50%) | **19.70** | 20.29 | 49,152 B |

See [EVIDENCE.md](EVIDENCE.md) for full unedited evidence and release notes.

## AI Disclosure

ChronoVM v1 and v2 (`chronovm.py`), example JSON programs, adversarial and v2 innovation tests (`tests/test_adversarial.py`, `tests/test_v2_innovations.py`), `README.md`, and `EVIDENCE.md` were written with AI coding assistance inside the competition window, verified locally against the unmodified `tests/test_acceptance.py` and official `sprint_count.py`. All measurements, counts, and demo outputs are real executed outputs.
