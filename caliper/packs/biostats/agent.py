"""Hooks the biostats checks into Caliper's trust step, plus an offline mock planner.

BiostatsJudge: the model's trust score, but capped when the tools themselves flagged a
result for review (PH violated, too few events, multiplicity...). A model cannot talk the
gate past a failed check, so those results always go to a person.

BiostatsMockLLM: deterministic plans for the demo and tests (CALIPER_PROVIDER=mock).
"""
from __future__ import annotations

import json
import re
from typing import List

from ...llm import MockLLM
from ...trust.judge import Judge
from ...util import parse_caliper_result

REVIEW_CAP = 0.35     # below any sensible calibrated threshold


def review_reasons(stdout: str) -> List[str]:
    res = parse_caliper_result(stdout or "") or {}
    v = res.get("verdict") or {}
    return list(v.get("reasons", [])) if v.get("status") == "review" else []


class BiostatsJudge(Judge):
    def score(self, task, steps, answer, stdout: str = "") -> float:
        reasons = review_reasons(stdout)
        if reasons:   # make sure a real judge model sees the checks, not just the prose
            answer = f"{answer}\n\nCHECKS FAILED BY THE ANALYSIS TOOLS:\n- " + "\n- ".join(reasons)
        t = super().score(task, steps, answer, stdout)
        return min(t, REVIEW_CAP) if reasons else t


# --- Offline plans. They assume the demo's GBSG2 columns (see data.load_example). ---

_PRE = '''import os, json
import pandas as pd
try:                                   # helper on PYTHONPATH when steps run in a pack env
    import caliper_biostats as cb
except ImportError:
    import caliper.packs.biostats as cb
path = json.loads(os.environ["CALIPER_INPUTS"])[0]["path"]
df = pd.read_csv(path)
ORDER = ["No hormone therapy", "Hormone therapy"]
SRC = "Data: " + cb.SOURCES["gbsg2"]
'''

_FACTORS = '''{"Age": ("age", [50], ["Under 50", "50 and over"]), "Menopause": "menopause",
     "Tumour size": ("tumour_size_mm", [21, 51], ["20 mm or less", "21 to 50 mm", "Over 50 mm"]),
     "Tumour grade": "tumour_grade",
     "Positive nodes": ("positive_nodes", [4, 10], ["1 to 3", "4 to 9", "10 or more"]),
     "Progesterone receptor": ("progesterone_fmol", [20], ["Under 20 fmol", "20 fmol or more"]),
     "Oestrogen receptor": ("oestrogen_fmol", [20], ["Under 20 fmol", "20 fmol or more"])}'''

PLANS = {
    "survival": ("Kaplan-Meier by arm with number at risk, log-rank test and hazard ratio.", "km",
                 _PRE + '''r = cb.km(df, "days", "event", "arm", order=ORDER, out="km.png", time_scale=1/365.25,
       time_label="Years since surgery", time_unit="years", landmarks=[5],
       endpoint="Recurrence-free survival", title="Recurrence-free survival by arm",
       source=SRC)
cb.emit(r)
'''),
    "cox": ("Cox model adjusted for the standard prognostic factors, with PH checks.", "cox",
            _PRE + '''r = cb.cox(df, "days", "event", ["arm", "age", "menopause", "tumour_size_mm", "tumour_grade",
        "positive_nodes", "progesterone_fmol", "oestrogen_fmol"],
        ref={"arm": "No hormone therapy", "menopause": "Pre-menopausal"},
        per={"age": 10, "tumour_size_mm": 10, "progesterone_fmol": 100, "oestrogen_fmol": 100},
        labels={"arm": "Arm", "age": "Age, years", "menopause": "Menopause",
                "tumour_size_mm": "Tumour size, mm", "tumour_grade": "Tumour grade",
                "positive_nodes": "Positive lymph nodes",
                "progesterone_fmol": "Progesterone receptor, fmol",
                "oestrogen_fmol": "Oestrogen receptor, fmol"},
        out="cox.png", source=SRC)
cb.emit(r)
'''),
    "subgroups": ("Treatment effect within each subgroup, interaction tests, forest plot.",
                  "subgroups", _PRE + '''r = cb.subgroups(df, "days", "event", "arm", ORDER, ''' + _FACTORS + ''',
              short=("None", "HT"), out="forest.png", source=SRC)
cb.emit(r)
'''),
    "table1": ("Baseline characteristics by arm, with standardised differences.", "table1",
               _PRE + '''r = cb.table1(df, "arm", ORDER, {"age": "Age, years", "menopause": "Menopausal status",
           "tumour_size_mm": "Tumour size, mm", "tumour_grade": "Tumour grade",
           "positive_nodes": "Positive lymph nodes", "progesterone_fmol": "Progesterone receptor, fmol/l",
           "oestrogen_fmol": "Oestrogen receptor, fmol/l"}, out_html="table1.html",
           out_png="table1.png", source=SRC)
cb.emit(r)
'''),
    "compare": ("Two-arm comparison of recurrence or death within 2 years.", "compare_arms",
                _PRE + '''r = cb.compare_arms(df, "arm", ORDER, time="days", event="event", horizon=730,
                 outcome_label="Recurrence or death within 2 years", out="compare_arms.png",
                 source=SRC)
cb.emit(r)
'''),
}

_KEYS = [("subgroups", ("subgroup", "forest")), ("table1", ("baseline", "table 1", "table1")),
         ("cox", ("cox", "adjusted", "multivariable", "prognostic")),
         ("compare", ("two-arm", "proportion", "binary", "efficacy")),
         ("survival", ("survival", "kaplan", "log-rank", "logrank", "hazard"))]


def pick_plan(task: str) -> str:
    t = task.lower()
    for key, words in _KEYS:
        if any(w in t for w in words):
            return key
    return "survival"


class BiostatsMockLLM(MockLLM):
    name = "mock"

    def complete(self, prompt: str, system=None) -> str:
        if "RESPOND_WITH: plan_json" in prompt:
            m = re.search(r"# Task\n(.*?)\n\n", prompt, re.S)
            summary, tool, code = PLANS[pick_plan(m.group(1) if m else prompt)]
            return "```json\n" + json.dumps({"summary": summary, "steps": [
                {"tool": tool, "rationale": summary, "code": code}]}) + "\n```"
        if "RESPOND_WITH: trust_json" in prompt:
            return '{"trust": 0.86, "rationale": "Standard method, adequate sample (offline mock)."}'
        if "RESPOND_WITH: answer_md" in prompt:
            res = parse_caliper_result(prompt) or {}
            if not res:
                return "The analysis did not produce a result (offline mock)."
            text = f"**{res.get('headline', '')}**\n\nCaliper check: {res.get('badge', '')}"
            for r in (res.get("verdict") or {}).get("reasons", [])[1:]:
                text += f"\n- {r}"
            return text + "\n\n(Offline mock run: the numbers are real, the wording is canned.)"
        return "{}"
