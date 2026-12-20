"""Run the held-out v4 test unattended, across quota days (DEC-062).

MAS (series v4) and the unchanged iCoder-style baseline on the 20 held-out tasks in
eval/tasks_heldout_v4.json, 3 repeats each, same model and settings as every official run.
Both systems run on each task before the next task starts, so a stop leaves complete pairs.

The runner is called with --resume --stop-at-budget. The test is finished when results.csv holds
60 official v4 rows per system for the held-out tasks. When the daily quota cannot cover one more
task, the script sleeps until midnight America/Los_Angeles (+10 min) and resumes; after a pass
that left rows missing with quota still available (provider outages), it waits 20 minutes.

Usage:  python scripts/run_heldout_v4.py [--model gemini-3.5-flash-lite]
Log:    logs/heldout_v4.log
"""
import argparse
import csv
import datetime as dt
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from scripts.run_december_experiments import seconds_until_reset  # noqa: E402  (UTC-8 fallback, DEC-058)

LOG = os.path.join(ROOT, "logs", "heldout_v4.log")
SERIES = "v4"
TASKS_FILE = "eval/tasks_heldout_v4.json"
SYSTEMS = ("mas", "icoder")
REPEATS = ("1", "2", "3")
MAX_PASSES = 20


def task_ids():
    with open(os.path.join(ROOT, TASKS_FILE), encoding="utf-8") as fh:
        return {t["task_id"] for t in json.load(fh)}


def expected():
    return {(s, "A0", r): len(task_ids()) for s in SYSTEMS for r in REPEATS}


def min_quota_for_one_task():
    from eval.runner import TASK_REQUEST_RESERVE
    return sum(TASK_REQUEST_RESERVE.get(s, 16) for s in SYSTEMS)


def log(msg):
    line = f"[{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def official_counts(results_path=os.path.join(ROOT, "results.csv")):
    ids, counts = task_ids(), {}
    if not os.path.exists(results_path):
        return counts
    with open(results_path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if (r.get("series") == SERIES and r.get("task_id") in ids
                    and str(r.get("official", "")).lower() in ("true", "1")):
                key = (r["system"], r.get("ablation") or "A0", str(r.get("repeat_no") or "1"))
                counts[key] = counts.get(key, 0) + 1
    return counts


def missing():
    have = official_counts()
    return {k: v - have.get(k, 0) for k, v in expected().items() if have.get(k, 0) < v}


def remaining_quota():
    from mas.core.governor import ProviderQuotaGovernor
    return int(ProviderQuotaGovernor().get_ledger_stats().get("remaining_internal_attempts", 0))


def sleep_until_reset():
    secs, nxt = seconds_until_reset()
    log(f"Not enough quota for one more task. Sleeping {secs / 3600:.1f} h until {nxt.isoformat()} (quota reset + 10 min).")
    time.sleep(max(60, secs))


def main():
    if os.name == "nt":  # suppress the torchvision "Entry Point Not Found" dialog (DEC-054)
        import ctypes
        ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x8000)
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=os.environ.get("BENCH_MODEL") or "gemini-3.5-flash-lite")
    args = ap.parse_args()
    from eval.runner import current_series
    if current_series() != SERIES:
        log(f"not started: config.yaml benchmark.series is {current_series()!r}, this test needs {SERIES!r}.")
        return
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    cmd = [sys.executable, "-u", "-m", "eval.runner", "--benchmark", "--live", "--model", args.model,
           "--tasks-file", TASKS_FILE, "--require-embeddings", "--resume", "--stop-at-budget",
           "--systems", ",".join(SYSTEMS), "--tasks", str(len(task_ids())), "--repeats", str(len(REPEATS)),
           "--repeat-no", REPEATS[0]]
    need = min_quota_for_one_task()
    for p in range(1, MAX_PASSES + 1):
        gap = missing()
        if not gap:
            log("Held-out v4 test: complete.")
            break
        log(f"pass {p}, missing official rows {gap}, quota left {remaining_quota()} (one task needs up to {need}).")
        if remaining_quota() < need:
            sleep_until_reset()
            continue
        with open(LOG, "a", encoding="utf-8") as f:
            rc = subprocess.call(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT)
        log(f"runner exited with code {rc}.")
        if not missing():
            continue
        if remaining_quota() < need:
            sleep_until_reset()
        else:
            log("rows still missing with quota left (likely provider outage); waiting 20 min.")
            time.sleep(20 * 60)
    else:
        log(f"stopped after {MAX_PASSES} passes; still missing {missing()}.")
    log("Final counts: " + str(dict(sorted(official_counts().items()))))


if __name__ == "__main__":
    log(f"driver started (pid {os.getpid()}, args {sys.argv[1:]})")
    try:
        main()
    except BaseException:
        import traceback
        log("driver stopped by an error:\n" + traceback.format_exc())
        raise
