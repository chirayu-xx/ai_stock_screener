"""A short name for each plan a company has made, whether it is growth, and how much it could change the company.

The words of a call ("Tirupati washing machine capacity addition of 0.3 million units and front-loader launch") are too long
for a card. A free model shortens and weighs them, forty a request; sizes, dates and what became of a plan are never asked
of it, the ledger has them. A name the plan does not bear out is dropped, and the card shows the plan's own words.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from sentiment.outlook import ExtractionError, _post, request_body

NAME_CHARS = 32
OUTPUT_TOKENS = 5_000
TIMEOUT_SECONDS = 150
MOST_UNANSWERED = 0.1
CLOUDFLARE_MODEL = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"

PROMPT = """You prepare the plans of Indian listed companies for a small card. Return JSON only: plans, one for every numbered plan.
name: at most 30 characters, the product or plant first, then its place. Leave out sizes and dates; add nothing the plan does not say.
growth: true when it adds something the company can sell or serve more customers with; false for a software rollout, an agreement \
still to be found, a target or a routine step.
weight: 1 to 5, how much it could change the size of this company: 5 a large new plant or business, 1 a small step."""
_PLAN = {"id": {"type": "integer"}, "name": {"type": "string"}, "growth": {"type": "boolean"}, "weight": {"type": "integer"}}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["plans"], "properties": {"plans": {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": list(_PLAN), "properties": _PLAN}}}}


@dataclass(frozen=True)
class Plans:
    """Some plans to be named: ``(symbol, industry, title, size, due)`` each, a company's together."""

    rows: tuple[tuple[str, str, str, str, str], ...]
    symbol: str = "plans"

    def text(self) -> str:
        said, company = [], None
        for number, (symbol, industry, title, size, due) in enumerate(self.rows, 1):
            if symbol != company:
                said.append(f"Company {symbol} ({industry or 'industry not known'}):")
                company = symbol
            said.append(f"{number}. {title} | {size or 'no size'} | due {due or 'not said'}")
        return "\n".join(said)


def _stems(text: str) -> set[str]:
    return {word[:4] for word in re.findall(r"[a-z]{4,}", text.lower())}


def borne_out(name: str, title: str) -> bool:
    """Whether a name holds only what its plan says: every word of four letters or more begins as one of the plan's, and no number."""
    return 0 < len(name) <= NAME_CHARS and _stems(name) <= _stems(title) and set(re.findall(r"\d+", name)) <= set(re.findall(r"\d+", title))


def answers(reply: Any, asked: Plans) -> dict[int, dict[str, Any]]:
    """What a reply says of each plan, by its place; a name not borne out is left out, the rest of its answer kept."""
    found = {}
    for row in reply.get("plans") or [] if isinstance(reply, dict) else []:
        place = row.get("id", 0) - 1 if isinstance(row, dict) and isinstance(row.get("id"), int) else -1
        if 0 <= place < len(asked.rows) and isinstance(row.get("growth"), bool):
            name, weight = " ".join(str(row.get("name") or "").split()), row.get("weight")
            found[place] = {"name": name if borne_out(name, asked.rows[place][2]) else None, "growth": row["growth"],
                            "weight": min(5, max(1, weight)) if isinstance(weight, int) else 1}
    if len(asked.rows) - len(found) > MOST_UNANSWERED * len(asked.rows):
        raise ExtractionError(f"{len(found)} of {len(asked.rows)} plans were answered")
    return found


def request_names(session, provider, asked: Plans) -> tuple[dict[int, dict[str, Any]], dict[str, Any]]:
    """One of OpenRouter's free models."""
    body = request_body(provider, [{"role": "system", "content": PROMPT}, {"role": "user", "content": asked.text()}],
                        schema=SCHEMA, name="plan_names", max_tokens=OUTPUT_TOKENS)
    reply, usage = _post(session, provider, body, TIMEOUT_SECONDS, retries=0)
    return answers(reply, asked), usage


def ask_cloudflare(session, account: str, token: str, asked: Plans) -> dict[int, dict[str, Any]]:
    """The backup, while every free pool of OpenRouter's is full. Its free allowance is the announcements' too; spent, it refuses."""
    shape = '\nReply with JSON only: {"plans": [{"id": 1, "name": "", "growth": true, "weight": 3}]}'
    response = session.post(f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{CLOUDFLARE_MODEL}", headers={"Authorization": f"Bearer {token}"},
                            json={"messages": [{"role": "system", "content": PROMPT + shape}, {"role": "user", "content": asked.text()}],
                                  "max_tokens": OUTPUT_TOKENS, "temperature": 0}, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    said = response.json()["result"]["response"]
    if isinstance(said, str):
        said = json.loads(found.group(0)) if (found := re.search(r"\{.*\}", said, re.S)) else {}
    return answers(said, asked)
