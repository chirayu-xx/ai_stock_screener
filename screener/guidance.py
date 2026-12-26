"""What a company has guided for its own sales, margin and profit, by financial year.

Read from the promises ledger (``sentiment.commitments``, `workers.commitments`). A target counts only if it
is about the whole company, still stands, and its figure is printed in the call: a model wrote the ledger,
and a figure it made up would move a rank. Nothing here is estimated; an unguided year is simply absent.
Years are two-digit financial years (27 is FY27); a target that names none is under ``None``.

The names below are the plain ones. A target worded any other way, or about one part of the company, is read by
two models (`sentiment.promise_measures`) and comes here as what both said (``meant``): never add a company's
wording to the lists.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from datetime import date
from typing import Any, NamedTuple

SALES = {"revenue", "consolidated revenue", "annual revenue", "total revenue", "sales", "turnover", "topline", "top line"}
GROWTH = {"revenue growth", "revenue cagr", "consolidated revenue growth", "organic revenue growth", "sales growth",
          "topline growth", "turnover growth"}
MARGIN = {"ebitda margin", "consolidated ebitda margin", "operating ebitda margin", "operating margin"}
PROFIT = {"pat", "profit after tax", "net profit", "consolidated pat"}
CLOSED = {"dropped", "done", "silent"}
CRORE = 1e7

# The words a title about the whole company is made of. Any other word names a product, plant, region or
# customer, whose growth is not the company's.
_WHOLE_COMPANY_TEXT = """
revenue revenues growth sales top line topline turnover company consolidated overall total group annual guidance
target of rs crore crores cr inr about around approximately nearly over above more than at least by in for to
and with next year years per annum yoy year-on-year cagr fy the a an plus ebitda margin margins pat profit net
after tax operating ebit range between floor momentum maintained maintain sustain sustained raised reaffirmed
reiterated long-term medium-term long term medium on-year going forward coming three two four five full fiscal
minimum expected % from up reach reaching double doubling roughly organic reported adjusted level levels ~ -
steady-state steady state blended improve improvement improving basis stable same current last previous vs
better exceed exceeding sustainable on past be capped one its this vision digit digits mid teens teen high low
single revised higher minus or upwards end percent couple few towards toward onwards aspiration aspirational
beyond crossing cross close grow continue continues similar average d
"""
_WHOLE_COMPANY = set(_WHOLE_COMPANY_TEXT.split())
_MARGIN_GAIN = {"bps", "expansion", "gain", "every", "annually", "till", "points"}
# Words in a company's name too common to be taken as its name inside a title.
_COMMON_NAMES_TEXT = """
industries engineering chemicals solutions services systems products energy power projects india technologies
international infrastructure logistics enterprises works capital auto electronics foods pharma healthcare
hospitals
"""
_COMMON_NAMES = set(_COMMON_NAMES_TEXT.split())
_WORD = re.compile(r"[a-z][a-z'-]*")
_FIGURES = re.compile(r"\(.*?\)|fy\s*'?\d+(?:-\d+)?|h[12]|q[1-4]|[\d.,+%~&₹–—/-]+")
_SPAN = re.compile(r"cagr|years|every year|per year|per annum|year-on-year|a year|long-term|medium")
_EACH_YEAR = re.compile(r"a year|per year|every year|annual|each year|per annum")
_NUMBER_WORDS = {"ten": 10, "twelve": 12, "fifteen": 15, "twenty": 20, "twenty-five": 25, "thirty": 30, "double": 2,
                 "doubling": 2}
_PHRASES = (
    (r"high[- ]single[- ]digit", 7, 9.9), (r"mid[- ]single[- ]digit", 4, 6.9), (r"low[- ]double[- ]digit", 10, 12.9),
    (r"double[- ]digit", 10, 12), (r"(?:low|early)[- ]teens", 11, 13.9), (r"mid[- ]teens?", 14, 16.9),
    (r"high[- ]teens?", 17, 19.9), (r"(?:low|early)[- ]twenties", 20, 23.9), (r"mid[- ]twenties", 24, 26.9),
)
#: Characters either side of the quoted sentence a figure may stand in: the question, or the next answer.
AROUND = 450


class Target(NamedTuple):
    value: float
    said: str  # the newest call that repeats it
    title: str

    @property
    def spans_years(self) -> bool:
        """Whether it speaks of the years up to its date ("20% CAGR to FY29"), not of that year alone."""
        return bool(_SPAN.search(self.title.lower()))

    @property
    def each_year(self) -> bool:
        """Whether a gain is made again every year ("100 bps a year")."""
        return bool(_EACH_YEAR.search(self.title.lower()))


class Part(NamedTuple):
    """One segment that guides its own sales, and its share of the company's."""

    share: float
    sales: dict[int | None, Target]
    growth: dict[int | None, Target]


class Guidance(NamedTuple):
    """Targets by year: sales and profit in rupees, growth and margin as fractions."""

    sales: dict[int | None, Target]
    growth: dict[int | None, Target]
    margin: dict[int | None, Target]
    margin_gain: dict[int | None, Target]
    profit: dict[int | None, Target]
    parts: Mapping[str, Part] = {}

    @property
    def guides_sales(self) -> bool:
        return bool(self.sales or self.growth)

    @property
    def guides_most_sales(self) -> bool:
        """Whether its own words, for the whole or for parts that are half of it, set its sales."""
        return self.guides_sales or sum(part.share for part in self.parts.values()) >= 0.5


def none_given() -> Guidance:
    return Guidance({}, {}, {}, {}, {})


def due_year(due: str | None) -> int | None:
    """``FY27`` or ``2027`` as 27, a span as its last year; None without a date, 0 where it is no single year."""
    if not due:
        return None
    match = re.fullmatch(r"(?:FY\s?'?|20)(\d\d)", due.strip()) or re.fullmatch(
        r"FY\s?\d\d\s?-\s?(?:FY)?\s?(\d\d)", due.strip())
    return int(match[1]) if match else 0


def name_words(company: str | None, symbol: str) -> set[str]:
    """The words that name this company, which its own titles may use."""
    return set(_WORD.findall(f"{company or ''} {symbol}".lower().replace("-", " "))) - _COMMON_NAMES


def _of_company(title: str, allowed: set[str]) -> bool:
    return all(word in _WHOLE_COMPANY or word in allowed for word in _WORD.findall(_FIGURES.sub(" ", title.lower())))


def _plain(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").lower().replace(",", ""))


def _ends(entry: dict[str, Any]) -> set[float]:
    return {float(value) for value in (entry["value_low"], entry["value_high"]) if value is not None}


def _in_words(text: str, ends: set[float]) -> bool:
    return any(re.search(phrase, text) and any(low <= end <= high for end in ends) for phrase, low, high in _PHRASES)


def in_quotes(entry: dict[str, Any]) -> bool:
    """Whether a sentence stored with the target prints its figure."""
    if entry.get("planned"):
        return True
    ends, percent = _ends(entry), entry["unit"] == "%"
    for check in entry["checks"]:
        quote = _plain(check.get("quote"))
        numbers = {float(number) for number in re.findall(r"\d+(?:\.\d+)?", quote)}
        numbers |= {float(value) for word, value in _NUMBER_WORDS.items() if word in quote}
        if "billion" in quote or " bn" in quote:
            numbers |= {number * scale for number in numbers for scale in (10, 100)}
        if "million" in quote or " mn" in quote:
            numbers |= {number / 10 for number in numbers}
        if ends & numbers or (percent and _in_words(quote, ends)):
            return True
    return False


def near_quote(entry: dict[str, Any], quote: str | None, call_text: str | None) -> bool:
    """Whether the call prints the figure close to the stored sentence."""
    quote, text = _plain(quote), _plain(call_text)
    place = text.find(quote[:60]) if len(quote) > 25 else -1
    if place < 0:
        return False
    window = text[max(0, place - AROUND): place + len(quote) + AROUND]
    ends, percent = _ends(entry), entry["unit"] == "%"
    for end in ends:
        number = re.escape(f"{end:g}")
        shape = (rf"{number}(?:\.0)?\s?(?:%|per ?cent|to \d+(?:\.\d+)?\s?%|-\s?\d+(?:\.\d+)?\s?%)" if percent
                 else rf"{number}(?:\.0)?[^.]{{0,25}}crore")
        if re.search(rf"(?<![\d.]){shape}", window):
            return True
    return percent and _in_words(window, ends)


def _kind(metric: str, unit: str) -> str | None:
    if unit == "rs crore":
        return "sales" if metric in SALES else "profit" if metric in PROFIT else None
    if unit == "%":
        return "growth" if metric in GROWTH else "margin" if metric in MARGIN else None
    if unit in ("bps", "basis points") and re.search(r"ebitda margin|operating margin", metric):
        return "margin_gain"
    return None


def _lower_in_title(value: float, high: float | None, title: str) -> float:
    """Where the title and the stored figure disagree, the lower of the two."""
    bare = re.sub(r"fy\s*'?\d+|20\d\d|\(.*?\)|\d+(?:-\d+)? (?:years|quarters|months)", " ", title.lower().replace(",", ""))
    said = [float(number) for number in re.findall(r"\d+(?:\.\d+)?", bare)]
    if not said or value in said or high in said:
        return value
    return min([value, *(number for number in said if value / 2 <= number <= value * 2)])


#: A measure as `sentiment.promise_measures` names it -> the metric and unit it is read under here.
_AS_READ = {
    "sales": ("revenue", "rs crore"), "sales_growth": ("revenue growth", "%"), "ebitda_margin": ("ebitda margin", "%"),
    "ebitda_margin_gain": ("ebitda margin", "bps"), "net_profit": ("net profit", "rs crore"),
}
Meaning = tuple[str, str, float, float]  # the part of the company ("" for all of it), the measure, its low and high end


def standing(entries: Iterable[dict[str, Any]], since: str) -> list[dict[str, Any]]:
    """The targets with a figure and no odd date that still stand. ``since``: the oldest call that may be the last to
    repeat one, unless the company has held none since."""
    entries = list(entries)
    since = min(since, max((entry["last_call"] for entry in entries), default=since))
    return [entry for entry in entries
            if entry["type"] in ("guidance", "target") and entry["status"] not in CLOSED and entry["last_call"] >= since
            and not (entry["value_low"] is None and entry["value_high"] is None) and due_year(entry["due"]) != 0]


def plain(entry: dict[str, Any], names: set[str]) -> str | None:
    """The kind of a target whose own words say it, and that it is the whole company's; else None.

    A figure from `screener.planned_figures` is never plain: what its sentence says is for the models to judge.
    """
    if entry.get("planned"):
        return None
    kind = _kind((entry["metric"] or "").lower(), (entry["unit"] or "").lower())
    return kind if kind and _of_company(entry["title"], names | (_MARGIN_GAIN if kind == "margin_gain" else set())) else None


def _as_meant(entry: dict[str, Any], meanings: Iterable[Meaning]) -> Iterable[tuple[str, str, dict[str, Any]]]:
    for part, measure, low, high in meanings:
        if measure in _AS_READ:
            metric, unit = _AS_READ[measure]
            yield part, _kind(metric, unit), entry | {"value_low": low, "value_high": high, "metric": metric, "unit": unit}


def read(
    entries: Iterable[dict[str, Any]],
    *,
    since: str,
    sales: float | None,
    names: set[str],
    printed: Callable[[dict[str, Any]], bool],
    meant: Callable[[dict[str, Any]], Iterable[Meaning]] = lambda entry: (),
    shares: Mapping[str, float] | None = None,
) -> Guidance:
    """The targets that still stand (`standing`). ``sales``: its last year's, in rupees, to refuse a target of another
    size. ``meant``: what a target the plain rules cannot read says; ``shares``: each segment's share of sales.
    The newest call wins a year; of two said in one call, the lower. The low end of a range is what is taken."""
    found, parts = none_given(), {name: Part(share, {}, {}) for name, share in (shares or {}).items()}
    for entry in standing(entries, since):
        own = plain(entry, names)
        for part, kind, said in [("", own, entry)] if own else _as_meant(entry, meant(entry)):
            if part and (part not in parts or kind not in ("sales", "growth")):
                continue
            size = sales and sales * (parts[part].share if part else 1)
            if (value := _worth(kind, said, size)) is None or not printed(said):
                continue
            held = getattr(parts[part] if part else found, kind)
            target, year = Target(value, entry["last_call"], entry["title"]), due_year(entry["due"])
            if year not in held or (target.said, -target.value) > (held[year].said, -held[year].value):
                held[year] = target
    return found._replace(parts={name: part for name, part in parts.items() if part.sales or part.growth})


#: A figure this many days newer than the ledger's is another quarter's word.
NEWER_DAYS = 45


def filled(own: Guidance, planned: Guidance, this_year: int) -> Guidance:
    """The ledger's targets, with what only the planned figures hold, or hold from a later quarter.

    Where both speak of one call the ledger is right more often: it follows a target from call to call, and a
    figure may be the one it replaced. Undated growth fills in only where the ledger holds nothing past this year.
    """
    def newer(target: Target, held: Target) -> bool:
        return (date.fromisoformat(target.said[:10]) - date.fromisoformat(held.said[:10])).days >= NEWER_DAYS

    def with_new(held: dict[int | None, Target], found: dict[int | None, Target]) -> dict[int | None, Target]:
        return held | {due: target for due, target in found.items() if due not in held or newer(target, held[due])}

    later = any(due is None or due > this_year for due in (*own.sales, *own.growth))
    growth = {due: target for due, target in planned.growth.items() if due is not None or not later}
    parts = dict(planned.parts) | {
        name: part if name not in planned.parts else Part(
            part.share, with_new(part.sales, planned.parts[name].sales), with_new(part.growth, planned.parts[name].growth))
        for name, part in own.parts.items()}
    return Guidance(with_new(own.sales, planned.sales), with_new(own.growth, growth), with_new(own.margin, planned.margin),
                    with_new(own.margin_gain, planned.margin_gain), with_new(own.profit, planned.profit), parts)


def _worth(kind: str, entry: dict[str, Any], sales: float | None) -> float | None:
    """The figure in rupees or as a fraction; None for one of an impossible size."""
    value = entry["value_low"] if entry["value_low"] is not None else entry["value_high"]
    if kind == "margin_gain" and not 0 < value <= 1000:
        return None
    if kind == "sales" and sales and not 0.6 <= value * CRORE / sales <= 12:
        return None
    if kind in ("sales", "growth"):
        value = _lower_in_title(value, entry["value_high"], entry["title"])
    return value * (CRORE if kind in ("sales", "profit") else 1e-4 if kind == "margin_gain" else 0.01)
