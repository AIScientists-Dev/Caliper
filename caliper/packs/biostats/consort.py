"""CONSORT-style participant flow diagram drawn from counts, with consistency checks.

counts = {
  "assessed": 800,                                   # optional
  "excluded": {"Did not meet criteria": 60, ...},    # optional, reasons -> n
  "randomised": 720,                                 # optional; defaults to sum of arms
  "start_label": "Randomised",                       # optional; e.g. "In data file"
  "arms": [{"name": "Drug", "allocated": 360,
            "allocation_lines": {"Received allocated treatment": 355},
            "followup_lines": {"Lost to follow-up": 6, "Discontinued treatment": 12},
            "analysed": 354, "analysis_lines": {"Excluded from analysis": 6}}, ...],
}
Lines whose label contains "lost" count as loss to follow-up for the checks.
"""
from __future__ import annotations

import textwrap
from typing import Dict, List, Optional

from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

from . import style as S
from .review import package, verdict

LOSS_REVIEW = 0.20        # more than this lost in an arm
LOSS_GAP_REVIEW = 0.10    # arms differ in loss by more than this
NOT_ANALYSED_REVIEW = 0.05

LINE_H = 0.19
PAD = 0.13


def _lost(arm: dict) -> int:
    return sum(v for k, v in (arm.get("followup_lines") or {}).items() if "lost" in k.lower())


def check_counts(counts: dict) -> dict:
    arms = counts["arms"]
    reasons, notes = [], []
    total = sum(a["allocated"] for a in arms)
    rand = counts.get("randomised", total)
    if rand != total:
        reasons.append(f"The counts do not add up: {rand} randomised but {total} allocated to arms.")
    if counts.get("assessed") is not None and counts.get("excluded"):
        excl = sum(counts["excluded"].values())
        if counts["assessed"] - excl != rand:
            reasons.append(f"The counts do not add up: {counts['assessed']} assessed minus {excl} "
                           f"excluded is {counts['assessed'] - excl}, not {rand} randomised.")
    shares = []
    for a in arms:
        lost = _lost(a)
        share = lost / max(a["allocated"], 1)
        shares.append(share)
        if share > LOSS_REVIEW:
            reasons.append(f"{a['name']}: {lost} of {a['allocated']} ({share:.0%}) were lost to "
                           f"follow-up; results may not represent the arm.")
        if a.get("analysed") is not None:
            if a["analysed"] > a["allocated"]:
                reasons.append(f"{a['name']}: more analysed ({a['analysed']}) than allocated "
                               f"({a['allocated']}).")
            gap = a["allocated"] - a["analysed"]
            if gap / max(a["allocated"], 1) > NOT_ANALYSED_REVIEW:
                reasons.append(f"{a['name']}: {gap} of {a['allocated']} allocated were not analysed; "
                               f"the analysis is not intention-to-treat.")
            elif gap > 0:
                notes.append(f"{a['name']}: {gap} allocated patients not analysed.")
    if len(shares) > 1 and max(shares) - min(shares) > LOSS_GAP_REVIEW:
        reasons.append(f"Loss to follow-up differs between arms ({min(shares):.0%} vs "
                       f"{max(shares):.0%}); that can bias the comparison.")
    return verdict(reasons, notes)


def consort(counts: dict, out: Optional[str] = None, title: str = "Participant flow",
            subtitle: str = "", source: str = "") -> dict:
    v = check_counts(counts)
    arms = counts["arms"]
    rand = counts.get("randomised", sum(a["allocated"] for a in arms))
    facts = {"randomised": rand, "allocated": {a["name"]: a["allocated"] for a in arms},
             "analysed": {a["name"]: a.get("analysed") for a in arms},
             "lost": {a["name"]: _lost(a) for a in arms}}
    headline = (f"{rand} randomised: " + ", ".join(
        f"{a['name']} {a['allocated']} allocated, {a.get('analysed', '?')} analysed" for a in arms))
    figures = [_draw(counts, v, out, title, subtitle, source)] if out else []
    return package("consort", headline, {"counts": counts}, facts, v, figures)


def _lines(head: str, items: Dict[str, int], width_in: float) -> List[tuple]:
    chars = max(18, int(width_in / 0.062))
    out = [(l, True) for l in textwrap.wrap(head, chars)]
    for k, n in (items or {}).items():
        for i, l in enumerate(textwrap.wrap(f"{k} (n\u00a0=\u00a0{n})", chars - 2)):
            out.append((("" if i == 0 else "  ") + l, False))
    return out


def _draw(counts, v, out, title, subtitle, source) -> str:
    arms = counts["arms"]
    k = len(arms)
    W = 9.2
    x0, x1 = 1.75, W - 0.35          # boxes live right of the stage tags
    gap = 0.45
    aw = (x1 - x0 - gap * (k - 1)) / k
    centres = [x0 + aw / 2 + i * (aw + gap) for i in range(k)]
    mid = (x0 + x1) / 2
    rand = counts.get("randomised", sum(a["allocated"] for a in arms))
    start = counts.get("start_label", "Randomised")

    # Build rows of boxes: (stage tag, [(cx, width, lines)]).
    rows = []          # (stage tag, [(cx, width, lines)], is_side_row)
    mc = mid - 1.25 if counts.get("excluded") else mid
    if counts.get("assessed") is not None:
        rows.append(("Enrolment", [(mc, 2.9, _lines(
            f"Assessed for eligibility (n = {counts['assessed']})", {}, 2.9))], False))
        if counts.get("excluded"):
            ex = counts["excluded"]
            rows.append((None, [(x1 - 1.45, 2.9, _lines(f"Excluded (n = {sum(ex.values())})",
                                                        ex, 2.9))], True))
        rows.append((None, [(mc, 2.9, _lines(f"{start} (n = {rand})", {}, 2.9))], False))
    else:
        rows.append(("Enrolment", [(mid, 3.2, _lines(f"{start} (n = {rand})", {}, 3.2))], False))
    rows.append(("Allocation", [(c, aw, _lines(f"Allocated to {a['name']} (n = {a['allocated']})",
                                               a.get("allocation_lines"), aw))
                                for c, a in zip(centres, arms)], False))
    if any(a.get("followup_lines") for a in arms):
        rows.append(("Follow-up", [(c, aw, _lines("Follow-up", a.get("followup_lines"), aw))
                                   for c, a in zip(centres, arms)], False))
    rows.append(("Analysis", [(c, aw, _lines(f"Analysed (n = {a.get('analysed', '?')})",
                                             a.get("analysis_lines"), aw))
                              for c, a in zip(centres, arms)], False))

    heights = [max(len(b[2]) for b in boxes) * LINE_H + 2 * PAD for _, boxes, _ in rows]
    vgap = 0.42
    body_h = sum(heights) + vgap * (len(rows) - 1) + 0.2
    fr = S.Frame(W, body_h, title, subtitle, v, source)
    ax = fr.fig.add_axes(fr.body(0, 0.1, W, body_h - 0.1))
    ax.set_xlim(0, W)
    ax.set_ylim(body_h - 0.1, 0)
    ax.axis("off")

    y = 0.0
    placed = []   # per row: (is_side, [(cx, top, bottom, w)])
    for (tag, boxes, side), h in zip(rows, heights):
        row = []
        for cx, w, lines in boxes:
            bh = len(lines) * LINE_H + 2 * PAD
            ax.add_patch(FancyBboxPatch((cx - w / 2, y), w, bh,
                                        boxstyle="round,pad=0,rounding_size=0.06",
                                        fc=S.PAPER, ec=S.INK, lw=0.9))
            for i, (txt, bold) in enumerate(lines):
                ax.text(cx - w / 2 + 0.14, y + PAD + (i + 0.5) * LINE_H, txt, fontsize=8.8,
                        va="center", fontweight="semibold" if bold else "normal")
            row.append((cx, y, y + bh, w))
        if tag:
            ax.text(0.35, y + h / 2, tag.upper(), fontsize=7.8, fontweight="semibold",
                    color=S.GREEN, va="center", ha="left",
                    bbox=dict(boxstyle="round,pad=0.35,rounding_size=0.5", fc=S.GREEN_BG,
                              ec=S.GREEN, lw=0.7))
        placed.append((side, row))
        y += h + vgap

    def arrow(xa, ya, xb, yb):
        ax.add_patch(FancyArrowPatch((xa, ya), (xb, yb), arrowstyle="-|>", mutation_scale=9,
                                     color=S.INK, lw=0.9, shrinkA=0, shrinkB=0))

    main_rows = [r for side, r in placed if not side]
    for side, r in placed:
        if side:   # branch off the main line into the "Excluded" box
            b = r[0]
            arrow(mc, (b[1] + b[2]) / 2, b[0] - b[3] / 2, (b[1] + b[2]) / 2)
    for upper, lower in zip(main_rows, main_rows[1:]):
        main = upper[0]
        if len(upper) == 1 and len(lower) > 1:            # split into arms
            ym = main[2] + vgap / 2
            ax.plot([main[0], main[0]], [main[2], ym], color=S.INK, lw=0.9)
            ax.plot([lower[0][0], lower[-1][0]], [ym, ym], color=S.INK, lw=0.9)
            for b in lower:
                arrow(b[0], ym, b[0], b[1])
        else:
            for a_, b in zip(upper, lower):
                arrow(a_[0], a_[2], b[0], b[1])
    return fr.save(out)
