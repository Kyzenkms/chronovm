# Candidate evidence — ChronoVM (Sprint v2)

- **Project / baseline tag / Python / OS / hardware:** ChronoVM (`repo-chronovm`), Sprint v1 tagged `sprint-v1` (`8a9da22`), upgraded with `cas`, sound local-step `--por`, and verified `trace` conflict diff; Python 3.13.3 (`AMD64`), SQLite 3.49.1, Windows 11 (`Windows-11-10.0.26300-SP0`), `Intel64 Family 6 Model 151 Stepping 2, GenuineIntel` (12 cores).
- **Official counter command + exact output:**
  Command: `python sprint_count.py`
  ```text
     298  chronovm.py
     298  TOTAL of 300: inside the limit
          3 test file(s) not counted
  ```
  Zero lines over 120 characters. Runtime imports: `argparse`, `collections`, `hashlib`, `json`, `pathlib`, `sqlite3`, `sys` (stdlib only).
- **Acceptance tests pass/total:** `7 / 7` (`tests/test_acceptance.py`, unmodified from initial commit `e75d82e`).
- **Additional independent tests pass/total:** `21 / 21` (`14 / 14` in `tests/test_adversarial.py` + `7 / 7` in `tests/test_v2_innovations.py`).
- **Full suite command + exit status:** `python -m unittest discover -s tests -v` — exit `0` (`Ran 28 tests in 3.789s`, `OK`).
- **Live human-readable trace demo output (`lost_update.json`, `[0,1,0,1,0,1,0,1]`):**
  ```text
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
- **5-run `time.perf_counter` benchmark (standard BFS vs `--por`):**
  ```text
  lost_update.json       por=False status=fail visited=   41 med= 17.81ms max= 20.12ms db=32768B
  lost_update.json       por=True  status=fail visited=   29 med= 18.00ms max= 19.25ms db=28672B
  lost_update_3t.json    por=False status=fail visited=  533 med= 32.90ms max= 33.00ms db=208896B
  lost_update_3t.json    por=True  status=fail visited=  295 med= 25.88ms max= 29.74ms db=126976B
  lost_update_4t.json    por=False status=fail visited= 9681 med=359.14ms max=491.68ms db=3665920B
  lost_update_4t.json    por=True  status=fail visited= 4676 med=180.84ms max=245.43ms db=1777664B
  mutex_fixed.json       por=False status=safe visited=  137 med= 19.83ms max= 21.21ms db=69632B
  mutex_fixed.json       por=True  status=safe visited=   68 med= 19.70ms max= 20.29ms db=49152B
  ```
- **Supported scope:** 1–4 threads, 1–64 instructions/thread, trailing `halt`, 4 signed 64-bit regs, 16 signed 64-bit memory slots, opcodes `set`/`load`/`store`/`add` (two's-complement wrap)/`jnz`/`cas` (`CMPXCHG`)/`halt`, bool rejection, SQLite WAL+FULL+FK+explicit transactions, canonical JSON + SHA-256 IDs, shared `_lineage` replay verification, human-readable `trace` + `--json` with `WR`/`WW`/`RW` conflict markers, deterministic BFS with optional local-step ample-set POR + cycle proviso, 8 CLI subcommands (`demo`, `init`, `inspect`, `verify`, `trace`, `explore`, `step`, `parent`).
- **Known limitations:** Single-writer/process SQLite only; no native process replay, sandbox, auto-merge, or program repair; `trace` annotates adjacent cross-thread memory conflicts (not full vector-clock happens-before); `--por` reduces commutative local ops only (not full DPOR sleep sets); `safe` covers terminal `mem[0] == expected` only (not liveness); SHA-256 detects corruption/partial tampering, not consistent rewriting of metadata and every hash; crash test verifies post-commit `os._exit(0)`, not power loss.
- **Prior art and actual differences:** Harmony, rr, Antithesis, and partial-order reduction literature (Godefroid, Peled, SPIN). Differentiation is delivering persistent branching, atomic `cas` mutex verification, local-step POR, and verified conflict tracing in 298 readable stdlib-only lines.
- **AI contributions and human review:** Built with AI assistance inside the competition window; all counts, tests, demos, and benchmarks executed directly. Human review, public GitHub push, clean-clone check from remote, and short video remain before submission.
- **Lane decision and rationale:** **Sprint** (`298 / 300` counted lines, stdlib only, zero lines over 120 chars, high innovation-per-line for Sprint gold + Overall Champion contention).
