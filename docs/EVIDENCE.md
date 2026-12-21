# ChronoVM verification

[Source f3d867c](https://github.com/Kyzenkms/chronovm/tree/f3d867c6ab71a3babedbab0f64e8be74a28ac0f1) · [Six passing jobs](https://github.com/Kyzenkms/chronovm/actions/runs/50727146222) · [Walkthrough](DEMO_SCRIPT.md)

## Current results

Run `python sprint_count.py` and `python -m unittest discover -s tests -q` from the repository root. The counter reports **300/300**. All **56 tests** passed on Ubuntu and Windows using Python 3.11, 3.12 and 3.13.

| Search | Complete BFS | With both reductions | Verdict |
|---|---:|---:|---|
| Broken inventory | — | 28 | fail, inventory −1 |
| Fixed inventory | — | 7 | safe, expected 0 |
| Four-worker leader election | 5,265 | 56 | safe in both modes |

Counts are visited model states. A dash means this comparison was not recorded. The source and packaged build agreed on these results. The real-script stress test is timing dependent. A two-thread counter observed 147 of 200 updates in one Linux trial. The locked variant completed ten trials with exit 0. These are observations, not universal guarantees.

## Download integrity

The [build](../dist/chronovm.pyz) is a Python zipapp containing exactly one file, `__main__.py`, identical to `chronovm.py` at f3d867c. CI checks that the packaged source matches the repository on every push to main. Run the following checks from the repository root.

SHA-256 of the zipapp is `2c32f58e4d3d7769f6c6606e1a2a89ba85adf646f19803d8875d81529bb357b4`.

```sh
python -m zipfile -l dist/chronovm.pyz
python -c "import hashlib, pathlib; print(hashlib.sha256(pathlib.Path('dist/chronovm.pyz').read_bytes()).hexdigest())"
```

## Test coverage

| Suite | Tests | Scope |
| :--- | :---: | :--- |
| [`test_stress.py`](../tests/test_stress.py) | 8 | Real scripts, extra yields, arguments, exceptions, CLI exits, timeout, zipapp and external programs |
| [`test_check.py`](../tests/test_check.py) | 6 | CI exits, replay, file protection and transaction rollback |
| [`test_acceptance.py`](../tests/test_acceptance.py) | 7 | Unmodified original contract suite |
| [`test_adversarial.py`](../tests/test_adversarial.py) | 14 | Bool rejection, 64-bit wrap, tampering/cycles, `os._exit(0)` crash durability, CLI exits |
| [`test_v2_innovations.py`](../tests/test_v2_innovations.py) | 7 | `cas` semantics, spinlock proof, multi-thread POR, cycle proviso, conflict traces |
| [`test_differential.py`](../tests/test_differential.py) | 4 | **40,000 in-memory comparisons** (10,000 random 1–4T programs × 4 modes) vs exhaustive BFS + 200 DB checks |
| [`test_mutations.py`](../tests/test_mutations.py) | 2 | Classic protocols + **10 / 10** targeted code mutants killed |
| [`test_v6_integrity.py`](../tests/test_v6_integrity.py) | 8 | Corrupted root/ancestor/child/witness/BLOB/closed-DB regressions + **2 / 2** integrity mutants killed |

---

## Historical benchmarks

The next table records v6 measurements. Timing and storage reflect that machine and revision.

<div align="center">
  <img src="benchmarks.svg" alt="ChronoVM Full BFS vs POR+Symmetry benchmark chart" width="820" />
</div>

<sub>Measured with full lineage & persisted-row verification enabled · Python 3.13.3 (AMD64) · SQLite 3.49.1 · Windows 11 · `max_depth=64`, `max_states=10000` · 5-run median · closed DB total bytes in KiB (bytes / 1024).</sub>

| Protocol | Verdict | Full BFS | POR + Sym | Reduction | Time | DB Size |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: |
| `cas_leader_4t.json` | `safe` | 5,265 | **56** | **-98.94%** | 299.77 → **16.96 ms** | 1,964.0 → **36.0 KiB** |
| `lost_update_4t.json` | `fail` | 9,681 | **153** | **-98.42%** | 515.92 → **23.50 ms** | 3,580.0 → **76.0 KiB** |
| `mutex_3t.json` | `safe` | 1,659 | **90** | **-94.58%** | 83.73 → **19.01 ms** | 592.0 → **52.0 KiB** |
| `lost_update_3t.json` | `fail` | 533 | **46** | **-91.37%** | 34.62 → **15.49 ms** | 204.0 → **36.0 KiB** |
| `mutex_fixed.json` | `safe` | 137 | **34** | **-75.18%** | 19.80 → **15.12 ms** | 68.0 → **32.0 KiB** |
| `lost_update.json` | `fail` | 41 | **15** | **-63.41%** | 15.02 → **14.79 ms** | 32.0 → **20.0 KiB** |
| `peterson.json` | `safe` | 333 | **195** | **-41.44%** | 25.33 → **21.43 ms** | 128.0 → **88.0 KiB** |
| `peterson_broken.json` | `fail` | 602 | **364** | **-39.53%** | 34.71 → **26.40 ms** | 220.0 → **140.0 KiB** |
| `bounded_counter.json` | `fail` | 159 | **97** | **-38.99%** | 21.34 → **19.53 ms** | 72.0 → **56.0 KiB** |

---

## Earlier verification logs

- **Baseline through v4:** `sprint-v1` (`8a9da22`, 283 lines, 21 tests) → `baseline-v2` (`245d93a`, 298 lines, 28 tests) → v3 (`27b8bba`, 296 lines, 32 tests) → **ChronoVM v4** (`299 / 300` lines, 0 `E731` lambdas, 0 semicolons, 0 lines > 120 chars, 34 tests incl. 10k diff + 10/10 mutants killed).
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

### v6 integrity hardening and benchmarks

- **Defects resolved (`297 / 300` counted lines, `0` > 120 chars, `0` semicolons, `0` multi-imports):**
  1. `VM.state(node)` now reconstructs state via `self._lineage(node)[2]` instead of raw `json.loads()`, eliminating false `SAFE` verdicts on corrupted roots, ancestors, metadata, or states.
  2. `VM._lineage()` and `VM._persist()` explicitly guard `self._closed` and raise `ValueError("database closed")` (instead of `sqlite3.ProgrammingError`).
  3. `VM._parse_meta()` verifies all metadata values are strings (rejecting SQLite BLOB tampering with `ValueError` instead of `TypeError`).
  4. `VM._persist(pend)` verifies every persisted `(parent, tid, state)` row after `INSERT OR IGNORE` so pre-existing poisoned child rows are caught on `step()` and all 4 `(por, sym)` modes of `explore()` (including `SAFE`/`UNKNOWN` returns).
  5. `VM.step()` verifies `self._lineage(cid)` before returning `cid`; `VM.explore()` verifies `self._lineage(cid)` before returning any `fail` witness and `self._lineage(node)` before returning `safe`.
- **Verification:** `42 / 42` tests passing (34 preserved + 8 new in `tests/test_v6_integrity.py`, **12 / 12 mutants killed** incl. 2 integrity mutants, **40,000 differential runs** with `0` false verdicts).
- **5-run median benchmarks** (Python 3.13.3, Windows 11, closed DB bytes in KiB = bytes/1024, `max_depth=64`, `max_states=10000`):
  - `cas_leader_4t.json` (`safe`): `5,265 -> 56` (`-98.94%`), `299.77 -> 16.96 ms` (`17.7x`), `1,964.0 -> 36.0 KiB` (`54.6x`)
  - `lost_update_4t.json` (`fail`): `9,681 -> 153` (`-98.42%`), `515.92 -> 23.50 ms` (`22.0x`), `3,580.0 -> 76.0 KiB` (`47.1x`)
  - `mutex_3t.json` (`safe`): `1,659 -> 90` (`-94.58%`), `83.73 -> 19.01 ms` (`4.4x`), `592.0 -> 52.0 KiB` (`11.4x`)
  - `lost_update_3t.json` (`fail`): `533 -> 46` (`-91.37%`), `34.62 -> 15.49 ms` (`2.2x`), `204.0 -> 36.0 KiB` (`5.7x`)
  - `mutex_fixed.json` (`safe`): `137 -> 34` (`-75.18%`), `19.80 -> 15.12 ms`, `68.0 -> 32.0 KiB`
  - `lost_update.json` (`fail`): `41 -> 15` (`-63.41%`), `15.02 -> 14.79 ms`, `32.0 -> 20.0 KiB`
  - `peterson.json` (`safe`): `333 -> 195` (`-41.44%`), `25.33 -> 21.43 ms`, `128.0 -> 88.0 KiB`
  - `peterson_broken.json` (`fail`): `602 -> 364` (`-39.53%`), `34.71 -> 26.40 ms`, `220.0 -> 140.0 KiB`
  - `bounded_counter.json` (`fail`): `159 -> 97` (`-38.99%`), `21.34 -> 19.53 ms`, `72.0 -> 56.0 KiB`
