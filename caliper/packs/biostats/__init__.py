"""Caliper biostats pack: clinical-trial analyses that report what a statistician should check.

Each function returns {"tool", "headline", "result", "facts", "verdict", "badge", "figures"}.
`verdict["status"]` is "ok" or "review"; `verdict["reasons"]` says why, in plain words.
Print a result with `emit(result)` so Caliper's agent picks it up.

Needs: pip install lifelines statsmodels matplotlib pandas   (or: pip install -e ".[biostats]")
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional

from .compare import compare_arms
from .consort import check_counts, consort
from .data import SOURCES, load_example
from .review import badge_text, emit, merge, package, verdict
from .subgroups import subgroups
from .survival import cox, km
from .table1 import table1

__all__ = ["km", "cox", "compare_arms", "subgroups", "table1", "consort", "check_counts",
           "trial_report", "load_example", "SOURCES", "emit", "verdict", "badge_text"]


def trial_report(df, time: str, event: str, arm: str, order: List[str], out_dir: str,
                 baseline: Optional[Dict[str, str]] = None,
                 covariates: Optional[List[str]] = None, cox_options: Optional[dict] = None,
                 subgroup_factors: Optional[dict] = None, short=None,
                 binary_horizon: Optional[float] = None, binary_label: str = "",
                 consort_counts: Optional[dict] = None, time_scale: float = 1.0,
                 time_label: str = "Time", time_unit: str = "", endpoint: str = "Survival",
                 source: str = "", study: str = "") -> dict:
    """The usual trial package in one call: Table 1, KM + log-rank, Cox, two-arm comparison,
    subgroups, CONSORT. Writes figures to out_dir; returns every part plus one merged verdict."""
    os.makedirs(out_dir, exist_ok=True)
    p = lambda f: os.path.join(out_dir, f)  # noqa: E731
    tag = f"{study}: " if study else ""
    parts = {}
    if baseline:
        parts["table1"] = table1(df, arm, order, baseline, out_html=p("table1.html"),
                                 out_png=p("table1.png"), title=f"{tag}baseline characteristics",
                                 subtitle=f"{len(df)} patients by arm", source=source)
    parts["km"] = km(df, time, event, arm, order=order, out=p("km.png"), time_scale=time_scale,
                     time_label=time_label, time_unit=time_unit, endpoint=endpoint,
                     title=f"{tag}{endpoint} by arm", source=source)
    if covariates:
        parts["cox"] = cox(df, time, event, covariates, out=p("cox.png"), source=source,
                           title=f"{tag}Cox model", **(cox_options or {}))
    if binary_horizon:
        parts["compare_arms"] = compare_arms(df, arm, order, time=time, event=event,
                                             horizon=binary_horizon, outcome_label=binary_label,
                                             out=p("compare_arms.png"), source=source)
    if subgroup_factors:
        parts["subgroups"] = subgroups(df, time, event, arm, order, subgroup_factors, short=short,
                                       out=p("forest.png"), source=source)
    if consort_counts:
        parts["consort"] = consort(consort_counts, out=p("consort.png"),
                                   title=f"{tag}participant flow", source=source)
    v = merge(*[x["verdict"] for x in parts.values()])
    figures = [f for x in parts.values() for f in x["figures"]]
    files = [f for x in parts.values() for f in x.get("files", [])]
    flagged = [k for k, x in parts.items() if x["verdict"]["status"] == "review"]
    headline = parts["km"]["headline"] + (
        f". {len(flagged)} of {len(parts)} parts need a statistician: {', '.join(flagged)}"
        if flagged else f". All {len(parts)} parts passed Caliper's checks")
    out = package("trial_report", headline,
                  {k: {"headline": x["headline"], "badge": x["badge"], "verdict": x["verdict"]}
                   for k, x in parts.items()},
                  {k: x["facts"] for k, x in parts.items()}, v, figures, files)
    out["parts"] = parts
    return out
