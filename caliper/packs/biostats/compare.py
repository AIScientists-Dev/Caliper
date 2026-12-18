"""Two-arm efficacy comparison for a binary or a continuous outcome."""
from __future__ import annotations

import math
from typing import List, Optional

import numpy as np
import pandas as pd

from . import style as S
from .review import package, verdict

MIN_ARM_N = 30
MISSING_REVIEW = 0.05


def _wilson(k: int, n: int, z: float = 1.959964):
    if n == 0:
        return float("nan"), float("nan")
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return mid - half, mid + half


def compare_arms(df: pd.DataFrame, arm: str, order: List[str], outcome: Optional[str] = None,
                 kind: str = "binary", time: Optional[str] = None, event: Optional[str] = None,
                 horizon: Optional[float] = None, outcome_label: str = "", out: Optional[str] = None,
                 title: str = "", subtitle: str = "", source: str = "") -> dict:
    """Compare order[1] (treatment) with order[0] (control).

    binary: outcome is 0/1, or derive it from time/event as 'event by `horizon`'; patients
    censored before the horizon are then left out (and counted, because that can bias it).
    continuous: difference in means (Welch) plus a rank test as a check.
    """
    from scipy import stats

    d = df[df[arm].isin(order)].copy()
    reasons, notes = [], []
    excluded_censored = 0
    if kind == "binary" and outcome is None:
        if not (time and event and horizon):
            raise ValueError("binary outcome needs `outcome` or time/event/horizon")
        known = (d[time] >= horizon) | (d[event] == 1)
        excluded_censored = int((~known).sum())
        d = d[known]
        d["_y"] = ((d[event] == 1) & (d[time] < horizon)).astype(int)
        share = excluded_censored / max(len(known), 1)
        if share > MISSING_REVIEW:
            reasons.append(f"{excluded_censored} patients ({share:.0%}) left follow-up before the "
                           f"cut-off and had to be dropped; a yes/no outcome built from survival "
                           f"times can be biased. The survival analysis is the safer read.")
        y = "_y"
    else:
        y = outcome
    n_before = len(d)
    d = d.dropna(subset=[y])
    missing = n_before - len(d)
    if missing / max(n_before, 1) > MISSING_REVIEW:
        reasons.append(f"Outcome missing for {missing} of {n_before} patients ({missing / n_before:.0%}).")
    c, t = d[d[arm] == order[0]][y], d[d[arm] == order[1]][y]
    small = [f"{name} has {len(s)}" for name, s in ((order[0], c), (order[1], t)) if len(s) < MIN_ARM_N]
    if small:
        reasons.append(f"Small arms ({', '.join(small)} patients); estimates are imprecise and "
                       f"large-sample tests may be off.")

    if kind == "binary":
        from statsmodels.stats.proportion import confint_proportions_2indep
        k1, n1, k0, n0 = int(t.sum()), len(t), int(c.sum()), len(c)
        p1, p0 = k1 / n1, k0 / n0
        rd_lo, rd_hi = confint_proportions_2indep(k1, n1, k0, n0, compare="diff", method="newcomb")
        rr_lo, rr_hi = confint_proportions_2indep(k1, n1, k0, n0, compare="ratio", method="log")
        or_lo, or_hi = confint_proportions_2indep(k1, n1, k0, n0, compare="odds-ratio", method="logit")
        table = np.array([[k1, n1 - k1], [k0, n0 - k0]])
        expected = stats.contingency.expected_freq(table)
        if expected.min() < 5:
            test, p = "Fisher's exact test", float(stats.fisher_exact(table)[1])
            notes.append("Some expected cell counts are below 5, so Fisher's exact test was used.")
        else:
            chi2, p, _, _ = stats.chi2_contingency(table, correction=False)
            test, p = "chi-square test", float(p)
        arms = [{"arm": order[0], "events": k0, "n": n0, "rate": p0, "ci": _wilson(k0, n0)},
                {"arm": order[1], "events": k1, "n": n1, "rate": p1, "ci": _wilson(k1, n1)}]
        effect = {"risk_difference": [p1 - p0, float(rd_lo), float(rd_hi)],
                  "risk_ratio": [p1 / p0 if p0 else float("nan"), float(rr_lo), float(rr_hi)],
                  "odds_ratio": [(k1 * (n0 - k0)) / max((n1 - k1) * k0, 1e-12), float(or_lo), float(or_hi)]}
        headline = (f"{outcome_label or 'Event'}: {p1:.1%} with {order[1]} vs {p0:.1%} with "
                    f"{order[0]}, difference {100 * (p1 - p0):+.1f} points "
                    f"({100 * rd_lo:+.1f} to {100 * rd_hi:+.1f}), {test} p = {S.fmt_p(p)}")
    else:
        m1, m0 = float(t.mean()), float(c.mean())
        s1, s0 = float(t.std(ddof=1)), float(c.std(ddof=1))
        n1, n0 = len(t), len(c)
        se = math.sqrt(s1 ** 2 / n1 + s0 ** 2 / n0)
        dfw = se ** 4 / ((s1 ** 2 / n1) ** 2 / (n1 - 1) + (s0 ** 2 / n0) ** 2 / (n0 - 1))
        q = stats.t.ppf(0.975, dfw)
        p = float(stats.ttest_ind(t, c, equal_var=False).pvalue)
        p_rank = float(stats.mannwhitneyu(t, c).pvalue)
        test = "Welch t-test"
        if (p < 0.05) != (p_rank < 0.05):
            reasons.append(f"The t-test (p = {S.fmt_p(p)}) and the rank test (p = {S.fmt_p(p_rank)}) "
                           f"disagree; skew or outliers may drive the result.")
        arms = [{"arm": order[0], "n": n0, "mean": m0, "sd": s0, "median": float(c.median())},
                {"arm": order[1], "n": n1, "mean": m1, "sd": s1, "median": float(t.median())}]
        effect = {"mean_difference": [m1 - m0, m1 - m0 - q * se, m1 - m0 + q * se],
                  "rank_test_p": p_rank}
        headline = (f"{outcome_label or outcome}: mean {m1:.2f} with {order[1]} vs {m0:.2f} with "
                    f"{order[0]}, difference {m1 - m0:+.2f} "
                    f"({m1 - m0 - q * se:+.2f} to {m1 - m0 + q * se:+.2f}), Welch p = {S.fmt_p(p)}")

    v = verdict(reasons, notes)
    result = {"kind": kind, "arms": arms, "effect": effect, "test": test, "p": p}
    facts = {"n": len(d), "n_by_arm": {a["arm"]: a["n"] for a in arms},
             "excluded_censored_before_horizon": excluded_censored, "missing_outcome": missing,
             "test": test}
    figures = []
    if out:
        figures.append(_plot(result, order, v, out, outcome_label or str(outcome), title,
                             subtitle, source, d, y, arm))
    return package("compare_arms", headline, result, facts, v, figures)


def _plot(result, order, v, out, label, title, subtitle, source, d, y, arm) -> str:
    W = 8.4
    fr = S.Frame(W, 2.35, title or f"{label}: {order[1]} vs {order[0]}", subtitle, v, source)
    ax = fr.fig.add_axes(fr.body(2.35, 0.25, 3.3, 1.55))
    colours = [S.CLAY, S.GREEN]
    from matplotlib.transforms import blended_transform_factory
    lab = blended_transform_factory(fr.fig.transFigure, ax.transData)
    if result["kind"] == "binary":
        for i, a in enumerate(result["arms"]):
            lo, hi = a["ci"]
            ax.plot([lo, hi], [i, i], color=colours[i], lw=2.2, solid_capstyle="round")
            ax.plot([a["rate"]], [i], "o", ms=9, color=colours[i], mec=S.CREAM, mew=1)
            ax.text(a["rate"], i + 0.32, f"{a['rate']:.1%}", ha="center", va="bottom", fontsize=9,
                    color=colours[i], fontweight="semibold")
            ax.text(0.35 / W, i, f"{a['arm']}\n{a['events']} of {a['n']}", transform=lab,
                    va="center", fontsize=9, color=colours[i], fontweight="semibold",
                    linespacing=1.3)
        hi_x = max(a["ci"][1] for a in result["arms"])
        ax.set_xlim(0, min(1, hi_x * 1.25 + 0.05))
        ax.xaxis.set_major_formatter(lambda x, _: f"{x:.0%}")
        ax.set_xlabel(f"{label} (95% CI)")
        e = result["effect"]
        lines = [("Risk difference", f"{100 * e['risk_difference'][0]:+.1f} pts",
                  f"{100 * e['risk_difference'][1]:+.1f} to {100 * e['risk_difference'][2]:+.1f}"),
                 ("Risk ratio", f"{e['risk_ratio'][0]:.2f}",
                  f"{e['risk_ratio'][1]:.2f} to {e['risk_ratio'][2]:.2f}"),
                 ("Odds ratio", f"{e['odds_ratio'][0]:.2f}",
                  f"{e['odds_ratio'][1]:.2f} to {e['odds_ratio'][2]:.2f}")]
    else:
        groups = [d[d[arm] == g][y].values for g in order]
        bp = ax.boxplot(groups, positions=[0, 1], vert=False, widths=0.45, patch_artist=True,
                        showfliers=False, medianprops=dict(color=S.INK, lw=1.4),
                        whiskerprops=dict(color=S.MUTED, lw=0.9), capprops=dict(color=S.MUTED, lw=0.9))
        for patch, c in zip(bp["boxes"], colours):
            patch.set(facecolor=c, alpha=0.25, edgecolor=c)
        rng = np.random.default_rng(0)
        for i, g in enumerate(groups):
            ax.plot(g, i + rng.uniform(-0.15, 0.15, len(g)), "o", ms=2.5, color=colours[i], alpha=0.5)
        for i, a in enumerate(result["arms"]):
            ax.text(0.35 / W, i, f"{a['arm']}\nn = {a['n']}", transform=lab, va="center",
                    fontsize=9, color=colours[i], fontweight="semibold", linespacing=1.3)
        ax.set_xlabel(label)
        e = result["effect"]
        lines = [("Mean difference", f"{e['mean_difference'][0]:+.2f}",
                  f"{e['mean_difference'][1]:+.2f} to {e['mean_difference'][2]:+.2f}"),
                 ("Rank test p", S.fmt_p(e["rank_test_p"]), "")]
    ax.set_ylim(-0.6, 1.75)
    ax.set_yticks([])
    ax.spines["left"].set_visible(False)
    ax.grid(axis="x", color=S.RULE, lw=0.6)
    ax.set_axisbelow(True)
    # Effect summary on the right.
    x = (2.35 + 3.3 + 0.45) / W
    top = fr.body(0, 0.25, 1, 0.01)[1]
    fr.fig.text(x, top, "Effect (95% CI)", fontsize=8.6, color=S.MUTED, fontweight="semibold",
                va="top")
    yy = top - 0.30 / fr.h
    for name, est, ci in lines:
        fr.fig.text(x, yy, name, fontsize=8.8, va="top", color=S.MUTED)
        fr.fig.text(x, yy - 0.18 / fr.h, f"{est}   {ci}".rstrip(), fontsize=9.4, va="top",
                    fontweight="semibold")
        yy -= 0.44 / fr.h
    fr.fig.text(x, yy, f"{result['test']}: p = {S.fmt_p(result['p'])}", fontsize=8.8, va="top")
    return fr.save(out)
