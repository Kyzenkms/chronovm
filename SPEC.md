# ChronoVM v1 — persistent schedule debugger

## Goal / non-goal
Debug lost updates and similar shared-memory interleavings in small deterministic programs. A durable execution tree enables replay, rewind and alternate schedules. It is NOT a native process debugger, secure sandbox, general-purpose operating system, unbounded model checker or formal proof of arbitrary programs. Prior art: Harmony (https://harmony.cs.cornell.edu/), rr (https://rr-project.org/), Antithesis (https://antithesis.com/). Differentiation hypothesis: usable persistent branching and bounded schedule exploration in a single small stdlib tool; not first to invent these concepts.

## Public contract (freeze)
Module `chronovm.py`; `VM(path)` opens SQLite DB (path string/Path); `.close()` closes it. One program per database. `VM.create(path, program, memory, expected)` classmethod creates new DB and returns VM. Reject existing initialized DB without deleting it. Program is a list of 1–4 thread instruction lists (each 1–64 instructions); memory is exactly 16 integers; expected is integer target for memory[0] at terminal states. Reject bools where integer required. Use signed 64-bit initial values and arithmetic wraps two's-complement (or reject overflow consistently; mandatory add wrap per below). Validate all opcodes and operand ranges before persistence. `vm.root` is stable root ID (str), available after reopening.

State returned by `vm.state(node)` is fresh JSON-compatible dict with exactly `pc` (list), `regs` (list of four-int lists), `mem` (16-int list), `halted` (list of bool). All initially zero except supplied mem, pc=0, halted=False. No wall time, randomness or external IO inside VM. `vm.step(node, tid)` returns new child ID; root/state immutable; invalid node or tid, halted thread, or out-of-range PC rejected with ValueError. Repeating same step from same parent returns same ID. Each instruction is atomic, increments PC except taken jump, halt sets halted=True and increments PC. Falling off without halt is invalid: require each thread ends in halt, jumps only to valid positions. All arithmetic is signed 64-bit modular wrap. Instructions:
- ["set", r, imm] set register; r 0..3, imm signed 64-bit.
- ["load", r, a] register <- mem[a], a 0..15.
- ["store", r, a] mem[a] <- register.
- ["add", r, imm] register <- wrap(register + imm).
- ["jnz", r, target] if nonzero jump to absolute instruction index else increment.
- ["halt"] halt current thread.

## Persistence / rewind
SQLite metadata stores canonical program, expected, root; nodes store id, parent (NULL root), tid (NULL root), canonical JSON state. SQLite transaction per child; commit before returning ID; no writes on invalid operation. Use explicit connection close and transactions, foreign keys if feasible. Single writer/process supported; no distributed guarantees. Set journal_mode WAL and synchronous FULL if supported, note platform/storage assumptions. Content ID SHA256 of canonical JSON list [parent, tid, state]; root ID includes program + expected + initial state (e.g. hash list [program,expected,state]); canonical JSON sort_keys=True, separators=(',', ':'). `vm.parent(node)` returns parent ID or None. Rewind is parent selection, not destructive mutation. `vm.verify(node)` returns bool by walking root path, checking IDs and replaying each transition from reconstructed root; must not create nodes or trust stored child state alone. Invalid/missing/corrupt history -> False; guard cycles. Hash is integrity evidence, not authentication against malicious DB rewriting. No automatic merge.

## Exploration
`vm.explore(node, max_depth=32, max_states=10000)` returns dict `status` ('fail','safe','unknown'), `node` (failing node ID or None), `visited` (distinct expanded or admitted states, <=max_states). Deterministic BFS in ascending thread ID, visited by entire canonical state (pc, regs, mem, halted); retain one witness per equivalent state. Check invariant only when all threads halted: mem[0] == expected. A failure wins even if other branches truncated. `safe` ONLY when exhaustive reachable graph within bounds and no failing terminal. If an unseen successor is excluded by depth or state budget, conservatively return unknown unless fail found. Loops are allowed; revisiting identical complete state is not a new state. A safe result concerns terminal invariant only; not liveness. Bounds are positive ints except depth may be zero; root counts toward state budget. Persist admitted witness nodes, no need to persist BFS frontier. Use deque; no recursive DFS. A state dedup across paths is a search optimization, not timeline merge. No automatic program repair in v1.

## CLI minimum
`python chronovm.py demo PATH` creates new demo DB, prints JSON with root, failing node, successful node, verification and paths (thread IDs); runs a two-thread lost-update demo. `python chronovm.py inspect PATH NODE` prints state JSON. `python chronovm.py verify PATH NODE` prints result and returns nonzero if false. `python chronovm.py explore PATH NODE --depth N --states N` prints result. Invalid args/input: concise stderr, nonzero exit, no traceback for expected errors. Optional `init PATH PROGRAM.json` accepts object program/memory/expected, `step` and `parent` CLI strongly preferred if room. If no init command, README documents Python API for user programs (not demo-only).

## Implementation order / approximate counted budget (not proven)
1. Validation and pure transition function: 70
2. SQLite metadata/node CRUD and content IDs: 65
3. Replay/parent/state helpers: 30
4. BFS/exploration: 40
5. CLI, demo, error handling: 50
6. Reserve: 25 => 280. Measure frequently. If over, simplify CLI or duplication, not correctness. Optional assembler or HTML UI only after all gates, with counted source included.

## Required demo / evidence
Two threads each load r0, mem0; add r0,1; store r0,mem0; halt. Initial mem0=0, expected=2. Failing schedule [0,1,0,1,0,1,0,1] -> 1. Successful schedule [0,0,0,0,1,1,1,1] -> 2. Explorer must find a failing witness automatically, not hardcode one. Reopen DB in fresh process and verify both IDs and states. Show one rewind and fork from shared ancestor. Explicitly show bounded search returning unknown. Run with at least one additional user-written program. Measure actual timings with `time.perf_counter` and report database size. Tests do not prove power-loss behavior; separate process kill after acknowledged commit can show process-crash durability only.
