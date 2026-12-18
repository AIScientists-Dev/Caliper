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

## What it looks like

Both figures come from a real run of `examples/biostats_demo.py` on the public GBSG2 trial
data (686 women), drawn by the pack's own code; no language model is involved in them. The
badge in the corner is the verdict.

**Survival by arm: OK to use.** Kaplan-Meier curves with the number at risk, the log-rank
test and the hazard ratio. Every check passed.

<p align="center"><img src="../img/biostats_km.png" alt="Kaplan-Meier curves for hormone therapy vs none, with the number at risk, hazard ratio 0.69 and log-rank p 0.003, badge OK to use." width="760"></p>

**Subgroups: statistician should review.** Seven factors were tested, so a false
"difference" is likely somewhere, and the one interaction that looks significant does not
survive correction. The reasons are written under the plot.

<p align="center"><img src="../img/biostats_forest.png" alt="Subgroup forest plot, badge Statistician should review, with three reasons listed under it." width="760"></p>

In the chat page (`CALIPER_PACK=biostats`), a result the tools flagged for review always goes
to a person, whatever the model's confidence.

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
