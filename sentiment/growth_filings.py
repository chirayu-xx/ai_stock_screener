"""The two questions asked of a free model about growth filings: what a PDF states, and which headings are worth opening.

The PDF's question asks for the lines SEBI makes the company fill in (``sentiment.growth_items``), copied as printed;
code converts and checks them. The headings' question sorts the filings the rules leave in "other" (a press release,
"General Updates"): sixty a request, since most of them say nothing of growth.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sentiment.growth_items import STAGES, checked
from sentiment.outlook import ExtractionError, _post, request_body

#: Raise it when the question or the record changes: a stored reading says which one it answers.
VERSION = "2026-12-30"
#: The disclosure and its annexure come first; what follows is a tribunal's order or a presentation.
FILING_CHARS = 14_000
OUTPUT_TOKENS = 3_000
TIMEOUT_SECONDS = 240
HEADINGS_A_REQUEST = 60
#: A reply that skips more than this share of the headings stopped early; its silence is no "no".
MOST_UNANSWERED = 0.1

PROMPT = """You read one filing an Indian listed company made to the stock exchange and list what it announces that \
could change the size of the company's business. Return JSON only.

items: one for each separate thing announced, usually one; two plants or products with a size each are two. Give an \
empty list for anything else: a merger or transfer between companies of one group, a new subsidiary set up, a guarantee, a loan, a fund raise, a court or tax order, an appointment, a result, a \
meeting, an award, a rating, a conference.
Each item is one of:
- order: the company or its subsidiary won, received or signed a contract to supply or serve a customer, a service agreement of some years included. Not an order \
it placed with a supplier, nor a government's approval to buy (an "Acceptance of Necessity") or a bid still open.
- capacity: a new plant, line, mine, project, branch, store or hospital planned, being built or started, or an existing \
one made bigger.
- acquisition: it buys a business or a stake in one.
- sale: it sells a business, a unit or a stake in one.
- tie_up: a partnership, licence, distribution or development agreement with another company, with no order in it.
Orders given one total are one item with the total. Never list a total and also its parts. Where the filing adds to \
something announced before, give what this filing adds, not the two together. Work that starts again after a stop is no item.

Copy every figure, date and period character for character as printed, with its currency and unit. Work nothing out, \
convert nothing. Leave a field "" when the filing does not state it.
- stage: how far it is. order: lowest_bidder, awarded (a letter of award or intent, contract still to be signed), \
signed, ended. capacity: planned (proposed or approved), building (work on the site has begun, a ground-breaking), \
started (it is open or producing), delayed, ended. acquisition and sale: \
agreed, completed, delayed, ended. tie_up: agreed, ended.
- what: the product, plant, project or business, in at most 12 of your own words.
- who: the customer, seller, buyer, partner or business bought.
- amount: the whole value of the order, the investment in the plant, or the price of the business. What the customer's \
own project is worth is not the order's value.
- yearly: what it brings a year, only if the filing prints a yearly figure ("Annual Fixed Charge ... Rs 351.3 crore").
- lasts: how long the contract runs or is to be carried out over ("40 years", "18 months").
- due: when supply starts, the plant opens or the deal closes ("within 36 months of the PPA", "Q1 FY28"). \
Not the day a contract is to be signed. Copy both ends of a period: "June 2026 to August 2026".
- adds: the size added, with its unit ("30 mtpa", "324 MW", "60 beds").
- today: the existing capacity of the same thing, with its unit.
- becomes: the size it will have afterwards, when printed: of "from 5,25,000 MTPA to 5,75,000 MTPA", today is \
"5,25,000 MTPA" and becomes "5,75,000 MTPA".
- used: how much of the existing capacity is used ("75.7%").
- sales: for a business bought or sold, its latest yearly turnover. sales_year: the year that is for.
- owned_before, owned_after: the share of the business the company holds before and after the deal ("0%", "56%").
- own_group: true when the other side is the company's own subsidiary, parent or group company, or a new company it \
sets up itself.
- purpose: new_sales when what it adds is sold to customers; own_use when it feeds the company's own plants, power or \
costs; unclear otherwise."""

PURPOSES = ("new_sales", "own_use", "unclear")
_COPIED = ("amount", "yearly", "lasts", "due", "adds", "today", "becomes", "used", "sales", "sales_year", "owned_before", "owned_after")
_FIELDS = {
    "kind": {"type": "string", "enum": list(STAGES)},
    "stage": {"type": "string", "enum": sorted({stage for stages in STAGES.values() for stage in stages})},
    **{field: {"type": "string"} for field in ("what", "who", *_COPIED)},
    "own_group": {"type": "boolean"},
    "purpose": {"type": "string", "enum": list(PURPOSES)},
}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["items"], "properties": {"items": {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": list(_FIELDS), "properties": _FIELDS}}}}

HEADINGS_PROMPT = """You are shown headings of filings Indian listed companies made to the stock exchange, each with a \
number. Return JSON only: open, the numbers of those worth opening, and seen, how many headings you were shown.

Worth opening: the filing may announce a new or bigger plant, project, mine, branch, store or hospital; an order or \
contract won; a business or stake bought or sold; a partnership, licence or product launch; or a target for the size \
of the business.
Not worth opening: share certificates and transfers, loans, debentures, guarantees, allotments, employee shares, \
meetings, results, monthly sales figures, ratings, awards, tax and court matters, addresses, registrars, resignations, \
sustainability reports, clarifications, conferences.
A heading that says nothing ("General Updates") is judged by the opening words given after it; with none, leave it out."""
HEADINGS_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["open", "seen"], "properties": {
    "open": {"type": "array", "items": {"type": "integer"}}, "seen": {"type": "integer"}}}


@dataclass(frozen=True)
class Filing:
    """A filing to be read: whose, the day it was made, NSE's heading and the text of its first pages."""

    symbol: str
    filed: str
    heading: str
    text: str


@dataclass(frozen=True)
class Headings:
    """Headings to be sorted, a company's each."""

    lines: tuple[str, ...]
    symbol: str = "headings"


def _ask(session, provider, prompt: str, said: str, schema: dict[str, Any], name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    messages = [{"role": "system", "content": prompt}, {"role": "user", "content": said}]
    # Asked once: a full pool refuses at once, and another model is asked sooner than this one again.
    return _post(session, provider, request_body(provider, messages, schema=schema, name=name, max_tokens=OUTPUT_TOKENS), TIMEOUT_SECONDS, retries=0)


def request_answers(session, provider, asked: Filing) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """What a model says a filing states, in its own words, and what the request used."""
    said = f"Company: {asked.symbol}\nFiled: {asked.filed[:10]}\nHeading: {asked.heading}\n\nFiling:\n{asked.text[:FILING_CHARS]}"
    reply, usage = _ask(session, provider, PROMPT, said, SCHEMA, "growth_items")
    if not isinstance(reply.get("items"), list):
        raise ExtractionError("no list of items in the reply")
    return reply["items"], usage


def request_items(session, provider, asked: Filing) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The items a filing's text states, each figure checked against it, and what the request used."""
    answers, usage = request_answers(session, provider, asked)
    return checked(answers, asked.text, asked.filed), usage


def request_headings(session, provider, asked: Headings) -> tuple[set[int], dict[str, Any]]:
    """The places in ``asked.lines`` (from 0) worth opening, and what the request used."""
    count = len(asked.lines)
    said = "\n".join(f"{number}. {line}" for number, line in enumerate(asked.lines, 1))
    reply, usage = _ask(session, provider, HEADINGS_PROMPT, said, HEADINGS_SCHEMA, "growth_headings")
    seen, opened = reply.get("seen"), reply.get("open")
    if not isinstance(opened, list) or not isinstance(seen, int) or abs(seen - count) > MOST_UNANSWERED * count:
        raise ExtractionError(f"{seen} of {count} headings were read")
    return {number - 1 for number in opened if isinstance(number, int) and 0 < number <= count}, usage
