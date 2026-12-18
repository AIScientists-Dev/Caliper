<div align="center">

# Caliper

### Let your AI agents run. Caliper tells you when to look.

[![License](https://img.shields.io/badge/license-Apache%202.0-2f8f57.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)](pyproject.toml)
[![Tests](https://img.shields.io/badge/tests-passing-brightgreen.svg)](tests/)
[![Status](https://img.shields.io/badge/status-research%20preview-orange.svg)](#status)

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
<td><a href="docs/packs/rnaseq.md"><img src="docs/img/rnaseq-hero.gif" alt="The Caliper chat page on the airway RNA-seq data: data picked, a question answered with a volcano plot and heatmap and let through, then another question sent to a person."></a></td>
<td valign="middle"><b>Genomics: RNA-seq</b>. Pick your data, ask in plain words. DESeq2 runs on your own machine; answers below the confidence bar go to a person, with the reason. Prototype.<br><br><a href="docs/packs/rnaseq.md">RNA-seq pack: screens, install, a hand-checked run</a></td>
</tr>
<tr>
<td><a href="docs/packs/biostats.md"><img src="docs/img/biostats-hero.gif" alt="The Caliper chat page on the GBSG2 breast cancer trial: a Kaplan-Meier question answered and marked OK to use, then a subgroup question flagged for a statistician with its forest plot."></a></td>
<td valign="middle"><b>Clinical statistics</b>. Survival, Cox, subgroups and Table 1, each marked "OK to use" or "statistician should review", with the reason. Prototype.<br><br><a href="docs/packs/biostats.md">Biostats pack: screens, install, checks against R</a></td>
</tr>
</table>

More packs (ChIP-seq, hardware design, lab instruments): [docs/packs](docs/packs/README.md).

## Benchmarks

Hardware design, public Omninvent set, 213 designs, 200 random splits. Without Caliper, 11.3%
of designs are wrong. Each row asks for "at most this share wrong among the designs let
through without a human".

| Promise | Let through without a human | Wrong among those | Splits where the promise broke |
|---|---|---|---|
| 5% | 4% | 5.2% | 8 of 200 |
| 10% | 64% | 3.2% | 3 of 200 |
| 20% | 98% | 11.0% | 0 of 200 |

One system, one run; the caveats and how to reproduce it are in
[docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md#benchmark-details).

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
