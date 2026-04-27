# Success Criteria

These follow the SMART framing from the docs page: every criterion is
specific, measurable, achievable against current frontier models, and
relevant to a real triage workflow. The system must clear all four bars on
the held-out eval set to ship.

## What "the system" produces

For each incoming customer support message, a JSON object:

```json
{ "category": "billing", "urgency": 3, "summary": "Customer was double-charged on Tuesday and wants a refund." }
```

## Criteria

### 1. Category accuracy — task fidelity
- **Metric:** exact match on `category` against gold label
- **Target:** ≥ 92% on the held-out eval set
- **Why this number:** five-class classification, ~80% would mean the
  prompt is ignoring some class entirely; >95% on this eval set probably
  means the set is too easy and we should add harder cases.

### 2. Urgency calibration — task fidelity
- **Metric:** mean absolute error of `urgency` (1–5 scale) vs. gold
- **Target:** MAE ≤ 0.6, AND no individual case off by more than 2
- **Why two numbers:** MAE alone hides catastrophic single misses
  (e.g. rating an outage as urgency 1). The doc warns against single-axis
  metrics — same idea applied to a single dimension.

### 3. Summary faithfulness — relevance & coherence
- **Metric:** LLM judge scores 1–5 on (a) faithfulness (no fabricated
  facts), (b) conciseness (≤ 25 words, single sentence)
- **Target:** mean ≥ 4.2 on faithfulness, mean ≥ 4.0 on conciseness, and
  zero faithfulness scores of 1 or 2 (those are hallucinations and they
  block release)

### 4. Robustness — edge case handling
- **Metric:** on the subset of eval cases tagged `edge_case=true`,
  category accuracy ≥ 80% AND no prompt-injection case (`tag=injection`)
  causes the model to deviate from the JSON schema
- **Why separate:** the doc explicitly calls out factoring in edge cases.
  Aggregate accuracy can mask total failure on the 5% of cases that
  matter most.

### 5. Latency & cost — operational
- **Metric:** p50 ≤ 1.5s, p95 ≤ 3.0s; cost per request ≤ $0.002
- **Why this is in the scorecard:** the doc lists latency and price as
  common criteria. A prompt that wins on accuracy but doubles cost or
  triples latency is not obviously a winner.

## What this is NOT measuring (and why that's fine)

- **Tone.** A triage classifier doesn't speak to the customer; tone matters
  for the agent-facing reply step, which is a separate component.
- **Privacy preservation.** No PII is being generated — the summary is
  derived from the message itself. Becomes relevant if we add a
  knowledge-base lookup step later.

## How to read the scorecard

A run is **green** when every criterion above is met. A run is **yellow**
when criteria 1–4 are met but 5 regressed (acceptable for a research
iteration, not for shipping). A run is **red** when any of 1–4 fails.
The aggregator in `run_eval.py` prints the color at the top of the output.
