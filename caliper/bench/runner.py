"""Does the gate keep its promise? Repeated calibration/test splits over labelled rows.

Row format (one dict per item, any domain):

    {"item_id": "pin-strapping-used", "domain": "omninvent", "system": "astra",
     "confidence": 0.83, "confidence_kind": "correct",
     "verdict": "faulty", "correct": true}

* ``confidence`` is a score for the system's verdict on this item. With
  ``confidence_kind == "correct"`` (default) HIGHER means the verdict is MORE likely
  right. With ``confidence_kind == "risk"`` higher means MORE likely wrong; the runner
  uses ``1 - risk``. The gate only needs the score to rank items, not to be a
  probability.
* ``verdict`` is what the system said (kept for reporting only).
* ``correct`` is the ground truth: was the verdict right?

For each promise alpha, the runner draws many random splits (fixed seeds). On the
calibration part it fits ``caliper.trust.gate.calibrate`` (exact one-sided
Clopper-Pearson bound, confidence 1 - delta). On the test part it measures:

* realised error: wrong / passed, among items the gate passed without a human.
  Splits where nothing passed cannot break the promise; they are left out of the
  error summary (``splits_with_passes`` says how many remain);
* escalation rate: share of test items sent to a human;
* violation: realised error > alpha. Over many splits, the share of violations
  should be at most about delta, with one caveat: the test part is finite, so its
  realised error scatters around the true error of the chosen threshold and can
  exceed alpha even when the true error does not. On small test sets this makes the
  measured violation share an overestimate. ``test_synthetic`` in the test suite
  checks the true error instead, where it is known.

Two baselines use the same splits: ``pass_all`` (no gate) and ``fixed`` (pass iff
trust >= a fixed threshold, the same for every alpha).
"""
from __future__ import annotations

import math
import random
import statistics
from typing import Dict, Iterable, List, Optional, Sequence

from ..trust.gate import calibrate

ALPHAS = (0.01, 0.02, 0.05, 0.10, 0.20)
DELTA = 0.10          # same as the console's trust dial
N_SPLITS = 200
CAL_FRAC = 0.5
FIXED_TAU = 0.5
REQUIRED = ("item_id", "system", "confidence", "correct")


def trust_of(row: dict) -> float:
    c = float(row["confidence"])
    kind = row.get("confidence_kind", "correct")
    if kind == "risk":
        return 1.0 - c
    if kind != "correct":
        raise ValueError(f"confidence_kind must be 'correct' or 'risk', not {kind!r}")
    return c


def validate_rows(rows: Sequence[dict]) -> None:
    seen = set()
    for r in rows:
        for k in REQUIRED:
            if k not in r:
                raise ValueError(f"row missing {k!r}: {r}")
        key = (r.get("domain"), r["system"], r["item_id"])
        if key in seen:
            raise ValueError(f"duplicate row for {key}")
        seen.add(key)
        trust_of(r)


def _measure(test: Sequence[tuple], passes) -> tuple:
    passed = [c for t, c in test if passes(t)]
    wrong = sum(1 for c in passed if not c)
    err = wrong / len(passed) if passed else 0.0
    return err, 1.0 - len(passed) / len(test), len(passed), wrong


def _summ(xs: List[float]) -> dict:
    xs = sorted(xs)
    n = len(xs)
    q = lambda p: xs[min(n - 1, max(0, int(round(p * (n - 1)))))]  # noqa: E731
    return {"mean": statistics.fmean(xs), "sd": statistics.pstdev(xs) if n > 1 else 0.0,
            "p05": q(0.05), "p10": q(0.10), "p50": q(0.50), "p90": q(0.90), "p95": q(0.95)}


def run_system(rows: Sequence[dict], alphas: Iterable[float] = ALPHAS, delta: float = DELTA,
               n_splits: int = N_SPLITS, cal_frac: float = CAL_FRAC, seed: int = 0,
               fixed_tau: float = FIXED_TAU) -> dict:
    """Run the split experiment for ONE system's rows. Returns a JSON-ready dict."""
    data = [(trust_of(r), bool(r["correct"])) for r in rows]
    n = len(data)
    if n < 4:
        raise ValueError("need at least 4 rows")
    n_cal = max(1, min(n - 1, int(round(cal_frac * n))))
    splits = []
    for k in range(n_splits):
        idx = list(range(n))
        random.Random(seed * 100003 + k).shuffle(idx)
        splits.append(([data[i] for i in idx[:n_cal]], [data[i] for i in idx[n_cal:]]))

    out = {"n": n, "n_cal": n_cal, "n_test": n - n_cal, "delta": delta, "n_splits": n_splits,
           "cal_frac": cal_frac, "seed": seed, "fixed_tau": fixed_tau,
           "base_error": sum(1 for _, c in data if not c) / n, "alphas": []}
    for alpha in alphas:
        res = {m: {"err": [], "esc": [], "viol": 0, "wrong": 0, "passed": 0}
               for m in ("caliper", "pass_all", "fixed")}
        infeasible = 0
        for cal, test in splits:
            g = calibrate(cal, alpha=alpha, delta=delta)
            if not g.feasible:
                infeasible += 1
            rules = {"caliper": (lambda t, g=g: g.feasible and t >= g.tau),
                     "pass_all": (lambda t: True),
                     "fixed": (lambda t: t >= fixed_tau)}
            for m, rule in rules.items():
                err, esc, npass, nwrong = _measure(test, rule)
                r = res[m]
                if npass:
                    r["err"].append(err)
                r["esc"].append(esc)
                r["viol"] += err > alpha
                r["passed"] += npass
                r["wrong"] += nwrong
        row = {"alpha": alpha, "infeasible_splits": infeasible}
        for m, r in res.items():
            row[m] = {"error": _summ(r["err"] or [0.0]), "splits_with_passes": len(r["err"]), "escalation": _summ(r["esc"]),
                      "violations": r["viol"], "violation_rate": r["viol"] / n_splits,
                      "pooled_error": (r["wrong"] / r["passed"]) if r["passed"] else 0.0,
                      "pass_rate": 1.0 - statistics.fmean(r["esc"])}
        out["alphas"].append(row)
    return out


def run(rows: Sequence[dict], **kw) -> Dict[str, dict]:
    """Group rows by system and run each. Returns {system: result}."""
    validate_rows(rows)
    by: Dict[str, List[dict]] = {}
    for r in rows:
        by.setdefault(r["system"], []).append(r)
    return {s: run_system(rs, **kw) for s, rs in sorted(by.items())}


def sentence(res: dict, alpha: float, noun: str = "items") -> Optional[str]:
    """Plain-English line for one alpha, from the run's numbers."""
    row = next((a for a in res["alphas"] if math.isclose(a["alpha"], alpha)), None)
    if row is None:
        return None
    c = row["caliper"]
    passed = c["pass_rate"]
    if passed <= 0:
        return (f"At a {alpha:.0%} promise, Caliper sent every one of the {noun} to a human: "
                f"{res['n_cal']} labelled examples were not enough evidence to let any through.")
    return (f"At a {alpha:.0%} promise, Caliper let {passed:.0%} of {noun} through without a human; "
            f"{c['pooled_error']:.1%} of those were wrong; the promise was broken in "
            f"{c['violations']} of {res['n_splits']} splits.")
