# Candidate evidence — ChronoVM v4 (Sprint)

- **Baseline tags → final:** `sprint-v1` (`8a9da22`, 283 lines, 21 tests) → `baseline-v2` (`245d93a`, 298 lines, 28 tests) → v3 (`27b8bba`, 296 lines, 32 tests) → **ChronoVM v4** (`299 / 300` lines, 0 `E731` lambdas, 0 semicolons, 0 lines > 120 chars, 34 tests incl. 10k diff + 10/10 mutants killed).
- **Environment:** Python 3.13.3 (AMD64), SQLite 3.49.1, Windows 11 (`Windows-11-10.0.26300-SP0`), `Intel64 Family 6 Model 151 Stepping 2`.
- **Official counter (`python sprint_count.py`):**
  ```text
     299  chronovm.py
     299  TOTAL of 300: inside the limit
          5 test file(s) not counted
  ```
- **5-run warm benchmark (`time.perf_counter`, `max_depth=64`, `max_states=10000`, closed DB total bytes):**
  - `cas_leader_4t.json`: Full `5,265` / `269.39 ms` / `2,011,136 B` → **POR+Sym `56` (-98.94%) / `16.95 ms` (max `19.37 ms`) / `36,864 B` (54.6× smaller)** (`safe`)
  - `lost_update_4t.json`: Full `9,681` / `478.77 ms` / `3,665,920 B` → **POR+Sym `153` (-98.42%) / `26.19 ms` (max `26.60 ms`) / `77,824 B` (47.1× smaller)** (`fail`)
  - `mutex_3t.json`: Full `1,659` / `80.53 ms` / `606,208 B` → **POR+Sym `90` (-94.58%) / `20.82 ms` (max `21.50 ms`) / `53,248 B` (11.4× smaller)** (`safe`)
  - `lost_update_3t.json`: Full `533` / `36.54 ms` / `208,896 B` → **POR+Sym `46` (-91.37%) / `16.86 ms` / `36,864 B`** (`fail`)
  - `mutex_fixed.json`: Full `137` / `21.33 ms` / `69,632 B` → **POR+Sym `34` (-75.18%) / `18.13 ms` / `32,768 B`** (`safe`)
  - `lost_update.json`: Full `41` / `15.32 ms` / `32,768 B` → **POR+Sym `15` (-63.41%) / `14.02 ms` / `20,480 B`** (`fail`)
  - `peterson.json`: Full `333` / `24.98 ms` / `131,072 B` → **POR+Sym `195` (-41.44%) / `22.08 ms` (max `24.73 ms`) / `90,112 B`** (`safe`)
  - `peterson_broken.json`: Full `602` / `37.15 ms` / `225,280 B` → **POR+Sym `364` (-39.53%) / `27.63 ms` (max `32.40 ms`) / `143,360 B`** (`fail`)
  - `bounded_counter.json`: Full `159` / `22.99 ms` / `73,728 B` → **POR+Sym `97` (-38.99%) / `22.61 ms` / `57,344 B`** (`fail`)
- **Lane:** **Sprint** (`299 / 300`, stdlib only).
