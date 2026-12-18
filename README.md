<div align="center">

# Caliper

### Let your AI agents run. Caliper tells you when to look.

<a href="https://caliper.morphmind.ai/open/"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/morphmind-mark-cream.svg"><img src="docs/favicon.svg" alt="MorphMind" height="18" align="absmiddle"></picture>&nbsp;<b>Caliper by MorphMind</b></a>

<a href="https://github.com/AIScientists-Dev/Caliper/releases"><img alt="Latest release" src="https://img.shields.io/github/v/release/AIScientists-Dev/Caliper?style=flat-square&labelColor=1c1a15&color=2f8f57&label=release"></a>
<a href="LICENSE"><img alt="License: Apache 2.0" src="https://img.shields.io/badge/license-Apache%202.0-2f8f57?style=flat-square&labelColor=1c1a15"></a>
<a href="pyproject.toml"><img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-2f8f57?style=flat-square&labelColor=1c1a15"></a>
<a href="tests/"><img alt="Tests passing" src="https://img.shields.io/badge/tests-passing-2f8f57?style=flat-square&labelColor=1c1a15"></a>
<a href="https://github.com/AIScientists-Dev/Caliper/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/AIScientists-Dev/Caliper?style=flat-square&labelColor=1c1a15&color=47433a&logo=github&logoColor=ece9e0"></a>
<a href="#status"><img alt="Status: research preview" src="https://img.shields.io/badge/status-research%20preview-6a6558?style=flat-square&labelColor=1c1a15"></a><br>
<a href="docs/LOCAL.md"><img alt="Local-first, no cloud" src="https://img.shields.io/badge/local--first-no%20cloud-47433a?style=flat-square&labelColor=1c1a15"></a>
<a href="#try-it-in-60-seconds"><img alt="Works with Claude Code" src="https://img.shields.io/badge/works%20with-Claude%20Code-47433a?style=flat-square&labelColor=1c1a15"></a>
<a href="#try-it-in-60-seconds"><img alt="Works with Codex" src="https://img.shields.io/badge/works%20with-Codex-47433a?style=flat-square&labelColor=1c1a15"></a>
<a href="docs/LOCAL.md"><img alt="Local models: Ollama" src="https://img.shields.io/badge/local%20models-Ollama-47433a?style=flat-square&labelColor=1c1a15"></a>

Chinese: [README.zh-CN.md](README.zh-CN.md)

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

**For you if** you run Claude Code or Codex for hours a day and lose time checking on them;
you run local models on private data (a lab, a clinic, a company) and need a record of when a
person checked the work; or you already let agents work on their own and want to know how
often that goes wrong. If you want an agent that does the work, use Claude Code or Codex, and
add Caliper next to it.

## Try it in 60 seconds

```bash
git clone https://github.com/AIScientists-Dev/Caliper && cd Caliper
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
caliper console --demo     # invented jobs, for a first look
caliper console            # your own Claude Code and Codex jobs
caliper doctor             # optional: which local judge model fits this machine
```

A page opens in your browser at `127.0.0.1`. Your agents' jobs sit in four groups: waiting
for your answer, check this, running, and finished. On the right is the dial. You need Python
3.9 or later and nothing else: no cloud account, no API key, and nothing installed into your
agents (Caliper reads their own log files). The core is rules and statistics on the Python
standard library. An optional local judge model, such as Qwen4 in Ollama, makes stage names,
unclear replies and lessons sharper; see [docs/LOCAL.md](docs/LOCAL.md).

<p align="center"><img src="docs/img/console-top.png" alt="Caliper console with demo data: two agents waiting for an answer and one job to check. On the right, the dial is set to bring the user in on about 1 job in 10, shown as level L4 Calibrated; in the last 7 days 18 of 190 jobs brought the user in, and of the 172 that ran on their own, 15 were later found wrong." width="860"></p>
<p align="center"><sub>Demo data (invented jobs). <code>caliper console --demo</code> shows the same screen.</sub></p>

## Autopilot levels

<p align="center"><img src="docs/img/levels.png" alt="Autopilot levels for AI agents. L0 Manual: every step comes to you. L1 Suggest: you approve each change. L2 Supervised: you watch it work. L3 Conditional: its questions and the risky steps it flags come to you. L4 Calibrated: about 1 job in 10 comes to you and its error rate is shown. L5 Full: not offered. Caliper's dial covers L2 to L4. Publishing, deleting outside temp folders, force-pushing, deleting cloud resources and installers from the internet always come to you, at every level." width="900"></p>

| Level | The agent on its own | What still comes to you |
|---|---|---|
| **L2 Supervised** | Works while you watch | Anything unusual; you look in often |
| **L3 Conditional** | Finishes jobs inside set limits | Its questions, risky steps, and the jobs Caliper flags |
| **L4 Calibrated** | Most jobs, end to end | About 1 job in 10 or 20, the ones most likely wrong, plus the measured error rate of the rest |

L0 (you do the work) and L1 (you approve every edit) are below the dial. L5 is left out on
purpose: publishing, deleting outside temp folders, force-pushing, deleting cloud resources
and running downloaded installers always come to you, whatever the dial says. Why L4 is not
"auto-approve everything", with an example for every level: [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md).

## The dial

One setting: how often you want to be pulled in, from every job to 1 in 20. The agent asking
you, you stepping in, and Caliper flagging a finished job all count against it; Caliper flags
only with what is left. You never need to click: your next message labels the job ("thanks"
means fine, "no, redo it" means not right), and an agent waiting for your answer is not
counted as an error. The statistics (a small logistic score, adaptive conformal control,
prequential error rates) are in [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md).

## See it work

<table>
<tr>
<td width="60%"><a href="docs/img/console-check.png"><img src="docs/img/console-check.png" alt="A finished Claude Code job flagged for checking: its four stages, the last one, publishing, in red, with the reason in one line and two buttons, Yes it's fine and No, not right."></a></td>
<td valign="middle"><b>Coding agents</b>. Claude Code and Codex jobs in one place: what waits for you, what to check and why, what ran alone. Live today.<br><br><code>caliper console --demo</code></td>
</tr>
<tr>
<td><a href="docs/packs/rnaseq.md"><img src="docs/img/rnaseq-hero.gif" alt="A real run of the Caliper chat page on the airway RNA-seq data: the question, the plan, then the answer with its gene table, volcano plot, heatmap and confidence score."></a></td>
<td valign="middle"><b>Genomics: RNA-seq</b>. Pick your data and ask in plain words. DESeq2 runs on your own machine, and every answer carries a confidence score; answers below your bar go to a person. Prototype.<br><br><a href="docs/packs/rnaseq.md">RNA-seq pack: screens, install, a hand-checked run</a></td>
</tr>
<tr>
<td><a href="docs/packs/biostats.md"><img src="docs/img/biostats_km.png" alt="Kaplan-Meier plot from the biostats pack on the GBSG2 breast cancer trial: hormone therapy vs none, number at risk, hazard ratio 0.69, badge OK to use."></a></td>
<td valign="middle"><b>Clinical statistics</b>. Survival, Cox, subgroups and Table 1, each marked "OK to use" or "statistician should review", with the reason. Prototype.<br><br><a href="docs/packs/biostats.md">Biostats pack: screens, install, checks against R</a></td>
</tr>
</table>

More packs (ChIP-seq, hardware design, lab instruments): [docs/packs](docs/packs/README.md).

## Benchmarks

The question each benchmark asks: you promise "at most X% wrong among the work that passes
without a person". Does Caliper keep that promise, and how much work does it let through?
Each set is split at random into half for calibration and half for testing, 200 times.

- **[Omninvent Bench](https://github.com/omninvent/omninvent-open)** (Apache-2.0): 213 hardware
  device designs, 160 with one planted fault and 53 unusual but correct ones. The agent's job is
  to say whether a design is faulty.
- **[CausalPitfalls](https://github.com/dudududuu/CausalPitfalls)** (MIT, ICLR 2026): causal-inference
  questions with real data (Simpson's paradox, collider bias, mediation and 12 more), graded
  against the benchmark's own rubric.
- **RNA-seq hand check**: eight questions about the public `airway` dataset, each answer checked
  by hand against DESeq2. Small, and not split; details in [docs/packs/rnaseq.md](docs/packs/rnaseq.md#a-real-run-checked-by-hand).

|  | **Omninvent Bench** | **CausalPitfalls** | **RNA-seq hand check** |
|---|---|---|---|
| Field | Hardware design | Causal inference | Genomics |
| Items | 213 designs | 176 questions | 8 questions |
| Agent under test | GPT-6.3 Astra (Codex), one run | Qwen4 35B-A3B, local in Ollama | Qwen4 35B-A3B, local in Ollama |
| Wrong with no gate | 11.3% | 74% | 3 of 8 not answered properly |
| At a 10% promise: let through without a person | 64% | 0% | 5 of 8 (a fixed confidence bar, not a promise) |
| Wrong among those | 3.2% (1.4% to 4.3% in 80% of splits) | none passed | 0 of 5 |
| Splits that broke the promise | 3 of 200 | 0 of 200 | one run, no splits |
| What it shows | Caliper let through every design the agent flagged with a named fault and sent every "all clear" to a person. What passed was wrong about 3 times in 100, against 11 with no gate. | The agent was wrong three times in four, and its confidence ran backwards: it was surest on the hardest questions. Caliper let nothing through. It refused rather than pass bad work. | The three bad answers (two with no answer, one with a false statement) went to a person. One small test, not a benchmark. |

<p align="center"><img src="docs/img/bench-promise.png" alt="Omninvent Bench, 213 designs, 200 splits. Left: share let through without a person at a promised maximum error of 1, 2, 5, 10 and 20 percent: none, none, 4, 64 and 98 percent. Right: actual error among those: none passed, none passed, 5.2, 3.2 and 11.0 percent, against the promise and against 11.3 percent with no gate." width="860"></p>

At 1% and 2% there are too few labelled designs to let anything through, so everything goes to a
person. At 5% very little passes and the error sits just above the promise (5.2%), so treat that
row as weak. The full per-promise tables are in
[docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md#benchmark-details) and
[caliper/bench/CAUSALPITFALLS.md](caliper/bench/CAUSALPITFALLS.md), with the caveats.

Reproduce (each writes an HTML report to `~/.caliper/bench/`):

```bash
git clone https://github.com/omninvent/omninvent-open ../omninvent-open
caliper bench omninvent                       # under a second, no model calls

git clone https://github.com/dudududuu/CausalPitfalls ../CausalPitfalls
caliper bench causalpitfalls --collect        # asks your agent (--endpoint, --model; default a local
                                              # Ollama Qwen4) and a judge model (ANTHROPIC_API_KEY)
caliper bench causalpitfalls                  # re-run the splits from the cache
```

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
ChIP-seq and biostatistics packs. Coming: the other domain packs and hands-free mode.
More: [how it works](docs/HOW-IT-WORKS.md) · [local and lab setup](docs/LOCAL.md) ·
[architecture](docs/DEVELOPERS.md).

## License

Apache License 2.0, see [`LICENSE`](LICENSE). Caliper is an independent, clean-room
implementation; it reuses no third-party code verbatim. Prior art is credited in
[`NOTICE`](NOTICE). Underlying domain tools carry their own licenses.
