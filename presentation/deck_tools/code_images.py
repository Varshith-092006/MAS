"""Render real excerpts of the project's code as large, readable images for the slides.

Each excerpt is read from the file at build time by line ranges, so the slide always shows the real code
with its real line numbers. Skipped lines are shown as a short "···" row; lines longer than the image width
wrap like an editor's soft wrap (continuation rows have no line number).
"""
import os
import textwrap

from PIL import Image, ImageDraw, ImageFont
from pygments.lexers import PythonLexer
from pygments.styles import get_style_by_name

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FONT_DIR = r"C:\Windows\Fonts"
PX = 34            # font size in pixels (images are placed at about 10 pt on the slide)
WIDTH = 50         # characters per row before soft wrap
GUTTER = 5         # characters for the line number column
BG, BAR, GUT, NUM, TITLE = "#16181D", "#2A2D34", "#16181D", "#6B7280", "#C9CDD4"
STYLE = get_style_by_name("github-dark")
_lexer = PythonLexer(stripnl=False, ensurenl=False)


def _font(bold=False):
    return ImageFont.truetype(os.path.join(FONT_DIR, "consolab.ttf" if bold else "consola.ttf"), PX)


def _color(ttype):
    while ttype is not None:
        st = STYLE.style_for_token(ttype)
        if st.get("color"):
            return "#" + st["color"], bool(st.get("bold"))
        ttype = ttype.parent
    return "#E6EDF3", False


def _rows(path, ranges):
    lines = open(os.path.join(ROOT, path), encoding="utf-8").read().splitlines()
    picked = []
    for i, (a, b) in enumerate(ranges):
        if i:
            picked.append(None)  # elision marker
        block = [lines[n - 1] for n in range(a, b + 1)]
        # each block is dedented on its own, so a deep excerpt next to a shallow one stays readable
        indent = min(len(t) - len(t.lstrip(" ")) for t in block if t.strip())
        picked += [(n, t[indent:] if t.strip() else "") for n, t in zip(range(a, b + 1), block)]
    rows = []  # (line number or "" or "...", [(text, color, bold)])
    for p in picked:
        if p is None:
            rows.append(("...", []))
            continue
        n, text = p
        spans = [(tok, *_color(tt)) for tt, tok in _lexer.get_tokens(text)]
        # soft-wrap the coloured spans at WIDTH characters
        cur, used, first = [], 0, True
        lead = " " * (min(len(text) - len(text.lstrip(" ")), 12) + 2)
        for tok, col, bold in spans:
            while tok:
                room = WIDTH - used
                if len(tok) > room and len(tok) <= WIDTH - len(lead) and used > len(lead) and tok.strip():
                    rows.append((str(n) if first else "", cur))  # break before a word instead of inside it
                    first, cur = False, [(lead, col, False)]
                    used = len(lead)
                    continue
                if len(tok) <= room:
                    cur.append((tok, col, bold))
                    used += len(tok)
                    tok = ""
                else:
                    cur.append((tok[:room], col, bold))
                    rows.append((str(n) if first else "", cur))
                    first, cur = False, [(lead, col, False)]
                    used = len(lead)
                    tok = tok[room:]
        rows.append((str(n) if first else "", cur))
    return rows


def render(path, ranges, out_png, caption=""):
    rows = _rows(path, ranges)
    f, fb = _font(), _font(True)
    cw = f.getlength("M")
    lh = int(PX * 1.38)
    bar_h = int(PX * 2.55)
    pad = int(PX * 0.6)
    w = int(pad * 2 + cw * (GUTTER + 1 + WIDTH))
    gap_h = int(lh * 0.6)
    h = bar_h + pad + sum(gap_h if num == "..." else lh for num, _ in rows) + pad
    im = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, w, bar_h], fill=BAR)
    for i, c in enumerate(("#FF5F57", "#FEBC2E", "#28C840")):
        r = PX * 0.22
        cx, cy = pad + i * PX * 0.75 + r, PX * 0.75
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=c)
    d.text((pad + PX * 2.6, PX * 0.75), caption, font=fb, fill="#FFFFFF", anchor="lm")
    d.text((pad + PX * 2.6, PX * 1.85), f"{path}  ·  line {ranges[0][0]}", font=f, fill=TITLE, anchor="lm")
    y = bar_h + pad
    for num, spans in rows:
        if num == "...":
            d.text((pad + cw * (GUTTER - 3), y - lh * 0.25), "···", font=f, fill=NUM)
            y += gap_h
            continue
        d.text((pad + cw * (GUTTER - len(num)), y), num, font=f, fill=NUM)
        x = pad + cw * (GUTTER + 1)
        for tok, col, bold in spans:
            d.text((x, y), tok, font=fb if bold else f, fill=col)
            x += cw * len(tok)
        y += lh
    im.save(out_png)
    return out_png, len(rows)


# ------------------------------------------------------------------ the excerpts used on the slides
SNIPPETS = {
    # MAS pipeline
    "router": ("mas/agents/router.py", [(59, 62), (95, 95)], "Router: complexity score without an LLM call"),
    "parse": ("mas/agents/developer.py", [(397, 399), (402, 405)], "Developer: file blocks first, then JSON"),
    "checks": ("mas/analysis/deterministic_checker.py", [(47, 51)], "Checker: syntax errors found without an LLM"),
    "stop_rule": ("mas/agents/reflection.py", [(92, 92), (96, 97), (102, 102), (106, 106)],
                  "Reflection: when to stop repairing"),
    # evaluation
    "completeness": ("eval/scorers/icoder_metrics.py", [(53, 56), (64, 64)], "Completeness: functions that are not stubs"),
    "executability": ("eval/scorers/icoder_metrics.py", [(134, 135)], "Executability: does the program run?"),
    "consistency": ("eval/scorers/icoder_metrics.py", [(207, 208), (212, 212)], "Consistency: requirement vs code meaning"),
    "quality": ("eval/scorers/icoder_metrics.py", [(245, 247)], "Quality = C × E × Consistency"),
    # Review 4 improvements
    "feature_step": ("mas/agents/manager.py", [(23, 26)], "Manager: plan 3 to 8 named features"),
    "feature_check": ("mas/analysis/feature_coverage.py", [(78, 84)], "Checklist: each feature must exist in the code"),
    "empty_retry": ("mas/agents/developer.py", [(384, 384), (387, 387), (394, 394)], "Format repair: re-ask an empty answer"),
    "salvage": ("mas/agents/developer.py", [(121, 124), (127, 127)], "Format repair: keep plain Python if valid"),
    # validation
    "heldout_select": ("scripts/select_heldout_tasks.py", [(52, 54), (58, 58), (64, 64)], "Held-out: earlier tasks are excluded"),
    "rules": ("scripts/analyze_heldout_v4.py", [(79, 83)], "Rules H1–H5, fixed before the runs"),
    "official": ("eval/runner.py", [(186, 188), (191, 192)], "Official run: first attempt without an outage"),
    "stats": ("eval/stats.py", [(59, 60), (94, 95)], "Statistics: bootstrap CI and Wilcoxon test"),
}


def build_all(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    out = {}
    for key, (path, ranges, caption) in SNIPPETS.items():
        png, n = render(path, ranges, os.path.join(out_dir, f"code_{key}.png"), caption)
        out[key] = (png, caption, path, n)
    return out


if __name__ == "__main__":
    import sys
    for k, (png, cap, path, n) in build_all(sys.argv[1] if len(sys.argv) > 1 else ".").items():
        print(f"{k:15s} {n:2d} rows  {png}")
