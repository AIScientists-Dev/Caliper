"""Survival analysis: Kaplan-Meier with a number-at-risk table, log-rank, Cox model."""
from __future__ import annotations

import os
import warnings
from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from . import style as S
from .forest import draw_forest, forest_height, forest_width
from .review import package, verdict

MIN_EVENTS_GROUP = 10     # fewer events per group -> curves and medians are fragile
MIN_EPV = 10              # events per model parameter in a Cox model
MISSING_REVIEW = 0.05     # share of rows dropped for missing values that needs a look
PH_ALPHA = 0.05


def _nice_ticks(tmax: float) -> np.ndarray:
    for step in (0.25, 0.5, 1, 2, 3, 6, 12, 24, 30, 60, 90, 180, 365, 500, 1000):
        if tmax / step <= 8:
            break
    return np.arange(0, tmax + 1e-9, step)


def _at_risk(t: np.ndarray, at: Sequence[float]) -> List[int]:
    return [int((t >= a).sum()) for a in at]


def _median_ci(kmf):
    from lifelines.utils import median_survival_times
    med = float(kmf.median_survival_time_)
    try:
        ci = median_survival_times(kmf.confidence_interval_)
        lo, hi = float(ci.iloc[0, 0]), float(ci.iloc[0, 1])
    except Exception:  # noqa: BLE001
        lo, hi = float("nan"), float("nan")
    return med, lo, hi


def km(df: pd.DataFrame, time: str, event: str, group: Optional[str] = None,
       order: Optional[List[str]] = None, out: Optional[str] = None,
       time_scale: float = 1.0, time_label: str = "Time", landmarks: Sequence[float] = (),
       title: str = "", subtitle: str = "", source: str = "", endpoint: str = "Survival",
       time_unit: str = "") -> dict:
    """Kaplan-Meier curves per group, log-rank test, and (two groups) the Cox hazard ratio.

    time_scale converts the time column to display units (e.g. 1/365.25 for years);
    landmarks are in display units. Returns the standard biostats result dict.
    """
    from lifelines import CoxPHFitter, KaplanMeierFitter
    from lifelines.statistics import multivariate_logrank_test

    d = df[[time, event] + ([group] if group else [])].dropna()
    dropped = len(df) - len(d)
    t = d[time].astype(float) * time_scale
    e = d[event].astype(int)
    groups = order or (sorted(d[group].unique().tolist()) if group else ["All"])
    gser = d[group] if group else pd.Series("All", index=d.index)

    per, fits = [], {}
    for g in groups:
        m = gser == g
        kmf = KaplanMeierFitter().fit(t[m], e[m], label=str(g))
        fits[g] = kmf
        med, lo, hi = _median_ci(kmf)
        land = {}
        for L in landmarks:
            s = float(kmf.survival_function_at_times(L).iloc[0])
            ci = kmf.confidence_interval_
            row = ci[ci.index <= L].iloc[-1] if (ci.index <= L).any() else ci.iloc[0]
            land[f"{L:g}"] = {"survival": s, "lo": float(row.iloc[0]), "hi": float(row.iloc[1])}
        per.append({"group": g, "n": int(m.sum()), "events": int(e[m].sum()),
                    "censored": int((1 - e[m]).sum()), "median": med, "median_lo": lo,
                    "median_hi": hi, "landmarks": land})

    # Median follow-up by reverse Kaplan-Meier (censoring treated as the event).
    rkm = KaplanMeierFitter().fit(t, 1 - e)
    median_fu = float(rkm.median_survival_time_)

    result: Dict = {"groups": per, "median_follow_up": median_fu}
    if group and len(groups) > 1:
        lr = multivariate_logrank_test(t, gser, e)
        result["logrank"] = {"chi2": float(lr.test_statistic), "df": len(groups) - 1,
                             "p": float(lr.p_value)}
    if group and len(groups) == 2:
        x = pd.DataFrame({"t": t, "e": e, "g": (gser == groups[1]).astype(int)})
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            c = CoxPHFitter().fit(x, "t", "e")
        s = c.summary.loc["g"]
        result["hazard_ratio"] = {"vs": f"{groups[1]} vs {groups[0]}",
                                  "hr": float(s["exp(coef)"]),
                                  "lo": float(s["exp(coef) lower 95%"]),
                                  "hi": float(s["exp(coef) upper 95%"]), "p": float(s["p"])}

    # Checks a statistician would make before quoting these curves.
    reasons, notes = [], []
    few = [p for p in per if p["events"] < MIN_EVENTS_GROUP]
    if few:
        reasons.append("Too few events to trust the curves: " + ", ".join(
            f"{p['group']} has {p['events']}" for p in few) + f" (want at least {MIN_EVENTS_GROUP}).")
    if dropped / max(len(df), 1) > MISSING_REVIEW:
        reasons.append(f"{dropped} of {len(df)} rows had no time, event or group and were left out.")
    if "hazard_ratio" in result:
        from lifelines.statistics import proportional_hazard_test
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            ph = proportional_hazard_test(c, x, time_transform="rank")
        php = float(ph.summary["p"].iloc[0])
        result["hazard_ratio"]["ph_test_p"] = php
        if php < PH_ALPHA:
            reasons.append(f"The gap between arms changes over time (proportional-hazards test "
                           f"p = {S.fmt_p(php)}), so one hazard ratio misdescribes it.")
    for p in per:
        if p["median"] == float("inf") or p["median"] != p["median"]:
            notes.append(f"Median not reached in {p['group']}: fewer than half had the event.")
    tail = _at_risk(t, [t.max() * 0.8])[0]
    if tail < 10:
        notes.append("Fewer than 10 people remain at risk in the last fifth of follow-up; "
                     "the right end of the curves is uncertain.")
    v = verdict(reasons, notes)

    facts = {"n": len(d), "events": int(e.sum()), "dropped_missing": dropped,
             "events_by_group": {p["group"]: p["events"] for p in per},
             "median_follow_up": median_fu, "time_unit": time_label}

    hd = []
    if "hazard_ratio" in result:
        h = result["hazard_ratio"]
        hd.append(f"{groups[1]} vs {groups[0]}: hazard ratio {S.fmt_ci(h['hr'], h['lo'], h['hi'])}")
    if "logrank" in result:
        hd.append(f"log-rank p = {S.fmt_p(result['logrank']['p'])}")
    headline = "; ".join(hd) or f"{per[0]['events']} events among {per[0]['n']}"

    figures = []
    if out:
        figures.append(_plot_km(fits, per, t, gser, groups, result, v, out, time_label,
                                title or f"{endpoint} by {group or 'cohort'}", subtitle, source,
                                endpoint, time_unit))
    return package("km", headline, result, facts, v, figures)


def _plot_km(fits, per, t, gser, groups, result, v, out, time_label, title, subtitle,
             source, endpoint, time_unit="") -> str:
    W = 8.4
    km_h, row = 3.9, 0.27
    risk_h = 0.42 + row * len(groups)
    fr = S.Frame(W, km_h + 0.62 + risk_h, title, subtitle, v, source)
    x0, pw = 2.05, W - 2.05 - 0.45
    ax = fr.fig.add_axes(fr.body(x0, 0.15, pw, km_h))
    ticks = _nice_ticks(float(t.max()))
    colours = {g: (S.SERIES[i] if len(groups) > 1 else S.GREEN) for i, g in enumerate(groups)}

    for g in groups:
        kmf, c = fits[g], colours[g]
        sf = kmf.survival_function_
        ci = kmf.confidence_interval_
        ax.fill_between(ci.index, ci.iloc[:, 0], ci.iloc[:, 1], step="post", color=c,
                        alpha=0.13, lw=0)
        ax.step(sf.index, sf.iloc[:, 0], where="post", color=c, lw=2.0)
        cens = kmf.event_table[kmf.event_table["censored"] > 0].index
        cens = cens[cens > 0]
        ax.plot(cens, kmf.survival_function_at_times(cens).values, ls="none", marker="|",
                ms=5, mew=0.9, color=c, alpha=0.75)
    ax.set_xlim(0, ticks[-1] if ticks[-1] >= t.max() else t.max())
    ax.set_ylim(0, 1.02)
    ax.set_xticks(ticks)
    ax.set_yticks([0, .25, .5, .75, 1])
    ax.set_yticklabels(["0%", "25%", "50%", "75%", "100%"])
    ax.grid(axis="y", color=S.RULE, lw=0.6)
    ax.set_axisbelow(True)
    ax.set_ylabel(f"{endpoint} probability")
    ax.set_xlabel(time_label)

    # Legend-as-labels with n, and the test results, inside the empty upper-right corner.
    lines = []
    for p in per:
        med = p["median"]
        mtxt = "not reached" if med != med or med == float("inf") else f"{med:.1f} {time_unit}".rstrip()
        lines.append((colours[p["group"]], f"{p['group']}  ", f"n = {p['n']}, {p['events']} events, median {mtxt}"))
    y = 0.97
    for c, name, rest in lines:
        ax.text(0.985, y, name + rest, transform=ax.transAxes, ha="right", va="top",
                fontsize=8.8, color=c, fontweight="semibold")
        y -= 0.075
    stats = []
    if "hazard_ratio" in result:
        h = result["hazard_ratio"]
        stats.append(f"HR {S.fmt_ci(h['hr'], h['lo'], h['hi'])}")
    if "logrank" in result:
        stats.append(f"log-rank p {('= ' + S.fmt_p(result['logrank']['p'])).replace('= <', '<')}")
    if stats:
        ax.text(0.985, y - 0.01, "   ·   ".join(stats), transform=ax.transAxes, ha="right",
                va="top", fontsize=8.8, color=S.INK)

    # Number-at-risk table, aligned to the same x axis.
    rt = fr.fig.add_axes(fr.body(x0, 0.15 + km_h + 0.62, pw, risk_h - 0.1))
    rt.set_xlim(ax.get_xlim())
    rt.set_ylim(len(groups) - 0.5, -1.2)
    rt.axis("off")
    from matplotlib.transforms import blended_transform_factory
    lab = blended_transform_factory(fr.fig.transFigure, rt.transData)
    rt.text(0.35 / W, -0.95, "Number at risk", transform=lab, fontsize=8.6,
            fontweight="semibold", color=S.MUTED, va="center")
    for i, g in enumerate(groups):
        m = gser == g
        rt.text(0.35 / W, i, str(g), transform=lab, fontsize=8.8, color=colours[g],
                fontweight="semibold", va="center")
        for tk, n in zip(ticks, _at_risk(t[m].values, ticks)):
            rt.text(tk, i, str(n), ha="center", va="center", fontsize=8.8)
    return fr.save(out)


def cox(df: pd.DataFrame, time: str, event: str, covariates: List[str],
        ref: Optional[Dict[str, str]] = None, per: Optional[Dict[str, float]] = None,
        labels: Optional[Dict[str, str]] = None, out: Optional[str] = None,
        title: str = "", subtitle: str = "", source: str = "") -> dict:
    """Cox proportional-hazards model with hazard ratios, 95% CIs, and the checks.

    Text columns are dummy-coded against `ref[col]` (default: first level alphabetically).
    per[col] rescales a numeric column so its HR is per that many units (e.g. age: 10).
    """
    from lifelines import CoxPHFitter
    from lifelines.statistics import proportional_hazard_test

    ref, per, labels = ref or {}, per or {}, labels or {}
    d0 = df[[time, event] + covariates]
    d = d0.dropna()
    dropped = len(d0) - len(d)
    X = pd.DataFrame({"_t": d[time].astype(float), "_e": d[event].astype(int)}, index=d.index)
    names = {}
    for col in covariates:
        if d[col].dtype == object or str(d[col].dtype) == "category":
            levels = sorted(d[col].unique().tolist())
            base = ref.get(col, levels[0])
            for lv in levels:
                if lv == base:
                    continue
                k = f"{col}={lv}"
                X[k] = (d[col] == lv).astype(int)
                names[k] = f"{labels.get(col, col)}: {lv} vs {base}"
        else:
            X[col] = d[col].astype(float) / per.get(col, 1.0)
            unit = f" (per {per[col]:g})" if col in per else ""
            names[col] = f"{labels.get(col, col)}{unit}"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        c = CoxPHFitter().fit(X, "_t", "_e")
        ph = proportional_hazard_test(c, X, time_transform="rank")
    php = ph.summary["p"].to_dict()
    events = int(X["_e"].sum())
    k = X.shape[1] - 2
    rows = []
    for key in names:
        s = c.summary.loc[key]
        rows.append({"term": names[key], "hr": float(s["exp(coef)"]),
                     "lo": float(s["exp(coef) lower 95%"]), "hi": float(s["exp(coef) upper 95%"]),
                     "p": float(s["p"]), "ph_p": float(php.get(key, float("nan")))})

    reasons, notes = [], []
    epv = events / max(k, 1)
    if epv < MIN_EPV:
        reasons.append(f"Only {epv:.1f} events per model term ({events} events, {k} terms); "
                       f"with fewer than {MIN_EPV} the estimates can be unstable.")
    if dropped / max(len(d0), 1) > MISSING_REVIEW:
        reasons.append(f"{dropped} of {len(d0)} patients ({dropped / len(d0):.0%}) were dropped "
                       f"for missing values; if they differ, the model is biased.")
    elif dropped:
        notes.append(f"{dropped} of {len(d0)} patients dropped for missing values.")
    bad_ph = [r for r in rows if r["ph_p"] == r["ph_p"] and r["ph_p"] < PH_ALPHA]
    if bad_ph:
        reasons.append("Effect changes over time for " + ", ".join(
            f"{r['term']} (proportional-hazards test p = {S.fmt_p(r['ph_p'])})" for r in bad_ph) +
            ", so its single hazard ratio is an average; consider stratifying or a "
            "time-varying term.")
    wide = [r for r in rows if r["lo"] > 0 and r["hi"] / r["lo"] > 10]
    if wide:
        reasons.append("Very wide intervals for " + ", ".join(r["term"] for r in wide) +
                       " (sparse data or separation).")
    v = verdict(reasons, notes)

    result = {"terms": rows, "concordance": float(c.concordance_index_),
              "loglik": float(c.log_likelihood_)}
    facts = {"n": len(X), "events": events, "terms": k, "events_per_term": epv,
             "dropped_missing": dropped,
             "ph_test": {r["term"]: r["ph_p"] for r in rows}}
    top = sorted(rows, key=lambda r: r["p"])[:3]
    headline = "; ".join(f"{r['term']}: HR {S.fmt_ci(r['hr'], r['lo'], r['hi'])}" for r in top)

    figures = []
    if out:
        frows = [{"kind": "row", "indent": False, "label": r["term"], "est": r["hr"],
                  "lo": r["lo"], "hi": r["hi"], "weight": 1,
                  "mid": "" if r["ph_p"] != r["ph_p"] else
                  ("PH p " + S.fmt_p(r["ph_p"])),
                  "right": S.fmt_ci(r["hr"], r["lo"], r["hi"]), "p": S.fmt_p(r["p"]),
                  "p_flag": r["ph_p"] == r["ph_p"] and r["ph_p"] < PH_ALPHA} for r in rows]
        for fr_ in frows:
            fr_["mid_flag"] = fr_.pop("p_flag")
        cols = ("Term", "Constant over time?", "Hazard ratio (95% CI)", "p")
        fr = S.Frame(forest_width(frows, cols), forest_height(frows),
                     title or "Cox proportional-hazards model",
                     subtitle or f"{len(X)} patients, {events} events, concordance "
                     f"{c.concordance_index_:.2f}", v, source)
        draw_forest(fr, frows, cols, "Hazard ratio (log scale)")
        figures.append(fr.save(out))
    return package("cox", headline, result, facts, v, figures)
