# Eval-Driven Prompt Optimizer for Customer Support Triage

A small, runnable project that exercises every stage of the
[Define success criteria and build evaluations](https://platform.claude.com/docs/en/test-and-evaluate/develop-tests)
guide against one realistic task: triaging incoming customer support messages.

The classifier takes one message and emits:

- **category** — `billing` / `technical` / `account` / `feedback` / `other`
- **urgency** — integer 1–5
- **summary** — one short sentence

These three outputs let us practice the three grading methods the doc covers:
exact match (category), numeric tolerance / MAE (urgency), and LLM-as-judge
on a Likert rubric (summary). All against the same eval set, so prompt changes
get scored holistically.

## Project layout

```
triage-evals/
├── README.md                  ← you are here
├── success_criteria.md        ← SMART criteria, multidimensional scorecard
├── REPORT.md                  ← write-up of three prompt iterations (you fill in)
├── requirements.txt
├── .env.example
├── prompts/
│   ├── v1_baseline.txt        ← deliberately under-specified
│   ├── v2_refined.txt         ← addresses what v1 evals expose
│   └── v3_final.txt           ← addresses what v2 evals expose
├── data/
│   ├── seed_eval_set.jsonl    ← 25 hand-written cases incl. edge cases
│   ├── expanded_eval_set.jsonl← Claude-generated cases (~200)
│   └── final_eval_set.jsonl   ← 35 curated cases used for all three runs
├── utils/
│   └── expand_eval_set.py     ← uses Claude to grow it to ~200
├── graders/
│   ├── code_grader.py         ← exact match + urgency MAE
│   ├── llm_grader.py          ← Likert summary judge w/ rubric + reasoning
│   └── human_grader.py        ← CLI for spot-checking disagreements
├── run_eval.py                ← runs a prompt vs. eval set, writes scorecard
└── results/                   ← scorecards land here as JSON
```

## Quickstart

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # then put your real key in .env
python run_eval.py --prompt prompts/v1_baseline.txt --eval-set data/seed_eval_set.jsonl
```

The first run will produce `results/v1_baseline__seed_eval_set.json` with
per-case grades and an aggregate scorecard. Open it, see what's broken,
edit `prompts/v2_refined.txt`, run again, diff. That diff is the loop the
doc's flowchart describes.

## Results summary

Three prompt iterations against 35 curated cases (`data/final_eval_set.jsonl`):

| Prompt       | Verdict | Category acc. | Urgency MAE | Schema valid |
|--------------|---------|---------------|-------------|--------------|
| v1_baseline  | RED     | 0.03          | 4.0         | 0%           |
| v2_refined   | RED     | 0.86          | 0.37        | 100%         |
| v3_final     | YELLOW  | 0.97          | 0.17        | 100%         |

v1 failed on format (invented taxonomy, text urgency labels). v2 fixed format
but missed 5 boundary cases. v3 fixed all of them; the one remaining category
miss is a gold label error confirmed by human review. YELLOW is ops-only:
cost ($0.00255 vs $0.002 target) and latency p50 (1.51s vs 1.5s target) — both
marginal. Full analysis in `REPORT.md`.

## How this maps to the docs page

| Section of the doc                | Where it lives in this repo                    |
|-----------------------------------|------------------------------------------------|
| Define success criteria (SMART)   | `success_criteria.md`                          |
| Multidimensional criteria          | scorecard in `run_eval.py` aggregates 5 axes   |
| Task-specific evals + edge cases  | hand-authored cases in `data/seed_eval_set.jsonl` |
| Volume over quality, Claude-assisted expansion | `utils/expand_eval_set.py`       |
| Code-based grading                 | `graders/code_grader.py`                       |
| LLM-based grading (rubric, reasoning, enum output) | `graders/llm_grader.py`     |
| Human grading for disagreements    | `graders/human_grader.py`                      |
| Iterative refinement               | `prompts/v1` → `v2` → `v3` + `REPORT.md`       |
