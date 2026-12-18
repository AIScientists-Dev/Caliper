# Biostatistics pack: clinical trials

[Back to the README](../../README.md) · [All packs](README.md)

Give it a trial table (one row per patient: arm, follow-up time, event, baseline
characteristics) and ask in plain words. It produces what a trial report needs: Table 1,
Kaplan-Meier curves with the number at risk, log-rank test, Cox hazard ratios, two-arm
comparison, subgroup forest plot and a CONSORT flow diagram. Next to each result is a
verdict: "OK to use" or "Statistician should review", with the reason. Reasons include
the proportional-hazards assumption failing, too few events, many subgroups tested without
correction, or arms that differ more than randomisation usually produces. Results flagged
for review always go to a person: a model cannot talk the gate past a failed check.

<p align="center"><img src="../img/biostats-hero.gif" alt="The chat page on the GBSG2 breast cancer trial: a Kaplan-Meier question answered and marked OK to use, then a subgroup question flagged for a statistician with its forest plot." width="900"></p>

## What it looks like

Both screens are from real runs in the chat page on the public GBSG2 trial (686 women), with
Qwen4 35B-A3B in Ollama on one NVIDIA L40S GPU, on 2026-12-17.

**Survival by arm: OK to use.** Kaplan-Meier curves with the number at risk, the log-rank
test and the hazard ratio, and the checks it passed.

<p align="center"><img src="../img/biostats-km-ok.png" alt="A Kaplan-Meier answer for hormone therapy vs none, with its verdict OK to use." width="900"></p>

**Subgroups: statistician should review.** Seven factors tested, so a false "difference" is
likely somewhere; the one interaction that looks significant does not survive correction.
The page says so and sends it to a person.

<p align="center"><img src="../img/biostats-subgroups-review.png" alt="A subgroup forest plot flagged for a statistician, with the reasons in plain words." width="900"></p>

## Install

Everything runs on your machine with open-source tools (lifelines, statsmodels, R survival).

```bash
pip install -e ".[biostats]"
caliper pack install biostats --yes     # optional: own env with R + survival, 0.6 GB download, no admin rights
python examples/biostats_demo.py        # offline demo on the public GBSG2 breast cancer trial
CALIPER_PACK=biostats CALIPER_PROVIDER=local CALIPER_DATA_ROOT=~/my-trial caliper-web   # the chat page
```

## Checked against R

Numbers are checked against R's survival package on public trial data: NCCTG lung, women
vs men, hazard ratio 0.588, the same as R. The full comparison table and what each check
flags on GBSG2 are in the [pack's own notes](../../caliper/packs/biostats/README.md).

![Kaplan-Meier with number at risk](../img/biostats_km.png)
![Subgroup forest plot, flagged for review](../img/biostats_forest.png)

Both figures come from a real run of `examples/biostats_demo.py` on the public GBSG2 trial
data (686 women), drawn by the pack's own code; no language model is involved in them.
