"""A company's operating figures over time, folded from what its calls and decks were read as.

Input: the company's `fact_readings` (`sentiment.company_facts` facts, one list a document) and its NSE
industry. Output: one series per driver and part of the company, what management plans, and where each
point is written. `industry_drivers.json` names each industry's drivers; editing it needs a re-fold, never
a re-read. Display evidence: nothing scores it. Design: docs/company_facts_design.md.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from functools import cache
from pathlib import Path
from statistics import median
from typing import Any

from screener.numeric import round_half_up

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

_COMPANY = {"", "company", "group", "consolidated", "overall", "total", "the company", "consolidated group"}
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


def _scope(fact: dict[str, Any], symbol: str) -> str:
    scope = " ".join(str(fact.get("scope") or "").split())
    return "" if scope.lower() in _COMPANY or scope.lower() == symbol.lower() else scope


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
    return max(stated, key=lambda point: len(re.sub(r"\D", "", point["figure"])))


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


def _points(readings: list[dict[str, Any]], symbol: str, drivers: list[dict[str, Any]]):
    """Each slot's statements by document; a slot is driver, part, basis, actual or not, period."""
    named = {metric_name(name): driver for driver in drivers for name in driver["names"]}
    spelt: dict[str, str] = {}
    slots: dict[tuple, dict[int, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for number, reading in enumerate(readings):
        for fact in reading["facts"]:
            driver = named.get(metric_name(fact["metric"]))
            if driver is None or fact["held"] not in (None, "no unit"):
                continue
            value = in_unit(fact, driver["unit"])
            if value is None:
                continue
            planned = fact["kind"] != "actual"
            period = period_name(fact["period"])
            if period is None and not planned:
                continue
            scope = _scope(fact, symbol)
            # "Auto" and "auto" are one part of M&M, spelt as first met.
            slot = (driver["key"], spelt.setdefault(scope.lower(), scope), _basis(fact), planned, period)
            slots[slot][number].append({
                "low": value[0], "high": value[1], "figure": str(fact["figure"]), "source": number,
                "page": fact.get("page"), "quote": " ".join(str(fact["quote"]).split())[:MAX_QUOTE],
            })
    return slots


def fold(symbol: str, industry: str | None, readings: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The company's file, or None where its industry has no drivers or none was found.

    ``readings`` each carry ``source``, ``source_id``, ``filed_on`` and ``facts``. The newest deck wins a slot,
    then the newest call: a restated figure replaces the old one.
    """
    name = group_of(industry)
    if name is None:
        return None
    drivers = groups()[name]["drivers"]
    readings = sorted(readings, key=lambda r: r["filed_on"], reverse=True)
    readings.sort(key=lambda r: SOURCE_ORDER.index(r["source"]))
    held = {"two values": 0, "out of line": 0}
    series: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    plans: list[dict[str, Any]] = []
    for (key, scope, basis, planned, period), by_document in _points(readings, symbol, drivers).items():
        point = next((p for i in sorted(by_document) if (p := _one_value(by_document[i]))), None)
        if point is None:
            held["two values"] += 1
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
