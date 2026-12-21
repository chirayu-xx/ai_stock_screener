"""Which chart a figure goes on, where its company names it in words the industry's list does not hold.

`screener/industry_drivers.json` lists the names seen so far; every company finds another ("Total Restaurant
Count" for a store count). Two models are each shown the unknown names with their figures and what every chart
means, and a name is charted only where both choose the same one. They also say which names are one part of the
company ("Warora" and "Warora Power Project"). Neither touches a figure: code offers only the charts whose unit
fits, keeps the answer on the fact (``driver``, ``part``, ``named``) and asks a name once.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from itertools import combinations
from typing import Any

from screener.business_figures import agree, groups, in_unit, metric_name, part_name
from sentiment.outlook import ExtractionError, _post, request_body

NONE = "none"
#: More names than this are asked in more than one request.
NAMES_A_REQUEST = 60
EXAMPLES = 2
OUTPUT_TOKENS = 8_000
TIMEOUT_SECONDS = 400
#: A reply that leaves out more than this share of the names stopped early; its silence is no "none".
MOST_UNANSWERED = 0.1

PROMPT = """You sort the figures an Indian listed company states into charts. Return JSON only.

You are given the charts of its industry, each with its unit and what it means, and names the company uses, \
each with an example figure and the line it was printed in. For every name choose the one chart whose meaning \
it is exactly, or "none".

- The test: would an analyst put this very number on that chart as a point, for the period given? A number \
that is only related to the chart is "none".
- A total is not what was added to it, taken from it or planned for it: 606 restaurants open is a store \
count, 31 restaurants added is not.
- A level is not its growth or change, and a growth is not a level. A growth over a year is not one over a \
quarter.
- One order, deal, project, loan or plant input is not the total. A name that itself says it covers only \
some of the thing ("order book, maintenance contracts") is "none". The part given before the figure does not \
matter: a division's own headcount is a headcount.
- A revenue, profit, cost or share that no chart is about is "none". Most names are "none".
- A guidance or target for what a chart shows belongs on that chart.
- When unsure, "none": a figure left out does no harm, a wrong one misleads.

Then the parts: names of the company's businesses, plants, products and places. List together only names \
that are exactly one and the same thing written differently ("Warora" and "Warora Power Project"). A part and \
the whole, a brand and its country, two plants, or a business and its product are not the same. "company" is \
the whole company: only the company's own name goes with it. Give no group where nothing is the same."""


def version(group: str) -> str:
    """What an answer depends on: the question and what each chart means. A changed meaning is asked again."""
    asked = [[d["key"], d["label"], d["unit"], d["means"]] for d in groups()[group]["drivers"]]
    return hashlib.sha256(json.dumps([PROMPT, asked]).encode()).hexdigest()[:10]


def _key(fact: dict[str, Any]) -> tuple[str, str]:
    """A name as it is asked: "EBITDA" in rupees and "EBITDA" in % are two."""
    return metric_name(fact["metric"]), str(fact["base_unit"] or "")


def _sortable(readings: list[dict[str, Any]], group: str):
    """``(facts, known, charts)``: the figures that could be charted, the names the list holds, and for every other
    name the charts whose unit fits it."""
    drivers = groups()[group]["drivers"]
    known = {metric_name(name) for driver in drivers for name in driver["names"]}
    facts, charts = [], {}
    for number, reading in enumerate(readings):
        for fact in reading["facts"]:
            # One read with the charts at hand has its answer: the reader saw the whole slide.
            if fact["held"] not in (None, "no unit") or "chart" in fact:
                continue
            fitting = [d["key"] for d in drivers if in_unit(fact, d["unit"]) is not None]
            if fitting:
                facts.append((number, fact))
                if _key(fact)[0] not in known:
                    charts.setdefault(_key(fact), set()).update(fitting)
    return facts, known, charts


def question(readings: list[dict[str, Any]], symbol: str, group: str) -> dict[str, Any] | None:
    """What is to be asked about a company's figures, or None where every name and part is settled.

    What an earlier reading settled is not asked again: a name keeps its chart from one quarter to the next.
    """
    current = version(group)
    facts, _, charts = _sortable(readings, group)
    settled = {_key(fact) for _, fact in facts if fact.get("named") == current}
    parts: dict[str, Counter] = defaultdict(Counter)
    settled_parts = set()
    for _, fact in facts:
        part = part_name(fact["scope"], symbol)
        parts[part]["company" if not part else " ".join(str(fact["scope"]).split())] += 1
        if fact.get("named") == current:
            settled_parts.add(part)
    names = []
    for key in charts:
        if key in settled:
            continue
        stated = [fact for _, fact in facts if _key(fact) == key]
        # One example a part first: what a name means shows in where it is used.
        seen = {part_name(fact["scope"], symbol): fact for fact in reversed(stated)}
        names.append({"key": key, "charts": charts[key], "examples": list(seen.values())[::-1][:EXAMPLES]})
    if not names and (len(parts) < 2 or set(parts) <= settled_parts):
        return None
    return {"symbol": symbol, "group": group, "names": names,
            "parts": {part: min(said, key=lambda name: (-said[name], len(name), name)) for part, said in parts.items()}}


def _messages(asked: dict[str, Any], names: list[tuple[int, dict[str, Any]]], parts: list[str]) -> list[dict[str, str]]:
    offered = {chart for _, name in names for chart in name["charts"]}
    charts = [f"{d['key']} | {d['label']}, {d['unit']} | {d['means']}"
              for d in groups()[asked["group"]]["drivers"] if d["key"] in offered]
    lines = []
    for number, name in names:
        examples = "; ".join(
            f"{e['scope']}: {e['figure']} {e['unit']}, {e['period'] or 'no period'}, {e['kind']}, printed "
            f"\"{' '.join(str(e['quote']).split())[:160]}\"" for e in name["examples"])
        lines.append(f"{number}. {name['examples'][0]['metric']} | fits: {', '.join(sorted(name['charts']))} | {examples}")
    text = "\n".join([f"{asked['symbol']}", "", "Charts:", *charts, "", "Names:", *(lines or ["(none)"]), "", "Parts:",
                      *(f"P{number}. {part}" for number, part in enumerate(parts, 1))])
    return [{"role": "system", "content": PROMPT}, {"role": "user", "content": text}]


def _schema(group: str) -> dict[str, Any]:
    charts = [d["key"] for d in groups()[group]["drivers"]]
    name = {"type": "object", "additionalProperties": False, "required": ["id", "chart"],
            "properties": {"id": {"type": "integer"}, "chart": {"type": "string", "enum": [*charts, NONE]}}}
    return {"type": "object", "additionalProperties": False, "required": ["names", "same_parts"], "properties": {
        "names": {"type": "array", "items": name},
        "same_parts": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}}}}


def _answers(reply: dict[str, Any], names: list[tuple[int, dict[str, Any]]]) -> dict[tuple[str, str], str]:
    """Each name's chart, "" for none: only one that was offered to it counts, whatever the model wrote."""
    said = {str(row.get("id")): row.get("chart") for row in reply.get("names") or [] if isinstance(row, dict)}
    missing = sum(str(number) not in said for number, _ in names)
    if missing > MOST_UNANSWERED * len(names):
        raise ExtractionError(f"{missing} of {len(names)} names were not answered")
    return {name["key"]: chart if (chart := said.get(str(number))) in name["charts"] else "" for number, name in names}


def request_names(session, provider, asked: dict[str, Any]) -> tuple[dict[tuple[str, str], str], set[frozenset[str]]]:
    """One model's answer: the chart of each name, and the pairs of parts it says are one."""
    parts = list(asked["parts"])
    spelt = [asked["parts"][part] for part in parts]
    numbered = list(enumerate(asked["names"], 1))
    charts: dict[tuple[str, str], str] = {}
    pairs: set[frozenset[str]] = set()
    for start in range(0, max(1, len(numbered)), NAMES_A_REQUEST):
        names = numbered[start:start + NAMES_A_REQUEST]
        body = request_body(provider, _messages(asked, names, spelt if start == 0 else []), schema=_schema(asked["group"]),
                            name="figure_names", max_tokens=OUTPUT_TOKENS)
        reply, _ = _post(session, provider, body, TIMEOUT_SECONDS)
        charts |= _answers(reply, names)
        if start == 0:
            ids = {f"P{number}": part for number, part in enumerate(parts, 1)} | dict(zip(spelt, parts))
            for group in reply.get("same_parts") or []:
                said = {ids[str(name)] for name in group if str(name) in ids} if isinstance(group, list) else set()
                pairs |= {frozenset(pair) for pair in combinations(sorted(said), 2)}
    return charts, pairs


def _apart(readings: list[dict[str, Any]], symbol: str, group: str) -> set[frozenset[str]]:
    """The pairs of parts one document gives two values of one thing: whatever a model says, they are two."""
    said: dict[tuple, dict[str, dict[str, Any]]] = defaultdict(dict)
    for number, fact in _sortable(readings, group)[0]:
        line = (number, *_key(fact), str(fact.get("basis") or "").lower(), fact["kind"], fact["period"])
        said[line].setdefault(part_name(fact["scope"], symbol), {"low": fact["value_low"], "high": fact["value_high"]})
    return {frozenset(pair) for values in said.values() for pair in combinations(sorted(values), 2)
            if not agree(values[pair[0]], values[pair[1]])}


def _joined(asked: dict[str, Any], same: set[frozenset[str]]) -> dict[str, str | None]:
    """The name each part is shown by where it is another's, else None."""
    spelt, joined = asked["parts"], {}
    for part in spelt:
        alike = {part}
        while more := {other for pair in same if pair & alike for other in pair} - alike:
            alike |= more
        # All of them with each other, or none: a name in two groups would join what nobody called the same.
        together = all(frozenset(pair) in same for pair in combinations(alike, 2))
        name = "company" if "" in alike else min((spelt[other] for other in alike), key=lambda said: (len(said), said))
        joined[part] = name if len(alike) > 1 and together and name != spelt[part] else None
    return joined


def settle(readings: list[dict[str, Any]], symbol: str, group: str, asked: dict[str, Any] | None = None, answers=()) -> list[int]:
    """Write what every one of ``answers`` agrees on to the facts; the numbers of the readings changed.

    A name they differ on is settled as no chart: its figure stays stored. With nothing asked, a new document's
    figures take what the company's earlier ones were settled as.
    """
    current = version(group)
    facts, known, _ = _sortable(readings, group)
    settled = [fact for _, fact in facts if fact.get("named") == current]
    chosen = {_key(fact): fact.get("driver") for fact in settled}
    joined = {part_name(fact["scope"], symbol): fact.get("part") for fact in settled}
    if asked:
        first, *others = answers
        chosen |= {key: chart if chart and all(other[0].get(key) == chart for other in others) else None
                   for key, chart in first[0].items()}
        joined = _joined(asked, set.intersection(*(pairs for _, pairs in answers)) - _apart(readings, symbol, group))
    changed = set()
    for number, fact in facts:
        key = _key(fact)
        new = {"named": current, "driver": None if key[0] in known else chosen.get(key),
               "part": joined.get(part_name(fact["scope"], symbol))}
        if any(name not in fact or fact[name] != value for name, value in new.items()):
            fact.update(new)
            changed.add(number)
    return sorted(changed)
