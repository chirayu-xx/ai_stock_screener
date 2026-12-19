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
_PLAIN_BASIS = {"", "consolidated", "reported", "consolidated, reported"}
_FILLER = re.compile(r"\(.*?\)|\b(?:number of|total number of|as of date|end of period|for the (?:quarter|period|year))\b")
_PERIOD = re.compile(r"^\s*(?:(Q[1-4]|H[12]|[12]H|9M)\s*)?FY\s*'?(?:20)?(\d\d)\s*E?\s*$", re.IGNORECASE)
_COUNTS = re.compile(r"^[a-z0-9 ./&+-]*$")


@cache
def groups() -> dict[str, dict[str, Any]]:
    return json.loads(DRIVERS_FILE.read_text())["groups"]


def group_of(industry: str | None) -> str | None:
    """The group whose drivers an NSE basic industry is shown with; None where none is written yet."""
    return next((name for name, group in groups().items() if industry in group["industries"]), None)


def metric_name(text: str) -> str:
    """A metric as the dictionary spells it: lower case, no brackets or filler, words only."""
    text = _FILLER.sub(" ", str(text).lower().replace("per cent", "%"))
    return " ".join(re.sub(r"[^a-z0-9&/ ]+", " ", text).split())


@cache
def _named_in(group: str) -> re.Pattern[str]:
    names = {metric_name(name) for driver in groups()[group]["drivers"] for name in driver["names"]}
    # "EBITDA Margins", and "Net Debt to EBITDA2" with its footnote.
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(sorted(map(re.escape, names), key=len, reverse=True)) + r")s?\d?(?![a-z0-9])")


def names_a_driver(text: str, group: str) -> bool:
    """Whether a slide prints a number and one of the group's drivers by a name it goes by."""
    return bool(re.search(r"\d", text) and _named_in(group).search(metric_name(text)))


def period_name(text: Any) -> str | None:
    """"Q2FY27", "Q2 FY2027" and "q2 fy27" as "Q2 FY27"; None for anything but a quarter, half, nine months or year."""
    match = _PERIOD.match(str(text or ""))
    if not match:
        return None
    part, year = (match.group(1) or "").upper(), match.group(2)
    if part in ("1H", "2H"):
        part = f"H{part[0]}"
    return f"{part} FY{year}".strip()


def period_key(period: str) -> tuple[int, int]:
    """Sorts periods by when they end, a longer one after a shorter one ending with it."""
    part, _, year = period.rpartition("FY")
    return int(year), {"Q1": 10, "Q2": 20, "H1": 21, "Q3": 30, "9M": 31, "Q4": 40, "H2": 41, "": 42}[part.strip()]


def in_unit(fact: dict[str, Any], unit: str) -> tuple[float, float] | None:
    """The fact's value in its driver's unit, or None where it counts something else.

    A figure printed under a bare scale ("Subscriber base (mn)") has no unit of its own: the driver gives it one.
    """
    low, high, base = fact["value_low"], fact["value_high"], str(fact["base_unit"] or "")
    if low is None:
        return None
    factor = None
    if unit in ("tonnes", "tonnes/annum") and base in ("mt", "mt/annum", "million tonnes"):
        factor = 1e6 if abs(high) < 1000 else 1.0  # JSW's "7.27 mt" is million tonnes; "78,000 mt" metric ones.
    elif unit == "tonnes/annum":
        factor = 1.0 if base in ("tonnes/annum", "tonnes") else None
    elif unit == "watts":
        factor = {"gw": 1e9, "gigawatt": 1e9, "mw": 1e6, "megawatt": 1e6}.get(base)
    elif unit == "sq ft":
        factor = {"sq ft": 1.0, "sqft": 1.0, "msf": 1e6}.get(base)
    elif unit == "x":
        factor = 1.0 if base in ("x", "ratio", "times") else None
    elif unit == "count":
        counted = "/" not in base.removesuffix("/month").removesuffix("/year") and _COUNTS.match(base)
        factor = 1.0 if counted and base not in ("%", "bps", "x", "ratio", "days", "tonnes", "mt") else None
    elif unit == "INR":
        factor = 1.0 if base in ("INR", "INR/day", "INR/month", "") else None
    elif unit == "any money":
        factor = 1.0 if base in ("INR", "USD") else None
    elif base == unit:
        factor = 1.0
    return None if factor is None else (round_half_up(low * factor, 4), round_half_up(high * factor, 4))


def _part(scope: Any, symbol: str = "") -> str:
    """What tells a part of the company from another, "" for the whole: one name for every way it is spelt."""
    words = re.sub(r"[^a-z0-9&]+", " ", str(scope or "").lower()).split()
    words = ["india" if word == "domestic" else word for word in words if word not in _SAME_PART]
    if set(words) <= _TITLES or (symbol and "".join(words) == re.sub(r"[^a-z0-9&]", "", symbol.lower())):
        return ""
    return " ".join(word[:-1] if len(word) > 2 and word.endswith("s") and not word.endswith("ss") else word
                    for word in words)


def _scope(fact: dict[str, Any], symbol: str, driver: dict[str, Any]) -> tuple[str, str]:
    """``(part, as it was written)`` a figure is about."""
    written = " ".join(str(fact.get("scope") or "").split())
    if part := _part(written, symbol):
        return part, written
    # "Domestic Volume Growth 10%" in Marico's consolidated table is India's, whatever scope it was read with.
    if {"india", "domestic"} & set(metric_name(fact["metric"]).split()) and "india" not in driver["label"].lower():
        return "india", "India"
    return "", ""


def _possible(value: tuple[float, float], driver: dict[str, Any]) -> bool:
    """Whether a driver can have the value: no hospital is 540% full, no network has fewer than no towers."""
    if driver.get("signed"):
        return True
    return value[0] >= 0 and (driver["unit"] != "%" or value[1] <= MOST_PERCENT)


def _filed_quarters(filings: list[dict[str, Any]]) -> dict[str, list[dict[str, float]]]:
    """"Q2 FY27" -> the lines filed for it, consolidated and standalone."""
    quarters: dict[str, list[dict[str, float]]] = defaultdict(list)
    for row in filings:
        year, month = int(row["period_end"][:4]), int(row["period_end"][5:7])
        name = {6: "Q1", 9: "Q2", 12: "Q3", 3: "Q4"}.get(month)
        if name:
            quarters[f"{name} FY{(year + (month > 3)) % 100:02d}"].append(row.get("lines") or {})
    return quarters


def disagrees_with_filings(facts: list[dict[str, Any]], symbol: str, filed: dict[str, list[dict[str, float]]]) -> bool:
    """Whether most of the revenue, EBITDA and profit a document states are another size than the filed ones.

    Lakhs read as crores, or a file put under the wrong company, makes every figure in it wrong alike.
    """
    off = []
    for fact in facts:
        line = _FILED_LINES.get(metric_name(fact["metric"]))
        if not line or fact["held"] or fact["kind"] != "actual" or fact["base_unit"] != "INR" or _part(fact["scope"], symbol):
            continue
        known = [abs(lines[line]) for lines in filed.get(period_name(fact["period"]), []) if lines.get(line)]
        size = abs(fact["value_low"])
        if known and size:
            off.append(all(not 1 / SCALE_OFF < size / value < SCALE_OFF for value in known))
    return len(off) >= 2 and 2 * sum(off) > len(off)


def _as_filed(point: dict[str, Any], period: str, filed: dict[str, list[dict[str, float]]]) -> bool:
    """Whether the company's EBITDA margin is near the filed one, with or without other income; True where none is filed."""
    margins = [100 * (lines["operating_profit"] - other) / lines["revenue"]
               for lines in filed.get(period, []) if lines.get("revenue") and lines.get("operating_profit") is not None
               for other in (0, lines.get("other_income") or 0)]
    return not margins or any(abs(point["low"] - margin) <= MARGIN_POINTS for margin in margins)


def _basis(fact: dict[str, Any]) -> str:
    basis = " ".join(str(fact.get("basis") or "").lower().split())
    return "" if basis in _PLAIN_BASIS else basis


def _agree(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return all(abs(a[k] - b[k]) <= SAME_WITHIN * max(abs(a[k]), abs(b[k])) for k in ("low", "high"))


def _one_value(stated: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The one value a document gives for a slot: the most exact statement, or None where two disagree.

    KEC's deck labels its standalone profit and its consolidated one alike (80 and 30, Q2 FY27): neither is shown.
    """
    if any(not _agree(stated[0], other) for other in stated[1:]):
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


def _points(readings: list[dict[str, Any]], symbol: str, drivers: list[dict[str, Any]], held: dict[str, int]):
    """Each slot's statements by document; a slot is driver, part, basis, actual or not, period.

    A part is left out where no quote names it and its every figure is the whole company's: under its India
    heading Marico writes "EBITDA margin expanded to 18.2%", the group's (Q2 FY27). One quarter alike is chance.
    """
    named = {metric_name(name): driver for driver in drivers for name in driver["names"]}
    spelt: dict[str, Counter] = defaultdict(Counter)
    slots: dict[tuple, dict[int, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    stated = []
    for number, reading in enumerate(readings):
        for fact in reading["facts"]:
            driver = named.get(metric_name(fact["metric"]))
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
            if period is None and not planned:
                continue
            part, written = _scope(fact, symbol, driver)
            spelt[part][written] += 1
            slot = (driver["key"], part, _basis(fact), planned, period)
            stated.append((slot, number, not part or bool(set(part.split()) & set(_part(fact["quote"]).split())), {
                "low": value[0], "high": value[1], "figure": str(fact["figure"]), "source": number,
                "page": fact.get("page"), "quote": " ".join(str(fact["quote"]).split())[:MAX_QUOTE],
            }))
    for slot, number, _, point in stated:
        slots[slot][number].append(point)
    # Where the company has two values the part's may be the true owner of one: Bajaj Housing's loan book.
    whole = {(slot[0], slot[-1], points[0]["low"], points[0]["high"]) for slot, read in slots.items() if not slot[1]
             for points in read.values() if _one_value(points)}
    own = {slot[:3] for slot, _, named_there, point in stated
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
    held = {"two values": 0, "out of line": 0, "not possible": 0, "not as filed": 0}
    filed = _filed_quarters(filings)
    for reading in [r for r in readings if disagrees_with_filings(r["facts"], symbol, filed)]:
        readings.remove(reading)
        held["not as filed"] += len(reading["facts"])
        logger.warning("%s: %s %s left out, its revenue and profit are another size than its filings'",
                       symbol, reading["source"], reading["source_id"])
    series: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    plans: list[dict[str, Any]] = []
    for (key, scope, basis, planned, period), by_document in _points(readings, symbol, drivers, held).items():
        point = next((p for i in sorted(by_document) if (p := _one_value(by_document[i]))), None)
        if point is None:
            held["two values"] += 1
        elif key == "ebitda_margin" and not scope and not planned and not _as_filed(point, period, filed):
            held["not as filed"] += 1
        elif planned:
            plans.append({"driver": key, "scope": scope, "period": period, **point})
        else:
            series[key, scope, basis].append({"period": period, **point})
    units = {driver["key"]: driver["unit"] for driver in drivers}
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
