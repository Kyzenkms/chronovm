# Candidate evidence — ChronoVM

- **Project / commit / Python / OS / hardware:** ChronoVM (`repo-chronovm`), commits `fc70fcc` (implementation) and `7722283` (adversarial tests); Python 3.13.3 (`tags/v3.13.3:6280bb5`, Apr 8 2025, 64-bit AMD64); SQLite 3.49.1; Windows 11 (`Windows-11-10.0.26300-SP0`); `Intel64 Family 6 Model 151 Stepping 2, GenuineIntel` (12 cores).
- **Official counter command + exact output:**
  Command: `python sprint_count.py`
  ```text
     283  chronovm.py
     283  TOTAL of 300: inside the limit
          2 test file(s) not counted
  ```
  Line-length audit: `max len: 120`, `over 120: []`. Runtime imports: `argparse`, `collections`, `hashlib`, `json`, `pathlib`, `sqlite3`, `sys` (stdlib only).
- **Clean-clone command + exit status:**
  Verified on a fresh temp `git clone`: `python -m unittest discover -s tests -v` exit `0` (`Ran 21 tests in 2.336s`, `OK` prior to import-unpacking polish; re-run post-polish `Ran 21 tests in 2.376s`, `OK`, exit `0`). Fresh temp-dir demo and `examples/bounded_counter.json` CLI runs verified (`exit 0`). Note: remote public-repo clean-clone check pending publication.
- **Acceptance tests pass/total:** `7 / 7` passing (`tests/test_acceptance.py`, unmodified).
- **Additional independent tests pass/total:** `14 / 14` passing (`tests/test_adversarial.py`):
  1. `test_bool_rejections_everywhere`
  2. `test_i64_bounds_and_twos_complement_wrap`
  3. `test_corrupt_db_tampering_and_cycles`
  4. `test_program_and_bounds_validation`
  5. `test_loop_dedup_and_safe_exact_cycle`
  6. `test_explore_fail_wins_over_truncated_branch`
  7. `test_explore_nonterminal_mismatch_not_failure`
  8. `test_determinism_across_dbs`
  9. `test_rewind_fork_and_idempotent_step`
  10. `test_detached_state_nested_mutations`
  11. `test_second_user_program_bounded_counter`
  12. `test_fresh_process_reopen_and_crash_durability`
  13. `test_cli_end_to_end_and_error_handling`
  14. `test_closed_vm_and_fk_enforcement`
- **Demo command + real output:**
  Command: `python d:\hackathon\repo-chronovm\chronovm.py demo <tempdir>\demo.db` (fresh temp dir, exit `0`, DB size `32768` bytes):
  ```json
  {
    "root": "0eec4075c697786394d9775f1acf87e18f4803a779001aa9767cc27f73b8d784",
    "failing_node": "bc787c4deb27e0eab6cce0c194f63437761048579a0d20dccf33154101bd3561",
    "successful_node": "2b2dc4faf7254130d60291ab03b5626d3f8d34fa0bf4e2c0af0f2ca35655a525",
    "verified": {
      "failing": true,
      "successful": true
    },
    "paths": {
      "failing": [0, 1, 0, 1, 0, 1, 0, 1],
      "successful": [0, 0, 0, 0, 1, 1, 1, 1],
      "explored_fail": [0, 0, 1, 0, 0, 1, 1, 1]
    },
    "explore": {
      "status": "fail",
      "node": "ad97793592ab68a6a6d9a0e260d33a035ec3fbecaf83e34887c9ee7445ab8e2d",
      "visited": 41
    }
  }
  ```
- **Median/max of 5 runs (conditions, units):**
  Workload: `VM.create` + `explore(root, max_depth=32, max_states=10000)` + `verify(failing_node)` + `close()` on two-thread lost update (`[DEMO_INC, DEMO_INC]`, `memory=[0]*16`, `expected=2`), fresh temp dir per run, measured with `time.perf_counter`:
  - Runs (ms): `[15.337, 15.548, 16.978, 15.948, 16.188]`
  - Median: `15.948 ms`
  - Max: `16.978 ms`
  - Visited states: `41`
  - DB size (closed, main & total bytes): `32768` bytes (`32 KiB`) per run.
- **Supported scope:**
  1–4 threads, 1–64 instructions/thread, trailing `halt` required, 4 signed 64-bit regs/thread, 16 shared signed 64-bit memory slots, opcodes `set`/`load`/`store`/`add` (two's-complement wrap)/`jnz`/`halt`, bool rejection, canonical JSON + SHA-256 IDs, SQLite WAL+FULL+FK persistence, rewind/fork, full-lineage `verify()`, bounded deterministic BFS `explore()`, CLI (`demo`, `init`, `inspect`, `verify`, `explore`, `step`, `parent`).
- **Known failure cases and unimplemented features:**
  Single-writer/process SQLite only; no native process replay, sandbox, automatic merge, or program repair; `safe` checks terminal invariant `mem[0] == expected` only (not liveness); SHA-256 IDs do not authenticate against an attacker who rewrites both `meta` and every hash consistently; tests show process-crash durability after commit (`os._exit(0)`), not physical power-loss durability.
- **Prior art and actual differences:**
  Harmony (https://harmony.cs.cornell.edu/), rr (https://rr-project.org/), Antithesis (https://antithesis.com/). ChronoVM is not first to invent deterministic replay or schedule exploration; its contribution is packaging persistent branching and bounded BFS schedule search into a single 283-line stdlib-only tool.
- **AI contributions and human review:**
  AI coding agent wrote `chronovm.py`, `tests/test_adversarial.py`, `README.md`, and `EVIDENCE.md` from `SPEC.md` and `shared/RULES_AND_RELEASE.md`. Human review required before submission to confirm comprehension of the core algorithm, publish repo, and record live demo.
- **Rubric evidence (0–5 internal only):** not scored here; all mandatory automated Sprint gates pass (count 279 <= 300, zero external deps, 7/7 acceptance, 14/14 adversarial, deterministic output, fresh-temp demo, honest limitations and prior art).
- **Lane decision and rationale:** **Sprint** — strictly under 300 counted lines (283), stdlib only, complete frozen public contract and CLI, verified tests, example JSON programs (`examples/lost_update.json`, `examples/bounded_counter.json`), and real benchmark.
- **Additional CLI example (`examples/bounded_counter.json`):** `init` -> root `6dca8469bd32d5508e30fd30d49a11aac97e9e479f06e75cbb5628299a166795`; `explore --depth 32 --states 10000` -> `fail` (`node`: `957865fad916d3f8957d0cb4d67f3e61579c7029883ed2553cc43d19ad79e131`, `visited`: `159`); `explore --depth 2 --states 10000` -> `unknown` (`node`: `null`, `visited`: `6`).
