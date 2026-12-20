"""Build the Review 3, Review 4 and final internal-presentation decks.

Same design as the 2nd-review deck: the helpers and the still-valid slides are taken from build_deck.py
(executed segment by segment), so nothing is redesigned. Every number below comes from the paper tables
(paper/build_paper.py, results.csv, eval/heldout_v4_results.json); see DECISIONS.md DEC-059 and DEC-063.

Usage: python presentation/deck_tools/build_review_decks.py
Writes presentation/MAS_Review3_Results.pptx, MAS_Review4_Paper_Validation.pptx, MAS_Final_Presentation.pptx
"""
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PRES = os.path.join(ROOT, "presentation")
SHOTS = os.path.join(PRES, "screenshots")
SRC = open(os.path.join(HERE, "build_deck.py"), encoding="utf-8").read()
_HEAD, _BODY = SRC.split("# ================================================================== 1 Title", 1)
_BODY = "# ================================================================== 1 Title" + _BODY
_BODY = _BODY.split("\nassert len(prs.slides)")[0]
SEG = {}
for m in re.finditer(r"^# =+ (.+?)\n(.*?)(?=^# =+ |\Z)", _BODY, re.S | re.M):
    SEG[m.group(1).strip()] = m.group(2)

# ------------------------------------------------------------------ numbers (paper tables; DEC-059, DEC-063)
HO = json.load(open(os.path.join(ROOT, "eval", "heldout_v4_results.json"), encoding="utf-8"))
assert HO["status"] == "COMPLETE"
MAIN = [  # system, quality [CI], runs, completeness, consistency, tokens, calls, time
    ("MAS", "0.493", "[0.443–0.537]", "59/60", "0.982", "0.493", "13,956", "4.5", "39 s"),
    ("Single agent", "0.396", "[0.330–0.462]", "47/60", "0.999", "0.514", "3,824", "1.0", "12 s"),
    ("ChatDev", "0.103", "[0.062–0.145]", "11/60", "0.948", "0.526", "46,035", "14.9", "255 s"),
]
CATS = [("Creation", 0.480, 0.370, 0.096), ("Education", 0.489, 0.499, 0.089), ("Games", 0.514, 0.409, 0.095),
        ("Life", 0.496, 0.372, 0.122), ("Work", 0.485, 0.330, 0.113)]
ABL = [("Full MAS", 0.503, None, None, "10/10", "17,504", "4.8"),
       ("A1  No complexity router", 0.450, -0.053, "0.28", "10/10", "14,963", "5.5"),
       ("A2  No context slicing", 0.447, -0.056, "0.16", "10/10", "12,685", "4.2"),
       ("A3  Review without evidence", 0.452, -0.052, "0.38", "10/10", "17,308", "4.8"),
       ("A4  Single round, no repair", 0.482, -0.021, "0.85", "9/10", "12,124", "3.9")]
H2H = [  # rule, MAS, iCoder-style, test, verdict  (v3, 20 tasks x 3 repeats)
    ("H1  Higher quality", "0.493", "0.497", "p = 0.93", "Not met"),
    ("H2  Programs run", "59 / 60", "60 / 60", "count", "Not met"),
    ("H3  Cheaper (tokens / calls)", "13,956 / 4.5", "24,421 / 9.8", "p < 0.0001", "Met"),
    ("H4  Quality per 1k tokens", "0.0445", "0.0284", "p = 0.0017", "Met"),
    ("H5  Not worse (margin 0.05)", "−0.004", "", "CI [−0.060, +0.052]", "Not met")]
q, t, c, v = HO["quality"], HO["tokens"], HO["llm_calls"], HO["quality_per_1k"]
lo, hi = HO["quality_diff_ci95"]
yn = lambda b: "Met" if b else "Not met"  # noqa: E731
pf = lambda p: "< 0.0001" if p < 0.0001 else f"{p:.4f}" if p < 0.01 else f"{p:.2f}"  # noqa: E731
HOLD = [
    ("H1  Higher quality", f"{q['mas']:.3f}", f"{q['icoder']:.3f}", f"p = {pf(HO['quality_p'])}", yn(HO["rules"]["H1"])),
    ("H2  Programs run", f"{HO['runs_executable']['mas']} / 60", f"{HO['runs_executable']['icoder']} / 60", "count", yn(HO["rules"]["H2"])),
    ("H3  Cheaper (tokens / calls)", f"{t['mas']:,.0f} / {c['mas']:.1f}", f"{t['icoder']:,.0f} / {c['icoder']:.1f}",
     f"p = {pf(HO['tokens_p'])}", yn(HO["rules"]["H3"])),
    ("H4  Quality per 1k tokens", f"{v['mas']:.4f}", f"{v['icoder']:.4f}", f"p {pf(HO['quality_per_1k_p'])}", yn(HO["rules"]["H4"])),
    ("H5  Not worse (margin 0.05)", f"{q['mas'] - q['icoder']:+.3f}".replace("-", "−"), "", f"CI [{lo:+.3f}, {hi:+.3f}]".replace("-", "−"),
     yn(HO["rules"]["H5"]))]
HO_TOK_CUT = round((1 - t["mas"] / t["icoder"]) * 100)
HO_CALL_CUT = round((1 - c["mas"] / c["icoder"]) * 100)
TESTS = "411"
X0, CW = 0.55, 8.9  # same layout constants as build_deck.py (used in default arguments)

STAGES = [("Review 2", "Nov 2026", "System built, first benchmark"),
          ("Review 3", "08 Jan 2027", "Full results, ablations, iCoder-style"),
          ("Review 4", "05 Feb 2027", "Held-out validation, paper"),
          ("Final", "28 Apr 2027", "Complete project and result")]


# ------------------------------------------------------------------ deck setup
def new_deck():
    ns = {"__name__": "deck"}
    work = os.path.join(tempfile.gettempdir(), "mas_decks")  # cropped screenshots go here, not into the repo
    os.makedirs(work, exist_ok=True)
    shutil.copy(os.path.join(HERE, "brain_bw_crop.png"), work)
    sys.argv = ["build_deck.py", "unused.pptx", SHOTS, work]
    exec(compile(_HEAD, "build_deck.py", "exec"), ns)
    globals().update({k: v for k, v in ns.items() if not k.startswith("__") and k not in ("sys", "os", "json", "re")})
    return ns


def reuse(ns, name, subs=()):
    code = SEG[name]
    for a, b in subs:
        assert a in code, (name, a)
        code = code.replace(a, b)
    exec(compile(code, f"build_deck.py:{name}", "exec"), ns)


def title_slide(ns, label):
    reuse(ns, "1 Title", [("FINAL YEAR PROJECT  ·  2ND REVIEW", f"FINAL YEAR PROJECT  ·  {label}")])


def timeline(s, current, y=1.3):
    """Four review stages; finished ones filled, the current one outlined in bold."""
    w = CW / 4
    line(s, X0 + 0.25, y + 0.22, X0 + CW - 0.25, y + 0.22, color=LINE, width=2, head=False)
    for i, (name, date, what) in enumerate(STAGES):
        x = X0 + i * w
        done, cur = i < current, i == current
        shape(s, x + 0.08, y + 0.05, 0.34, 0.34, kind=MSO_SHAPE.OVAL, fill=BLACK if (done or cur) else WHITE,
              line=None if (done or cur) else MUTED, line_w=1.25,
              text=[("✓" if done else str(i + 2) if i < 3 else "F", {"bold": True, "font": "Segoe UI Symbol" if done else FONT})],
              size=9, color=WHITE if (done or cur) else MUTED, align="c", inset=0)
        tb(s, x + 0.5, y, w - 0.55, 0.26, [(name, {"bold": True})], size=11.5, color=INK if (done or cur) else MUTED)
        tb(s, x + 0.5, y + 0.25, w - 0.55, 0.22, date, size=9, color=MUTED)
        tb(s, x + 0.08, y + 0.55, w - 0.2, 0.45, what, size=9.5, color=BODY if (done or cur) else MUTED)
        if cur:
            shape(s, x, y - 0.08, w - 0.1, 1.08, line=INK, line_w=1.5, radius=0.08)


def bar_chart(s, x, y, w, h, cats, vals, title, colors, vmax, fmt="0.000"):
    cd = CategoryChartData()
    cd.categories = cats
    cd.add_series(title, vals)
    ch = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(x), Inches(y), Inches(w), Inches(h), cd).chart
    ch.has_title = True
    ch.chart_title.text_frame.text = title
    r = ch.chart_title.text_frame.paragraphs[0].runs[0]
    r.font.size, r.font.bold, r.font.name = Pt(11), True, FONT
    r.font.color.rgb = rgb(INK)
    ch.has_legend = False
    pl = ch.plots[0]
    pl.gap_width = 60
    pl.has_data_labels = True
    dl = pl.data_labels
    dl.number_format, dl.number_format_is_linked = fmt, False
    dl.position = XL_LABEL_POSITION.OUTSIDE_END
    dl.font.size, dl.font.bold, dl.font.name = Pt(10.5), True, FONT
    dl.font.color.rgb = rgb(INK)
    for i, col in enumerate(colors):
        pt = pl.series[0].points[i]
        pt.format.fill.solid()
        pt.format.fill.fore_color.rgb = rgb(col)
    va = ch.value_axis
    va.maximum_scale, va.minimum_scale = vmax, 0
    va.major_gridlines.format.line.color.rgb = rgb("E6E6E6")
    va.tick_labels.font.size, va.tick_labels.font.name = Pt(9), FONT
    va.tick_labels.font.color.rgb = rgb(MUTED)
    va.format.line.fill.background()
    ca = ch.category_axis
    ca.tick_labels.font.size, ca.tick_labels.font.name = Pt(10), FONT
    ca.tick_labels.font.color.rgb = rgb(INK)
    ca.format.line.color.rgb = rgb(LINE)


def stat_tiles(s, items, x=X0, y=1.35, w=None, h=1.25, dark=()):
    w = w or (CW - 0.18 * (len(items) - 1)) / len(items)
    for i, (big, small) in enumerate(items):
        shape(s, x + i * (w + 0.18), y, w, h, fill=BLACK if i in dark else PANEL, radius=0.06,
              text=[(big, {"bold": True, "size": 26}), (small, {"size": 10})], color=WHITE if i in dark else INK, align="c", space=2)


def verdict_table(s, rows, y=1.3, size=10.5):
    table(s, X0, y, [2.75, 1.55, 1.55, 1.85, 1.2], [["Rule (fixed before the runs)", "MAS", "iCoder-style", "Test", "Verdict"]] +
          [list(r) for r in rows], size=size, row_h=0.4)


# ------------------------------------------------------------------ code slides (real excerpts, 4 per slide)
_CODE = {}


def code_images():
    """Renders the code excerpts once per build (into a temp folder, not the repo)."""
    if not _CODE:
        from code_images import build_all
        _CODE.update(build_all(os.path.join(tempfile.gettempdir(), "mas_decks", "code")))
    return _CODE


def code_slide(title, keys, kicker="Code"):
    """2 × 2 grid of code images; each keeps its aspect ratio and is as wide as its cell allows."""
    from PIL import Image
    imgs = code_images()
    s = slide(kicker, title, "Real excerpts from the repository, with file names and line numbers. " +
              "; ".join(imgs[k][1] for k in keys))
    gap, cell_w, cell_h, y0 = 0.1, (CW - 0.1) / 2, 1.9, 1.2
    for i, k in enumerate(keys):
        png = imgs[k][0]
        with Image.open(png) as im:
            ratio = im.size[1] / im.size[0]
        w = min(cell_w, cell_h / ratio)
        x = X0 + (i % 2) * (cell_w + gap) + (cell_w - w) / 2
        y = y0 + (i // 2) * (cell_h + gap)
        s.shapes.add_picture(png, Inches(x), Inches(y), Inches(w), Inches(w * ratio))
    return s


PIPELINE_CODE = ("Inside MAS: Key Code", ["router", "parse", "checks", "stop_rule"])
METRICS_CODE = ("How Each Run Is Scored: Evaluator Code", ["completeness", "executability", "consistency", "quality"])
IMPROVE_CODE = ("The Two Improvements in Code", ["feature_step", "feature_check", "empty_retry", "salvage"])
FAIR_CODE = ("How the Held-Out Test Is Kept Fair: Code", ["heldout_select", "rules", "official", "stats"])


# ------------------------------------------------------------------ shared new slides
def s_main_results(note=""):
    s = slide("Results", "Main Results: 20 Tasks × 3 Repeats × 3 Systems",
              "180 official runs, model gemini-3.5-flash-lite, mean over the 3 repeats per task, 95% bootstrap CI. " + note)
    bar_chart(s, X0 - 0.1, 1.25, 3.6, 3.15, ["MAS", "Single agent", "ChatDev"], (0.493, 0.396, 0.103),
              "Average quality score (0–1)", [BLACK, "7A7A7A", "C4C4C4"], 0.6)
    rows = [["Metric", "MAS", "Single agent", "ChatDev"],
            ["Quality", "0.493", "0.396", "0.103"],
            ["95% CI", MAIN[0][2], MAIN[1][2], MAIN[2][2]],
            ["Programs that run", "59 / 60", "47 / 60", "11 / 60"],
            ["Completeness", "0.982", "0.999", "0.948"],
            ["Consistency", "0.493", "0.514", "0.526"],
            ["Tokens per task", "13,956", "3,824", "46,035"],
            ["LLM calls per task", "4.5", "1.0", "14.9"],
            ["Time per task", "39 s", "12 s", "255 s"]]
    table(s, 4.15, 1.28, [1.5, 1.2, 1.3, 1.2], rows, size=9.5, row_h=0.33)
    panel(s, X0, 4.45, CW, 0.55, [[("Reading it  ", {"bold": True, "color": INK}),
                                   ("Consistency is similar for all three, so the gap comes from whether the program runs. "
                                    "MAS uses 70% fewer tokens than ChatDev.", {})]], size=10.5)
    return s


def s_paired():
    s = slide("Results", "Is It Luck? Paired Tests and Categories",
              "Wilcoxon signed-rank test, paired by task (mean of 3 repeats per task). d_z is the paired effect size.")
    table(s, X0, 1.3, [2.05, 1.15, 1.1, 1.0, 0.75], [["Comparison", "MAS higher on", "Mean gain", "p", "d_z"],
                                                     ["MAS vs ChatDev", "20 / 20 tasks", "+0.390", "< 0.0001", "2.74"],
                                                     ["MAS vs single agent", "14 / 20 tasks", "+0.097", "0.03", "0.57"]],
          size=10.5, row_h=0.42)
    panel(s, X0, 2.75, 6.05, 2.25, [("What this means", {"bold": True, "color": INK, "size": 12, "space": 4})] + bullets(
        ["Against ChatDev: a large, significant effect on every task", "Against a single agent: significant at the 5% level (p = 0.03)",
         "With 1 repeat (Review 2) the single-agent gap was not significant (p = 0.19); 3 repeats made it clear",
         "The result holds in every SRDD category (table right)"]), size=11, anchor="t")
    table(s, 6.8, 1.3, [0.95, 0.6, 0.6, 0.6], [["Category", "MAS", "Single", "ChatDev"]] +
          [[n, f"{a:.3f}", f"{b:.3f}", f"{d:.3f}"] for n, a, b, d in CATS], size=9.5, row_h=0.4)
    tb(s, 6.8, 3.8, 2.75, 0.8, "Mean quality per category. MAS is highest in 4 of 5 and within 0.01 in Education.", size=9.5, color=MUTED)
    return s


def s_ablation():
    s = slide("Results", "Ablation Study: Which Design Choice Matters?",
              "Each variant removes one design choice, on the same first 10 tasks (repeat 1). With 10 tasks the tests have low power: "
              "read the differences as indications.")
    bar_chart(s, X0 - 0.1, 1.25, 4.3, 3.2, ["Full", "A1", "A2", "A3", "A4"], tuple(a[1] for a in ABL),
              "Quality without each design choice", [BLACK, "9A9A9A", "9A9A9A", "9A9A9A", "9A9A9A"], 0.6)
    rows = [["Variant", "Quality", "Diff.", "p", "Runs"]] + [
        [n, f"{qq:.3f}", "–" if d is None else f"{d:+.3f}".replace("-", "−"), "–" if p is None else p, r] for n, qq, d, p, r, _, _ in ABL]
    table(s, 4.85, 1.3, [2.15, 0.65, 0.65, 0.5, 0.55], rows, size=9.5, row_h=0.4)
    panel(s, X0, 4.55, CW, 0.5, [[("Takeaway  ", {"bold": True, "color": INK}),
                                  ("every design choice helps a little (−0.02 to −0.06); none alone is significant on 10 tasks.", {})]],
          size=10.5)
    return s


def s_icoder_what():
    s = slide("Head-to-head", "An iCoder-Style Baseline Under Identical Conditions",
              "iCoder's code is not public, so we rebuilt its workflow from the paper and ran it with the same model, tasks and scorer.")
    card(s, X0, 1.3, 4.35, 2.4, "What we rebuilt (from the iCoder paper)", bullets(
        ["RABot: requirement → user stories", "UMLBot: class design", "DevBot: code, Sprint by Sprint",
         "ReviewBot: review before test; at most 3 rounds per Sprint"]), size=11)
    card(s, X0 + 4.55, 1.3, 4.35, 2.4, "Same for both systems", bullets(
        ["Same 20 tasks and requirement text", "Same model, temperature 0, same output cap", "Same frozen evaluator and token logger",
         "Rules H1–H5 written down before any run"]), size=11)
    callout(s, X0, 3.9, CW, 1.1, [("Honest framing", {"size": 13}),
                                  ("This is our reimplementation, not the authors' code. It tests the iCoder approach, "
                                   "not iCoder itself.", {"size": 11.5, "bold": False})])
    return s


def s_h2h():
    s = slide("Head-to-head", "MAS vs iCoder-Style: Pre-Registered Result",
              "Rules H1–H5 come from DECISIONS.md DEC-056, written before any iCoder-style run.")
    verdict_table(s, H2H)
    panel(s, X0, 3.85, 4.35, 1.2, [("Result", {"bold": True, "color": INK, "size": 12, "space": 3})] + bullets(
        ["Similar quality (0.493 vs 0.497, p = 0.93)", "43% fewer tokens, 54% fewer LLM calls", "57% more quality per token"]),
          size=10.5, anchor="t")
    panel(s, X0 + 4.55, 3.85, 4.35, 1.2, [("Verdict (as fixed in advance)", {"bold": True, "color": INK, "size": 12, "space": 3})] + bullets(
        ["Neither “beats” nor “matches” holds", "H5 just missed: the CI reaches −0.060", "So we never claim MAS beats iCoder"]),
          size=10.5, anchor="t")
    return s


def s_checklist():
    s = slide("Improvement", "Two Improvements: Feature Checklist and Format Repair",
              "Motivated by the data: quality equals consistency for 98% of runs, and the only failed MAS run got empty answers. DEC-061.")
    card(s, X0, 1.3, 4.35, 2.75, "1  Feature checklist", bullets(
        ["Manager lists 3–8 features with function names, in its existing call (no extra LLM call)",
         "Developer is told to implement each one",
         "AST check: a feature counts only with a real body (not pass / TODO)",
         "Missing features go to the existing repair step"]), size=10.5)
    card(s, X0 + 4.55, 1.3, 4.35, 2.75, "2  Format repair", bullets(
        ["Empty model answer: ask again once (an outage, not a quality retry)",
         "Plain Python without file markers: saved as main.py, no extra call",
         "Both have on/off switches; off = the Review 3 system exactly"]), size=10.5)
    panel(s, X0, 4.2, CW, 0.8, [[("Rule kept  ", {"bold": True, "color": INK}),
                                 ("the checklist never copies requirement text into code or comments, so it cannot game the Consistency "
                                  "metric. Results from the new version are kept apart (series v4).", {})]], size=10.5)
    return s


def s_heldout_design():
    s = slide("Validation", "Held-Out Test: 20 New Tasks, Rules Fixed First",
              "Pre-registration commit b01f6a2 was pushed before any result existed; tasks file SHA-256 recorded in the manifest.")
    steps = [("Pick", "20 new SRDD tasks, same method, new seed 20261218; every earlier task excluded"),
             ("Freeze", "Tasks, systems, settings and rules H1–H5 written in DEC-062 and committed"),
             ("Run", "MAS (new version) and iCoder-style, 3 repeats each: 120 runs over 3 quota days"),
             ("Analyse", "Same tests as the paper, script run once, verdict worded as fixed")]
    for i, (h, b) in enumerate(steps):
        card(s, X0 + i * 2.27, 1.3, 2.1, 2.55, h, b, n=i + 1, size=10.5)
        if i < 3:
            line(s, X0 + i * 2.27 + 2.1, 2.55, X0 + (i + 1) * 2.27, 2.55, color=MUTED)
    panel(s, X0, 4.05, CW, 0.95, [[("Why  ", {"bold": True, "color": INK}),
                                   ("tuning on the same 20 tasks could make any change look good. New tasks and rules fixed in advance "
                                    "make the result hard to bias, including by us.", {})]], size=11)
    return s


def s_heldout_results():
    s = slide("Validation", "Held-Out Result: MAS (New Version) vs iCoder-Style",
              "20 new tasks × 3 repeats, 120 runs (DEC-063). Not pooled with the main results: the task sets differ.")
    verdict_table(s, HOLD)
    stat_tiles(s, [("60 / 60", "MAS programs that run"), (f"{HO_TOK_CUT}%", "fewer tokens"), (f"{HO_CALL_CUT}%", "fewer LLM calls"),
                   ("10 – 10", "tasks won each")], y=3.85, h=0.85, dark=(0,))
    tb(s, X0, 4.78, CW, 0.35, "Verdict as fixed in advance: neither “beats” nor “matches” holds (H5 lower end −0.060). "
                             "The pattern from the main test repeats on unseen tasks.", size=10, color=MUTED)
    return s


def s_both_tests():
    s = slide("Validation", "The Same Pattern on Two Independent Task Sets")
    rows = [["MAS vs iCoder-style", "Main test (20 tasks)", "Held-out test (20 new tasks)"],
            ["Quality", "0.493 vs 0.497  (p = 0.93)", f"{q['mas']:.3f} vs {q['icoder']:.3f}  (p = {pf(HO['quality_p'])})"],
            ["Programs that run", "59 / 60 vs 60 / 60", "60 / 60 vs 60 / 60"],
            ["Tokens per task", "43% fewer", f"{HO_TOK_CUT}% fewer"],
            ["LLM calls per task", "4.5 vs 9.8", f"{c['mas']:.1f} vs {c['icoder']:.1f}"],
            ["Quality per 1k tokens", "0.0445 vs 0.0284", f"{v['mas']:.4f} vs {v['icoder']:.4f}"],
            ["95% CI of quality difference", "[−0.060, +0.052]", f"[{lo:+.3f}, {hi:+.3f}]".replace("-", "−")]]
    table(s, X0, 1.3, [2.7, 3.1, 3.1], rows, size=10.5, row_h=0.38)
    callout(s, X0, 4.15, CW, 0.85, [("Similar quality, about half the LLM calls, on 40 tasks and 240 runs.", {"size": 13}),
                                    ("Not shown: that MAS is better, or formally equivalent (the CI is still too wide).",
                                     {"size": 10.5, "bold": False})], align="c")
    return s


def s_testing():
    s = slide("Validation", "Testing and Verification")
    stat_tiles(s, [(TESTS, "automated tests passing"), ("0", "network calls in tests"), ("1", "frozen evaluator for all"),
                   ("400", "official benchmark runs")], h=1.15, dark=(0,))
    card(s, X0, 2.7, 4.35, 2.3, "How the code is tested", bullets(
        ["Unit and end-to-end tests with a fake LLM, no quota used", "Schema checks on every agent artifact",
         "Regression test for every bug found (DECISIONS.md)", "Full suite: about 3–10 minutes"]), size=10.5)
    card(s, X0 + 4.55, 2.7, 4.35, 2.3, "How the comparison is kept fair", bullets(
        ["One pinned model; abort if the served model differs", "Same text, temperature, seed and token logger",
         "First non-outage attempt is official; bad code is never rerun", "Every rule and change logged in DECISIONS.md"]), size=10.5)
    return s


def s_limits():
    s = slide("Discussion", "Threats to Validity and Limitations")
    items = [("Small model, few tasks", "One free-tier model; 20 + 20 tasks. Wider CIs than a large study."),
             ("Consistency is text similarity", "It measures how close the code's wording is to the requirement, not correctness."),
             ("Runs ≠ correct", "A program that starts can still be logically wrong (seen in a generated tool)."),
             ("iCoder-style is ours", "A reimplementation from the paper; the original code is not public."),
             ("Published numbers", "iCoder used GPT-4o, other tasks and normalised scores: indicative only.")]
    for i, (h, b) in enumerate(items):
        y = 1.3 + i * 0.73
        num_badge(s, X0, y + 0.05, i + 1, d=0.36, size=10)
        tb(s, X0 + 0.5, y, 2.6, 0.6, [(h, {"bold": True})], size=11.5, color=INK, anchor="m")
        tb(s, X0 + 3.2, y, 5.7, 0.6, b, size=11, anchor="m")
    return s


def s_paper():
    s = slide("Paper", "IEEE Paper: Structure and Status",
              "paper/MAS_paper.tex (IEEEtran) and MAS_paper.pdf are generated from the data by paper/build_paper.py.")
    secs = ["I  Introduction", "II  Related work", "III  MAS design", "IV  Experimental setup", "V  Results (Tables I–V)",
            "    · head-to-head and held-out replication", "VI  Discussion and threats", "VII  Conclusion"]
    panel(s, X0, 1.3, 3.6, 3.7, [("Sections", {"bold": True, "color": INK, "size": 12, "space": 5})] +
          [(x, {"size": 11, "space": 3}) for x in secs], anchor="t")
    card(s, X0 + 3.8, 1.3, 5.1, 1.75, "Done", bullets(
        ["Full draft with every table and figure from the data", "Every number regenerated by one command",
         "Honest verdicts copied from the pre-registered rules"]), size=10.5)
    card(s, X0 + 3.8, 3.2, 5.1, 1.8, "Next", bullets(
        ["Choose a journal with the guide (Scopus / UGC-CARE)", "Move to the journal's template on Overleaf",
         "Guide's review, then submit before April"]), size=10.5)
    return s


def s_cost():
    s = slide("Results", "Cost: Tokens and LLM Calls per Task",
              "Main test, 20 tasks × 3 repeats. Fewer calls matter most on the free tier (the daily request limit).")
    bar_chart(s, X0 - 0.1, 1.25, 4.4, 3.4, ["MAS", "Single", "iCoder-style", "ChatDev"], (13956, 3824, 24421, 46035),
              "Tokens per task", [BLACK, "9A9A9A", "6E6E6E", "C4C4C4"], 50000, fmt="#,##0")
    bar_chart(s, X0 + 4.5, 1.25, 4.4, 3.4, ["MAS", "Single", "iCoder-style", "ChatDev"], (4.5, 1.0, 9.8, 14.9),
              "LLM calls per task", [BLACK, "9A9A9A", "6E6E6E", "C4C4C4"], 16, fmt="0.0")
    tb(s, X0, 4.75, CW, 0.3, "Quality per 1,000 tokens: MAS 0.0445, iCoder-style 0.0284.", size=10.5, color=MUTED)
    return s


def s_published():
    s = slide("Results", "Comparison with iCoder's Published Results",
              "Compare ratios, not raw numbers: different model, tasks and consistency scaling.")
    rows = [["Metric", "iCoder (paper, GPT-4o)", "ChatDev (paper)", "MAS (ours)", "ChatDev (ours)"],
            ["Executability", "0.95", "0.80", "0.98", "0.18"],
            ["Quality", "0.792", "0.655", "0.493", "0.103"],
            ["Tokens per task", "104,883", "30,417", "13,956", "46,035"],
            ["Quality vs ChatDev", "1.2×", "–", "4.8×", "–"],
            ["Tokens vs ChatDev", "3.4×", "–", "0.3×", "–"]]
    table(s, X0, 1.3, [1.85, 1.95, 1.5, 1.75, 1.85], rows, size=10.5, row_h=0.38)
    panel(s, X0, 3.75, CW, 1.25, [("Why absolute scores differ", {"bold": True, "color": INK, "size": 11.5, "space": 3})] + bullets(
        ["iCoder: GPT-4o and min–max normalised consistency; we use a small free model and raw cosine (lower for every system)",
         "So we never say “beats iCoder”; our fair comparison is the same-conditions iCoder-style baseline"]), size=10.5, anchor="t")
    return s


def s_status():
    s = slide("Work Done", "Implementation Status")
    done = ["Seven-role agent pipeline with typed, validated artifacts", "Deterministic checks: AST, Tester, Ruff, Bandit, Radon",
            "Adaptive stopping, best round kept", "Frozen evaluator with the four iCoder metrics",
            "Baselines: ChatDev, single agent, iCoder-style", "Feature checklist and format repair",
            "Resumable multi-day benchmark under a free quota", "FastAPI backend and React web app"]
    for i, tx in enumerate(done):
        y = 1.35 + i * 0.45
        shape(s, X0, y + 0.06, 0.28, 0.28, fill=BLACK, kind=MSO_SHAPE.OVAL, text=[("✓", {"font": "Segoe UI Symbol", "bold": True})],
              size=9, color=WHITE, align="c", inset=0)
        tb(s, X0 + 0.42, y, 4.75, 0.4, tx, size=11.5, anchor="m")
    for i, (big, small) in enumerate([("7", "agent roles"), (TESTS, "tests passing"), ("400", "official runs"), ("4", "systems compared")]):
        x = 5.85 + (i % 2) * 1.82
        y = 1.35 + (i // 2) * 1.8
        shape(s, x, y, 1.68, 1.62, fill=BLACK if i == 2 else PANEL, radius=0.06,
              text=[(big, {"bold": True, "size": 30}), (small, {"size": 10.5})], color=WHITE if i == 2 else INK, align="c", space=2)
    return s


def s_demo():
    s = slide("Demo", "Live Demo", "Run one short requirement live, then open its program with Run Program. Backup: these screenshots.")
    shot(s, "generate.png", X0, 1.3, 4.35, 2.7, "1  Enter a requirement and pick the system")
    shot(s, "compare.png", X0 + 4.55, 1.3, 4.35, 2.7, "2  Compare Systems shows the official results")
    panel(s, X0, 4.4, CW, 0.6, [[("Run it  ", {"bold": True, "color": INK}),
                                 ("python -m uvicorn mas.api.main:app --port 8000   ·   npm run dev   →   http://localhost:3000",
                                  {"font": "Consolas", "size": 10})]], size=10.5)
    return s


def s_thanks(next_text):
    s = slide("Thank You", "Questions?")
    callout(s, X0, 1.4, CW, 1.6, [("Thank You", {"size": 30}), ("Questions are welcome.", {"size": 13, "color": "BBBBBB"})], align="c")
    panel(s, X0, 3.25, CW, 1.6, [("Next", {"bold": True, "color": INK, "size": 12, "space": 4})] + bullets(next_text), size=11, anchor="t")
    return s


def progress(current, title, done, now):
    s = slide("Progress", title)
    timeline(s, current)
    card(s, X0, 2.6, 4.35, 2.4, "Done before this review", bullets(done), size=10.5)
    card(s, X0 + 4.55, 2.6, 4.35, 2.4, "New in this review", bullets(now), size=10.5)
    return s


# ================================================================== Review 3 (08 Jan 2027): results
def review3():
    ns = new_deck()
    title_slide(ns, "REVIEW 3  ·  RESULTS")
    progress(1, "Where We Are",
             ["System built: 7 agents, checks, web app", "First benchmark: 20 tasks, 1 repeat", "MAS 20/20 programs ran, ChatDev 2/20",
              "Open question: is it luck? (p = 0.19 vs single agent)"],
             ["Repeats 2 and 3: 180 runs, so results are not luck", "Ablation study: 40 runs, 4 variants",
              "iCoder-style baseline: 60 runs, rules fixed first", "Live demo of the finished app"])
    reuse(ns, "13 Proposed system flow")
    code_slide(*PIPELINE_CODE)
    reuse(ns, "NEW EVAL_SETUP")
    code_slide(*METRICS_CODE)
    s = slide("Experiments", "What We Ran Since Review 2", "All runs: model gemini-3.5-flash-lite, free tier, 450 requests per day, series v3.")
    stat_tiles(s, [("180", "main runs: 20 tasks × 3 systems × 3 repeats"), ("40", "ablation runs: 10 tasks × 4 variants"),
                   ("60", "iCoder-style runs: 20 tasks × 3 repeats"), ("280", "official runs in total")], h=1.4, dark=(3,))
    panel(s, X0, 3.0, CW, 2.0, [("Rules we kept", {"bold": True, "color": INK, "size": 12, "space": 4})] + bullets(
        ["Official run = first attempt that did not fail for an infrastructure reason", "Provider outages (HTTP 503) were rerun; bad code never was",
         "The run stops cleanly at the daily quota and resumes the next day", "Every result and rule recorded in DECISIONS.md (DEC-054 to DEC-059)"]),
          size=11, anchor="t")
    s_main_results()
    s_paired()
    s_cost()
    s_ablation()
    s_icoder_what()
    s_h2h()
    s_demo()
    s = slide("Summary", "Review 3 Summary")
    stat_tiles(s, [("0.493", "MAS quality (3 repeats)"), ("4.8×", "ChatDev's quality"), ("20 / 20", "tasks MAS beat ChatDev"),
                   ("Similar", "quality to iCoder-style, 43% fewer tokens")], h=1.35, dark=(0,))
    panel(s, X0, 2.95, CW, 2.05, [("What we can say", {"bold": True, "color": INK, "size": 12, "space": 4})] + bullets(
        ["MAS is clearly better than ChatDev and a single agent, and it is not luck (3 repeats, paired tests)",
         "MAS reaches similar quality to the iCoder-style approach (no significant difference) with about half the LLM calls",
         "We do not claim MAS beats iCoder: our fixed rules say the evidence is not strong enough"]), size=11, anchor="t")
    s_thanks(["Review 4: test MAS on 20 new tasks with rules fixed in advance", "Review 4: IEEE paper draft, testing and limitations"])
    out = os.path.join(PRES, "MAS_Review3_Results.pptx")
    ns["prs"].save(out)
    return out, len(ns["prs"].slides)


# ================================================================== Review 4 (05 Feb 2027): paper and validation
def review4():
    ns = new_deck()
    title_slide(ns, "REVIEW 4  ·  VALIDATION AND PAPER")
    progress(2, "Where We Are",
             ["Review 2: system built, first benchmark", "Review 3: 3 repeats, ablations, iCoder-style head-to-head",
              "MAS ≈ iCoder-style quality at 43% fewer tokens", "Not yet: proof on tasks we never used"],
             ["Two improvements: feature checklist, format repair", "Held-out test on 20 new tasks (120 runs)",
              f"Testing and verification ({TESTS} tests)", "IEEE paper draft and journal plan"])
    s = slide("Recap", "Review 3 in One Slide")
    stat_tiles(s, [("0.493", "MAS quality"), ("0.396", "single agent"), ("0.103", "ChatDev"), ("0.497", "iCoder-style")], h=1.25, dark=(0,))
    panel(s, X0, 2.85, CW, 2.15, [("Established at Review 3", {"bold": True, "color": INK, "size": 12, "space": 4})] + bullets(
        ["MAS beats ChatDev on 20/20 tasks (p < 0.0001) and the single agent (p = 0.03)",
         "Similar quality to iCoder-style (p = 0.93) with 43% fewer tokens and 54% fewer calls",
         "Open: does this hold on tasks the system was never developed on?"]), size=11, anchor="t")
    s_checklist()
    code_slide(*IMPROVE_CODE)
    s_heldout_design()
    code_slide(*FAIR_CODE)
    s_heldout_results()
    s_both_tests()
    s_testing()
    s_limits()
    s_paper()
    s_thanks(["Project report (26 Apr 2027)", "Final internal presentation with live demo (28 Apr 2027)",
              "Journal submission after the guide's approval"])
    out = os.path.join(PRES, "MAS_Review4_Paper_Validation.pptx")
    ns["prs"].save(out)
    return out, len(ns["prs"].slides)


# ================================================================== Final internal presentation (28 Apr 2027)
def final():
    ns = new_deck()
    title_slide(ns, "FINAL PRESENTATION")
    reuse(ns, "2 Introduction")
    reuse(ns, "NEW PROBLEM_MOT")
    reuse(ns, "6 Objectives")
    reuse(ns, "NEW ICODER_ARCH")
    reuse(ns, "NEW ICODER_RESULTS")
    reuse(ns, "9-11 Literature")
    reuse(ns, "NEW LIT2")
    reuse(ns, "12 Research gap")
    reuse(ns, "NEW IMPROVEMENTS")
    reuse(ns, "13 Proposed system flow")
    reuse(ns, "14 Roles")
    reuse(ns, "17 Architecture")
    code_slide(*PIPELINE_CODE)
    reuse(ns, "NEW TECH")
    reuse(ns, "NEW HALLUC", [("MAS programs ran in 20 of 20 tasks, ChatDev's in 2 of 20.   ",
                              "MAS programs ran in 59 of 60 runs, ChatDev's in 11 of 60.   ")])
    reuse(ns, "NEW EVAL_SETUP")
    code_slide(*METRICS_CODE)
    reuse(ns, "NEW WORKED")
    code_slide(*IMPROVE_CODE)
    s_status()
    s_demo()
    s = slide("Journey", "How the Project Progressed")
    timeline(s, 3)
    panel(s, X0, 2.6, CW, 2.4, [("Each review added one layer of evidence", {"bold": True, "color": INK, "size": 12, "space": 4})] + bullets(
        ["Review 2: the system works; first benchmark on 20 tasks", "Review 3: 3 repeats, ablations and a same-conditions iCoder-style baseline",
         "Review 4: improvements, held-out test on 20 new tasks with rules fixed first, IEEE paper",
         "Final: the complete result below"]), size=11.5, anchor="t")
    s_main_results()
    s_paired()
    s_ablation()
    s_h2h()
    s_heldout_results()
    code_slide(*FAIR_CODE)
    s_cost()
    s_published()
    s_limits()
    s = slide("Final Result", "Final Result")
    stat_tiles(s, [("400", "official runs, 40 tasks"), ("4.8×", "ChatDev's quality"), ("Similar", "quality to iCoder-style, on 2 task sets"),
                   ("~½", "the LLM calls of iCoder-style")], h=1.35, dark=(0,))
    callout(s, X0, 2.9, CW, 1.15, [("MAS turns a requirement into a running program more reliably than ChatDev and a single agent,", {"size": 13}),
                                   ("and reaches similar quality to the iCoder approach with about half the LLM calls, on a free model.", {"size": 13})],
            align="c")
    panel(s, X0, 4.2, CW, 0.8, [[("Honest limit  ", {"bold": True, "color": INK}),
                                 ("we do not claim MAS beats iCoder: by our pre-registered rules the quality difference is too small to call "
                                  "either way.", {})]], size=10.5)
    reuse(ns, "30 References")
    out = os.path.join(PRES, "MAS_Final_Presentation.pptx")
    ns["prs"].save(out)
    return out, len(ns["prs"].slides)


if __name__ == "__main__":
    for fn in (review3, review4, final):
        print("saved %s (%d slides)" % fn())
