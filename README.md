# ChronoVM

**Lane:** Code Olympics Winter 2026 — Sprint (Python 3.11+ standard library only, zero external runtime dependencies, 283 official counted source lines, max line length 120).

ChronoVM is a persistent, deterministic schedule debugger for exploring shared-memory interleavings in small programs. It stores an immutable, content-addressed execution tree in SQLite so you can step, rewind, fork alternate thread schedules, verify lineage integrity from the reconstructed root, and run bounded BFS exploration to find invariant failures.

## Prior Art & Differentiation

- [Harmony](https://harmony.cs.cornell.edu/) — model checker and concurrency teaching language.
- [rr](https://rr-project.org/) — record-and-replay debugger for native Linux processes.
- [Antithesis](https://antithesis.com/) — deterministic simulation testing platform.

ChronoVM does not invent deterministic replay or schedule search. It focuses on usable persistent branching and bounded BFS schedule exploration in a single small stdlib-only file (`chronovm.py`, 283 counted lines).

## Supported Scope

- Deterministic register VM with 1–4 threads, 1–64 instructions per thread, 4 signed 64-bit registers per thread, and 16 shared signed 64-bit memory slots.
- Opcodes (atomic, single-step): `["set", r, imm]`, `["load", r, a]`, `["store", r, a]`, `["add", r, imm]` (two's-complement 64-bit wrap), `["jnz", r, target]`, `["halt"]`.
- Every thread must end in `["halt"]`; jump targets must lie in `0..len(thread)-1`; booleans are rejected wherever integers are required.
- SQLite persistence (`PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL` if supported, `PRAGMA synchronous = FULL`), explicit transactions, canonical JSON (`sort_keys=True, separators=(",", ":")`), SHA-256 content IDs for root (`[program, expected, init_state]`) and children (`[parent, tid, state]`).
- Rewind and fork by stepping from any ancestor node ID; repeating the same `(parent, tid)` returns the same node ID without duplicating rows.
- `verify(node)` checks metadata canonicality, root reconstruction, parent chain without cycles, canonical state JSON, per-step replay, and SHA-256 IDs without mutating the database.
- `explore(node, max_depth=32, max_states=10000)` runs deterministic BFS (`collections.deque`) in ascending thread ID order with full-state deduplication `(pc, regs, mem, halted)`. Returns `fail` (even if other branches truncated), `safe` only when exhaustive within bounds with no failing terminal (`mem[0] == expected` checked only when all threads halted), or `unknown` when any unseen successor is excluded by depth or state budget.

## Unsupported Cases & Limitations

- Not a native process debugger, security sandbox, OS, distributed system, unbounded model checker, or formal proof tool.
- Single-writer, single-process SQLite model only; no automatic timeline merge or program repair.
- `safe` covers only the terminal invariant `mem[0] == expected`; it does not prove liveness or termination of loops.
- SHA-256 content IDs detect accidental or partial tampering, not cryptographic authentication against a malicious actor rewriting both metadata and all hashes consistently.
- Tests verify process-crash durability after commit (`os._exit(0)`), not physical power-loss durability.
- One program per database; `VM.create` and CLI `demo`/`init` refuse to overwrite an existing non-empty file.

## Commands

Run from repository root (no installation or third-party packages required):

```powershell
# Run the two-thread lost-update demo into a fresh DB
python chronovm.py demo demo.db

# Inspect a node state, verify its full lineage, and run bounded BFS
python chronovm.py inspect demo.db <NODE_ID>
python chronovm.py verify demo.db <NODE_ID>
python chronovm.py explore demo.db <NODE_ID> --depth 32 --states 10000

# Create and step through a custom program JSON ({program, memory, expected})
python chronovm.py init custom.db examples/bounded_counter.json
python chronovm.py explore custom.db <ROOT_ID> --depth 32 --states 10000
python chronovm.py explore custom.db <ROOT_ID> --depth 2 --states 10000
python chronovm.py step custom.db <NODE_ID> 0
python chronovm.py parent custom.db <NODE_ID>

# Verification & official Sprint line count
python sprint_count.py
python -m unittest discover -s tests -v
```

Expected errors (missing DB, existing DB on `demo`/`init`, invalid node/tid/bounds, malformed JSON) print a concise `error: ...` message to `stderr` and exit nonzero with no traceback.

## Python API

```python
from chronovm import VM

inc = [["load", 0, 0], ["add", 0, 1], ["store", 0, 0], ["halt"]]
vm = VM.create("vm.db", [inc, inc], [0] * 16, 2)
shared = vm.step(vm.root, 0)
bad = vm.step(shared, 1)
result = vm.explore(vm.root, max_depth=32, max_states=10000)
assert vm.verify(result["node"])
vm.close()

# Reopen later from a fresh process
reopened = VM("vm.db")
assert reopened.root == vm.root
assert reopened.verify(result["node"])
reopened.close()
```

## Architecture & Decisions

- **Single module (`chronovm.py`)**: keeps validation, pure transition logic, SQLite persistence, lineage verification, BFS search, and CLI readable together in 283 counted lines.
- **Explicit transactions (`isolation_level=None`)**: every `step` and `explore` batch commits inside `BEGIN IMMEDIATE` / `COMMIT` with rollback on error; invalid calls never touch disk.
- **Stored initial memory in `meta`**: allows `verify()` to reconstruct the true root state independently of the `nodes` table and detect root tampering.
- **Full-state dedup in BFS**: prevents redundant exploration and infinite loops while checking whether `depth >= max_depth` actually excludes an *unseen* successor before returning `unknown`.
- **Detached state dicts**: `state(node)` parses fresh JSON from SQLite, so mutating returned nested lists never affects persisted or cached state.

## Measured Results

Environment: Python 3.13.3 (AMD64), SQLite 3.49.1, Windows 11 (`Windows-11-10.0.26300-SP0`), Intel64 Family 6 Model 151 Stepping 2 (12 cores).

- **Line count (`python sprint_count.py`)**: `283 / 300` (`chronovm.py`), max line length 120, 0 external runtime dependencies.
- **Tests (`python -m unittest discover -s tests -v`)**: 21/21 passing (7 acceptance + 14 adversarial).
- **Benchmark** (`VM.create` + `explore(root, max_depth=32, max_states=10000)` + `verify(failing_node)` + `close()` on two-thread lost update, 5 runs via `time.perf_counter`):
  - Runs (ms): `15.337`, `15.548`, `16.978`, `15.948`, `16.188`
  - Median: **15.948 ms** | Max: **16.978 ms**
  - Visited distinct states: **41**
  - Closed DB size: **32,768 bytes** (32 KiB)
- **Demo run (`python chronovm.py demo <tmp>/demo.db`)**: exit `0`, automatically discovered failing witness `ad97793592ab68a6a6d9a0e260d33a035ec3fbecaf83e34887c9ee7445ab8e2d` via `[0, 0, 1, 0, 0, 1, 1, 1]` (`visited=41`), verified both failing (`[0, 1, 0, 1, 0, 1, 0, 1]` -> `mem[0]=1`) and successful (`[0, 0, 0, 0, 1, 1, 1, 1]` -> `mem[0]=2`) schedules, DB size 32,768 bytes.

- **Example custom program (`examples/bounded_counter.json`, loop + shared counter, expected `3`)**: `init` -> root `6dca8469bd32d5508e30fd30d49a11aac97e9e479f06e75cbb5628299a166795`; `explore --depth 32 --states 10000` -> `fail` at `957865fad916d3f8957d0cb4d67f3e61579c7029883ed2553cc43d19ad79e131` (`visited=159`); `explore --depth 2 --states 10000` -> `unknown` (`visited=6`).

See [EVIDENCE.md](EVIDENCE.md) for full unedited command outputs.

## AI Disclosure

Implementation of `chronovm.py`, adversarial tests (`tests/test_adversarial.py`), `README.md`, and `EVIDENCE.md` was assisted by an AI coding agent working directly from `SPEC.md`, `shared/RULES_AND_RELEASE.md`, and `tests/test_acceptance.py`. All code, line counts, test results, demo output, and benchmark timings were executed and verified locally; no outputs were fabricated.
