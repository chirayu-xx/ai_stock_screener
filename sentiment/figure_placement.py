"""Whose number is it: each figure read in a call or deck, put on the company's own line by a model that knows the company.

`sentiment.company_facts` finds the figures, and meets each as a stranger: it read Lloyds' "next year, around 9.5
million tons", said of pellets, as iron ore (Q2 FY27). Here a second reading is given the company's memory, which is
its published file (`screener.business_figures.fold`: every product with the figures settled so far) and its open
promises, with the whole call or the slide, and picks the line each figure belongs to.

The model points and answers from closed lists; it never supplies a number and never sees what was decided before. Code
compares (`objections`): a figure whose passage agrees is kept, one another model also objects to is held, one both put on
another line is moved there. The answer stays on the fact (``placed``), so a figure is asked about once.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from screener.business_figures import (
    MAX_QUOTE,
    by_name,
    charts_of,
    in_unit,
    is_pipeline,
    part_name,
    part_of,
    period_name,
    same_end,
    sums_a_period,
)
from sentiment.outlook import ExtractionError, _post, request_body

#: Lines shown to the model, those of the asked figures' own measures first, and figures shown of each.
MOST_LINES = 40
MOST_FIGURES = 6
MOST_PROMISES = 30
FIGURES_A_REQUEST = 6
#: Of a call, what stands around the figures: a question and its answer before them, and how the answer goes on. The whole
#: call with every request was 14,000 tokens of 16,000, and the free pools refused it (30 Dec 2026).
BEFORE, AFTER = 5_000, 2_500
#: Figures further apart than this are asked about in requests of their own.
APART = 6_000
OUTPUT_TOKENS = 12_000
TIMEOUT_SECONDS = 240
#: A share stated two points apart is one share, rounded; "high 40s" read as 40 is not.
SHARE_POINTS = 2.5
MOST_UNANSWERED = 0.1
NO_LINE = "none"
_MONTHS = {"month": 1, "quarter": 3, "half year": 6, "year": 12}
_LENGTH = {"Q": 3, "H": 6, "9": 9, "F": 12}

PROMPT = """You place figures from an Indian listed company's document into the company's own records. Return JSON only.

You get the company's lines (each a measure of the whole company or of one part, with figures known from elsewhere), its \
open promises, the document with numbered sentences, and the figures to place. Take the figures one at a time. Work each \
out from the document, and use the known figures as a sense check: a figure usually continues the line whose size it fits.

- line: the id of the line it belongs to, or "none". Both halves must be right: whose figure it is, and what it counts. \
When its sentence names no product, look at the question or the sentences before it. One product can go by two names. The \
sales an order book will bring are not an order book, and a line's level is not how fast it grows.
- sentence: the number of the sentence that shows whose figure it is.
- is: "total" (the line's whole level or amount), "added" (comes on top of what is there), "change" (points or percent \
more or less than before), "pace" (a yearly rate reached or to be reached at some moment, as an exit or run rate is, and \
not what the whole period adds up to).
- spans: "month", "quarter", "half year", "year", or "point" for a level, a rate or a margin. A sum told for each quarter \
is "quarter".
- period: "Q3 FY27", "H2 FY27", "FY28", or "not said". FY27 is April 2026 to March 2027.
- state: "aim" (planned, targeted, signed or being built, not reached), "reached" (already so when the document was \
filed), "replaced" (the document gives a newer figure in its place), "over" (a target whose period had ended), "supposed" (what \
would have been, or would be if something else held).
- low, high: the figure in plain numbers as printed, without its unit; the same twice when it is one number or an open \
end ("less than 10%" is 10 and 10). "High 40s" is 47 to 49."""

SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["figures"], "properties": {"figures": {
        "type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["id", "line", "sentence", "is", "spans", "period", "state", "low", "high"], "properties": {
                "id": {"type": "integer"},
                "line": {"type": "string"},
                "sentence": {"type": "integer"},
                "is": {"type": "string", "enum": ["total", "added", "change", "pace"]},
                "spans": {"type": "string", "enum": [*_MONTHS, "point"]},
                "period": {"type": "string"},
                "state": {"type": "string", "enum": ["aim", "reached", "replaced", "over", "supposed"]},
                "low": {"type": "number"},
                "high": {"type": "number"}}}}}}

VERSION = hashlib.sha256(json.dumps([PROMPT, SCHEMA]).encode()).hexdigest()[:10]


@dataclass
class Line:
    """One measure of the company or of a part of it: the unit of its memory."""

    driver: dict[str, Any]
    part: str
    name: str
    figures: dict[str, tuple[float, float]] = field(default_factory=dict)

    @property
    def key(self) -> tuple[str, str]:
        return self.driver["key"], self.part


def _source(figure: Any, quote: Any) -> tuple[str, str]:
    return str(figure), " ".join(str(quote).split())[:MAX_QUOTE]


def placeable(reading: Mapping[str, Any], symbol: str, drivers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A document's figures to place: every plan, and what a call says of today. A deck's own figures were checked by
    where they stand on the slide (`sentiment.slide_panels`): none of 20 drawn at random was wrong, of 20 plans 2 were."""
    named, by_key = by_name(drivers), {driver["key"]: driver for driver in drivers}
    return [fact for fact in reading["facts"]
            if fact["held"] in (None, "no unit") and (fact["kind"] != "actual" or reading["source"] == "transcript")
            and (driver := charts_of(fact, named, by_key)[1]) is not None and in_unit(fact, driver["unit"]) is not None]


def waiting(fact: Mapping[str, Any]) -> bool:
    """Whether a figure has still to be asked about, of a first model or of a second."""
    placed = fact.get("placed") or {}
    return placed.get("version") != VERSION or placed["does"] == "asked"


def _answered_by(fact: Mapping[str, Any]) -> list[str]:
    placed = fact.get("placed") or {}
    return placed["by"] if placed.get("version") == VERSION else []


def memory(body: Mapping[str, Any] | None, facts: Iterable[Mapping[str, Any]], symbol: str,
           drivers: list[dict[str, Any]]) -> list[Line]:
    """The company's lines: its published file's, and those only the asked figures would make.

    What ``facts``, the figures asked about, say themselves is left out: a wrong one must not vouch for itself.
    """
    facts = list(facts)
    named, by_key = by_name(drivers), {driver["key"]: driver for driver in drivers}
    own = {_source(fact["figure"], fact["quote"]) for fact in facts}
    lines: dict[tuple[str, str], Line] = {}

    def line(driver: dict[str, Any], name: str) -> Line:
        return lines.setdefault((driver["key"], part_name(name, symbol)), Line(driver, part_name(name, symbol), name))

    for driver in (body or {}).get("drivers", ()):
        for part in driver["parts"]:
            for point in part["points"]:
                kept = line(by_key[driver["key"]], part["scope"])
                if _source(point["figure"], point["quote"]) not in own:
                    kept.figures[point["period"]] = (point["low"], point["high"])
    for plan in (body or {}).get("planned", ()):
        kept = line(by_key[plan["driver"]], plan["scope"])
        if _source(plan["figure"], plan["quote"]) not in own:
            kept.figures[f"{plan['period'] or 'no date'} plan"] = (plan["low"], plan["high"])
    for fact in facts:
        if (driver := charts_of(fact, named, by_key)[1]) is not None:
            line(driver, part_of(fact, symbol, driver)[1])
    return list(lines.values())


def _number(value: float, unit: str) -> str:
    """As companies say it: rupees in crore, everything else in millions."""
    size, word = (1e7, " crore") if unit.startswith("INR") else (1e6, " million")
    return f"{value / size:,.10g}{word}" if abs(value) >= size else f"{value:,.10g}"


def _said(low: float, high: float, unit: str) -> str:
    return _number(low, unit) if low == high else f"{_number(low, unit)} to {_number(high, unit)}"


def shown_lines(lines: list[Line], asked: Iterable[tuple[str, str]]) -> list[Line]:
    """The lines that fit a request: the asked figures' own, then those of the same measures, then the fullest."""
    asked = set(asked)
    measures = {driver for driver, _ in asked}
    ranked = sorted(lines, key=lambda one: (one.key not in asked, one.driver["key"] not in measures, -len(one.figures), one.name))
    return sorted(ranked[:MOST_LINES], key=lambda one: (one.driver["label"], one.name))


def _line_text(number: int, line: Line) -> str:
    figures = list(line.figures.items())[-MOST_FIGURES:]
    known = "; ".join(f"{period}: {_said(*value, line.driver['unit'])}" for period, value in figures) or "no figures yet"
    return f"L{number}. {line.driver['label']} | {line.name or 'whole company'} | {line.driver['unit']} | {known}"


def _rows(text: str, page: int | None) -> list[str]:
    """One slide's rows, laid out as they stand."""
    slides = text.split("\f")
    slide = slides[page - 1] if page and page <= len(slides) else ""
    return [re.sub(r" {4,}", "    ", row.rstrip()) for row in slide.splitlines() if row.strip()]


def passages(facts: list[dict[str, Any]], text: str, source: str) -> list[tuple[list[dict[str, Any]], list[str]]]:
    """A document's figures in groups a request can hold, each with what the model reads of it, in numbered pieces: one
    slide's rows, or a call's sentences around the figures."""
    if source == "presentation":
        pages: dict[Any, list[dict[str, Any]]] = {}
        for fact in facts:
            pages.setdefault(fact.get("page"), []).append(fact)
        return [(some[start:start + FIGURES_A_REQUEST], rows) for page, some in pages.items() if (rows := _rows(text, page))
                for start in range(0, len(some), FIGURES_A_REQUEST)]
    call = " ".join(text.split())
    stands = sorted(((at, fact) for fact in facts if (at := call.find(" ".join(str(fact["quote"]).split())[:60])) >= 0), key=lambda one: one[0])
    groups: list[list[tuple[int, dict[str, Any]]]] = []
    for at, fact in stands:
        if groups and len(groups[-1]) < FIGURES_A_REQUEST and at - groups[-1][0][0] <= APART:
            groups[-1].append((at, fact))
        else:
            groups.append([(at, fact)])
    return [([fact for _, fact in some], re.split(r"(?<=[.?!])\s+(?=[A-Z\"“])", call[max(0, some[0][0] - BEFORE):some[-1][0] + AFTER]))
            for some in groups]


@dataclass
class Question:
    """One request: some figures of one document, with the lines they may belong to."""

    symbol: str
    filed_on: str
    facts: list[dict[str, Any]]
    lines: list[Line]
    promises: list[dict[str, Any]]
    text: list[str]

    def messages(self) -> list[dict[str, str]]:
        promises = [f"- {p.get('title')} (due {p.get('due') or 'not said'}, {p.get('status')})" for p in self.promises[-MOST_PROMISES:]]
        figures = [f"{number}. {fact['figure']} | printed in: \"{fact['quote']}\"" for number, fact in enumerate(self.facts, 1)]
        said = "\n".join([
            f"Company {self.symbol}. Document filed {self.filed_on}.", "", "Lines:",
            *(_line_text(number, line) for number, line in enumerate(self.lines, 1)), "", "Open promises:",
            *(promises or ["(none)"]), "", "Document:", *(f"[{number}] {piece}" for number, piece in enumerate(self.text, 1)),
            "", "Figures to place:", *figures])
        return [{"role": "system", "content": PROMPT}, {"role": "user", "content": said}]

    def line(self, said: Any) -> Line | None:
        match = re.fullmatch(r"L?(\d+)", str(said or "").strip())
        number = int(match[1]) if match else 0
        return self.lines[number - 1] if 0 < number <= len(self.lines) else None


def questions(reading: Mapping[str, Any], text: str, body: Mapping[str, Any] | None, symbol: str,
              drivers: list[dict[str, Any]], promises: Iterable[dict[str, Any]] = ()) -> list[Question]:
    """What is still to be asked about a document's figures."""
    facts = [fact for fact in placeable(reading, symbol, drivers) if waiting(fact)]
    lines = memory(body, facts, symbol, drivers)
    # Figures one model has answered about are asked apart from another's: together neither could give the second opinion.
    answered: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for fact in facts:
        answered.setdefault(tuple(_answered_by(fact)), []).append(fact)
    return [one for group in answered.values() for one in about(group, reading, text, lines, symbol, drivers, promises)]


def about(facts: list[dict[str, Any]], reading: Mapping[str, Any], text: str, lines: list[Line], symbol: str,
          drivers: list[dict[str, Any]], promises: Iterable[dict[str, Any]] = ()) -> list[Question]:
    """The requests that ask about these figures of a document, each with the passage it stands in and the lines that fit."""
    named, by_key = by_name(drivers), {driver["key"]: driver for driver in drivers}
    asked = []
    for some, pieces in passages(facts, text, reading["source"]):
        keys = {(driver["key"], part_of(fact, symbol, driver)[0]) for fact in some
                if (driver := charts_of(fact, named, by_key)[1])}
        asked.append(Question(symbol, str(reading["filed_on"])[:10], some, shown_lines(lines, keys), list(promises), pieces))
    return asked


def heard(asked: Question) -> set[str]:
    """The models that have already answered about a question's figures: a second opinion is another's."""
    return {model for fact in asked.facts for model in _answered_by(fact)}


def request_placements(session, provider, asked: Question) -> tuple[dict[int, dict[str, Any]], dict[str, Any]]:
    """``(answers by the figure's place in the question, usage)``."""
    body = request_body(provider, asked.messages(), schema=SCHEMA, name="figure_placement", max_tokens=OUTPUT_TOKENS, thinking=True)
    reply, usage = _post(session, provider, body, TIMEOUT_SECONDS, retries=0)  # another model is asked sooner than this one again
    said = {int(row["id"]) - 1: row for row in reply.get("figures") or [] if isinstance(row, dict) and str(row.get("id", "")).isdigit()}
    missing = sum(number not in said for number in range(len(asked.facts)))
    if missing > MOST_UNANSWERED * len(asked.facts):
        raise ExtractionError(f"{missing} of {len(asked.facts)} figures were not answered", float((usage or {}).get("cost") or 0.0))
    return said, usage


def objections(fact: Mapping[str, Any], answer: Mapping[str, Any], driver: dict[str, Any]) -> list[str]:
    """What the passage says against the figure as it was read, its line aside. Two spans that end the same day are one for
    a level or a share, and a figure "added" is what a pipeline counts."""
    against = []
    period, said = period_name(fact.get("period")), period_name(answer.get("period"))
    a_sum = sums_a_period(driver)
    if answer.get("is") in ("added", "change") and not is_pipeline(driver):
        against.append(str(answer["is"]))
    if a_sum and answer.get("is") == "pace":
        against.append("a pace")
    if a_sum and period and _MONTHS.get(str(answer.get("spans")), 99) < _LENGTH[period[0]]:
        against.append(f"a {answer['spans']}'s")
    # Last year's figure beside this one's is over, reached and replaced, and as right as ever: an actual is past.
    if answer.get("state") == "supposed" or (fact["kind"] != "actual" and answer.get("state") in ("replaced", "over")):
        against.append(str(answer["state"]))
    if answer.get("state") == "reached" and fact["kind"] != "actual" and not is_pipeline(driver):
        against.append("reached")
    if said and period and said != period and (a_sum or not same_end(said, period)):
        against.append(f"of {said}")
    if driver["unit"] == "%" and isinstance(answer.get("low"), (int, float)) and abs(answer["low"] - fact["value_low"]) > SHARE_POINTS:
        against.append(f"{answer['low']:g}%")
    return against


def _elsewhere(fact: Mapping[str, Any], line: Line | None, driver: dict[str, Any], part: str) -> bool:
    """Whether a figure was put on another line: of another part or measure, or of none the company has."""
    if line is None or line.driver["key"] != driver["key"]:
        return True
    words, ours = set(line.part.split()), set(part.split())
    return words != ours and not words & ours


def settle(fact: dict[str, Any], answer: Mapping[str, Any], asked: Question, model: str, drivers: list[dict[str, Any]]) -> None:
    """Write what an answer decides to the figure's ``placed``: at once where the passage agrees with how it was read, or
    puts it on a line that has that very value for that period; else once a second model says the same."""
    driver = charts_of(fact, by_name(drivers), {d["key"]: d for d in drivers})[1]
    part, _ = part_of(fact, asked.symbol, driver)
    line = asked.line(answer.get("line"))
    against, moved = objections(fact, answer, driver), _elsewhere(fact, line, driver, part)
    before = fact.get("placed") if (fact.get("placed") or {}).get("version") == VERSION else None
    placed: dict[str, Any] = {"version": VERSION, "by": [*(before or {}).get("by", ()), model]}
    to = {"driver": line.driver["key"], "part": line.name} if moved and line and in_unit(fact, line.driver["unit"]) else {}
    if to:
        value, when = in_unit(fact, line.driver["unit"]), period_name(fact.get("period"))
        a_repeat = value in [known for period, known in line.figures.items() if (when or "no date") in period]
    first = (before or {}).get("said")
    if not against and not moved:
        placed["does"] = "kept"
    elif not against and to and (a_repeat or (first or {}).get("to") == to):
        placed |= {"does": "moved", **to}
    elif before is None:
        placed |= {"does": "asked", "said": {"against": against, "elsewhere": moved, "to": to}}
    elif against and first["against"]:
        if against == first["against"] == ["reached"]:
            placed |= {"does": "kept", "kind": "actual"}  # so already: shown as what it is, where its period is over
        else:
            placed |= {"does": "held", "why": sorted({*against, *first["against"]})}
    elif moved and first["elsewhere"] and not to and not first["to"]:
        placed |= {"does": "held", "why": ["no line of the company's"]}
    else:
        placed["does"] = "kept"  # the two differ: nothing says it was read wrong
    fact["placed"] = placed
