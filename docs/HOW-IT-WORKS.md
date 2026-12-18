# How Caliper works

[Back to the README](../README.md)

This page has the detail behind the front page: the dial, the statistics, how Caliper learns
from your corrections, hands-free mode, and related work. For running on your own machine or
a lab server, see [LOCAL.md](LOCAL.md).

## The six levels, with examples

| Level | The agent on its own | What still comes to you | Example |
|---|---|---|---|
| **L0 Manual** | Nothing, or answers questions | Every step: you do the work | A test fails. You read the trace and fix it yourself. |
| **L1 Suggest** | Proposes each change | Every edit and every command, one by one | The agent proposes a fix for the failing test; you approve each edit and each test run. |
| **L2 Supervised** | Works while you watch | Anything unusual; you look in often | The agent edits your website while you keep the preview open and stop it when it drifts. |
| **L3 Conditional** | Finishes jobs inside set limits | Its questions, risky steps, and the jobs Caliper flags | The agent runs a data analysis in its project folder and comes back only to ask which outlier rule you want. |
| **L4 Calibrated** | Most jobs, end to end | About 1 job in 10 or 20, the ones most likely wrong, plus the measured error rate of the rest | A day of mixed jobs (fixing tests, site edits, a data clean-up): you look at roughly one in ten and see how many of the others you later called wrong. |
| **L5 Full** | Everything | Nothing | Not offered. |

## L4 is not "auto-approve everything"

Auto-approve never stops and never tells you how often it was wrong. L4 has three things
auto-approve lacks:

1. **A stated budget.** You say "bring me in on about 1 job in 10". Caliper adjusts itself
   as you work so the long-run share stays at that number.
2. **A ranked choice.** The jobs that come to you are the ones it scores most likely to be
   wrong, not a random sample and not the noisiest.
3. **A price you can see.** Of the jobs it ran without you, how many you later called wrong,
   with a 90% interval, per agent and kind of work. If that number is too high for you, turn
   the dial up.

**L5 is left out on purpose.** Some actions cannot be taken back, so they are always shown
to you, at every level and whatever the dial says (Caliper does not block them; blocking stays
with your agent's permission settings): publishing, deleting folders outside temp
and build directories, force-pushing over GitHub, deleting cloud resources, and running
installers downloaded from the internet. For lab instruments (pack coming), a run on the
real machine is planned to come to you the same way.

## The dial

One setting: how often you want to be pulled in. The stops are every job, 1 in 3, 1 in 5,
1 in 10 and 1 in 20. Every job is L2; 1 in 3 and 1 in 5 are L3; 1 in 10 and 1 in 20 are L4.
The console shows the level next to the dial.

<p align="center"><img src="img/console-dial.png" alt="The dial panel of the Caliper console with demo data, at level L4 Calibrated: bring me in on about 1 in 10 jobs; in the last 7 days 18 of 190 jobs brought the user in, and of the 172 that ran on their own, 15 were later found wrong." width="400"></p>

Three things pull you into a job, and all of them count against the dial: the agent stops
to ask you something, you step in yourself (stop it, or write while it is working), or
Caliper flags a finished job for checking. Questions and interruptions happen anyway, so
they use the budget first. Caliper flags only with what is left. If questions,
interruptions and the always-ask rules alone go over your setting, the screen says so.

**No clicking needed.** Your next message labels the job: moving on or thanks means fine;
"no", "wrong", "redo" (and the same in other languages) or stopping the agent means not right.

**Waiting for your answer is not an error.** When an agent stops with "Shall I publish?"
(in any language), the job goes to its own section, with the question in one line. Your
reply is an answer, not feedback; the job is judged by how it ends afterwards.

## The statistics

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

Architecture and the maths in more depth: [DEVELOPERS.md](DEVELOPERS.md).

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

## Coming: hands-free mode

When an agent asks something low-risk, Caliper would answer "go ahead with your
recommended option" for you. It is off. Under each question one click ("Yes, auto-answer
next time" / "No, I want to decide") teaches it which questions you are happy to hand
over; questions that would publish, send or delete are never answered for you. A Claude
Code Stop hook stub is in `caliper/hooks/claude_code_stop.py` with install instructions;
Caliper never installs it.

## Benchmark details

Hardware design, public Omninvent set, 2026-12-17, 213 designs, one run of one system,
200 random calibration/test splits. Without Caliper, 11.3% of designs are wrong. Each row
asks for "at most this share wrong among the designs let through without a human".

| Promise | Let through without a human | Wrong among those | Splits where the promise broke |
|---|---|---|---|
| 5% | 4% | 5.2% | 8 of 200 |
| 10% | 64% | 3.2% | 3 of 200 |
| 20% | 98% | 11.0% | 0 of 200 |

At 1% and 2% there are too few labels to let anything through. Caveats: one system, one
run, 213 items. The 5% row is weak: it lets very little through and slightly exceeds 5% on
average. `caliper bench omninvent` reproduces it.

## Related work

Adaptive conformal inference (Gibbs and Candès, 2021) for the online control. The lesson
loop follows open work on turning user corrections into reusable rules and keeping only
the ones whose effect is measured: RuleMine, TellOnce / Trace, and Cortex.
