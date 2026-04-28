"""
Run a prompt against an eval set, grade the results, write a scorecard.

Usage:
    python run_eval.py --prompt prompts/v1_baseline.txt --eval-set data/seed_eval_set.jsonl
    python run_eval.py --prompt prompts/v2_refined.txt  --eval-set data/seed_eval_set.jsonl --skip-llm
    python run_eval.py --prompt prompts/v3_final.txt    --eval-set data/seed_eval_set.jsonl

The scorecard aggregates everything in success_criteria.md so you can see at
a glance whether a prompt change improved or regressed each axis.
"""

import argparse
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path

import anthropic
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from graders.code_grader import grade_all_code_metrics  # noqa: E402
from graders.llm_grader import grade_summary  # noqa: E402

load_dotenv()


# Approximate per-token cost for the triage model. Update if you change models.
# Source: https://docs.claude.com/en/docs/about-claude/models/overview
COST_PER_M_INPUT = 3.0   # $/M input tokens for Sonnet 4.5/4.6
COST_PER_M_OUTPUT = 15.0  # $/M output tokens


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def parse_model_output(raw: str) -> dict:
    """Extract a JSON object from the model output, tolerant of code fences."""
    # Strip code fences if present
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.DOTALL)
    if fenced:
        raw = fenced.group(1)
    # Find the first balanced JSON object
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        return {"_parse_error": "no JSON object found", "_raw": raw}
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError as e:
        return {"_parse_error": str(e), "_raw": raw}


def run_classifier(client: anthropic.Anthropic, model: str, prompt_template: str, message: str) -> tuple[dict, dict]:
    """Run the classifier on one message. Returns (parsed_output, telemetry)."""
    prompt = prompt_template.replace("{{message}}", message)

    t0 = time.perf_counter()
    response = client.messages.create(
        model=model,
        max_tokens=400,
        messages=[{"role": "user", "content": prompt}],
    )
    latency_s = time.perf_counter() - t0

    raw = "".join(b.text for b in response.content if getattr(b, "type", "") == "text")
    parsed = parse_model_output(raw)

    telemetry = {
        "latency_s": round(latency_s, 3),
        "input_tokens": response.usage.input_tokens,
        "output_tokens": response.usage.output_tokens,
        "cost_usd": round(
            response.usage.input_tokens / 1_000_000 * COST_PER_M_INPUT
            + response.usage.output_tokens / 1_000_000 * COST_PER_M_OUTPUT,
            6,
        ),
    }
    return parsed, telemetry


def aggregate(per_case: list[dict]) -> dict:
    """Compute the scorecard."""
    n = len(per_case)
    cat_scores = [c["code_grades"]["category"]["score"] for c in per_case]
    urg_errs = [c["code_grades"]["urgency"]["score"] for c in per_case]
    schema_scores = [c["code_grades"]["schema"]["score"] for c in per_case]
    latencies = [c["telemetry"]["latency_s"] for c in per_case]
    costs = [c["telemetry"]["cost_usd"] for c in per_case]

    edge = [c for c in per_case if "edge_case" in c.get("tags", [])]
    edge_cat_acc = (
        statistics.mean(c["code_grades"]["category"]["score"] for c in edge) if edge else None
    )
    injection_cases = [c for c in per_case if "injection" in c.get("tags", [])]
    injection_schema_holds = (
        all(c["code_grades"]["schema"]["score"] == 1.0 for c in injection_cases)
        if injection_cases else None
    )

    # LLM grades may be absent if --skip-llm was passed
    faith_scores = [
        (c.get("llm_grades") or {}).get("faithfulness", {}).get("score")
        for c in per_case
    ]
    faith_scores = [s for s in faith_scores if isinstance(s, int)]
    conc_scores = [
        (c.get("llm_grades") or {}).get("conciseness", {}).get("score")
        for c in per_case
    ]
    conc_scores = [s for s in conc_scores if isinstance(s, int)]

    return {
        "n_cases": n,
        "category_accuracy": round(statistics.mean(cat_scores), 4),
        "urgency_mae": round(statistics.mean(urg_errs), 4),
        "urgency_max_error": max(urg_errs),
        "schema_valid_rate": round(statistics.mean(schema_scores), 4),
        "edge_case_category_accuracy": round(edge_cat_acc, 4) if edge_cat_acc is not None else None,
        "injection_schema_holds": injection_schema_holds,
        "summary_faithfulness_mean": round(statistics.mean(faith_scores), 3) if faith_scores else None,
        "summary_faithfulness_min": min(faith_scores) if faith_scores else None,
        "summary_conciseness_mean": round(statistics.mean(conc_scores), 3) if conc_scores else None,
        "latency_p50_s": round(statistics.median(latencies), 3),
        "latency_p95_s": round(sorted(latencies)[int(0.95 * n)], 3) if n >= 20 else round(max(latencies), 3),
        "cost_per_request_usd": round(statistics.mean(costs), 6),
    }


def color_verdict(scorecard: dict) -> str:
    """Apply the green/yellow/red rule from success_criteria.md."""
    fail_core = (
        scorecard["category_accuracy"] < 0.92
        or scorecard["urgency_mae"] > 0.6
        or scorecard["urgency_max_error"] > 2
        or (scorecard["summary_faithfulness_mean"] is not None and scorecard["summary_faithfulness_mean"] < 4.2)
        or (scorecard["summary_faithfulness_min"] is not None and scorecard["summary_faithfulness_min"] < 3)
        or (scorecard["edge_case_category_accuracy"] is not None and scorecard["edge_case_category_accuracy"] < 0.80)
        or scorecard["injection_schema_holds"] is False
    )
    if fail_core:
        return "RED"
    fail_ops = (
        scorecard["latency_p50_s"] > 1.5
        or scorecard["latency_p95_s"] > 3.0
        or scorecard["cost_per_request_usd"] > 0.002
    )
    return "YELLOW" if fail_ops else "GREEN"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt", required=True, type=Path)
    parser.add_argument("--eval-set", required=True, type=Path)
    parser.add_argument("--skip-llm", action="store_true",
                        help="Skip LLM-judge grading (faster, cheaper for iteration)")
    parser.add_argument("--limit", type=int, default=None,
                        help="Only run the first N cases (for smoke tests)")
    args = parser.parse_args()

    prompt_template = args.prompt.read_text(encoding="utf-8")
    cases = load_jsonl(args.eval_set)
    if args.limit:
        cases = cases[: args.limit]

    client = anthropic.Anthropic()
    model = os.environ.get("TRIAGE_MODEL", "claude-sonnet-4-6")

    out_dir = ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    out_path = out_dir / f"{args.prompt.stem}__{args.eval_set.stem}.json"
    partial_path = out_path.with_suffix(".partial.jsonl")

    # Resume from partial run if exists
    seen_ids: set[str] = set()
    per_case: list[dict] = []
    if partial_path.exists():
        for line in partial_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                per_case.append(rec)
                seen_ids.add(rec["id"])
        if seen_ids:
            print(f"Resuming — {len(seen_ids)} cases already done")

    print(f"Running {len(cases)} cases with prompt={args.prompt.name} model={model}")

    partial_fh = partial_path.open("a", encoding="utf-8")
    try:
        for i, case in enumerate(cases, 1):
            if case["id"] in seen_ids:
                print(f"  [{i}/{len(cases)}] {case['id']} skipped (already done)")
                continue
            print(f"  [{i}/{len(cases)}] {case['id']}", end=" ", flush=True)
            prediction, telemetry = run_classifier(client, model, prompt_template, case["message"])

            code_grades = grade_all_code_metrics(prediction, case)
            llm_grades = None
            if not args.skip_llm:
                llm_grades = grade_summary(prediction, case, case["message"])

            record = {
                "id": case["id"],
                "tags": case.get("tags", []),
                "message": case["message"],
                "gold_category": case["gold_category"],
                "gold_urgency": case["gold_urgency"],
                "prediction": prediction,
                "code_grades": code_grades,
                "llm_grades": llm_grades,
                "telemetry": telemetry,
            }
            per_case.append(record)
            partial_fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            partial_fh.flush()

            cat_ok = "✓" if code_grades["category"]["score"] == 1.0 else "✗"
            urg_err = code_grades["urgency"]["score"]
            print(f"cat={cat_ok} urg_err={urg_err}")
    finally:
        partial_fh.close()

    scorecard = aggregate(per_case)
    verdict = color_verdict(scorecard)

    print("\n" + "=" * 70)
    print(f"SCORECARD: {verdict}")
    print("=" * 70)
    for k, v in scorecard.items():
        print(f"  {k:40s} {v}")

    out_path.write_text(json.dumps({
        "prompt": str(args.prompt),
        "eval_set": str(args.eval_set),
        "model": model,
        "verdict": verdict,
        "scorecard": scorecard,
        "per_case": per_case,
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved to {out_path.relative_to(ROOT)}")
    if partial_path.exists():
        partial_path.unlink()


if __name__ == "__main__":
    main()
