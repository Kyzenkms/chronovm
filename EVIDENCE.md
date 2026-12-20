# Candidate evidence — ChronoVM v3 (Sprint)

- **Baseline tag → final:** `baseline-v2` (`245d93a`, 298 lines, 28 tests) → **ChronoVM v3** (`296 / 300` counted lines, 0 lines > 120 chars, 32 tests including 10,000-program differential proof).
- **Environment:** Python 3.13.3 (AMD64), SQLite 3.49.1, Windows 11 (`Windows-11-10.0.26300-SP0`), `Intel64 Family 6 Model 151 Stepping 2`.
- **Official line counter (`python sprint_count.py`):**
  ```text
     296  chronovm.py
     296  TOTAL of 300: inside the limit
          4 test file(s) not counted
  ```
- **Test suite (`python -m unittest discover -s tests -v`):** **`32 / 32` passing (`65.641s`, exit `0`)**:
  - `tests/test_acceptance.py`: `7 / 7` (unmodified)
  - `tests/test_adversarial.py`: `14 / 14`
  - `tests/test_v2_innovations.py`: `7 / 7` (updated `test_trace_deltas_and_conflict_detection` to assert true `["RW", "WW"]` instead of baseline's inverted `"WR"`)
  - `tests/test_differential.py`: `4 / 4` (**10,000 randomized 1–4 thread programs × 4 modes = 40,000 differential runs** vs independent exhaustive reference + 200 end-to-end SQLite DB runs + exact `WW`/`WR`/`RW` check + tampered state schema check)
- **Correctness bugs found & fixed:**
  1. Inverted `WR`/`RW` conflict classification and lost writer tracking on reads in `trace()`.
  2. Missing state schema validation inside `state()`/`step()`/`explore()`.
- **5-run benchmark (`time.perf_counter`, closed DB total bytes):**
  - `lost_update_4t.json`: Full `9,681` states / `478.77 ms` / `3,665,920 B` → **POR+Sym `153` states (-98.42%) / `26.19 ms` (18.28× faster) / `77,824 B` (47.1× smaller)**
  - `lost_update_3t.json`: Full `533` / `36.54 ms` / `208,896 B` → **POR+Sym `46` (-91.37%) / `16.86 ms` / `36,864 B`**
  - `mutex_fixed.json` (CAS spinlock, `safe`): Full `137` / `21.33 ms` / `69,632 B` → **POR+Sym `34` (-75.18%) / `18.13 ms` / `32,768 B`**
  - `lost_update.json` (2T): Full `41` / `15.32 ms` / `32,768 B` → **POR+Sym `15` (-63.41%) / `14.02 ms` / `20,480 B`**
  - `bounded_counter.json` (asymmetric): Full `159` / `22.99 ms` / `73,728 B` → **POR+Sym `97` (-38.99%) / `22.61 ms` / `57,344 B`**
- **Lane:** **Sprint** (`296 / 300`, stdlib only).
