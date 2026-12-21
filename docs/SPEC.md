# ChronoVM user guide

[Quickstart](../README.md) · [Trace walkthrough](DEMO_SCRIPT.md) · [Test results](EVIDENCE.md)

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

Copy [the fixed example](../examples/ticket_fixed.json). Set `memory` to 16 signed 64-bit integers and `expected` to the required final value of slot 0. Each entry in `program` is one thread. Local registers 0–3 start at zero. Each instruction is atomic. End each thread with `["halt"]`.

| Instruction | Effect |
|---|---|
| `["set", r, n]` / `["add", r, n]` | Assign or add a signed integer with 64-bit wrap. |
| `["load", r, a]` / `["store", r, a]` | Read slot a into register r or write r to slot a. |
| `["jnz", r, i]` | Jump to zero-based instruction i if r is nonzero. |
| `["cas", r, s, a]` | If slot a equals r, write s to it. Always return the previous value in r. |

Run `python chronovm.py check my_model.json` for a full search within the limits. Add `--por --sym` for reduction. A safe result says nothing about termination or code outside the model. The older `explore` command retains its original exit convention.

## Work with saved executions

Run these commands in the repository root. Use fresh database paths and replace NODE with the full ID from a previous command. The demo prints a root and two complete paths. The [ticket walkthrough](DEMO_SCRIPT.md) includes a ready-to-run ID.

| Command after `python chronovm.py` | Result |
|---|---|
| `demo demo.db` | Save two counter interleavings and compare their outcomes. |
| `init model.db examples/peterson.json` | Create a model database and print its root. |
| `inspect model.db NODE` | Read registers, program counters, memory and halted flags. |
| `step model.db NODE 0` | Execute one instruction of thread 0 and print the child ID. |
| `parent model.db NODE` | Look up the preceding node. Step a different thread there to fork. |
| `explore model.db NODE --depth 64 --por --sym` | Search from the selected state. Read the JSON status even on exit 0. |
| `verify model.db NODE` | Replay and validate the path. An invalid path gives a nonzero exit. |
| `trace model.db NODE --json` | Print instructions, changes, conflicts and schedule. Omit `--json` for text. |

## Python API

```python
import json
from contextlib import closing
from pathlib import Path
from chronovm import VM

model = json.loads(Path("examples/ticket_broken.json").read_text())
with closing(VM.create("example.db", **model)) as vm:
    result = vm.explore(vm.root, por=True, sym=True)
    if result["status"] == "fail":
        node = result["node"]
        assert vm.verify(node)
        print(vm.trace(node)["schedule"])
```

Reopen with `VM("example.db")`. Each call to `vm.step(node, tid)` returns a child ID. Calling it again on the same parent with a different runnable thread preserves both paths.

## Model search

```mermaid
flowchart LR
    A["Program JSON<br/>1-4T · 7 opcodes incl. cas"] --> B["Static Analysis<br/>CFG fixpoint · symmetry groups"]
    B --> C["BFS Explorer<br/>--por + cycle proviso · --sym"]
    C --> D["SQLite WAL + FULL + FK<br/>SHA-256 node DAG"]
    D --> E["Lineage Verifier<br/>replay from root · trace WW/WR/RW"]
```

Breadth-first search deduplicates states. A parent, thread ID and resulting state identify each non-root node. When several schedules reach an equivalent state, the search can retain one representative. The stored tree therefore does not list every possible schedule.

`--por` uses future memory access sets to find independent transitions and avoids the singleton shortcut when its successor has already been seen. `--sym` groups only threads with identical code. These optimizations apply to model search only.

## Limitations

- Deterministic 7-opcode register VM (`1–4` threads, `1–64` instructions/thread, `16` signed 64-bit memory slots). These limits apply to models only.
- `trace` tracks per-address last-writer / last-reader `WW` / `WR` / `RW` conflicts along one trace (not lock-aware Lamport vector-clock happens-before).
- `--por` uses conservative static CFG reachability (no dynamic DPOR sleep sets or wakeup trees); `--sym` groups only identical canonical thread bytecode.
- `safe` verifies terminal invariant `mem[0] == expected` only, not liveness or termination.
- Single-writer SQLite only; SHA-256 catches corruption and partial tampering, not consistent rewriting of both `meta` and every hash.
- Crash durability test checks post-commit `os._exit(0)`, not physical power-loss durability.

---

