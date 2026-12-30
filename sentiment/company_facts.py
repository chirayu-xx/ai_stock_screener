"""Every figure a company states about itself on a call or in a deck, with its sentence.

The model copies a figure as it is printed; code turns it into a number and one unit, and
checks it against the document (`verify_fact`). A fact that fails keeps its reason and is
never shown. Display evidence: nothing scores it. Design: docs/company_facts_design.md.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from decimal import Decimal
from functools import cache
from typing import Any

from screener.business_figures import drivers_of, groups, part_name, period_name
from sentiment.outlook import ExtractionError, _normalise, _post, quote_found, request_body
from sentiment.slide_panels import Slide

PROMPT_VERSION = "2026-12-20"
#: A part is short enough for one reply to hold all its figures: a deck is little but figures. Spaces not counted.
PART_CHARACTERS = {"transcript": 13_000, "presentation": 2_500}
MAX_FACTS = 150
OUTPUT_TOKENS = 16_000
#: A part shorter than this whose reply still overflows is the model repeating itself, not a full page.
SMALLEST_PART = 1_500
TIMEOUT_SECONDS = 400
#: Why a section no reply could be had for is held: what else its document says is kept.
UNREAD = "section not read"

KINDS = ("actual", "guidance", "target")
_TEXT = {"type": "string"}
_FIELDS = {
    "scope": _TEXT,
    "basis": {"type": ["string", "null"]},
    "metric": _TEXT,
    "kind": {"type": "string", "enum": list(KINDS)},
    "figure": _TEXT,
    "unit": _TEXT,
    "negative": {"type": "boolean"},
    "period": {"type": ["string", "null"]},
    "quote": _TEXT,
}
SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["facts"],
    "properties": {
        "facts": {
            "type": "array",
            "maxItems": MAX_FACTS,
            "items": {
                "type": "object", "additionalProperties": False,
                "required": list(_FIELDS), "properties": _FIELDS,
            },
        }
    },
}

PROMPT = """You record the figures an Indian listed company states about itself, from one part of \
an earnings call or investor presentation. Return JSON only.

List every operating and financial figure about the company: volumes, capacity, utilisation, \
customers, prices and realisations, revenue, growth and margins by business, product, plant or \
geography, order book, market share, launches, mix, costs per unit, capex, debt, working capital, \
and whatever is particular to its industry. One fact per figure and period: a table row with three \
columns is three facts.

Leave out: figures about the industry, market or economy (the share of all three-wheelers sold that \
are electric is the market's), price bands ("₹25,000 and above"), figures an analyst says and management does not \
confirm, interest rates and other figures the company does not set, figures of another organisation, the \
company's founding history, dates, addresses, page and phone numbers, share-price data, who holds \
the shares, awards and certificates, and any figure whose \
meaning or period column you cannot tell from this part. Work nothing out: no sums, no differences, \
no conversions.

- scope: "company", or the business, product, plant or geography the figure is about, as named.
- basis: which version of the accounts the figure is from, as the slide's title, its column heading \
or the speaker says: "consolidated", "standalone", "reported", "adjusted", "pro forma", or the one \
group entity a column is for; join two that both apply, "consolidated, adjusted". null when none is \
said. The same line in two versions is two facts.
- metric: what is measured, in a few plain words; the same words for the same thing. Say no more than \
the text does: a "margin" is a margin, not an EBITDA margin. For a rate of \
change end it with "growth yoy" or "growth qoq", and "margin change" for a change in margin.
- kind: "actual" for a period ended or what exists and runs today, "guidance" for this or the next \
fiscal year, "target" for later or undated ambitions. A project announced, approved or being built \
is never "actual": its size is "guidance" or "target".
- figure: the number copied exactly as printed, with any word that scales it: "18,945", \
"1.3-1.4 million", "INR 6,000 crores", "24%", "five". Never correct it, even if it looks wrong. \
Words such as "double" or "high single digit" are not figures: leave them out. "From 8% to \
9%" is a move, not a range: the figure is where it ends, "9%".
- unit: what the number counts, with the scale given in the table or slide heading when it is not \
beside the number: "Rs mn", "Rs crore", "%", "bps", "Rs/tonne", "beds", "million tonnes", "million subscribers" \
(never the scale alone). Add no "per" the text does not say.
- negative: true when the figure is a fall, a loss or is printed in brackets as negative.
- period: the period it describes: "Q2 FY27", "H1 FY27", "FY27", or null if none is given. FY27 is \
April 2026 to March 2027. "This quarter" is the quarter being reported, and a position "as of 30 September 2026" is "Q2 FY27".
- quote: text copied character for character that contains the figure: the sentence on a call; in a \
presentation the line or lines holding the label and the figure.

A presentation's text is set out as it stands on the slide. A figure belongs to the label in its own \
row or column, not to the one printed nearest in reading order: read down the column and along the \
row before naming it. In a stacked bar the legend's entries stand in the order of the stack. When two \
labels could claim a figure, leave it out."""

NO_CHART = "none"
CHARTS_PROMPT = """

This company's industry is watched by the charts below, each with its unit and what it means. Finding their \
figures is the main task. Take the charts one at a time and look through the whole part for each: tables, bars, \
tiles, pies, footnotes and sentences. List every point there is, for every period and every part of the company \
shown, not only the latest or the total. Then list the other figures.

- chart: the key of the one chart whose meaning the figure is exactly, or "none". The test: would an analyst put \
this very number on that chart, for this period? A number only related to it is "none".
- A total is not what was added to it or planned for it: 606 restaurants open is a store count, 31 added is not. A \
level is not its growth. One order, deal or project is not the total. An industry's, a market's or a rival's figure \
is no point of the company's: leave it out.
- scope: the whole company only for its own total. A column, bar or row for a part of it (owned, managed, \
standalone, one brand, one plant, one product) has that part as its scope.
- A month end is its quarter: "Sep-26" is "Q2 FY27", "Jun-26" "Q1 FY27", "Mar-26" "Q4 FY26".
- A chart's name often stands above its bars and its periods below them: read the title, the bar's number and the \
period under it as one fact, and quote the title with the number.

Charts:
"""

_NUMBER = r"\d[\d,]*(?:\.\d+)?"
#: "1.3-1.4 million", "10.5% to 11%", "INR 15,000 crore to INR 20,000 crore".
_RANGE_RE = re.compile(
    rf"({_NUMBER})\s*(?:%|[a-z]+(?:\s[a-z]+)?)?\s*(?:-|–|—|\bto\b|\band\b)\s*(?:[^\d\s]{{1,4}}\s*)?({_NUMBER})",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(_NUMBER)
_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
}
#: Longest first, so "lakh crore" is not read as "lakh".
_SCALES = (
    # "AUM (₹ '000 Cr)  510.0"; the apostrophe tells it from the end of "5,000 crore".
    (r"['’‘]000\s+(?:crores?|crs?)|thousand\s+(?:crores?|crs?)", 1e10),
    (r"lakhs?\s+(?:crores?|crs?)", 1e12), (r"trillions?|trn|tn", 1e12), (r"billions?|bln|bn", 1e9),
    (r"crores?|crs?", 1e7), (r"millions?|mln|mn|mio", 1e6), (r"lakhs?|lacs?", 1e5), (r"thousands?|'000s?|k", 1e3),
)
_CURRENCIES = (
    (r"us\s*\$|usd|u\.s\. dollars?|\$|dollars?", "USD"), (r"€|eur|euros?", "EUR"),
    (r"₹|`|rs\.?|inr|rupees?", "INR"),
)
#: "mt" alone is left as printed: it is million tonnes to one company and metric tonnes to another.
_TONNES = (
    (r"mn?tpa", "million tonnes per annum"), (r"kt", "thousand tonnes"), (r"mnt|mmt", "million tonnes"), (r"tpa", "tonnes per annum"),
    (r"(?:metric )?ton(?:ne)?s?", "tonnes"),
)
#: "INR mm" is millions; "12 mm" of steel is a thickness.
_MILLIONS_RE = re.compile(r"((?<![a-z])(?:inr|rs\.?|₹|us\$|usd|\$)\s*[\d.,]*\s*)mm(?![a-z])", re.IGNORECASE)
#: "First half of FY28", "by September 2027": when, not how much.
_DATE_RE = re.compile(
    r"\bFY\s*'?\d|\b(?:calendar|fiscal|financial) year|"
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", re.IGNORECASE,
)
#: "Our 1000th store": which one, not how many.
_ORDINAL_RE = re.compile(r"\d(?:st|nd|rd|th)\b", re.IGNORECASE)
#: "Gross margin up 10.5%": how far it moved, not where it stands.
_MOVED = ("up", "down", "by", "grew", "rose", "fell", "increased", "decreased", "improved", "declined", "higher", "lower",
          "widened", "expanded")
#: Park's "Peer Benchmarking: Operational" has eleven hospitals' bars; Manipal's 68% was read as Park's (Q2 FY27).
_PEERS_RE = re.compile(r"\bpeers?\b|\bbenchmarking\b", re.IGNORECASE)
_MOVE_RE = re.compile(r"growth|grew|chang|increas|decreas|expan|improv|reduc|declin|cagr|addit|added|saving", re.IGNORECASE)
#: What a model calls a figure whose column it could not read: "hospital unit, column 7" (KIMS, Q2 FY27).
_PLACEHOLDER_RE = re.compile(r"\b(?:column|row)\s*\d+\b", re.IGNORECASE)
_PERCENT_RE = re.compile(r"%|per\s?cent(?:age)?\b", re.IGNORECASE)
_BPS_RE = re.compile(r"\bbps\b|basis points?", re.IGNORECASE)


def _token(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![a-z])(?:{pattern})(?![a-z])", re.IGNORECASE)


_SCALE_RES = tuple((_token(pattern), scale) for pattern, scale in _SCALES)
_TONNE_RES = tuple((_token(pattern), name) for pattern, name in _TONNES)
_CURRENCY_RES = tuple((_token(pattern), code) for pattern, code in _CURRENCIES)


def _numbers(figure: str) -> tuple[float, float] | None:
    """The figure's number, or the two ends of its range; None where it states none."""
    if match := _RANGE_RE.search(figure):
        low, high = (float(number.replace(",", "")) for number in match.groups())
        return (low, high) if low <= high else None
    if len(found := _NUMBER_RE.findall(figure)) == 1:
        return (float(found[0].replace(",", "")),) * 2
    words = [_WORDS[word] for word in re.findall(r"[a-z]+", figure.lower()) if word in _WORDS]
    return (float(words[0]),) * 2 if not found and len(words) == 1 else None


def _scale(text: str) -> tuple[float, str]:
    for pattern, scale in _SCALE_RES:
        if pattern.search(text):
            return scale, pattern.sub(" ", text, count=1)
    return 1.0, text


def amount(figure: str, unit: str, negative: bool = False) -> tuple[float, float, str] | None:
    """``(low, high, unit)`` in rupees, tonnes, % and so on, from a figure and unit as printed.

    A scale beside the number wins over the heading's. What the number is per ("Rs/tonne",
    "Rs crore per MW") stays in the unit, whatever its own scale.
    """
    figure, unit = _MILLIONS_RE.sub(r"\1mn", figure), _MILLIONS_RE.sub(r"\1mn", unit)
    for pattern, name in _TONNE_RES:
        figure, unit = pattern.sub(name, figure), pattern.sub(name, unit)
    numbers = _numbers(figure)
    if numbers is None:
        return None
    both = f"{figure} {unit}"
    if _BPS_RE.search(both):
        kind, scale = "bps", 1.0
    elif _PERCENT_RE.search(both):
        kind, scale = "%", 1.0
    else:
        counted, _, per = re.sub(r"\s+per\s+", "/", unit, count=1, flags=re.IGNORECASE).partition("/")
        beside, _ = _scale(figure)
        heading, rest = _scale(counted)
        scale = beside if beside != 1.0 else heading
        # Not in what it is per: "INR/USD" is rupees.
        kind = next((code for pattern, code in _CURRENCY_RES if pattern.search(f"{figure} {counted}")), None)
        # "in Cr" is a scale with no unit.
        kind = kind or " ".join(re.sub(r"[^\w\s]|\bin\b", " ", rest, flags=re.IGNORECASE).split()).lower()
        if per := per.strip().lower():
            kind += f"/{'tonnes' if per == 't' else per}"
    # Through decimals: 8.2 x 1e9 in floats is 8199999999.999999.
    low, high = (float(Decimal(str(number)) * Decimal(str(scale))) for number in numbers)
    # An accountant's "(45)" is below zero, whether or not the reader said so.
    negative = negative or bool(re.fullmatch(r"\W*\(\s*[^()]*\d[^()]*\)\s*%?", figure))
    return (-high, -low, kind) if negative else (low, high, kind)


def document_words(text: str) -> str:
    """Text as figures are looked for in it: "1,890 crores" holds 1890 and not 890; "24%" holds 24."""
    text = re.sub(r"(?<=\d),(?=\d)", "", str(text).lower()).replace("%", " % ")
    text = re.sub(r"(?<=\d)(?=[a-z])|(?<=\brs)(?=\d)|(?<=\binr)(?=\d)", " ", text)
    return _normalise(text)


#: Words in a slide's quote that name no label: units, periods and comparisons.
_NOT_LABELS = frozenset({
    "rs", "inr", "cr", "crs", "crore", "crores", "mn", "million", "bn", "billion", "yoy", "qoq", "vs", "in",
    "and", "of", "the",
})
#: A verbatim quote this long is a sentence, wherever its lines break.
SENTENCE_WORDS = 6


def _on_its_row(quote: str, figure: str, rows: list[str], share: bool = True) -> bool:
    """Whether a slide row holds both the figure and most of the words its quote names it by.

    A chart's label stands away from its figure, and which is whose cannot be told from text: 40% under
    two of Hindustan Unilever's boxes went to one, Trent's 41 gross openings to "Net Added" (Q2 FY27).
    A figure that is no ``share`` is not the row's "100%".
    """
    figure_re = re.compile(rf"(?<!\S){re.escape(figure)}(?!\S){'' if share else '(?! %)'}")
    words = {word for word in quote.split() if word.isalpha()} - _NOT_LABELS
    # "Captive 2W & 3W Finance" shares its letters with the row below; "T&D" is nothing but letters.
    label = {word for word in words if len(word) > 1} or words
    return bool(label) and any(
        figure_re.search(row) and 2 * len(label & set(row.split())) > len(label) for row in rows
    )


def _across_a_page(quote: str, document: str) -> bool:
    """Whether the quote runs over a page break, the page's header and footer printed inside it."""
    words = quote.split()
    return any(
        re.search(
            rf"{re.escape(' '.join(words[:at]))} (?:\S+ ){{0,30}}page \d+ (?:\S+ ){{0,30}}{re.escape(' '.join(words[at:]))}",
            document,
        )
        for at in range(3, len(words) - 2)
    )


_COLUMN_RE = re.compile(
    # "Var. vs FY26" is a growth, not FY26's column.
    r"(?:(?:var|variance|change|growth) )?(?:vs|over) (?:(?:q[1-4]|[12]? ?h[12]?|(?:12|[369]) ?m)\s*)?[fh]y\s*(?:20)?\d\d\b|"
    r"(?P<period>(?:(?:q[1-4]|[12]? ?h[12]?|(?:12|[369]) ?m)\s*)?[fh]y\s*(?:20)?\d\d\b)|(?:qoq|yoy|growth|change|variance|var)(?: (?:growth|change|%))*")


#: A table's row: its label, then nothing but numbers.
_TABLE_ROW_RE = re.compile(r"(?P<label>[a-z].*?)(?P<numbers>(?: (?:rs |inr )?\d[\d.]*(?: (?:%|bps|x|rs|cr|crore|mn|bn))?)+)")


def _printed_period(match: re.Match[str]) -> str | None:
    """`_COLUMN_RE`'s period by its one name: `document_words` parts "9M FY27" into "9 m fy27"."""
    return period_name(re.sub(r"^(\d+) (?=[hm])", r"\1", match["period"])) if match["period"] else None


def _columns(row: str) -> list[str | None]:
    """A table heading's columns: a period each, None for a growth; [] where the row is no such heading."""
    if re.search(r"\d", _COLUMN_RE.sub(" ", row)):
        return []  # "Sept 2026", "FY2026-27": columns this does not read
    columns = [_printed_period(match) for match in _COLUMN_RE.finditer(row)]
    return columns if sum(column is not None for column in columns) > 1 else []


def _of_another_period(fact: dict[str, Any], rows: list[str]) -> bool:
    """Whether the figure stands in its row under a heading of another period than it was read with.

    Judged on the row most like the figure's, and only where the nearest heading above has as many columns as it has
    numbers. KIMS's ARPOB of FY26 was
    read as Q2 FY27's, from half a slide whose headings were in the other half (20 Dec 2026).
    """
    stated, number = period_name(fact["period"]), _NUMBER_RE.search(document_words(fact["figure"]))
    if stated is None or number is None:
        return False
    # By its name or by its quote: "average revenue per occupied bed" is printed ARPOB.
    metric, quoted = ({word for word in document_words(text).split() if word.isalpha() and len(word) > 1} - _NOT_LABELS
                      for text in (fact["metric"], fact["quote"]))
    columns, best, fits = [], 0, True
    for row in rows:
        if heading := _columns(row):
            columns = heading
            continue
        table = _TABLE_ROW_RE.fullmatch(row)
        numbers = re.findall(r"\d[\d.]*", table["numbers"]) if table else []
        said = set(table["label"].split()) if table else set()
        alike = len((metric | quoted) & said)
        # "EBIT margin" is not the row of an EBITDA margin.
        its_row = any(2 * len(label & said) > len(label) for label in (metric, quoted))
        if number[0] not in numbers or len(numbers) != len(columns) or not its_row or alike < best:
            continue
        # Under a growth's heading it is of a period the heading does not say.
        fit = bool({stated, None} & {column for column, printed in zip(columns, numbers) if printed == number[0]})
        best, fits = alike, fit or (fits and alike == best)
    return not fits


def _says_its_period(fact: dict[str, Any], said: str, rows: list[str]) -> bool:
    """Whether the figure is a sentence's that names no other period: no column over it says otherwise."""
    named = {_printed_period(match) for match in _COLUMN_RE.finditer(said) if match["period"]}
    # A table's row is no sentence: nothing but numbers after its label.
    prose = len(said.split()) >= SENTENCE_WORDS and (bool(named) or not _TABLE_ROW_RE.fullmatch(said))
    return prose and named <= {period_name(fact["period"])} and f" {said} " in f" {' '.join(rows)} "


def _title(slide: str) -> str:
    return next((" ".join(line.split()) for line in slide.splitlines() if line.strip()), "")


def _title_part(slide: str) -> str:
    """The part a slide's title ends with, "Motor" of "Comprehensive Product Portfolio: Motor"; "" where none."""
    _, colon, tail = _title(slide).rpartition(": ")
    return part_name(tail) if colon else ""


def _pages_of(said: str, needle: str, fact: dict[str, Any], pages: list[list[str]], source: str) -> list[int]:
    """The pages, from 1, that bear the quote out. A call is one page.

    Of several, those that name most of the figure's part: "65% Occupancy" was Bangalore's, on the slide after
    another region's 65% (Apollo, Q2 FY27).
    """
    metric = document_words(fact["metric"])
    share = "%" in fact["figure"] + fact["unit"] or not fact["unit"]
    part = set(document_words(part_name(fact["scope"])).split())  # "company" names none
    found_on, most = [], -1
    for number, rows in enumerate(pages, 1):
        text = " ".join(rows)
        if source == "transcript":
            found = quote_found(said, text, min_words=2) or _across_a_page(said, text)
        else:
            # The label by its quote, or by the metric's name: a model quotes "H1 FY27 2,903" of an occupied beds row.
            found = (quote_found(said, text, min_words=SENTENCE_WORDS) or _on_its_row(said, needle, rows, share)
                     or _on_its_row(metric, needle, rows, share))
        if found and (named := len(part & set(text.split()))) >= most:
            found_on = [*(found_on if named == most else []), number]
            most = named
    return found_on


def _clean(fact: dict[str, Any]) -> dict[str, Any]:
    """A reply's fact with every field there and of its type: a free model does not always keep to the schema."""
    text = {name: " ".join(str(fact[name]).split()) if isinstance(fact.get(name), (str, int, float)) else ""
            for name in _FIELDS}
    chart = fact.get("chart")
    # A stored figure checked again keeps the chart and part its name was settled as.
    kept = {name: fact.get(name) for name in ("named", "driver", "part")} if fact.get("named") else {}
    kept |= {"placed": fact["placed"]} if fact.get("placed") else {}
    return {**text, **kept, "negative": fact.get("negative") is True, "basis": text["basis"] or None, "period": text["period"] or None,
            **({"chart": chart} if isinstance(chart, str) else {})}


def _names_nothing(quote: str) -> bool:
    """Whether a quote is one number alone: ICICI AMC's "15.5" was a sentence's, of another year. A row of them has a place."""
    said = document_words(quote)
    return not re.search(r"[a-z]{2}", said) and len(_NUMBER_RE.findall(said)) < 2


def _contradicted(fact: dict[str, Any], slides: list[Slide] | None, page: int) -> bool:
    period = period_name(fact["period"])
    return bool(slides and period and page <= len(slides)) and slides[page - 1].contradicts(fact["figure"], period)


def _measured_from(period: str) -> tuple[str, ...]:
    """The periods a growth in ``period`` is measured from: the same one a year before and, for a quarter, the last one."""
    part, _, year = period.rpartition("FY")
    earlier = [f"{part}FY{int(year) - 1:02d}"]
    if part.startswith("Q"):
        quarter = int(part[1])
        earlier.append(f"Q{quarter - 1} FY{year}" if quarter > 1 else f"Q4 FY{int(year) - 1:02d}")
    return tuple(earlier)


def _on_a_chart(fact: dict[str, Any], slides: list[Slide], page: int | None,
                quarter: str | None) -> tuple[int | None, bool, str | None]:
    """``(page, wrong, period)``: the slide where the figure stands under its name and over its period, whether
    ``page``, where its row bears it out, has it over another period instead, and the period the axis under its bar
    gives it where the reader named another: Dodla's 19.5 is over "Q2FY26", read as Q4's."""
    period, part = period_name(fact["period"]), part_name(fact["scope"])
    names = [fact["metric"], *(_chart_names(fact["chart"]) if fact.get("chart") else ())]
    if page is not None:
        slide = slides[page - 1] if page <= len(slides) else None
        borne = slide.bears_out(fact["figure"], names, period, part, quarter) if slide else None
        if slide and not borne and _names_nothing(fact["quote"]) and not slide.in_a_table(fact["figure"]):
            return None, False, None
        return page, borne is False or _contradicted(fact, slides, page), None
    printed = [(number, slide) for number, slide in enumerate(slides, 1) if slide.prints(fact["quote"])]
    for number, slide in printed:
        if slide.bears_out(fact["figure"], names, period, part, quarter):
            return number, False, None
    axes = [(number, over) for number, slide in printed if (over := slide.period_of(fact["figure"], names))]
    if _MOVE_RE.search(fact["metric"]) or "growth" in fact["metric"].lower():
        # A growth's arrow starts over the older bar: "+4.6% YoY" over JSW Cement's H1 FY26 is H1 FY27's. 109 were moved
        # to the period they are measured from (23 Dec 2026).
        since = _measured_from(period) if period else ()
        return next((number for number, over in axes if over[0] in since), None), False, None
    if period and len(axes) == 1 and slides[axes[0][0] - 1].bears_out(fact["figure"], names, axes[0][1][0], part, quarter):
        return axes[0][0], False, axes[0][1][0]
    return None, False, None


def verify_fact(fact: dict[str, Any], pages: list[list[str]], source: str, beside: Counter | None = None,
                slides: list[Slide] | None = None, quarter: str | None = None) -> dict[str, Any]:
    """The fact with ``value_low``, ``value_high``, ``base_unit``, ``page`` (a deck's) and ``held``: why it is not
    shown, or None.

    ``pages`` is the document's pages, each its lines as `document_words` gives them. ``beside`` counts the pages the
    part's other figures are on: of two slides that could be a figure's, it is on theirs. ``slides`` say where each
    word stands, for a bar whose name is over it and not in its row, and ``quarter`` ("Q2 FY27") is the one reported.
    """
    fact = _clean(fact)
    figure = fact["figure"]
    value = amount(figure, fact["unit"], fact["negative"])
    needle, said = document_words(figure), document_words(fact["quote"])
    found_on = _pages_of(said, needle, fact, pages, source) if needle else []
    # Of slides that could be its, one that has it over another period is not; then the one its part's others are on.
    def elsewhere(number: int) -> bool:
        return source == "presentation" and (_of_another_period(fact, pages[number - 1]) or _contradicted(fact, slides, number))

    page = max(found_on, key=lambda number: (not elsewhere(number), (beside or {}).get(number, 0), -number), default=None)
    page, over_another, axis = _on_a_chart(fact, slides, page, quarter) if slides and needle else (page, False, None)
    if axis:
        fact = {**fact, "period": axis, "period_read": fact["period"]}
    if _DATE_RE.search(figure):
        value, held = None, "a date"
    elif _ORDINAL_RE.search(figure) or (needle and re.search(rf" {re.escape(needle)} (?:st|nd|rd|th) ", f" {said} ")):
        value, held = None, "a place in a row"
    elif value is None:
        held = "not one number"
    elif not needle or f" {needle} " not in f" {said} ":
        held = "figure not in its quote"
    elif page is None:
        held = "quote not in the document" if source == "transcript" else "label not on the figure's row"
    elif not value[2]:
        held = "no unit"
    elif fact["kind"] not in KINDS:
        held = "neither said nor planned"
    elif fact["scope"].lower() in ("", "scope"):
        # KEC's deck, Q2 FY27: the model wrote the field's own name for 49 figures.
        held = "no scope"
    elif _PLACEHOLDER_RE.search(fact["scope"]):
        held = "no scope"
    elif not _MOVE_RE.search(fact["metric"]) and re.search(rf" (?:{'|'.join(_MOVED)}) {re.escape(needle)} ", f" {said} "):
        held = "a move, not a level"
    elif slides and page <= len(slides) and slides[page - 1].another_groups(
            figure, f"{fact['scope']} {fact['metric']} {fact['quote']}", f"{fact['scope']} {fact['basis'] or ''} {fact['metric']}"):
        held = "another column's part"
    elif source == "presentation" and (over_another or _of_another_period(fact, pages[page - 1])) and not _says_its_period(
            fact, said, pages[page - 1]):
        held = "another column's period"
    else:
        held = None
    low, high, unit = value or (None, None, None)
    return {**fact, "value_low": low, "value_high": high, "base_unit": unit, "held": held,
            "page": page if source == "presentation" else None}


#: Columns a slide's width is laid out on.
PAGE_COLUMNS = 150


def slide_text(page) -> str:
    """One PDF page with every word where it stands, so a figure stays under or beside its label.

    Plain extraction gives a slide box by box: Coforge's offshore share came out beside "Onsite" and
    one Marico brand's revenue beside another's (Q2 FY27).
    """
    rows: list[tuple[float, list[tuple[float, str]]]] = []
    for x0, y0, _, y1, word, *_ in sorted(page.get_text("words"), key=lambda w: (w[1] + w[3], w[0])):
        middle = (y0 + y1) / 2
        if not rows or middle - rows[-1][0] > (y1 - y0) / 2:
            rows.append((middle, []))
        rows[-1][1].append((x0, word))
    scale = PAGE_COLUMNS / (page.rect.width or 1)
    lines = []
    for _, words in rows:
        line = ""
        for x0, word in sorted(words):
            # A word a letter's width after the last is the same phrase; further is another column.
            line += " " * max(1 if line else 0, int(x0 * scale) - len(line)) + word
        lines.append(line.rstrip())
    return "\n".join(lines)


def parts(text: str, source: str) -> list[str]:
    """The document in pieces one reply can cover: a call cut at line ends, a deck between slides ("\\f")."""
    if source == "transcript":
        units = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", text)).splitlines(keepends=True)
    else:
        units = [slide + "\n\f" for slide in text.split("\f") if slide.strip()]
    pieces, piece = [], ""
    for unit in units:
        # Counted without spaces: a slide's are only its layout.
        if piece and len(re.sub(r"\s", "", piece + unit)) > PART_CHARACTERS[source]:
            pieces.append(piece)
            piece = ""
        piece += unit
    return [*pieces, piece] if piece.strip() else pieces


def _heading(lines: list[str]) -> str:
    """The title and column headings above a table's rows: what its lower half cannot be read without."""
    rows = [document_words(line) for line in lines]
    last = max((number for number, row in enumerate(rows) if _columns(row)), default=min(4, len(rows) - 1))
    return "".join(line for line, row in zip(lines[:last + 1], rows) if _columns(row) or len(re.findall(r"\d[\d.]*", row)) < 3)


def halves(part: str, source: str) -> list[str]:
    """A part in two: between slides where it has several, else down the middle with the headings over both."""
    slides = [slide for slide in part.split("\f") if slide.strip()]
    if source == "presentation" and len(slides) > 1:
        sizes = [len(re.sub(r"\s", "", slide)) for slide in slides]
        at = min(range(1, len(slides)), key=lambda n: abs(sum(sizes[:n]) - sum(sizes[n:])))
        return ["".join(slide + "\f" for slide in some) for some in (slides[:at], slides[at:])]
    cut = part.rfind("\n", 0, len(part) // 2) + 1 or len(part) // 2
    heading = _heading(part[:cut].splitlines(keepends=True)) if source == "presentation" else ""
    # Each half must be shorter than the whole, or a page of headings would be halved for ever.
    return [part[:cut], (heading if len(heading) < len(part) // 3 else "") + part[cut:]]


@cache
def _chart_names(key: str) -> tuple[str, ...]:
    """Every name the dictionary has for a chart, whichever industry's: what may stand over its bars."""
    return tuple(sorted({name for group in groups().values() for d in group["drivers"] if d["key"] == key
                         for name in (*d["names"], d["label"])}))


def _charts(group: str) -> tuple[str, dict[str, Any]]:
    """What the reader is told of an industry's charts, and the reply's shape with the chart of each figure."""
    drivers = drivers_of(group)
    told = CHARTS_PROMPT + "\n".join(f"{d['key']} | {d['label']}, {d['unit']} | {d['means']}" for d in drivers)
    fields = {**_FIELDS, "chart": {"type": "string", "enum": [*(d["key"] for d in drivers), NO_CHART]}}
    item = {**SCHEMA["properties"]["facts"]["items"], "required": list(fields), "properties": fields}
    facts = {**SCHEMA["properties"]["facts"], "items": item}
    return told, {**SCHEMA, "properties": {"facts": facts}}


def request_facts(session, provider, symbol: str, source: str, filed_on: str, quarter: str, part: str, group: str | None = None):
    """``(facts, usage)`` for one part of a document; told the charts of ``group``, each fact names its own."""
    told, schema = _charts(group) if group else ("", SCHEMA)
    what = "earnings call transcript" if source == "transcript" else "investor presentation"
    messages = [
        {"role": "system", "content": PROMPT + told},
        {"role": "user", "content": f"{symbol}, {what}, filed {filed_on}. The quarter being reported is "
                                    f"{quarter}.\n\n{part}"},
    ]
    body = request_body(provider, messages, schema=schema, name="company_facts", max_tokens=OUTPUT_TOKENS)
    reply, usage = _post(session, provider, body, TIMEOUT_SECONDS)
    return [fact for fact in reply.get("facts") or [] if isinstance(fact, dict)], usage


def _unread(part: str) -> dict[str, Any]:
    """The held fact that stands for a section no reply could be had for, so its row says what is missing."""
    return {"scope": "company", "basis": None, "metric": UNREAD, "kind": "actual", "figure": "", "unit": "",
            "negative": False, "period": None, "quote": " ".join(part.split())[:240], "value_low": None,
            "value_high": None, "base_unit": None, "page": None, "held": UNREAD}


def read_part(session, provider, symbol: str, source: str, filed_on: str, quarter: str, part: str, *,
              last: bool = False, group: str | None = None):
    """``(facts, usages)`` of a part; one holding more figures than a reply can is read as two halves.

    ``last``: no other model will be asked, so a section too short to halve that still has no usable reply is
    recorded as `UNREAD`. KIMS's whole deck was lost, after it was paid for, to one such section (19 Dec 2026).
    """
    args = (session, provider, symbol, source, filed_on, quarter)
    facts, usage, failure = [], {}, None
    try:
        facts, usage = request_facts(*args, part, group=group)
    except ExtractionError as exc:
        failure = exc
        usage = {"cost": exc.cost_usd} if exc.cost_usd else {}
    # A reply of exactly the most it may list stopped there: KIMS's deck lost three regions so (19 Dec 2026).
    if failure or len(facts) >= MAX_FACTS:
        if len(part) < SMALLEST_PART:
            if failure and not last:
                raise failure
            if failure:
                return [_unread(part)], [usage]
            return facts, [usage]
        read = [read_part(*args, half, last=last, group=group) for half in halves(part, source)]
        # The overfull reply was still paid for.
        return [fact for half, _ in read for fact in half], [usage, *(use for _, used in read for use in used)]
    return facts, [usage]


def unique(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Facts said once: a deck's summary and its detail repeat the same figure."""
    seen: dict[tuple, dict[str, Any]] = {}
    for fact in facts:
        key = (str(fact["scope"]).lower(), str(fact.get("basis") or "").lower(), str(fact["metric"]).lower(), fact["kind"], fact["period"],
               fact["value_low"], fact["value_high"], fact["base_unit"],
               fact["quote"] if fact["held"] == UNREAD else "")
        if key not in seen or (seen[key]["held"] and not fact["held"]):
            seen[key] = fact
    return list(seen.values())


def verified_facts(facts: list[dict[str, Any]], text: str, source: str, slides: list[Slide] | None = None,
                   quarter: str | None = None) -> list[dict[str, Any]]:
    pages = [[row for line in page.splitlines() if (row := document_words(line))]
             for page in (text.split("\f") if source == "presentation" else [text])]
    beside: dict[str, Counter] = defaultdict(Counter)
    if source == "presentation":
        for fact in facts:
            said, needle = document_words(fact.get("quote") or ""), document_words(fact.get("figure") or "")
            if needle and len(found_on := _pages_of(said, needle, _clean(fact), pages, source)) == 1:
                beside[str(fact.get("scope")).lower()][found_on[0]] += 1
    checked = [fact if fact.get("held") == UNREAD
               else verify_fact(fact, pages, source, beside[str(fact.get("scope")).lower()], slides, quarter) for fact in facts]
    if source == "presentation":
        # ICICI Lombard's 10.3% "market share" is motor's: so is its slide, by the part other slides give figures for.
        parts_named = {part_name(str(fact.get("scope") or "")) for fact in facts} - {""}
        titled = [_title_part(slide) for slide in text.split("\f")]
        checked = [{**fact, "held": "another part's slide"} if fact["held"] is None and not part_name(fact["scope"])
                   and titled[fact["page"] - 1] in parts_named else fact for fact in checked]
        rivals = [bool(_PEERS_RE.search(_title(slide))) for slide in text.split("\f")]
        checked = [{**fact, "held": "a slide of rivals"} if fact["held"] is None and not part_name(fact["scope"])
                   and rivals[fact["page"] - 1] else fact for fact in checked]
    return unique(checked)
