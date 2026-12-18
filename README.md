<div align="center">

# Caliper

### Let your AI agents run. Caliper tells you when to look.

[![License](https://img.shields.io/badge/license-Apache%202.0-2f8f57.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)](pyproject.toml)
[![Tests](https://img.shields.io/badge/tests-passing-brightgreen.svg)](tests/)
[![Status](https://img.shields.io/badge/status-research%20preview-orange.svg)](#status)

[中文说明](README.zh-CN.md)

</div>

Caliper is not an agent. It sits beside the coding agents you already use, reads their logs on
your computer, and decides which of their jobs you should check. You choose how often you
want to be pulled in, say 1 job in 10. Caliper picks the jobs most likely to be wrong and
shows how often the ones it let through turned out wrong.

Think of a car. Your agent is the engine: the skill and the autonomy come from it. Caliper is
the autopilot level (L2 to L4 of [six levels](#autopilot-levels), set on one dial) and the driver-attention light on the
dashboard: when to let the agent run, when to pull you in, and what that costs.

| What Caliper is | What Caliper is not |
|---|---|
| A layer beside your agents that watches their jobs, read-only | Not an agent. It writes no code, runs no commands and does none of the work |
| It decides which finished jobs need your eyes, within a share you set | Not auto-approve and not a blocker. Approving and blocking stay with your agent's own permission settings; Caliper makes sure risky actions, such as publishing, are always shown to you |
| It shows the error rate of the jobs that ran without you | Not a cloud service. Caliper sends nothing anywhere (your agent's own model may still be in the cloud; for private data, run a local one) |

**Works with today:** Claude Code · Codex CLI and the Codex desktop app · local models run
through Codex CLI (`codex --oss`, or any OpenAI-compatible provider; not yet tested end to end).
**Planned:** other personal agents, as they open an interface.

**For you if**

- you run Claude Code or Codex for hours a day and lose time checking on them;
- you run local models on private data (a lab, a clinic, a company) and need a record of
  when a person checked the work;
- you already let agents work on their own and want to know how often that goes wrong.

If you want an agent that does the work, use Claude Code or Codex. Add Caliper next to it.

**What it needs**

- Your agents as they are. Nothing is installed into them; Caliper reads their own log
  files (`~/.claude/projects`, `~/.codex/sessions`).
- Python 3.9 or later. The core uses no language model at all: rules and statistics,
  Python standard library only.
- Optional: a local judge model behind any OpenAI-compatible endpoint. Ollama with Qwen4 is
  the recommended setup; `caliper doctor` picks the size for your memory
  ([table below](#local-judge-which-model-for-which-machine)). With it, stage names, unclear
  replies and lessons get sharper. Without it, Caliper works on its rules.
- No cloud account and no API key. The console calls no cloud service.

**Try it in 60 seconds**

```bash
git clone https://github.com/AIScientists-Dev/Caliper && cd Caliper
pip install -e .
caliper console --demo     # invented jobs, for a first look
caliper console            # your own Claude Code and Codex jobs
caliper doctor             # optional: which local judge model fits this machine
```

A page opens in your browser at `127.0.0.1`. Your agents' jobs sit in four groups:
waiting for your answer, check this, running, and finished. On the right is the dial (how
often to bring you in) and, after a few days, how many of the jobs that ran on their own you
later called wrong.

<p align="center"><img src="docs/img/console-top.png" alt="Caliper console with demo data: two agents waiting for an answer and one job to check. On the right, the dial is set to bring the user in on about 1 job in 10, shown as level L4 Calibrated; in the last 7 days 18 of 190 jobs brought the user in, and of the 172 that ran on their own, 15 were later found wrong." width="860"></p>
<p align="center"><sub>Demo data (invented jobs). <code>caliper console --demo</code> shows the same screen.</sub></p>

<p align="center"><img src="docs/img/levels.png" alt="Autopilot levels for AI agents. L0 Manual: every step comes to you. L1 Suggest: you approve each change. L2 Supervised: you watch it work. L3 Conditional: its questions and the risky steps it flags come to you. L4 Calibrated: about 1 job in 10 comes to you and its error rate is shown. L5 Full: not offered. Caliper's dial covers L2 to L4. Publishing, deleting outside temp folders, force-pushing, deleting cloud resources and installers from the internet always come to you, at every level." width="900"></p>

## Autopilot levels

| Level | The agent on its own | What still comes to you | Example |
|---|---|---|---|
| **L0 Manual** | Nothing, or answers questions | Every step: you do the work | A test fails. You read the trace and fix it yourself. |
| **L1 Suggest** | Proposes each change | Every edit and every command, one by one | The agent proposes a fix for the failing test; you approve each edit and each test run. |
| **L2 Supervised** | Works while you watch | Anything unusual; you look in often | The agent edits your website while you keep the preview open and stop it when it drifts. |
| **L3 Conditional** | Finishes jobs inside set limits | Its questions, risky steps, and the jobs Caliper flags | The agent runs a data analysis in its project folder and comes back only to ask which outlier rule you want. |
| **L4 Calibrated** | Most jobs, end to end | About 1 job in 10 or 20, the ones most likely wrong, plus the measured error rate of the rest | A day of mixed jobs (fixing tests, site edits, a data clean-up): you look at roughly one in ten and see how many of the others you later called wrong. |
| **L5 Full** | Everything | Nothing | Not offered. |

**L5 is left out on purpose.** Some actions cannot be taken back, so they are always shown
to you, at every level and whatever the dial says (Caliper does not block them; blocking stays
with your agent's permission settings): publishing, deleting folders outside temp
and build directories, force-pushing over GitHub, deleting cloud resources, and running
installers downloaded from the internet. For lab instruments (pack coming), a run on the
real machine is planned to come to you the same way.

**L4 is not "auto-approve everything".** Auto-approve never stops and never tells you how
often it was wrong. L4 has three things auto-approve lacks:

1. **A stated budget.** You say "bring me in on about 1 job in 10". Caliper adjusts itself
   as you work so the long-run share stays at that number.
2. **A ranked choice.** The jobs that come to you are the ones it scores most likely to be
   wrong, not a random sample and not the noisiest.
3. **A price you can see.** Of the jobs it ran without you, how many you later called wrong,
   with a 90% interval, per agent and kind of work. If that number is too high for you, turn
   the dial up.

## The dial

One setting: how often you want to be pulled in. The stops are every job, 1 in 3, 1 in 5,
1 in 10 and 1 in 20. Every job is L2; 1 in 3 and 1 in 5 are L3; 1 in 10 and 1 in 20 are L4.
The console shows the level next to the dial.

Three things pull you into a job, and all of them count against the dial: the agent stops
to ask you something, you step in yourself (stop it, or write while it is working), or
Caliper flags a finished job for checking. Questions and interruptions happen anyway, so
they use the budget first. Caliper flags only with what is left. If questions,
interruptions and the always-ask rules alone go over your setting, the screen says so.

**No clicking needed.** Your next message labels the job: moving on or thanks means fine;
"no", "wrong", "不对", "重做" or stopping the agent means not right.

**Waiting for your answer is not an error.** When an agent stops with "Shall I publish?"
or "要我上线吗？", the job goes to its own section, with the question in one line. Your reply
is an answer, not feedback; the job is judged by how it ends afterwards.

### How it works, for the statistically minded

- **Unit: the job.** One request and the agent's work until it hands back, split into 3
  to 7 stages from the agent's own task list or plan, or from its steps. You see the stages
  and their health, never a yes/no per shell command.
- **Score.** A small logistic regression over the job: agent and model, kind of work
  (code, website, writing, data, setup), stages, files, failures and whether they were
  fixed, duration, project, and lessons from past corrections. Standard library only.
- **Control.** Caliper flags the top r of recent jobs and adapts r online, in the style of
  adaptive conformal inference (Gibbs and Candès, 2021), so the long-run share of jobs that
  pull you in tracks your setting even as your work changes.
- **Measurement.** The error rate among jobs that ran alone is measured prequentially: each
  job is judged only by what came before it, so the number is not fitted to itself. The 90%
  interval is shown beside it.

## Learns from your corrections, and checks the lesson actually helps

When you tell an agent it got something wrong, Caliper keeps that as a lesson: a one-line
rule and, where it can, a small check (a pattern matched against the job's own commands,
changed files or final message; no code is executed). A lesson first runs silently on new
and past jobs. Only if the jobs it fires on really do turn out wrong more often is it kept;
then it flags matching jobs and adds to their score. Lessons that catch nothing are
retired. Kept lessons can be shown as a proposed addition to the project's `AGENTS.md` or
`CLAUDE.md`, as a diff you apply yourself; Caliper never writes those files. Lessons live
in `~/.caliper/lessons/`. With a local model running, corrections become sharper rules and
checks; without one they stay as notes.

## Local first

- Reads `~/.claude/projects/**.jsonl` and Codex (`~/.codex/sessions`, the desktop app's
  thread table) read-only. Nothing is uploaded. Keys and tokens are redacted before
  anything is kept or shown.
- Writes only to `~/.caliper/`: your clicks and settings, derived job records (counts,
  categories, labels, at most an 80-character redacted quote of your reply), lessons.
- The console uses no cloud tokens. An optional local judge model (any OpenAI-compatible
  server) names stages and reads unclear replies; it is asked only when the agent's own
  plan is missing.

## Local judge: which model for which machine

`caliper doctor` reads your memory and suggests a tier (edit `caliper/console/model_tiers.json`).

| Memory | Model | Download |
|---|---|---|
| up to 16 GB | `qwen3:4b-instruct` or `qwen3:8b` | 2.6 or 5.2 GB |
| 24 to 40 GB | `qwen3:14b` | 9 GB |
| 48 to 63 GB | `qwen3:30b-instruct` | 19 GB |
| 64 to 127 GB | `qwen4:35b-a3b` (q4_K_M) | 37 GB |
| 128 GB and up | `qwen4:35b-a3b-bf16` | 114 GB |
| a cluster | DeepSeek or another model behind any OpenAI-compatible URL | |

Qwen4 needs Ollama today; vLLM and Transformers do not load `qwen4_moe` yet (checked
2026-12-17). Without any model, Caliper runs on its rules.

With a model running, re-read your history once so the learner uses judged labels:

```bash
CALIPER_JUDGE_URL=http://127.0.0.1:11434/v1 CALIPER_JUDGE_MODEL=qwen4:35b-a3b \
  python -m caliper.console.rejudge --days 60
```

It classifies each request into a fixed kind of work, decides whether a message you sent
mid-job really stepped in (a correction, a stop, a refused permission) or was a side note or
a queued request, and turns your corrections into lessons with regex checks, each tested only
on jobs that came after it. Answers are cached under `~/.caliper/console/`; if the model goes
away, calls fail fast and the console falls back to its rules.

## Domain packs

| Pack | Status |
|---|---|
| Coding agents (Claude Code, Codex CLI and desktop app) | Live |
| Genomics: RNA-seq (`caliper pack install rnaseq`), ChIP-seq (`chipseq`) | Research prototype, see [For biologists](#for-biologists) |
| Hardware design (Omninvent) | Benchmark below; console pack coming |
| Biostatistics: survival, Cox, subgroups, Table 1 (`biostats`) | Research prototype, see [For clinical statisticians](#for-clinical-statisticians) |
| Lab instruments (Opentrons, SiLA 2) | Coming |
| Other personal agents | Coming, as they open an interface |

## Benchmarks

Hardware design, public Omninvent set, 2026-12-17, 213 designs, one run of one system,
200 random calibration/test splits. Without Caliper, 11.3% of designs are wrong. Each row
asks for "at most this share wrong among the designs let through without a human".

| Promise | Let through without a human | Wrong among those | Splits where the promise broke |
|---|---|---|---|
| 5% | 4% | 5.2% | 8 of 200 |
| 10% | 64% | 3.2% | 3 of 200 |
| 20% | 98% | 11.0% | 0 of 200 |

At 1% and 2% there are too few labels to let anything through. Caveats: one system, one run, 213 items. The 5% row is weak: it lets very little through
and slightly exceeds 5% on average. `caliper bench omninvent` reproduces it.

## Coming: hands-free mode

When an agent asks something low-risk, Caliper would answer "go ahead with your
recommended option" for you. It is off. Under each question one click ("Yes, auto-answer
next time" / "No, I want to decide") teaches it which questions you are happy to hand
over; questions that would publish, send or delete are never answered for you. A Claude
Code Stop hook stub is in `caliper/hooks/claude_code_stop.py` with install instructions;
Caliper never installs it.

## Using it in a lab

Caliper runs on the machine where your agents run, so data that must stay inside the lab
stays there. The same setup works for a lab server with a local model:

- Run the agent (Codex CLI with a local model, or Claude Code) on the lab machine, and run
  `caliper console` there too.
- Run the judge model locally as well: `caliper doctor` reads the machine's memory and
  suggests a Qwen tier, from a laptop up to a 128 GB workstation, or any OpenAI-compatible
  server you already run (vLLM, LM Studio, a DeepSeek cluster).
- Every job keeps a record under `~/.caliper/`: whether it brought a person in, and how they
  judged it. Keys and tokens are redacted before anything is kept.
- Packs for lab work are listed under [Domain packs](#domain-packs). RNA-seq, ChIP-seq and
  biostatistics install today (next sections); lab instruments (Opentrons, SiLA 2) are coming.

This repo also holds an earlier research prototype from before the console: a data-analysis
agent for genomics pipelines with a calibrated accept-or-ask gate, a web app and a lab-server
pack. It is described in [`docs/SCIENCE.md`](docs/SCIENCE.md).

## For biologists

Point it at your data (a count matrix, or reads plus a reference genome) and ask in plain words. The agent
plans the steps, runs standard tools (Salmon, DESeq2, edgeR, MACS2, bedtools), and hands
back a table, a figure and a confidence score; results below your bar go to a person
instead of being reported as fact. Today it covers RNA-seq differential expression and
ChIP-seq peak calling. It is a research prototype, tested only on small real projects.

You need Linux or a Mac, and either a local model (Ollama, vLLM or LM Studio; your data
never leaves the machine) or an Anthropic or OpenAI API key.

```bash
pip install -e ".[web]"
caliper pack install rnaseq --yes   # the tools in their own environment, 0.9 GB download, 5 GB on disk, no admin rights
caliper pack doctor rnaseq          # checks each tool runs
caliper doctor                      # which local model fits this machine; then: ollama pull <it>
CALIPER_PROVIDER=local CALIPER_DATA_ROOT=~/my-data caliper-web   # chat page at 127.0.0.1:8000
```

`caliper pack install` needs micromamba, mamba or conda; if none is there it prints the
one-line command to get micromamba. To run it on your own server with our help, start a free
pilot at https://caliper.morphmind.ai/#pilot .

### A real run

![caliper pack install rnaseq, then the tool check](docs/img/rnaseq-pack-install.gif)

A real `caliper pack install rnaseq` on a rented Linux server (2026-12-17): 903 MB downloaded,
51 seconds, all 12 tools answer. Shortened for the GIF: one in 25 "Linking" lines is shown.

![The chat page answering a question about the airway data](docs/img/rnaseq-chat.gif)

The chat page during a real run: the question, the plan, the DESeq2 step, then the answer with
its confidence score and figures. Model: Qwen4 35B-A3B in Ollama on the same server (one
NVIDIA L40S GPU). The run took about 2 minutes 20 seconds; the GIF skips the waiting.

<img src="docs/img/rnaseq-volcano.png" width="49%" alt="Volcano plot, dexamethasone vs untreated"> <img src="docs/img/rnaseq-heatmap.png" width="40%" alt="Heatmap of the top 20 genes">

The volcano plot and heatmap the agent drew in that run, with the pack's plotting helpers. It
compared treated with untreated samples without accounting for which donor each came from
(DESeq2 design `~ dex`), and said so in its answer. Its counts match DESeq2 run by hand on the
same design: 2,694 genes at adjusted p < 0.05, 475 up and 397 down at least two-fold.

**How often was it right?** Eight questions about the same data, one run each, checked against
DESeq2 run by hand. The confidence bar is the demo setting from `examples/bio_demo.py`
(0.62), not one learned from a lab's own reviews.

| Question | Right? | Gate |
|---|---|---|
| Which genes change most? Volcano plot | Numbers right (4,000 genes with donor accounted for), but genes shown as Ensembl IDs, not names | Let through |
| How many samples, which groups? | Right: 8 samples, 4 donors, treated and untreated | Let through |
| Is FKBP5 up or down, by how much? | Right: up about 15-fold | Let through |
| Account for donor, heatmap of top 30 | Right | Let through |
| How many genes at adjusted p < 0.05? | No answer: the model's plan could not be read and its retry ran out of reply length | Sent to a person |
| Do samples group by treatment or donor? PCA | No answer: the script crashed and the retry ran out of reply length | Sent to a person |
| Most down-regulated genes | Right | Let through |
| Did dexamethasone kill the cells? | Conclusion right (this data cannot tell), but it wrongly said treatment labels were missing | Sent to a person |

Five of eight were let through and all five were right, though one listed IDs instead of gene
names; the three it could not answer properly went to a person. Earlier runs on the same
questions, before fixes found that day, did worse, and a repeat of the same question can go
differently. Treat this as one small test, not a benchmark.

Data: the `airway` dataset (Himes et al., PLoS ONE 2014, 9:e99625; GEO GSE52778): airway smooth
muscle cells from four donors, with and without dexamethasone. Counts from the Bioconductor
`airway` package (LGPL).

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

```bash
pip install -e ".[biostats]"
caliper pack install biostats --yes     # optional: own env with R + survival, 0.6 GB download, no admin rights
python examples/biostats_demo.py        # offline demo on the public GBSG2 breast cancer trial
```

![Kaplan-Meier with number at risk](docs/img/biostats_km.png)
![Subgroup forest plot, flagged for review](docs/img/biostats_forest.png)

Both figures come from a real run of `examples/biostats_demo.py` on the public GBSG2 trial
data (686 women), drawn by the pack's own code; no language model is involved in them.

## Related work

Adaptive conformal inference (Gibbs and Candès, 2021) for the online control. The lesson
loop follows open work on turning user corrections into reusable rules and keeping only
the ones whose effect is measured: RuleMine, TellOnce / Trace, and Cortex.

## Roadmap

Watch the repo (Watch > Custom > Releases) to hear when each of these ships.

- Answer routine agent questions for you, so fewer jobs need a click.
- Second opinion: send a doubtful result to a stronger model before it comes to you.
- More public benchmarks across fields.
- Self-driving lab: drive lab instruments (liquid handlers, plate readers) through their APIs, with a person brought in at the right moments.
- Other personal AI agents, as they open an interface.

## Status

Research preview. Live: the console for Claude Code and Codex (CLI and desktop app), the
dial, lessons, the optional local judge, and the Omninvent benchmark. Prototype: the RNA-seq,
ChIP-seq and biostatistics packs. Coming: the other domain packs above and hands-free mode. Architecture and the maths: [`docs/DEVELOPERS.md`](docs/DEVELOPERS.md).

## License

Apache License 2.0, see [`LICENSE`](LICENSE). Caliper is an independent, clean-room
implementation; it reuses no third-party code verbatim. Prior art is credited in
[`NOTICE`](NOTICE). Underlying domain tools carry their own licenses.
