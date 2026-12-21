"""A company's operating figures over time, folded from what its calls and decks were read as.

Input: the company's `fact_readings` (`sentiment.company_facts` facts, one list a document) and its NSE
industry. Output: one series per driver and part of the company, what management plans, and where each
point is written. `industry_drivers.json` names each industry's drivers; editing it needs a re-fold, never
a re-read. Display evidence: nothing scores it. Design: docs/company_facts_design.md.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from functools import cache
from pathlib import Path
from statistics import median
from typing import Any

from screener.numeric import round_half_up

logger = logging.getLogger(__name__)

DRIVERS_FILE = Path(__file__).with_name("industry_drivers.json")
#: Two statements of one figure this close are one figure, rounded differently: 54.3% and 54%.
SAME_WITHIN = 0.02
#: A value this many times its series' median is a lost scale, not a quarter's growth, where most are in line.
JUMP = 8
MOST = 0.75
#: Values this far apart with no majority: the scale of none is known, so none is shown.
LOST_SCALE = 100
#: A deck prints to the decimal what a call says in round numbers.
SOURCE_ORDER = ("presentation", "transcript")
MAX_QUOTE = 240

#: Words that tell no part from another: "gold loans", "Gold Loan business". A scope of nothing else is the company.
_SAME_PART = {
    "the", "our", "company", "group", "consolidated", "overall", "total", "business", "businesses", "segment",
    "segments", "division", "divisions", "vertical", "verticals", "operation", "operations",
}
#: A slide's title read as a part: "Asset quality", "Balance Sheet Stability" (Kotak, Q2 FY27).
_TITLES = {
    "asset", "quality", "balance", "sheet", "stability", "profitability", "financial", "financials", "performance",
    "highlights", "key", "overview", "snapshot", "summary", "results", "metrics", "operational", "quarterly",
}
#: A share or ratio above this is another unit's number: 200 bps read as %. Utilisation does pass 100.
MOST_PERCENT = 130
#: India makes some 200 million tonnes of steel a year: a capacity above this had its "metric" read as "million".
MOST_TONNES = 1e9
#: How other industries write one measure, in the unit its drivers are kept in.
_MEASURES: dict[str, dict[str, float]] = {
    "tonnes": {"tonnes": 1, "tmt": 1e3, "quintals": 0.1, "quintal": 0.1, "qtls": 0.1, "qtl": 0.1,
               "kg": 1e-3, "kgs": 1e-3},
    "kg": {"kg": 1, "kgs": 1, "tonnes": 1e3, "mt": 1e3, "quintal": 100, "quintals": 100, "qtl": 100, "qtls": 100},
    "litres": {"litres": 1, "litre": 1, "liters": 1, "liter": 1, "ltrs": 1, "ltr": 1, "bulk litres": 1, "bl": 1,
               "kl": 1e3, "kls": 1e3, "kilolitres": 1e3, "kilo litres": 1e3},
    "litres/day": {"litres/day": 1, "liters/day": 1, "ltrs/day": 1, "lpd": 1, "llpd": 1e5, "mlpd": 1e6, "kl/day": 1e3,
                   "klpd": 1e3, "mld": 1e6},
    "cases": {"cases": 1, "case": 1},
    "metres": {"metres": 1, "metre": 1, "meters": 1, "meter": 1, "mtrs": 1, "mtr": 1, "km": 1e3, "kms": 1e3},
    "sq m": {"sq m": 1, "sqm": 1, "sq mt": 1, "sqmt": 1, "sq mtr": 1, "sq mtrs": 1, "sq metres": 1, "sq meters": 1,
             "square metres": 1, "square meters": 1, "msm": 1e6},
    "scm/day": {"scm/day": 1, "scmd": 1, "mmscmd": 1e6},
    "scm": {"scm": 1, "mmscm": 1e6, "bcm": 1e9},
    "kwh": {"kwh": 1, "units": 1, "unit": 1, "mu": 1e6, "mus": 1e6, "mwh": 1e3, "gwh": 1e6, "bu": 1e9, "bus": 1e9},
    "barrels": {"barrels": 1, "barrel": 1, "bbl": 1, "bbls": 1},
    "barrels/day": {"barrels/day": 1, "bbl/day": 1, "boe/day": 1, "bopd": 1, "boepd": 1, "kboepd": 1e3, "kbopd": 1e3},
    "pieces": {"pieces": 1, "piece": 1, "pcs": 1, "garments": 1, "garment": 1, "units": 1, "unit": 1},
    "pairs": {"pairs": 1, "pair": 1},
    "km": {"km": 1, "kms": 1, "ckm": 1, "ckms": 1, "route km": 1, "rkm": 1},
}
_A_YEAR = re.compile(r"(?:/|\s)(?:annum|year|p ?\.? ?a\.?)$")
_NOT_COUNTED = {"%", "bps", "x", "ratio", "days", "tonnes", "mt", "sq ft", "sqft", "msf", "mw", "gw", "mva"} | {
    name for unit, names in _MEASURES.items() if unit not in ("pieces", "cases", "pairs") for name in names} - {"units", "unit"}
#: The company's EBITDA margin was within 3 points of its filing's in 25 of 25 cases; growth was not (19 of 25:
#: dollars, mergers), so only the margin is checked (19 Dec 2026).
MARGIN_POINTS = 5
#: Stated revenue, EBITDA and profit were all within 2.5 times the filed line, whatever each company's definition.
SCALE_OFF = 3
_FILED_LINES = {
    "revenue": "revenue", "revenue from operations": "revenue", "total revenue": "revenue",
    "ebitda": "operating_profit", "operating ebitda": "operating_profit",
    "pat": "net_profit", "net profit": "net_profit", "profit after tax": "net_profit",
}
#: A company's own revenue was within 3% of its filing's in 48 of 48 cases (20 Dec 2026), other income in it or not.
REVENUE_WITHIN = 0.05
_SALES = {name for name, line in _FILED_LINES.items() if line == "revenue"} | {"total income"}
_SUMMED = ("revenue", "other_income", "operating_profit", "net_profit")
_PLAIN_BASIS = {"", "consolidated", "reported", "consolidated, reported"}
_FILLER = re.compile(r"\(.*?\)|\b(?:number of|total number of|as of date|end of period|for the (?:quarter|period|year))\b")
_PERIOD = re.compile(r"^\s*(?:(Q[1-4]|HY?[12]|[12]HY?|3M|6M|9M|12M)\s*)?(F|H)Y\s*['’]?\s*(?:20)?(\d\d)\s*E?\s*$", re.IGNORECASE)
#: What else a period's length is called: "6M FY27" and "HY27" are the half year.
_LENGTHS = {"1H": "H1", "2H": "H2", "1HY": "H1", "2HY": "H2", "HY1": "H1", "HY2": "H2", "3M": "Q1", "6M": "H1", "12M": ""}
_COUNTS = re.compile(r"^[a-z0-9 ./&+-]*$")


@cache
def groups() -> dict[str, dict[str, Any]]:
    return json.loads(DRIVERS_FILE.read_text())["groups"]


def _industry(name: Any) -> str:
    """An industry however NSE writes it: "HOSPITAL" and "Hospital", "Dealers" with a dash it garbled."""
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


@cache
def _group_by_industry() -> dict[str, str]:
    return {_industry(industry): name for name, group in groups().items() for industry in group["industries"]}


def group_of(industry: str | None) -> str | None:
    """The group whose drivers an NSE basic industry is shown with; None where none is written yet."""
    return _group_by_industry().get(_industry(industry))


def metric_name(text: str) -> str:
    """A metric as the dictionary spells it: lower case, no brackets or filler, words only."""
    text = _FILLER.sub(" ", str(text).lower().replace("per cent", "%"))
    return " ".join(re.sub(r"[^a-z0-9&/ ]+", " ", text).split())


@cache
def _named_in(group: str) -> re.Pattern[str]:
    names = {metric_name(name) for driver in groups()[group]["drivers"] for name in driver["names"]}
    # "EBITDA Margins", and "Net Debt to EBITDA2" with its footnote.
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(sorted(map(re.escape, names), key=len, reverse=True)) + r")s?\d?(?![a-z0-9])")


#: What an operating slide talks of, in any industry. The names written so far cannot pick the slides alone: of 384
#: decks of industries whose wording was new, 16 had no slide that used one (20 Dec 2026).
_OPERATING = re.compile(
    r"\b(?:capacity|capacities|utili[sz]ation|volumes?|reali[sz]ations?|order ?books?|orders?|exports?|market share|occupancy|"
    r"production|dispatch(?:es)?|throughput|tonnes?|tonnage|kmt|mtpa|units sold|stores?|outlets?|dealers?|distributors|customers|"
    r"clients|subscribers|users|fleet|headcount|aum|revenue mix|sales mix|product mix|channel mix|segment mix|per (?:tonne|ton|kg|litre|"
    r"unit|case|patient|order|room|day|month)|operational highlights|operating metrics|key metrics|kpis?)\b")


def names_a_driver(text: str, group: str) -> bool:
    """Whether a slide prints a number and one of the group's drivers by a name it goes by, or talks of operations."""
    said = metric_name(text)
    return bool(re.search(r"\d", text) and (_named_in(group).search(said) or _OPERATING.search(said)))


def period_name(text: Any) -> str | None:
    """"Q2FY27", "Q2 FY2027" and "q2 fy27" as "Q2 FY27"; None for anything but a quarter, half, nine months or year."""
    match = _PERIOD.match(str(text or ""))
    if not match:
        return None
    part, halves, year = (match.group(1) or "").upper(), match.group(2).upper() == "H", match.group(3)
    if halves:
        if part:
            return None
        part = "H1"
    return f"{_LENGTHS.get(part, part)} FY{year}".strip()


def period_key(period: str) -> tuple[int, int]:
    """Sorts periods by when they end, a longer one after a shorter one ending with it."""
    part, _, year = period.rpartition("FY")
    return int(year), {"Q1": 10, "Q2": 20, "H1": 21, "Q3": 30, "9M": 31, "Q4": 40, "H2": 41, "": 42}[part.strip()]


def _measured(base: str, unit: str) -> float | None:
    """What a figure in ``base`` is multiplied by to be in ``unit``, one of `_MEASURES` or money per one ("INR/kg")."""
    money, _, per = unit.partition("/")
    if unit in _MEASURES:
        return _MEASURES[unit].get(base)
    if money in ("INR", "USD") and per in _MEASURES and base.startswith(f"{money}/"):
        size = _MEASURES[per].get(base.removeprefix(f"{money}/"))
        return 1.0 / size if size else None
    return 1.0 if base == unit else None


def quarter_reported(filed_on: str) -> tuple[str, date]:
    """The quarter a document filed on a day reports, the last one ended: ("Q2 FY27", 30 September 2026).

    An undated level on its slides ("Order book ~Rs 15,369 Cr", Titagarh) is of then.
    """
    day = date.fromisoformat(filed_on[:10])
    ended = date(day.year, (day.month - 1) // 3 * 3 + 1, 1) - timedelta(days=1)
    return f"Q{((ended.month - 4) % 12) // 3 + 1} FY{(ended.year + (ended.month > 3)) % 100:02d}", ended


def in_unit(fact: dict[str, Any], unit: str) -> tuple[float, float] | None:
    """The fact's value in its driver's unit, or None where it counts something else.

    A figure printed under a bare scale ("Subscriber base (mn)") has no unit of its own: the driver gives it one.
    """
    low, high, base = fact["value_low"], fact["value_high"], str(fact["base_unit"] or "")
    if low is None:
        return None
    if unit != "tonnes/annum":
        base = _A_YEAR.sub("", base)  # a yearly capacity: "20 million metres p.a."
    factor = None
    if unit in ("tonnes", "tonnes/annum") and base in ("mt", "mt/annum", "million tonnes"):
        factor = 1e6 if abs(high) < 1000 else 1.0  # JSW's "7.27 mt" is million tonnes; "78,000 mt" metric ones.
    elif unit == "tonnes/annum":
        factor = 1.0 if base in ("tonnes/annum", "tonnes") else None
        if factor and abs(high) > MOST_TONNES:
            factor = 1e-6  # "60,000 MTPA" is metric tonnes: no plant makes 60 billion
    elif unit == "watts":
        factor = {"gw": 1e9, "gigawatt": 1e9, "mw": 1e6, "megawatt": 1e6}.get(base)
    elif unit == "sq ft":
        factor = {"sq ft": 1.0, "sqft": 1.0, "msf": 1e6}.get(base)
    elif unit == "x":
        factor = 1.0 if base in ("x", "ratio", "times") else None
    elif unit == "count":
        counted = "/" not in base.removesuffix("/month") and _COUNTS.match(base)
        factor = 1.0 if counted and base not in _NOT_COUNTED else None
    elif unit == "INR":
        factor = 1.0 if base in ("INR", "INR/day", "INR/month", "INR/night", "") else None
    elif unit == "bps":
        factor = {"bps": 1.0, "%": 100.0}.get(base)
    elif unit == "any money":
        factor = 1.0 if base in ("INR", "USD") else None
    else:
        factor = _measured(base, unit)
    return None if factor is None else (round_half_up(low * factor, 4), round_half_up(high * factor, 4))


def part_name(scope: Any, symbol: str = "") -> str:
    """What tells a part of the company from another, "" for the whole: one name for every way it is spelt."""
    words = re.sub(r"[^a-z0-9&]+", " ", str(scope or "").lower()).split()
    words = ["india" if word == "domestic" else word for word in words if word not in _SAME_PART]
    if set(words) <= _TITLES or (symbol and "".join(words) == re.sub(r"[^a-z0-9&]", "", symbol.lower())):
        return ""
    return " ".join(word[:-1] if len(word) > 2 and word.endswith("s") and not word.endswith("ss") else word
                    for word in words)


def _owner(fact: dict[str, Any]) -> str:
    """Whom a figure is about: the one name two spellings of a part were settled to (`sentiment.figure_names`), or its own."""
    return " ".join(str(fact.get("part") or fact.get("scope") or "").split())


def _names_the_line(part: str, driver: dict[str, Any]) -> bool:
    """"Advances" as the part of an advances figure is no part, only the line's own name (RBL Bank, Q2 FY27)."""
    return part in {part_name(name) for name in (*driver["names"], driver["label"])}


def _scope(fact: dict[str, Any], symbol: str, driver: dict[str, Any]) -> tuple[str, str]:
    """``(part, as it was written)`` a figure is about."""
    written = _owner(fact)
    if (part := part_name(written, symbol)) and not _names_the_line(part, driver):
        return part, written
    # "Domestic Volume Growth 10%" in Marico's consolidated table is India's, whatever scope it was read with.
    if {"india", "domestic"} & set(metric_name(fact["metric"]).split()) and "india" not in driver["label"].lower():
        return "india", "India"
    return "", ""


def _most(driver: dict[str, Any]) -> float:
    """The largest share a driver can have: an insurer's solvency ratio is over 200%."""
    return driver.get("most", MOST_PERCENT)


def _possible(value: tuple[float, float], driver: dict[str, Any]) -> bool:
    """Whether a driver can have the value: no hospital is 540% full, no network has fewer than no towers."""
    if driver.get("signed"):
        return True
    return value[0] >= 0 and (driver["unit"] != "%" or value[1] <= _most(driver))


def _filed_periods(filings: list[dict[str, Any]]) -> dict[str, list[dict[str, float]]]:
    """"Q2 FY27" -> the lines filed for it, consolidated and standalone; a half, nine months or year filed whole is summed."""
    years: dict[tuple, dict[int, dict[str, float]]] = defaultdict(dict)
    for row in filings:
        year, month = int(row["period_end"][:4]), int(row["period_end"][5:7])
        if quarter := {6: 1, 9: 2, 12: 3, 3: 4}.get(month):
            basis = bool(row.get("is_consolidated"))
            years[basis, (year + (month > 3)) % 100][quarter] = {**(row.get("lines") or {}), "consolidated": basis}
    periods: dict[str, list[dict[str, float]]] = defaultdict(list)
    for (basis, year), quarters in years.items():
        for quarter, lines in quarters.items():
            periods[f"Q{quarter} FY{year:02d}"].append(lines)
        for part, within in (("H1 ", (1, 2)), ("H2 ", (3, 4)), ("9M ", (1, 2, 3)), ("", (1, 2, 3, 4))):
            if all(quarter in quarters for quarter in within):
                periods[f"{part}FY{year:02d}"].append({"consolidated": basis} | {
                    line: sum(quarters[quarter][line] for quarter in within) for line in _SUMMED
                    if all(quarters[quarter].get(line) is not None for quarter in within)})
    return periods


def _others_slides(facts: list[dict[str, Any]], symbol: str, filed: dict[str, list[dict[str, float]]]) -> set[int]:
    """The deck's slides whose revenue, read as the company's, is half or more of it not what the company filed.

    They are a joint venture's, a subsidiary's or a division's accounts, named in the title alone: "VECV PROFIT &
    LOSS STATEMENT" in Eicher's deck, "Asirvad Microfinance - P&L" in Manappuram's (Q2 FY27). Of 155 slides with a
    revenue table 114 matched on every figure, and nearly all the others were a part's or another's.
    """
    slides: dict[int, dict[bool, list[bool]]] = defaultdict(lambda: defaultdict(list))
    for fact in facts:
        if (not fact.get("page") or fact["held"] or fact["kind"] != "actual" or fact["base_unit"] != "INR"
                or metric_name(fact["metric"]) not in _SALES or part_name(_owner(fact), symbol)):
            continue
        for lines in filed.get(period_name(fact["period"]), []):
            if revenue := lines.get("revenue"):
                slides[fact["page"]][lines["consolidated"]].append(all(
                    abs(fact["value_low"] - revenue - other) > REVENUE_WITHIN * (revenue + other)
                    for other in (0, lines.get("other_income") or 0)))
    # Either version of the accounts will do, each against its own filings: Jagsonpal's first consolidated quarter was
    # filed, its consolidated half year was not.
    return {page for page, bases in slides.items() if all(2 * sum(off) >= len(off) for off in bases.values())}


def disagrees_with_filings(facts: list[dict[str, Any]], symbol: str, filed: dict[str, list[dict[str, float]]]) -> bool:
    """Whether most of the revenue, EBITDA and profit a document states are another size than the filed ones.

    Lakhs read as crores, or a file put under the wrong company, makes every figure in it wrong alike.
    """
    off = []
    for fact in facts:
        line = _FILED_LINES.get(metric_name(fact["metric"]))
        if not line or fact["held"] or fact["kind"] != "actual" or fact["base_unit"] != "INR" or part_name(_owner(fact), symbol):
            continue
        known = [abs(lines[line]) for lines in filed.get(period_name(fact["period"]), []) if lines.get(line)]
        size = abs(fact["value_low"])
        if known and size:
            off.append(all(not 1 / SCALE_OFF < size / value < SCALE_OFF for value in known))
    return len(off) >= 2 and 2 * sum(off) > len(off)


def _as_filed(point: dict[str, Any], period: str, filed: dict[str, list[dict[str, float]]]) -> bool:
    """Whether the company's EBITDA margin is near the filed one, with or without other income; True where none is filed."""
    if not period.startswith("Q"):
        return True  # measured on quarters alone: Zen's half year, other operating income in it, is right and 5 points off
    margins = [100 * (lines["operating_profit"] - other) / lines["revenue"]
               for lines in filed.get(period, []) if lines.get("revenue") and lines.get("operating_profit") is not None
               for other in (0, lines.get("other_income") or 0)]
    return not margins or any(abs(point["low"] - margin) <= MARGIN_POINTS for margin in margins)


def _basis(fact: dict[str, Any]) -> str:
    basis = " ".join(str(fact.get("basis") or "").lower().split())
    return "" if basis in _PLAIN_BASIS else basis


def agree(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return all(abs(a[k] - b[k]) <= SAME_WITHIN * max(abs(a[k]), abs(b[k])) for k in ("low", "high"))


def _one_value(stated: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The one value a document gives for a slot: the most exact statement, or None where two disagree.

    KEC's deck labels its standalone profit and its consolidated one alike (80 and 30, Q2 FY27): neither is shown.
    """
    if any(not agree(stated[0], other) for other in stated[1:]):
        return None
    # By its value where two are as exact, so the order they were read in decides nothing.
    return max(stated, key=lambda point: (len(re.sub(r"\D", "", point["figure"])), point["low"], point["high"]))


def _in_scale(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The points of one size. M&M said "82" and "64.5" of a capacity it also put at 66,000 a month (Q2 FY27)."""
    sizes = [abs(p["high"]) for p in points if p["high"]]
    if len(sizes) < 2 or max(sizes) < min(sizes) * JUMP:
        return points
    middle = median(sizes)
    in_line = [p for p in points if not p["high"] or middle / JUMP < abs(p["high"]) < middle * JUMP]
    if len(in_line) >= MOST * len(points):
        return in_line
    return [] if max(sizes) >= min(sizes) * LOST_SCALE else points


def _another_versions(slots: dict[tuple, dict[int, list[dict[str, Any]]]]) -> list[tuple[tuple, int]]:
    """The unlabelled figures that one labelled version of the accounts has and another contradicts, by slot and document.

    "EBITDA held firm at a 22.7% margin" was the standalone one: the consolidated was 19.3% (Jagsonpal, Q2 FY27).
    """
    found = []
    for (key, part, basis, *when), read in slots.items():
        others = [versions for (k, s, b, *w), versions in slots.items() if b and (k, s, w) == (key, part, when)] if not basis else []
        for number, points in read.items():
            same = [agree(points[0], point) for versions in others for point in versions.get(number, [])]
            if True in same and False in same:
                found.append(((key, part, basis, *when), number))
    return found


#: What a name says it measures that a chart of the plain measure does not: before other income, or everyone's.
_OTHER_MEASURE = re.compile(r"\boperating ebitda\b|\bindustry\b|\bpeers?\b|\bcompetitors?\b|\bprivate (?:sector )?(?:players|insurers|banks)\b", re.IGNORECASE)
_FROM_A_PART = re.compile(r"\b(?:from|via|through) (?!operations\b|continuing\b|ordinary\b)", re.IGNORECASE)


def _of_another_measure(fact: dict[str, Any], driver: dict[str, Any], part: str) -> bool:
    """Whether a figure its reader put on a chart has a name that says otherwise: "operating EBITDA margin" under
    EBITDA margin, the private players' market share, "ethanol sold from syrup route" as the company's."""
    other = _OTHER_MEASURE.search(fact["metric"])
    if other and not any(other[0].lower() in name for name in driver["names"]):
        return True
    return not part and bool(_FROM_A_PART.search(fact["metric"])) and not any(_FROM_A_PART.search(name) for name in driver["names"])


def _points(readings: list[dict[str, Any]], symbol: str, drivers: list[dict[str, Any]], held: dict[str, int]):
    """Each slot's statements by document; a slot is driver, part, basis, actual or not, period.

    A part is left out where no quote names it and its every figure is the whole company's: under its India
    heading Marico writes "EBITDA margin expanded to 18.2%", the group's (Q2 FY27). One quarter alike is chance.
    """
    # A mill's "sales volume" is yarn in tonnes and fabric in metres: one name, two charts, told apart by the unit.
    named: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for driver in drivers:
        for name in {metric_name(name) for name in driver["names"]}:
            named[name].append(driver)
    by_key = {driver["key"]: driver for driver in drivers}
    spelt: dict[str, Counter] = defaultdict(Counter)
    slots: dict[tuple, dict[int, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    stated = []
    for number, reading in enumerate(readings):
        for fact in reading["facts"]:
            listed = next((d for d in named.get(metric_name(fact["metric"]), ()) if in_unit(fact, d["unit"]) is not None), None)
            # The chart its reader put it on, or that its name was sorted into since (`sentiment.figure_names`).
            driver = listed or by_key.get(fact.get("chart") or fact.get("driver"))
            if driver is None or fact["held"] not in (None, "no unit"):
                continue
            value = in_unit(fact, driver["unit"])
            if value is None:
                continue
            if not _possible(value, driver):
                held["not possible"] += 1
                continue
            planned = fact["kind"] != "actual"
            period = period_name(fact["period"])
            part, written = _scope(fact, symbol, driver)
            if not listed and _of_another_measure(fact, driver, part):
                held["another measure"] += 1
                continue
            undated = period is None and not planned
            if undated and (part or not driver.get("level") or reading["source"] != "presentation"):
                continue
            if undated:
                period, _ = quarter_reported(reading["filed_on"])
            slot = (driver["key"], part, _basis(fact), planned, period)
            # A name a model sorted, a part that only repeats the line's name or a figure with no date fills a gap; it
            # never argues with one that is sure ("386 added" beside a headcount, Kotak's two kinds of advances).
            certain = bool(listed) and not undated and not _names_the_line(part_name(_owner(fact), symbol), driver)
            stated.append((certain, written, slot, number, not part or bool(set(part.split()) & set(part_name(fact["quote"]).split())), {
                "low": value[0], "high": value[1], "figure": str(fact["figure"]), "source": number,
                "page": fact.get("page"), "quote": " ".join(str(fact["quote"]).split())[:MAX_QUOTE],
                # A driver stated in either currency says which.
                **({"currency": fact["base_unit"]} if driver["unit"] == "any money" else {}),
            }))
    settled = {slot for certain, _, slot, *_ in stated if certain}
    stated = [(slot, written, *rest) for certain, written, slot, *rest in stated if certain or slot not in settled]
    for slot, written, number, _, point in stated:
        spelt[slot[1]][written] += 1
        slots[slot][number].append(point)
    for slot, number in _another_versions(slots):
        held["another version's"] += len(slots[slot].pop(number))
        if not slots[slot]:
            del slots[slot]
    # Where the company has two values the part's may be the true owner of one: Bajaj Housing's loan book.
    whole = {(slot[0], slot[-1], points[0]["low"], points[0]["high"]) for slot, read in slots.items() if not slot[1]
             for points in read.values() if _one_value(points)}
    own = {slot[:3] for slot, _, _, named_there, point in stated
           if named_there or (slot[0], slot[-1], point["low"], point["high"]) not in whole}
    # A part is shown by the name it is given most, then the shortest.
    shown = {part: min(names, key=lambda name: (-names[name], len(name), name)) for part, names in spelt.items()}
    return {(slot[0], shown[slot[1]], *slot[2:]): read for slot, read in slots.items() if slot[:3] in own}


def fold(symbol: str, industry: str | None, readings: list[dict[str, Any]],
         filings: list[dict[str, Any]] = ()) -> dict[str, Any] | None:
    """The company's file, or None where its industry has no drivers or none was found.

    ``readings`` each carry ``source``, ``source_id``, ``filed_on`` and ``facts``. The newest deck wins a slot,
    then the newest call: a restated figure replaces the old one. ``filings`` are the company's stored quarterly
    results (``period_end``, ``lines``): a document that disagrees with them on its size is left out whole.
    """
    name = group_of(industry)
    if name is None:
        return None
    drivers = groups()[name]["drivers"]
    readings = sorted(readings, key=lambda r: (r["filed_on"], r["source_id"]), reverse=True)
    readings.sort(key=lambda r: SOURCE_ORDER.index(r["source"]))
    held = {"two values": 0, "out of line": 0, "not possible": 0, "not as filed": 0, "another's slide": 0,
            "another version's": 0, "another measure": 0}
    filed = _filed_periods(filings)
    for reading in [r for r in readings if disagrees_with_filings(r["facts"], symbol, filed)]:
        readings.remove(reading)
        held["not as filed"] += len(reading["facts"])
        logger.warning("%s: %s %s left out, its revenue and profit are another size than its filings'",
                       symbol, reading["source"], reading["source_id"])
    for number, reading in enumerate(readings):
        others = _others_slides(reading["facts"], symbol, filed)
        own = [fact for fact in reading["facts"] if fact.get("page") not in others or part_name(_owner(fact), symbol)]
        held["another's slide"] += len(reading["facts"]) - len(own)
        readings[number] = {**reading, "facts": own}
    series: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    plans: list[dict[str, Any]] = []
    units = {driver["key"]: driver["unit"] for driver in drivers}
    labels = {driver["key"]: driver["label"] for driver in drivers}
    for (key, scope, basis, planned, period), by_document in _points(readings, symbol, drivers, held).items():
        point = next((p for i in sorted(by_document) if (p := _one_value(by_document[i]))), None)
        if point is None:
            held["two values"] += 1
        elif key == "ebitda_margin" and not scope and not planned and not _as_filed(point, period, filed):
            held["not as filed"] += 1
        elif planned:
            plans.append({"driver": key, "label": labels[key], "unit": units[key], "scope": scope, "period": period, **point})
        else:
            series[key, scope, basis].append({"period": period, **point})
    for key, scope in {(k, s) for k, s, _ in series} | {(p["driver"], p["scope"]) for p in plans}:
        if units[key] == "%":
            continue
        lists = [points for (k, s, _), points in series.items() if (k, s) == (key, scope)]
        planned = [p for p in plans if (p["driver"], p["scope"]) == (key, scope)]
        together = [p for points in (*lists, planned) for p in points]
        kept = {id(p) for p in _in_scale(together)}
        held["out of line"] += len(together) - len(kept)
        for points in lists:
            points[:] = [p for p in points if id(p) in kept]
        plans = [p for p in plans if p not in planned or id(p) in kept]
    out = []
    for driver in drivers:
        parts = []
        for scope in dict.fromkeys(s for k, s, _ in series if k == driver["key"]):
            # The plain figures, else the one version of the accounts there is, named.
            bases = sorted((b for k, s, b in series if (k, s) == (driver["key"], scope)), key=lambda b: (b != "", b))
            basis = next((b for b in bases if series[driver["key"], scope, b]), None)
            if basis is not None:
                points = sorted(series[driver["key"], scope, basis], key=lambda p: period_key(p["period"]))
                parts.append({"scope": scope, "basis": basis or None, "points": points})
        if parts:
            parts.sort(key=lambda p: (p["scope"] != "", -len(p["points"])))
            out.append({k: driver[k] for k in ("key", "label", "unit", "better")} | {"parts": parts})
    if not out and not plans:
        return None
    return {
        "symbol": symbol, "group": name, "drivers": out, "planned": plans, "held": held,
        "sources": [{"kind": r["source"], "id": r["source_id"], "filed_on": r["filed_on"]} for r in readings],
    }
