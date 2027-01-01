"""A short name for each plan a company has made, and whether it is growth.

The words of a call ("Tirupati washing machine capacity addition of 0.3 million units and front-loader launch") are too long
for a card. A model shortens them, forty a request; sizes, dates and what became of a plan are never asked
of it, the ledger has them. A name the plan does not bear out is dropped, and the card shows the plan's own words.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from sentiment.outlook import ExtractionError, _post, request_body

NAME_CHARS = 36
OUTPUT_TOKENS = 5_000
TIMEOUT_SECONDS = 150
MOST_UNANSWERED = 0.1
CLOUDFLARE_MODEL = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
#: Dollars a million tokens, in and out, past the account's free 10,000 neurons a day (which the announcements use).
CLOUDFLARE_PRICE = (0.2933, 2.2529)

PROMPT = """You prepare the plans of Indian listed companies for a small card. Return JSON only: plans, one for every numbered plan.
name: 2 to 5 words and at most 32 characters that tell a reader who has not seen the plan what is being built or launched: \
"Copper recycling plant", never "copper" alone. A plan to get an approval, a certificate or an order is named as that, not as the \
plant it is for. Use only words the plan itself has. Add the place after a comma only when the plan \
names one ("Copper recycling plant, Mandvi"); otherwise no place at all, not even the country. Leave out sizes, dates and the company's own name.
growth: true when it adds something the company can sell or serve more customers with; false for a software rollout, an agreement \
still to be found, a target or a routine step. A plan told by its cost is growth when it names what is built ("Saudi plant, Rs 15 crore"); \
a year's or a programme's spending as a whole, upkeep, or land alone is not."""
_PLAN = {"id": {"type": "integer"}, "name": {"type": "string"}, "growth": {"type": "boolean"}}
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
    """Whether a name says something, and only what its plan says: two words or more, every word of four letters or more begins as one of the plan's, and no number."""
    return " " in name and len(name) <= NAME_CHARS and _stems(name) <= _stems(title) and set(re.findall(r"\d+", name)) <= set(re.findall(r"\d+", title))


def kept(name: str, title: str) -> str | None:
    """As much of a name as its plan bears out: an ending the plan does not say, or has no room for, is cut at its comma."""
    while name and not borne_out(name, title):
        name = name.rpartition(",")[0].strip()
    return name or None


_SPENDING = re.compile(r"\b(?:capex|capital expenditure|spend\w*|investments?|budget|outlay|programme)\b", re.IGNORECASE)


def names_what_is_built(name: str | None) -> bool:
    """Whether the name given to a plan told by its cost says what the money builds: "Saudi plant", not "FY27 capex" or no name.

    The model calls a year's budget growth nearly half the time (11 of 24), but then finds nothing to call it by: with this, 0 of 24,
    and 9 of 15 real projects are kept (31 Dec 2026).
    """
    return bool(name) and not _SPENDING.search(name)


def unnamed(name: Any, symbol: str, title: str) -> str:
    """A name without the company's own in front, which its page need not say (111 of 235 names, 30 Dec 2026), unless the plan
    says it too: a builder's projects are often called by its name."""
    said = " ".join(str(name or "").split())
    if borne_out(said, title):
        return said[:1].upper() + said[1:]
    said = re.sub(rf"^{re.escape(symbol)}\b(?:['’]s\b)?[\s:,-]*", "", said, flags=re.IGNORECASE) or said
    return said[:1].upper() + said[1:]


def answers(reply: Any, asked: Plans) -> dict[int, dict[str, Any]]:
    """What a reply says of each plan, by its place; a name not borne out is left out, the rest of its answer kept."""
    found = {}
    for row in reply.get("plans") or [] if isinstance(reply, dict) else []:
        place = row.get("id", 0) - 1 if isinstance(row, dict) and isinstance(row.get("id"), int) else -1
        if 0 <= place < len(asked.rows) and isinstance(row.get("growth"), bool):
            symbol, _, title, *_ = asked.rows[place]
            found[place] = {"name": kept(unnamed(row.get("name"), symbol, title), title), "growth": row["growth"]}
    if len(asked.rows) - len(found) > MOST_UNANSWERED * len(asked.rows):
        raise ExtractionError(f"{len(found)} of {len(asked.rows)} plans were answered")
    return found


def request_names(session, provider, asked: Plans) -> tuple[dict[int, dict[str, Any]], dict[str, Any]]:
    """One of OpenRouter's free models."""
    body = request_body(provider, [{"role": "system", "content": PROMPT}, {"role": "user", "content": asked.text()}],
                        schema=SCHEMA, name="plan_names", max_tokens=OUTPUT_TOKENS)
    reply, usage = _post(session, provider, body, TIMEOUT_SECONDS, retries=0)
    return answers(reply, asked), usage


def ask_cloudflare(session, account: str, token: str, asked: Plans) -> tuple[dict[int, dict[str, Any]], float]:
    """Cloudflare's model, and what the answer cost in dollars. Always there, where OpenRouter's free pools are often full."""
    shape = '\nReply with JSON only: {"plans": [{"id": 1, "name": "", "growth": true}]}'
    response = session.post(f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{CLOUDFLARE_MODEL}", headers={"Authorization": f"Bearer {token}"},
                            json={"messages": [{"role": "system", "content": PROMPT + shape}, {"role": "user", "content": asked.text()}],
                                  "max_tokens": OUTPUT_TOKENS, "temperature": 0}, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    result = response.json()["result"]
    said, usage = result["response"], result["usage"]
    cost = (usage["prompt_tokens"] * CLOUDFLARE_PRICE[0] + usage["completion_tokens"] * CLOUDFLARE_PRICE[1]) / 1_000_000
    if isinstance(said, str):
        said = json.loads(found.group(0)) if (found := re.search(r"\{.*\}", said, re.S)) else {}
    return answers(said, asked), cost
