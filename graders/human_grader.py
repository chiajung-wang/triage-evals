"""
Human grading CLI — for spot-checking, not for primary grading.

Per the docs: human grading is "Most flexible and high quality, but slow and
expensive. Avoid if possible."

The smart use of human time is to look ONLY at cases where the automated
graders disagree with each other or look weird. This script loads a results
file, finds the suspicious cases, and walks you through them one at a time.

Usage:
    python graders/human_grader.py results/v2_refined__seed_eval_set.json

Heuristics for "suspicious":
  - urgency absolute error == 2 or more (big miss)
  - faithfulness score <= 2 (potential hallucination — investigate)
  - schema_valid == 0 (schema broken — likely an injection success)
  - category wrong AND faithfulness >= 4 (model wrote a coherent summary
    of the wrong thing — interesting failure mode)
"""

import json
import sys
from pathlib import Path


def find_suspicious_cases(results: list[dict]) -> list[dict]:
    suspicious = []
    for r in results:
        codes = r.get("code_grades", {})
        llm = r.get("llm_grades", {})

        urgency_err = codes.get("urgency", {}).get("score", 0)
        faith_score = (llm.get("faithfulness") or {}).get("score") or 5
        schema_ok = codes.get("schema", {}).get("score", 1.0)
        category_ok = codes.get("category", {}).get("score", 1.0)

        reasons = []
        if urgency_err >= 2:
            reasons.append(f"urgency off by {urgency_err}")
        if faith_score <= 2:
            reasons.append(f"faithfulness {faith_score}")
        if schema_ok < 1.0:
            reasons.append("schema invalid")
        if category_ok < 1.0 and faith_score >= 4:
            reasons.append("wrong category but coherent summary")

        if reasons:
            r["_suspicious_reasons"] = reasons
            suspicious.append(r)

    return suspicious


def main(results_path: Path) -> None:
    payload = json.loads(results_path.read_text(encoding="utf-8"))
    results = payload["per_case"]
    suspicious = find_suspicious_cases(results)

    print(f"\n{len(suspicious)} suspicious cases out of {len(results)} total.\n")

    if not suspicious:
        print("Nothing to review. The automated graders agree across the board.")
        return

    notes: list[dict] = []
    for i, case in enumerate(suspicious, 1):
        print("=" * 70)
        print(f"Case {i} of {len(suspicious)} — id={case['id']}")
        print(f"Why flagged: {', '.join(case['_suspicious_reasons'])}")
        print(f"\nMessage:\n  {case['message']}")
        print(f"\nGold:")
        print(f"  category={case['gold_category']}, urgency={case['gold_urgency']}")
        print(f"\nPredicted:")
        pred = case.get("prediction", {})
        print(f"  category={pred.get('category')}, urgency={pred.get('urgency')}")
        print(f"  summary: {pred.get('summary')}")

        verdict = input("\n[a]gree with auto-grade  [d]isagree  [s]kip  [q]uit > ").strip().lower()
        if verdict == "q":
            break
        comment = input("note (optional, press enter to skip): ").strip()
        notes.append({
            "id": case["id"],
            "verdict": verdict,
            "auto_flags": case["_suspicious_reasons"],
            "note": comment,
        })

    out = results_path.with_suffix(".human_review.json")
    out.write_text(json.dumps(notes, indent=2, ensure_ascii=False))
    print(f"\nSaved {len(notes)} review notes to {out}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: python graders/human_grader.py <results_file.json>", file=sys.stderr)
        sys.exit(1)
    main(Path(sys.argv[1]))
