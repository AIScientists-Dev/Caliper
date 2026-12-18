"""Forest plot shared by the Cox model and the subgroup analysis.

Layout, left to right: label column, a middle text column (counts or a check), the
interval plot, the estimate text, and the p column. Column widths follow the text so
long labels never run into the next column.
"""
from __future__ import annotations

import math
from typing import List, Optional

from matplotlib.patches import Polygon

from . import style as S

ROW_H = 0.27      # inches per row
CHAR_W = 0.071    # rough width of one 9 pt Plex Sans character, inches
PLOT_W = 3.6
EST_W, P_W = 1.75, 0.85


def _cols(rows: List[dict], col_titles: tuple) -> dict:
    lab = max([len(r.get("label", "")) + (3 if r.get("kind") == "row" and r.get("indent", True)
                                          else 0) for r in rows] + [len(col_titles[0])])
    mid = max([len(r.get("mid", "") or "") for r in rows] + [len(col_titles[1])])
    x_lab = 0.35
    x_mid = x_lab + lab * CHAR_W + 0.3
    x_plot = x_mid + mid * CHAR_W * 0.97 + 0.3
    x_est = x_plot + PLOT_W + 0.3
    x_p = x_est + EST_W + P_W - 0.1
    return {"x_lab": x_lab, "x_mid": x_mid, "x_plot": x_plot, "x_est": x_est, "x_p": x_p,
            "width": x_p + 0.4}


def forest_width(rows: List[dict], col_titles: tuple) -> float:
    return max(8.4, _cols(rows, col_titles)["width"])


def forest_height(rows: List[dict], favours: bool = False) -> float:
    return 0.1 + ROW_H * (len(rows) + 1.2) + 0.6 + (0.3 if favours else 0)


def draw_forest(frame: "S.Frame", rows: List[dict], col_titles: tuple,
                xlabel: str, favours: Optional[tuple] = None,
                overall_line: Optional[float] = None) -> None:
    """rows: dicts with kind in {'header','row','overall'}, label, mid, est, lo, hi, right, p.

    Optional flags: mid_flag / p_flag colour that cell amber; weight sizes the square.
    col_titles = (label column, middle column, estimate column, p column).
    """
    c = _cols(rows, col_titles)
    c["x_p"] += frame.w - c["width"] if frame.w > c["width"] else 0
    n = len(rows)
    table_h = ROW_H * (n + 1.2)
    ylim = (n + 0.6, -0.6)            # header at y=0, rows at 1..n

    tab = frame.fig.add_axes(frame.body(0, 0.1, frame.w, table_h))
    tab.set_xlim(0, frame.w)
    tab.set_ylim(*ylim)
    tab.axis("off")
    ax = frame.fig.add_axes(frame.body(c["x_plot"], 0.1, PLOT_W, table_h))
    ax.set_ylim(*ylim)
    ax.patch.set_alpha(0)

    head = dict(fontsize=8.6, color=S.MUTED, fontweight="semibold", va="center")
    tab.text(c["x_lab"], 0, col_titles[0], **head)
    tab.text(c["x_mid"], 0, col_titles[1], **head)
    tab.text(c["x_est"], 0, col_titles[2], **head)
    tab.text(c["x_p"], 0, col_titles[3], ha="right", **head)
    tab.plot([c["x_lab"], c["x_p"]], [0.5, 0.5], color=S.RULE, lw=0.8)

    ests = [r for r in rows if r.get("est") is not None and r.get("lo") is not None]
    lo = max(min([r["lo"] for r in ests] + [0.5]), 0.05)
    hi = min(max([r["hi"] for r in ests] + [2.0]), 20)
    xlo, xhi = lo / 1.15, hi * 1.15
    ax.set_xscale("log")
    ax.set_xlim(xlo, xhi)
    wmax = max([r.get("weight", 1) or 1 for r in ests] + [1])

    for i, r in enumerate(rows, start=1):
        kind = r.get("kind", "row")
        weight = "semibold" if kind in ("header", "overall") else "normal"
        indent = 0.2 if kind == "row" and r.get("indent", True) else 0
        tab.text(c["x_lab"] + indent, i, r.get("label", ""), fontsize=9, fontweight=weight,
                 va="center")
        if r.get("mid"):
            tab.text(c["x_mid"], i, r["mid"], fontsize=8.8, va="center",
                     color=S.AMBER if r.get("mid_flag") else S.INK,
                     fontweight="semibold" if r.get("mid_flag") else weight)
        if r.get("right"):
            tab.text(c["x_est"], i, r["right"], fontsize=8.8, va="center", fontweight=weight)
        if r.get("p"):
            tab.text(c["x_p"], i, r["p"], fontsize=8.8, va="center", ha="right",
                     color=S.AMBER if r.get("p_flag") else S.INK,
                     fontweight="semibold" if r.get("p_flag") else weight)
        if r.get("est") is None or r.get("lo") is None:
            continue
        e, l, h = r["est"], max(r["lo"], xlo), min(r["hi"], xhi)
        if kind == "overall":
            d = 0.3
            ax.add_patch(Polygon([[r["lo"], i], [e, i - d], [r["hi"], i], [e, i + d]],
                                 closed=True, fc=S.INK, ec=S.INK, zorder=3))
            continue
        ax.plot([l, h], [i, i], color=S.GREEN, lw=1.3, solid_capstyle="butt", zorder=3)
        for clipped, at, toward in ((r["lo"] < xlo, l, l * 1.3), (r["hi"] > xhi, h, h / 1.3)):
            if clipped:
                ax.annotate("", xy=(at, i), xytext=(toward, i), zorder=3,
                            arrowprops=dict(arrowstyle="->", color=S.GREEN, lw=1.1))
        size = 4 + 7 * math.sqrt((r.get("weight", 1) or 1) / wmax)
        ax.plot([e], [i], marker="s", ms=size, color=S.GREEN, mec=S.CREAM, mew=0.6, zorder=4)

    ax.plot([1, 1], [0.6, n + 0.6], color=S.INK, lw=0.9, zorder=2)
    if overall_line:
        ax.plot([overall_line] * 2, [0.6, n + 0.6], color=S.MUTED, lw=0.8, ls=(0, (3, 3)),
                zorder=2)
    for side in ("left", "right", "top"):
        ax.spines[side].set_visible(False)
    ax.tick_params(axis="y", left=False, labelleft=False)
    ticks = [t for t in (0.1, 0.2, 0.25, 0.5, 1, 2, 4, 5, 10, 20) if xlo <= t <= xhi]
    if len(ticks) > 6:
        ticks = [t for t in ticks if t not in (0.25, 4, 20)]
    ax.set_xticks(ticks)
    ax.set_xticklabels([f"{t:g}" for t in ticks], fontsize=8.5)
    ax.minorticks_off()
    ax.set_xlabel(xlabel, fontsize=8.8, labelpad=3)
    if favours:
        # Under the axis label: which side of 1 favours which arm.
        y = n + 0.6 + 0.72 / ROW_H
        ax.text(0.96, y, f"← Favours {favours[0]}", ha="right", va="center",
                fontsize=8.3, color=S.GREEN, clip_on=False)
        ax.text(1.04, y, f"Favours {favours[1]} →", ha="left", va="center",
                fontsize=8.3, color=S.CLAY, clip_on=False)
