# Biostats pack

Clinical-trial analyses that run on your own machine and say, in plain words, when a
statistician should look before a number is used.

| Tool | What it computes | What it checks |
|---|---|---|
| `km` | Kaplan-Meier curves per arm with a number-at-risk table, medians with 95% CIs, survival at chosen times, log-rank test, and (two arms) the Cox hazard ratio | fewer than 10 events in an arm; rows dropped for missing values; whether the gap between arms changes over time (proportional-hazards test) |
| `cox` | Cox model: hazard ratio, 95% CI and p for every term; concordance | events per model term (under 10 is unstable); share of patients dropped for missing values; per-term proportional-hazards test; very wide intervals |
| `compare_arms` | Binary outcome: rates with Wilson CIs, risk difference (Newcombe), risk ratio, odds ratio, chi-square or Fisher. Continuous: Welch difference in means plus a rank test | arms under 30 patients; small expected cells (switches to Fisher); patients dropped because follow-up ended before the cut-off; t-test and rank test disagreeing |
| `subgroups` | Treatment hazard ratio inside each subgroup; interaction test per factor (likelihood ratio) with Holm correction; forest plot | many factors tested without a plan (states the chance of a false alarm); an interaction that does not survive correction; subgroups with fewer than 10 events in an arm |
| `table1` | Baseline table by arm as HTML and PNG: mean (SD) or median [IQR], n (%), missing counts, standardised mean differences; no p-values (CONSORT) | variables missing for over 10% of patients; arm differences above 0.2 SMD, larger than randomisation usually produces |
| `consort` | CONSORT-style flow diagram from counts | counts that do not add up; more than 20% lost in an arm; loss differing between arms by more than 10 points; allocated patients not analysed |
| `trial_report` | All of the above in one folder, with one merged verdict | |

Every function returns `{"tool", "headline", "result", "facts", "verdict", "badge", "figures"}`.
`verdict["status"]` is `ok` or `review`. Inside an agent step, `emit(result)` prints the
`CALIPER_RESULT:` line. `BiostatsJudge` (in `agent.py`) caps the trust score at 0.35 when
a tool flagged `review`. So a model cannot argue the gate past a failed check, and those
results always go to a person.

## Install

```bash
pip install -e ".[biostats]"              # lifelines, statsmodels, matplotlib, pandas, scipy
caliper pack install biostats --yes       # optional: its own env with the same, plus R + survival
caliper pack doctor biostats
python examples/biostats_demo.py          # offline; figures in ./caliper_workspace/biostats_demo
```

## Checked against published results

Both datasets ship with lifelines (MIT); nothing is vendored here.

| Dataset | Quantity | Ours | Reference |
|---|---|---|---|
| NCCTG lung (228) | HR women vs men | 0.588 (0.424–0.816), p 0.0015 | R `coxph(Surv(time,status)~sex, lung)`: 0.588 (0.424–0.816) |
| | log-rank | chi-sq 10.33, p 0.0013 | R `survdiff`: 10.3, p 0.001 |
| | median survival | men 270 d, women 426 d | R `survfit`: 270, 426 |
| | adjusted HRs (age, sex, ECOG) | 1.011, 0.575, 1.590 | R `coxph`: 1.011, 0.575, 1.590 |
| GBSG2 (686) | HR hormone therapy | 0.695 (0.544–0.888) | R `coxph(Surv(time,cens)~horTh, GBSG2)`: 0.695 |
| | log-rank | chi-sq 8.56, p 0.003 | R `survdiff`: 8.6, p 0.003 |
| | adjusted HR, 8 factors | 0.707 (0.55–0.91) | about 0.7 (Sauerbrei & Royston 1999) |

These are pinned in `tests/test_biostats.py`.

What the checks flag on GBSG2, and why that is right:
- Table 1: the arms differ by 0.6 SMD on age and menopause (76% vs 48% post-menopausal).
  Randomisation of arms this size almost never does that. It fits accounts of the trial
  design saying premenopausal women were, from December 1986, no longer randomised to
  tamoxifen (not yet checked against the original paper). Either way the gate is right to
  say: check how patients were allocated, and adjust.
- Cox: grade III vs I fails the proportional-hazards test (p = 0.015).
- Subgroups: 7 factors, about a 30% chance of at least one false "difference"; the
  progesterone-receptor interaction (p = 0.03) is gone after Holm correction (0.21); two
  subgroups have fewer than 10 events in an arm.
- Two-arm 2-year rate: 63 patients (9%) had to be dropped because follow-up ended before
  2 years.

The Kaplan-Meier comparison passes. In the demo's agent loop it is auto-accepted, and the
subgroup analysis is sent to a person.

## Not done / doubtful

- The R cross-check (`r-survival` in the env) is only reachable from agent steps; there is no
  automatic Python-vs-R comparison yet.
- The proportional-hazards test uses lifelines' rank transform; R's `cox.zph` defaults to
  the KM transform, so p-values can differ slightly from R's.
- Mixed models and power/sample size are not in this pack yet.
- The SMD threshold (0.2) and event thresholds (10) are conventions, not laws; change
  them at the top of each module.

---

## Ready-to-paste README section (English)

```markdown
## For clinical statisticians

Give it a trial table (one row per patient: arm, follow-up time, event, baseline
characteristics) and ask in plain words. It produces what a trial report needs: Table 1,
Kaplan-Meier curves with the number at risk, log-rank test, Cox hazard ratios, two-arm
comparison, subgroup forest plot and a CONSORT flow diagram. Next to each result is a
verdict: "OK to use" or "Statistician should review", with the reason. Reasons include
the proportional-hazards assumption failing, too few events, many subgroups tested without
correction, or arms that differ more than randomisation usually produces. Results flagged
for review always go to a person.

Everything runs on your machine with open-source tools (lifelines, statsmodels, R survival).
Numbers are checked against R's survival package on public trial data: NCCTG lung, women
vs men, hazard ratio 0.588, the same as R.

    pip install -e ".[biostats]"
    caliper pack install biostats --yes     # optional: own env with R + survival, no admin rights
    python examples/biostats_demo.py        # offline demo on the public GBSG2 breast cancer trial

![Kaplan-Meier with number at risk](docs/img/biostats_km.png)
![Subgroup forest plot, flagged for review](docs/img/biostats_forest.png)
```

## 可直接粘贴的 README 段落（中文）

```markdown
## 给临床统计师

给它一张试验数据表（每位患者一行：组别、随访时间、是否发生事件、基线特征），用平常的话提问。
它会做出一份试验报告需要的东西：基线表（Table 1）、带风险人数表的 Kaplan-Meier 曲线、
log-rank 检验、Cox 风险比、两组疗效比较、亚组森林图和 CONSORT 流程图。每个结果旁边都有
一个结论："可以直接用"，或者"需要统计师复核"，并写明原因。原因包括比例风险假设不成立、
事件数太少、做了很多亚组却没有校正，或者两组的差别大于随机分组通常会出现的程度。
被标出需要复核的结果一律交给人看。

全部在你自己的机器上运行，只用开源工具（lifelines、statsmodels、R 的 survival 包）。
数字已经在公开试验数据上和 R 的 survival 包核对过：NCCTG 肺癌数据里女性对男性的风险比
是 0.588，和 R 的结果一致。

    pip install -e ".[biostats]"
    caliper pack install biostats --yes     # 可选：独立环境，含 R 和 survival，不需要管理员权限
    python examples/biostats_demo.py        # 离线演示，用公开的 GBSG2 乳腺癌试验数据

![带风险人数表的 Kaplan-Meier 曲线](docs/img/biostats_km.png)
![亚组森林图，被标为需要复核](docs/img/biostats_forest.png)
```

The image paths assume the figures are copied from `caliper_workspace/biostats_demo/gbsg2/`
(`km.png`, `forest.png`) into `docs/img/` under those names.
