"""Omninvent Bench adapter: hardware design checking as a gated task.

Data: the public Omninvent Bench (Apache-2.0), github.com/omninvent/omninvent-open,
folder ``benchmark/``. Bench v1.2 has 213 device designs: 160 with one seeded fault
and 53 unusual but correct controls. Nothing from it is copied into this repo; the
adapter reads it in place.

The task for each checker run ("system"): say whether a design is faulty. Its verdict
is correct when it matches the label (fault -> faulty, control -> ok). The gate then
decides, per design, whether that verdict may stand without a human.

Confidence per design (higher = verdict more likely right):

* Public data alone holds ONE checker run on v1.2 (GPT-6.3 Astra, 2026-12-15). A single
  run gives no agreement signal, so the public score is a fixed prior on the kind of
  verdict: a flag names a specific defect that can be checked (0.75); an all-clear
  claims the absence of any defect (0.40). It was fixed before any split and is the
  same for every design of a kind, so the gate can only pass all flags, all of
  everything, or nothing.
* With other runs on the same designs (``votes``: files of ``{"id", "faulty"}`` per
  line, one file per checker), the score is the share of all available runs that
  agree with this system's verdict, plus the public prior / 100 as a tie-breaker.
  Each vote file also becomes a gated system of its own.
"""
from __future__ import annotations

import json
import os
from typing import Dict, List, Optional, Sequence

DOMAIN = "omninvent"
PUBLIC_RUN = "results/2026-12-15-gpt-6.3-astra-codex/predictions.jsonl"
PRIOR = {True: 0.75, False: 0.40}   # flag vs all-clear, single-run fallback
EXPECTED = (213, 160, 53)          # Bench v1.2


def find_bench_dir(explicit: Optional[str] = None) -> str:
    """--bench-dir, then $CALIPER_OMNINVENT_BENCH, then a sibling checkout."""
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    cands = [explicit, os.environ.get("CALIPER_OMNINVENT_BENCH"),
             os.path.join(here, "..", "omninvent-open", "benchmark"),
             os.path.join(here, "..", "Physical-RSI", "omninvent-open", "benchmark")]
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "labels.jsonl")):
            return os.path.abspath(c)
    raise FileNotFoundError(
        "Omninvent Bench not found. Clone github.com/omninvent/omninvent-open next to this repo, "
        "or pass --bench-dir <path>/omninvent-open/benchmark (or set CALIPER_OMNINVENT_BENCH).")


def _read_jsonl(path: str) -> List[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def load_labels(bench_dir: str) -> Dict[str, bool]:
    """id -> True if the design has a seeded fault."""
    return {r["id"]: r["kind"] == "fault" for r in _read_jsonl(os.path.join(bench_dir, "labels.jsonl"))}


def load_verdicts(path: str) -> Dict[str, bool]:
    """id -> faulty?  Accepts predictions.jsonl ({"faulty"}) or verify files ({"confirmed"})."""
    out = {}
    for r in _read_jsonl(path):
        v = r.get("faulty", r.get("confirmed"))
        if v is not None:
            out[r["id"]] = bool(v)
    return out


def system_name(path: str) -> str:
    base = os.path.basename(path)
    if base == "predictions.jsonl":
        base = os.path.basename(os.path.dirname(path))
    return base.replace("-predictions", "").replace(".jsonl", "")


def build_rows(bench_dir: str, run: Optional[str] = None,
               votes: Sequence[str] = ()) -> List[dict]:
    """Rows in the runner's format, one per (system, design) with a verdict.

    `run` defaults to the public v1.2 run. Designs a system did not answer are left
    out for that system (the protocol would count them as "ok"; here we only gate
    verdicts that exist).
    """
    labels = load_labels(bench_dir)
    run = run or os.path.join(bench_dir, PUBLIC_RUN)
    systems = {system_name(run): load_verdicts(run)}
    for v in votes:
        name = system_name(v)
        while name in systems:
            name += "'"
        systems[name] = load_verdicts(v)
    for name, ver in systems.items():
        unknown = set(ver) - set(labels)
        if unknown:
            raise ValueError(f"{name}: {len(unknown)} ids not in labels.jsonl, e.g. {sorted(unknown)[:3]}")

    rows = []
    for name, ver in systems.items():
        for item, faulty in ver.items():
            others = [s[item] for n, s in systems.items() if n != name and item in s]
            prior = PRIOR[faulty]
            if others:
                agree = (1 + sum(1 for o in others if o == faulty)) / (1 + len(others))
                conf, basis = agree + prior / 100.0, f"agreement of {1 + len(others)} runs"
            else:
                conf, basis = prior, "single-run prior"
            rows.append({"item_id": item, "domain": DOMAIN, "system": name,
                         "confidence": round(conf, 4), "confidence_kind": "correct",
                         "verdict": "faulty" if faulty else "ok",
                         "correct": faulty == labels[item], "basis": basis,
                         "truth": "fault" if labels[item] else "control"})
    return rows


def describe_data(bench_dir: str, rows: Sequence[dict]) -> dict:
    labels = load_labels(bench_dir)
    n_f = sum(labels.values())
    systems = sorted({r["system"] for r in rows})
    return {"designs": len(labels), "faults": n_f, "controls": len(labels) - n_f,
            "matches_v1_2": (len(labels), n_f, len(labels) - n_f) == EXPECTED,
            "systems": {s: {"answered": sum(1 for r in rows if r["system"] == s),
                            "wrong": sum(1 for r in rows if r["system"] == s and not r["correct"]),
                            "basis": next(r["basis"] for r in rows if r["system"] == s)}
                        for s in systems}}
