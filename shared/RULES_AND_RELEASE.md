# Rules and release checklist
Official source: https://codeolympics.com/winter-2026/brief/ (checked 2026-12-19).
Official counter: https://codeolympics.com/winter-2026/sprint_count.py
Registration: https://tally.so/r/5Xb5RQ

- Window: 18 Dec 18:00 UTC to 21 Dec 18:00 UTC; all submitted project code must be written inside it. Commit often. AI allowed; disclose how and understand every part.
- One team (1–4), one submission/project/lane. Lane chosen at submission. Resubmission before deadline is allowed; latest judged.
- Sprint: standard library only; maximum 300 nonblank/noncomment source lines across languages; each line over 120 chars is counted as ceil(length/120). Genuine tests, docs, configs, data, lock files and Python docstrings are exempt; do not hide production logic there. Official counter is authoritative, subject to human review. If over limit or using outside packages, a Sprint submission moves to Freestyle, NOT Precision. Intentionally select Precision before submission if appropriate.
- Rubric: functionality 30%, mastery 30%, quality 20%, innovation 20%. No extra reward for exactly 300 lines. Aim <=280, hard maximum 300.
- Public repository through Jan 8, README with lane, commands, decisions, AI use; live link/build/short video; every registered member's email in submission only. No secrets. Under-18 entrants need guardian consent by email and prize goes to guardian.

## Release evidence (do not fabricate)
- [ ] Download official counter into repository; run `python3 sprint_count.py`; capture unedited output and commit hash. Audit every source, including HTML/JS/CSS and any generated code. No production imports from tests.
- [ ] Run `python -m unittest discover -s tests -v` from clean clone with no third-party dependencies.
- [ ] Execute documented demo from fresh temporary workspace; test malformed input and exit codes.
- [ ] Record median and max of five measured runs, hardware, Python version, dataset size, bounds, and command. No predicted speed presented as measured.
- [ ] README states exact supported scope and important unsupported cases. Cite prior art, not 'world first'.
- [ ] Record short real demo; no precomputed result presented as live. Confirm no hidden data/config logic.
- [ ] Verify fresh clone, public visibility, README and submission receipt. Submit only one project.

## Selection gates
For each candidate, record PASS/FAIL with command and output: official count <=300; zero outside runtime deps; all supplied acceptance tests; at least 8 added independent adversarial tests; deterministic output on same inputs; clean-clone demo; accurate limitations and prior art; user can explain the core algorithm. Any missing mandatory gate disqualifies Sprint readiness. If neither qualifies, select the most correct complete candidate and explicitly consider Precision. Do not claim that Precision is easier. Do not assign winning probabilities.

If both pass, rate each 0–5 with concrete evidence for functionality, useful features per line, readable code and differentiation. Multiply by .30/.30/.20/.20 respectively. Use score only as an internal tie-breaker, not a predicted judge score. Prefer a smaller truthful scope over a larger fragile one.
