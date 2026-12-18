"""Subgroup analysis: treatment hazard ratio within each subgroup, interaction tests, forest plot."""
from __future__ import annotations

import warnings
from typing import Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd

from . import style as S
from .forest import draw_forest, forest_height, forest_width
from .review import chance_of_false_alarm, package, verdict

MIN_EVENTS_ARM = 10      # events per arm inside one subgroup
MAX_FACTORS_OK = 2       # more factors than this, without a plan, is exploratory

# A factor is either a column name (its values are the subgroups) or
# (column, cut points, labels) to cut a number into bands, e.g. ("age", [50], ["<50", "50+"]).
FactorSpec = Union[str, Tuple[str, Sequence[float], Sequence[str]]]


def _levels(df: pd.DataFrame, spec: FactorSpec) -> pd.Series:
    if isinstance(spec, str):
        return df[spec].astype("object")
    col, cuts, labels = spec
    bins = [-np.inf] + list(cuts) + [np.inf]
    return pd.cut(df[col], bins=bins, labels=list(labels), right=False).astype("object")


def _cox_arm(t, e, x):
    from lifelines import CoxPHFitter
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        c = CoxPHFitter().fit(pd.DataFrame({"t": t, "e": e, "x": x}), "t", "e")
    s = c.summary.loc["x"]
    return float(s["exp(coef)"]), float(s["exp(coef) lower 95%"]), float(s["exp(coef) upper 95%"])


def _interaction_p(t, e, x, lev) -> Tuple[float, int]:
    """Likelihood-ratio test of arm x subgroup interaction."""
    from lifelines import CoxPHFitter
    from scipy.stats import chi2
    dummies = pd.get_dummies(lev, prefix="g", drop_first=True, dtype=float)
    base = pd.concat([pd.DataFrame({"t": t, "e": e, "x": x}), dummies], axis=1)
    inter = base.copy()
    for col in dummies:
        inter[col + ":x"] = dummies[col] * x
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        l0 = CoxPHFitter().fit(base, "t", "e").log_likelihood_
        l1 = CoxPHFitter().fit(inter, "t", "e").log_likelihood_
    df_ = dummies.shape[1]
    return float(chi2.sf(2 * (l1 - l0), df_)), df_


def _holm(ps: List[float]) -> List[float]:
    order = np.argsort(ps)
    m, adj, running = len(ps), [0.0] * len(ps), 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * ps[i]))
        adj[i] = running
    return adj


def subgroups(df: pd.DataFrame, time: str, event: str, arm: str, order: List[str],
              factors: Dict[str, FactorSpec], short: Optional[Tuple[str, str]] = None,
              prespecified: bool = False, out: Optional[str] = None, title: str = "",
              subtitle: str = "", source: str = "") -> dict:
    """Hazard ratio of order[1] vs order[0] overall and within each subgroup.

    factors maps a display name to a FactorSpec. prespecified=True says the factors come
    from the analysis plan; it relaxes the multiplicity warning but not the small-cell one.
    """
    d = df.dropna(subset=[time, event, arm])
    t, e = d[time].astype(float), d[event].astype(int)
    x = (d[arm] == order[1]).astype(int)
    short = short or (order[0], order[1])

    def counts(mask):
        return {"treated_events": int(e[mask & (x == 1)].sum()), "treated_n": int((mask & (x == 1)).sum()),
                "control_events": int(e[mask & (x == 0)].sum()), "control_n": int((mask & (x == 0)).sum())}

    hr, lo, hi = _cox_arm(t, e, x)
    overall = {"hr": hr, "lo": lo, "hi": hi, **counts(pd.Series(True, index=d.index))}
    factor_rows = []
    for name, spec in factors.items():
        lev = _levels(d, spec)
        keep = lev.notna()
        p_int, df_int = _interaction_p(t[keep], e[keep], x[keep], lev[keep])
        levels = [l for l in (spec[2] if not isinstance(spec, str) else sorted(lev[keep].unique()))
                  if (lev == l).any()]
        rows = []
        for l in levels:
            m = lev == l
            c = counts(m)
            try:
                h = _cox_arm(t[m], e[m], x[m]) if c["treated_events"] and c["control_events"] \
                    else (float("nan"),) * 3
            except Exception:  # noqa: BLE001  -- a subgroup that cannot be fitted is reported as such
                h = (float("nan"),) * 3
            rows.append({"level": str(l), "hr": h[0], "lo": h[1], "hi": h[2], **c})
        factor_rows.append({"factor": name, "p_interaction": p_int, "df": df_int, "levels": rows})
    adj = _holm([f["p_interaction"] for f in factor_rows]) if factor_rows else []
    for f, a in zip(factor_rows, adj):
        f["p_interaction_holm"] = a

    # Checks.
    k = len(factor_rows)
    n_sub = sum(len(f["levels"]) for f in factor_rows)
    reasons, notes = [], []
    if k > MAX_FACTORS_OK and not prespecified:
        reasons.append(f"{k} factors ({n_sub} subgroups) were tested with no analysis plan on "
                       f"record. With {k} interaction tests there is about a "
                       f"{chance_of_false_alarm(k):.0%} chance that at least one looks "
                       f"significant by luck alone; read these as exploratory.")
    for f in factor_rows:
        if f["p_interaction"] < 0.05 and f["p_interaction_holm"] >= 0.05:
            reasons.append(f"The apparent difference by {f['factor'].lower()} (interaction "
                           f"p = {S.fmt_p(f['p_interaction'])}) does not hold after correcting "
                           f"for {k} tests (Holm-adjusted p = {S.fmt_p(f['p_interaction_holm'])}).")
        elif f["p_interaction_holm"] < 0.05:
            notes.append(f"The treatment effect differs by {f['factor'].lower()} even after "
                         f"correction (Holm-adjusted p = {S.fmt_p(f['p_interaction_holm'])}).")
    small = [f"{f['factor']}: {r['level']}" for f in factor_rows for r in f["levels"]
             if min(r["treated_events"], r["control_events"]) < MIN_EVENTS_ARM]
    if small:
        reasons.append(f"{len(small)} subgroup{'s' if len(small) > 1 else ''} have fewer than "
                       f"{MIN_EVENTS_ARM} events in one arm ({'; '.join(small[:4])}"
                       f"{'…' if len(small) > 4 else ''}); their hazard ratios are very uncertain.")
    v = verdict(reasons, notes)

    result = {"overall": overall, "factors": factor_rows}
    facts = {"n": len(d), "events": int(e.sum()), "factors_tested": k, "subgroups": n_sub,
             "prespecified": prespecified, "min_subgroup_events_arm": min(
                 [min(r["treated_events"], r["control_events"]) for f in factor_rows
                  for r in f["levels"]] or [0]),
             "chance_any_false_interaction": chance_of_false_alarm(k)}
    sig = [f["factor"] for f in factor_rows if f["p_interaction"] < 0.05]
    headline = (f"Overall HR {S.fmt_ci(hr, lo, hi)}; {k} factors checked, "
                + (f"nominal interaction for {', '.join(sig)}" if sig else
                   "no factor changes the treatment effect (all interaction p >= 0.05)"))

    figures = []
    if out:
        def mid(c):
            return f"{c['treated_events']}/{c['treated_n']}   {c['control_events']}/{c['control_n']}"
        frows = [{"kind": "overall", "label": "All patients", "mid": mid(overall), "est": hr,
                  "lo": lo, "hi": hi, "right": S.fmt_ci(hr, lo, hi),
                  "weight": overall["treated_events"] + overall["control_events"]}]
        for f in factor_rows:
            frows.append({"kind": "header", "label": f["factor"],
                          "p": S.fmt_p(f["p_interaction"]), "p_flag": f["p_interaction"] < 0.05})
            for r in f["levels"]:
                ok = r["hr"] == r["hr"]
                frows.append({"kind": "row", "label": r["level"], "mid": mid(r),
                              "est": r["hr"] if ok else None, "lo": r["lo"] if ok else None,
                              "hi": r["hi"], "right": S.fmt_ci(r["hr"], r["lo"], r["hi"]) if ok
                              else "not estimable",
                              "mid_flag": min(r["treated_events"], r["control_events"]) < MIN_EVENTS_ARM,
                              "weight": r["treated_events"] + r["control_events"]})
        cols = ("Subgroup", f"Events/patients: {short[1]}   {short[0]}",
                "Hazard ratio (95% CI)", "Interaction p")
        fr = S.Frame(forest_width(frows, cols), forest_height(frows, favours=True),
                     title or f"Treatment effect by subgroup: {order[1]} vs {order[0]}",
                     subtitle or f"{len(d)} patients, {int(e.sum())} events. Square size "
                     f"follows the number of events; dashed line is the overall effect.",
                     v, source)
        draw_forest(fr, frows, cols, "Hazard ratio (log scale)", favours=(short[1], short[0]),
                    overall_line=hr)
        figures.append(fr.save(out))
    return package("subgroups", headline, result, facts, v, figures)
