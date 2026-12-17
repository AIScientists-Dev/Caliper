"""Single-file HTML report for a benchmark run: promise vs measured, escalation, table.

Self-contained: fonts are inlined, charts are inline SVG, no network. Same design
language as the console (IBM Plex, warm neutrals, one green accent, light/dark).
"""
from __future__ import annotations

import base64
import html
import math
import os
import time
from typing import Dict, List, Optional

FONTS = os.path.join(os.path.dirname(os.path.dirname(__file__)), "console", "static", "fonts")
MARK = os.path.join(os.path.dirname(os.path.dirname(__file__)), "console", "static", "favicon.svg")


def _font(name: str) -> str:
    with open(os.path.join(FONTS, name), "rb") as f:
        return base64.b64encode(f.read()).decode()


def _pct(x: float, d: int = 0) -> str:
    return f"{100 * x:.{d}f}%"


# ---------------------------------------------------------------- charts -----------
W, H, L, R, T, B = 560, 340, 58, 18, 18, 46


def _xpos(alphas: List[float]):
    lo, hi = math.log(min(alphas)), math.log(max(alphas))
    return lambda a: L + (W - L - R) * ((math.log(a) - lo) / (hi - lo) if hi > lo else 0.5)


def _frame(alphas, ymax, ylab, xlab="Promise you set (α)") -> List[str]:
    x = _xpos(alphas)
    y = lambda v: T + (H - T - B) * (1 - v / ymax)  # noqa: E731
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" class="chart">']
    step = 0.05 if ymax <= 0.31 else 0.2
    v = 0.0
    while v <= ymax + 1e-9:
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{y(v):.1f}" y2="{y(v):.1f}" class="grid"/>'
                   f'<text x="{L - 8}" y="{y(v) + 4:.1f}" class="tick" text-anchor="end">{_pct(v)}</text>')
        v += step
    for a in alphas:
        out.append(f'<text x="{x(a):.1f}" y="{H - B + 20}" class="tick" text-anchor="middle">{_pct(a)}</text>')
    out.append(f'<text x="{(L + W - R) / 2:.1f}" y="{H - 6}" class="axl" text-anchor="middle">{xlab}</text>'
               f'<text transform="translate(14 {(T + H - B) / 2:.1f}) rotate(-90)" class="axl" '
               f'text-anchor="middle">{ylab}</text>')
    return out


def promise_chart(res: dict) -> str:
    rows = res["alphas"]
    alphas = [r["alpha"] for r in rows]
    ymax = max(0.2, max(r["pass_all"]["error"]["p90"] for r in rows),
               max(r["caliper"]["error"]["p90"] for r in rows))
    ymax = math.ceil(ymax / 0.05) * 0.05
    x = _xpos(alphas)
    y = lambda v: T + (H - T - B) * (1 - min(v, ymax) / ymax)  # noqa: E731
    out = _frame(alphas, ymax, "Wrong among passed (test)")
    # promise line
    out.append('<polyline class="diag" points="' + " ".join(f"{x(a):.1f},{y(a):.1f}" for a in alphas) + '"/>')
    out.append(f'<text x="{x(alphas[-1]) - 6:.1f}" y="{y(alphas[-1]) - 8:.1f}" class="note" text-anchor="end">promise</text>')
    # pass-all reference
    pa = rows[0]["pass_all"]["error"]["mean"]
    out.append(f'<line x1="{L}" x2="{W - R}" y1="{y(pa):.1f}" y2="{y(pa):.1f}" class="ref"/>'
               f'<text x="{L + 6}" y="{y(pa) - 6:.1f}" class="note">no gate: {_pct(pa, 1)} wrong</text>')
    pts = []
    for r in rows:
        c = r["caliper"]
        if c["pass_rate"] <= 0:
            out.append(f'<text x="{x(r["alpha"]):.1f}" y="{y(0) - 8:.1f}" class="note" '
                       f'text-anchor="middle">all to human</text>')
            continue
        e = c["error"]
        xx = x(r["alpha"])
        out.append(f'<line x1="{xx:.1f}" x2="{xx:.1f}" y1="{y(e["p10"]):.1f}" y2="{y(e["p90"]):.1f}" class="bar"/>')
        pts.append((xx, y(e["mean"])))
    if pts:
        out.append('<polyline class="meas" points="' + " ".join(f"{a:.1f},{b:.1f}" for a, b in pts) + '"/>')
        out += [f'<circle cx="{a:.1f}" cy="{b:.1f}" r="4.5" class="dot"/>' for a, b in pts]
    out.append("</svg>")
    return "".join(out)


def escalation_chart(res: dict) -> str:
    rows = res["alphas"]
    alphas = [r["alpha"] for r in rows]
    x = _xpos(alphas)
    y = lambda v: T + (H - T - B) * (1 - v)  # noqa: E731
    out = _frame(alphas, 1.0, "Sent to a human (test)")
    fx = rows[0]["fixed"]["escalation"]["mean"]
    out.append(f'<line x1="{L}" x2="{W - R}" y1="{y(fx):.1f}" y2="{y(fx):.1f}" class="ref"/>'
               f'<text x="{W - R - 4}" y="{y(fx) - 6:.1f}" class="note" text-anchor="end">'
               f'fixed threshold {res["fixed_tau"]}: {_pct(fx)}</text>')
    pts = [(x(r["alpha"]), r["caliper"]["escalation"]) for r in rows]
    for xx, e in pts:
        out.append(f'<line x1="{xx:.1f}" x2="{xx:.1f}" y1="{y(e["p10"]):.1f}" y2="{y(e["p90"]):.1f}" class="bar"/>')
    out.append('<polyline class="meas" points="' + " ".join(f"{a:.1f},{y(e['mean']):.1f}" for a, e in pts) + '"/>')
    out += [f'<circle cx="{a:.1f}" cy="{y(e["mean"]):.1f}" r="4.5" class="dot"/>' for a, e in pts]
    out.append("</svg>")
    return "".join(out)


# ---------------------------------------------------------------- page -------------
CSS = """
@font-face{font-family:"Plex Mono";src:url(data:font/woff2;base64,%(m4)s) format("woff2");font-weight:400}
@font-face{font-family:"Plex Mono";src:url(data:font/woff2;base64,%(m6)s) format("woff2");font-weight:600}
@font-face{font-family:"Plex Sans";src:url(data:font/woff2;base64,%(sv)s) format("woff2");font-weight:100 700}
:root{--bg:#ece9e0;--raise:#f4f2ec;--ink:#1c1a15;--ink-2:#47433a;--muted:#6a6558;--rule:#d5d0c3;--rule-2:#c3bdae;
--accent:#2f8f57;--accent-ink:#1f6b3f;--red-ink:#8e231d;--mono:"Plex Mono",ui-monospace,Menlo,monospace;
--sans:"Plex Sans",-apple-system,"PingFang SC",sans-serif;color-scheme:light}
:root[data-theme=dark]{--bg:#15140f;--raise:#1d1c16;--ink:#ece8dc;--ink-2:#c9c4b5;--muted:#9a9484;--rule:#2c2a22;
--rule-2:#3b382e;--accent:#5bbf86;--accent-ink:#8fd8ab;--red-ink:#f59a90;color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:400 15px/1.55 var(--sans);-webkit-font-smoothing:antialiased}
.wrap{max-width:1120px;margin:0 auto;padding:0 32px 64px}
header{display:flex;align-items:center;gap:12px;height:60px;border-bottom:1px solid var(--rule)}
header svg.mark{width:28px;height:22px;color:var(--ink)} header .t{font:600 15px/1 var(--sans)}
.label{font:600 11px/1 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}
header .sp{flex:1} header button{height:32px;padding:0 12px;border:1px solid var(--rule-2);border-radius:7px;background:none;
color:var(--ink-2);font:600 11px/1 var(--mono);letter-spacing:.07em;text-transform:uppercase;cursor:pointer}
h1{font:600 34px/1.15 var(--sans);letter-spacing:-.02em;margin:44px 0 10px;max-width:24ch}
.lede{font-size:18px;line-height:1.5;color:var(--ink-2);max-width:62ch;margin:0}
.lede b{color:var(--ink);font-weight:600}
.facts{display:grid;grid-template-columns:repeat(4,1fr);margin:32px 0 8px;border-top:1px solid var(--rule);border-bottom:1px solid var(--rule)}
.facts>div{padding:16px 0 16px 18px}.facts>div:first-child{padding-left:0}.facts>div+div{border-left:1px solid var(--rule)}
.facts .v{font:600 30px/1.05 var(--sans);letter-spacing:-.02em;margin-top:8px}.facts .v.ok{color:var(--accent-ink)}
.facts .n{font:12px/1.35 var(--mono);color:var(--muted);margin-top:6px}
h2{font:600 19px/1.25 var(--sans);margin:48px 0 6px}
.sub{color:var(--ink-2);max-width:70ch;margin:0 0 18px}
.charts{display:grid;grid-template-columns:1fr 1fr;gap:40px}
.chart{width:100%%;height:auto;display:block}
.chart .grid{stroke:var(--rule);stroke-width:1}.chart .tick{font:11px var(--mono);fill:var(--muted)}
.chart .axl{font:600 10.5px var(--mono);letter-spacing:.06em;text-transform:uppercase;fill:var(--muted)}
.chart .diag{fill:none;stroke:var(--ink-2);stroke-width:1.5;stroke-dasharray:5 4}
.chart .ref{stroke:var(--muted);stroke-width:1;stroke-dasharray:2 4}
.chart .note{font:11.5px var(--sans);fill:var(--muted)}
.chart .bar{stroke:var(--accent);stroke-width:2.5;stroke-linecap:round;opacity:.45}
.chart .meas{fill:none;stroke:var(--accent);stroke-width:2}.chart .dot{fill:var(--accent);stroke:var(--bg);stroke-width:2}
figcaption{font-size:13px;color:var(--muted);margin-top:8px;max-width:60ch}
table{width:100%%;border-collapse:collapse;font:13px/1.4 var(--mono);font-variant-numeric:tabular-nums}
th{font:600 10.5px/1.2 var(--mono);letter-spacing:.07em;text-transform:uppercase;color:var(--muted);text-align:right;padding:10px 8px;border-bottom:1px solid var(--rule-2)}
td{text-align:right;padding:9px 8px;border-bottom:1px solid var(--rule)}th:first-child,td:first-child{text-align:left}
td.bad{color:var(--red-ink)} td.good{color:var(--accent-ink)} tr.grp td{border-bottom:0;padding-top:22px;font:600 13px var(--sans);text-align:left}
.say{margin:0;padding:0;list-style:none}.say li{padding:10px 0;border-top:1px solid var(--rule);max-width:80ch}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:40px}.cols p{margin:0 0 12px;color:var(--ink-2);max-width:60ch}
footer{margin-top:56px;padding-top:16px;border-top:1px solid var(--rule);font:12px/1.5 var(--mono);color:var(--muted)}
@media(max-width:820px){.wrap{padding:0 18px 48px}.charts,.cols{grid-template-columns:1fr}.facts{grid-template-columns:1fr 1fr}
.facts>div:nth-child(3){padding-left:0;border-left:0}h1{font-size:27px}}
"""


def _table(results: Dict[str, dict], labels: Dict[str, str], noun: str = "designs") -> str:
    head = ("<tr><th>Promise α</th><th>Passed without human</th><th>Wrong among passed</th>"
            "<th>Middle 80% of splits</th><th>Promise broken</th><th>Fixed 0.5: wrong</th>"
            "<th>Fixed: broken</th><th>No gate: wrong</th></tr>")
    body = []
    for s, res in results.items():
        body.append(f'<tr class="grp"><td colspan="8">{html.escape(labels.get(s, s))} · '
                    f'{res["n"]} {noun}, {res["n_cal"]} to calibrate / {res["n_test"]} to test</td></tr>')
        for r in res["alphas"]:
            c, f = r["caliper"], r["fixed"]
            vr = c["violation_rate"]
            cls = "good" if vr <= res["delta"] else "bad"
            body.append(
                f"<tr><td>{_pct(r['alpha'])}</td><td>{_pct(c['pass_rate'])}</td>"
                f"<td>{_pct(c['pooled_error'], 1) if c['pass_rate'] > 0 else '–'}</td>"
                f"<td>{_pct(c['error']['p10'], 1)}–{_pct(c['error']['p90'], 1)}</td>"
                f"<td class='{cls}'>{c['violations']} / {res['n_splits']}</td>"
                f"<td>{_pct(f['pooled_error'], 1)}</td><td>{f['violations']} / {res['n_splits']}</td>"
                f"<td>{_pct(r['pass_all']['pooled_error'], 1)}</td></tr>")
    return f"<table>{head}{''.join(body)}</table>"


def render(results: Dict[str, dict], meta: dict, primary: str, headline_alpha: float = 0.05,
           sentences: Optional[List[str]] = None) -> str:
    from .runner import sentence
    res = results[primary]
    hrow = next(r for r in res["alphas"] if math.isclose(r["alpha"], headline_alpha))
    c = hrow["caliper"]
    held = sum(1 for r in res["alphas"] if r["caliper"]["violation_rate"] <= res["delta"])
    labels = meta.get("labels", {})
    noun = meta.get("noun", "items")
    sentences = sentences or [sentence(res, r["alpha"], noun) for r in res["alphas"]]
    with open(MARK) as f:
        mark = f.read().replace('fill="#1c1a15"', 'fill="currentColor"').replace(
            "<svg ", '<svg class="mark" aria-hidden="true" ', 1)
    css = CSS % {"m4": _font("plex-mono-400.woff2"), "m6": _font("plex-mono-600.woff2"),
                 "sv": _font("plex-sans-var.woff2")}
    facts = [
        ("Promise", _pct(headline_alpha), f"at most this share wrong among passed, {_pct(1 - res['delta'])} confidence", ""),
        ("Passed without a human", _pct(c["pass_rate"]), f"mean over {res['n_splits']} splits", ""),
        ("Wrong among passed", _pct(c["pooled_error"], 1) if c["pass_rate"] > 0 else "–",
         f"no gate: {_pct(hrow['pass_all']['pooled_error'], 1)}", "ok" if c["pooled_error"] <= headline_alpha else ""),
        ("Promise broken", f"{c['violations']} / {res['n_splits']}", f"splits; target ≤ {_pct(res['delta'])}",
         "ok" if c["violation_rate"] <= res["delta"] else ""),
    ]
    facts_html = "".join(f'<div><div class="label">{a}</div><div class="v {k}">{b}</div><div class="n">{n}</div></div>'
                         for a, b, n, k in facts)
    caveats = "".join(f"<li>{html.escape(x)}</li>" for x in meta.get("caveats", []))
    method = "".join(f"<p>{html.escape(x)}</p>" for x in meta.get("method", []))
    title = meta.get("title", "Does the gate keep its promise?")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)} · Caliper benchmark</title><style>{css}</style>
<script>(function(){{var t=localStorage.getItem("caliper.report.theme");if(!t)t=matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light";document.documentElement.dataset.theme=t}})();</script>
</head><body><div class="wrap">
<header>{mark}<span class="t">Caliper</span><span class="label">Benchmark · {html.escape(meta.get("domain_label", ""))}</span>
<span class="sp"></span><span class="label">{time.strftime("%Y-%m-%d")}</span>
<button onclick="var r=document.documentElement;r.dataset.theme=r.dataset.theme==='dark'?'light':'dark';localStorage.setItem('caliper.report.theme',r.dataset.theme)">Light / dark</button></header>
<h1>{html.escape(title)}</h1>
<p class="lede">{html.escape(sentence(res, headline_alpha, noun) or "")} The promise held, in the sense of being broken in at most {_pct(res['delta'])} of splits, at <b>{held} of {len(res['alphas'])}</b> settings.</p>
<div class="facts">{facts_html}</div>

<h2>Promise against what happened</h2>
<p class="sub">Each dot is the share of wrong verdicts among the {html.escape(noun)} Caliper passed without a human, averaged over {res['n_splits']} random calibration/test splits; the bar spans the middle 80% of splits. Below the dashed diagonal means the promise was kept.</p>
<div class="charts"><figure style="margin:0">{promise_chart(res)}<figcaption>{html.escape(labels.get(primary, primary))}. Points missing at a setting mean every {html.escape(noun[:-1] if noun.endswith("s") else noun)} went to a human.</figcaption></figure>
<figure style="margin:0">{escalation_chart(res)}<figcaption>The price of a tighter promise: more {html.escape(noun)} go to a human. A fixed threshold costs the same at every setting and does not adapt.</figcaption></figure></div>

<h2>In plain words</h2>
<ul class="say">{"".join(f"<li>{html.escape(s)}</li>" for s in sentences if s)}</ul>

<h2>All numbers</h2>
<p class="sub">"Promise broken" counts splits where the test share of wrong-among-passed exceeded α. The test half is small, so this count runs high even for a gate whose true error is under α. Green: at most {_pct(res['delta'])} of splits.</p>
{_table(results, labels, noun)}

<h2>How it was measured, and what to keep in mind</h2>
<div class="cols"><div>{method}</div><div><ul class="say">{caveats}</ul></div></div>
<footer>Generated by <span>caliper bench {html.escape(meta.get("domain", ""))}</span> · δ = {res['delta']} · {res['n_splits']} splits · seed {res['seed']} · calibration share {res['cal_frac']}</footer>
</div></body></html>"""
