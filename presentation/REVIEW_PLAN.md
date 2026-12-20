# MAS: plan for the remaining reviews (B-section, 2026-27)

The project and all experiments are finished: 280 official runs on the main 20 tasks (DEC-059) and 120 on 20 held-out tasks (DEC-063).
What is left: presenting at each review, the journal submission and the report.
Each review below shows one new layer on top of the previous one, so nothing has to be built at the last minute.

| Date | Event | What to show |
|---|---|---|
| 08-01-2027 | Review 3 | Full results with 3 repeats + ablation study + live demo |
| 05-02-2027 | Review 4 | Held-out validation (20 new tasks) + paper draft (IEEE) + testing + limitations |
| before April | Journal | Submit the paper (with the guide's approval) |
| 26-04-2027 | Report | Project report (chapters below) |
| 28-04-2027 | Internal presentation | Final deck + demo + paper status |

## Decks (ready, built from the data)

Each review shows progress on the previous one; the final deck ends with the result.

| Review | Deck | Slides | Focus |
|---|---|---|---|
| Review 3 (08-01-2027) | `presentation/MAS_Review3_Results.pptx` | 16 | 3 repeats, paired tests, cost, ablations, iCoder-style head-to-head, demo |
| Review 4 (05-02-2027) | `presentation/MAS_Review4_Paper_Validation.pptx` | 13 | Feature checklist, held-out test on 20 new tasks, testing, limitations, paper |
| Internal (28-04-2027) | `presentation/MAS_Final_Presentation.pptx` | 34 | Complete project, all results, ending on the final result |

Every deck has 2×2 code slides (Review 3: 2, Review 4: 2, final: 4) with real excerpts and line numbers, rendered by
`presentation/deck_tools/code_images.py` from the current code. Rebuild all three: `python presentation/deck_tools/build_review_decks.py`. The paper (`python paper/build_paper.py`) now
includes the held-out replication (Table "Held-out replication"). The project report (26-04-2027) is left until the
college template is available; the chapter sources are listed below.

## Before 21 Dec 2026 (while Claude Pro is still active)

Everything below is already in the repository and runs without any AI help:

- `python scripts/run_december_experiments.py --model gemini-3.5-flash-lite`: restarts the experiments where they stopped (safe to run again; it skips finished runs).
- `python paper/build_paper.py`: rebuilds the paper (`paper/MAS_paper.tex` and `paper/MAS_paper.pdf`) from `results.csv`.
- `python scripts/make_report.py` and `python scripts/make_dashboard.py`: rebuild the result reports.
- `pytest tests/ -q`: 411 tests, about 3-10 minutes.
- Progress log: `logs/december_experiments.log`.

Keep the laptop on and plugged in until the log says "All requested steps processed".

## Review 3 (08-01-2027): results

Goal: show that the result is not luck.

1. Recap in 3 slides: problem, iCoder as the existing system, MAS architecture (from the 2nd review deck).
2. Main results with 3 repeats: quality, runs that work, tokens and calls per task, 95% CI (Table I of the paper).
3. Paired tests: MAS vs ChatDev and MAS vs single agent (Table II).
4. Ablation study A1-A4: which design choice matters most (Table IV, Fig. 3).
5. Results by category (Table III).
6. Live demo: run one requirement in the UI, open the generated program with "Run Program".
7. Expected questions: see `presentation/review_QA.md` (20 answered questions).

Source of every number: `python paper/build_paper.py` prints them, and the paper tables are generated from the same file.

## Review 4 (05-02-2027): paper and validation

Goal: show the work is ready to publish.

1. The paper (`paper/MAS_paper.pdf`): structure, contributions, results.
2. Held-out test: 20 new tasks, rules fixed first (DEC-062, DEC-063).
3. Testing: 411 automated tests, no network calls in tests, frozen evaluator, fair-comparison rules (same model, same text, same token measurement).
4. Threats to validity and limitations (paper section VI, `PAPER_MAPPING.md` "Honest gaps").
5. Comparison with iCoder's published numbers (indicative only: different model and tasks).
6. Plan for submission: target journal chosen with the guide.

Journal: the college asks for a reputed journal. Pick it with the guide (Scopus-indexed or UGC-CARE listed). Check the
journal's own template; the `.tex` uses the IEEE conference class and can be moved to another class. Upload
`paper/MAS_paper.tex` plus `paper/figures/` to Overleaf to compile the final PDF.

## Project report (26-04-2027): chapters

Most text already exists; this is where each chapter comes from.

| Chapter | Source in the repo |
|---|---|
| 1 Introduction | paper section I |
| 2 Literature survey | paper section II, `PAPER_MAPPING.md` |
| 3 Existing system (iCoder) and its drawbacks | 2nd review deck, review_QA.md |
| 4 Proposed system and architecture | paper section III, HLD/LLD documents |
| 5 Implementation (modules, agents, UI) | `mas/`, `frontend/`, screenshots in `presentation/screenshots` |
| 6 Testing | `tests/`, DECISIONS.md |
| 7 Results and discussion | paper sections V-VI, `reports/` |
| 8 Conclusion and future work | paper section VII |
| Appendix | DECISIONS.md summary, setup guide (`RUN_FINAL.md`) |

## Internal presentation (28-04-2027)

Final deck = 2nd review deck + Review 3 results + Review 4 paper status, about 20 slides, plus the live demo.
Practise the demo on the presentation laptop the day before. The UI runs without an API key for browsing results.

## Division of work

Presenter names stay blank until the team decides (as agreed). Suggested split by topic, four people:

| Part | Topics |
|---|---|
| Person 1 | Problem, iCoder (existing system), literature |
| Person 2 | MAS architecture, agents, deterministic checks |
| Person 3 | Benchmark setup, metrics, results, statistics |
| Person 4 | UI demo, testing, limitations, paper status |
