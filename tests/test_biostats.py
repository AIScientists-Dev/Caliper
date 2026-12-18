"""Biostats pack: numbers checked against published / R survival results, plus the checks
that send a result to a statistician. Uses lifelines' bundled public datasets only."""
import json
import os
import types

import pytest

pytest.importorskip("lifelines")
pytest.importorskip("statsmodels")

from caliper.packs import biostats as bs  # noqa: E402

ARMS = ["No hormone therapy", "Hormone therapy"]


@pytest.fixture(scope="module")
def gbsg2():
    return bs.load_example("gbsg2")


@pytest.fixture(scope="module")
def lung():
    return bs.load_example("lung")


# --- Known results -----------------------------------------------------------------

def test_lung_sex_matches_r_survival(lung, tmp_path):
    # R: coxph(Surv(time, status) ~ sex, lung): HR 0.588 (0.424-0.816), p 0.00149;
    #    survdiff: Chisq 10.3 on 1 df, p 0.001
    r = bs.km(lung, "days", "event", "sex", order=["Male", "Female"], out=str(tmp_path / "km.png"))
    h = r["result"]["hazard_ratio"]
    assert h["hr"] == pytest.approx(0.588, abs=0.002)
    assert (h["lo"], h["hi"]) == (pytest.approx(0.424, abs=0.002), pytest.approx(0.816, abs=0.002))
    assert r["result"]["logrank"]["chi2"] == pytest.approx(10.33, abs=0.05)
    meds = {g["group"]: g["median"] for g in r["result"]["groups"]}
    assert meds == {"Male": 270, "Female": 426}          # days, as in print(survfit(...))
    assert r["verdict"]["status"] == "ok"
    assert os.path.getsize(r["figures"][0]) > 50_000


def test_lung_multivariable_cox_matches_r(lung):
    # R: coxph(Surv(time, status) ~ age + sex + ph.ecog, lung): exp(coef) 1.011, 0.575, 1.590
    r = bs.cox(lung, "days", "event", ["age", "sex", "ecog"], ref={"sex": "Male"})
    hr = {t["term"]: t["hr"] for t in r["result"]["terms"]}
    assert hr["age"] == pytest.approx(1.011, abs=0.002)
    assert hr["sex: Female vs Male"] == pytest.approx(0.575, abs=0.002)
    assert hr["ecog"] == pytest.approx(1.590, abs=0.003)
    assert r["facts"]["dropped_missing"] == 1 and r["facts"]["events"] == 164


def test_gbsg2_hormone_therapy(gbsg2):
    # Published: hormone therapy reduces recurrence risk by about 30% (HR ~0.69-0.71).
    r = bs.km(gbsg2, "days", "event", "arm", order=ARMS)
    assert r["result"]["hazard_ratio"]["hr"] == pytest.approx(0.695, abs=0.003)
    assert r["result"]["logrank"]["chi2"] == pytest.approx(8.56, abs=0.05)
    assert r["verdict"]["status"] == "ok"


# --- Checks that should flag ---------------------------------------------------------

def test_ph_violation_flags_review(gbsg2):
    r = bs.cox(gbsg2, "days", "event", ["arm", "age", "menopause", "tumour_size_mm",
                                        "tumour_grade", "positive_nodes", "progesterone_fmol",
                                        "oestrogen_fmol"], ref={"arm": ARMS[0]})
    adj = {t["term"]: t["hr"] for t in r["result"]["terms"]}
    assert adj["arm: Hormone therapy vs No hormone therapy"] == pytest.approx(0.707, abs=0.004)
    assert r["verdict"]["status"] == "review"
    assert "Grade III" in r["verdict"]["reasons"][0] and "changes over time" in r["verdict"]["reasons"][0]


def test_too_few_events(gbsg2):
    small = gbsg2.sort_values("days").groupby("arm").head(12)
    r = bs.km(small, "days", "event", "arm", order=ARMS)
    assert r["verdict"]["status"] == "review"
    assert "Too few events" in r["verdict"]["reasons"][0]
    c = bs.cox(small, "days", "event", ["arm", "age", "tumour_grade", "positive_nodes"])
    assert any("events per model term" in x for x in c["verdict"]["reasons"])


def test_subgroups_flag_multiplicity_and_thin_cells(gbsg2, tmp_path):
    factors = {"Age": ("age", [50], ["<50", "50+"]), "Menopause": "menopause",
               "Grade": "tumour_grade",
               "Progesterone": ("progesterone_fmol", [20], ["<20", "20+"])}
    r = bs.subgroups(gbsg2, "days", "event", "arm", ARMS, factors, out=str(tmp_path / "f.png"))
    v = r["verdict"]
    assert v["status"] == "review"
    assert any("4 interaction tests" in x and "19%" in x for x in v["reasons"])
    assert any("Holm" in x for x in v["reasons"])            # progesterone p~0.03 -> not after Holm
    assert any("fewer than 10 events" in x for x in v["reasons"])  # grade I
    prog = [f for f in r["result"]["factors"] if f["factor"] == "Progesterone"][0]
    assert prog["p_interaction"] < 0.05 <= prog["p_interaction_holm"]
    # Pre-specified and few factors: only the thin-cell warning remains.
    r2 = bs.subgroups(gbsg2, "days", "event", "arm", ARMS, {"Menopause": "menopause"},
                      prespecified=True)
    assert r2["verdict"]["status"] == "ok"


def test_compare_binary_and_censoring_flag(gbsg2):
    r = bs.compare_arms(gbsg2, "arm", ARMS, time="days", event="event", horizon=730)
    assert r["facts"]["excluded_censored_before_horizon"] == 63
    assert r["verdict"]["status"] == "review"
    arms = {a["arm"]: (a["events"], a["n"]) for a in r["result"]["arms"]}
    assert arms == {ARMS[0]: (115, 396), ARMS[1]: (49, 227)}
    rd, lo, hi = r["result"]["effect"]["risk_difference"]
    assert rd == pytest.approx(49 / 227 - 115 / 396) and lo < rd < hi


def test_compare_small_cells_uses_fisher():
    import pandas as pd
    df = pd.DataFrame({"arm": ["A"] * 12 + ["B"] * 12, "y": [1] * 1 + [0] * 11 + [1] * 6 + [0] * 6})
    r = bs.compare_arms(df, "arm", ["A", "B"], outcome="y")
    assert r["result"]["test"] == "Fisher's exact test"
    assert r["result"]["p"] == pytest.approx(0.0686, abs=0.001)   # scipy / R fisher.test
    assert r["verdict"]["status"] == "review"                       # arms under 30


def test_compare_continuous(lung):
    r = bs.compare_arms(lung, "sex", ["Male", "Female"], outcome="age", kind="continuous")
    md = r["result"]["effect"]["mean_difference"]
    assert md[0] == pytest.approx(lung[lung.sex == "Female"].age.mean() - lung[lung.sex == "Male"].age.mean())
    assert md[1] < md[0] < md[2]


def test_table1_flags_imbalance_and_writes_html(gbsg2, tmp_path):
    r = bs.table1(gbsg2, "arm", ARMS, {"age": "Age", "menopause": "Menopause",
                                       "positive_nodes": "Nodes"},
                  out_html=str(tmp_path / "t.html"), out_png=str(tmp_path / "t.png"))
    assert r["verdict"]["status"] == "review" and "Menopause (0.61)" in r["verdict"]["reasons"][0]
    page = open(r["files"][0]).read()
    assert "<table>" in page and "SMD" in page and "Statistician should review" in page
    assert os.path.exists(r["figures"][0])


FLOW = {"assessed": 812, "excluded": {"Not eligible": 92}, "randomised": 720,
        "arms": [{"name": "A", "allocated": 361, "followup_lines": {"Lost to follow-up": 9},
                  "analysed": 358},
                 {"name": "B", "allocated": 359, "followup_lines": {"Lost to follow-up": 11},
                  "analysed": 356}]}


def test_consort_ok_and_checks(tmp_path):
    r = bs.consort(FLOW, out=str(tmp_path / "c.png"))
    assert r["verdict"]["status"] == "ok" and os.path.exists(r["figures"][0])
    bad = json.loads(json.dumps(FLOW))
    bad["randomised"] = 730
    bad["arms"][1]["followup_lines"]["Lost to follow-up"] = 90
    v = bs.check_counts(bad)
    assert v["status"] == "review"
    text = " ".join(v["reasons"])
    assert "do not add up" in text and "25%" in text and "differs between arms" in text


def test_emit_is_json_safe(capsys):
    bs.emit({"a": float("nan"), "b": [1.5, float("inf")]})
    line = capsys.readouterr().out.strip()
    assert json.loads(line[len("CALIPER_RESULT:"):]) == {"a": None, "b": [1.5, None]}


# --- Trust step and agent loop ---------------------------------------------------------

def test_judge_caps_trust_when_tools_flag():
    from caliper.packs.biostats.agent import REVIEW_CAP, BiostatsJudge
    llm = types.SimpleNamespace(complete=lambda prompt, system=None: '{"trust": 0.95}')
    j = BiostatsJudge(llm)
    ok = 'CALIPER_RESULT:{"verdict": {"status": "ok", "reasons": []}}'
    rev = 'CALIPER_RESULT:{"verdict": {"status": "review", "reasons": ["PH violated"]}}'
    assert j.score("t", [], "a", ok) == 0.95
    assert j.score("t", [], "a", rev) == REVIEW_CAP


def test_agent_mock_accepts_km_escalates_subgroups(gbsg2, tmp_path, monkeypatch):
    monkeypatch.setenv("CALIPER_PACKS_DIR", str(tmp_path / "nopacks"))   # run in this Python
    from caliper import CaliperAgent, Executor, calibrate, load_pack
    from caliper.packs.biostats.agent import BiostatsJudge, BiostatsMockLLM
    csv = tmp_path / "gbsg2.csv"
    gbsg2.to_csv(csv, index=False)
    llm = BiostatsMockLLM()
    gate = calibrate([(0.8, True)] * 40 + [(0.3, False)] * 40, alpha=0.1, delta=0.1)
    agent = CaliperAgent(pack=load_pack("biostats"), llm=llm, judge=BiostatsJudge(llm), gate=gate,
                         executor=Executor(workspace=str(tmp_path / "ws"), confine="none"),
                         provenance=types.SimpleNamespace(record=lambda *a: None))
    data = [{"path": str(csv), "label": "GBSG2"}]
    a = agent.run("Kaplan-Meier survival by arm with log-rank test", data)
    assert a.steps[0].tool == "km" and a.decision == "auto-accept"
    assert a.answer["result"]["hazard_ratio"]["hr"] == pytest.approx(0.695, abs=0.003)
    assert os.path.exists(a.answer["figures"][0])
    b = agent.run("Subgroup analysis with a forest plot", data)
    assert b.steps[0].tool == "subgroups" and b.decision == "escalate"
    assert "Statistician should review" in b.answer_text


def test_pack_registered():
    from caliper import load_pack
    from caliper.packs import install as pk
    assert "biostats" in pk.PACKS and "biostats" not in pk.COMING
    assert "r-survival" in pk.recipe_packages("biostats")
    names = load_pack("biostats").tool_names()
    assert {"km", "cox", "compare_arms", "subgroups", "table1", "consort"} <= set(names)


def test_doctor_runs_real_python_check(tmp_path, monkeypatch, capsys):
    import sys
    from caliper.packs import install as pk
    monkeypatch.setenv("CALIPER_PACKS_DIR", str(tmp_path / "packs"))
    p = pk.prefix("biostats")
    os.makedirs(os.path.join(p, "conda-meta"))
    os.makedirs(os.path.join(p, "bin"))
    exe = os.path.join(p, "bin", "python")                     # stands in for the env's Python
    with open(exe, "w") as f:
        f.write(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    os.chmod(exe, 0o755)
    rc = pk.cmd_doctor(types.SimpleNamespace(name="biostats"))
    out = capsys.readouterr().out
    assert "ok    python" in out and "lifelines" in out
    assert rc == 1 and "Not working: R, Rscript" in out          # no R in this fake env
