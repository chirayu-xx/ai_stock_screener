"""How far each figure on a company's Drivers tab can be trusted, told by code for every company alike.

Of 35,349 figures shown on 30 Dec 2026, 72% stood on one reading of one document. A reading is right 94 times in 100, so
which six are wrong has to be looked for, and nobody can look at 1,437 companies. So each figure is one of three:

* **backed**: something else says the same: another document, the figures it is the sum of, or the filed results;
* **doubted**: something speaks against it, one of ``DOUBTS``;
* **alone**: neither.

A doubt is a reason to look again, not a verdict: about half are right figures that look odd (an order inflow does fall to a
fifth). So nothing here hides or changes a figure. `workers.figure_audit` ranks them for the second look
(`sentiment.figure_placement`), where two models have to agree.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from screener.business_figures import (
    agree,
    drivers_of,
    in_unit,
    is_pipeline,
    part_name,
    period_key,
    period_name,
    sums_a_period,
)
from screener.numeric import round_half_up

#: What can speak against a figure, and how much a reader is misled by it if it is wrong: the order of the second look.
DOUBTS = {
    "another size": 5,  # "132" beside 92,000: a thousand or a lakh lost
    "does not add up": 4,  # quarters of 27,330 and 29,919 in a half of 4,400
    "a plan far below today": 4,  # "32 further rakes" read as the fleet to come
    "leaps": 2,
    "told twice": 1,  # one plan, with its date and without
}
ALONE = 0.2
#: A period and the ones it is the sum of.
_PARTS = {"H1": ("Q1", "Q2"), "H2": ("Q3", "Q4")}
ADDS_UP, OFF_BY = 0.02, 0.06
LEAP = 4
FAR_BELOW = 0.6
_LOST = (1e3, 1e5, 1e6, 1e7)
_SCALED = re.compile(r"lakh|crore|\bcrs?\b|million|\bmn\b|billion|\bbn\b|thousand|\d\s?k\b|\d\s?m\b|\bgw\b|\bmt", re.IGNORECASE)


def figures(body: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every figure a company's file shows, each with its driver, part and whether it is a plan."""
    shown = [{**point, "driver": driver["key"], "label": driver["label"], "unit": driver["unit"], "scope": part["scope"], "planned": False}
             for driver in body["drivers"] for part in driver["parts"] for point in part["points"]]
    return shown + [{**plan, "planned": True} for plan in body["planned"]]


def _repeated(shown: list[dict[str, Any]], readings: list[dict[str, Any]], symbol: str) -> set[int]:
    """The figures a second document gives too."""
    stated: dict[tuple, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for reading in readings:
        for fact in reading["facts"]:
            if fact["value_low"] is not None:
                stated[part_name(fact["scope"], symbol), period_name(fact.get("period"))].append((reading["source_id"], fact))
    found = set()
    for place, one in enumerate(shown):
        documents = {document for document, fact in stated[part_name(one["scope"], symbol), one["period"]]
                     if (value := in_unit(fact, one["unit"])) and agree({"low": value[0], "high": value[1]}, one)}
        if len(documents) > 1:
            found.add(place)
    return found


def _sums(shown: list[dict[str, Any]], drivers: Mapping[str, dict[str, Any]]) -> tuple[set[int], set[int]]:
    """The figures that are, or make up, a half or a year whose parts add up to it; and those whose parts do not."""
    lines: dict[tuple[str, str], dict[str, int]] = defaultdict(dict)
    for place, one in enumerate(shown):
        if not one["planned"] and sums_a_period(drivers[one["driver"]]):
            lines[one["driver"], one["scope"]][one["period"]] = place
    right, wrong = set(), set()
    for line in lines.values():
        for period, place in line.items():
            name, _, year = period.partition(" ") if " " in period else ("", "", period)
            for parts in ([_PARTS[name]] if name in _PARTS else [("H1", "H2"), ("Q1", "Q2", "Q3", "Q4")] if not name else []):
                made_of = [line.get(f"{part} {year}") for part in parts]
                if None in made_of or not shown[place]["low"]:
                    continue
                off = abs(sum(shown[part]["low"] for part in made_of) / shown[place]["low"] - 1)
                (right if off <= ADDS_UP else wrong if off > OFF_BY else set()).update((place, *made_of))
                break
    return right, wrong - right


def _filed(shown: list[dict[str, Any]], margins: Mapping[str, tuple[float, float]]) -> set[int]:
    """The company's EBITDA margins between those of its filed results, with and without its other income."""
    return {place for place, one in enumerate(shown) if one["driver"] == "ebitda_margin" and not one["scope"] and not one["planned"]
            and one["period"] in margins and margins[one["period"]][0] - 1 <= one["low"] <= margins[one["period"]][1] + 1}


def filed_margins(filings: Iterable[Mapping[str, Any]]) -> dict[str, tuple[float, float]]:
    """"Q2 FY27" -> the lowest and highest EBITDA margin its filings give."""
    found: dict[str, list[float]] = defaultdict(list)
    for row in filings:
        lines, year, month = row.get("lines") or {}, int(row["period_end"][:4]), int(row["period_end"][5:7])
        if (quarter := {6: 1, 9: 2, 12: 3, 3: 4}.get(month)) and lines.get("revenue") and lines.get("operating_profit") is not None:
            for other in (0, lines.get("other_income") or 0):
                found[f"Q{quarter} FY{(year + (month > 3)) % 100:02d}"].append(100 * (lines["operating_profit"] - other) / lines["revenue"])
    return {period: (min(values), max(values)) for period, values in found.items()}


def _of_another_size(shown: list[dict[str, Any]]) -> set[int]:
    """A bare figure a thousand, a lakh or more below every other of its driver, and like them once that is put back."""
    by_driver: dict[str, list[int]] = defaultdict(list)
    for place, one in enumerate(shown):
        if one["unit"] not in ("%", "x", "bps", "days") and one["high"]:
            by_driver[one["driver"]].append(place)
    found = set()
    for places in by_driver.values():
        for place in places:
            one = shown[place]
            number = re.search(r"\d[\d,]*(?:\.\d+)?", str(one["figure"]))
            size = abs(one["high"])
            if size >= 1000 or _SCALED.search(str(one["figure"])) or number is None or float(number[0].replace(",", "")) != size:
                continue
            others = [abs(shown[other]["high"]) for other in places if other != place]
            like = any(sum(0.2 < other / (size * lost) < 5 for other in others) > 1 for lost in _LOST)
            if like and not any(0.05 < other / size < 20 for other in others):
                found.add(place)
    return found


def _leaps(shown: list[dict[str, Any]]) -> set[int]:
    """The later of two figures of one line and length, a year or less apart, one over ``LEAP`` times the other."""
    lines: dict[tuple, list[int]] = defaultdict(list)
    for place, one in enumerate(shown):
        if not one["planned"] and one["unit"] not in ("%", "x", "bps"):
            lines[one["driver"], one["scope"], one["period"][0]].append(place)
    found = set()
    for places in lines.values():
        places.sort(key=lambda place: period_key(shown[place]["period"]))
        for before, after in zip(places, places[1:]):
            low, high = sorted((shown[before]["low"], shown[after]["low"]))
            if low > 0 and high > LEAP * low and int(shown[after]["period"][-2:]) - int(shown[before]["period"][-2:]) <= 1:
                found.add(after)
    return found


def _plans(shown: list[dict[str, Any]], drivers: Mapping[str, dict[str, Any]], symbol: str) -> tuple[set[int], set[int]]:
    """Plans far below what the company has today, most often what is to be added read as what it will have; and plans told twice."""
    today: dict[tuple[str, str], dict[str, Any]] = {}
    for one in shown:
        if not one["planned"] and drivers[one["driver"]].get("level"):
            line = one["driver"], part_name(one["scope"], symbol)
            if line not in today or period_key(one["period"]) > period_key(today[line]["period"]):
                today[line] = one
    below, twice, seen = set(), set(), defaultdict(list)
    for place, one in enumerate(shown):
        if not one["planned"]:
            continue
        line, driver = (one["driver"], part_name(one["scope"], symbol)), drivers[one["driver"]]
        now = today.get(line)
        if now and driver.get("better") == "up" and not is_pipeline(driver) and one["unit"] not in ("%", "x", "bps", "days") and one["high"] < FAR_BELOW * now["low"]:
            below.add(place)
        if any(agree(one, other) and None in (one["period"], other["period"]) for other in seen[line]):
            twice.add(place)
        seen[line].append(one)
    return below, twice


def checked(symbol: str, body: Mapping[str, Any], readings: list[dict[str, Any]], filings: Iterable[Mapping[str, Any]] = ()) -> list[dict[str, Any]]:
    """Every figure of a company's file with what is known for it, ``backed`` by, and against it, its ``doubts``."""
    shown, drivers = figures(body), {driver["key"]: driver for driver in drivers_of(body["group"])}
    adds_up, does_not = _sums(shown, drivers)
    below, twice = _plans(shown, drivers, symbol)
    backed = {"another document": _repeated(shown, readings, symbol), "adds up": adds_up, "as filed": _filed(shown, filed_margins(filings))}
    doubted = {"another size": _of_another_size(shown), "does not add up": does_not, "a plan far below today": below,
               "leaps": _leaps(shown), "told twice": twice}
    return [{**one, "backed": [why for why, places in backed.items() if place in places],
             "doubts": [why for why, places in doubted.items() if place in places]} for place, one in enumerate(shown)]


def state(one: Mapping[str, Any]) -> str:
    """A doubt stands though something backs the figure: two documents can repeat one mistake."""
    return "doubted" if one["doubts"] else "backed" if one["backed"] else "alone"


def harm(one: Mapping[str, Any], latest: tuple[int, int]) -> float:
    """How much it matters that a figure is wrong: the doubt's weight, doubled for the whole company, and again for a plan or
    the latest quarters, which are what a reader sees first. ``latest`` is the newest period shown (``period_key``)."""
    if state(one) == "backed":
        return 0.0
    weight = max((DOUBTS[why] for why in one["doubts"]), default=ALONE)
    recent = one["planned"] or period_key(one["period"])[0] >= latest[0]
    return weight * (1 if one["scope"] else 2) * (2 if recent else 1)


def summary(symbol: str, seen: list[dict[str, Any]]) -> dict[str, Any]:
    """One company's row of the audit: its counts, how much looking again would matter, and its doubted figures, worst first."""
    latest = max((period_key(one["period"]) for one in seen if not one["planned"]), default=(0, 0))
    states = [state(one) for one in seen]
    doubts = sorted((one for one in seen if one["doubts"]), key=lambda one: -harm(one, latest))
    return {"symbol": symbol, "figures": len(seen), **{name: states.count(name) for name in ("backed", "alone", "doubted")},
            "harm": round_half_up(sum(harm(one, latest) for one in seen), 1),
            "doubts": [{field: one[field] for field in ("driver", "scope", "period", "figure", "planned")} | {"why": one["doubts"]} for one in doubts]}
