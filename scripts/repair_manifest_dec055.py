"""DEC-055 repair of eval/benchmark_manifest.json (safe to run more than once).

Two runner flaws, both fixed in eval/runner.py on 2026-12-15, damaged the record-keeping:

1. The runner saved results only at the end of a step. When a runner was stopped mid-step, the
   tasks it had already finished were never written to the manifest, and the next run re-ran them.
   The protocol says the official result is the FIRST attempt without an infrastructure failure,
   so the lost first attempts are restored here from mas.db (every metric is stored there) and the
   re-runs become ordinary non-official later attempts.
2. The runner picked new run IDs by looking only at mas.db. DEC-052 had removed old rows from
   mas.db, so new runs reused old IDs and overwrote those old manifest records. The originals are
   still in git (HEAD); they are put back under manifest["superseded_runs"] so no history is lost
   and they cannot take part in official-row selection.

Usage:  python scripts/repair_manifest_dec055.py [--dry-run]
"""
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from eval.reports import export_results_csv  # noqa: E402
from eval.runner import MANIFEST_FILE, count_code_loc, load_benchmark_manifest, update_benchmark_manifest  # noqa: E402

# First attempts that finished but were lost when their runner was stopped (see DECISIONS.md DEC-055).
LOST_FIRST_ATTEMPTS = [
    # run_id, task_id, task_name, ablation, repeat_no
    ("mas_srdd_educ_01_r1", "srdd_educ_01", "BookLift", "A1", 1),
    ("mas_srdd_educ_02_r1", "srdd_educ_02", "Bookshelf Manager", "A1", 1),
    ("mas_srdd_educ_03_r1", "srdd_educ_03", "Culture Reflection", "A1", 1),
    ("mas_srdd_educ_01_r1_attempt4", "srdd_educ_01", "BookLift", "A3", 1),
    ("mas_srdd_educ_02_r1_attempt4", "srdd_educ_02", "Bookshelf Manager", "A3", 1),
    # the repeats driver died at about 13:46 IST on 15 Dec, after these two finished (DEC-057)
    ("mas_srdd_work_01_r2", "srdd_work_01", "Code Complexity Visualization", "A0", 2),
    ("cd_srdd_work_01_r2", "srdd_work_01", "Code Complexity Visualization", "A0", 2),
]
MODEL = "gemini-3.5-flash-lite"


def record_from_db(con, run_id, task_id, task_name, ablation, repeat_no=1):
    run = con.execute("select status, started_at, finished_at, workspace_path, evaluation_id, system from runs where run_id=?",
                      (run_id,)).fetchone()
    if not run or run[0] != "COMPLETED":
        raise SystemExit(f"{run_id}: not a completed run in mas.db, refusing to restore")
    ev = con.execute("select ablation, repeat_no from evaluations where evaluation_id=?", (run[4],)).fetchone()
    if not ev or ev[0] != ablation or int(ev[1]) != repeat_no:
        raise SystemExit(f"{run_id}: mas.db says ablation/repeat {ev}, expected {ablation}/{repeat_no}")
    if m_quality_missing(con, run_id):
        raise SystemExit(f"{run_id}: no scores in mas.db, refusing to restore")
    m = dict(con.execute("select metric_name, metric_value from metrics where run_id=?", (run_id,)).fetchall())
    calls = con.execute("select agent, input_tokens, output_tokens, total_tokens, latency_ms, cost, actual_model "
                        "from model_calls where run_id=?", (run_id,)).fetchall()
    if any(c[6] and c[6] != MODEL for c in calls):
        raise SystemExit(f"{run_id}: served model differs from {MODEL}")
    breakdown = {}
    for agent, it, ot, tt, lat, cost, _ in calls:
        b = breakdown.setdefault(agent, {"calls": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0,
                                         "latency_ms": 0, "cost": 0.0})
        b["calls"] += 1
        b["input_tokens"] += it or 0
        b["output_tokens"] += ot or 0
        b["total_tokens"] += tt or 0
        b["latency_ms"] += lat or 0
        b["cost"] += cost or 0.0
    tokens = sum(b["total_tokens"] for b in breakdown.values())
    t0 = datetime.fromisoformat(run[1])
    t1 = datetime.fromisoformat(run[2])
    q = m["quality"]
    system = run[5]
    # ChatDev's wall-clock time is not stored in mas.db (its row is written at the end), so it stays unknown.
    wall = round((t1 - t0).total_seconds(), 2) if system != "chatdev" else None
    return {
        "run_id": run_id, "task_id": task_id, "task_name": task_name, "system": system, "model": MODEL,
        "repeat_no": repeat_no, "ablation": ablation, "quality": q,
        "quality_per_1k_tokens": round(q / (tokens / 1000), 4) if tokens else None,
        "completeness": m.get("completeness"), "executability": m.get("executability"),
        "consistency": m.get("consistency"), "consistency_method": "embedding", "shared_test": m.get("shared_test"),
        "ruff": m.get("ruff"), "bandit": m.get("bandit"), "radon": m.get("radon"),
        "tokens": tokens, "cost": 0.0, "llm_calls": len(calls),
        "wall_clock_seconds": wall,
        "loc": count_code_loc(run[3]) if run[3] and os.path.isdir(run[3]) else None,
        "agent_breakdown": breakdown,
        "iterations": None, "shipped_iteration": None, "complexity": None,  # not stored in mas.db
        "status": "COMPLETED", "execution_mode": "LIVE_API", "token_provenance": "PROVIDER_REPORTED",
        "is_live_benchmark": True, "timestamp_utc": t1.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "provider": "gemini", "series": "v3",
        "restored_by": "DEC-055: finished first attempt lost when its runner was stopped; restored from mas.db",
    }


def m_quality_missing(con, run_id):
    row = con.execute("select metric_value from metrics where run_id=? and metric_name='quality'", (run_id,)).fetchone()
    return row is None or row[0] is None


def main():
    dry = "--dry-run" in sys.argv
    head = json.loads(subprocess.check_output(["git", "show", "HEAD:eval/benchmark_manifest.json"], cwd=ROOT))
    head_runs = {r["run_id"]: r for r in head["runs"]}
    man = load_benchmark_manifest(MANIFEST_FILE)
    cur = {r["run_id"]: r for r in man["runs"]}
    superseded = {r["run_id"] + "@" + str(r.get("timestamp_utc")): r for r in man.get("superseded_runs", [])}

    def same(a, b):
        keys = ("ablation", "repeat_no", "series", "timestamp_utc", "model")
        return all(a.get(k) == b.get(k) for k in keys)

    # 1. old records that a December run overwrote -> superseded_runs
    moved = []
    for rid, old in head_runs.items():
        if rid in cur and not same(cur[rid], old):
            key = rid + "@" + str(old.get("timestamp_utc"))
            if key not in superseded:
                superseded[key] = dict(old, superseded_note="DEC-055: run ID reused by a December run; original kept here")
                moved.append(rid)

    # 2. lost first attempts -> runs (the old record holding the same ID is kept in superseded_runs)
    con = sqlite3.connect(os.path.join(ROOT, "mas.db"))
    restored = []
    for rid, tid, tname, abl, rep_no in LOST_FIRST_ATTEMPTS:
        rec = record_from_db(con, rid, tid, tname, abl, rep_no)
        existing = cur.get(rid)
        if existing and existing.get("restored_by"):
            continue
        if existing and not same(existing, rec):
            key = rid + "@" + str(existing.get("timestamp_utc"))
            superseded.setdefault(key, dict(existing, superseded_note="DEC-055: ID holds a restored first attempt; original kept here"))
            if rid not in moved:
                moved.append(rid)
        restored.append(rec)

    print(f"old records preserved in superseded_runs: {len(moved)} {sorted(moved)}")
    for r in restored:
        print(f"restore {r['run_id']} {r['ablation']} quality={r['quality']} tokens={r['tokens']} calls={r['llm_calls']}")
    if dry:
        print("dry run: nothing written")
        return
    man["superseded_runs"] = list(superseded.values())
    with open(MANIFEST_FILE, "w", encoding="utf-8") as f:
        json.dump(man, f, indent=2)
    man = update_benchmark_manifest(restored)  # re-runs official-row selection over all runs
    export_results_csv(man.get("runs", []), os.path.join(ROOT, "results.csv"))
    official = {(r["task_id"], r["ablation"]): (r["run_id"], r["quality"]) for r in man["runs"]
                if r.get("series") == "v3" and r.get("official") and r.get("restored_by")}
    for k in sorted(official):
        print("official", k, official[k])


if __name__ == "__main__":
    main()
