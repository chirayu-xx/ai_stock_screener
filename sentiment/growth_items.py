"""What an order, plant or acquisition filing says about growth: how much, over how long, by when, on top of what.

SEBI fixes what such a filing must state (Regulation 30, Schedule III: an order's size and time, a plant's existing
capacity, its use and what is added, an acquired business's turnover). A company files it twice: as a PDF whose
table carries those lines, and, since December 2026, as NSE's structured form with a field for each. So there is one
record, an *item*, and two ways to fill it: ``read_form`` by code, and ``checked`` from what a model copied out of a
PDF (``sentiment.growth_filings``), which keeps only what the filing prints. Nothing scores an item.

An item's figures are kept as printed (``text``) beside what they were converted to; one that cannot be trusted is
left out and named in ``held`` with the reason.
"""

from __future__ import annotations

import html
import re
from datetime import date, timedelta
from typing import Any

from screener.announcement_detail import rupee_amounts
from screener.business_figures import in_unit
from screener.numeric import round_half_up
from sentiment.commitments import due_end
from sentiment.company_facts import amount as converted
from sentiment.outlook import _normalise

#: What an item can be, and how far along each can be.
STAGES = {
    "order": ("lowest_bidder", "awarded", "signed", "ended"),
    "capacity": ("planned", "building", "started", "delayed", "ended"),
    "acquisition": ("agreed", "completed", "delayed", "ended"),
    "sale": ("agreed", "completed", "delayed", "ended"),
    "tie_up": ("agreed", "ended"),
}
MONEY = ("amount", "yearly", "sales")
#: NSE's form asks for rupees; below ₹1 lakh the field was filled in crore (Aarvi's "12.53", 14 Dec 2026).
MIN_FORM_RUPEES = 1e5
#: The field and the words may round one order differently (₹3,440.09 crore beside "INR 3400 Crores", Solar, 29 Dec 2026).
SAME = 0.02
TEXT_CHARS = 160

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_NUMBER = r"\d[\d,]*(?:\.\d+)?"
_NOTHING = re.compile(r"\W*(?:n\.?\s?a\.?|nil|none|not (?:applicable|available|disclosed|ascertainable)|confident?ial|0+(?:\.0+)?)?\W*", re.IGNORECASE)


def _said(text: Any) -> str:
    """The words a filing gives, or "" where it says there are none."""
    said = " ".join(str(text or "").split())
    return "" if _NOTHING.fullmatch(said) else said


# --- figures ---------------------------------------------------------------

#: Currencies the figures converter has no name for, by their codes (in capitals: "CAD", never "cad").
_CODES = "(?-i:AED|AUD|BDT|BRL|CAD|CHF|CNY|DZD|GBP|HKD|IDR|JPY|KES|KRW|LKR|MYR|NGN|NPR|OMR|PLN|QAR|RMB|RUB|SAR|SEK|SGD|THB|TRY|VND|ZAR)"
_CURRENCY = rf"(?:₹|\brs\b\.?|\binr\b|\brupees\b|\bus\s?\$|\$|\busd\b|€|\beur(?:os?)?\b|£|¥|\b{_CODES}\b)"
_SCALE = r"(?:lakhs?\s+crores?|crores?|crs?|lakhs?|lacs?|millions?|mn|billions?|bn)"
_SIZE = re.compile(rf"({_NUMBER}(?:\s*%?\s*(?:-|–|to)\s*{_NUMBER})?)\+?\s*[-–]?\s*((?:{_SCALE}\b\.?\s*)?)([^\d,;:(]{{0,40}})", re.IGNORECASE)
_SQUARE_FEET = re.compile(r"\bsq(?:uare|\.)?\s*(?:ft|feet|foot)\b\.?", re.IGNORECASE)
_WEIGHTS = ("tonnes", "tonnes/annum", "mt", "mt/annum", "million tonnes")
#: Where a unit stops and the sentence goes on: "30 mtpa by way of", "10 beds in Ludhiana".
_UNIT_ENDS = re.compile(
    r"\s*(?:[–—]|\s-\s|(?<!\bsq)\.\s|\b(?:by|with|at|in|for|from|and|or|which|comprising|including|consisting|during|across|under|capacity|approx\w*|as|on|"
    r"is|are|will|to|the|each|having|through|new|additional)\b).*$", re.IGNORECASE | re.DOTALL)


def size(text: Any) -> dict[str, Any] | None:
    """The first quantity in ``text`` with its unit: "30 mtpa by way of 4 locations" is 30 mtpa. None where it gives none."""
    said = _SQUARE_FEET.sub("sq ft", _said(text))
    found = _SIZE.search(said)
    if not found:
        return None
    if re.search(rf"{_CURRENCY}\s*~?\s*$", said[:found.start(1)], re.IGNORECASE):
        return money(said)  # a capacity told in rupees of output: "INR 150 Crore Manufacturing capacity" (Naman, 19 Aug 2026)
    unit = "%" if found.group(3).startswith("%") else _UNIT_ENDS.sub("", found.group(3)).strip(" .-")
    read = converted(found.group(1), f"{found.group(2)} {unit}") if unit else None
    if read is None:
        return None
    low, high, counted = read
    counted = re.sub(r"^tonnes\b.*?(/annum)?$", r"tonnes\1", counted)  # "tonnes boards/annum"
    # "5,25,000 MTPA" is metric tonnes and "30 MTPA" million ones: the figures' own rule tells them apart.
    yearly = "tonnes/annum" if counted.endswith("/annum") else "tonnes"
    if weighed := counted in _WEIGHTS and in_unit({"value_low": low, "value_high": high, "base_unit": counted}, yearly):
        low, high, counted = *weighed, yearly
    return {"text": said[:TEXT_CHARS], "low": low, "high": high, "unit": counted}


_MONEY = re.compile(
    rf"{_CURRENCY}\s*~?\s*{_NUMBER}(?:\s*(?:-|–|to)\s*(?:{_CURRENCY}\s*)?{_NUMBER})?\s*(?:/-|\+)?(?:\s*(?:{_SCALE}|m)\b)?"
    rf"|{_NUMBER}\+?\s*{_SCALE}\b(?:\s*(?:us dollars?|dollars?|usd|euros?|eur|rupees|inr))?", re.IGNORECASE)


def money(text: Any) -> dict[str, Any] | None:
    """The first sum of money in ``text``, in its own currency; a bare "12.53 Crore" is rupees."""
    said = _said(text)
    found = _MONEY.search(said)
    if not found:
        return None
    figure = re.sub(r"(?<=\d)\s*m\b", " million", found.group(0).replace("/-", "").replace("~", " "), flags=re.IGNORECASE)
    read = converted(figure, "")
    if read is None:
        return None
    named = re.search(_CODES, figure)
    code = named.group(0) if named else {"£": "GBP", "¥": "JPY"}.get(figure[0])
    return {"text": said[:TEXT_CHARS], "low": read[0], "high": read[1], "unit": code or read[2] or "INR"}


def _rupees(value: float, text: str = "") -> dict[str, Any]:
    return {"text": text[:TEXT_CHARS], "low": value, "high": value, "unit": "INR"}


def percent(text: Any) -> dict[str, Any] | None:
    """The first share in ``text``, in %: "75.7% during H1FY27", "90% to 95%"."""
    said = _said(text)
    found = re.search(rf"({_NUMBER})\s*%?(?:\s*(?:-|–|to)\s*({_NUMBER}))?\s*(?:%|per\s?cent)", said, re.IGNORECASE)
    if not found:
        return None
    low, high = (float(number.replace(",", "")) for number in (found.group(1), found.group(2) or found.group(1)))
    return {"text": said[:TEXT_CHARS], "low": low, "high": high, "unit": "%"}


# --- time ------------------------------------------------------------------

_COUNTS = {word: number for number, word in enumerate(["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"], 1)} | {
    "a": 1, "an": 1, "fifteen": 15, "eighteen": 18, "twenty": 20, "twenty-four": 24, "thirty": 30, "thirty-six": 36}
_SPAN = re.compile(rf"\b(\d+(?:\.\d+)?|{'|'.join(sorted(_COUNTS, key=len, reverse=True))})\s*(?:\([\w\s-]+\)\s*)?-?\s*(year|yr|month|week|day)s?\b", re.IGNORECASE)
_IN_MONTHS = {"year": 12.0, "yr": 12.0, "month": 1.0, "week": 12 / 52, "day": 12 / 365}


def _span(match: re.Match[str]) -> float:
    count = match.group(1).lower()
    return float(_COUNTS.get(count) or count) * _IN_MONTHS[match.group(2).lower()]


def months(text: Any) -> float | None:
    """How long ``text`` says, in months: the first span, and a smaller one that goes on from it ("2 years and 6 months")."""
    said = _said(text)
    found = _SPAN.search(said)
    if not found:
        return None
    more = re.compile(r"\s*(?:,|and|&)?\s*").match(said, found.end())
    joined = _SPAN.match(said, more.end())
    smaller = joined and _IN_MONTHS[joined.group(2).lower()] < _IN_MONTHS[found.group(2).lower()]
    return round_half_up(_span(found) + (_span(joined) if smaller else 0), 1)


#: A whole date, and which of its parts is the year, the month and the day.
_DATES = (
    (re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b"), (1, 2, 3)),
    (re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](20\d\d)\b"), (3, 2, 1)),
    (re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+{_MONTH},?\s*(20\d\d)\b", re.IGNORECASE), (3, 2, 1)),
    (re.compile(rf"{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,\s*|\s+)(20\d\d)\b", re.IGNORECASE), (3, 1, 2)),
)
_MONTH_YEAR = re.compile(rf"{_MONTH}['’,\s-]*(20\d\d)\b", re.IGNORECASE)
_FISCAL = re.compile(r"\b(?:(?:financial|fiscal)\s+year|F\.?\s?Y\.?)\s*(?:20)?\d\d\s*[-–/]\s*(?:20)?(\d\d)\b", re.IGNORECASE)
_WORD_PERIODS = tuple((re.compile(rf"\b{words}\b", re.IGNORECASE), short) for words, short in (
    ("first quarter", "Q1"), ("second quarter", "Q2"), ("third quarter", "Q3"), ("fourth quarter", "Q4"), ("first half", "H1"), ("second half", "H2")))
_PERIOD = re.compile(r"\b(?:([QH][1-4])\s*(?:of|,|-)?\s*(?:the\s+)?)?(?:FY|(?:financial|fiscal)\s+year)\s*'?(?:20)?(\d\d)\b", re.IGNORECASE)
_FROM_NOW = re.compile(r"\b(?:within|in|over|period|next|from|about|around)\b", re.IGNORECASE)


def _month_end(year: int, month: int) -> date:
    return date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)


def _month(word: str) -> int:
    return int(word) if word.isdigit() else _MONTHS.index(word.lower()) + 1


#: The day named is the end, whatever length is said beside it: "3 years, up to 31 March 2029".
_ENDS_ON = re.compile(r"\b(?:up\s?to|until|till|by|before|end(?:s|ing)|expir\w+)\b", re.IGNORECASE)


def _after(start: date, span: float) -> str:
    return (start + timedelta(days=int(round_half_up(span * 365 / 12, 0)))).isoformat()


def when(text: Any, filed: str | None = None) -> dict[str, str]:
    """The last day ``text`` names, ``by`` (ISO): "between FY29 and FY31" is 31 March 2031, "within 18 months" that long
    after ``filed``. A day and a length together are a start and what runs from it: ``from`` and ``by``."""
    rest = said = _said(text)
    days = []
    for pattern, (year, month, day) in _DATES:
        for match in pattern.finditer(rest):
            try:
                days.append(date(int(match[year]), _month(match[month]), int(match[day])))
            except ValueError:
                continue
        rest = pattern.sub(" ", rest)
    days += [_month_end(int(match[2]), _month(match[1])) for match in _MONTH_YEAR.finditer(rest)]
    rest = _FISCAL.sub(r"FY\1", _MONTH_YEAR.sub(" ", rest))
    for words, short in _WORD_PERIODS:
        rest = words.sub(short, rest)
    days += filter(None, (due_end(f"{match[1] or ''} FY{match[2]}".strip()) for match in _PERIOD.finditer(rest)))
    span = months(said)
    if days and span and not _ENDS_ON.search(said):
        return {"from": max(days).isoformat(), "by": _after(max(days), span)}
    if days:
        return {"by": max(days).isoformat()}
    if not span and (year := due_end(rest, filed)):  # "CY27", "during 2027"
        return {"by": year.isoformat()}
    # Counted from the filing: the contract's own start is rarely dated.
    timed = span and filed and (_FROM_NOW.search(said) or _SPAN.match(said))
    return {"by": _after(date.fromisoformat(filed[:10]), span)} if timed else {}


# --- one item --------------------------------------------------------------

_NOT_RUNNING = re.compile(r"upcoming|under (?:development|construction)|yet to|setting up|not yet", re.IGNORECASE)


def item(kind: str, stage: str | None, *, filed: str, what: Any = "", who: Any = "", amount: dict | None = None, yearly: dict | None = None,
         lasts: Any = "", due: Any = "", adds: Any = "", today: Any = "", becomes: Any = "", used: Any = "", sales: dict | None = None, sales_year: Any = "",
         owned: tuple[float | None, float | None] = (None, None), inside: bool = False, earlier: str = "", held: dict[str, str] | None = None) -> dict[str, Any]:
    """An item from what a filing states: its words become figures here and nowhere else. What it does not state is left out."""
    held = dict(held or {})
    span, now, more = months(lasts), size(today), size(adds)
    # Existing capacity told as a story ("two upcoming hospitals ... yet to open") is not what runs today.
    if now and _NOT_RUNNING.search(_said(today)):
        now, held["today"] = None, "not running yet"
    # "5% - 6% (approx.)" more is a share of today's, not a size.
    if more and more["unit"] == "%":
        more = {**more, "low": now["low"] * more["low"] / 100, "high": now["high"] * more["high"] / 100, "unit": now["unit"]} if now else None
    # "From 5,25,000 MTPA to 5,75,000 MTPA" adds the difference; a total said beside today's size and what is added needs none.
    after = size(becomes)
    if after and now and not more and after["unit"] == now["unit"] and after["low"] > now["high"]:
        more = {**after, "low": after["low"] - now["high"], "high": after["high"] - now["low"]}
    built = {
        "kind": kind, "stage": stage if stage in STAGES[kind] else None, "what": _said(what)[:200], "who": _said(who)[:120],
        "amount": amount, "yearly": yearly, "sales": sales and {**sales, "year": _said(sales_year)[:40]},
        "adds": more, "today": now, "becomes": after, "used": percent(used),
        "lasts": {"text": _said(lasts)[:TEXT_CHARS], "months": span} if span else None,
        "due": {"text": _said(due)[:TEXT_CHARS], **when(due, filed)} if _said(due) else None,
        "owned": list(owned) if owned[1] is not None else None,
        "inside": inside, "earlier": earlier, "held": held,
    }
    return {field: value for field, value in built.items() if value not in (None, "", False, {})}


# --- NSE's form ------------------------------------------------------------

_LOWEST = re.compile(r"\blowest bidder|\bL-?1\b|subject to (?:the )?award", re.IGNORECASE)
_AWARDED = re.compile(r"letters? of (?:award|intent|acceptance)|\blo[ai]\b", re.IGNORECASE)
_A_YEAR = re.compile(r"\bannual(?:ly|ised)?\b|\bper (?:year|annum)\b|\bp\.\s?a\b|\ba year\b|/\s?(?:year|annum)", re.IGNORECASE)


def form_fields(xml: str) -> list[tuple[str, str]]:
    """A form's (field, value) pairs in the order they stand: a year and its turnover are neighbours."""
    return [(name, " ".join(html.unescape(value).split())) for name, value in
            re.findall(r"<[\w-]+:(\w+)\s[^>]*contextRef[^>]*>([^<]+)<", xml) if value.strip()]


def _field(fields: dict[str, str], *starts: str) -> str:
    """The first field whose name begins so: NSE's names run to 170 letters."""
    return next((value for start in starts for name, value in fields.items() if name.startswith(start)), "")


def _number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def _form_sum(typed: float | None, words: str, held: dict[str, str]) -> dict[str, Any] | None:
    """A form's sum: what its words say where they state one, for the field is typed apart from them and has been out by
    fifteen times (Blue Cloud's ₹95 crore order, 22 Dec 2026); else the field, where it can be rupees."""
    told = money(words)
    plausible = typed is not None and typed >= MIN_FORM_RUPEES
    if told and told["unit"] == "INR":
        if plausible and not told["low"] * (1 - SAME) <= typed <= told["high"] * (1 + SAME):
            held["field"] = f"the field says {typed:.0f}, the words {told['text'][:60]}"
        return told
    if plausible:
        return _rupees(typed, words)
    if typed:
        held["amount"] = f"{typed:g} is no sum in rupees"
    return told


def _order_form(fields: dict[str, str], filed: str) -> dict[str, Any]:
    held: dict[str, str] = {}
    words, typed = _field(fields, "BroadConsideration", "BroadCommercialConsideration"), _number(_field(fields, "AmountOfTheOrders"))
    yearly = money(words) if _A_YEAR.search(words) else None
    # "Expected Annual Revenue: ~INR 47.00 crore": the words are a year of it and the field the whole, unless both are the year.
    total = _form_sum(typed, "" if yearly else words, held)
    if yearly and total and total["high"] <= yearly["high"] * (1 + SAME):
        total = None
    said = " ".join(value for name, value in fields.items() if name.startswith(("Remarks", "Significant", "Broad", "NatureOfOrders")))
    stage = ("ended" if "termination" in _field(fields, "SubTypeOfEvent").lower()
             else "lowest_bidder" if _LOWEST.search(said) else "awarded" if _AWARDED.search(said) else "signed")
    period = _field(fields, "TimePeriodByWhich", "TimePeriodToWhich")
    return item("order", stage, filed=filed, what=_field(fields, "NatureOfOrders", "SignificantTerms"), who=_field(fields, "NameOfTheEntityAwarding"),
                amount=total, yearly=yearly, lasts=period, due=period, held=held)


def _capacity_form(fields: dict[str, str], filed: str) -> dict[str, Any]:
    held: dict[str, str] = {}
    adds = _field(fields, "ProposedCapacityAddition")
    return item("capacity", "planned", filed=filed, what=adds, adds=adds, today=_field(fields, "ExistingCapacityOf"),
                used=_field(fields, "ExistingCapacityUtili"), due=_field(fields, "PeriodWithinWhich"),
                amount=_form_sum(_number(_field(fields, "InvestmentRequired")), "", held), held=held)


def _owned(text: str) -> float | None:
    value = _number(text)
    return None if value is None else round_half_up(value * 100 if value <= 1 else value, 4)


def _finished(said: str, filed: str) -> bool:
    """Whether a deal's time to complete is behind it: "completed on December 17, 2026", "10-12-2026"."""
    if re.search(r"\bcompleted\b", said, re.IGNORECASE) and not re.search(r"\b(?:be|expected|within)\b", said, re.IGNORECASE):
        return True
    return when(said).get("by", "9999") <= filed[:10]


def _acquisition_form(pairs: list[tuple[str, str]], fields: dict[str, str], filed: str) -> dict[str, Any]:
    held: dict[str, str] = {}
    years = [(year, _number(sales) or 0) for (name, year), (after, sales) in zip(pairs, pairs[1:])
             if name == "DescriptionOfFinancialYear" and after == "Turnover"]
    year, sales = max(years, default=("", _number(_field(fields, "TurnoverOfTarget")) or 0))
    before, after = _owned(_field(fields, "ExistingPercentage")), _owned(_field(fields, "PercentageOfControl"))
    due, target = _field(fields, "IndicativeTimePeriod"), _field(fields, "NameOfTheTargetEntity")
    return item("acquisition", "completed" if _finished(due, filed) else "agreed", filed=filed, what=target, who=target,
                amount=_form_sum(_number(_field(fields, "CostOfAcquisition", "AmountOfCashConsideration")), "", held),
                sales=_rupees(sales) if sales >= MIN_FORM_RUPEES else None, sales_year=year, due=due,
                owned=(before, after or before), inside=controlled(before), held=held)


def controlled(before: float | None) -> bool:
    """More of a company it already controls is money put in, not a business bought (Sunlite's own subsidiary, 15 Dec 2026)."""
    return before is not None and before > 50


def _update_form(fields: dict[str, str], filed: str) -> dict[str, Any]:
    """An update of an earlier filing: the deal closed, or its new date."""
    done, revised = _field(fields, "TransactionCompleted").lower() == "yes", _field(fields, "RevisedDate")
    kind = "sale" if re.search(r"sale|disposal", fields["UpdateForTheEvent"], re.IGNORECASE) else "acquisition"
    return item(kind, "completed" if done else "delayed" if revised else None, filed=filed, what=_field(fields, "BriefDetailsOfInitial"),
                amount=_form_sum(_number(_field(fields, "AmountOfTransactionCompleted")), "", {}),
                due=_field(fields, "DateOfTransactionCompleted") if done else revised, earlier=_field(fields, "DateOfInitialAnnouncement"))


def read_form(xml: str, filed: str) -> list[dict[str, Any]] | None:
    """The items NSE's form states, by code alone; None for a kind of form not known here, whose text a model reads.

    The form for an *awarded* order is one of those: it names its other side alike whether the company won the order
    or gave it (screener.announcements), and only the PDF says which."""
    pairs = form_fields(xml)
    fields = dict(reversed(pairs))
    if re.search(r"acqui|sale|disposal", fields.get("UpdateForTheEvent", ""), re.IGNORECASE):
        return [_update_form(fields, filed)]
    if _field(fields, "ProposedCapacityAddition"):
        return [_capacity_form(fields, filed)]
    if _field(fields, "NameOfTheTargetEntity"):
        return [_acquisition_form(pairs, fields, filed)]
    if _field(fields, "NameOfTheEntityAwarding"):
        return [_order_form(fields, filed)]
    return None


def confirmed(items: list[dict[str, Any]], pdf: str) -> bool:
    """Whether a form's PDF prints the sums the form states: the two then say one thing, and no model need read the PDF."""
    if any("held" in one for one in items):
        return False
    said = [high * 1e7 for _, _, high in rupee_amounts(" ".join(pdf.split()))]
    sums = [one[field]["high"] for one in items for field in ("amount", "yearly") if (one.get(field) or {}).get("unit") == "INR"]
    return bool(sums) and all(any(abs(value - other) <= SAME * value for other in said) for value in sums)


# --- a model's answer ------------------------------------------------------

#: A figure with the word that follows it: "100.53 crores", "250 beds", "seven years", "15%".
_COUNTED = re.compile(rf"(?<![a-z0-9.])(\d[\d ]*(?:\.\d+)?|{'|'.join(sorted(set(_COUNTS) - {'a', 'an'}, key=len, reverse=True))})(?![\d.]) ?(%|[a-z]+)?")


def printed(words: Any, text: str) -> bool:
    """Whether the filing prints ``words``: the phrase itself, or every figure in it with the word it counts.

    The words around a figure may differ: "Rs. 100.53 Crores (Incl. GST)" was thrown away because a scan reads
    "(lncl. GST)" (Kernex, 14 Jul 2026). A figure is found whole: "5%" is not in "15%", nor "50 beds" in "250 beds"."""
    said, whole = _normalise(words), _normalise(text)
    if not said:
        return False
    if f" {said} " in f" {whole} ":
        return True
    counted = _COUNTED.findall(said)
    return bool(counted) and all(_counted_in(number.strip(), word, whole) for number, word in counted)


def _counted_in(number: str, word: str, whole: str) -> bool:
    """A figure as the filing prints it. One of four digits or more is known by itself; a shorter one by its word too."""
    follows = "" if len(re.sub(r"\D", "", number)) >= 4 else rf" ?{re.escape(word[:3])}"
    return re.search(rf"(?<![a-z0-9.])(?<!\d ){re.escape(number)}(?![\d.]){follows}", whole) is not None


def checked(answers: Any, text: str, filed: str) -> list[dict[str, Any]]:
    """The items a model read in a filing's ``text``: a figure or date the filing does not print is held, never kept."""
    items = []
    for answer in answers if isinstance(answers, list) else []:
        if not isinstance(answer, dict) or answer.get("kind") not in STAGES:
            continue
        words, held = {}, {}
        for field in (*MONEY, "sales_year", "lasts", "due", "adds", "today", "becomes", "used", "owned_before", "owned_after"):
            words[field] = _said(answer.get(field))
            if words[field] and not printed(words[field], text):
                words[field], held[field] = "", "not in the filing"
        sums = {field: money(words[field]) for field in MONEY}
        # One sum given twice, as the whole and as a year of it, is the year's.
        if sums["amount"] and sums["yearly"] and sums["amount"]["high"] == sums["yearly"]["high"]:
            sums["amount"] = None
        before, after = ((percent(words[field]) or {}).get("high") for field in ("owned_before", "owned_after"))
        found = item(answer["kind"], answer.get("stage"), filed=filed, what=answer.get("what"), who=answer.get("who"), **sums,
                     **{field: words[field] for field in ("sales_year", "lasts", "due", "adds", "today", "becomes", "used")},
                     owned=(before, after),
                     # A plant is as often as not a subsidiary's: only a deal or an order can be with the company's own group.
                     inside=answer["kind"] != "capacity" and (bool(answer.get("own_group")) or controlled(before)), held=held)
        # Sold to customers, or for the company's own plants: only the reader of the whole filing can say.
        items.append(found | ({"purpose": answer["purpose"]} if answer.get("purpose") in ("new_sales", "own_use") else {}))
    return items
