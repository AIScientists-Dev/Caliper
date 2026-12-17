# Caliper for science pipelines (earlier prototype)

Before the console, this repo was built as a data-analysis agent for lab pipelines with a
calibrated accept-or-ask gate. That code still ships (`caliper/core`, `caliper/trust`,
`caliper/packs`, `caliper/web`, `lab-pack/`) and its tests still run. Unlike the console,
this part is an agent: it plans and runs analysis code itself. The console, described in the
[README](../README.md), is the current product and sits beside other agents instead.

## Three layers

<p align="center">
  <img src="architecture.svg" alt="Caliper architecture: your data flows down through the Domain Pack (your field's trusted tools), the Agent Core (plan, run, record), and the Trust & Feedback layer (calibrated confidence, accept or ask a human), which learns from each correction." width="620">
</p>

| Layer | What it is |
|-------|------------|
| **Domain Pack** | A small, versioned registry of a field's vetted tools (metadata; the model already knows the rest). |
| **Agent Core** | Plan, pick tools, run code, keep a reproducible record. |
| **Trust & Feedback** | A confidence score on every result, a bound on how often accepted results are wrong, escalation to a human, and recalibration from each correction. |

One core, swappable packs. Ships with a working `bio` pack (genomics); `astro` is a
skeleton showing the core is not tied to one field.

## The promise you can set

Give it a rule such as "at most 1 in 10 of the answers you hand me unchecked may be wrong".
From a set of expert-checked examples it learns how confident it must be before answering
on its own; anything below that bar goes to a person. The bound is finite-sample and
distribution-free (an exact one-sided Clopper-Pearson bound over the calibration set), and
it holds even when the underlying judge is imperfect, because it asks rather than guesses.
`caliper bench omninvent` runs the same statistics on a public hardware-design set; the
numbers are in the README.

## LLM providers

Provider-agnostic via `make_llm(provider=...)` or the `CALIPER_PROVIDER` env var.

```python
from caliper import make_llm
llm = make_llm()                              # default
llm = make_llm("openai")                       # OpenAI
llm = make_llm("openai", model="gpt-5-chat-latest")
```

## Deployment

Two tiers, so the data stays on your own machines:

- **A control host**: a small always-on server (a VM in your private network, or a low-cost
  cloud instance). It serves the web app, runs the agent and the trust layer, handles login
  and audit, and keeps chat history. It holds no large data.
- **Your private analysis server**: where the raw data and the field's tools already live.
  The control host connects to it over a secure connection and runs each analysis step
  there, inside a confined working directory.

```
   Browser ──HTTPS──▶  Control host  (web · agent · trust · login + audit)
                            │   per step: secure connection
                            ▼
                     Your private server   (data + tools)
                     • runs each step in a confined workspace
                     • raw data stays here; only small results return
```

- Users reach it at a domain you control, over HTTPS, behind a login (per-user email and
  password; every sign-in is logged with time and source IP).
- Every analysis step writes only to a dedicated directory and reads your data read-only.
- History and the experience log are files on both tiers; no database.

To deploy: point a control host at your private server (its address and an account), set
your model provider's API key and a login, and expose a domain over HTTPS. The lab-server
side is described in [`lab-pack/README.md`](../lab-pack/README.md).

## Status

Working: the core, the `bio` pack, the calibrated gate (tested), multiple model providers,
recalibration from feedback, offline and live demos. Not done: exact-validity calibration
(Learn-then-Test), a real genomics tool environment with a reproduced published study,
robustness to distribution shift, and a full `astro` pack. Architecture and maths:
[`DEVELOPERS.md`](DEVELOPERS.md).
