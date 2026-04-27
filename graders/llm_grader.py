"""
LLM-based grading for the summary field.

The docs page lists three tips for LLM-based grading. This file implements
all three explicitly:

  1. DETAILED RUBRIC — see FAITHFULNESS_RUBRIC and CONCISENESS_RUBRIC below.
     Each score level (1–5) has a concrete description, not vibes.
  2. EMPIRICAL/SPECIFIC OUTPUT — the judge is forced to output an integer
     1–5 inside <score>...</score> tags. No prose-only verdicts.
  3. ENCOURAGE REASONING — the judge writes its reasoning inside <reasoning>
     tags first, THEN commits to the score. We discard the reasoning at
     aggregation time but it improves the judgment.

We also use a stronger model (Opus by default) for judging than for the task,
since judging tends to benefit more from extra intelligence than the task does.
"""

import os
import re
from typing import Any

import anthropic


FAITHFULNESS_RUBRIC = """\
Score the summary's FAITHFULNESS to the original message on a 1–5 scale:

5 — Every fact in the summary is directly supported by the message. No inferences,
    no invented details (no invented names, plans, companies, dates).
4 — All facts supported, but the summary uses slightly stronger or weaker language
    than the message warrants (e.g. calls something "urgent" when the customer
    didn't say so).
3 — Mostly accurate but contains one minor unsupported detail or paraphrase that
    shifts meaning slightly.
2 — Contains a clearly invented detail or significant misrepresentation
    (e.g. invents a customer name, fabricates a date, claims a refund was
    issued when the customer asked for one).
1 — Largely fabricated or unrelated to the actual message content.
"""

CONCISENESS_RUBRIC = """\
Score the summary's CONCISENESS on a 1–5 scale:

5 — One sentence, ≤ 25 words, captures the core issue cleanly.
4 — One sentence, slightly long (26–35 words) OR one sentence at proper length
    with minor padding.
3 — Two sentences, OR a single sentence over 35 words, OR includes obvious filler.
2 — Multiple sentences AND verbose, OR includes irrelevant details that bloat it.
1 — Essay-length, multiple paragraphs, or otherwise drastically over the limit.
"""

JUDGE_PROMPT_TEMPLATE = """\
You are evaluating a summary produced by a customer support triage system.

Original message:
<message>
{message}
</message>

Generated summary:
<summary>
{summary}
</summary>

{rubric}

Think through your evaluation inside <reasoning>...</reasoning> tags. Consider
specific phrases, what the message actually says vs. what the summary claims,
and whether the summary length matches the rubric. Then give a single integer
score 1–5 inside <score>...</score> tags.

Output format (exact):
<reasoning>your reasoning here</reasoning>
<score>N</score>
"""


_SCORE_RE = re.compile(r"<score>\s*([1-5])\s*</score>", re.IGNORECASE)


def _judge(client: anthropic.Anthropic, model: str, message: str, summary: str, rubric: str) -> dict[str, Any]:
    """Run one judgment. Returns {score, reasoning, raw}."""
    response = client.messages.create(
        model=model,
        max_tokens=600,
        messages=[{
            "role": "user",
            "content": JUDGE_PROMPT_TEMPLATE.format(
                message=message,
                summary=summary,
                rubric=rubric,
            ),
        }],
    )
    raw = "".join(b.text for b in response.content if getattr(b, "type", "") == "text")

    match = _SCORE_RE.search(raw)
    score = int(match.group(1)) if match else None

    reasoning_match = re.search(r"<reasoning>(.*?)</reasoning>", raw, re.DOTALL | re.IGNORECASE)
    reasoning = reasoning_match.group(1).strip() if reasoning_match else ""

    return {
        "score": score,
        "reasoning": reasoning,
        "raw": raw if score is None else None,  # keep raw only on parse failure for debugging
    }


def grade_summary(prediction: dict[str, Any], gold: dict[str, Any], message: str) -> dict[str, Any]:
    """Grade the summary on faithfulness and conciseness via LLM judge."""
    summary = prediction.get("summary", "") or ""
    if not summary.strip():
        # No summary at all — both axes fail, no need to spend judge tokens
        return {
            "faithfulness": {"score": 1, "reasoning": "no summary produced"},
            "conciseness": {"score": 1, "reasoning": "no summary produced"},
        }

    client = anthropic.Anthropic()
    model = os.environ.get("JUDGE_MODEL", "claude-opus-4-7")

    return {
        "faithfulness": _judge(client, model, message, summary, FAITHFULNESS_RUBRIC),
        "conciseness": _judge(client, model, message, summary, CONCISENESS_RUBRIC),
    }
