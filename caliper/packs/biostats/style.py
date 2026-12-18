"""House style for biostats figures: cream page, near-black ink, one green accent.

Every figure has the same frame: a title block on top with a Caliper verdict pill at the
right ("OK to use" or "Statistician should review"), the plot in the middle, and a footer
with the reasons behind the verdict and the data source.
"""
from __future__ import annotations

import os
import textwrap

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402

CREAM = "#ece9e0"
PAPER = "#f6f4ee"      # slightly lighter panel for tables
INK = "#1c1a15"
GREEN = "#2f8f57"
CLAY = "#b0714f"       # muted second colour (control arm, warnings)
MUTED = "#6f6a5e"      # secondary text
RULE = "#cfcabc"       # hairlines, grid
AMBER = "#9a5b13"      # "should review" pill text
AMBER_BG = "#f3e2c4"
GREEN_BG = "#d7eadc"
SERIES = [CLAY, GREEN, "#5b7a99", "#7d6b91", INK]   # control first, then treatment

_FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
_ready = False


def setup() -> None:
    """Register Caliper Sans (IBM Plex Sans instances, shipped with the pack) and set matplotlib defaults once."""
    global _ready
    if _ready:
        return
    import logging
    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    for f in ("CaliperSans-Regular.ttf", "CaliperSans-SemiBold.ttf"):
        p = os.path.join(_FONT_DIR, f)
        if os.path.exists(p):
            font_manager.fontManager.addfont(p)
    plt.rcParams.update({
        # DejaVu Sans fills in glyphs Plex lacks (arrows, >=), per character.
        "font.family": ["IBM Plex Sans", "Caliper Sans", "Helvetica Neue", "DejaVu Sans"],
        "font.size": 10,
        "text.color": INK, "axes.labelcolor": INK, "axes.edgecolor": INK,
        "xtick.color": INK, "ytick.color": INK,
        "axes.facecolor": CREAM, "figure.facecolor": CREAM, "savefig.facecolor": CREAM,
        "axes.spines.top": False, "axes.spines.right": False,
        "axes.linewidth": 0.8, "xtick.major.width": 0.8, "ytick.major.width": 0.8,
        "xtick.direction": "out", "ytick.direction": "out",
        "axes.titleweight": "semibold", "legend.frameon": False,
        "savefig.dpi": 200, "figure.dpi": 100,
    })
    _ready = True


def _wrap(text: str, width_in: float, size: float) -> list:
    chars = max(20, int(width_in * 72 / (size * 0.52)))
    return textwrap.wrap(text, chars) or [""]


class Frame:
    """A figure with header (title, subtitle, verdict pill) and footer (reasons, source).

    body(x0, y0, w, h) takes inches measured from the body's top-left corner (y down) and
    returns a figure-fraction rect, so panels can be placed exactly without overlaps.
    """

    HEAD = 0.95   # inches for title + subtitle

    def __init__(self, width: float, body_h: float, title: str, subtitle: str,
                 verdict: dict, source: str = ""):
        setup()
        self.w = width
        self.body_h = body_h
        self.pad = 0.35
        reasons = verdict.get("reasons", []) if verdict.get("status") == "review" else []
        notes = verdict.get("notes", [])
        self.foot_lines = []
        for r in reasons:
            for i, line in enumerate(_wrap(r, width - 2 * self.pad - 0.2, 8.6)):
                self.foot_lines.append(("•  " if i == 0 else "    ") + line)
        for n in notes:
            for i, line in enumerate(_wrap(n, width - 2 * self.pad - 0.2, 8.6)):
                self.foot_lines.append(("–  " if i == 0 else "    ") + line)
        src_lines = _wrap(source, width - 2 * self.pad, 7.6) if source else []
        self.foot_h = 0.30 + 0.175 * len(self.foot_lines) + 0.15 * len(src_lines) + \
            (0.26 if self.foot_lines else 0)
        self.h = self.HEAD + body_h + self.foot_h
        self.fig = plt.figure(figsize=(width, self.h))
        fig, H = self.fig, self.h

        # Title block. Keep the title clear of the pill on the right.
        pill_w = 2.55 if verdict.get("status") == "review" else 1.35
        t_lines = _wrap(title, width - 2 * self.pad - pill_w - 0.2, 13.5)[:2]
        fig.text(self.pad / width, 1 - 0.30 / H, "\n".join(t_lines), fontsize=13.5,
                 fontweight="semibold", va="top", ha="left", linespacing=1.15)
        if subtitle:
            fig.text(self.pad / width, 1 - (0.36 + 0.24 * len(t_lines)) / H, subtitle,
                     fontsize=9, color=MUTED, va="top", ha="left")
        self._pill(verdict)

        # Footer: what Caliper checked, then the source.
        y = self.foot_h - 0.22
        if self.foot_lines:
            fig.add_artist(plt.Line2D([self.pad / width, 1 - self.pad / width],
                                      [(y + 0.08) / H] * 2, color=RULE, lw=0.8))
            head = ("Why a statistician should look" if reasons else "Caliper notes")
            fig.text(self.pad / width, y / H, head, fontsize=8.6, fontweight="semibold",
                     va="top", color=AMBER if reasons else MUTED)
            y -= 0.20
            for line in self.foot_lines:
                fig.text(self.pad / width, y / H, line, fontsize=8.6, va="top", color=INK)
                y -= 0.175
            y -= 0.06
        for line in src_lines:
            fig.text(self.pad / width, y / H, line, fontsize=7.6, va="top", color=MUTED)
            y -= 0.15

    def _pill(self, verdict: dict) -> None:
        review = verdict.get("status") == "review"
        label = "Statistician should review" if review else "OK to use"
        self.fig.text(1 - self.pad / self.w, 1 - 0.36 / self.h, f"CALIPER  ·  {label}",
                      fontsize=8.8, fontweight="semibold", ha="right", va="center",
                      color=AMBER if review else GREEN,
                      bbox=dict(boxstyle="round,pad=0.45,rounding_size=0.8",
                                fc=AMBER_BG if review else GREEN_BG,
                                ec=AMBER if review else GREEN, lw=0.8))

    def body(self, x0: float, y0: float, w: float, h: float):
        """Rect [left, bottom, width, height] in figure fractions from body-relative inches."""
        left = x0 / self.w
        top = self.h - self.HEAD - y0
        return [left, (top - h) / self.h, w / self.w, h / self.h]

    def save(self, path: str) -> str:
        path = os.path.abspath(path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.fig.savefig(path, dpi=200)
        plt.close(self.fig)
        return path


def fmt_p(p) -> str:
    if p is None or p != p:
        return "n/a"
    if p < 0.001:
        return "< 0.001"
    return f"{p:.3f}" if p < 0.1 else f"{p:.2f}"


def fmt_ci(est, lo, hi, d=2) -> str:
    return f"{est:.{d}f} ({lo:.{d}f}–{hi:.{d}f})"
