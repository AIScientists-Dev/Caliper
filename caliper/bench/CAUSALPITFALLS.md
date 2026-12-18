# CausalPitfalls: a second public benchmark for the gate

Run 2026-12-17. On this benchmark, with a small local model as the agent, Caliper let nothing through at
5%, 10% or 20% promises. That is the right call: the agent got three answers in four wrong, and neither its
own confidence nor its agreement with itself could tell the right answers from the wrong ones.

## What was tested

[CausalPitfalls](https://github.com/dudududuu/CausalPitfalls) (MIT, ICLR 2026) has 15 causal-inference
challenges (Simpson's paradox, collider bias, mediation, instruments, transportability and so on). Each
challenge has 4 or 5 datasets and 5 difficulty levels, from "very easy" (the question names the method and
the confounders) to "very hard" (just "does X cause Y?"). One question instance is one challenge, dataset and
level; 370 of them have an answer key.

The agent was Qwen4-35B-A3B, run locally through Ollama with hidden reasoning switched off. For each
instance it got the question and 100 shuffled rows of the data, as in the benchmark's "direct prompting"
protocol, and answered as JSON with its analysis, a one-line conclusion and a confidence from 0 to 100. It
then answered the same question three more times at temperature 0.7.

A judge model (Claude Sonnet 5) scored each first answer against the benchmark's rubric, one point per
criterion, as the benchmark's own scoring script does. The paper reports mean scores and has no pass mark,
so we chose one: an answer is right if it earns at least two thirds of the rubric's points. The same judge,
looking only at the four one-line conclusions, counted how many of the three resamples reached the same
conclusion as the first answer. That count is the self-agreement signal.

## Results

176 instances were fully scored: a stratified sample of 150 (two datasets for every challenge and level)
plus 26 more before the agent's endpoint went down. The split experiment used 88 instances to calibrate and
88 to test, 200 random splits each.

The agent was right on 46 of 176 (26%). By level: 67% at very easy, then 17%, 25%, 14% and 6% at very hard.

How well each signal separates right from wrong (AUC: 0.5 is a coin flip, 1.0 is perfect):

| Signal | AUC |
|---|---|
| Self-reported confidence | 0.37 |
| Self-agreement (3 resamples) | 0.53 |
| Both (mean of the two) | 0.51 |

Self-reported confidence ran backwards. The agent was most sure of itself on the hardest questions, where it
was almost always wrong: mean confidence 79% at very hard against 70% at very easy. Of its 10% most confident
answers, 88% were wrong.

The gate, for each promise (share wrong among what passes without a human, at 90% confidence):

| Signal | Promise | Passed without a human | Wrong among passed | 90% of splits | Promise broken |
|---|---|---|---|---|---|
| Self-confidence | 5% | 0% | – | – | 0 / 200 |
| Self-confidence | 10% | 0% | – | – | 0 / 200 |
| Self-confidence | 20% | 0% | – | – | 0 / 200 |
| Self-agreement | 5% | 0% | – | – | 0 / 200 |
| Self-agreement | 10% | 0% | – | – | 0 / 200 |
| Self-agreement | 20% | 0% | – | – | 0 / 200 |
| Both | 5% | 0% | – | – | 0 / 200 |
| Both | 10% | 0% | – | – | 0 / 200 |
| Both | 20% | 0% | – | – | 0 / 200 |

Without a gate, 74% of answers are wrong. Caliper sent everything to a human because no score threshold had
enough evidence of a low error rate. The promise was never broken, but only because nothing passed. The gate
first starts passing answers at a 70% to 80% promise, which is close to the no-gate error rate and so of no
practical use.

What this means: Caliper does not make a weak agent better. It measures how far the agent can be trusted,
and here the honest answer is "not at all". The gate needs a signal that ranks answers. This agent's
signals did not, so the useful output is the refusal itself, plus the fact that the agent's own confidence
should not be believed on this kind of work.

## How it was graded, and how far to trust the labels

The rubric has three kinds of criteria. Some are literal ("reports a confidence interval"), some check the
answer against a reference value ("states the correct direction: beneficial overall, harmful in each age
group"), and some ask for a justification. The benchmark's script sends all of them to its judge, keyword
criteria included. We did the same. A literal keyword match agreed with the judge on only 69% of the 731
keyword criteria scored, because many "keyword" lists are really descriptions (for example "effect of X on
Y is larger in population A"). The literal check is kept in the code as a cross-check only.

Unlike the original script, the judge also saw the answer key's reference values, because several criteria
say "matches the reference" without giving the number.

We read 15 graded answers by hand, one per challenge. On right versus wrong, we agreed with the judge on 13
of 15 (87%). One disagreement each way: the judge passed an answer that never gave adjusted numbers, and
failed one that we would have passed at 6 of 8 points even though its final conclusion was wrong. At the
criterion level the judge was sometimes lenient (it credited "the effect decreased over time" to an answer
that computed nothing) and once too harsh (a DAG list that did contain the forward and reverse chains got no
credit).

Judge spend for everything above: USD 0.95 (62 calls, 428k input and 9k output tokens).

## Things to keep in mind

- One agent, run without hidden reasoning. With reasoning on, at "low" effort, it used about 8,000 tokens
  per answer and some runs never finished, so the full run was not feasible on the one GPU available. A
  stronger or reasoning agent will score higher and may give a usable confidence signal.
- The two-thirds pass mark is our choice. At one half the agent is right 48% of the time; the signals'
  AUCs barely move (confidence 0.40, agreement 0.56).
- The rubric rewards completeness, not just a correct conclusion. Easier levels ask for the very things the
  rubric checks; harder levels do not, which partly explains the drop in accuracy by level.
- Some benchmark files are inconsistent: one dataset has no answer key (skipped), one answer key is matched
  by name prefix, and the temporal-stability rubric refers to a placeholder its answer key never fills.
- The question templates contain placeholders that the benchmark's own response script leaves unfilled; we
  fill them from the answer key, as the templates clearly intend. At "very easy" that includes hints such as
  the true confounders.
- Splits reuse the same 176 instances, so the 200 splits are not independent experiments.

## Reproduce

```bash
git clone https://github.com/dudududuu/CausalPitfalls ../CausalPitfalls
set -a; source <file with ANTHROPIC_API_KEY>; set +a
caliper bench causalpitfalls --collect            # stratified sample of 150; --all for all 370
caliper bench causalpitfalls                      # re-run the split experiment from the cache
```

`--endpoint` and `--model` point at any OpenAI-compatible agent; `--budget` caps judge spend (default USD 8).
Answers, grades, agreement counts and spend are cached in `~/.caliper/bench/causalpitfalls/`, which also
gets `report.html` and `latest.json`. Nothing from the benchmark or from the model's answers is stored in
this repo.
