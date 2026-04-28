"""
Use Claude to expand the seed eval set to ~200 cases.

The docs explicitly suggest: "Get Claude to help you generate more from a baseline
set of example test cases." This script does that, with two guardrails:

  1. We feed Claude the *existing* seed cases and ask for variations along axes
     it might not have covered (different industries, message lengths, tones).
  2. We always preserve hand-authored edge cases — Claude generates additional
     "common" cases, not replacements for the deliberately tricky ones.

Output is appended to data/expanded_eval_set.jsonl. Review before trusting.
"""

import json
import os
import sys
from pathlib import Path

import anthropic
from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "data" / "seed_eval_set.jsonl"
OUT = ROOT / "data" / "expanded_eval_set.jsonl"


GENERATION_PROMPT = """You are helping build an evaluation set for a customer support triage classifier.

Below are example labeled cases. Generate {n} NEW cases that:
- Cover the same five categories (billing, technical, account, feedback, other)
- Span urgency levels 1–5 with a realistic distribution (most are 2–3, fewer are 1 or 5)
- Vary in length (one-liners to multi-paragraph), tone (calm, frustrated, formal, casual), and industry context
- Are PLAUSIBLE real messages — not contrived
- Are DIFFERENT from the examples below; do not paraphrase them

For each case, output a JSON object on its own line with these fields:
  id (string, format "gen_NNN" zero-padded to 3 digits — start numbering from {start_id}, incrementing by 1)
  message (string)
  gold_category (one of the five)
  gold_urgency (1–5 integer)
  gold_summary_keywords (3–5 keywords the summary should contain or paraphrase)
  tags (list; 90% of cases should be ["common"], 10% should be ["edge_case"] — so roughly 1 in 10 is an edge case)

Output ONLY JSONL. No code fences. No commentary.

Existing examples:
{examples}
"""


def main(n: int = 50) -> None:
    seed_cases = [json.loads(line) for line in SEED.read_text(encoding="utf-8").splitlines() if line.strip()]
    print(f"seed: {len(seed_cases)} cases loaded from {SEED.relative_to(ROOT)}")
    examples = "\n".join(json.dumps(c, ensure_ascii=False) for c in seed_cases)

    client = anthropic.Anthropic()
    model = os.environ.get("TRIAGE_MODEL", "claude-sonnet-4-6")
    print(f"model: {model}  |  requesting {n} new cases...")

    existing_ids: set[str] = set()
    if OUT.exists():
        for line in OUT.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    existing_ids.add(json.loads(line)["id"])
                except (json.JSONDecodeError, KeyError):
                    pass
    start_id = len(existing_ids) + 1
    if existing_ids:
        print(f"dedup: {len(existing_ids)} existing ids loaded  |  next id: gen_{start_id:03d}")

    new_cases = []
    skipped = 0

    with client.messages.stream(
        model=model,
        max_tokens=8000,
        messages=[{
            "role": "user",
            "content": GENERATION_PROMPT.format(n=n, examples=examples, start_id=start_id),
        }],
    ) as stream:
        chars = 0
        for text_delta in stream.text_stream:
            chars += len(text_delta)
            print(f"\r  receiving... {chars} chars", end="", flush=True)
        text = stream.get_final_text()

    print()  # newline after progress
    for i, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            c = json.loads(line)
            assert c.get("gold_category") in {"billing", "technical", "account", "feedback", "other"}
            assert isinstance(c.get("gold_urgency"), int) and 1 <= c["gold_urgency"] <= 5
            if c["id"] in existing_ids:
                skipped += 1
                print(f"  [dup]  {c['id']}", file=sys.stderr, flush=True)
                continue
            new_cases.append(c)
            print(f"  [{len(new_cases):3d}/{n}] {c['gold_category']} urgency={c['gold_urgency']}  {c['id']}", flush=True)
        except (json.JSONDecodeError, AssertionError) as e:
            skipped += 1
            print(f"  [skip] line {i}: {e}", file=sys.stderr, flush=True)

    with OUT.open("a") as f:
        for c in new_cases:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")

    print(f"\nappended {len(new_cases)} cases to {OUT.relative_to(ROOT)}  (skipped {skipped})")
    print("REVIEW THESE BEFORE TRUSTING THEM AS GOLD LABELS.")


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 50
    main(n)
