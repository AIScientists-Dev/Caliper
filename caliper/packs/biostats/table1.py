"""Baseline characteristics by arm ("Table 1"), as a clean HTML page and a PNG.

Following CONSORT, there are no p-values: in a randomised trial any baseline difference is
chance by construction. The standardised mean difference (SMD) is shown instead, so a
reader can see which imbalances are large enough to matter for adjustment.
"""
from __future__ import annotations

import base64
import html
import os
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from . import style as S
from .review import package, verdict

MISSING_REVIEW = 0.10
SMD_NOTE = 0.10
SMD_REVIEW = 0.20   # randomisation rarely produces more than this in arms of 100+


def _smd_cont(a: pd.Series, b: pd.Series) -> float:
    s = np.sqrt((a.var(ddof=1) + b.var(ddof=1)) / 2)
    return float(abs(a.mean() - b.mean()) / s) if s > 0 else 0.0


def _smd_bin(p1: float, p0: float) -> float:
    s = np.sqrt((p1 * (1 - p1) + p0 * (1 - p0)) / 2)
    return float(abs(p1 - p0) / s) if s > 0 else 0.0


def table1(df: pd.DataFrame, arm: str, order: List[str], variables: Dict[str, str],
           out_html: Optional[str] = None, out_png: Optional[str] = None, title: str = "",
           subtitle: str = "", source: str = "") -> dict:
    """variables maps column -> display label. Numbers get mean (SD), or median [IQR]
    when skewed; text columns get n (%) per level."""
    d = df[df[arm].isin(order)]
    groups = [d[d[arm] == g] for g in order]
    rows, reasons, notes, small = [], [], [], []
    for col, label in variables.items():
        miss = int(d[col].isna().sum())
        if pd.api.types.is_numeric_dtype(d[col]):
            x = d[col].dropna()
            skewed = abs(float(x.skew())) > 1
            def cell(s):
                s = s.dropna()
                if skewed:
                    q1, q2, q3 = s.quantile([.25, .5, .75])
                    return f"{q2:.0f} [{q1:.0f}–{q3:.0f}]"
                return f"{s.mean():.1f} ({s.std(ddof=1):.1f})"
            smd = _smd_cont(groups[1][col].dropna(), groups[0][col].dropna())
            rows.append({"label": f"{label}, {'median [IQR]' if skewed else 'mean (SD)'}",
                         "cells": [cell(g[col]) for g in groups] + [cell(d[col])],
                         "smd": smd, "kind": "num"})
        else:
            levels = sorted(d[col].dropna().unique().tolist(), key=str)
            sm = max(_smd_bin((groups[1][col] == lv).mean(), (groups[0][col] == lv).mean())
                     for lv in levels) if levels else 0.0
            rows.append({"label": f"{label}, n (%)", "cells": ["", "", ""], "smd": sm, "kind": "head"})
            for lv in levels:
                cells = []
                for g in groups + [d]:
                    k = int((g[col] == lv).sum())
                    cells.append(f"{k} ({100 * k / max(len(g), 1):.0f}%)")
                    if k < 5 and g is not d:
                        small.append(f"{label}: {lv}")
                rows.append({"label": str(lv), "cells": cells, "smd": None, "kind": "level"})
        if miss:
            rows.append({"label": "Missing", "cells": [str(int(g[col].isna().sum())) for g in groups]
                         + [str(miss)], "smd": None, "kind": "level"})
            if miss / len(d) > MISSING_REVIEW:
                reasons.append(f"{label} is missing for {miss} of {len(d)} patients "
                               f"({miss / len(d):.0%}).")
    smds = [(r["label"].split(",")[0], round(r["smd"], 2)) for r in rows if r["smd"] is not None]
    huge = [f"{name} ({x:.2f})" for name, x in smds if x > SMD_REVIEW]
    big = [name for name, x in smds if SMD_NOTE < x <= SMD_REVIEW]
    if huge:
        reasons.append("The arms differ more than randomisation usually produces on "
                       + ", ".join(huge) + " (standardised difference above "
                       f"{SMD_REVIEW}); check how patients were allocated, and adjust for these.")
    if big:
        notes.append("Arms differ by 0.1 to 0.2 SMD on " + ", ".join(big) +
                     "; in a randomised trial that is chance, but consider adjusting for it.")
    if small:
        notes.append(f"{len(set(small))} categories have fewer than 5 patients in an arm.")
    v = verdict(reasons, notes)

    header = [f"{g}<br><span>n = {len(x)}</span>" for g, x in zip(order, groups)] + \
             [f"Total<br><span>n = {len(d)}</span>", "SMD"]
    result = {"columns": [f"{g} (n={len(x)})" for g, x in zip(order, groups)] + [f"Total (n={len(d)})"],
              "rows": [{"label": r["label"], "cells": r["cells"], "smd": r["smd"]} for r in rows]}
    facts = {"n": len(d), "n_by_arm": {g: len(x) for g, x in zip(order, groups)},
             "max_smd": max([r["smd"] for r in rows if r["smd"] is not None] or [0]),
             "variables": len(variables)}
    headline = (f"Baseline table for {len(d)} patients across {len(variables)} characteristics; "
                f"largest arm difference SMD {facts['max_smd']:.2f}")
    files, figures = [], []
    title = title or "Baseline characteristics"
    if out_html:
        files.append(_html(rows, header, v, out_html, title, subtitle, source))
    if out_png:
        figures.append(_png(rows, order, groups, d, v, out_png, title, subtitle, source))
    return package("table1", headline, result, facts, v, figures, files)


def _font_face() -> str:
    out = []
    for w, f in ((400, "CaliperSans-Regular.ttf"), (600, "CaliperSans-SemiBold.ttf")):
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", f)
        if os.path.exists(p):
            b = base64.b64encode(open(p, "rb").read()).decode()
            out.append(f"@font-face{{font-family:'CaliperSans';font-weight:{w};"
                       f"src:url(data:font/ttf;base64,{b}) format('truetype');}}")
    return "".join(out)


def _html(rows, header, v, path, title, subtitle, source) -> str:
    review = v["status"] == "review"
    pill = (f"<span class='pill {'rev' if review else 'ok'}'>Caliper · {html.escape(v['label'])}</span>")
    why = ""
    if v["reasons"] or v["notes"]:
        items = "".join(f"<li>{html.escape(r)}</li>" for r in v["reasons"]) + \
            "".join(f"<li class='note'>{html.escape(n)}</li>" for n in v["notes"])
        why = (f"<h2>{'Why a statistician should look' if review else 'Caliper notes'}</h2>"
               f"<ul>{items}</ul>")
    body = []
    for r in rows:
        cls = {"head": "grp", "level": "lvl", "num": "num"}[r["kind"]]
        smd = "" if r["smd"] is None else f"{r['smd']:.2f}"
        flag = " class='flag'" if r["smd"] is not None and round(r["smd"], 2) > SMD_NOTE else ""
        body.append(f"<tr class='{cls}'><th>{html.escape(r['label'])}</th>" +
                    "".join(f"<td>{html.escape(c)}</td>" for c in r["cells"]) +
                    f"<td{flag}>{smd}</td></tr>")
    css = (_font_face() + """
body{margin:0;background:#ece9e0;color:#1c1a15;font-family:'IBM Plex Sans','CaliperSans','Helvetica Neue',sans-serif}
main{max-width:860px;margin:48px auto;padding:0 28px}
header{display:flex;justify-content:space-between;align-items:flex-start;gap:24px}
h1{font-size:22px;font-weight:600;margin:0 0 6px}
p.sub{color:#6f6a5e;margin:0 0 28px;font-size:14px}
.pill{font-size:12.5px;font-weight:600;padding:6px 12px;border-radius:999px;white-space:nowrap;border:1px solid}
.pill.ok{color:#2f8f57;background:#d7eadc;border-color:#2f8f57}
.pill.rev{color:#9a5b13;background:#f3e2c4;border-color:#9a5b13}
table{width:100%;border-collapse:collapse;font-size:14px;font-variant-numeric:tabular-nums}
thead th{font-weight:600;color:#6f6a5e;text-align:right;padding:8px 10px;border-bottom:1.5px solid #1c1a15;vertical-align:bottom;font-size:13px}
thead th:first-child{text-align:left}
thead span{font-weight:400}
tbody th{text-align:left;font-weight:400;padding:6px 10px}
tbody td{text-align:right;padding:6px 10px;white-space:nowrap}
tr.grp th,tr.num th{font-weight:600}
tr.grp th,tr.grp td,tr.num th,tr.num td{border-top:1px solid #cfcabc;padding-top:10px}
tr.lvl th{padding-left:28px}
td.flag{color:#9a5b13;font-weight:600}
tbody tr:last-child th,tbody tr:last-child td{border-bottom:1.5px solid #1c1a15}
h2{font-size:14px;color:#9a5b13;margin:28px 0 6px}
ul{margin:0;padding-left:20px;font-size:14px;line-height:1.5}
li.note{color:#6f6a5e}
footer{margin-top:22px;color:#6f6a5e;font-size:12px;line-height:1.5}
""")
    doc = (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
           f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
           f"<title>{html.escape(title)}</title><style>{css}</style></head><body><main>"
           f"<header><div><h1>{html.escape(title)}</h1>"
           f"<p class='sub'>{html.escape(subtitle)}</p></div>{pill}</header>"
           f"<table><thead><tr><th>Characteristic</th>" +
           "".join(f"<th>{h}</th>" for h in header) + "</tr></thead><tbody>" +
           "".join(body) + "</tbody></table>" + why +
           f"<footer>SMD: standardised mean difference between the two arms (above 0.1 marked). "
           f"No p-values, following CONSORT. {html.escape(source)}</footer></main></body></html>")
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(doc)
    return path


def _png(rows, order, groups, d, v, path, title, subtitle, source) -> str:
    rh = 0.27
    W = 8.6
    fr = S.Frame(W, rh * (len(rows) + 2) + 0.05, title, subtitle, v,
                 (source + "  " if source else "") +
                 "SMD: standardised mean difference between arms; no p-values, following CONSORT.")
    ax = fr.fig.add_axes(fr.body(0, 0.05, W, rh * (len(rows) + 2)))
    ax.set_xlim(0, W)
    ax.set_ylim(len(rows) + 1.2, -0.9)
    ax.axis("off")
    xs = [W - 3.65, W - 2.35, W - 1.15, W - 0.35]   # right edges of the number columns
    heads = [f"{g}\nn = {len(x)}" for g, x in zip(order, groups)] + [f"Total\nn = {len(d)}", "SMD"]
    ax.text(0.35, 0, "Characteristic", fontsize=8.8, color=S.MUTED, fontweight="semibold", va="center")
    for x, h in zip(xs, heads):
        ax.text(x, 0, h, fontsize=8.6, color=S.MUTED, fontweight="semibold", ha="right",
                va="center", linespacing=1.25)
    ax.plot([0.35, W - 0.35], [0.75, 0.75], color=S.INK, lw=1.1)
    for i, r in enumerate(rows, start=1):
        y = i + 0.35
        bold = r["kind"] in ("head", "num")
        if bold and i > 1:
            ax.plot([0.35, W - 0.35], [y - 0.5, y - 0.5], color=S.RULE, lw=0.6)
        ax.text(0.35 + (0.25 if r["kind"] == "level" else 0), y, r["label"], fontsize=9,
                fontweight="semibold" if bold else "normal", va="center")
        for x, c in zip(xs, r["cells"]):
            ax.text(x, y, c, fontsize=9, ha="right", va="center")
        if r["smd"] is not None:
            flag = round(r["smd"], 2) > SMD_NOTE
            ax.text(xs[3], y, f"{r['smd']:.2f}", fontsize=9, ha="right", va="center",
                    color=S.AMBER if flag else S.INK, fontweight="semibold" if flag else "normal")
    ax.plot([0.35, W - 0.35], [len(rows) + 0.85] * 2, color=S.INK, lw=1.1)
    return fr.save(path)
