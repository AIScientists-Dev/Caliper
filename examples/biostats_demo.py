"""Caliper biostats pack demo, offline by default.

Part 1 runs the trial package on two public datasets with known published results and
writes every figure. Part 2 runs Caliper's agent loop (plan -> run -> trust -> gate) on
two questions: one the gate lets through, one it sends to a statistician.

    pip install -e ".[biostats]"          # lifelines, statsmodels, matplotlib, pandas
    python examples/biostats_demo.py      # figures go to ./caliper_workspace/biostats_demo

With a real model instead of the offline mock:
    CALIPER_PROVIDER=local python examples/biostats_demo.py   (Ollama/vLLM; see caliper doctor)
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from caliper import CaliperAgent, Executor, calibrate, load_pack, make_llm  # noqa: E402
from caliper.packs import biostats as bs  # noqa: E402
from caliper.packs.biostats.agent import BiostatsJudge, BiostatsMockLLM  # noqa: E402

OUT = os.path.join(os.environ.get("CALIPER_WORKSPACE") or os.path.join(os.getcwd(), "caliper_workspace"),
                   "biostats_demo")

ARMS = ["No hormone therapy", "Hormone therapy"]
BASELINE = {"age": "Age, years", "menopause": "Menopausal status",
            "tumour_size_mm": "Tumour size, mm", "tumour_grade": "Tumour grade",
            "positive_nodes": "Positive lymph nodes",
            "progesterone_fmol": "Progesterone receptor, fmol/l",
            "oestrogen_fmol": "Oestrogen receptor, fmol/l"}
FACTORS = {"Age": ("age", [50], ["Under 50", "50 and over"]), "Menopause": "menopause",
           "Tumour size": ("tumour_size_mm", [21, 51], ["20 mm or less", "21 to 50 mm", "Over 50 mm"]),
           "Tumour grade": "tumour_grade",
           "Positive nodes": ("positive_nodes", [4, 10], ["1 to 3", "4 to 9", "10 or more"]),
           "Progesterone receptor": ("progesterone_fmol", [20], ["Under 20 fmol", "20 fmol or more"]),
           "Oestrogen receptor": ("oestrogen_fmol", [20], ["Under 20 fmol", "20 fmol or more"])}

# A made-up flow, clearly labelled as such, to show the CONSORT drawing and its checks.
EXAMPLE_FLOW = {
    "assessed": 812,
    "excluded": {"Did not meet inclusion criteria": 61, "Declined to take part": 24,
                 "Other reasons": 7},
    "randomised": 720,
    "arms": [
        {"name": "Drug A", "allocated": 361,
         "allocation_lines": {"Received allocated treatment": 356, "Did not receive it": 5},
         "followup_lines": {"Lost to follow-up": 9, "Discontinued treatment": 21},
         "analysed": 358, "analysis_lines": {"Excluded from analysis": 3}},
        {"name": "Placebo", "allocated": 359,
         "allocation_lines": {"Received allocated treatment": 357, "Did not receive it": 2},
         "followup_lines": {"Lost to follow-up": 11, "Discontinued treatment": 14},
         "analysed": 356, "analysis_lines": {"Excluded from analysis": 3}},
    ],
}


def show(name, r):
    print(f"  {name:<13} {r['headline']}")
    print(f"  {'':<13} Caliper: {r['badge']}")


def part1():
    print(f"\n== Part 1: trial package on public data -> {OUT}\n")
    g = bs.load_example("gbsg2")
    src = "Data: " + bs.SOURCES["gbsg2"]
    rep = bs.trial_report(
        g, "days", "event", "arm", ARMS, out_dir=os.path.join(OUT, "gbsg2"), baseline=BASELINE,
        covariates=["arm", "age", "menopause", "tumour_size_mm", "tumour_grade",
                    "positive_nodes", "progesterone_fmol", "oestrogen_fmol"],
        cox_options={"ref": {"arm": "No hormone therapy", "menopause": "Pre-menopausal"},
                     "per": {"age": 10, "tumour_size_mm": 10, "progesterone_fmol": 100,
                             "oestrogen_fmol": 100},
                     "labels": {"arm": "Arm", "age": "Age, years", "menopause": "Menopause",
                                "tumour_size_mm": "Tumour size, mm", "tumour_grade": "Tumour grade",
                                "positive_nodes": "Positive lymph nodes",
                                "progesterone_fmol": "Progesterone receptor, fmol",
                                "oestrogen_fmol": "Oestrogen receptor, fmol"}},
        subgroup_factors=FACTORS, short=("None", "HT"), binary_horizon=730,
        binary_label="Recurrence or death within 2 years", time_scale=1 / 365.25,
        time_label="Years since surgery", time_unit="years",
        endpoint="Recurrence-free survival", source=src, study="GBSG2")
    print("GBSG2 breast cancer trial, hormone therapy vs none (686 women)")
    for k, part in rep["parts"].items():
        show(k, part)

    lung = bs.load_example("lung")
    src = "Data: " + bs.SOURCES["lung"]
    print("\nNCCTG lung cancer cohort, women vs men (228 patients)")
    r = bs.km(lung, "days", "event", "sex", order=["Male", "Female"],
              out=os.path.join(OUT, "lung", "km.png"), time_scale=12 / 365.25,
              time_label="Months since enrolment", time_unit="months", endpoint="Overall survival",
              title="NCCTG lung cancer: overall survival by sex", source=src)
    show("km", r)
    r = bs.cox(lung, "days", "event", ["sex", "age", "ecog"], ref={"sex": "Male"},
               per={"age": 10}, labels={"sex": "Sex", "age": "Age, years", "ecog": "ECOG score"},
               out=os.path.join(OUT, "lung", "cox.png"),
               title="NCCTG lung cancer: Cox model", source=src)
    show("cox", r)

    r = bs.consort(EXAMPLE_FLOW, out=os.path.join(OUT, "consort_example.png"),
                   title="Participant flow (illustrative counts, not a real trial)")
    print("\nCONSORT drawing from counts (made-up example)")
    show("consort", r)
    return rep


def part2():
    real = os.environ.get("CALIPER_PROVIDER") not in (None, "", "mock")
    llm = make_llm() if real else BiostatsMockLLM()
    print(f"\n== Part 2: agent loop, model: {llm.name}"
          + (f" / {getattr(llm, 'model', '')}" if real else " (offline; plans are canned, numbers are real)"))

    os.makedirs(OUT, exist_ok=True)
    csv = os.path.join(OUT, "gbsg2.csv")
    bs.load_example("gbsg2").to_csv(csv, index=False)

    # Same synthetic calibration set as the bio demo: the gate learns where to draw the line.
    calib = [(round(0.30 + 0.68 * i / 79, 3), (0.30 + 0.68 * i / 79) >= 0.62 or i % 7 == 0)
             for i in range(80)]
    gate = calibrate(calib, alpha=0.10, delta=0.10)
    agent = CaliperAgent(pack=load_pack("biostats"), llm=llm, judge=BiostatsJudge(llm), gate=gate,
                         executor=Executor(workspace=os.path.join(OUT, "agent")))
    data = [{"path": csv, "label": "GBSG2 trial: arm, days, event (1 = recurrence or death), "
                                   "age, menopause, tumour_size_mm, tumour_grade, positive_nodes, "
                                   "progesterone_fmol, oestrogen_fmol"}]
    for task in ("Compare recurrence-free survival between the two arms (Kaplan-Meier, log-rank).",
                 "Does the effect of hormone therapy differ by subgroup? Make a forest plot."):
        try:
            res = agent.run(task, data)
        except RuntimeError as e:   # e.g. the local model server is not running
            print(f"\nTask     : {task}\nCould not reach the model: {e}")
            return
        print(f"\nTask     : {task}")
        print(f"Tools    : {[s.tool for s in res.steps]}")
        print(f"Answer   : {(res.answer_text or '').splitlines()[0] if res.answer_text else res.answer}")
        print(f"Trust    : {res.trust:.2f}  (gate threshold {gate.tau:.2f})")
        print(f"Decision : {res.decision.upper()}"
              + ("" if res.accepted else "  -> goes to a statistician"))
        for f in (res.answer or {}).get("figures", []):
            print(f"Figure   : {f}")


if __name__ == "__main__":
    part1()
    part2()
    print(f"\nAll figures: {OUT}")
