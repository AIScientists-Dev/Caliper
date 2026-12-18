"""Plain-word verdicts for the trust step.

Every biostats tool returns {"tool", "headline", "result", "facts", "verdict", "figures"}.
`verdict` is built here from checks the tool ran itself (events per variable, the
proportional-hazards test, small cells, multiplicity, missing data). A reason means a
statistician should look before the number is used; a note is worth knowing but does not
stop the result.
"""
from __future__ import annotations

import json
import math
from typing import Any, List, Optional


def verdict(reasons: List[str], notes: Optional[List[str]] = None) -> dict:
    reasons = [r for r in reasons if r]
    return {
        "status": "review" if reasons else "ok",
        "label": "Statistician should review" if reasons else "OK to use",
        "reasons": reasons,
        "notes": [n for n in (notes or []) if n],
    }


def badge_text(v: dict) -> str:
    """One line, e.g. 'OK to use' or 'Statistician should review: <first reason>'."""
    if v.get("status") != "review":
        return "OK to use"
    extra = f" (+{len(v['reasons']) - 1} more)" if len(v["reasons"]) > 1 else ""
    return f"Statistician should review: {v['reasons'][0]}{extra}"


def merge(*verdicts: dict) -> dict:
    reasons, notes = [], []
    for v in verdicts:
        reasons += [r for r in v.get("reasons", []) if r not in reasons]
        notes += [n for n in v.get("notes", []) if n not in notes]
    return verdict(reasons, notes)


def chance_of_false_alarm(k: int, alpha: float = 0.05) -> float:
    """Chance that at least one of k independent tests is 'significant' by luck."""
    return 1 - (1 - alpha) ** max(k, 0)


def _clean(x: Any):
    """Make numpy/pandas values JSON-safe; NaN and inf become None."""
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if hasattr(x, "item") and not isinstance(x, (str, bytes)):
        try:
            x = x.item()
        except (ValueError, AttributeError):
            pass
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return None
    if isinstance(x, bool) or x is None or isinstance(x, (int, float, str)):
        return x
    return str(x)


def emit(result: dict) -> None:
    """Print the result line Caliper's agent parses (CALIPER_RESULT:<json>)."""
    print("CALIPER_RESULT:" + json.dumps(_clean(result), separators=(",", ":")))


def package(tool: str, headline: str, result: dict, facts: dict, v: dict,
            figures: Optional[List[str]] = None, files: Optional[List[str]] = None) -> dict:
    out = {"tool": tool, "headline": headline, "result": result, "facts": facts,
           "verdict": v, "badge": badge_text(v), "figures": figures or []}
    if files:
        out["files"] = files
    return _clean(out)
