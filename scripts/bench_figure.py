"""Draw docs/img/bench-promise.svg from the Omninvent result of `caliper bench omninvent`.

    python scripts/bench_figure.py [path/to/latest.json]
    rsvg-convert -w 2400 docs/img/bench-promise.svg -o docs/img/bench-promise.png

Reads ~/.caliper/bench/omninvent/latest.json by default. Hand-written SVG in the house
style (DESIGN.md): cream panel, ink text, one green for Caliper.
"""
import json
import os
import sys

SRC = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~/.caliper/bench/omninvent/latest.json")
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "img", "bench-promise.svg")

BG, INK, INK2, MUTED, RULE, GREEN = "#ece9e0", "#1c1a15", "#47433a", "#6a6558", "#d5d0c3", "#2f8f57"

d = json.load(open(SRC))
res = next(iter(d["results"].values()))
rows = res["alphas"]
n, splits, base = res["n"], res["n_splits"], res["base_error"]


def pct(x, dp=0):
    s = f"{100 * x:.{dp}f}"
    return s + "%"


W, H = 1200, 600
out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t d">',
       '<title id="t">Omninvent Bench: does Caliper keep its promise?</title>',
       f'<desc id="d">{n} hardware designs, {splits} random splits. Left: share of designs let through without a person '
       'at each promised maximum error. Right: the actual error among those, with the range over 80% of splits, '
       f'against the promise and against {pct(base, 1)} with no gate.</desc>',
       '<defs><style>'
       '.mono{font-family:"IBM Plex Mono","SF Mono",Menlo,Consolas,monospace}'
       '.sans{font-family:"IBM Plex Sans","Helvetica Neue",Helvetica,Arial,sans-serif}'
       f'.lab{{font-size:12px;font-weight:600;letter-spacing:1.3px;fill:{MUTED}}}'
       f'.tick{{font-size:13px;fill:{MUTED}}}'
       f'.val{{font-size:15px;font-weight:600;fill:{INK};paint-order:stroke;stroke:{BG};stroke-width:5px;stroke-linejoin:round}}'
       f'.note{{font-size:13px;fill:{MUTED}}}'
       '</style></defs>',
       f'<rect width="{W}" height="{H}" rx="18" fill="{BG}"/>',
       f'<text x="60" y="64" class="sans" font-size="26" font-weight="600" fill="{INK}" letter-spacing="-0.4">'
       'Does Caliper keep its promise?</text>',
       f'<text x="60" y="92" class="mono lab">OMNINVENT BENCH · {n} HARDWARE DESIGNS · {splits} RANDOM SPLITS · '
       f'NO GATE: {pct(base, 1)} WRONG</text>']

# shared geometry
T, B = 170, 470            # plot top / baseline
PW = 460                   # plot width
panels = [(80, "LET THROUGH WITHOUT A PERSON", "share of designs"),
          (660, "WRONG AMONG THOSE LET THROUGH", "lower is better")]
cols = len(rows)
step = PW / cols


def cx(x0, i):
    return x0 + step * (i + 0.5)


for x0, head, sub in panels:
    out.append(f'<text x="{x0}" y="{T - 36}" class="mono lab" fill="{INK}" style="fill:{INK}">{head}</text>')
    out.append(f'<line x1="{x0}" x2="{x0 + PW}" y1="{B}" y2="{B}" stroke="{INK}" stroke-width="1"/>')
    for i, r in enumerate(rows):
        out.append(f'<text x="{cx(x0, i):.1f}" y="{B + 24}" text-anchor="middle" class="mono tick">{pct(r["alpha"])}</text>')
    out.append(f'<text x="{x0 + PW / 2}" y="{B + 50}" text-anchor="middle" class="sans note">'
               'Promise: at most this share wrong among what passes</text>')

# left: share let through (0..100%)
x0 = 80
yl = lambda v: B - (B - T) * v  # noqa: E731
for v in (0.25, 0.5, 0.75, 1.0):
    out.append(f'<line x1="{x0}" x2="{x0 + PW}" y1="{yl(v):.1f}" y2="{yl(v):.1f}" stroke="{RULE}" stroke-width="1"/>'
               f'<text x="{x0 - 10}" y="{yl(v) + 4:.1f}" text-anchor="end" class="mono tick">{pct(v)}</text>')
bw = 44
for i, r in enumerate(rows):
    p = r["caliper"]["pass_rate"]
    x = cx(x0, i)
    if p <= 0:
        out.append(f'<text x="{x:.1f}" y="{B - 12}" text-anchor="middle" class="sans note">none</text>')
        continue
    h = max((B - T) * p, 3)
    out.append(f'<path d="M{x - bw / 2:.1f} {B} V{B - h + 4:.1f} Q{x - bw / 2:.1f} {B - h:.1f} {x - bw / 2 + 4:.1f} {B - h:.1f} '
               f'H{x + bw / 2 - 4:.1f} Q{x + bw / 2:.1f} {B - h:.1f} {x + bw / 2:.1f} {B - h + 4:.1f} V{B} Z" fill="{GREEN}"/>')
    out.append(f'<text x="{x:.1f}" y="{B - h - 10:.1f}" text-anchor="middle" class="mono val">{pct(p)}</text>')

# right: actual error vs promise (0..22%)
x0 = 660
YMAX = 0.22
yr = lambda v: B - (B - T) * v / YMAX  # noqa: E731
for v in (0.05, 0.10, 0.15, 0.20):
    out.append(f'<line x1="{x0}" x2="{x0 + PW}" y1="{yr(v):.1f}" y2="{yr(v):.1f}" stroke="{RULE}" stroke-width="1"/>'
               f'<text x="{x0 - 10}" y="{yr(v) + 4:.1f}" text-anchor="end" class="mono tick">{pct(v)}</text>')
# no-gate line
out.append(f'<line x1="{x0}" x2="{x0 + PW}" y1="{yr(base):.1f}" y2="{yr(base):.1f}" stroke="{MUTED}" stroke-width="1.5" stroke-dasharray="2 4"/>'
           f'<text x="{x0 + 4}" y="{yr(base) - 8:.1f}" class="sans note">no gate: {pct(base, 1)} wrong</text>')
for i, r in enumerate(rows):
    x = cx(x0, i)
    a = r["alpha"]
    # the promise: a short ink bar at the promised level
    out.append(f'<line x1="{x - 20:.1f}" x2="{x + 20:.1f}" y1="{yr(a):.1f}" y2="{yr(a):.1f}" stroke="{INK}" stroke-width="2.5"/>')
    c = r["caliper"]
    if c["pass_rate"] <= 0:
        out.append(f'<text x="{x:.1f}" y="{B - 44}" text-anchor="middle" class="sans note">none passed</text>')
        continue
    e = c["error"]
    out.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{yr(e["p10"]):.1f}" y2="{yr(e["p90"]):.1f}" stroke="{GREEN}" stroke-width="2"/>')
    out.append(f'<circle cx="{x:.1f}" cy="{yr(c["pooled_error"]):.1f}" r="6" fill="{GREEN}" stroke="{BG}" stroke-width="2"/>')
    out.append(f'<text x="{x + 26:.1f}" y="{yr(c["pooled_error"]) + 5:.1f}" class="mono val">{pct(c["pooled_error"], 1)}</text>')

# legend for the right panel
ly = T - 14
out.append(f'<line x1="{x0}" x2="{x0 + 22}" y1="{ly}" y2="{ly}" stroke="{INK}" stroke-width="2.5"/>'
           f'<text x="{x0 + 30}" y="{ly + 4}" class="sans note">promise</text>'
           f'<circle cx="{x0 + 110}" cy="{ly}" r="6" fill="{GREEN}"/>'
           f'<line x1="{x0 + 110}" x2="{x0 + 110}" y1="{ly - 10}" y2="{ly + 10}" stroke="{GREEN}" stroke-width="2"/>'
           f'<text x="{x0 + 124}" y="{ly + 4}" class="sans note">actual, line = middle 80% of splits</text>')
out.append(f'<text x="80" y="{T - 14}" class="sans note">the rest goes to a person</text>')

out.append(f'<text x="60" y="{H - 28}" class="sans note">One checker run (GPT-6.3 Astra), one scoring rule. '
           'At 1% and 2% there are too few labelled designs to let anything through. Reproduce: caliper bench omninvent</text>')
out.append('</svg>')
open(OUT, "w").write("\n".join(out) + "\n")
print(OUT)
