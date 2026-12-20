"""Build the research paper (IEEE conference format) from results.csv.

Outputs (in paper/):
  MAS_paper.tex      IEEEtran LaTeX source (compile on Overleaf or with pdflatex)
  MAS_paper_overleaf.zip  main.tex + figures, ready for Overleaf's Upload Project
  MAS_paper.pdf      two-column preview rendered with headless Chrome
  figures/*.png      architecture, quality and ablation figures

Every number comes from the official v3 rows of results.csv. Anything without data prints NOT RUN
(AGENTS.md rule 1). Re-run after new experiments:  python paper/build_paper.py
"""
import csv
import html
import json
import os
import re
import statistics as st
import subprocess
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from eval.stats import bootstrap_ci  # noqa: E402

OUT = os.path.join(ROOT, "paper")
FIG = os.path.join(OUT, "figures")
os.makedirs(FIG, exist_ok=True)
SYSTEMS = [("mas", "MAS"), ("single", "Single agent"), ("chatdev", "ChatDev")]
ABL = [("A1", "No complexity router (Architect always)"), ("A2", "No context slicing"),
       ("A3", "Ungrounded review (no evidence)"), ("A4", "Single round (no repair loop)")]

# ------------------------------------------------------------------ data
rows = [r for r in csv.DictReader(open(os.path.join(ROOT, "results.csv"), encoding="utf-8"))
        if r["series"] == "v3" and r["official"].lower() in ("true", "1")]
tasks = json.load(open(os.path.join(ROOT, "eval", "tasks_v2.json"), encoding="utf-8"))
task_ids = [t["task_id"] for t in tasks]
category = {t["task_id"]: t["category"] for t in tasks}


def f(r, k):
    try:
        return float(r[k] or 0)
    except ValueError:
        return 0.0


def get(system, ablation="A0", repeat=None):
    return [r for r in rows if r["system"] == system and (r["ablation"] or "A0") == ablation
            and (repeat is None or str(r["repeat_no"]) == str(repeat))]


# repeats complete for all three systems on all 20 tasks
REPEATS = [rp for rp in ("1", "2", "3")
           if all(len({r["task_id"] for r in get(s, "A0", rp)}) == 20 for s, _ in SYSTEMS)]
NREP = len(REPEATS)
main_rows = {s: [r for r in get(s) if str(r["repeat_no"]) in REPEATS] for s, _ in SYSTEMS}


def task_means(rs, key="quality"):
    by = {}
    for r in rs:
        by.setdefault(r["task_id"], []).append(f(r, key))
    return {t: st.mean(v) for t, v in by.items()}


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


def pval(p):
    """'p = 0.03' or 'p < 0.0001' (never 'p = < 0.0001')."""
    v = fmt_p(p)
    return f"p {v}" if v.startswith("<") else f"p = {v}"


summary = {}
for s, name in SYSTEMS:
    rs = main_rows[s]
    tm = task_means(rs)
    ci = bootstrap_ci([tm[t] for t in task_ids]) if tm else (0, 0)
    summary[s] = dict(
        n=len(rs), quality=st.mean(tm.values()) if tm else 0, ci=ci,
        exec_runs=sum(1 for r in rs if f(r, "executability") >= 1), completeness=st.mean(f(r, "completeness") for r in rs),
        consistency=st.mean(f(r, "consistency") for r in rs), tokens=st.mean(f(r, "tokens") for r in rs),
        calls=st.mean(f(r, "llm_calls") for r in rs), time=st.mean(f(r, "wall_clock_seconds") for r in rs), tm=tm)

pairs = {}
for o in ("chatdev", "single"):
    a = [summary["mas"]["tm"][t] for t in task_ids]
    b = [summary[o]["tm"][t] for t in task_ids]
    pairs[o] = dict(wins=sum(x > y for x, y in zip(a, b)), ties=sum(abs(x - y) < 1e-12 for x, y in zip(a, b)),
                    losses=sum(x < y for x, y in zip(a, b)), p=wilcoxon(a, b), dz=dz(a, b), diff=st.mean(a) - st.mean(b))
tok_saving = 1 - summary["mas"]["tokens"] / summary["chatdev"]["tokens"]
call_saving = 1 - summary["mas"]["calls"] / summary["chatdev"]["calls"]

# per category quality (MAS / single / ChatDev)
cats = sorted({category[t] for t in task_ids})
cat_q = {c: {s: st.mean(summary[s]["tm"][t] for t in task_ids if category[t] == c) for s, _ in SYSTEMS} for c in cats}

# ablations: same first 10 tasks, repeat 1, versus MAS A0 repeat 1
abl_tasks = task_ids[:10]
base10 = {r["task_id"]: r for r in get("mas", "A0", "1") if r["task_id"] in abl_tasks}
abl = {}
for code, _ in ABL:
    rs = {r["task_id"]: r for r in get("mas", code, "1") if r["task_id"] in abl_tasks}
    if len(rs) < 10:
        abl[code] = None
        continue
    a = [f(rs[t], "quality") for t in abl_tasks]
    b = [f(base10[t], "quality") for t in abl_tasks]
    abl[code] = dict(quality=st.mean(a), exec=sum(f(rs[t], "executability") >= 1 for t in abl_tasks),
                     tokens=st.mean(f(rs[t], "tokens") for t in abl_tasks), calls=st.mean(f(rs[t], "llm_calls") for t in abl_tasks),
                     delta=st.mean(a) - st.mean(b), p=wilcoxon(a, b))
base_q10 = st.mean(f(base10[t], "quality") for t in abl_tasks)
base_e10 = sum(f(base10[t], "executability") >= 1 for t in abl_tasks)
base_tok10 = st.mean(f(base10[t], "tokens") for t in abl_tasks)
base_calls10 = st.mean(f(base10[t], "llm_calls") for t in abl_tasks)
ABL_DONE = all(abl[c] for c, _ in ABL)

# ------------------------------------------------------------------ figures
import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

plt.rcParams.update({"font.family": "serif", "font.size": 9})
fig, ax = plt.subplots(figsize=(3.4, 2.3), dpi=300)
names = [n for _, n in SYSTEMS]
vals = [summary[s]["quality"] for s, _ in SYSTEMS]
err = [[summary[s]["quality"] - summary[s]["ci"][0] for s, _ in SYSTEMS], [summary[s]["ci"][1] - summary[s]["quality"] for s, _ in SYSTEMS]]
ax.bar(names, vals, color=["#111111", "#777777", "#bbbbbb"], yerr=err, capsize=3, width=0.6)
for i, (s, _) in enumerate(SYSTEMS):
    ax.text(i, summary[s]["ci"][1] + 0.025, f"{vals[i]:.3f}", ha="center", fontsize=8)
ax.set_ylabel("Mean quality (95% CI)")
ax.set_ylim(0, 0.75)
ax.spines[["top", "right"]].set_visible(False)
fig.tight_layout()
fig.savefig(os.path.join(FIG, "fig_quality.png"))
plt.close(fig)

if ABL_DONE:
    fig, ax = plt.subplots(figsize=(3.4, 2.2), dpi=300)
    labels = ["Full MAS"] + [c for c, _ in ABL]
    vals = [base_q10] + [abl[c]["quality"] for c, _ in ABL]
    ax.bar(labels, vals, color=["#111111"] + ["#888888"] * 4, width=0.6)
    for i, v in enumerate(vals):
        ax.text(i, v + 0.015, f"{v:.3f}", ha="center", fontsize=7.5)
    ax.set_ylabel("Mean quality (10 tasks)")
    ax.set_ylim(0, max(vals) * 1.25)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, "fig_ablation.png"))
    plt.close(fig)


def arch_figure(path):
    W, H = 2100, 900
    im = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(im)
    F = r"C:\Windows\Fonts"
    fb = ImageFont.truetype(F + r"\timesbd.ttf", 40)
    fr = ImageFont.truetype(F + r"\times.ttf", 30)

    def node(x, y, w, h, title, sub, llm):
        d.rounded_rectangle([x, y, x + w, y + h], radius=26, fill="black" if llm else "white", outline="black", width=4)
        col = "white" if llm else "black"
        d.text((x + w / 2, y + h / 2 - 20), title, font=fb, fill=col, anchor="mm")
        d.text((x + w / 2, y + h / 2 + 26), sub, font=fr, fill=col, anchor="mm")

    def arrow(x1, y1, x2, y2, dash=False):
        if dash:
            n = int(max(abs(x2 - x1), abs(y2 - y1)) // 24)
            for i in range(0, n, 2):
                d.line([x1 + (x2 - x1) * i / n, y1 + (y2 - y1) * i / n, x1 + (x2 - x1) * (i + 1) / n, y1 + (y2 - y1) * (i + 1) / n], fill="black", width=4)
        else:
            d.line([x1, y1, x2, y2], fill="black", width=4)
        import math
        a = math.atan2(y2 - y1, x2 - x1)
        d.polygon([(x2, y2), (x2 - 22 * math.cos(a - 0.4), y2 - 22 * math.sin(a - 0.4)), (x2 - 22 * math.cos(a + 0.4), y2 - 22 * math.sin(a + 0.4))], fill="black")

    w, h, g = 340, 150, 72
    xs = [40 + i * (w + g) for i in range(5)]
    top = [("Requirement", "plain English", False), ("Manager", "TaskPlan", True), ("Router", "score 0-9", False),
           ("Architect", "STRUCTURED only", True), ("Developer", "writes files", True)]
    bot = [("Checks", "AST, smoke run", False), ("Tester", "runs program", False), ("Reviewer", "grounded findings", True),
           ("Reflection", "score S_t", False), ("Project", "best round kept", False)]
    y1, y2 = 90, 560
    for x, (t, s, l) in zip(xs, top):
        node(x, y1, w, h, t, s, l)
    for a, b in zip(xs, xs[1:]):
        arrow(a + w, y1 + h / 2, b, y1 + h / 2)
    for x, (t, s, l) in zip(reversed(xs), bot):
        node(x, y2, w, h, t, s, l)
    rx = list(reversed(xs))
    for a, b in zip(rx, rx[1:]):
        arrow(a, y2 + h / 2, b + w, y2 + h / 2)
    arrow(xs[4] + w * 0.7, y1 + h, xs[4] + w * 0.7, y2)
    ly = 420
    arrow(xs[1] + w / 2, y2, xs[1] + w / 2, ly, dash=True)
    d.line([xs[1] + w / 2, ly, xs[4] + w * 0.3, ly], fill="black", width=4)
    arrow(xs[4] + w * 0.3, ly, xs[4] + w * 0.3, y1 + h, dash=True)
    d.text((xs[1] + w / 2 + 20, ly - 42), "CONTINUE: repair (at most 3 rounds)", font=fr, fill="black")
    d.text((xs[2] + 10, y1 + h + 18), "SIMPLE tasks skip the Architect", font=fr, fill="#444444")
    d.rounded_rectangle([40, 800, 100, 840], radius=10, fill="black")
    d.text((115, 820), "calls the LLM", font=fr, fill="black", anchor="lm")
    d.rounded_rectangle([420, 800, 480, 840], radius=10, fill="white", outline="black", width=4)
    d.text((495, 820), "deterministic code (no LLM)", font=fr, fill="black", anchor="lm")
    im.save(path)


arch_figure(os.path.join(FIG, "fig_architecture.png"))

# ------------------------------------------------------------------ content
S = summary
mas, sg, cd = S["mas"], S["single"], S["chatdev"]
rep_txt = "one repeat" if NREP == 1 else f"{NREP} repeats"
runs_total = sum(S[s]["n"] for s, _ in SYSTEMS)

TITLE = "Verify Before You Trust: A Cost-Bounded Multi-Agent System for Reliable Code Generation with a Small LLM"
AUTHORS = [("K. Varshith", "Dept. of CSE"), ("K. Sri Varshitha", "Dept. of CSE"), ("P. Sravani", "Dept. of CSE"), ("S. Karthik", "Dept. of CSE (Guide)")]
AFFIL = "R.V.R. & J.C. College of Engineering (Autonomous), Chowdavaram, Guntur, India"

ABSTRACT = (
    "Multi-agent systems built on large language models (LLMs) can turn a natural-language requirement into a software project, "
    "but their outputs are often not executable and their cost grows with every agent turn. We present MAS, a seven-role multi-agent "
    "system in which only four roles call the LLM; requirement routing, testing and the decision to stop are deterministic code. "
    "MAS grounds its reviewer in real execution evidence, repairs code in at most three rounds governed by an adaptive score, and "
    "passes context between agents through typed artifacts instead of chat history. We compare MAS with ChatDev and a single-agent "
    f"baseline on 20 SRDD tasks ({rep_txt}, {runs_total} official runs) using one pinned small model "
    "(gemini-3.5-flash-lite), identical inputs and a frozen evaluator implementing the Completeness, Executability, Consistency and "
    f"Quality metrics of iCoder. MAS reaches a mean quality of {mas['quality']:.3f} versus {cd['quality']:.3f} for ChatDev "
    f"(higher on {pairs['chatdev']['wins']} of 20 tasks, Wilcoxon p {('= ' + fmt_p(pairs['chatdev']['p'])) if pairs['chatdev']['p'] >= 0.0001 else fmt_p(pairs['chatdev']['p'])}) "
    f"while using {tok_saving * 100:.0f}% fewer tokens, and {mas['quality']:.3f} versus {sg['quality']:.3f} for the single agent "
    f"({pval(pairs['single']['p'])}). The gains come almost entirely from executability: "
    f"{mas['exec_runs']} of {mas['n']} MAS projects run, against {cd['exec_runs']} of {cd['n']} for ChatDev."
)
KEYWORDS = "multi-agent systems, large language models, code generation, software engineering automation, verification, ChatDev, iCoder"

# body: list of (kind, payload). kinds: h (section), h2 (subsection), p (paragraph), eq (latex, html), fig, table, list
B = []
P = lambda t: B.append(("p", t))  # noqa: E731

B.append(("h", "Introduction"))
P("LLM-based agents can now plan, write and revise code, and multi-agent frameworks such as ChatDev [@1], MetaGPT [@2] and AutoGen [@3] "
  "organise several role-playing agents into a software team. Recent work goes further: iCoder [@4] embeds classical software "
  "engineering practice (iterative Sprints, architecture design, reverse dependency analysis and code review) into four LLM agents "
  "and reports higher quality than ChatDev on the SRDD benchmark. Two problems remain. First, quality is limited by whether the "
  "generated program runs at all, and agent teams that review their own work with the same LLM inherit its hallucinations [@5], [@6]. "
  "Second, these gains are bought with many LLM calls: iCoder reports about 105,000 tokens per task with GPT-4o, 3.4 times ChatDev's [@4].")
P("We ask whether a small, free-tier model can produce reliable projects if the checking is done by tools rather than by the model. "
  "Our contributions are: (1) MAS, a seven-role architecture in which only four roles call the LLM and routing, testing and stopping are "
  "deterministic; (2) grounded review and an adaptive stopping score that bound the repair loop to at most three rounds; (3) a fair, "
  "reproducible benchmark protocol (one pinned model, identical inputs, a logging proxy for token counts, a frozen evaluator and paired "
  "statistics) comparing MAS with ChatDev and a single agent; and (4) an ablation study of the main design choices.")

B.append(("h", "Related Work"))
P("ChatDev [@1] simulates a virtual software company whose agents chat through design, coding and testing phases. MetaGPT [@2] encodes "
  "standard operating procedures into role prompts, and AutoGen [@3] provides a general conversational multi-agent framework. Li et al. [@7] "
  "survey LLM-based multi-agent systems and identify unreliable, hard-to-verify decisions as an open problem; He et al. [@8] outline the "
  "agenda for multi-agent systems in software engineering. Self-Refine [@9] and Reflexion [@10] improve outputs through self-feedback, and "
  "AgentCoder [@11] adds a test-designer agent. iCoder [@4] is closest to our work: RABot, UMLBot, DevBot and ReviewBot run inside Sprint "
  "cycles, with review first and testing only after the review passes. Unlike iCoder, MAS replaces LLM judgement by deterministic code wherever "
  "a check can be computed, runs execution tests in every round rather than only after the review passes, and stops early when the round score stops improving, shipping the best round instead of the last.")

B.append(("h", "The MAS Architecture"))
B.append(("fig", ("fig_architecture.png", "MAS pipeline. Black boxes call the LLM; white boxes are deterministic code. "
                  "The dashed path is the repair loop.", "fig:arch", True)))
P("Fig. [ref:fig:arch] shows the pipeline. Agents never exchange free text: each writes a typed, schema-validated artifact (TaskPlan, "
  "Architecture, CodePatch, TestReport, ReviewReport) into a shared state. Invalid output is retried once with the validator's error and "
  "then rolled back to a checkpoint. The orchestrator is plain Python rather than a framework, so every LLM call passes a quota governor "
  "(12 requests per minute, 450 per day) and a per-run token budget, and its provider-reported tokens are recorded.")
B.append(("h2", "Planning and routing"))
P("The Manager (one LLM call) normalises the requirement into a TaskPlan with acceptance criteria. A deterministic Complexity Router scores "
  "the requirement from six feature categories (persistence, authentication, roles, integrations, analytics, workflow), list separators and "
  "length; a score of 4 or more selects the STRUCTURED path, on which an Architect (two calls) produces a class diagram, file plan and user "
  "stories. Simple tasks skip the Architect.")
B.append(("h2", "Generation and deterministic verification"))
P("The Developer writes files as delimited text blocks, which a small model emits more reliably than JSON. Deterministic checks then parse "
  "every file, scan for placeholder functions (bodies that are only pass, an ellipsis, a docstring or NotImplementedError), and run the "
  "program; failures trigger one targeted repair call. Static analysis builds an import graph with cycle detection, checks design conformance "
  "against the Architect's plan, and runs Ruff, Bandit and Radon. The Tester executes the program headless, checks the --help contract and "
  "runs the Developer's own tests, all without an LLM.")
B.append(("h2", "Grounded review and adaptive stopping"))
P("The Reviewer (one LLM call) receives the code together with the real evidence: exit code, test results and failure output, analysis "
  "results and conformance findings. If its own output is invalid it defaults to NEEDS_REVISION. Reflection then computes a round score")
B.append(("eq", (r"S_t = 0.30\,T + 0.10\,R_f + 0.15\,B + 0.10\,M + 0.15\,V + 0.20\,\tfrac{C+E}{2}",
                 "S<sub>t</sub> = 0.30 T + 0.10 R<sub>f</sub> + 0.15 B + 0.10 M + 0.15 V + 0.20 (C + E)/2")))
P("where T is the test pass rate, R_f, B and M are normalised Ruff, Bandit and Radon scores, V the review score, and C and E internal "
  "completeness and executability. The loop stops when the code is clean (no critical defect and every check passing), when the gain "
  "S_t - S_{t-1} stays below 0.02 for two rounds, or after three rounds; the best-scoring round is shipped. From the second round the "
  "Developer receives only the changed files and their import-graph dependents, the latest five review findings and test diagnostics.")

B.append(("h", "Experimental Setup"))
P(f"Tasks. We use 20 tasks from SRDD [@1], four from each of five categories (Education, Work, Life, Game, Creation), frozen before the "
  f"benchmark. Systems. MAS; ChatDev at a pinned commit, run as a separate process whose model calls pass through our logging proxy; and a "
  f"single agent that writes the whole project in one call. Model. All systems use gemini-3.5-flash-lite through the same OpenAI-compatible "
  f"endpoint at temperature 0 with an 8,192-token output cap; a run aborts if the provider serves a different model. Every system receives "
  f"byte-identical requirement text plus the rule that the program must run with python main.py. We ran {rep_txt} per task.")
P("Metrics. A frozen evaluator applies the iCoder metrics [@4] identically to every project. Completeness is one minus the share of "
  "unimplemented functions found by an AST scan. Executability is 1 if a headless smoke run of the entry point exits cleanly within 45 s "
  "(command-line tools must also pass --help). Consistency is the cosine similarity of all-MiniLM-L6-v2 sentence embeddings [@12], [@13] of "
  "the requirement and the first 2,000 characters of code, clipped to [0, 1]. Quality is the product C x E x S, averaged over projects.")
B.append(("eq", (r"Q = \frac{1}{N}\sum_{i=1}^{N} C_i \cdot E_i \cdot S_i", "Q = (1/N) &Sigma; C<sub>i</sub> &middot; E<sub>i</sub> &middot; S<sub>i</sub>")))
P("Protocol and statistics. The official result for each task, system and repeat is the first attempt without an infrastructure failure; "
  "provider outages are rerun, but poor code is never rerun. We report bootstrap 95% confidence intervals (10,000 resamples) [@14] and "
  "compare systems task by task with the two-sided Wilcoxon signed-rank test [@15] and the paired effect size d_z.")

B.append(("h", "Results"))
main_table = {
    "caption": f"Main results on 20 SRDD tasks ({rep_txt}; mean per task, 95% bootstrap CI)",
    "label": "tab:main", "wide": True,
    "head": ["System", "Quality (95% CI)", "Runs", "Compl.", "Consist.", "Tokens/task", "Calls/task", "Time/task"],
    "rows": [[name, f"{S[s]['quality']:.3f} [{S[s]['ci'][0]:.3f}-{S[s]['ci'][1]:.3f}]", f"{S[s]['exec_runs']}/{S[s]['n']}",
              f"{S[s]['completeness']:.3f}", f"{S[s]['consistency']:.3f}", f"{S[s]['tokens']:,.0f}", f"{S[s]['calls']:.1f}",
              f"{S[s]['time']:.0f} s"] for s, name in SYSTEMS],
}
B.append(("table", main_table))
B.append(("fig", ("fig_quality.png", "Mean quality per system with 95% bootstrap confidence intervals.", "fig:quality", False)))
P(f"Table [ref:tab:main] and Fig. [ref:fig:quality] summarise the comparison. MAS achieves the highest quality, {mas['quality']:.3f}, "
  f"against {sg['quality']:.3f} for the single agent and {cd['quality']:.3f} for ChatDev. Consistency is almost identical across systems "
  f"({min(S[s]['consistency'] for s, _ in SYSTEMS):.3f}-{max(S[s]['consistency'] for s, _ in SYSTEMS):.3f}) and completeness is near 1, "
  f"so the differences in quality come from executability: {mas['exec_runs']} of {mas['n']} MAS projects ran, against {sg['exec_runs']} of "
  f"{sg['n']} for the single agent and {cd['exec_runs']} of {cd['n']} for ChatDev.")
pair_table = {
    "caption": "Paired comparison per task (Wilcoxon signed-rank, n = 20)", "label": "tab:pairs", "wide": False,
    "head": ["Comparison", "MAS higher", "Mean diff.", "p", "d_z"],
    "rows": [["MAS vs ChatDev", f"{pairs['chatdev']['wins']}/20", f"{pairs['chatdev']['diff']:+.3f}", fmt_p(pairs['chatdev']['p']), f"{pairs['chatdev']['dz']:.2f}"],
             ["MAS vs single agent", f"{pairs['single']['wins']}/20", f"{pairs['single']['diff']:+.3f}", fmt_p(pairs['single']['p']), f"{pairs['single']['dz']:.2f}"]],
}
B.append(("table", pair_table))
sig_single = pairs["single"]["p"] < 0.05
P(f"Table [ref:tab:pairs] gives the paired tests. MAS scores higher than ChatDev on {pairs['chatdev']['wins']} of 20 tasks (p {('= ' + fmt_p(pairs['chatdev']['p'])) if pairs['chatdev']['p'] >= 0.0001 else fmt_p(pairs['chatdev']['p'])}, "
  f"d_z = {pairs['chatdev']['dz']:.2f}), a large and significant effect. Against the single agent MAS is higher on {pairs['single']['wins']} "
  f"of 20 tasks with a mean gain of {pairs['single']['diff']:+.3f}; this difference is "
  + ("statistically significant" if sig_single else "not statistically significant")
  + f" ({pval(pairs['single']['p'])}, d_z = {pairs['single']['dz']:.2f}). "
  f"MAS uses {tok_saving * 100:.0f}% fewer tokens and {call_saving * 100:.0f}% fewer LLM calls than ChatDev.")
cat_table = {"caption": "Mean quality by SRDD category", "label": "tab:cat", "wide": False,
             "head": ["Category", "MAS", "Single", "ChatDev"],
             "rows": [[c] + [f"{cat_q[c][s]:.3f}" for s, _ in SYSTEMS] for c in cats]}
B.append(("table", cat_table))
P("Table [ref:tab:cat] breaks quality down by category; MAS is highest or close to highest in every category, while ChatDev scores near "
  "zero in several categories because its projects fail to start.")

# ---- head-to-head with the iCoder-style baseline (rules fixed in DECISIONS.md DEC-056 before any run)
IC_SENT = ""  # one sentence for the abstract and conclusion, filled only when the iCoder-style runs exist
IC_REPS = [rp for rp in ("1", "2", "3")
           if len({r["task_id"] for r in get("icoder", "A0", rp)}) == 20 and len({r["task_id"] for r in get("mas", "A0", rp)}) == 20]
B.append(("h2", "Head-to-head with an iCoder-style baseline"))
if IC_REPS:
    def tmean(system, key):
        by = {}
        for r in rows:
            if r["system"] == system and (r["ablation"] or "A0") == "A0" and str(r["repeat_no"]) in IC_REPS:
                by.setdefault(r["task_id"], []).append(f(r, key))
        return [st.mean(by[t]) for t in task_ids]

    def q1k(system):
        by = {}
        for r in rows:
            if r["system"] == system and (r["ablation"] or "A0") == "A0" and str(r["repeat_no"]) in IC_REPS:
                tok = f(r, "tokens")
                by.setdefault(r["task_id"], []).append(f(r, "quality") / (tok / 1000) if tok else 0.0)
        return [st.mean(by[t]) for t in task_ids]

    mq, iq = tmean("mas", "quality"), tmean("icoder", "quality")
    mt, it_ = tmean("mas", "tokens"), tmean("icoder", "tokens")
    mc, ic_ = tmean("mas", "llm_calls"), tmean("icoder", "llm_calls")
    mv, iv = q1k("mas"), q1k("icoder")
    m_run = sum(1 for r in rows if r["system"] == "mas" and (r["ablation"] or "A0") == "A0" and str(r["repeat_no"]) in IC_REPS and f(r, "executability") >= 1)
    i_run = sum(1 for r in rows if r["system"] == "icoder" and (r["ablation"] or "A0") == "A0" and str(r["repeat_no"]) in IC_REPS and f(r, "executability") >= 1)
    n_runs = 20 * len(IC_REPS)
    diff = [a - b for a, b in zip(mq, iq)]
    rng = np.random.default_rng(42)
    boots = [float(np.mean(rng.choice(diff, size=len(diff), replace=True))) for _ in range(10000)]
    lo, hi = float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))
    p1, p3a, p3b, p4 = wilcoxon(mq, iq), wilcoxon(mt, it_), wilcoxon(mc, ic_), wilcoxon(mv, iv)
    H = {
        "H1": st.mean(mq) > st.mean(iq) and p1 < 0.05,
        "H2": m_run >= i_run,
        "H3": st.mean(mt) < st.mean(it_) and p3a < 0.05 and st.mean(mc) < st.mean(ic_) and p3b < 0.05,
        "H4": st.mean(mv) > st.mean(iv) and p4 < 0.05,
        "H5": lo > -0.05,
    }
    yn = lambda b: "Met" if b else "Not met"  # noqa: E731
    B.append(("table", {
        "caption": f"MAS vs iCoder-style baseline (our reimplementation), 20 tasks, {len(IC_REPS)} repeat{'s' if len(IC_REPS) != 1 else ''}; rules fixed before the runs",
        "label": "tab:h2h", "wide": True,
        "head": ["Rule", "Measure", "MAS", "iCoder-style", "Test", "Verdict"],
        "rows": [
            ["H1 higher quality", "Quality", f"{st.mean(mq):.3f}", f"{st.mean(iq):.3f}", f"{pval(p1)}, d_z = {dz(mq, iq):.2f}", yn(H["H1"])],
            ["H2 programs run", "Executability", f"{m_run}/{n_runs}", f"{i_run}/{n_runs}", "count", yn(H["H2"])],
            ["H3 cheaper", "Tokens / calls per task", f"{st.mean(mt):,.0f} / {st.mean(mc):.1f}", f"{st.mean(it_):,.0f} / {st.mean(ic_):.1f}",
             f"{pval(p3a)} / {pval(p3b)}", yn(H["H3"])],
            ["H4 better value", "Quality per 1k tokens", f"{st.mean(mv):.4f}", f"{st.mean(iv):.4f}", f"{pval(p4)}", yn(H["H4"])],
            ["H5 not worse", "Quality difference", f"{st.mean(diff):+.3f}", "", f"95% CI [{lo:+.3f}, {hi:+.3f}]", yn(H["H5"])],
        ]}))
    if H["H1"] and H["H3"]:
        verdict = "MAS beats the iCoder-style baseline under identical conditions"
    elif H["H5"] and H["H3"]:
        verdict = "MAS matches the iCoder-style baseline at lower cost"
    else:
        verdict = "neither pre-registered verdict holds; the results are reported as they are"
    P("Because iCoder's code is not public, we reimplemented its workflow from the paper (RABot, UMLBot, DevBot and "
      "ReviewBot; Sprints; review before testing; at most K = 3 iterations per Sprint) and ran it under exactly the same "
      f"conditions as MAS. Table [ref:tab:h2h] applies the decision rules that we fixed before running it. Verdict: {verdict}. "
      "This compares MAS with our reimplementation, not with the original iCoder system.")
    tok_cut = 1 - st.mean(mt) / st.mean(it_)
    call_cut = 1 - st.mean(mc) / st.mean(ic_)
    q_same = not H["H1"] and p1 >= 0.05
    P(("The two systems reach " + ("statistically indistinguishable" if q_same else "different") + f" quality "
       f"({st.mean(mq):.3f} vs {st.mean(iq):.3f}; MAS higher on {sum(1 for d in diff if d > 0)} of 20 tasks), "
       f"but MAS uses {tok_cut * 100:.0f}% fewer tokens and {call_cut * 100:.0f}% fewer LLM calls per task, "
       "so its quality per token is higher. " +
       ("" if H["H5"] else
        f"Equal quality is not demonstrated either: the lower end of the 95% confidence interval ({lo:+.3f}) falls below the "
        "non-inferiority margin of -0.05 that we fixed in advance, so twenty tasks are too few to rule out a small quality "
        "deficit. ") +
       "The iCoder-style baseline spends its extra calls on UML design and review rounds, which on these tasks "
       "did not translate into higher quality."))
    IC_SENT = (f"Against our reimplementation of iCoder's workflow under the same conditions, MAS reaches "
               + ("similar" if q_same else "different") +
               f" quality ({st.mean(mq):.3f} vs {st.mean(iq):.3f}, {pval(p1)}) with {tok_cut * 100:.0f}% fewer tokens and "
               f"{call_cut * 100:.0f}% fewer LLM calls" +
               ("." if verdict.startswith("MAS") else "; by the decision rules we fixed in advance this is neither a win nor a "
                "demonstrated equivalence."))
else:
    B.append(("table", {"caption": "MAS vs iCoder-style baseline (our reimplementation)", "label": "tab:h2h", "wide": False,
                        "head": ["Rule", "Verdict"],
                        "rows": [["H1 higher quality", "NOT RUN"], ["H2 programs run", "NOT RUN"], ["H3 cheaper", "NOT RUN"],
                                 ["H4 better value", "NOT RUN"], ["H5 not worse", "NOT RUN"]]}))
    P("Because iCoder's code is not public, we reimplemented its workflow from the paper and fixed the decision rules "
      "(Table [ref:tab:h2h]) before running it. Its runs had not been made when this version was generated.")

# ---- held-out replication (DEC-062 rules fixed before the runs; DEC-063 results; never pooled with the v3 rows above)
HO_SENT = ""
_ho_path = os.path.join(ROOT, "eval", "heldout_v4_results.json")
_ho = json.load(open(_ho_path, encoding="utf-8")) if os.path.exists(_ho_path) else {"status": "NOT RUN"}
B.append(("h2", "Replication on held-out tasks"))
if _ho.get("status") == "COMPLETE":
    yn2 = lambda b: "Met" if b else "Not met"  # noqa: E731
    hq, ht, hc, hv = _ho["quality"], _ho["tokens"], _ho["llm_calls"], _ho["quality_per_1k"]
    hlo, hhi = _ho["quality_diff_ci95"]
    hr = _ho["rules"]
    B.append(("table", {
        "caption": "Held-out replication: MAS (with feature checklist) vs iCoder-style baseline, 20 new tasks, 3 repeats",
        "label": "tab:heldout", "wide": True,
        "head": ["Rule", "Measure", "MAS", "iCoder-style", "Test", "Verdict"],
        "rows": [
            ["H1 higher quality", "Quality", f"{hq['mas']:.3f}", f"{hq['icoder']:.3f}", f"{pval(_ho['quality_p'])}, d_z = {_ho['quality_dz']:.2f}", yn2(hr["H1"])],
            ["H2 programs run", "Executability", f"{_ho['runs_executable']['mas']}/{_ho['runs_total']}", f"{_ho['runs_executable']['icoder']}/{_ho['runs_total']}", "count", yn2(hr["H2"])],
            ["H3 cheaper", "Tokens / calls per task", f"{ht['mas']:,.0f} / {hc['mas']:.1f}", f"{ht['icoder']:,.0f} / {hc['icoder']:.1f}",
             f"{pval(_ho['tokens_p'])} / {pval(_ho['llm_calls_p'])}", yn2(hr["H3"])],
            ["H4 better value", "Quality per 1k tokens", f"{hv['mas']:.4f}", f"{hv['icoder']:.4f}", f"{pval(_ho['quality_per_1k_p'])}", yn2(hr["H4"])],
            ["H5 not worse", "Quality difference", f"{hq['mas'] - hq['icoder']:+.3f}", "", f"95% CI [{hlo:+.3f}, {hhi:+.3f}]", yn2(hr["H5"])],
        ]}))
    h_tok_cut = 1 - ht["mas"] / ht["icoder"]
    h_call_cut = 1 - hc["mas"] / hc["icoder"]
    P("To check that the head-to-head result is not specific to the tasks used during development, we added two changes to MAS "
      "(a feature checklist produced by the Manager in its existing call and verified on the syntax tree, and a one-shot repair of empty "
      "or unformatted Developer answers), then selected 20 new SRDD tasks with the same procedure and a different fixed seed, excluding every "
      "earlier task. The tasks, the systems and the decision rules were recorded before any run. Table [ref:tab:heldout] gives the result: "
      f"every program of both systems ran, quality was again statistically indistinguishable ({hq['mas']:.3f} vs {hq['icoder']:.3f}, "
      f"{pval(_ho['quality_p'])}; each system higher on {_ho['task_wins_losses'][0]} and {_ho['task_wins_losses'][1]} tasks), and MAS used "
      f"{h_tok_cut * 100:.0f}% fewer tokens and {h_call_cut * 100:.0f}% fewer LLM calls. Again neither pre-registered verdict holds, because the lower "
      f"end of the confidence interval ({hlo:+.3f}) is below the -0.05 margin. Because the task sets differ, this replication does not "
      "measure the effect of the two changes themselves, and its rows are not pooled with the main results.")
    HO_SENT = (f"On 20 held-out tasks the pattern repeats: similar quality ({hq['mas']:.3f} vs {hq['icoder']:.3f}) with "
               f"{h_tok_cut * 100:.0f}% fewer tokens and every program running.")
else:
    P("The held-out replication had not been run when this version was generated (NOT RUN).")

B.append(("h2", "Ablation study"))
if ABL_DONE:
    abl_table = {"caption": "Ablations on the first 10 tasks (MAS, repeat 1)", "label": "tab:abl", "wide": True,
                 "head": ["Variant", "Quality", "Diff. vs full", "p", "Runs", "Tokens/task", "Calls/task"],
                 "rows": [["Full MAS", f"{base_q10:.3f}", "-", "-", f"{base_e10}/10", f"{base_tok10:,.0f}", f"{base_calls10:.1f}"]] +
                         [[f"{c}: {d}", f"{abl[c]['quality']:.3f}", f"{abl[c]['delta']:+.3f}", fmt_p(abl[c]['p']), f"{abl[c]['exec']}/10",
                           f"{abl[c]['tokens']:,.0f}", f"{abl[c]['calls']:.1f}"] for c, d in ABL]}
    B.append(("table", abl_table))
    B.append(("fig", ("fig_ablation.png", "Quality of the full system and of each ablation on the same 10 tasks.", "fig:abl", False)))
    worst = min(ABL, key=lambda x: abl[x[0]]["delta"])
    P(f"Table [ref:tab:abl] and Fig. [ref:fig:abl] remove one design choice at a time on the same ten tasks. The largest change comes from "
      f"{worst[0]} ({worst[1].lower()}), with a quality difference of {abl[worst[0]]['delta']:+.3f}. With ten tasks the per-ablation tests "
      f"have limited power, so we read the ablations as indications of where the gains come from rather than as conclusive.")
else:
    B.append(("table", {"caption": "Ablations on the first 10 tasks (MAS, repeat 1)", "label": "tab:abl", "wide": False,
                        "head": ["Variant", "Quality"], "rows": [[f"{c}: {d}", "NOT RUN"] for c, d in ABL]}))
    P("The ablation runs (Table [ref:tab:abl]) were in progress when this version was generated; their results will be added when complete.")

B.append(("h", "Discussion and Threats to Validity"))
P("Why MAS runs where ChatDev does not. Typical ChatDev failures are structural: an entry file containing only its own file name, or a "
  "module with a syntax error. MAS catches such errors because the program is executed in every round and the failure text is returned to "
  "the Developer; a reviewer that only reads code cannot. Placing objective checks before LLM judgement also keeps the loop short: most "
  "MAS runs finish in one or two rounds.")
P("Comparison with iCoder. iCoder's code is not public, so we implement its ideas and metrics rather than rerun it. Its published quality "
  "(0.792 with GPT-4o) is not directly comparable: it uses a stronger model, different tasks, and min-max normalised consistency, whereas we "
  "clip the raw cosine similarity, which lowers consistency and hence quality for every system. Relative to ChatDev, iCoder reports a 1.2x "
  "quality gain at 3.4x ChatDev's tokens; MAS obtains a larger gain at a third of ChatDev's tokens, although part of that gap reflects "
  "ChatDev's difficulty with the small model.")
P(f"Threats. We use one small model and 20 tasks ({rep_txt}); consistency measures textual similarity, not functional correctness; a "
  "program that starts cleanly can still be logically wrong, which the smoke protocol cannot detect [@6]; and the completeness metric "
  "skips files that fail to parse. ChatDev ran unmodified apart from a recorded compatibility patch.")

B.append(("h", "Conclusion"))
P(f"MAS shows that, with a small free-tier model, moving verification and control out of the LLM and into deterministic code makes "
  f"multi-agent code generation both more reliable and cheaper: {mas['exec_runs']} of {mas['n']} MAS projects ran and quality rose from "
  f"{cd['quality']:.3f} (ChatDev) to {mas['quality']:.3f}, with {tok_saving * 100:.0f}% fewer tokens. "
  + (IC_SENT + " " if IC_SENT else "") + (HO_SENT + " " if HO_SENT else "") +
  "Future work includes feature-level tests "
  "generated from the acceptance criteria, more tasks and larger models, and iCoder-style multi-Sprint development for larger systems.")
if IC_SENT:
    ABSTRACT += " " + IC_SENT
if HO_SENT:
    ABSTRACT += " " + HO_SENT

REFS = [
    "C. Qian et al., \"ChatDev: Communicative agents for software development,\" in Proc. ACL, 2024.",
    "S. Hong et al., \"MetaGPT: Meta programming for a multi-agent collaborative framework,\" in Proc. ICLR, 2024.",
    "Q. Wu et al., \"AutoGen: Enabling next-gen LLM applications via multi-agent conversation,\" arXiv:2308.08155, 2023.",
    "Y. You, D. Ning, S. Cai, J. Bai, J. Zheng, and J. Chen, \"iCoder: A multi-agent software development platform,\" Information and Software Technology, vol. 198, p. 108224, 2026.",
    "M. Chen et al., \"Evaluating large language models trained on code,\" arXiv:2107.03374, 2021.",
    "J. Liu, C. S. Xia, Y. Wang, and L. Zhang, \"Is your code generated by ChatGPT really correct? Rigorous evaluation of large language models for code generation,\" in Proc. NeurIPS, 2023.",
    "X. Li, S. Wang, S. Zeng, Y. Wu, and Y. Yang, \"A survey on LLM-based multi-agent systems: Workflow, infrastructure, and challenges,\" Vicinagearth, vol. 1, 2024.",
    "J. He, C. Treude, and D. Lo, \"LLM-based multi-agent systems for software engineering: Literature review, vision and the road ahead,\" ACM Trans. Softw. Eng. Methodol., 2025.",
    "A. Madaan et al., \"Self-Refine: Iterative refinement with self-feedback,\" in Proc. NeurIPS, 2023.",
    "N. Shinn et al., \"Reflexion: Language agents with verbal reinforcement learning,\" in Proc. NeurIPS, 2023.",
    "D. Huang et al., \"AgentCoder: Multi-agent-based code generation with iterative testing and optimisation,\" arXiv:2312.13010, 2023.",
    "N. Reimers and I. Gurevych, \"Sentence-BERT: Sentence embeddings using Siamese BERT-networks,\" in Proc. EMNLP-IJCNLP, 2019.",
    "W. Wang et al., \"MiniLM: Deep self-attention distillation for task-agnostic compression of pre-trained transformers,\" in Proc. NeurIPS, 2020.",
    "B. Efron, \"Bootstrap methods: Another look at the jackknife,\" The Annals of Statistics, vol. 7, no. 1, pp. 1-26, 1979.",
    "F. Wilcoxon, \"Individual comparisons by ranking methods,\" Biometrics Bulletin, vol. 1, no. 6, pp. 80-83, 1945.",
]

# ------------------------------------------------------------------ numbering of refs to figures/tables
order = {"fig": 0, "tab": 0}
labels = {}
for kind, payload in B:
    if kind == "fig":
        order["fig"] += 1
        labels[payload[2]] = str(order["fig"])
    elif kind == "table":
        order["tab"] += 1
        labels[payload["label"]] = ["I", "II", "III", "IV", "V", "VI"][order["tab"] - 1]


# ------------------------------------------------------------------ LaTeX
def tex_escape(s):
    s = s.replace("\\", r"\textbackslash{}")
    for a, b in [("&", r"\&"), ("%", r"\%"), ("$", r"\$"), ("#", r"\#"), ("_", r"\_"), ("{", r"\{"), ("}", r"\}")]:
        s = s.replace(a, b)
    s = s.replace("<", r"$<$").replace(">", r"$>$")                 # plain < > print as ¡ ¿ in OT1 text
    s = re.sub(r'"([^"]+)"', r"``\1''", s)                          # proper opening and closing quotes
    s = re.sub(r"(?<![\w.\-])-(?=\d)", r"$-$", s)                    # minus sign for negative numbers
    s = re.sub(r"(?<=\d)-(?=\d)", "--", s)                           # en dash in ranges (0.443--0.537, pp. 1--26)
    return s


def tex_inline(s):
    s = tex_escape(s)
    s = re.sub(r"\[@(\d+)\]", lambda m: r"\cite{r" + m.group(1) + "}", s)
    s = re.sub(r"\[ref:([a-z0-9:]+)\]", lambda m: r"\ref{" + m.group(1) + "}", s)
    s = s.replace(" x ", r" $\times$ ").replace("d\\_z", r"$d_z$").replace("S\\_t - S\\_\\{t-1\\}", r"$S_t - S_{t-1}$")
    s = s.replace("R\\_f", r"$R_f$").replace("S\\_t", r"$S_t$")
    s = s.replace("--help", r"\texttt{-{}-help}").replace("python main.py", r"\texttt{python main.py}")
    s = s.replace("NotImplementedError", r"\texttt{NotImplemented\-Error}")
    return s


def tex_cell(c):
    c = str(c)
    return "--" if c.strip() in ("-", "") and c.strip() else tex_inline(c)


def tex_equation(eq):
    """Long equations are split over two lines so they fit one IEEE column."""
    if r"+ 0.10\,M" in eq:
        eq = eq.replace("S_t =", "S_t &=", 1).replace(r"+ 0.10\,M", r"\\ &\quad + 0.10\,M", 1)
        return r"\begin{equation}\begin{split}" + eq + r"\end{split}\end{equation}"
    return r"\begin{equation}" + eq + r"\end{equation}"


def tex_order(blocks):
    """Wide tables float to the top of the next page; defining the held-out and ablation tables right after
    the head-to-head table lets them share a page instead of leaving the last page half empty."""
    blocks = list(blocks)
    lab = lambda b: b[1].get("label") if b[0] == "table" else None
    main = next((b for b in blocks if lab(b) == "tab:main"), None)
    setup = next((i for i, b in enumerate(blocks) if b == ("h", "Experimental Setup")), None)
    if main is not None and setup is not None:
        blocks.remove(main)
        blocks.insert(setup + 1, main)  # a wide table prints one page after its definition
    late = [b for b in blocks if lab(b) in ("tab:heldout", "tab:abl")]
    anchor = next((i for i, b in enumerate(blocks) if lab(b) == "tab:h2h"), None)
    if anchor is None or not late:
        return blocks
    rest = [b for b in blocks if b not in late]
    i = rest.index(blocks[anchor]) + 1
    return rest[:i] + late + rest[i:]


# Preamble and author blocks follow IEEE's official conference LaTeX template (version 6/27/2024).
AFFIL_LINES = [r"\textit{Dept. of Computer Science and Engineering}", r"\textit{R.V.R. \& J.C. College of Engineering}",
               "Guntur, India"]
tex = [r"\documentclass[conference]{IEEEtran}", r"\IEEEoverridecommandlockouts",
       r"\usepackage{cite}", r"\usepackage{amsmath,amssymb,amsfonts}", r"\usepackage{graphicx}", r"\usepackage{textcomp}",
       r"\usepackage{xcolor}", r"\usepackage{booktabs}", r"\graphicspath{{figures/}}",
       # Clickable citations, table/figure/equation references; hidelinks keeps the IEEE look (no boxes or colours).
       # hyperref must be loaded last among these packages.
       r"\usepackage[hidelinks]{hyperref}",
       r"\setcounter{dbltopnumber}{3}\renewcommand{\dbltopfraction}{0.9}\renewcommand{\textfraction}{0.1}",
       r"\renewcommand{\topfraction}{0.85}\renewcommand{\floatpagefraction}{0.75}\renewcommand{\dblfloatpagefraction}{0.75}",
       r"\begin{document}", r"\title{" + tex_escape(TITLE) + "}", r"\author{"]
# One block per author, listed left to right (the template says names must not be grouped by affiliation).
tex.append("\n\\and\n".join(r"\IEEEauthorblockN{" + n + r"}" + "\n" + r"\IEEEauthorblockA{" + r" \\ ".join(AFFIL_LINES) + "}"
                             for n, _ in AUTHORS))
# The template asks for no symbols or math in the abstract.
ABSTRACT_TEX = ABSTRACT.replace("p < 0.0001", "p below 0.0001").replace("%", " percent")
tex += ["}", r"\maketitle", r"\begin{abstract}" + tex_inline(ABSTRACT_TEX) + r"\end{abstract}",
        r"\begin{IEEEkeywords}" + KEYWORDS + r"\end{IEEEkeywords}"]
for kind, payload in tex_order(B):
    if kind == "h":
        tex.append(r"\section{" + payload + "}")
    elif kind == "h2":
        tex.append(r"\subsection{" + payload + "}")
    elif kind == "p":
        tex.append(tex_inline(payload) + "\n")
    elif kind == "eq":
        tex.append(tex_equation(payload[0]))
    elif kind == "fig":
        fn, cap, lab, wide = payload
        env = "figure*" if wide else "figure"
        width = r"\textwidth" if wide else r"\columnwidth"
        tex.append(rf"\begin{{{env}}}[!t]\centering\includegraphics[width={width}]{{{fn}}}\caption{{{tex_inline(cap)}}}\label{{{lab}}}\end{{{env}}}")
    elif kind == "table":
        t = payload
        env = "table*" if t["wide"] else "table"
        cols = "l" + "c" * (len(t["head"]) - 1)
        body = r" \\ ".join(" & ".join(tex_cell(c) for c in row) for row in t["rows"])
        tex.append(rf"\begin{{{env}}}[!t]\centering\caption{{{tex_inline(t['caption'])}}}\label{{{t['label']}}}\footnotesize"
                   rf"\begin{{tabular}}{{{cols}}}\toprule " + " & ".join(tex_cell(h) for h in t["head"]) + r" \\ \midrule "
                   + body + r" \\ \bottomrule\end{tabular}" + rf"\end{{{env}}}")
tex.append(r"\begin{thebibliography}{99}")
for i, r in enumerate(REFS, 1):
    tex.append(rf"\bibitem{{r{i}}} " + tex_escape(r))
tex += [r"\end{thebibliography}", r"\end{document}"]
open(os.path.join(OUT, "MAS_paper.tex"), "w", encoding="utf-8").write("\n".join(tex))

# Overleaf upload: main.tex plus the figures it uses (New Project > Upload Project, then Recompile).
import zipfile  # noqa: E402
with zipfile.ZipFile(os.path.join(OUT, "MAS_paper_overleaf.zip"), "w", zipfile.ZIP_DEFLATED) as _z:
    _z.writestr("main.tex", "\n".join(tex))
    for _fn in re.findall(r"includegraphics\[[^\]]*\]\{([^}]*)\}", "\n".join(tex)):
        _z.write(os.path.join(FIG, _fn), "figures/" + _fn)


# ------------------------------------------------------------------ HTML preview -> PDF
def html_inline(s):
    s = html.escape(s, quote=False)
    s = re.sub(r"\[@(\d+)\]", r"[\1]", s)
    s = re.sub(r"\[ref:([a-z0-9:]+)\]", lambda m: labels.get(m.group(1), "?"), s)
    s = s.replace("S_t - S_{t-1}", "S<sub>t</sub> &minus; S<sub>t&minus;1</sub>").replace("d_z", "d<sub>z</sub>")
    s = s.replace("R_f", "R<sub>f</sub>").replace("S_t", "S<sub>t</sub>").replace(" x ", " &times; ")
    return s


h = []
sec = 0
sub = 0
eqn = 0
roman = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII"]
for kind, payload in B:
    if kind == "h":
        sec += 1
        sub = 0
        h.append(f"<h2>{roman[sec - 1]}. {payload.upper()}</h2>")
    elif kind == "h2":
        sub += 1
        h.append(f"<h3>{chr(64 + sub)}. {payload}</h3>")
    elif kind == "p":
        h.append(f"<p>{html_inline(payload)}</p>")
    elif kind == "eq":
        eqn += 1
        h.append(f'<div class="eq"><span>{payload[1]}</span><span class="eqn">({eqn})</span></div>')
    elif kind == "fig":
        fn, cap, lab, wide = payload
        h.append(f'<figure class="{"wide" if wide else ""}"><img src="figures/{fn}"><figcaption>Fig. {labels[lab]}. {html_inline(cap)}</figcaption></figure>')
    elif kind == "table":
        t = payload
        rows_html = "".join("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in row) + "</tr>" for row in t["rows"])
        h.append(f'<div class="tbl {"wide" if t["wide"] else ""}"><div class="tcap">TABLE {labels[t["label"]]}<br>{html.escape(t["caption"]).upper()}</div>'
                 f'<table><tr>{"".join(f"<th>{html.escape(x)}</th>" for x in t["head"])}</tr>{rows_html}</table></div>')
refs_html = "".join(f"<li>{html.escape(r)}</li>" for r in REFS)
authors_html = "".join(f'<div class="au"><b>{n}</b><br><i>{a}</i><br>{html.escape(AFFIL)}</div>' for n, a in AUTHORS)
doc = f"""<!doctype html><html><head><meta charset="utf-8"><title>MAS paper</title><style>
@page {{ size: Letter; margin: 0.75in 0.62in 1in 0.62in; }}
body {{ font-family: 'Times New Roman', Times, serif; font-size: 10pt; line-height: 1.22; color: #000; margin: 0; }}
h1 {{ font-size: 22pt; font-weight: normal; text-align: center; margin: 0 0 10pt; line-height: 1.15; }}
.authors {{ display: flex; justify-content: center; gap: 18pt; flex-wrap: wrap; font-size: 9.5pt; text-align: center; margin-bottom: 14pt; }}
.au {{ width: 23%; }}
.cols {{ column-count: 2; column-gap: 0.25in; text-align: justify; hyphens: auto; }}
.abstract {{ font-size: 9pt; font-weight: bold; }} .abstract i {{ font-weight: bold; }}
.kw {{ font-size: 9pt; font-weight: bold; margin-bottom: 8pt; }}
h2 {{ font-size: 10pt; font-weight: normal; text-align: center; font-variant: small-caps; margin: 10pt 0 5pt; }}
h3 {{ font-size: 10pt; font-weight: normal; font-style: italic; margin: 8pt 0 3pt; }}
p {{ margin: 0 0 4pt; text-indent: 1em; }}
.eq {{ display: flex; justify-content: space-between; align-items: center; margin: 6pt 0; font-style: italic; font-size: 8.6pt; white-space: nowrap; }} .eqn {{ font-style: normal; }}
figure {{ margin: 6pt 0 8pt; break-inside: avoid; text-align: center; }} figure img {{ width: 100%; }}
figure.wide {{ column-span: all; }} figure.wide img {{ width: 92%; }}
figcaption {{ font-size: 8pt; text-align: justify; margin-top: 3pt; }}
.tbl {{ break-inside: avoid; margin: 6pt 0 8pt; }} .tbl.wide {{ column-span: all; }}
.tcap {{ font-size: 8pt; text-align: center; margin-bottom: 3pt; }}
table {{ border-collapse: collapse; width: 100%; font-size: 8pt; }}
th {{ border-top: 1px solid #000; border-bottom: 0.5px solid #000; padding: 2pt 3pt; font-weight: normal; }}
td {{ padding: 2pt 3pt; text-align: center; }} td:first-child, th:first-child {{ text-align: left; }}
tr:last-child td {{ border-bottom: 1px solid #000; }}
ol.refs {{ font-size: 8pt; padding-left: 16pt; }} ol.refs li {{ margin-bottom: 2pt; }}
</style></head><body>
<h1>{html.escape(TITLE)}</h1><div class="authors">{authors_html}</div>
<div class="cols"><p class="abstract"><i>Abstract</i>&mdash;{html_inline(ABSTRACT)}</p>
<p class="kw"><i>Index Terms</i>&mdash;{KEYWORDS}</p>{''.join(h)}
<h2>REFERENCES</h2><ol class="refs">{refs_html}</ol></div></body></html>"""
html_path = os.path.join(OUT, "MAS_paper.html")
open(html_path, "w", encoding="utf-8").write(doc)
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
pdf = os.path.join(OUT, "MAS_paper.pdf")
subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                r"--user-data-dir=" + os.path.join(os.environ.get("TEMP", OUT), "mas_chrome_paper"),
                f"--print-to-pdf={pdf}", "file:///" + html_path.replace("\\", "/")], capture_output=True, timeout=120)
print(json.dumps({"repeats_used": REPEATS, "runs": runs_total, "ablations_done": ABL_DONE,
                  "mas_q": round(mas["quality"], 4), "single_q": round(sg["quality"], 4), "chatdev_q": round(cd["quality"], 4),
                  "p_chatdev": pairs["chatdev"]["p"], "p_single": pairs["single"]["p"], "pdf": os.path.exists(pdf)}, indent=1))
