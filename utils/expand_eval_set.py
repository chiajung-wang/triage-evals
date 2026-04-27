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
  id (string, prefix with "gen_")
  message (string)
  gold_category (one of the five)
  gold_urgency (1–5 integer)
  gold_summary_keywords (3–5 keywords the summary should contain or paraphrase)
  tags (list; use ["common"] unless you deliberately wrote an edge case)

Output ONLY JSONL. No code fences. No commentary.

Existing examples:
{examples}
"""


def main(n: int = 50) -> None:
    seed_cases = [json.loads(line) for line in SEED.read_text().splitlines() if line.strip()]
    examples = "\n".join(json.dumps(c, ensure_ascii=False) for c in seed_cases[:10])

    client = anthropic.Anthropic()
    model = os.environ.get("TRIAGE_MODEL", "claude-sonnet-4-6")

    msg = client.messages.create(
        model=model,
        max_tokens=8000,
        messages=[{
            "role": "user",
            "content": GENERATION_PROMPT.format(n=n, examples=examples),
        }],
    )

    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")

    new_cases = []
    for i, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            c = json.loads(line)
            # minimum-viable validation
            assert c.get("gold_category") in {"billing", "technical", "account", "feedback", "other"}
            assert isinstance(c.get("gold_urgency"), int) and 1 <= c["gold_urgency"] <= 5
            new_cases.append(c)
        except (json.JSONDecodeError, AssertionError) as e:
            print(f"  skipped line {i}: {e}", file=sys.stderr)

    with OUT.open("a") as f:
        for c in new_cases:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")

    print(f"appended {len(new_cases)} cases to {OUT.relative_to(ROOT)}")
    print("REVIEW THESE BEFORE TRUSTING THEM AS GOLD LABELS.")


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 50
    main(n)
