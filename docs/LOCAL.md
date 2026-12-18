# Local first: your machine, your lab server

[Back to the README](../README.md)

Caliper runs on the machine where your agents run. This page covers what it reads and writes,
which local judge model to pick for your memory, and how to set it up on a lab server.

## What it reads and writes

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

## Using it in a lab

Data that must stay inside the lab stays there. The same setup works for a lab server with a
local model:

- Run the agent (Codex CLI with a local model, or Claude Code) on the lab machine, and run
  `caliper console` there too.
- Run the judge model locally as well: `caliper doctor` reads the machine's memory and
  suggests a Qwen tier, from a laptop up to a 128 GB workstation, or any OpenAI-compatible
  server you already run (vLLM, LM Studio, a DeepSeek cluster).
- Every job keeps a record under `~/.caliper/`: whether it brought a person in, and how they
  judged it. Keys and tokens are redacted before anything is kept.
- Domain packs for lab work: [RNA-seq and ChIP-seq](packs/rnaseq.md) and
  [biostatistics](packs/biostats.md) install today; lab instruments (Opentrons, SiLA 2) are
  coming. All packs: [packs/README.md](packs/README.md).

This repo also holds an earlier research prototype from before the console: a data-analysis
agent for genomics pipelines with a calibrated accept-or-ask gate, a web app and a lab-server
pack. It is described in [SCIENCE.md](SCIENCE.md); the chat page is in [WEB.md](WEB.md).
