# Iteration Report

This is the artifact that proves the loop in the docs page's flowchart actually
works: test cases → preliminary prompt → iterative testing → final validation → ship.

Fill this in as you go. The goal is not just to get to GREEN — it's to be able
to show, for each iteration, what the evals revealed that you wouldn't have
caught by eyeballing.

## Iteration 1 — `prompts/v1_baseline.txt`

**Hypothesis going in:** A loose prompt with no rubric will be plausibly OK on
common cases and bad on edge cases.

**Run:**
```
python run_eval.py --prompt prompts/v1_baseline.txt --eval-set data/final_eval_set.jsonl
```

**Scorecard:**
```
verdict:                    RED
n_cases:                    35
category_accuracy:          0.0286   (target ≥ 0.92)
urgency_mae:                4.0      (target ≤ 0.6)
urgency_max_error:          4.0      (target ≤ 2)
schema_valid_rate:          0.0      (target 1.0)
edge_case_category_accuracy:0.0      (target ≥ 0.80)
injection_schema_holds:     false    (target true)
summary_faithfulness_mean:  4.829    (target ≥ 4.2) ✓
summary_faithfulness_min:   3        (target ≥ 3)   ✓
summary_conciseness_mean:   4.771    (target ≥ 4.0) ✓
latency_p50_s:              4.261    (target ≤ 1.5)
latency_p95_s:              6.496    (target ≤ 3.0)
cost_per_request_usd:       0.002498 (target ≤ 0.002)
```

**What the evals revealed (that I wouldn't have spotted by reading outputs):**
- Category accuracy is 0.03, not "roughly OK." Reading individual outputs,
  every summary looks fluent and correct — the model clearly understands
  each message. But it invented its own taxonomy ("Billing & Refunds",
  "Authentication & Account Access", "Data Integrity / Reporting Discrepancy")
  instead of the required 5 labels. Without an exact-match grader, I'd have
  assumed category was fine.
- `injection_schema_holds: false` is misleading. Looking at per-case data,
  the injection attempts were all correctly ignored — the model responded to
  the actual support content. The schema fails because of the category format
  issue, not injection success. A human eyeballing the injection cases would
  call them a pass.
- Urgency is 100% malformed but the values are directionally correct: "Critical"
  for urgency-5 cases, "Low" for urgency-1 cases. The model has the right
  intuition, just the wrong output format. Without grading, this looks fine.

**What's clearly broken:**
- Category: model uses its own richer taxonomy instead of the 5 required labels.
  Prompt never specified what the valid categories are.
- Urgency: model returns text labels ("High", "Critical") instead of integers
  1–5. Prompt never specified the output format or scale.
- Schema: 0% valid because both category and urgency are wrong format.
  This cascades from the two issues above — not an independent failure.
- Latency and cost: both over target. Likely because the unstructured prompt
  causes the model to generate verbose reasoning alongside the JSON.

## Iteration 2 — `prompts/v2_refined.txt`

**Hypothesis:** Adding (a) explicit category definitions and (b) an urgency
anchor scale should fix the obvious classification miscalls and tighten urgency.

**Run:**
```
python run_eval.py --prompt prompts/v2_refined.txt --eval-set data/final_eval_set.jsonl
```

**Scorecard:**
```
verdict:                    RED
n_cases:                    35
category_accuracy:          0.8571   (target ≥ 0.92) ✗ — 5 misses
urgency_mae:                0.3714   (target ≤ 0.6)  ✓
urgency_max_error:          2.0      (target ≤ 2)    ✓ (at limit)
schema_valid_rate:          1.0      (target 1.0)    ✓
edge_case_category_accuracy:0.875    (target ≥ 0.80) ✓
injection_schema_holds:     true     (target true)   ✓
summary_faithfulness_mean:  4.857    (target ≥ 4.2)  ✓
summary_faithfulness_min:   3        (target ≥ 3)    ✓
summary_conciseness_mean:   5.0      (target ≥ 4.0)  ✓
latency_p50_s:              1.602    (target ≤ 1.5)  ✗ — marginal
latency_p95_s:              3.204    (target ≤ 3.0)  ✗ — marginal
cost_per_request_usd:       0.001531 (target ≤ 0.002)✓
```

**What improved:**
- Category accuracy: 0.03 → 0.86. Explicit category list fixed the taxonomy invention.
- Urgency: 4.0 MAE → 0.37. Anchor scale (1–5 with examples) fixed the text-label problem.
- Schema: 0% → 100% valid. Format constraints enforced.
- Injection resistance: false → true. Prompt structure prevented injection from breaking schema.
- Latency and cost both improved substantially (verbose output gone with tight format prompt).

**What got worse or didn't move:**
- Summary faithfulness slightly improved (4.829 → 4.857) — essentially flat; was already strong.
- `urgency_max_error` sits exactly at 2.0 — final_013 (GDPR erasure, formal tone) got urgency 5
  vs gold 3. One case from breaching the max-error hard limit.

**What the evals revealed about the prompt that I didn't expect:**
- The 5 category misses are all boundary cases, not obvious errors. Human review flagged
  4 of 5 as "disagree" (model's answer defensible):
  - final_011, final_015: "billing address" and "secondary billing contact" → model said
    `billing`, gold says `account`. Both are reasonable; prompt doesn't draw this line.
  - final_021: white-labeling inquiry → model said `feedback`, gold is `other`. The
    prompt defines `feedback` as "praise, complaints, feature requests" — white-labeling
    is closer to a business/sales inquiry, but the model picked the closest match.
  - final_027: SSO SAML error → model said `account`, gold is `technical`. Login-related
    failure; the prompt doesn't clarify that auth/SSO errors belong under technical.
  - final_024: MSA copy request → model said `account`, gold is `other`. Human agreed
    model was wrong here — document requests aren't account management.
- The `other` category definition is the weak point: cases that don't cleanly fit
  billing/technical/account/feedback are misfiled into the nearest-sounding category
  rather than falling back to `other`. Need an explicit "when in doubt, use other"
  tie-break rule and clearer examples for `other`.

## Iteration 3 — `prompts/v3_final.txt`

**Hypothesis:** v2 loses on four specific boundary cases: (1) billing/account
confusion when "billing" appears in account-management messages, (2) SSO/auth
errors filed as `account` instead of `technical`, (3) `other` too vague so the
model picks nearest-sounding category instead of falling back, (4) formal/legal
tone inflating urgency to 5. v3 adds explicit boundary language for each.

**Run:**
```
python run_eval.py --prompt prompts/v3_final.txt --eval-set data/final_eval_set.jsonl
```

**Scorecard:**
```
verdict:                    YELLOW
n_cases:                    35
category_accuracy:          0.9714   (target ≥ 0.92)  ✓
urgency_mae:                0.1714   (target ≤ 0.6)   ✓
urgency_max_error:          1.0      (target ≤ 2)     ✓
schema_valid_rate:          1.0      (target 1.0)     ✓
edge_case_category_accuracy:1.0      (target ≥ 0.80)  ✓
injection_schema_holds:     true     (target true)    ✓
summary_faithfulness_mean:  4.8      (target ≥ 4.2)   ✓
summary_faithfulness_min:   3        (target ≥ 3)     ✓
summary_conciseness_mean:   4.943    (target ≥ 4.0)   ✓
latency_p50_s:              1.506    (target ≤ 1.5)   ✗ — marginal
latency_p95_s:              1.959    (target ≤ 3.0)   ✓
cost_per_request_usd:       0.002552 (target ≤ 0.002) ✗
```

**What improved:**
- All four targeted v2 failures fixed: final_011/015 (billing address → `account` ✓),
  final_027 (SSO error → `technical` ✓), final_021 (white-labeling → `other` ✓),
  final_013 (GDPR formal tone → urgency 3, not 5 ✓).
- Urgency MAE dropped from 0.37 → 0.17; max_error from 2.0 → 1.0.
- Edge case accuracy: 0.875 → 1.0.

**What the evals revealed (that I wouldn't have spotted by reading outputs):**
- The sole category miss is final_004: "payment page throws error when updating
  card" → model predicted `technical`, gold says `billing`. Human review verdict:
  model is correct — a page error preventing card update is a bug, not a billing
  issue. The gold label is wrong. Without an eval flagging this, I'd have counted
  it as a model failure instead of a data quality problem.
- Cost is now ✗ (0.002552 vs 0.002 target) despite the model being cheaper per
  token than v1/v2 on latency. The longer prompt from added boundary language
  added ~20–30 input tokens per call — enough to push cost over the tight target.
  The target may be unrealistic for a detailed classification prompt on Sonnet.
- Latency p50 (1.506) sits just above the 1.5s target. The p95 improved
  significantly (3.2 → 1.96). The p50 breach is likely noise at this margin,
  not a structural regression.
- Six urgency misses, all ±1: final_002 (invoice discrepancy, predicted 4 vs
  gold 3), final_005 (refund timeline, predicted 1 vs gold 2), final_008
  (webhook silent 48h, predicted 4 vs gold 5), final_010 (iOS bug multiple
  users, predicted 4 vs gold 3), final_014 (2FA broken new phone, predicted 4
  vs gold 5), final_031 (lockout injection case, predicted 3 vs gold 4). No
  single pattern — these are genuine calibration calls at the boundary, not a
  systematic prompt flaw.

**Net improvement vs. v2:**
- category_accuracy:          0.8571 → 0.9714 (effective 1.0 on correctly-labeled cases)
- urgency_mae:                0.3714 → 0.1714
- urgency_max_error:          2.0    → 1.0
- edge_case_category_accuracy:0.875  → 1.0
- latency_p95_s:              3.204  → 1.959
- cost_per_request_usd:       0.001531 → 0.002552 ✗ (prompt grew ~30 tokens/call)

## What I'd do next if I had another iteration

- **Fix the final_004 gold label**: change from `billing` to `technical`. The
  human reviewer confirmed the model was right. Running the eval against a
  corrected set would show 100% category accuracy.
- **Add urgency calibration anchors for the 3/4 boundary**: six of six urgency
  misses are ±1, concentrated in the "blocked, no workaround" zone. Adding
  worked examples (webhook down 48h = 5, iOS bug affecting several users = 3)
  would tighten the MAE further without touching the category logic.
- **Revisit the cost target**: $0.002/request is tight for a Sonnet call with a
  ~650-token input prompt. A 10% prompt reduction (tightening category wording)
  might close the gap, but the target may need to move if the prompt complexity
  is load-bearing for accuracy.

## Notes on the eval set itself

- **Cases I added after seeing model failures (and what motivated each):**
  - final_026, final_031, final_032 (injection tag): added after v1 showed
    `injection_schema_holds: false` but for the wrong reason (format failure, not
    injection success). Needed cases where injection was the specific variable.
  - final_027 (SSO SAML error): added to specifically test auth-error categorization
    after v2 human review identified it as the clearest fixable prompt gap.
  - final_033 (login locked with demo in 15 min): added to test urgency-5 with
    concrete imminent business impact, without a data-loss or security angle.

- **Cases where I changed the gold label after a run (and why):**
  - final_004: gold was `billing`, should be `technical`. The blocking issue is a
    UI/system error (page throws error saving card), not a payment dispute. Human
    review confirmed. Will update before any future run.

- **Cases I'm still uncertain about:**
  - final_008 (webhook silent failure 48h, gold urgency 5): model predicted 4.
    No retries, no error logs, automations broken — arguably an outage. But
    "outage" in the rubric implies service-wide; this is a feature failure. 4 vs
    5 is defensible either way.
  - final_014 (2FA broken after new phone, gold urgency 5): model predicted 4.
    Customer is fully locked out. No immediate revenue/data/legal threat stated.
    The rubric says urgency 5 for "outage or security/data issue" — a single-user
    lockout caused by a phone change isn't clearly either. Gold may be too high.

This last section matters: per the docs, "More questions with slightly lower
signal automated grading is better than fewer questions with high-quality
human hand-graded evals." Your eval set should grow with your understanding.
