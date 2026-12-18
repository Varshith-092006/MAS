"""DEC-062: held-out task selection and the held-out driver's row counting (offline)."""
import csv
import json
import os

from scripts import run_heldout_v4 as drv
from scripts.select_heldout_tasks import select, used_names

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_selection_is_deterministic_disjoint_and_matches_the_frozen_file():
    tasks = select(write=False)
    with open(os.path.join(ROOT, "eval", "tasks_heldout_v4.json"), encoding="utf-8") as fh:
        assert tasks == json.load(fh)
    assert len(tasks) == 20 and len({t["name"].lower() for t in tasks}) == 20
    assert not {t["name"].lower() for t in tasks} & used_names()
    assert all(40 <= t["word_count"] <= 80 for t in tasks)


def test_driver_counts_only_official_v4_rows_of_heldout_tasks(tmp_path):
    path = tmp_path / "results.csv"
    rows = [
        ("srddh_educ_01", "mas", "v4", "True"),   # counted
        ("srddh_educ_01", "icoder", "v4", "False"),  # not official
        ("srddh_educ_01", "mas", "v3", "True"),   # other series
        ("srdd_educ_01", "mas", "v4", "True"),    # not a held-out task
    ]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["task_id", "system", "series", "official", "ablation", "repeat_no"])
        for t, s, ser, off in rows:
            w.writerow([t, s, ser, off, "A0", "1"])
    assert drv.official_counts(str(path)) == {("mas", "A0", "1"): 1}
    assert sum(drv.expected().values()) == 120
