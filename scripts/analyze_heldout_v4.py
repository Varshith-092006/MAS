"""Apply the pre-registered DEC-062 rules (H1-H5) to the held-out v4 runs.

Reads the official v4 rows for the tasks in eval/tasks_heldout_v4.json from the manifest, uses
per-task means over the 3 repeats, and runs exactly the tests in paper/build_paper.py (two-sided
paired Wilcoxon, d_z, 10,000-resample bootstrap CI with seed 42). Prints "NOT RUN" if any
(task, system, repeat) row is missing. Writes eval/heldout_v4_results.json.
"""
import json
import os
import statistics as st

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# The same three helpers as paper/build_paper.py (copied: importing that script builds the paper).
def wilcoxon(a, b):
    from scipy import stats
    d = [x - y for x, y in zip(a, b)]
    if all(abs(x) < 1e-12 for x in d):
        return 1.0
    return float(stats.wilcoxon(a, b).pvalue)


def dz(a, b):
    d = np.array(a) - np.array(b)
    return float(d.mean() / d.std(ddof=1)) if len(d) > 1 and d.std(ddof=1) > 0 else 0.0


def fmt_p(p):
    return "< 0.0001" if p < 0.0001 else f"{p:.4f}" if p < 0.01 else f"{p:.2f}"

REPEATS = ("1", "2", "3")
SYSTEMS = ("mas", "icoder")


def load():
    with open(os.path.join(ROOT, "eval", "tasks_heldout_v4.json"), encoding="utf-8") as fh:
        task_ids = [t["task_id"] for t in json.load(fh)]
    with open(os.path.join(ROOT, "eval", "benchmark_manifest.json"), encoding="utf-8") as fh:
        runs = json.load(fh).get("runs", [])
    rows = [r for r in runs if r.get("official") and r.get("series") == "v4" and r.get("task_id") in task_ids
            and (r.get("ablation") or "A0") == "A0" and str(r.get("repeat_no")) in REPEATS and r.get("system") in SYSTEMS]
    return task_ids, rows


def analyse(task_ids, rows):
    have = {(r["task_id"], r["system"], str(r["repeat_no"])) for r in rows}
    need = {(t, s, rp) for t in task_ids for s in SYSTEMS for rp in REPEATS}
    if need - have:
        return {"status": "NOT RUN", "missing": sorted(need - have)}
    num = lambda r, k: float(r.get(k) or 0.0)  # noqa: E731

    def tmean(system, fn):
        by = {}
        for r in rows:
            if r["system"] == system:
                by.setdefault(r["task_id"], []).append(fn(r))
        return [st.mean(by[t]) for t in task_ids]

    q = {s: tmean(s, lambda r: num(r, "quality")) for s in SYSTEMS}
    tok = {s: tmean(s, lambda r: num(r, "tokens")) for s in SYSTEMS}
    calls = {s: tmean(s, lambda r: num(r, "llm_calls")) for s in SYSTEMS}
    q1k = {s: tmean(s, lambda r: num(r, "quality") / (num(r, "tokens") / 1000) if num(r, "tokens") else 0.0) for s in SYSTEMS}
    runs_ok = {s: sum(1 for r in rows if r["system"] == s and num(r, "executability") >= 1) for s in SYSTEMS}
    comp = {s: tmean(s, lambda r: num(r, "completeness")) for s in SYSTEMS}
    cons = {s: tmean(s, lambda r: num(r, "consistency")) for s in SYSTEMS}

    diff = [a - b for a, b in zip(q["mas"], q["icoder"])]
    rng = np.random.default_rng(42)
    boots = [float(np.mean(rng.choice(diff, size=len(diff), replace=True))) for _ in range(10000)]
    lo, hi = float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))
    p1 = wilcoxon(q["mas"], q["icoder"])
    p3a, p3b = wilcoxon(tok["mas"], tok["icoder"]), wilcoxon(calls["mas"], calls["icoder"])
    p4 = wilcoxon(q1k["mas"], q1k["icoder"])
    m = lambda d, s: st.mean(d[s])  # noqa: E731
    H = {
        "H1": m(q, "mas") > m(q, "icoder") and p1 < 0.05,
        "H2": runs_ok["mas"] >= runs_ok["icoder"],
        "H3": m(tok, "mas") < m(tok, "icoder") and p3a < 0.05 and m(calls, "mas") < m(calls, "icoder") and p3b < 0.05,
        "H4": m(q1k, "mas") > m(q1k, "icoder") and p4 < 0.05,
        "H5": lo > -0.05,
    }
    if H["H1"] and H["H3"]:
        verdict = "MAS beats the iCoder-style baseline on held-out tasks"
    elif H["H5"] and H["H3"]:
        verdict = "MAS matches the iCoder-style baseline at lower cost on held-out tasks"
    else:
        verdict = "Neither pre-registered verdict holds; results reported as they are"
    wins = sum(1 for d in diff if d > 1e-12)
    losses = sum(1 for d in diff if d < -1e-12)
    return {
        "status": "COMPLETE", "tasks": len(task_ids), "repeats": len(REPEATS),
        "quality": {s: m(q, s) for s in SYSTEMS}, "quality_p": p1, "quality_dz": dz(q["mas"], q["icoder"]),
        "quality_diff_ci95": [lo, hi], "task_wins_losses": [wins, losses],
        "completeness": {s: m(comp, s) for s in SYSTEMS}, "consistency": {s: m(cons, s) for s in SYSTEMS},
        "runs_executable": runs_ok, "runs_total": 20 * len(REPEATS),
        "tokens": {s: m(tok, s) for s in SYSTEMS}, "tokens_p": p3a,
        "llm_calls": {s: m(calls, s) for s in SYSTEMS}, "llm_calls_p": p3b,
        "quality_per_1k": {s: m(q1k, s) for s in SYSTEMS}, "quality_per_1k_p": p4,
        "rules": H, "verdict": verdict,
    }


def main():
    res = analyse(*load())
    with open(os.path.join(ROOT, "eval", "heldout_v4_results.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=2)
    if res["status"] != "COMPLETE":
        print("NOT RUN: missing rows", res["missing"][:10])
        return
    yn = lambda b: "Met" if b else "Not met"  # noqa: E731
    print(f"Held-out v4: {res['tasks']} tasks x {res['repeats']} repeats")
    print(f"H1 quality      MAS {res['quality']['mas']:.3f} vs {res['quality']['icoder']:.3f}  p = {fmt_p(res['quality_p'])}, "
          f"d_z = {res['quality_dz']:.2f}, wins/losses {res['task_wins_losses']}  -> {yn(res['rules']['H1'])}")
    print(f"H2 runs         MAS {res['runs_executable']['mas']}/{res['runs_total']} vs {res['runs_executable']['icoder']}/{res['runs_total']}  -> {yn(res['rules']['H2'])}")
    print(f"H3 tokens       MAS {res['tokens']['mas']:.0f} vs {res['tokens']['icoder']:.0f}  p = {fmt_p(res['tokens_p'])}; "
          f"calls {res['llm_calls']['mas']:.1f} vs {res['llm_calls']['icoder']:.1f}  p = {fmt_p(res['llm_calls_p'])}  -> {yn(res['rules']['H3'])}")
    print(f"H4 quality/1k   MAS {res['quality_per_1k']['mas']:.4f} vs {res['quality_per_1k']['icoder']:.4f}  p = {fmt_p(res['quality_per_1k_p'])}  -> {yn(res['rules']['H4'])}")
    lo, hi = res["quality_diff_ci95"]
    print(f"H5 not worse    CI of mean quality difference [{lo:+.3f}, {hi:+.3f}]  -> {yn(res['rules']['H5'])}")
    print(f"Completeness {res['completeness']}, Consistency {res['consistency']}")
    print("Verdict:", res["verdict"])


if __name__ == "__main__":
    main()
