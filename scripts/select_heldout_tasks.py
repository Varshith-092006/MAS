"""Select 20 NEW held-out SRDD tasks for the v4 test (DEC-062).

Same method as scripts/select_tasks.py (4 tasks per major category, 40-80 word descriptions, no
duplicate names), but with a different fixed seed and excluding every task already used in
eval/tasks.json or eval/tasks_v2.json, so neither MAS nor the iCoder-style baseline was developed
or tuned on them. Writes eval/tasks_heldout_v4.json and records its SHA-256 in the manifest.

The output is deterministic: running the script again gives the same file and hash.
"""

import csv
import hashlib
import json
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from scripts.select_tasks import CATEGORY_MAP  # noqa: E402

SEED = 20261218  # fixed before selection (DEC-062)
OUT = os.path.join(ROOT, "eval", "tasks_heldout_v4.json")
MANIFEST = os.path.join(ROOT, "eval", "benchmark_manifest.json")
PREFIX = {"Education": "educ", "Work": "work", "Life": "life", "Games": "game", "Creation": "crea"}


def used_names():
    names = set()
    for rel in ("eval/tasks.json", "eval/tasks_v2.json"):
        path = os.path.join(ROOT, rel)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            data = data.get("tasks", data) if isinstance(data, dict) else data
            names |= {str(t.get("name", "")).replace("_", " ").strip().lower() for t in data}
    return names - {""}


def select(csv_path=os.path.join(ROOT, "data_attribute_format.csv"), seed=SEED, write=True):
    exclude = used_names()
    with open(csv_path, encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    by_major = {c: [] for c in PREFIX}
    seen = set()
    for r in rows:
        major = CATEGORY_MAP.get(r.get("Category", "").strip())
        desc = r.get("Description", "").strip()
        name = r.get("Name", "").strip().replace("_", " ")
        if not major or not 40 <= len(desc.split()) <= 80:
            continue
        key = name.lower()
        if key in seen or key in exclude:
            continue
        seen.add(key)
        by_major[major].append({"name": name, "description": desc, "category": major,
                                "subcategory": r.get("Category", "").strip(), "word_count": len(desc.split())})
    rng = random.Random(seed)
    tasks = []
    for cat, prefix in PREFIX.items():
        picked = sorted(rng.sample(sorted(by_major[cat], key=lambda t: t["name"]), 4), key=lambda t: t["name"])
        for i, t in enumerate(picked, 1):
            tasks.append({"task_id": f"srddh_{prefix}_{i:02d}", **t})
    assert not ({t["name"].lower() for t in tasks} & exclude), "a held-out task overlaps an earlier task"
    if write:
        with open(OUT, "w", encoding="utf-8") as fh:
            json.dump(tasks, fh, indent=2)
        with open(OUT, "rb") as fh:
            sha = hashlib.sha256(fh.read()).hexdigest()
        with open(MANIFEST, encoding="utf-8") as fh:
            manifest = json.load(fh)
        manifest["tasks_heldout_v4_sha256"] = sha
        with open(MANIFEST, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=2)
        print(f"Saved {len(tasks)} held-out tasks to {OUT}\nSHA-256: {sha}")
        for t in tasks:
            print(f"  [{t['task_id']}] {t['category']}/{t['subcategory']} ({t['word_count']} words) {t['name']}")
    return tasks


if __name__ == "__main__":
    select()
