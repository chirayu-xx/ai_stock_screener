"""A company's commitments ledger and call highlights, read from its earnings calls.

Two requests, so that each can change without redoing the other:

1. ``extract`` reads one call on its own: the commitments management made or
   updated (a plant, a target, a launch, guidance ...) and the statements that
   matter most, each with a quote copied from the transcript. Calls are
   independent, so they can be read in parallel and a reading is kept.
2. ``match`` is small and carries no transcript: this call's commitments
   against the company's ledger so far, answering which entry each one is.

The trial's other mode gives the reading the open ledger instead and takes the
ids it answers with (`ledger_matches`): calls are then read in order, but the
model sees what it is updating.

The ledger is then updated in code (`apply_call`), oldest call first, so each
entry's history holds only what was said up to each call date. A quote not
found in the transcript drops its item, as outlook items are dropped
(`sentiment.outlook.quote_found`).

Trial status (16 Dec 2026): read on Token Harbor by `tools.commitments_trial`,
written to local files only. Nothing here is stored or scored.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date, timedelta
from typing import Any

from sentiment.outlook import _normalise, _post, _shortened, quote_found, request_body
from sentiment.promises import period_quarters

TYPES = ("capex", "capacity", "target", "launch", "guidance", "capital", "corporate")
STATED = ("stated", "on_track", "ahead", "delayed", "done", "dropped")
# A later call that repeats an entry with no word on progress and no new date.
MENTIONED = "mentioned"
TAGS = (
    "Demand", "Margins", "Capacity", "Guidance", "Orders", "Customers", "Pricing",
    "Capital allocation", "Risks", "Management",
)
# An entry no call has mentioned for this many calls, with a date to be held
# to, is marked silent: management rarely says it dropped something.
SILENT_AFTER_CALLS = 2
# What a highlight means for the business: the call sheet's green and red.
TONES = ("positive", "negative", "neutral")
CLOSED = ("done", "dropped")
# At 15, 9 of 16 trial calls filled the list and a commitment the call did
# update was left out, then marked silent (KMEW's Saphale yard, 16 Dec 2026).
MAX_COMMITMENTS = 25
MAX_HIGHLIGHTS = 12
# GLM 5.3 spent 5,937 of 7,000 on one call (reasoning included, 16 Dec 2026): room so it never cuts off.
EXTRACT_OUTPUT_TOKENS = 16000
# Stored with each reading; change it when EXTRACT_PROMPT or the schema changes.
PROMPT_VERSION = "2026-12-17"
MATCH_OUTPUT_TOKENS = 1500

_TEXT = {"type": "string"}
_NULL_TEXT = {"type": ["string", "null"]}
_NULL_NUMBER = {"type": ["number", "null"]}

EXTRACT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["commitments", "highlights"],
    "properties": {
        "commitments": {
            "type": "array",
            "maxItems": MAX_COMMITMENTS,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "ledger_id", "type", "title", "metric", "value_low", "value_high", "unit",
                    "due", "spend_cr", "stated_status", "quote",
                ],
                "properties": {
                    "ledger_id": _NULL_TEXT,
                    "type": {"type": "string", "enum": list(TYPES)},
                    "title": _TEXT,
                    "metric": _NULL_TEXT,
                    "value_low": _NULL_NUMBER,
                    "value_high": _NULL_NUMBER,
                    "unit": _NULL_TEXT,
                    "due": _NULL_TEXT,
                    "spend_cr": _NULL_NUMBER,
                    "stated_status": {"type": "string", "enum": list(STATED)},
                    "quote": _TEXT,
                },
            },
        },
        "highlights": {
            "type": "array",
            "maxItems": MAX_HIGHLIGHTS,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["quote", "caption", "tag", "tone"],
                "properties": {
                    "quote": _TEXT,
                    "caption": _TEXT,
                    "tag": {"type": "string", "enum": list(TAGS)},
                    "tone": {"type": "string", "enum": list(TONES)},
                },
            },
        },
    },
}

MATCH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["matches"],
    "properties": {
        "matches": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["item", "ledger_id"],
                "properties": {"item": {"type": "integer"}, "ledger_id": _NULL_TEXT},
            },
        },
    },
}

EXTRACT_PROMPT = f"""You maintain a ledger of the commitments an Indian listed company's \
management makes on its quarterly earnings calls, and you pick out what an \
investor most needs from each call. You are given one call's transcript and, \
from the second call on, the ledger built from the company's earlier calls. \
Work through the steps below in order, and return JSON only.

STEP 1 -- READ THE WHOLE TRANSCRIPT FIRST
Read it all before writing anything. Management's prepared remarks state most \
plans; the question-and-answer session holds most updates, dates and \
corrections. Only management speaks for the company: the chairman, managing \
director, CEO, CFO, business heads and investor-relations staff. An analyst's \
words count only when management clearly agrees with them ("yes, that's right, \
FY28") -- then quote management's reply.

STEP 2 -- KNOW WHAT A COMMITMENT IS
A commitment is something specific management says the company WILL do or \
achieve, that a reader could later check as done or not done. It has a \
deliverable and usually a figure or a date. The types:
- capex: money to be spent on a plant, line, facility or project. "We will \
invest Rs 400 crore in a greenfield plant at Chakan."
- capacity: capacity to be added, commissioned or ramped, with its size. \
"Capacity goes from 1.4 million to 3 million units by FY28."
- target: a numeric goal for revenue, margin, volume, market share, order \
book, debt, return ratios or similar, by a stated time. "Rs 17,500 crore of \
revenue by FY30."
- launch: a product, market, customer programme or business to be launched, \
started (start of production, SOP) or scaled. "Sunroof production starts in Q2."
- guidance: growth or margin guidance for a stated period. "We guide 20% \
revenue growth for FY27."
- capital: a planned fund-raise, buyback, dividend policy or debt reduction. \
"Net debt will fall below 1x EBITDA by March."
- corporate: a merger, demerger, acquisition, divestment or listing still to \
happen. "The subsidiary IPO should be filed in three to four months."
NOT a commitment -- never list these:
- the results of the quarter or year just reported ("revenue grew 43%");
- a dividend or payout already declared;
- operating ratios with no date to meet them by (ROCE, working-capital days, \
debtor days, utilisation levels);
- statements about the industry or the economy ("industry volumes grew 12%");
- hopes with nothing to deliver ("we remain optimistic", "we are excited");
- orders already won (they are results), unless management commits to \
delivering them by a date;
- anything an analyst said that management did not affirm.
ONE ENTRY PER DELIVERABLE: a plant's capacity, cost, timeline and expected \
margin are one commitment, not four. Give its headline figure and its date, \
and quote the sentence that best states it. A later phase of a project that \
management plans and times separately is a separate entry.

STEP 3 -- UPDATE EVERY LEDGER ENTRY THIS CALL NAMES
Ledger lines read: ID: title [type; metric; figure; due DATE]. Go through the \
ledger one entry at a time. For each entry, search the transcript for a \
sentence about THAT deliverable: its plant or location, its product or \
programme, or its metric for the same goal and the same period.
- If a sentence names it, output the commitment with ledger_id set to that ID, \
the figure and date as THIS call states them (keep the ledger's when this call \
gives none), the status from STEP 5 and that sentence as the quote.
- If no sentence names it, do not output it. Never fill a gap with a general \
sentence. These do NOT name an entry: "all our new projects are progressing as \
planned", "the business did well this quarter", "we continue to invest in \
capacity", a quarter's result that management does not itself compare with the \
target.
It is the SAME entry when it is the same plant or project (even renamed: "the \
fifth die-casting plant at Pune" and "the Pune facility"), the same product \
programme, or the same metric for the same goal and period, even if the figure \
or date has changed since. It is a DIFFERENT entry when the fiscal year \
differs (FY27 guidance and FY28 guidance are two entries), the segment \
differs, or the metric differs (revenue and EBITDA are two entries).
Use each ledger ID at most once. Each sentence supports one entry only: if one \
sentence seems to cover several entries, it is a general remark -- leave those \
entries out.

STEP 4 -- ADD THE NEW COMMITMENTS
Then list the commitments this call makes that are not in the ledger, with \
ledger_id null. Before calling one new, look through the ledger once more for \
the same deliverable under another name. On the first call, when there is no \
ledger, every commitment is new.

STEP 5 -- SET stated_status FROM WHAT MANAGEMENT SAYS
- "done": completed, commissioned, commenced commercial production, launched, \
SOP started, achieved, acquisition closed. "Sunroof also started production \
during this quarter."
- "on_track": management says in words that THIS item is on plan, on \
schedule, as committed, intact or maintained, or reports concrete progress on \
it: construction finished, machinery being installed, trials begun, part of \
the money spent, a half-year figure management itself says is in line with \
the target. "We are on track to reach 240 million tons as planned."
- "ahead": earlier than previously said, or the target already beaten before \
its date.
- "delayed": later than previously said, or management says pushed, deferred, \
slipped, taking longer, rescheduled. "SOP is now expected in Q1 FY28" for what \
was Q4 FY27.
- "dropped": abandoned, put on hold, shelved, not pursuing, exited, sold.
- "stated": stated or repeated with no word on how it is going -- the right \
answer for every new commitment that is simply announced, and for a repeat.
When unsure between on_track and stated, answer stated. Never answer \
on_track from a general remark or from a result management does not tie to \
the target.

STEP 6 -- FILL EVERY FIELD EXACTLY
- title: short and specific, naming the thing itself so the same commitment \
gets the same name on a later call: "Fifth die-casting plant at Pune", \
"Revenue of Rs 17,500 crore by FY30", "Net debt below 1x EBITDA by FY27". For \
a ledger entry, reuse the ledger's title unless this call names the \
deliverable more precisely. No progress words in a title (no "on track", \
"delayed", "completed").
- type: one of the seven in STEP 2.
- metric: what the figure measures, in a few words ("revenue", "EBITDA \
margin", "cement capacity", "net debt to EBITDA"), or null.
- value_low, value_high: the figure as a plain number, both equal for a \
single figure; a range gives both ends; null when there is no figure. \
Convert rupee amounts to crore: "Rs 2,000 crore" is 2000, "Rs 1.2 billion" is \
120, "Rs 50 lakh" is 0.5. Keep other currencies and units as stated.
- unit: "Rs crore", "%", "MTPA", "million units", "US$ million", "x", and so \
on; null when there is no figure.
- due: when, as "Q3 FY27", "H2 FY27", "FY28", or a calendar year such as \
"2030"; null when management gives no time. The Indian fiscal year FY27 runs \
from 1 April 2026 to 31 March 2027; its Q1 is April-June 2026, Q2 July-\
September, Q3 October-December, Q4 January-March 2027. Work out relative dates \
from the call date given above the transcript: "this year" or "this fiscal" is \
the fiscal year the call date falls in, "next year" the one after, "by the end \
of this quarter" that quarter, "by March" the Q4 of the fiscal year that ends \
that March, "in two years" the fiscal year two years after the current one.
- spend_cr: the capital to be spent on it, in Rs crore, when stated; else null.
- quote: ONE sentence spoken by management, copied character for character \
from the transcript, that names this item and supports its stated_status. Do \
not paraphrase, shorten, fix grammar or join sentences: the quote is checked \
against the transcript and an item whose quote is not found is thrown away. \
Never use the same sentence for two items.

STEP 7 -- ORDER AND LIMIT
At most {MAX_COMMITMENTS} commitments: first every ledger entry this call \
names, then new commitments by how much they matter -- large against the size \
of the company, with a figure and a date, before small or undated ones.

STEP 8 -- HIGHLIGHTS
List up to {MAX_HIGHLIGHTS} statements by management that an investor most \
needs from this call, most important first: changes to guidance, demand and \
order trends, margin drivers, capacity and capital plans, risks management \
admits. For each:
- quote: one or two consecutive sentences copied character for character \
from the transcript;
- caption: one plain-English line of at most 15 words saying what it means \
for the business, for a reader who is not a finance professional; no jargon, \
no figure that is not in the quote;
- tag: one of {", ".join(TAGS)};
- tone: "positive" if it is good news for the business, "negative" if it is \
bad news or a risk, "neutral" if neither.
"""

MATCH_PROMPT = """You keep a ledger of the commitments an Indian listed \
company's management has made on its earnings calls. You are given the ledger \
so far and the commitments read from the company's latest call, each numbered.

For each numbered commitment, give the id of the ledger entry that is the same \
commitment, or null if none is. The same commitment is often named differently \
on different calls ("fifth die-casting plant at Pune", "the Pune facility"), \
and its figure or date may have changed since: that is still the same entry. \
It is the same entry only when it is the same deliverable: the same plant or \
project, or the same target metric for the same goal. Guidance or a target for \
a different fiscal year is a different entry. Use each ledger id at most once. \
Answer for every numbered commitment."""


# -- request 1: one call ------------------------------------------------------

def extract_messages(
    company: str, symbol: str, call_date: str, text: str, ledger: list[dict[str, Any]] | None = None
) -> list[dict[str, str]]:
    """The reading request; with ``ledger``, the open entries so far, for the model to answer by id."""
    header = f"Company: {company or symbol} ({symbol})\nCall date: {call_date or 'unknown'}\n\n"
    if ledger:
        header += "Ledger from earlier calls:\n" + "\n".join(_line(f"{e['id']}:", e) for e in ledger) + "\n\n"
    return [
        {"role": "system", "content": EXTRACT_PROMPT},
        {"role": "user", "content": header + "Transcript:\n" + _shortened(text)},
    ]


def ledger_matches(commitments: list[dict[str, Any]], ledger: list[dict[str, Any]]) -> dict[int, str | None]:
    """The ids a reading given the ledger answered with, checked as a match reply is."""
    reply = {"matches": [{"item": n, "ledger_id": c.get("ledger_id")} for n, c in enumerate(commitments, 1)]}
    return parse_matches(reply, ledger, len(commitments))


def extract_body(provider, company: str, symbol: str, call_date: str, text: str, ledger=None) -> dict[str, Any]:
    """The request reading one call, given the open ledger when there is one; sent alone or in a batch."""
    return request_body(
        provider, extract_messages(company, symbol, call_date, text, ledger),
        schema=EXTRACT_SCHEMA, name="call_commitments", max_tokens=EXTRACT_OUTPUT_TOKENS,
    )


def request_extract(session, provider, company: str, symbol: str, call_date: str, text: str, ledger=None):
    """``(extraction, usage)`` for one call, given the open ledger when there is one."""
    return _post(session, provider, extract_body(provider, company, symbol, call_date, text, ledger), 240)


def verify_extraction(extraction: dict[str, Any], text: str) -> tuple[dict[str, Any], int]:
    """The extraction with every item whose quote is not in the transcript removed, and how many went."""
    normalised = _normalise(text)
    kept: dict[str, list[dict[str, Any]]] = {}
    dropped = 0
    for key in ("commitments", "highlights"):
        items = [item for item in extraction.get(key) or [] if isinstance(item, dict)]
        kept[key] = [item for item in items if quote_found(item.get("quote"), normalised)]
        dropped += len(items) - len(kept[key])
    return kept, dropped


# -- request 2: this call against the ledger ----------------------------------

def _value(item: dict[str, Any]) -> str:
    low, high = item.get("value_low"), item.get("value_high")
    if low is None and high is None:
        return ""
    figure = f"{low}" if high in (None, low) else f"{low}-{high}"
    return f"{figure} {item.get('unit') or ''}".strip()


def _line(prefix: str, item: dict[str, Any]) -> str:
    parts = [item.get("type"), item.get("metric"), _value(item), f"due {item.get('due')}" if item.get("due") else ""]
    return f"{prefix} {item.get('title')} [{'; '.join(p for p in parts if p)}]"


def match_messages(ledger: list[dict[str, Any]], commitments: list[dict[str, Any]]) -> list[dict[str, str]]:
    entries = "\n".join(_line(f"{entry['id']}:", entry) for entry in ledger)
    items = "\n".join(
        _line(f"{n}.", item) + f'\n   said: "{item.get("quote")}"' for n, item in enumerate(commitments, 1)
    )
    return [
        {"role": "system", "content": MATCH_PROMPT},
        {"role": "user", "content": f"Ledger:\n{entries}\n\nLatest call:\n{items}"},
    ]


def request_match(session, provider, ledger, commitments) -> tuple[dict[int, str | None], dict[str, Any]]:
    """Ledger id (or None) for each commitment, by its 1-based number."""
    body = request_body(
        provider, match_messages(ledger, commitments),
        schema=MATCH_SCHEMA, name="ledger_match", max_tokens=MATCH_OUTPUT_TOKENS,
    )
    reply, usage = _post(session, provider, body, 120)
    return parse_matches(reply, ledger, len(commitments)), usage


def parse_matches(reply: dict[str, Any], ledger: list[dict[str, Any]], count: int) -> dict[int, str | None]:
    """The model's answer, keeping only real ids for real items; anything else is unmatched."""
    ids = {entry["id"] for entry in ledger}
    found: dict[int, str | None] = {}
    for row in reply.get("matches") or []:
        number, entry = row.get("item"), row.get("ledger_id")
        if isinstance(number, int) and 1 <= number <= count and number not in found:
            found[number] = entry if entry in ids else None
    return {number: found.get(number) for number in range(1, count + 1)}


# -- the ledger, in code ------------------------------------------------------

_QUARTER = re.compile(r"\bQ([1-4])\s*'?\s*FY\s*'?(\d{2,4})\b", re.IGNORECASE)
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = re.compile(rf"\b({'|'.join(_MONTHS)})[a-z]*\.?\s*'?(20\d\d)\b", re.IGNORECASE)
_CY = re.compile(r"(?:\b([QH])([1-4])\s*)?\bCY\s*'?(\d{4}|\d{2})\b", re.IGNORECASE)
#: A year alone: not the "Q2" of "Q2 2027" (whose year it is, is not said), nor either end of "2029-2031".
_BARE_YEAR = re.compile(r"(?<![\d-])(20\d\d)(?!\s*[-\u2013]\s*\d)")
_QUARTER_END = ((6, 30), (9, 30), (12, 31), (3, 31))


def _month_end(year: int, month: int) -> date:
    return date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)


def due_end(due: Any, said: str | None = None) -> date | None:
    """The last day of the period ``due`` names, for ordering a moved date; None when it names none.

    ``said`` is the call's date: "2026" on a call held after March 2026 can only be the calendar year.
    The dashboard reads dates the same way (``dashboard/lib/commitments.mjs`` dueEnd).
    """
    text = str(due or "")
    quarter = _QUARTER.search(text)
    if quarter:
        year = int(quarter.group(2))
        year += 2000 if year < 100 else 0
        month, day = _QUARTER_END[int(quarter.group(1)) - 1]
        return date(year if month == 3 else year - 1, month, day)
    quarters = period_quarters(text)
    if quarters:
        return quarters[-1]
    if "FY" in text.upper():
        return None
    month = _MONTH.search(text)
    if month:
        return _month_end(int(month.group(2)), _MONTHS.index(month.group(1).lower()) + 1)
    calendar = _CY.search(text)
    if calendar:
        year = int(calendar.group(3)) + (2000 if len(calendar.group(3)) == 2 else 0)
        part = {"Q": 3, "H": 6}.get((calendar.group(1) or "").upper())
        return _month_end(year, min(12, part * int(calendar.group(2))) if part else 12)
    bare = _BARE_YEAR.search(text)
    if bare and not re.search(r"\b[QH][1-4]\b", text, re.IGNORECASE):
        # An Indian company's "by 2030" is its FY30: read as December, the
        # same goal restated as "FY30" showed as three quarters early.
        fiscal = date(int(bare.group(1)), 3, 31)
        return date(fiscal.year, 12, 31) if said and said[:10] > fiscal.isoformat() else fiscal
    return None


def check_status(stated: str, previous_due: Any, due: Any, *, is_new: bool, said: str | None = None) -> str:
    """The status a call gives an entry.

    What management says wins when it names progress. Otherwise a due date
    that moved decides it -- later is delayed, sooner is ahead -- and a
    commitment first heard on this call is new. A repetition is only
    mentioned: on track needs management's word for it, because given the
    ledger the model read "on track" into general remarks (6 of 14 sampled,
    16 Dec 2026).
    """
    if stated in ("done", "dropped", "delayed", "ahead"):
        return stated
    if is_new:
        return "new"
    before, now = due_end(previous_due, said), due_end(due, said)
    if before and now and now > before:
        return "delayed"
    if before and now and now < before:
        return "ahead"
    return "on_track" if stated == "on_track" else MENTIONED


def _check(call: dict[str, Any], item: dict[str, Any], status: str) -> dict[str, Any]:
    return {
        "call_date": call["call_date"],
        "status": status,
        "title_as_said": item.get("title"),
        "value_low": item.get("value_low"),
        "value_high": item.get("value_high"),
        "unit": item.get("unit"),
        "due": item.get("due"),
        "stated_status": item.get("stated_status"),
        "quote": item.get("quote"),
    }


def apply_call(
    ledger: list[dict[str, Any]],
    call: dict[str, Any],
    commitments: list[dict[str, Any]],
    matches: dict[int, str | None],
    symbol: str,
) -> list[dict[str, Any]]:
    """The ledger after one call (a new list; entries are updated in place).

    ``matches`` maps each commitment's 1-based number to a ledger id or None.
    An entry the call did not mention counts towards silent.
    """
    by_id = {entry["id"]: entry for entry in ledger}
    mentioned: set[str] = set()
    ledger = list(ledger)
    # One sentence offered as progress on several items is a general remark
    # ("revenue from dredging shall see a phenomenal jump" backed five KMEW
    # targets, 16 Dec 2026): it is a mention of each, not news of any.
    shared = {q for q, n in Counter(_normalise(i.get("quote") or "") for i in commitments).items() if n > 1}
    for number, item in enumerate(commitments, 1):
        stated = item.get("stated_status") or "stated"
        if stated == "on_track" and _normalise(item.get("quote") or "") in shared:
            stated = "stated"
        entry = by_id.get(matches.get(number) or "")
        if entry is None and stated == "done":
            # Done on first hearing is a result, not a commitment: the model
            # listed last year's achievements as done (29 at BHARTIARTL, 16 Dec 2026).
            continue
        if entry is None:
            status = check_status(stated, None, item.get("due"), is_new=True)
            entry = {
                "id": f"{symbol}-{len(ledger) + 1}",
                "type": item.get("type"),
                "first_call": call["call_date"],
                "first_due": item.get("due"),
                "checks": [],
            }
            ledger.append(entry)
            by_id[entry["id"]] = entry
        else:
            status = check_status(stated, entry.get("due"), item.get("due"), is_new=False, said=call["call_date"])
        entry["checks"].append(_check(call, item, status))
        for field in ("title", "metric", "value_low", "value_high", "unit"):
            entry[field] = item.get(field)
        # A call that names no date keeps the one last given.
        entry["due"] = item.get("due") or entry.get("due")
        entry.update(status=status, last_call=call["call_date"], silent_calls=0)
        mentioned.add(entry["id"])
    for entry in ledger:
        if entry["id"] in mentioned or entry.get("status") in CLOSED:
            continue
        entry["silent_calls"] = int(entry.get("silent_calls") or 0) + 1
        # Only a dated commitment can be overdue for news; an undated figure
        # went "silent" whenever a call simply did not restate it.
        if entry.get("due") and entry["silent_calls"] >= SILENT_AFTER_CALLS:
            entry["status"] = "silent"
    return ledger
