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
from itertools import combinations, permutations
from pathlib import Path
from statistics import median
from typing import Any

from screener.numeric import round_half_up

logger = logging.getLogger(__name__)

DRIVERS_FILE = Path(__file__).with_name("industry_drivers.json")
SUB_INDUSTRIES_FILE = Path(__file__).with_name("sub_industries.json")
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
#: Said of a filed line, these leave its size: 98 of 100 adjusted, normalised and reported EBITDAs were within `SCALE_OFF`
#: of the filed one, and an acquired company's "Adjusted EBITDA" was a fifth of it (Ajax, 22 Dec 2026).
_SAME_SIZE = {"adjusted", "adj", "normalised", "normalized", "reported", "operational"}
#: A company's own revenue was within 3% of its filing's in 48 of 48 cases (20 Dec 2026), other income in it or not.
REVENUE_WITHIN = 0.05
_SALES = {name for name, line in _FILED_LINES.items() if line == "revenue"} | {"total income"}
#: More names of revenue, each within 3 times the filed one in 97 cases of 100 and more.
_FILED_LINES |= dict.fromkeys(("total income", "sales", "net sales", "net revenue", "net revenue from operations",
                               "operating revenue", "income from operations", "total income from operations"), "revenue")
_SUMMED = ("revenue", "other_income", "operating_profit", "net_profit")
#: Units of figures worked out from the accounts, which differ from one version of them to another.
_OF_THE_ACCOUNTS = {"%", "bps", "x", "days", "any money"}
_PLAIN_BASIS = {"", "consolidated", "reported", "consolidated, reported"}
_FILLER = re.compile(r"\(.*?\)|\b(?:number of|total number of|as of date|end of period|for the (?:quarter|period|year))\b")
_PERIOD = re.compile(r"^\s*(?:(Q[1-4]|HY?[12]|[12]HY?|3M|6M|9M|12M)\s*)?(F|H)Y\s*['’]?\s*(?:20)?(\d\d)\s*E?\s*$", re.IGNORECASE)
#: What else a period's length is called: "6M FY27" and "HY27" are the half year.
_LENGTHS = {"1H": "H1", "2H": "H2", "1HY": "H1", "2HY": "H2", "HY1": "H1", "HY2": "H2", "3M": "Q1", "6M": "H1", "12M": ""}
_COUNTS = re.compile(r"^[a-z0-9 ./&+-]*$")
#: Each period's first and last month of the fiscal year.
_MONTHS_OF = {"Q1": (1, 3), "Q2": (4, 6), "H1": (1, 6), "Q3": (7, 9), "9M": (1, 9), "Q4": (10, 12), "H2": (7, 12), "": (1, 12)}
#: A level's half year is the quarter it ends with: 427 stores "at the end of H1" are Q2's (V2 Retail).
_ENDS_WITH = {"H1": "Q2", "9M": "Q3", "H2": "Q4"}
#: A series whose newest point ended this long before the newest document has lost its later ones: Satin's AUM stopped at
#: FY20 with FY26's held back (22 Dec 2026).
STALE_DAYS = 550
#: Two documents of one quarter that differ by no more than this say one thing in rounder and finer words.
NEAR = 0.05


@cache
def _sub_industries() -> dict[str, dict[str, list[str]]]:
    return json.loads(SUB_INDUSTRIES_FILE.read_text())["industries"]


@cache
def groups() -> dict[str, dict[str, Any]]:
    return json.loads(DRIVERS_FILE.read_text())["groups"]


def _industry(name: Any) -> str:
    """An industry however NSE writes it: "HOSPITAL" and "Hospital", "Dealers" with a dash it garbled."""
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


@cache
def _group_by_industry() -> dict[str, str]:
    return {_industry(industry): name for name, group in groups().items() for industry in group["industries"]}


def business_name(symbol: str, basic: str | None) -> str | None:
    """A company's NSE basic industry, with its sub-industry where the list has one: "Investment Company > NBFC Lending"."""
    sub = next((name for name, members in _sub_industries().get(basic, {}).items() if symbol in members), None)
    return f"{basic} > {sub}" if sub else basic


def group_of(industry: str | None) -> str | None:
    """The group whose drivers an industry is shown with; None where none is written yet.

    ``industry`` is NSE's basic industry, or it and Cupel's sub-industry ("Investment Company > NBFC Lending & Retail
    Finance"). A sub-industry that is another business has that list too, joined: "holding_companies+lenders".
    """
    names = (str(industry or "").partition(" > ")[0], industry)
    return "+".join(dict.fromkeys(filter(None, (_group_by_industry().get(_industry(name)) for name in names)))) or None


def metric_name(text: str) -> str:
    """A metric as the dictionary spells it: lower case, no brackets or filler, words only."""
    text = _FILLER.sub(" ", str(text).lower().replace("per cent", "%"))
    return " ".join(re.sub(r"[^a-z0-9&/ ]+", " ", text).split())


#: "EBITDA Margins", and "Net Debt to EBITDA2" with its footnote.
_WHOLE_NAME = r"(?<![a-z0-9])({})s?\d?(?![a-z0-9])"


@cache
def drivers_of(group: str) -> list[dict[str, Any]]:
    """The drivers of a group, or of several joined by "+". What two lists share is the first one's chart alone."""
    drivers: list[dict[str, Any]] = []
    keys, taken = set(), set()
    for one in group.split("+"):
        for driver in groups()[one]["drivers"]:
            names = {(metric_name(name), driver["unit"]) for name in driver["names"]}
            if driver["key"] not in keys and not names & taken:
                drivers.append(driver)
                keys.add(driver["key"])
                taken |= names
    return drivers


@cache
def _telling() -> dict[str, dict[str, set[tuple[str, str]]]]:
    """Each group's measures that tell its business (a hospital's ARPOB), by key: the names and unit of each. The rest
    are ``common``: figures companies of any industry print, counted over 548 companies (22 Dec 2026)."""
    common = set(json.loads(DRIVERS_FILE.read_text())["common"])
    return {group: {d["key"]: {(metric_name(name), d["unit"]) for name in d["names"]} for d in entry["drivers"] if d["key"] not in common}
            for group, entry in groups().items()}


@cache
def _telling_names() -> tuple[re.Pattern[str], dict[str, set[str]]]:
    units: dict[str, set[str]] = defaultdict(set)
    for measures in _telling().values():
        for name, unit in set().union(*measures.values()):
            units[name].add(unit)
    return re.compile(_WHOLE_NAME.format("|".join(sorted(map(re.escape, units), key=len, reverse=True)))), units


def said_in(text: str) -> set[tuple[str, str]]:
    """The telling measures a document's pages name beside a number."""
    pattern, units = _telling_names()
    found = {name for page in text.split("\f") if re.search(r"\d", page) for name in pattern.findall(metric_name(page))}
    return {(name, unit) for name in found for unit in units[name]}


def said_by(readings: list[dict[str, Any]]) -> set[tuple[str, str]]:
    """The telling measures a company's stored figures are named by, in a unit that fits."""
    _, units = _telling_names()
    return {(name, unit) for reading in readings for fact in reading["facts"] if fact["held"] in (None, "no unit")
            for name in [metric_name(fact["metric"])] for unit in units.get(name, ()) if in_unit(fact, unit) is not None}


def with_its_businesses(group: str, said: set[tuple[str, str]], least: int = 2) -> str:
    """The group, joined by the list of every other business the company's own documents show it is in.

    NSE files L&T Finance under "Investment Company" and JSLL's hospitals under "Wellness", so neither was asked for
    what it is judged by. A company that prints ``least`` telling measures of a list, none on its own, has that list too.
    """
    while True:
        own = drivers_of(group)
        keys = {driver["key"] for driver in own}
        taken = {(metric_name(name), driver["unit"]) for driver in own for name in driver["names"]}
        shown = {one: sum(key not in keys and not names & taken and bool(names & said) for key, names in measures.items())
                 for one, measures in _telling().items() if one not in group.split("+")}
        best = max(shown, key=shown.get)  # the first written, of equals
        if shown[best] < least:
            return group
        group = f"{group}+{best}"


def uncharted(group: str, readings: list[dict[str, Any]]) -> set[tuple[str, str]]:
    """The measures a company's figures are named by that some list charts and none of its own does."""
    own = {metric_name(name) for driver in drivers_of(group) for name in driver["names"]}
    units = _units_named()
    return {(name, unit) for reading in readings for fact in reading["facts"] if not fact["held"] and fact["kind"] == "actual"
            for name in [metric_name(fact["metric"])] if name not in own
            for unit in units.get(name, ()) if in_unit(fact, unit) is not None}


@cache
def _units_named() -> dict[str, set[str]]:
    units: dict[str, set[str]] = defaultdict(set)
    for group in groups().values():
        for driver in group["drivers"]:
            for name in driver["names"]:
                units[metric_name(name)].add(driver["unit"])
    return units


@cache
def _named_in(group: str) -> re.Pattern[str]:
    names = {metric_name(name) for driver in drivers_of(group) for name in driver["names"]}
    return re.compile(_WHOLE_NAME.format("|".join(sorted(map(re.escape, names), key=len, reverse=True))))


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


def _span(period: str) -> tuple[date, date]:
    """A period's first and last day: "Q2 FY27" is 1 July to 30 September 2026."""
    part, _, year = period.rpartition("FY")
    first, last = _MONTHS_OF[part.strip()]
    starts = [date(1999 + int(year) + (month + 2) // 12, (month + 2) % 12 + 1, 1) for month in (first, last + 1)]
    return starts[0], starts[1] - timedelta(days=1)


def same_end(period: str, other: str) -> bool:
    """Whether two periods end the same day: a margin "by the year's end" is the year's and its last quarter's."""
    return _span(period)[1] == _span(other)[1]


def sums_a_period(driver: dict[str, Any]) -> bool:
    """Whether a driver adds up over its period, as tonnes sold do and a margin, a price or a bed count do not."""
    return "in the period" in driver["means"] and driver["unit"] not in ("%", "bps", "x", "days") and "/" not in driver["unit"]


def _over_by(period: str, filed_on: str, level: bool) -> bool:
    """Whether a document filed on a day can hold the period's actual figure.

    October's orders are not the quarter's, nor "FY27E" the year's. A level stands on the day it is given: an order
    book "as of 31 October" is Q3's so far.
    """
    start, end = _span(period)
    day = date.fromisoformat(filed_on[:10])
    return end <= day or (level and period.startswith("Q") and start <= day)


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
    name = "".join(word for word in words if word not in ("limited", "ltd"))  # "Adani Power Limited" is ADANIPOWER
    if set(words) <= _TITLES or (symbol and name == re.sub(r"[^a-z0-9&]", "", symbol.lower())):
        return ""
    return " ".join(word[:-1] if len(word) > 2 and word.endswith("s") and not word.endswith("ss") else word
                    for word in words)


def _owner(fact: dict[str, Any]) -> str:
    """Whom a figure is about: the one name two spellings of a part were settled to (`sentiment.figure_names`), or its own."""
    return " ".join(str(fact.get("part") or fact.get("scope") or "").split())


def _names_the_line(part: str, driver: dict[str, Any]) -> bool:
    """"Advances" as the part of an advances figure is no part, only the line's own name (RBL Bank, Q2 FY27)."""
    return part in {part_name(name) for name in (*driver["names"], driver["label"])}


def part_of(fact: dict[str, Any], symbol: str, driver: dict[str, Any]) -> tuple[str, str]:
    """``(part, as it was written)`` a figure is about, "" for the whole company: the line it was placed on, else as read."""
    if "part" in (placed := fact.get("placed") or {}):
        return part_name(placed["part"], symbol), placed["part"]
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
        line = _FILED_LINES.get(" ".join(word for word in metric_name(fact["metric"]).split() if word not in _SAME_SIZE))
        if not line or fact["held"] or fact["kind"] != "actual" or fact["base_unit"] != "INR" or part_name(_owner(fact), symbol):
            continue
        known = [abs(lines[line]) for lines in filed.get(period_name(fact["period"]), []) if lines.get(line)]
        size = abs(fact["value_low"])
        if known and size:
            off.append(all(not 1 / SCALE_OFF < size / value < SCALE_OFF for value in known))
    return len(off) >= 2 and 2 * sum(off) > len(off)


def of_another_size(readings: list[dict[str, Any]], symbol: str, filings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The documents whose revenue and profit are another size than the company's filed ones: none of their figures is used."""
    filed = _filed_periods(filings)
    return [reading for reading in readings if disagrees_with_filings(reading["facts"], symbol, filed)]


def _as_filed(point: dict[str, Any], period: str, filed: dict[str, list[dict[str, float]]]) -> bool:
    """Whether the company's EBITDA margin is near the filed ones, with or without other income; True where none is filed.

    Between two of them is near: a company may count some of its other income. Quarters alone: over a half or a full
    year the filed profit has the year's one-off gains in it (Themis prints -26.5%, SAMHI 37.3%, both right).
    """
    if not period.startswith("Q"):
        return True
    margins = [100 * (lines["operating_profit"] - other) / lines["revenue"]
               for lines in filed.get(period, []) if lines.get("revenue") and lines.get("operating_profit") is not None
               for other in (0, lines.get("other_income") or 0)]
    return not margins or min(margins) - MARGIN_POINTS <= point["low"] <= max(margins) + MARGIN_POINTS


def _basis(fact: dict[str, Any]) -> str:
    basis = " ".join(str(fact.get("basis") or "").lower().split())
    return "" if basis in _PLAIN_BASIS else basis


def agree(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return all(abs(a[k] - b[k]) <= SAME_WITHIN * max(abs(a[k]), abs(b[k])) for k in ("low", "high"))


def _step(point: dict[str, Any]) -> float:
    """What the last digit of a figure as printed is worth: 1 point of "56%", 100 crore of "₹7.9 thousand crore"."""
    printed = re.search(r"\d[\d,]*(?:\.(\d+))?", point["figure"])
    number = float(printed[0].replace(",", "")) if printed else 0
    return 10 ** -len(printed[1] or "") * abs(point["low"]) / number if number else 0.0


def _near(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Whether two documents say one thing, each to its own rounding: 36.2% and "about 37%"."""
    apart = abs(a["low"] - b["low"])
    return agree(a, b) or apart <= NEAR * max(abs(a["low"]), abs(b["low"])) or apart <= 1.01 * max(_step(a), _step(b))


def _settled(by_document: dict[int, list[dict[str, Any]]], readings: list[dict[str, Any]], planned: bool = False) -> dict[str, Any] | None:
    """The first document's one value, or None where another of the same quarter contradicts it.

    A plan is management's latest word: where two documents of a quarter differ, the later one's stands once it was
    placed. Lloyds' deck aimed at 8,000-10,000 tonnes of copper and its call, six days on, at 5,850 (Q2 FY27).

    A later quarter's document restates; one of the same quarter does not. Park's deck gave 68% occupancy, a
    competitor's, and its call 56% (Q2 FY27). Of 1,110 figures two documents of a quarter both gave, 18 differed so.
    """
    values = [(number, point) for number in sorted(by_document) if (point := _one_value(by_document[number]))]
    if not values:
        return None
    (first, shown), *others = values
    quarter = quarter_reported(readings[first]["filed_on"])
    if planned:
        latest, word = max(values, key=lambda value: readings[value[0]]["filed_on"])
        if word["placed"] and readings[latest]["filed_on"] > readings[first]["filed_on"]:
            return word
    return None if any(quarter_reported(readings[number]["filed_on"]) == quarter and not _near(shown, point)
                       for number, point in others) else shown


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


#: What a name says it measures that a chart of the plain measure does not: before other income, everyone's, or over
#: equity where the chart is over EBITDA.
_OTHER_MEASURE = re.compile(r"\boperating ebitda\b|\bindustry\b|\bpeers?\b|\bcompetitors?\b|\bprivate (?:sector )?(?:players|insurers|banks)\b|\bto (?:equity|net ?worth)\b", re.IGNORECASE)
#: How far a level or a share moved, not where it stands: "market share gain over LY" (LT Foods), "capacity added" (Balu Forge).
_CHANGED = re.compile(r"\b(?:gain|change|added|additions?|reduction|increase|decrease|opened|openings?|incremental|growth)\b", re.IGNORECASE)
#: What is not there yet: the drivers `is_pipeline` tells by their label.
_COMING = re.compile(r"\b(?:planned|being built|pipeline|launche[sd])\b", re.IGNORECASE)
_FROM_A_PART = re.compile(r"\b(?:from|via|through) (?!operations\b|continuing\b|ordinary\b)", re.IGNORECASE)


#: A figure below zero is printed so, or its sentence says so.
_BELOW_ZERO = re.compile(r"[-−–(]\s*(?:₹|rs\.?|inr)?\s*\d|\bloss(?:es)?\b|\bnegative\b|\bminus\b|\bnet cash\b|\boutflows?\b|\bbelow zero\b", re.IGNORECASE)


def _fall_read_as_loss(fact: dict[str, Any]) -> bool:
    """"Margin has declined from 40% to 34%" is a fall to 34% and no margin of -34% (GSP Crop, Q2 FY27)."""
    return fact["value_high"] < 0 and not _BELOW_ZERO.search(f"{fact['figure']} {fact['quote']}")


#: A year to date that is a whole year whatever quarter the slide reports: "₹1,896 Cr (rolling 12M – Oct'25 to Sep'26)".
_TWELVE_MONTHS = re.compile(r"\b(?:ttm|ltm|(?:rolling|trailing|last|past) (?:12|twelve)[ -]?m(?:onths?)?)\b", re.IGNORECASE)


def _over_twelve_months(fact: dict[str, Any], driver: dict[str, Any], period: str | None) -> bool:
    """Whether an amount given a quarter's or a half year's name was earned in the twelve months to its end."""
    return (not driver.get("level") and driver["unit"] not in ("%", "bps", "x", "days") and not str(period).startswith("FY")
            and bool(_TWELVE_MONTHS.search(f"{fact['metric']} {fact['quote']}")))


def _misspoken(fact: dict[str, Any]) -> bool:
    """Whether the transcript corrects the figure right after it: "10.39 lakh tons (error: actual number is 11.07 lakh tons)"."""
    number = re.search(r"\d[\d,.]*\d|\d", str(fact["figure"]))
    return bool(number and re.search(rf"(?<![\d.,]){re.escape(number[0])}(?![\d]|[.,]\d)[^()\[\]\d]{{0,25}}[(\[]\s*(?:errata|error|(?:to be )?read as|sic)\b",
                                     fact["quote"], re.IGNORECASE))


def _given_to_two_parts(stated: list[tuple]) -> set[int]:
    """The points of one page whose one number is two parts' for one period: bars told apart by colour alone, read as
    "Solar Cell 10,308" and "Solar Module 10,308" (Emmvee, Q2 FY27).

    Two names with one value everywhere are one part ("franchise centres", "franchise network"): only parts that differ
    in some other figure are two. A round or short number may be both's.
    """
    values: dict[tuple, dict[str, set[tuple[float, float]]]] = defaultdict(lambda: defaultdict(set))
    places: dict[tuple, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for _, _, slot, number, _, point in stated:
        value = (point["low"], point["high"])
        if slot[1]:
            values[slot[0], slot[-1]][slot[1]].add(value)
            if point["page"] and len(re.sub(r"\D", "", point["figure"]).strip("0")) >= 3:
                places[number, point["page"], slot[0], slot[-1], value][slot[1]].append(id(point))
    two = {pair for parts in values.values() for pair in permutations(parts, 2) if not parts[pair[0]] & parts[pair[1]]}

    def within(part: str, fuller: str) -> bool:  # "solar modules" is "solar pv modules" elsewhere in the deck
        return len(part.split()) > 1 and set(part.split()) <= set(fuller.split())

    return {point for parts in places.values() for pair in combinations(parts, 2)
            if not within(*pair) and not within(*pair[::-1]) and any(within(pair[0], a) and within(pair[1], b) for a, b in two)
            for part in pair for point in parts[part]}


def _of_a_parts_slide(stated: list[tuple], drivers: dict[str, dict[str, Any]]) -> set[int]:
    """The unlabelled points of slides about one business that do not say so beside the figure: L&T Finance's rural
    slide has "AUM 31,326 cr." and "branch 1,950" where its first slides have 1,34,600 for the company (Q2 FY27).

    Such a slide is told by a total less than half of what two other slides of the deck, or one by a listed name, give
    for that very period.
    """
    totals: dict[tuple, dict[int, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    listed: set[tuple] = set()
    for certain, _, slot, number, _, point in stated:
        if not slot[1] and not slot[3] and point["page"] and drivers[slot[0]]["unit"] not in ("%", "bps", "x", "days"):
            half, _, year = slot[-1].partition(" FY")
            level = drivers[slot[0]].get("level") and half in _ENDS_WITH  # where the half year ended is where its quarter did
            place = (number, slot[0], f"{_ENDS_WITH[half]} FY{year}" if level else slot[-1])
            totals[place][point["page"]].append(point)
            if certain:
                listed.add((*place, point["high"]))
    known: dict[tuple, float] = {}
    for place, pages in totals.items():
        on = Counter(value for points in pages.values() for value in {point["high"] for point in points})
        known[place] = max((value for value, slides in on.items() if slides > 1 or (*place, value) in listed), default=0.0)
    parts = {(place[0], page) for place, pages in totals.items() for page, points in pages.items()
             if 0 < 2 * max(point["high"] for point in points) < known[place]}
    return {id(point) for _, _, slot, number, _, point in stated if not slot[1] and (number, point["page"]) in parts}


#: Two quarters and the half year they make.
_HALVES = {"H1": ("Q1", "Q2"), "H2": ("Q3", "Q4")}


def _quarters_of_a_part(facts: list[dict[str, Any]], symbol: str) -> list[dict[str, Any]]:
    """The facts, with a slide's unnamed quarters given to the part whose half year they add up to.

    Pondy Oxides names Lead and Copper in pictures, which a reader of text does not see: its lead's 15,930 and 15,749
    tonnes were the company's, and are lead's half year, 31,679, on the slide before (Q2 FY27). A sum of four digits
    or more that comes out exactly is no chance; a half year that is the company's own too settles nothing.
    """
    halves: dict[tuple, dict[str, dict[str, Any]]] = defaultdict(dict)
    quarters: dict[tuple, dict[str, float]] = defaultdict(dict)
    for fact in facts:
        period = period_name(fact.get("period"))
        if fact["kind"] != "actual" or fact["held"] or not period or fact["value_low"] != fact["value_high"] or fact["base_unit"] == "%":
            continue
        measure, value = (fact.get("chart") or metric_name(fact["metric"]), fact["base_unit"]), fact["value_low"]
        part = part_name(_owner(fact), symbol)
        if period[:2] in _HALVES:
            halves[*measure, period, value][part] = fact
        elif period[0] == "Q" and not part and fact.get("page"):
            quarters[*measure, fact["page"]][period] = value
    owners: dict[tuple, dict[str, Any]] = {}
    for place, stated in quarters.items():
        named: dict[str, dict[str, Any]] = {}
        for half, (first, second) in _HALVES.items():
            for year in {period[3:] for period in stated}:
                pair = (stated.get(f"{first} {year}"), stated.get(f"{second} {year}"))
                if None in pair or len(f"{sum(pair):.0f}".rstrip("0")) < 4:
                    continue
                parts = halves.get((*place[:2], f"{half} {year}", sum(pair)), {})
                named |= {part: fact for part, fact in parts.items() if "" not in parts}
        if len(named) == 1:
            (owners[place],) = named.values()

    def half_of(fact: dict[str, Any]) -> dict[str, Any] | None:
        place = (fact.get("chart") or metric_name(fact["metric"]), fact["base_unit"], fact.get("page"))
        return owners.get(place) if not part_name(_owner(fact), symbol) else None

    # The half year's accounts are the quarters' too: "standalone" beside one and not the other is one series.
    return [fact | {"part": _owner(half), "basis": half.get("basis")} if (half := half_of(fact)) else fact for fact in facts]


#: Words of a measure's name a sentence says in its own way: "revenue up 10%" is a growth.
_SAID_OTHERWISE = frozenset({"growth", "yoy", "qoq", "ratio", "total", "overall", "of", "on", "the"})


def _on_a_second_chart(stated: list[tuple], metrics: dict[int, str]) -> set[int]:
    """The points whose number is another chart's too, for the same part and period, and is not their own.

    Of two readings of one slide or call the one its own words name stays: Ddev's row of EBITDA margins, "12% 11% 11%",
    was also its gross margins. One name on two charts is the chart's that lists it: JSLL's "2,424 operational beds" was
    also its seats. A call's "5.8% EBITDA" is the deck's "adjusted EBITDA 5.8%" by a shorter name (FirstCry). Two
    measures that are equal and both named are both right (Marico's sales and volumes grew 10%).
    """
    places: dict[tuple, list[tuple]] = defaultdict(list)
    rows: dict[tuple, set[int]] = defaultdict(set)
    for certain, _, slot, number, _, point in stated:
        words = set(metrics[id(point)].split()) - _SAID_OTHERWISE
        named = words <= set(metric_name(point["quote"]).split())
        row = (slot[0], slot[1], number, point["page"], point["quote"])
        rows[row].add(id(point))
        if len(re.sub(r"\D", "", point["figure"])) < 2:  # six crore lent and six crore of loans are two sixes
            continue
        places[slot[1], slot[3], slot[4], point["low"], point["high"]].append((row, words, named, certain))

    def another_owns(row: tuple, words: set[str], named: bool, certain: bool, other: tuple) -> bool:
        theirs, said, they_name, listed = other
        if row[0] == theirs[0]:
            return False
        if row[2:4] == theirs[2:4] and (listed and not certain if words == said else they_name and not named):
            return True
        return bool(words) and words < said and certain and listed

    # One figure of a row that is another measure's is the whole row's mistake.
    return {point for read in places.values() for mine in read if any(another_owns(*mine, other) for other in read)
            for point in rows[mine[0]]}


#: What a name adds to a chart's that makes it another thing: part of a period, more than one, a moment that is not the
#: period's end, or a total with something left out or put in. Read in 1,453 documents' names (23 Dec 2026).
_NOT_THAT = re.compile(
    r"\b(?:excl(?:uding)?|incl(?:uding)?|without|before(?! exceptional)|prior year|a year ago|previous|at acquisition|acquired|commissioned|commenced|"
    r"launched|exited|signed|planned|under fit out|closures?|reserved|negotiated|pipeline|potential|peak|life ?time|ltv|cumulative|since|"
    r"till date|to date|milestone|crossed|impact|premium over|correction|accretion|surplus|provision coverage|ttm|trailing|ltm|"
    r"new(?:ly)?[ -]to[ -]\w+|new (?:active )?(?:customers?|clients?|borrowers?|members?|subscribers?|users?|merchants?|accounts?)|"
    r"adjusted|normali[sz]ed|pre ind ?as|\d+ years?|five years?|years? average|full year average|headroom|still to be)\b", re.IGNORECASE)
#: A month's or a pace is no period's sum.
_OF_A_MONTH = re.compile(r"\b(?:monthly|per month|a month|run rate|annuali[sz]ed|annual)\b", re.IGNORECASE)
_SAID_OF_A_MONTH = re.compile(r"\b(?:last month|this month|per month|a month|every month|each month)\b", re.IGNORECASE)
_OVER_A_QUARTER = re.compile(r"\bqoq\b|\bquarter[ -]on[ -]quarter\b|\bsequential", re.IGNORECASE)
#: "We also secured orders aggregating INR14 crores from a domestic customer" is some orders, not the quarter's (Inox India).
_ONE_ORDER = re.compile(r"\b(?:an|one|single|repeat|maiden|first) order (?!book|intake|inflow)|\borders? [^.;]{0,80}\bfrom (?:a|an|one)\b", re.IGNORECASE)
#: Words that name no measure alone: "beds" is the bed count, "beds occupied" is not.
_TOO_FEW = ({"order"}, {"bed"})


#: "Within exports, Europe contributed 43%" is 43% of exports, not of sales (Supriya, Q2 FY27).
_SHARE_OF_A_PART = re.compile(r"\bwithin (?:the |our )?(?:exports?|domestic|api|formulations?|cdmo|international)\b", re.IGNORECASE)
_OF_A_PERIOD = r"\s*of\s+((?:Q[1-4]|H[12]|9M|FY)[ -]?(?:FY)?[ -]?'?\d{2}(?:\d{2})?)\b"


def _dated_otherwise(fact: dict[str, Any], period: str | None) -> bool:
    """Whether the figure is "85% of Q2FY27 revenues" and was read as another period's (Alivus, as Q4 FY26). A period
    anywhere else in the sentence is often the one it is compared with."""
    said = re.search(re.escape(str(fact["figure"])) + _OF_A_PERIOD, str(fact["quote"]), re.IGNORECASE)
    return bool(said and period) and period_name(said[1]) not in (None, period)


def _name_words(text: str) -> set[str]:
    """The words of a name, one form for one and many: "Net NPAs" and "net npa"."""
    return {word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word
            for word in metric_name(text).replace("/", " ").replace("ebidta", "ebitda").split()}


def _goes_by_its_name(fact: dict[str, Any], driver: dict[str, Any]) -> bool:
    """Whether the figure's own name holds one of its chart's: "domestic order inflow", or "revenue" of the part "India".

    Told the charts, the reader named "gross debt" and "return on equity" as printed and put them on the nearest one,
    net debt and return on assets. A name as short as "margin" is made whole by its quote.
    """
    said = _name_words(fact["metric"])
    printed = _name_words(fact["quote"])
    return any((name <= said | _name_words(fact["scope"]) and name not in _TOO_FEW) or (said < name and name <= printed)
               for name in map(_name_words, (*driver["names"], driver["label"])))


def _of_another_span(fact: dict[str, Any], driver: dict[str, Any]) -> bool:
    """Whether a figure is for a month, a pace or one order where its chart sums the period, or over a quarter where it
    is over a year. However good its name: "disbursements" that were "last month, INR5.5 crores" (Moneyboxx)."""
    name, quote = fact["metric"], fact["quote"]
    if "over a year" in driver["means"].split(";")[0]:
        return bool(_OVER_A_QUARTER.search(name)) or (not re.search(r"\byoy\b", name) and bool(_OVER_A_QUARTER.search(quote)))
    if driver["key"] == "order_inflow" and _ONE_ORDER.search(re.split(r"\bincluding\b", quote)[0]):
        return True
    named = any(_OF_A_MONTH.search(said) for said in driver["names"])
    return sums_a_period(driver) and not named and bool(_OF_A_MONTH.search(name) or _SAID_OF_A_MONTH.search(quote))


def _of_another_measure(fact: dict[str, Any], driver: dict[str, Any], part: str) -> bool:
    """Whether a figure its reader put on a chart has a name that says otherwise: "operating EBITDA margin" under
    EBITDA margin, the private players' market share, "ethanol sold from syrup route" as the company's."""
    # A name two models sorted since (`driver`) was asked about by itself; the reader's own chart was not.
    if fact.get("driver") != driver["key"] and not _goes_by_its_name(fact, driver):
        return True
    for pattern in (_OTHER_MEASURE, _NOT_THAT):
        other = pattern.search(fact["metric"])
        if other and not any(other[0].lower() in name for name in driver["names"]):
            return True
    if ((driver.get("level") or driver["unit"] in ("%", "days")) and _CHANGED.search(fact["metric"])
            and not any(_CHANGED.search(name) for name in driver["names"])):
        return True
    return not part and bool(_FROM_A_PART.search(fact["metric"])) and not any(_FROM_A_PART.search(name) for name in driver["names"])


def by_name(drivers: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """The drivers each listed name may mean. A mill's "sales volume" is yarn in tonnes and fabric in metres: one name,
    two charts, told apart by the unit."""
    named: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for driver in drivers:
        for name in {metric_name(name) for name in driver["names"]}:
            named[name].append(driver)
    return named


def charts_of(fact: dict[str, Any], named: dict[str, list[dict[str, Any]]],
              by_key: dict[str, dict[str, Any]]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """``(listed, driver)``: the driver whose list holds the figure's name, and the one it is charted under: where it was
    moved to (`sentiment.figure_placement`), else that, else the chart its reader put it on or its name was sorted into. A
    moved one has no listed driver: it fills a gap of its new line, and never argues with the line's own figures."""
    listed = next((d for d in named.get(metric_name(fact["metric"]), ()) if in_unit(fact, d["unit"]) is not None), None)
    placed = by_key.get((fact.get("placed") or {}).get("driver"))
    if placed is not None and in_unit(fact, placed["unit"]) is not None:
        return None, placed
    return listed, listed or by_key.get(fact.get("chart") or fact.get("driver"))


def _bases_of_lines(readings: list[dict[str, Any]], symbol: str, named: dict[str, list[dict[str, Any]]],
                    by_key: dict[str, dict[str, Any]]) -> dict[tuple[str, str], str]:
    """The version of the accounts each line's own figures are of, "" where any is plain: a figure moved there is one of
    them. Cholamandalam's loans against property, "managed" in its deck, lost three quarters to a call's plain one."""
    found: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for fact in (fact for reading in readings for fact in reading["facts"]):
        if (fact["held"] in (None, "no unit") and (fact.get("placed") or {}).get("does") in (None, "kept")
                and (driver := charts_of(fact, named, by_key)[1]) is not None and in_unit(fact, driver["unit"]) is not None):
            found[driver["key"], part_of(fact, symbol, driver)[0]][_basis(fact)] += 1
    return {line: "" if "" in said else said.most_common(1)[0][0] for line, said in found.items()}


def is_pipeline(driver: dict[str, Any]) -> bool:
    """Whether a driver counts what is coming (planned beds, capacity being built, launches) or a change, so that a
    figure "added" is its own."""
    return bool(_COMING.search(driver["label"]) or _CHANGED.search(driver["label"]))


def _points(readings: list[dict[str, Any]], symbol: str, drivers: list[dict[str, Any]], held: dict[str, int]):
    """Each slot's statements by document; a slot is driver, part, basis, actual or not, period.

    A part is left out where no quote names it and its every figure is the whole company's: under its India
    heading Marico writes "EBITDA margin expanded to 18.2%", the group's (Q2 FY27). One quarter alike is chance.
    """
    named, by_key = by_name(drivers), {driver["key"]: driver for driver in drivers}
    spelt: dict[str, Counter] = defaultdict(Counter)
    slots: dict[tuple, dict[int, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    bases = _bases_of_lines(readings, symbol, named, by_key)
    stated, metrics = [], []
    for number, reading in enumerate(readings):
        for fact in reading["facts"]:
            listed, driver = charts_of(fact, named, by_key)
            if driver is None or fact["held"] not in (None, "no unit"):
                continue
            placed = fact.get("placed") or {}
            if placed.get("does") in ("held", "asked"):  # its own passage says otherwise, or a second model is still to say
                held["not its line"] += 1
                continue
            value = in_unit(fact, driver["unit"])
            if value is None:
                continue
            if fact["base_unit"] not in driver.get("counts", (fact["base_unit"],)):  # 48 hotels are not 48 rooms (Suba, Q2 FY27)
                held["another measure"] += 1
                continue
            if not _possible(value, driver) or (not _CHANGED.search(driver["label"]) and _fall_read_as_loss(fact)):
                held["not possible"] += 1
                continue
            planned = placed.get("kind", fact["kind"]) != "actual"
            period = period_name(fact["period"])
            part, written = part_of(fact, symbol, driver)
            if driver.get("parts_only") and (part in ("", "other") or _SHARE_OF_A_PART.search(fact["quote"])):
                held["another measure"] += 1  # the company's own sales are its quarterly results
                continue
            if not planned and _dated_otherwise(fact, period):
                held["another measure"] += 1
                continue
            moved = placed.get("does") == "moved"
            if not listed and not moved and _of_another_measure(fact, driver, part):
                held["another measure"] += 1
                continue
            if not planned and (_misspoken(fact) or _over_twelve_months(fact, driver, period) or _of_another_span(fact, driver)):
                held["another measure"] += 1
                continue
            undated = period is None and not planned
            if undated and (part or not driver.get("level") or reading["source"] != "presentation"):
                continue
            if undated:
                period, _ = quarter_reported(reading["filed_on"])
            if not planned:
                if not driver.get("signed") and str(fact["figure"]).lstrip().startswith("+"):
                    held["another measure"] += 1  # "+1.40" is a gain
                    continue
                if not _over_by(period, reading["filed_on"], bool(driver.get("level"))):
                    held["not over"] += 1
                    continue
            slot = (driver["key"], part, bases.get((driver["key"], part), "") if moved else _basis(fact), planned, period)
            # A name a model sorted, a part that only repeats the line's name or a figure with no date fills a gap; it
            # never argues with one that is sure ("386 added" beside a headcount, Kotak's two kinds of advances).
            certain = bool(listed) and not undated and not _names_the_line(part_name(_owner(fact), symbol), driver)
            metrics.append(metric_name(fact["metric"]))
            stated.append((certain, written, slot, number, not part or bool(set(part.split()) & set(part_name(fact["quote"]).split())), {
                "low": value[0], "high": value[1], "figure": str(fact["figure"]), "source": number,
                "page": fact.get("page"), "quote": " ".join(str(fact["quote"]).split())[:MAX_QUOTE],
                "placed": placed.get("does") in ("kept", "moved"),
                # A driver stated in either currency says which.
                **({"currency": fact["base_unit"]} if driver["unit"] == "any money" else {}),
            }))
    wrong = _given_to_two_parts(stated) | _of_a_parts_slide(stated, by_key)
    held["two values"] += len(wrong)
    twice = _on_a_second_chart(stated, {id(row[-1]): metric for row, metric in zip(stated, metrics, strict=True)})
    held["another measure"] += len(twice - wrong)
    wrong |= twice
    stated = [row for row in stated if id(row[-1]) not in wrong]
    # A half year's level fills its last quarter; one that differs is what was added in it: "56 centres in H1" (PWL).
    quarters = {slot for _, _, slot, *_ in stated}
    ending = []
    for certain, written, slot, *rest in stated:
        half, _, year = str(slot[4]).partition(" FY")
        if by_key[slot[0]].get("level") and not slot[3] and half in _ENDS_WITH:
            slot = (*slot[:4], f"{_ENDS_WITH[half]} FY{year}")
            if slot in quarters:
                continue
        ending.append((certain, written, slot, *rest))
    stated = ending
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


def _over_the_whole(series: dict[tuple, list[dict[str, Any]]], levels: set[str]) -> set[int]:
    """The points, by id, of a part larger than its whole, and of the whole: one of the two is something else.

    L&T Finance's "AUM crossed 30,000 cr" was one business's, its book 1,36,635 (Q2 FY27). So was the year-ago 26,617
    on its next slide: no whole the same document gives is believed while it too is smaller than that part.
    """
    wrong = set()
    for (key, scope, basis), points in series.items():
        whole = {point["period"]: point for point in series.get((key, "", basis), ())} if scope and key in levels else {}
        for point in points:
            if (total := whole.get(point["period"])) and point["low"] > total["high"] * (1 + SAME_WITHIN):
                wrong |= {id(point), id(total)}
                wrong |= {id(p) for p in whole.values() if p["source"] == total["source"] and p["high"] < point["low"]}
    return wrong


def _there_and_back(series: dict[tuple, list[dict[str, Any]]], levels: set[str]) -> set[int]:
    """The points, by id, of a level less than half, or more than twice, both the one before and the one after it.

    Power Mech's order book, 53,994, then 15,900, then 55,151: the middle one leaves the mining orders out and says so
    sentences away. An order book or a loan book does not fall by two thirds and come back.
    """
    wrong = set()
    for (key, _, _), points in series.items():
        if key in levels:
            ordered = sorted(points, key=lambda point: _span(point["period"])[1])
            for before, point, after in zip(ordered, ordered[1:], ordered[2:]):
                sides = (before["high"], after["high"])
                if min(sides) > 0 and (2 * point["high"] < min(sides) or point["low"] > 2 * max(sides)):
                    wrong.add(id(point))
    return wrong


def _at_two_heights(series: dict[tuple, list[dict[str, Any]]], levels: set[str]) -> set[int]:
    """The points, by id, of a level that a year ends at one height and its last quarter at another."""
    wrong = set()
    for (key, *_), points in series.items():
        by_period = {point["period"]: point for point in points} if key in levels else {}
        for period, point in by_period.items():
            if (last := by_period.get(f"Q4 {period}")) and not _near(point, last):
                wrong |= {id(point), id(last)}
    return wrong


def _standalone_too(driver: dict[str, Any], scope: str, basis: str, series: dict[tuple, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """The periods only a line's "standalone" figures cover, where the line counts things and not money.

    The parent's margin is not the group's, but its iron ore is the group's iron ore: Lloyds' call gave the quarter's 3.95
    million tonnes under its standalone results, and the deck's one yearly figure hid it (Q2 FY27). None where the two
    differ on a period both have; the whole company's must agree on one, since a subsidiary may make the rest.
    """
    if basis or driver["unit"] in _OF_THE_ACCOUNTS or driver["unit"].startswith(("INR", "USD")):
        return []
    plain, own = ({p["period"]: p for p in series.get((driver["key"], scope, b), ())} for b in ("", "standalone"))
    both = plain.keys() & own.keys()
    if any(not agree(plain[period], own[period]) for period in both) or not (scope or both):
        return []
    return [point for period, point in own.items() if period not in plain]


def _one_part_twice(parts: list[dict[str, Any]], symbol: str) -> list[dict[str, Any]]:
    """The parts with one that goes by a longer name joined to the same one: "Warora" and "Warora Power Project".

    One name holds the other's words, and every period both have, two or more, agrees. One period alike is chance: Power
    Mech's civil power and civil non-power order books were both 4,100 crore (Q2 FY27).
    """
    kept: list[dict[str, Any]] = []
    for part in sorted(parts, key=lambda p: (-len(p["points"]), len(p["scope"]), p["scope"])):
        words, points = set(part_name(part["scope"], symbol).split()), {p["period"]: p for p in part["points"]}
        for other in kept:
            theirs, known = set(part_name(other["scope"], symbol).split()), {p["period"]: p for p in other["points"]}
            shared = points.keys() & known.keys()
            if (words and theirs and (words <= theirs or theirs <= words) and part["basis"] == other["basis"]
                    and len(shared) > 1 and all(agree(points[period], known[period]) for period in shared)):
                other["points"] = sorted((points | known).values(), key=lambda p: period_key(p["period"]))
                break
        else:
            kept.append(part)
    return kept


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
    name = with_its_businesses(name, said_by(readings))
    drivers = drivers_of(name)
    readings = sorted(readings, key=lambda r: (r["filed_on"], r["source_id"]), reverse=True)
    readings.sort(key=lambda r: SOURCE_ORDER.index(r["source"]))
    held = {"two values": 0, "out of line": 0, "not possible": 0, "not as filed": 0, "another's slide": 0,
            "another version's": 0, "another measure": 0, "not over": 0, "part over whole": 0, "stale": 0, "not its line": 0}
    filed = _filed_periods(filings)
    for reading in of_another_size(readings, symbol, filings):
        readings.remove(reading)
        held["not as filed"] += len(reading["facts"])
        logger.warning("%s: %s %s left out, its revenue and profit are another size than its filings'",
                       symbol, reading["source"], reading["source_id"])
    for number, reading in enumerate(readings):
        others = _others_slides(reading["facts"], symbol, filed)
        own = [fact for fact in reading["facts"] if fact.get("page") not in others or part_name(_owner(fact), symbol)]
        held["another's slide"] += len(reading["facts"]) - len(own)
        readings[number] = {**reading, "facts": _quarters_of_a_part(own, symbol)}
    series: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    plans: list[dict[str, Any]] = []
    units = {driver["key"]: driver["unit"] for driver in drivers}
    labels = {driver["key"]: driver["label"] for driver in drivers}
    for (key, scope, basis, planned, period), by_document in _points(readings, symbol, drivers, held).items():
        point = _settled(by_document, readings, planned)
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
    levels = {driver["key"] for driver in drivers if driver.get("level") and not driver.get("signed")}
    ending = {driver["key"] for driver in drivers if driver.get("level")}
    # One after the other: what a check removes is no neighbour to the next.
    for reason, found, of in (("part over whole", _over_the_whole, levels), ("two values", _at_two_heights, ending),
                              ("out of line", _there_and_back, levels)):
        wrong = found(series, of)
        held[reason] += len(wrong)
        for points in series.values():
            points[:] = [point for point in points if id(point) not in wrong]
    newest = max((date.fromisoformat(reading["filed_on"][:10]) for reading in readings), default=None)
    for points in series.values():
        if points and (newest - max(_span(point["period"])[1] for point in points)).days > STALE_DAYS:
            held["stale"] += len(points)
            points.clear()
    out = []
    for driver in drivers:
        parts = []
        for scope in dict.fromkeys(s for k, s, _ in series if k == driver["key"]):
            # The plain figures, else the one version of the accounts there is, named.
            bases = sorted((b for k, s, b in series if (k, s) == (driver["key"], scope)), key=lambda b: (b != "", b))
            basis = next((b for b in bases if series[driver["key"], scope, b]), None)
            if basis is not None:
                points = [*series[driver["key"], scope, basis], *_standalone_too(driver, scope, basis, series)]
                points.sort(key=lambda p: period_key(p["period"]))
                parts.append({"scope": scope, "basis": basis or None, "points": points})
        if parts:
            parts = _one_part_twice(parts, symbol)
            parts.sort(key=lambda p: (p["scope"] != "", -len(p["points"])))
            out.append({k: driver[k] for k in ("key", "label", "unit", "better")} | {"parts": parts})
    if not out and not plans:
        return None
    for point in [p for driver in out for part in driver["parts"] for p in part["points"]] + plans:
        point.pop("placed", None)
    return {
        "symbol": symbol, "group": name, "drivers": out, "planned": plans, "held": held,
        "sources": [{"kind": r["source"], "id": r["source_id"], "filed_on": r["filed_on"]} for r in readings],
    }
