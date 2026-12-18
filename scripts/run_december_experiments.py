"""Run the December 2026 experiments unattended, across quota days (DEC-054).

Experiments (all series v3, model pinned by BENCH_MODEL / --model, same settings as the official runs):
  A1..A4  ablations, MAS only, first 10 tasks of eval/tasks_v2.json, repeat 1
  R2, R3  repeats 2 and 3 of all 20 tasks for MAS, ChatDev and the single agent

Each step calls the normal benchmark runner with --resume --stop-at-budget. A step is finished when
results.csv holds the expected number of official rows for it. When the daily quota runs out the
script sleeps until midnight America/Los_Angeles (+10 min) and resumes; after a pass that left rows
missing with quota still available (provider 503 outages), it waits 20 minutes and tries again.

Usage:  python scripts/run_december_experiments.py [--model gemini-3.5-flash-lite] [--only A1,A2]
Log:    logs/december_experiments.log
"""
import argparse
import csv
import datetime as dt
import os
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(ROOT, "logs", "december_experiments.log")
SERIES = "v3"
MAX_PASSES = 15  # per step: bounds retries during long provider outages

STEPS = [
    # name, runner args, expected official rows as {(system, ablation, repeat_no): count}
    ("A1", ["--systems", "mas", "--tasks", "10", "--repeats", "1", "--repeat-no", "1", "--ablation", "A1"], {("mas", "A1", "1"): 10}),
    ("A2", ["--systems", "mas", "--tasks", "10", "--repeats", "1", "--repeat-no", "1", "--ablation", "A2"], {("mas", "A2", "1"): 10}),
    ("A3", ["--systems", "mas", "--tasks", "10", "--repeats", "1", "--repeat-no", "1", "--ablation", "A3"], {("mas", "A3", "1"): 10}),
    ("A4", ["--systems", "mas", "--tasks", "10", "--repeats", "1", "--repeat-no", "1", "--ablation", "A4"], {("mas", "A4", "1"): 10}),
    ("R2R3", ["--systems", "mas,chatdev,single", "--tasks", "20", "--repeats", "2", "--repeat-no", "2"],
     {(s, "A0", r): 20 for s in ("mas", "chatdev", "single") for r in ("2", "3")}),
    # DEC-056: iCoder-style baseline, 20 tasks x 3 repeats. Opt-in only: runs just with --only ICODER.
    ("ICODER", ["--systems", "icoder", "--tasks", "20", "--repeats", "3", "--repeat-no", "1"],
     {("icoder", "A0", r): 20 for r in ("1", "2", "3")}),
]
OPT_IN_STEPS = {"ICODER"}
# The maintainer approved the iCoder-style runs only after the repeats (15 Dec 2026): ICODER waits for R2R3.
REQUIRES = {"ICODER": {(s, "A0", r): 20 for s in ("mas", "chatdev", "single") for r in ("2", "3")}}


def log(msg):
    line = f"[{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def official_counts():
    counts = {}
    path = os.path.join(ROOT, "results.csv")
    if not os.path.exists(path):
        return counts
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r.get("series") == SERIES and str(r.get("official", "")).lower() in ("true", "1"):
                key = (r["system"], r.get("ablation") or "A0", str(r.get("repeat_no") or "1"))
                counts[key] = counts.get(key, 0) + 1
    return counts


def missing(expected):
    have = official_counts()
    return {k: v - have.get(k, 0) for k, v in expected.items() if have.get(k, 0) < v}


def remaining_quota():
    sys.path.insert(0, ROOT)
    from mas.core.governor import ProviderQuotaGovernor

    return int(ProviderQuotaGovernor().get_ledger_stats().get("remaining_internal_attempts", 0))


def pacific_tz():
    """America/Los_Angeles, or fixed UTC-8 when Windows has no time-zone data (no `tzdata` package).

    The quota governor (mas/core/governor.py) uses the same UTC-8 fallback, so both agree on the quota day.
    """
    try:
        return ZoneInfo("America/Los_Angeles")
    except Exception:
        return dt.timezone(dt.timedelta(hours=-8))


def seconds_until_reset(now=None):
    pt = pacific_tz()
    now = now or dt.datetime.now(pt)
    nxt = (now + dt.timedelta(days=1)).replace(hour=0, minute=10, second=0, microsecond=0)
    return (nxt - now).total_seconds(), nxt


def sleep_until_reset():
    secs, nxt = seconds_until_reset()
    log(f"Daily quota used up. Sleeping {secs / 3600:.1f} h until {nxt.isoformat()} (quota reset + 10 min).")
    time.sleep(max(60, secs))


def main():
    if os.name == "nt":
        # The user-site torchvision (0.15.2) does not match torch 2.15, so importing the embedder makes
        # Windows show an "Entry Point Not Found" dialog that freezes the runner until someone clicks OK.
        # Turn off those dialogs; child runners inherit the error mode and the load simply carries on.
        import ctypes
        ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x8000)  # SEM_FAILCRITICALERRORS | SEM_NOOPENFILEERRORBOX
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=os.environ.get("BENCH_MODEL") or "gemini-3.5-flash-lite")
    ap.add_argument("--only", default="", help="Comma-separated step names to run (default: all)")
    args = ap.parse_args()
    sys.path.insert(0, ROOT)
    from eval.runner import current_series
    if current_series() != SERIES:
        # DEC-061: the December experiments are the finished v3 series; MAS code has changed since.
        log(f"not started: config.yaml benchmark.series is {current_series()!r}, this driver is for {SERIES!r}.")
        return
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    only = {s.strip() for s in args.only.split(",") if s.strip()}
    # The embedding model is cached locally; offline mode stops a stalled Hugging Face version
    # check from hanging the runner (seen on 15 Dec: the runner sat idle for 20 min before any task).
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    base = [sys.executable, "-u", "-m", "eval.runner", "--benchmark", "--live", "--model", args.model,
            "--tasks-file", "eval/tasks_v2.json", "--require-embeddings", "--resume", "--stop-at-budget"]

    for name, step_args, expected in STEPS:
        if only and name not in only:
            continue
        if not only and name in OPT_IN_STEPS:
            continue
        if name in REQUIRES and missing(REQUIRES[name]):
            log(f"{name}: not started, because the steps it must follow are unfinished: {missing(REQUIRES[name])}.")
            continue
        for p in range(1, MAX_PASSES + 1):
            gap = missing(expected)
            if not gap:
                log(f"{name}: complete.")
                break
            log(f"{name}: pass {p}, missing official rows {gap}, quota left {remaining_quota()}.")
            if remaining_quota() < 20:
                sleep_until_reset()
                continue
            with open(LOG, "a", encoding="utf-8") as f:
                rc = subprocess.call(base + step_args, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                     stdout=f, stderr=subprocess.STDOUT)
            log(f"{name}: runner exited with code {rc}.")
            if not missing(expected):
                continue
            if remaining_quota() < 20:
                sleep_until_reset()
            else:
                log(f"{name}: rows still missing with quota left (likely provider outage); waiting 20 min.")
                time.sleep(20 * 60)
        else:
            log(f"{name}: stopped after {MAX_PASSES} passes; still missing {missing(expected)}.")
    log("All requested steps processed. Final counts: " + str({k: v for k, v in sorted(official_counts().items())}))


if __name__ == "__main__":
    log(f"driver started (pid {os.getpid()}, args {sys.argv[1:]})")
    try:
        main()
    except BaseException as exc:  # make even a crash of the driver itself visible in the log
        import traceback
        log("driver stopped by an error:\n" + traceback.format_exc())
        raise
