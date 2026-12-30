"""Structured outlook extraction from an earnings-call transcript.

The word-list score in `local_analyzer` measures how a call *sounds*. This
module asks a language model what the call *said*: the guidance given and
whether it moved, the order book, capacity coming on line, demand and margins.

Two rules keep a cheap model honest:

* **Every extracted item carries the sentence it came from.** `verify_quotes`
  checks that the quote appears in the transcript and clears any item whose
  quote does not, so an invented figure never reaches the score. It cannot
  catch a real sentence that was misread -- a segment's order book reported as
  the company's -- only one that was made up.
* **Nothing is scored that was not stated.** A field the call did not address
  is null and contributes nothing; `outlook_score` starts at 50 and moves only
  on verified items.

The point weights in `outlook_score` are a judgment, not a fitted model. They
are deliberately lopsided toward things that are hard to say without meaning
them -- a guidance change, a quantified order book -- and light on expansion
plans, which management announces freely and which predict lower returns on
their own (Jha, Qian, Weber and Yang, NBER w32161).

The same rule sets the October 2026 changes, made on judgment and not
refitted: an upbeat statement scores in full only when its sentence carries a
figure (`quantified`). Three in four calls said demand was strong, three in
five that margins would rise, and nine in ten named three tailwinds, so the
bare claims barely told one call from another; the figure is what costs
management something to say. A margin rise from a one-off or from cheaper
raw material is discounted, growth guided at about the economy's nominal rate
(5-15%) and capacity merely planned score nothing, and capacity due more than
two years after the call scores as planned.

Measured against the month that followed (`tools.evaluate_outlook_returns`,
15 Oct 2026, 2,213 calls): the score ranks the excess return over the
equal-weight universe at Spearman 0.141 in both Apr-Jun and Jul-Sep 2026,
0.13-0.15 within the week the calls were entered, and 0.11-0.12 after the
stock's prior three-month run is taken out (week-clustered 5-95%: about 0.05
to 0.17). A refit did not beat these weights: a ridge regression of the
week-demeaned excess return on the items, with momentum as a control, fitted
on one season and scored on the other, ranked the unseen season at 0.10-0.12
when let free and 0.14 -- today's -- when held near today's weights. Single
items look stronger or weaker than their weight (guided growth of 5-15% was
followed by below-average returns in both seasons), but not by more than two
seasons can tell from noise. Refit again only with more seasons, and only
on a season the fit has not seen.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

from screener.numeric import round_half_up
from sentiment.llm_provider import OPENROUTER_MODEL, THINKING_ROOM, Provider

logger = logging.getLogger(__name__)

# Not bumped for the guidance scope and the margin quote rule (2026-10-09): the
# version is how a stored outlook is found and how a transcript is known to be
# done, so a new one would hide every earlier call until it was extracted
# again. Both bind at extraction and neither changes what a stored outlook
# scores. Nor for the growth metric, guidance period, margin driver and
# contract win (2026-10-29): each is optional to the scoring, and a reading
# stored without them scores as a reading that did not find them.
OUTLOOK_VERSION = "outlook-v1"
DEFAULT_MODEL = OPENROUTER_MODEL
# Calls longer than this lose their middle. The median call is ~45,000
# characters and the 99th percentile ~90,000; the cap only bounds the cost of
# a pathological document. The opening remarks, where guidance is given, and
# the end of the questions are kept.
MAX_TRANSCRIPT_CHARACTERS = 160_000
TRANSCRIPT_HEAD_SHARE = 0.25
# The same model is sold by some thirty providers at prices a factor of ten
# apart, and OpenRouter's default routing does not pick the cheapest. Requests
# go to the cheapest provider first and never to one above these prices, USD
# per million tokens (prompt, completion).
MAX_PRICE_PER_MILLION = (0.10, 1.20)
# The October 2026 fields lengthened the reply: at 3,000 tokens, 5 of 235 calls
# were cut off before the object closed.
MAX_OUTPUT_TOKENS = 4500

GUIDANCE_DIRECTIONS = ("raised", "maintained", "lowered", "none")
GUIDANCE_SCOPES = ("company", "segment", "none")
TRENDS = ("up", "flat", "down", "unknown")
DEMAND_TONES = ("strong", "stable", "weak", "unknown")
CAPACITY_STATES = ("operational", "ramping", "under_construction", "planned", "none")
# What a guided growth rate is a rate of. A lender's loan book or AUM is its
# volume. Read only when no revenue growth is guided.
GROWTH_METRICS = ("revenue", "volume", "ebitda", "profit", "none")
MARGIN_DRIVERS = ("structural", "one_off", "raw_material", "unknown")
# Management's sentiment on the call, for the Concalls page: a band of the
# call's own outlook score (`stance_from_score`), so the page shows the signal
# the ranking uses and costs no request of its own. The bands are cut where
# the stored scores fall (2,476 calls, April-October 2026, scored by the
# October 2026 weights: median 59, 85% above 50), because the ranking measures
# a call against the median call, not against 50: bullish is about the top
# eighth, bearish the bottom twentieth. Recut at the same shares whenever the
# weights change.
#
# Asked of the model instead, the label cost more than the outlook it sat
# beside and moved nothing that ranks. Asked as a field of the extraction it
# read most calls neutral; asked how upbeat management sounded, 55 of 60
# optimistic or bullish; asked in a request of its own with thinking on, it
# matched StockScans' labels on 5 to 7 of 9 calls at some 17,000 tokens a
# call (14-15 Oct 2026).
STANCES = ("bullish", "optimistic", "neutral", "cautious", "bearish", "unknown")
# The lowest outlook score of each band, highest band first.
STANCE_BANDS = (("bullish", 72.0), ("optimistic", 62.0), ("neutral", 53.0), ("cautious", 45.0))

_QUOTE = {"type": ["string", "null"]}
_NUMBER = {"type": ["number", "null"]}

SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "guidance", "order_book", "capacity", "demand", "margin", "tailwinds", "headwinds",
    ],
    "properties": {
        "guidance": {
            "type": "object",
            "additionalProperties": False,
            "required": ["direction", "scope", "metric", "growth_metric", "growth_pct", "period", "quote"],
            "properties": {
                "direction": {"enum": list(GUIDANCE_DIRECTIONS)},
                "scope": {"enum": list(GUIDANCE_SCOPES)},
                "metric": {"type": ["string", "null"]},
                "growth_metric": {"enum": list(GROWTH_METRICS)},
                "growth_pct": _NUMBER,
                "period": {"type": ["string", "null"]},
                "quote": _QUOTE,
            },
        },
        "order_book": {
            "type": "object",
            "additionalProperties": False,
            "required": ["value_inr_crore", "revenue_cover_years", "trend", "quote"],
            "properties": {
                "value_inr_crore": _NUMBER,
                "revenue_cover_years": _NUMBER,
                "trend": {"enum": list(TRENDS)},
                "quote": _QUOTE,
            },
        },
        "capacity": {
            "type": "object",
            "additionalProperties": False,
            "required": ["state", "commissioning", "quote"],
            "properties": {
                "state": {"enum": list(CAPACITY_STATES)},
                "commissioning": {"type": ["string", "null"]},
                "quote": _QUOTE,
            },
        },
        "demand": {
            "type": "object",
            "additionalProperties": False,
            "required": ["tone", "quote"],
            "properties": {"tone": {"enum": list(DEMAND_TONES)}, "quote": _QUOTE},
        },
        "margin": {
            "type": "object",
            "additionalProperties": False,
            "required": ["trend", "driver", "quote"],
            "properties": {
                "trend": {"enum": list(TRENDS)},
                "driver": {"enum": list(MARGIN_DRIVERS)},
                "quote": _QUOTE,
            },
        },
        "tailwinds": {"type": "array", "maxItems": 3, "items": {"$ref": "#/$defs/tailwind"}},
        "headwinds": {"type": "array", "maxItems": 3, "items": {"$ref": "#/$defs/item"}},
    },
    "$defs": {
        "item": {
            "type": "object",
            "additionalProperties": False,
            "required": ["what", "quote"],
            "properties": {"what": {"type": "string"}, "quote": {"type": "string"}},
        },
        "tailwind": {
            "type": "object",
            "additionalProperties": False,
            "required": ["what", "contract_win", "quote"],
            "properties": {
                "what": {"type": "string"},
                "contract_win": {"type": "boolean"},
                "quote": {"type": "string"},
            },
        },
    },
}

SYSTEM_PROMPT = """You extract forward-looking facts from an Indian company's \
earnings-call transcript. Report only what management said about the company \
as a whole, in this call. Do not infer, estimate or use outside knowledge.

Rules:
- Every item needs `quote`: one sentence copied exactly from the transcript \
that states it. If you cannot quote it, the value is null (or "none" / \
"unknown"), and the quote is null.
- guidance.direction: "raised" or "lowered" only if management says the \
guidance changed from what it gave before; "maintained" if it restates or \
reaffirms earlier guidance; "none" if no guidance is given. A first-time \
number with no reference to earlier guidance is "maintained".
- guidance.scope: "company" if the guidance is for the company's total \
revenue or earnings; "segment" if it is for one segment, division, product \
line, geography or subsidiary; "none" if no guidance is given. When both are \
given, report the company's.
- guidance.growth_pct: the guided revenue growth for the current or next \
financial year, in percent, as one number (the midpoint of a range), and \
growth_metric "revenue". Only if no revenue growth is guided, the guided \
growth of volume (units sold; a lender's loan book or AUM), else EBITDA, else \
profit, with growth_metric naming which. A guided margin, an absolute amount \
or a capex figure is not a growth rate: growth_pct null, growth_metric "none".
- guidance.period: the financial year or half the guided growth is for, as \
"FY27" or "H2FY27"; null if the call does not say.
- order_book.value_inr_crore: the company's total order book or backlog in \
rupees crore. Convert lakh, million and billion. Ignore a single segment's or \
subsidiary's figure. revenue_cover_years only if management states it.
- capacity.state: "operational" or "ramping" for capacity already producing; \
"under_construction" for work in progress with spending committed; "planned" \
for intentions. commissioning is the stated start as YYYY-MM, else null.
- demand.tone and margin.trend describe management's stated outlook, not the \
quarter just reported.
- margin.trend is "up" or "down" only if management says margins will rise or \
fall from here, and the quote is that sentence in full. A margin that rose or \
fell in the reported quarter, a margin to be sustained or held, and a bare \
"yes" to an analyst's question are "flat" or "unknown".
- margin.driver: why management says margins will move. "structural" for \
product mix, operating leverage, pricing power or a lasting cost programme; \
"one_off" for a refund, incentive, inventory gain, exchange gain or any \
item management calls one-time; "raw_material" for input or commodity \
prices; "unknown" if the call does not say or the trend is flat or unknown.
- tailwinds and headwinds: at most three each, specific to this company \
(a new approval, a customer win, a tariff, a raw-material cost), not general \
optimism. contract_win is true only for a named order, contract or customer \
win.

Answer with one JSON object and nothing else -- no explanation, no code fence. \
It has exactly these keys; where a set of values is listed, use one of them:
{
  "guidance": {"direction": "raised|maintained|lowered|none", \
"scope": "company|segment|none", "metric": string or null, \
"growth_metric": "revenue|volume|ebitda|profit|none", "growth_pct": number or null, \
"period": string or null, "quote": string or null},
  "order_book": {"value_inr_crore": number or null, "revenue_cover_years": number or null, \
"trend": "up|flat|down|unknown", "quote": string or null},
  "capacity": {"state": "operational|ramping|under_construction|planned|none", \
"commissioning": "YYYY-MM" or null, "quote": string or null},
  "demand": {"tone": "strong|stable|weak|unknown", "quote": string or null},
  "margin": {"trend": "up|flat|down|unknown", \
"driver": "structural|one_off|raw_material|unknown", "quote": string or null},
  "tailwinds": [{"what": string, "contract_win": true or false, "quote": string}],
  "headwinds": [{"what": string, "quote": string}]
}"""


# A US call is read with the same prompt, its country and currency changed. NSE's
# prompt stays byte-identical, so no stored NSE reading needs a rescore. The
# order book keeps its key and is read in the market's currency, as the *_INR
# settings are (CLAUDE.md, Markets).
US_ORDER_BOOK_UNIT = "US$ million"
_US_PROMPT_EDITS = (
    ("from an Indian company's", "from a US-listed company's"),
    ("backlog in rupees crore. Convert lakh, million and billion.",
     "backlog in millions of US dollars, whatever the key is called. Convert thousands and billions."),
)


def system_prompt(market: str = "NSE") -> str:
    if market != "US":
        return SYSTEM_PROMPT
    prompt = SYSTEM_PROMPT
    for old, new in _US_PROMPT_EDITS:
        if old not in prompt:
            raise ValueError(f"the outlook prompt no longer says {old!r}; update _US_PROMPT_EDITS")
        prompt = prompt.replace(old, new)
    return prompt


def _shortened(text: str, limit: int = MAX_TRANSCRIPT_CHARACTERS) -> str:
    """``text`` within ``limit`` characters, its middle cut out if it must be."""
    if len(text) <= limit:
        return text
    marker = "\n\n[... transcript shortened ...]\n\n"
    head = int(limit * TRANSCRIPT_HEAD_SHARE)
    return text[:head] + marker + text[-(limit - head - len(marker)):]


def build_messages(
    company: str, symbol: str, call_date: str, text: str, market: str = "NSE"
) -> list[dict[str, str]]:
    body = _shortened(text)
    header = f"Company: {company or symbol} ({symbol})\nCall date: {call_date or 'unknown'}\n\nTranscript:\n"
    return [
        {"role": "system", "content": system_prompt(market)},
        {"role": "user", "content": header + body},
    ]


def _normalise(text: str) -> str:
    """Lower-case, with punctuation and spacing differences removed.

    A full stop is kept only inside a number. A speech transcript breaks a
    sentence where the speaker paused -- "increase by 150.\nto 250 basis
    points" -- and a model quoting it leaves the stray stop out.
    """
    text = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", str(text).lower())
    return re.sub(r"[^a-z0-9%.]+", " ", text).strip()


QUOTE_MIN_WORDS = 4
# A margin outlook is a statement about what comes next, and "Yes, that's
# correct" to an analyst's question is in every transcript: it passed the
# four-word test and scored as margins improving.
SECTION_QUOTE_MIN_WORDS = {"margin": 6}


def quote_found(quote: str | None, normalised_transcript: str, min_words: int = QUOTE_MIN_WORDS) -> bool:
    """Whether ``quote`` occurs in the transcript, ignoring spacing and case.

    A model trims or rejoins a sentence at a line break, so the test is on the
    normalised text; a quote shorter than ``min_words`` proves nothing and fails.
    """
    needle = _normalise(quote or "")
    if len(needle.split()) < min_words:
        return False
    return needle in normalised_transcript


_EMPTY = {
    "guidance": {
        "direction": "none", "scope": "none", "metric": None, "growth_metric": "none",
        "growth_pct": None, "period": None, "quote": None,
    },
    "order_book": {"value_inr_crore": None, "revenue_cover_years": None, "trend": "unknown", "quote": None},
    "capacity": {"state": "none", "commissioning": None, "quote": None},
    "demand": {"tone": "unknown", "quote": None},
    "margin": {"trend": "unknown", "driver": "unknown", "quote": None},
}
# Keys that describe a section's claim rather than make one.
_DESCRIPTIVE = ("quote", "scope", "growth_metric", "period", "driver")


def _stated(section: str, value: dict[str, Any]) -> bool:
    """Whether a section claims anything beyond its empty default.

    A scope, a period or a driver is a description of the claim, not a claim
    of its own.
    """
    empty = _EMPTY[section]
    return any(value.get(key) != empty[key] for key in empty if key not in _DESCRIPTIVE)


def verify_quotes(extraction: dict[str, Any], transcript: str) -> tuple[dict[str, Any], int, int]:
    """Clear every item whose quote is not in the transcript.

    Returns ``(verified_extraction, verified_count, unverified_count)``. The
    counts cover items that claimed something; an empty section is neither.
    """
    haystack = _normalise(transcript)
    verified: dict[str, Any] = {}
    kept = dropped = 0
    for section, empty in _EMPTY.items():
        value = dict(empty) | {
            key: item for key, item in (extraction.get(section) or {}).items() if key in empty
        }
        if not _stated(section, value):
            verified[section] = dict(empty)
        elif quote_found(
            value.get("quote"), haystack, SECTION_QUOTE_MIN_WORDS.get(section, QUOTE_MIN_WORDS)
        ):
            verified[section] = value
            kept += 1
        else:
            verified[section] = dict(empty)
            dropped += 1
    for section in ("tailwinds", "headwinds"):
        items = []
        for item in (extraction.get(section) or [])[:3]:
            if isinstance(item, dict) and item.get("what") and quote_found(item.get("quote"), haystack):
                kept_item = {"what": str(item["what"]), "quote": str(item["quote"])}
                if section == "tailwinds":
                    kept_item["contract_win"] = item.get("contract_win") is True
                items.append(kept_item)
                kept += 1
            else:
                dropped += 1
        verified[section] = items
    return verified, kept, dropped


def stance_from_score(score: Any) -> str:
    """Management's sentiment on a call, as the band its outlook score falls in.

    "unknown" for a call with no score: no outlook is not a neutral one.
    """
    try:
        value = float(score)
    except (TypeError, ValueError):
        return "unknown"
    if value != value:
        return "unknown"
    for view, lowest in STANCE_BANDS:
        if value >= lowest:
            return view
    return "bearish"


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


# A period is not a figure: "demand in FY27" or "from Q3" says nothing more
# than "demand".
_PERIOD_LABEL = re.compile(
    r"(?<![a-z])(?:fy|q|h)\s*'?\d{1,4}|\b(?:19|20)\d{2}(?:\s*[-/]\s*\d{2,4})?\b", re.IGNORECASE
)
_FIGURE = re.compile(r"\d|\b(?:double|triple)[\s-]digit", re.IGNORECASE)
# Capacity this far out is an intention, whatever its state.
DISTANT_COMMISSIONING_MONTHS = 24
_GROWTH_NAMES = {"volume": "volume", "ebitda": "EBITDA", "profit": "profit"}


def quantified(quote: str | None) -> bool:
    """Whether a sentence states a figure -- an amount, a rate, a count -- not just a period."""
    return bool(_FIGURE.search(_PERIOD_LABEL.sub(" ", str(quote or ""))))


def months_to_commissioning(commissioning: Any, call_date: str | None) -> int | None:
    """Months from the call to a ``YYYY-MM`` commissioning date, or None if either is missing."""
    start, due = str(call_date or "")[:7], str(commissioning or "")
    if not (re.fullmatch(r"\d{4}-\d{2}", start) and re.fullmatch(r"\d{4}-\d{2}", due)):
        return None
    return (int(due[:4]) - int(start[:4])) * 12 + int(due[5:]) - int(start[5:])


def _claim(points, reason, full, quote):
    """An upbeat item: in full when its sentence states a figure, else half."""
    if quantified(quote):
        points.append((reason, full, quote))
    else:
        points.append((f"{reason}, no figure given", full / 2, quote))


def guidance_direction(verified: dict[str, Any]) -> str:
    """What the call did to guidance, as the outlook reads it: one of
    `GUIDANCE_DIRECTIONS`, or "" when the reading has none.

    The one rule for it: `outlook_items` scores it (the stock page's "Guidance
    raised") and the screener's Concall guidance filter selects on it.
    """
    guidance = verified.get("guidance") if isinstance(verified, dict) else None
    direction = guidance.get("direction") if isinstance(guidance, dict) else None
    return direction if direction in GUIDANCE_DIRECTIONS else ""


def outlook_items(
    verified: dict[str, Any], call_date: str | None = None
) -> list[tuple[str, float, str | None]]:
    """The scored items of a verified extraction, as ``(reason, points, quote)``.

    The quote is the transcript sentence the item was taken from. Two items
    read off one statement -- guidance maintained, and the growth it guided --
    carry the same quote.

    Growth guided for one segment scores as the company's would: few calls
    guide a segment, and those that do guide the one that matters. The scope
    only keeps a segment's growth from being compared with the company's in
    `compare_outlooks`. So does growth guided for volume, EBITDA or profit,
    read only where the call guided no revenue growth.

    ``call_date`` dates the capacity: without it, capacity under construction
    scores however far away it is due. Fields a reading stored before they
    were asked for -- the growth metric, the margin driver, a contract win --
    score as not found.
    """
    points: list[tuple[str, float, str | None]] = []

    guidance = verified["guidance"]
    direction = guidance_direction(verified)
    quote = guidance.get("quote")
    if direction == "raised":
        points.append(("guidance raised", 15.0, quote))
    elif direction == "lowered":
        points.append(("guidance lowered", -20.0, quote))
    elif direction == "maintained":
        points.append(("guidance maintained", 3.0, quote))
    growth = _number(guidance.get("growth_pct"))
    if growth is not None and direction != "none":
        name = _GROWTH_NAMES.get(guidance.get("growth_metric"), "revenue")
        if growth >= 25:
            points.append((f"guided {name} growth 25% or more", 10.0, quote))
        elif growth >= 15:
            points.append((f"guided {name} growth 15-25%", 6.0, quote))
        elif growth >= 5:
            # About the economy's nominal growth: guided, but not news.
            points.append((f"guided {name} growth 5-15%", 0.0, quote))
        elif growth < 0:
            points.append((f"guided {name} decline", -10.0, quote))

    order_book = verified["order_book"]
    if order_book.get("trend") == "up":
        points.append(("order book rising", 8.0, order_book.get("quote")))
    elif order_book.get("trend") == "down":
        points.append(("order book falling", -8.0, order_book.get("quote")))
    cover = _number(order_book.get("revenue_cover_years"))
    if cover is not None:
        if cover >= 2:
            points.append(("order book covers two years or more of revenue", 6.0, order_book.get("quote")))
        elif cover >= 1:
            points.append(("order book covers a year or more of revenue", 3.0, order_book.get("quote")))

    capacity = verified["capacity"]
    state = capacity.get("state")
    months = months_to_commissioning(capacity.get("commissioning"), call_date)
    if state in ("operational", "ramping"):
        points.append(("new capacity producing", 6.0, capacity.get("quote")))
    elif state == "under_construction" and months is not None and months > DISTANT_COMMISSIONING_MONTHS:
        points.append(("capacity due more than two years out", 0.0, capacity.get("quote")))
    elif state == "under_construction":
        points.append(("capacity under construction", 3.0, capacity.get("quote")))
    elif state == "planned":
        points.append(("capacity planned", 0.0, capacity.get("quote")))

    demand = verified["demand"]
    if demand.get("tone") == "strong":
        _claim(points, "demand outlook strong", 8.0, demand.get("quote"))
    elif demand.get("tone") == "weak":
        points.append(("demand outlook weak", -10.0, demand.get("quote")))

    margin = verified["margin"]
    if margin.get("trend") == "up":
        driver = margin.get("driver")
        if driver in ("one_off", "raw_material"):
            # A refund or a cheaper input is gone, or reversed, within a year.
            reason = "margin outlook improving on a one-off" if driver == "one_off" else (
                "margin outlook improving on input costs"
            )
            _claim(points, reason, 3.0, margin.get("quote"))
        else:
            _claim(points, "margin outlook improving", 6.0, margin.get("quote"))
    elif margin.get("trend") == "down":
        points.append(("margin outlook worsening", -8.0, margin.get("quote")))

    for item in verified["tailwinds"]:
        if item.get("contract_win") and quantified(item.get("quote")):
            points.append((f"contract win: {item['what']}", 4.0, item.get("quote")))
        else:
            _claim(points, f"tailwind: {item['what']}", 2.0, item.get("quote"))
    for item in verified["headwinds"]:
        points.append((f"headwind: {item['what']}", -3.0, item.get("quote")))
    return points


def outlook_points(verified: dict[str, Any], call_date: str | None = None) -> list[tuple[str, float]]:
    """The scored items of a verified extraction, as ``(reason, points)``."""
    return [(reason, value) for reason, value, _ in outlook_items(verified, call_date)]


def outlook_score(verified: dict[str, Any], call_date: str | None = None) -> float:
    """0-100, neutral at 50, from verified items only."""
    total = 50.0 + sum(value for _, value in outlook_points(verified, call_date))
    return round_half_up(min(100.0, max(0.0, total)), 2)


_DEMAND_ORDER = {"weak": -1, "stable": 0, "strong": 1}
_TREND_ORDER = {"down": -1, "flat": 0, "up": 1}
_CAPACITY_ORDER = {"planned": 1, "under_construction": 2, "ramping": 3, "operational": 4}
# Guided growth within a point of the last call's is the same guidance, and an
# order book within 5% the same book: both are restated loosely from memory.
GUIDANCE_TOLERANCE_PCT = 1.0
ORDER_BOOK_TOLERANCE = 0.05


def _percent(value: float) -> str:
    return f"{value:g}%"


def _ranked_change(item, label, order, previous, current):
    """A change in a field whose values have a natural order, or None."""
    before, after = order.get(previous), order.get(current)
    if before is None or after is None:
        return None
    if after == before:
        return {"item": item, "change": "kept", "text": f"{label} still {current}"}
    change = "better" if after > before else "worse"
    return {"item": item, "change": change, "text": f"{label} {previous} -> {current}"}


def compare_outlooks(previous: dict[str, Any], current: dict[str, Any]) -> list[dict[str, str]]:
    """What a call changed from the company's previous one.

    Each entry is ``{"item", "change", "text"}`` with ``change`` one of
    ``better``, ``worse``, ``kept`` or ``not_restated``. An item is compared
    only where both calls stated it: silence in one of them is not a change.
    The one exception is guidance that was given and is not repeated, reported
    as ``not_restated`` -- worth a look, and not counted against the company,
    because it is as often the extraction missing a sentence as management
    dropping a number.

    Two limits. Guided growth is compared as stated, so across a financial
    year-end the two figures are for different years -- unless both readings
    name the period, when growth for different periods is not compared. And
    both sides are one reading of one call: a "change" can be the model
    picking a different project or segment the second time.
    """
    changes: list[dict[str, str]] = []

    before, after = previous.get("guidance") or {}, current.get("guidance") or {}
    was, now = before.get("direction") or "none", after.get("direction") or "none"
    old_growth, new_growth = _number(before.get("growth_pct")), _number(after.get("growth_pct"))
    if "segment" in (before.get("scope"), after.get("scope")):
        # A segment's growth against the company's, or another segment's.
        old_growth = new_growth = None
    if before.get("period") and after.get("period") and before["period"] != after["period"]:
        # Growth for different years, or for a year against a half.
        old_growth = new_growth = None
    if was != "none" and now == "none":
        changes.append({"item": "guidance", "change": "not_restated", "text": "guidance not restated"})
    elif was != "none" and old_growth is not None and new_growth is not None:
        move = new_growth - old_growth
        span = f"{_percent(old_growth)} -> {_percent(new_growth)}"
        if abs(move) < GUIDANCE_TOLERANCE_PCT:
            changes.append({
                "item": "guidance", "change": "kept",
                "text": f"guided growth held at {_percent(new_growth)}",
            })
        else:
            changes.append({
                "item": "guidance", "change": "better" if move > 0 else "worse",
                "text": f"guided growth {'raised' if move > 0 else 'cut'} {span}",
            })
    elif was != "none" and now == "raised":
        changes.append({"item": "guidance", "change": "better", "text": "guidance raised"})
    elif was != "none" and now == "lowered":
        changes.append({"item": "guidance", "change": "worse", "text": "guidance lowered"})
    elif was != "none" and now == "maintained":
        changes.append({"item": "guidance", "change": "kept", "text": "guidance maintained"})

    before, after = previous.get("order_book") or {}, current.get("order_book") or {}
    old_book, new_book = _number(before.get("value_inr_crore")), _number(after.get("value_inr_crore"))
    if old_book and new_book and old_book > 0:
        move = new_book / old_book - 1.0
        span = f"{old_book:,.0f} -> {new_book:,.0f} {after.get('unit') or 'crore'}"
        if abs(move) < ORDER_BOOK_TOLERANCE:
            changes.append({"item": "order_book", "change": "kept", "text": f"order book steady, {span}"})
        else:
            changes.append({
                "item": "order_book", "change": "better" if move > 0 else "worse",
                "text": f"order book {'up' if move > 0 else 'down'} {abs(move) * 100:.0f}%, {span}",
            })

    before, after = previous.get("capacity") or {}, current.get("capacity") or {}
    old_stage = _CAPACITY_ORDER.get(before.get("state"))
    new_stage = _CAPACITY_ORDER.get(after.get("state"))
    old_date, new_date = str(before.get("commissioning") or ""), str(after.get("commissioning") or "")
    dated = bool(re.fullmatch(r"\d{4}-\d{2}", old_date) and re.fullmatch(r"\d{4}-\d{2}", new_date))
    if dated and new_date != old_date:
        # YYYY-MM sorts as text.
        changes.append({
            "item": "capacity", "change": "worse" if new_date > old_date else "better",
            "text": f"commissioning {'slipped' if new_date > old_date else 'pulled forward'} "
                    f"{old_date} -> {new_date}",
        })
    elif old_stage and new_stage and new_stage > old_stage:
        changes.append({
            "item": "capacity", "change": "better",
            "text": f"capacity progressed {before['state']} -> {after['state']}".replace("_", " "),
        })
    elif dated:
        changes.append({"item": "capacity", "change": "kept", "text": f"commissioning date held at {new_date}"})
    # A later call at an earlier stage is a different project, not a retreat.

    demand = _ranked_change(
        "demand", "demand outlook", _DEMAND_ORDER,
        (previous.get("demand") or {}).get("tone"), (current.get("demand") or {}).get("tone"),
    )
    margin = _ranked_change(
        "margin", "margin outlook", _TREND_ORDER,
        (previous.get("margin") or {}).get("trend"), (current.get("margin") or {}).get("trend"),
    )
    changes.extend(change for change in (demand, margin) if change)
    return changes


def summarise_changes(changes: list[dict[str, str]]) -> str:
    """The changes that moved, worst first; what was kept is counted, not listed."""
    order = {"worse": 0, "better": 1, "not_restated": 2}
    moved = sorted(
        (change for change in changes if change["change"] in order),
        key=lambda change: order[change["change"]],
    )
    kept = sum(1 for change in changes if change["change"] == "kept")
    parts = [change["text"] for change in moved]
    if kept:
        parts.append(f"{kept} item{'s' if kept != 1 else ''} unchanged")
    return "; ".join(parts)


class ExtractionError(ValueError):
    """A reply that could not be used. It was still paid for: ``cost_usd``."""

    def __init__(self, message: str, cost_usd: float = 0.0):
        super().__init__(message)
        self.cost_usd = float(cost_usd or 0.0)


def parse_response(payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(extraction, usage)`` from a chat-completion response."""
    usage = payload.get("usage") or {}
    cost = float(usage.get("cost") or 0.0)
    choices = payload.get("choices") or []
    if not choices:
        raise ExtractionError(f"no choices in response: {str(payload)[:300]}", cost)
    content = (choices[0].get("message") or {}).get("content") or ""
    if choices[0].get("finish_reason") == "length":
        # Cut off mid-object, or the tokens went on reasoning before any answer.
        raise ExtractionError("reply hit the output limit before the JSON was complete", cost)
    # A model that ignores response_format wraps the object in a code fence.
    match = re.search(r"\{.*\}", content, re.DOTALL)
    if not match:
        raise ExtractionError("response carried no JSON object", cost)
    try:
        extraction = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise ExtractionError(f"response JSON did not parse: {exc}", cost) from exc
    if not isinstance(extraction, dict):
        raise ExtractionError("response JSON is not an object", cost)
    return extraction, usage


def request_body(
    provider: Provider,
    messages,
    *,
    schema: dict[str, Any] = SCHEMA,
    name: str = "call_outlook",
    thinking: bool = False,
    max_tokens: int = MAX_OUTPUT_TOKENS,
) -> dict[str, Any]:
    """The chat-completion request for ``provider``.

    Sent with thinking off unless asked: left on, the model spends the whole
    reply thinking and never reaches the object unless it is given room.
    Each provider has its own switch and ignores the other's; Token Harbor
    thinks unless told not to.
    """
    body: dict[str, Any] = {
        "model": provider.model,
        "messages": messages,
        "temperature": 0,
        "max_tokens": max_tokens + THINKING_ROOM.get(provider.model, 0),
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": name, "strict": True, "schema": schema},
        },
    }
    if not provider.is_production:
        return body if thinking else body | {"thinking": {"type": "disabled"}}
    return body | {
        "usage": {"include": True},
        # GLM 5.3 Flash refuses `enabled: false` with a 400 ("Reasoning is
        # mandatory"), so "off" is the least reasoning the endpoint allows.
        "reasoning": {"enabled": True} if thinking else {"effort": "minimal"},
        "provider": {
            "sort": "price",
            "max_price": {
                "prompt": MAX_PRICE_PER_MILLION[0],
                "completion": MAX_PRICE_PER_MILLION[1],
            },
        },
    }


# A rate-limited request is tried again after the wait the provider asks for,
# within limits: Token Harbor's free tier refuses a burst of thinking requests.
RATE_LIMIT_RETRIES = 4
RATE_LIMIT_MAX_WAIT_SECONDS = 60.0


def _retry_after(response) -> float:
    try:
        wait = float(response.headers.get("Retry-After") or 0)
    except (TypeError, ValueError):
        wait = 0.0
    return min(RATE_LIMIT_MAX_WAIT_SECONDS, max(wait, 5.0))


class QuotaSpentError(RuntimeError):
    """The provider's allowance is spent; no further request will be served this period."""


def _quota_spent(response) -> bool:
    """A 429 that waiting will not cure: Token Harbor's free allowance is weekly."""
    try:
        error = (response.json() or {}).get("error") or {}
    except ValueError:
        return False
    if error.get("code") == "free_tier_limit_reached":
        logger.error("Free allowance spent: %s", error.get("message"))
        return True
    return False


def _post(session, provider: Provider, body: dict[str, Any], timeout: int, *, sleep=time.sleep, retries: int = RATE_LIMIT_RETRIES):
    for attempt in range(retries + 1):
        response = session.post(
            provider.url,
            headers={"Authorization": f"Bearer {provider.api_key}", "Content-Type": "application/json"},
            json=body,
            timeout=timeout,
        )
        if response.status_code != 429 or attempt == retries or _quota_spent(response):
            break
        sleep(_retry_after(response) * (attempt + 1))
    if response.status_code == 429 and _quota_spent(response):
        raise QuotaSpentError(str(((response.json() or {}).get("error") or {}).get("message") or "allowance spent"))
    response.raise_for_status()
    return parse_response(response.json())


def request_extraction(session, provider: Provider, messages, *, timeout: int = 180):
    """One extraction call. Returns ``(extraction, usage)``; raises on failure."""
    return _post(session, provider, request_body(provider, messages), timeout)


def _messages(transcript: dict[str, Any], text: str):
    return build_messages(
        transcript.get("company_name") or "",
        transcript.get("symbol") or "",
        str(transcript.get("call_date") or "")[:10],
        text,
        transcript.get("market") or "NSE",
    )


def analyse_transcript(session, provider: Provider, transcript: dict[str, Any], text: str):
    """Extract, verify and score one call. Returns the row to store."""
    extraction, usage = request_extraction(session, provider, _messages(transcript, text))
    verified, kept, dropped = verify_quotes(extraction, text)
    if transcript.get("market") == "US":
        verified["order_book"] = {**verified["order_book"], "unit": US_ORDER_BOOK_UNIT}
    call_date = str(transcript.get("call_date") or "")[:10] or None
    return {
        "transcript_id": transcript["id"],
        "market": transcript.get("market") or "NSE",
        "symbol": transcript.get("symbol"),
        "call_date": call_date,
        "model_name": provider.stored_model_name,
        "analysis_version": OUTLOOK_VERSION,
        "outlook_score": outlook_score(verified, call_date),
        "verified_fields": kept,
        "unverified_fields": dropped,
        "extraction": {
            **verified,
            "points": [
                {"reason": reason, "points": value} for reason, value in outlook_points(verified, call_date)
            ],
        },
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
        "cost_usd": float(usage.get("cost") or 0.0),
    }
