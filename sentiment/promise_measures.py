"""What a promise is about, where its own words are not ones `screener.guidance` knows.

A model writes each promise's name freely ("revenue and EBITDA growth", "EBITDA margin within the guided range"), so
no list of names is ever complete: Aarti Pharmalabs' "15-18% growth in revenue and EBITDA" was read as no guidance
(26 Dec 2026). Two models are each shown such promises and say which measures they give, with what figure, and for
the whole company or for which of its parts (`screener.company_parts`). Only what both say counts, and only a figure the promise itself holds; the call must still print
it (`screener.guidance`). An answer is kept under what was asked, so a promise is asked about once.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from sentiment.outlook import ExtractionError, _post, request_body

#: The last four are kept for later use: nothing reads them yet.
MEASURES = ("sales", "sales_growth", "ebitda_margin", "ebitda_margin_gain", "net_profit",
            "ebitda", "ebitda_growth", "net_profit_growth", "net_profit_margin")
PROMISES_A_REQUEST = 40
OUTPUT_TOKENS = 8_000
TIMEOUT_SECONDS = 400
QUOTE_LENGTH = 220
#: A reply that leaves out more than this share stopped early; its silence is no "nothing".
MOST_UNANSWERED = 0.1

PROMPT = """You sort the promises the management of Indian listed companies made on earnings calls. Return JSON only.

You are given companies, each with the parts its sales are split into (when known) and its numbered promises. For \
every promise, first say what it covers:
- "company": the whole company or group, consolidated. The company's own name is the whole company.
- "P1", "P2" ...: exactly that listed part, all of it, under whatever name the promise uses ("CDMO business" for \
"CDMO/CMO").
- "other": anything else. A subsidiary, brand, plant, project, order, product, country, customer or store type that \
is only some of a listed part or is not listed; exports or domestic sales alone, unless listed; the parent alone \
("standalone"); the added sales of a new plant, line or acquisition; what a plant could sell at full use.
When the promise and its sentence do not make clear which, answer "other".

Then list every one of these measures it gives a figure for, each with that figure:
- sales: revenue, turnover, top line or total income of a full year, in Rs crore
- sales_growth: growth of revenue, turnover or top line over a year, in % a year
- ebitda_margin: EBITDA or operating margin, in % of sales (not gross, EBIT, pretax or net margin)
- ebitda_margin_gain: the rise of that margin, in basis points (1% point is 100)
- net_profit: profit after tax of a full year, in Rs crore
- ebitda: EBITDA of a full year, in Rs crore
- ebitda_growth: growth of EBITDA over a year, in % a year
- net_profit_growth: growth of profit after tax over a year, in % a year
- net_profit_margin: profit after tax in % of sales

Rules:
- Copy the figure from the promise: low and high ends of a range, both the same for a single figure. Never work one \
out. "Double-digit" is 10 to 10. A "4x in five years" has no yearly growth: leave it out.
- One figure given for two measures ("15-18% growth in revenue and EBITDA") is given for each. Two figures \
("13% revenue growth and 16% EBITDA growth") go each to its own measure.
- Growth of volumes, orders, loans, stores or customers is not sales growth. "Growth" alone, of the whole company, \
is sales growth. Bookings, pre-sales, a share of revenue, a cost a run rate and a margin of another kind are none of these.
- A figure for a quarter, a half year or a month is not a year's: leave it out.
- The sentence decides. One that tells what would have been, a target since replaced, or what must happen for \
something else to follow gives no measure. One that speaks of only some of the company is not "company", whatever the \
line says.
- Nothing fits: an empty list. When unsure, leave it out: a figure left out does little harm, a wrong one misleads."""

SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["promises"], "properties": {"promises": {
        "type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["id", "covers", "gives"], "properties": {
                "id": {"type": "integer"},
                "covers": {"type": "string"},
                "gives": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False, "required": ["measure", "low", "high"],
                    "properties": {"measure": {"type": "string", "enum": list(MEASURES)},
                                   "low": {"type": "number"}, "high": {"type": "number"}}}}}}}}}

Given = dict[tuple[str, str], tuple[float, float]]  # {(part, "" for the company; measure): (low, high)}


@dataclass(frozen=True)
class Asked:
    """A company, the parts its sales are split into, and its promises to be read."""

    company: str
    parts: tuple[str, ...]
    promises: tuple[dict[str, Any], ...]


def key_of(entry: dict[str, Any]) -> str:
    """What an answer depends on: the question and the promise's own words and figures."""
    asked = [PROMPT, entry["id"], *(entry[field] for field in ("title", "metric", "unit", "value_low", "value_high"))]
    return hashlib.sha256(json.dumps(asked).encode()).hexdigest()[:12]


def _line(number: int, entry: dict[str, Any]) -> str:
    quote = " ".join(str((entry["checks"][-1] if entry["checks"] else {}).get("quote") or "").split())[:QUOTE_LENGTH]
    figure = f"{entry['value_low']} to {entry['value_high']} {entry['unit']}"
    return f"{number}. {entry['title']} | {entry['metric']}: {figure}, by {entry['due'] or 'no date'} | said: \"{quote}\""


def _held(entry: dict[str, Any]) -> set[float]:
    """Every figure the promise holds."""
    numbers = {float(number) for number in re.findall(r"\d+(?:\.\d+)?", entry["title"].replace(",", ""))}
    numbers |= {float(value) for value in (entry["value_low"], entry["value_high"]) if value is not None}
    return numbers | ({10.0} if re.search(r"double[- ]digit", entry["title"], re.IGNORECASE) else set())


def _given(row: dict[str, Any], entry: dict[str, Any], parts: tuple[str, ...]) -> Given:
    covered = {"company": "", **{f"P{number}": part for number, part in enumerate(parts, 1)}}
    if row.get("covers") not in covered:
        return {}
    held, found = _held(entry), {}
    for one in row.get("gives") or []:
        measure, low, high = one.get("measure"), one.get("low"), one.get("high")
        if measure not in MEASURES or not isinstance(low, (int, float)) or not isinstance(high, (int, float)):
            continue
        if low in held or (measure == "ebitda_margin_gain" and low / 100 in held):
            found.setdefault((covered[row["covers"]], measure), (float(low), float(max(low, high))))
    return found


def request_measures(session, provider, asked: list[Asked]) -> dict[str, Given]:
    """One model's answer for the promises of several companies, by `key_of`."""
    lines, numbered = [], {}
    for company in asked:
        parts = "; ".join(f"P{number} {part}" for number, part in enumerate(company.parts, 1))
        lines += ["", f"{company.company}. Parts: {parts or 'not known'}"]
        for entry in company.promises:
            numbered[len(numbered) + 1] = (entry, company.parts)
            lines.append(_line(len(numbered), entry))
    body = request_body(provider, [{"role": "system", "content": PROMPT}, {"role": "user", "content": "\n".join(lines)}],
                        schema=SCHEMA, name="promise_measures", max_tokens=OUTPUT_TOKENS)
    reply, _ = _post(session, provider, body, TIMEOUT_SECONDS)
    said = {row.get("id"): row for row in reply.get("promises") or [] if isinstance(row, dict)}
    missing = len(numbered.keys() - said.keys())
    if missing > MOST_UNANSWERED * len(numbered):
        raise ExtractionError(f"{missing} of {len(numbered)} promises were not answered")
    return {key_of(entry): _given(said[number], entry, parts)
            for number, (entry, parts) in numbered.items() if number in said}


def agreed(answers: list[dict[str, Given]]) -> dict[str, list[list[Any]]]:
    """``{key: [[part, measure, low, high], ...]}``: what every model says, with the same low end. A promise one of them
    left out is not here, and is asked again."""
    first, *others = answers
    return {key: [[*said, low, min(high, *(other[key][said][1] for other in others))]
                  for said, (low, high) in given.items()
                  if all(other[key].get(said, (None,))[0] == low for other in others)]
            for key, given in first.items() if all(key in other for other in others)}
