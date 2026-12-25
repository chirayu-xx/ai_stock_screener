"""A company's yearly research spend, read from its annual report's text (no model).

The board's report must state it (Rule 8(3), Companies (Accounts) Rules, 2014), under technology
absorption. Companies word it a few dozen ways, so ``read`` finds each place research money is named,
takes the figure there with its unit, and prefers the legal section. A figure from anywhere else counts
only when a second place in the report agrees with it. The legal section is the parent company's, so where the
report confirms a larger one for the group, that is taken: the profit it is added back to is the group's.

Amounts are Rs crore. ``running`` was charged to profit; ``capital`` (labs, machines) was not, so only
``running`` may be added back to a profit.
"""

from __future__ import annotations

import re
from typing import Any

from screener.numeric import round_half_up

RESEARCH = r"(?:research\s*(?:and|&|/)?\s*(?:product\s*)?development|\br\s?[&n]\s?d\b)"
MENTIONS = re.compile(r"research|\br\s?&\s?d\b|technology\s+absorption", re.I)
_ANCHOR = re.compile(
    rf"(?:expenditures?|expenses?|amounts?|costs?|spend(?:ing)?|spent|incurred|investments?)(?:[^.;:]|\.(?=\d)){{0,50}}?{RESEARCH}"
    rf"(?:\s*\(\s*r\s?&\s?d\s*\))?(?:\s+(?:expenditure|expenses|activities))?"
    rf"|{RESEARCH}\s*(?:\(\s*r\s?&\s?d\s*\)\s*)?(?:expenditure|expenses?|costs?|spend|investments?)"
    rf"|research\s+expenditure|{RESEARCH}(?=\s+\d[\d,]*\.\d+\s+[\d-])", re.I)
_LEGAL = re.compile(r"technology\s+absorption|foreign\s+exchange\s+earning|conservation\s+of\s+energy", re.I)
_STOP = re.compile(r"foreign\s+exchange|repatriation|fob value|technology\s+absorption,\s*adap|form\s+no|for and on behalf|corporate social|conservation of energy", re.I)
# The sustainability section's "percentage of R&D and capex with a green purpose" is another thing.
_GREEN = re.compile(r"percentage of r\s?&\s?d and cap|environmental and social|social impacts?", re.I)
# What a share issue's money is meant for, not what the year spent.
_PROCEEDS = re.compile(r"general corporate purposes|(?:net|issue|ipo) proceeds|objects of the (?:issue|offer)|(?:pre)?payment of loan", re.I)
_NOT_SPEND = re.compile(r"intangible|credit (?:receivable|available)|rating|does not include|in addition to", re.I)
_NUM = r"(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_MONEY = r"(?:₹|`|\brs\.?|\binr\b)\s*\.?\s*"
_UNITS = r"(minr|crores?|crs?|lakhs?|lacs?|millions?|mn|mio|thousands?|billions?|bn)"
# Fonts that draw the rupee sign on a letter: "H4,002 million".
_RUPEE_GLYPH = re.compile(rf"(?<![\w.])[A-Z](?=\d[\d,.]*\s*(?i:{_UNITS})\b)")
_UNIT = re.compile(rf"\b{_UNITS}\b", re.I)
_CRORE = {"minr": .1, "crore": 1, "cr": 1, "lakh": .01, "lac": .01, "million": .1, "mn": .1, "mio": .1,
          "thousand": 1e-4, "billion": 100, "bn": 100}
_RUPEES = 1e-7
_NIL = re.compile(
    r"^\W*(?:\(?[ivxa-d\d]{1,3}[).])?\W*(?:the company has (?:not|made no)|during the year[^.]{0,60}(?:not|no )|"
    r"(?:rs\.?|₹|`)?\s*(?:if any\W*)?(?:nil|none|zero|no expenditure|not any|0\.00|no such|no amount|no significant|no material|"
    r"no specific|not incurred|-{1,3}\s*(?:$|\(?[a-e]\)|foreign)))", re.I)
_NONE_SAID = re.compile(
    rf"(?:not (?:incurred|spent|made|carried)[^.]{{0,60}}{RESEARCH})|"
    r"(?:no (?:material )?(?:expenditure|expenses?|amount|r\s?&\s?d|research)[^.]{0,70}(?:incurred|spent|made|carried))", re.I)
_NOT_APPLICABLE = re.compile(r"^\W*(?:not applicable|n\.?\s?a\.?\b|not relevant)", re.I)
_INSIDE = re.compile(
    r"not (?:been )?(?:separately|segregat|identif|quantif|allocat|ascertain|accounted)|separate(?:ly)? (?:quantif|identif|account)|"
    r"no separate|part of (?:the )?(?:routine|normal|regular|manufacturing|operat)|natural heads|"
    r"respective (?:heads|natural|functional)|embedded|cannot be (?:ascertain|quantif)|pooled centrally|at the group level", re.I)
_OTHER_PERIOD = re.compile(r"till date|to date|so far|cumulative|(?:last|past) \w+ years|fy\s?\d\d\s?\+|guided|guidance|quarters", re.I)
MAX_SHARE_OF_SALES = 60
GROUP_MAX_SHARE = 30
_AGREE = .02
#: A sum this large is written out in rupees, whatever unit the page names elsewhere.
WRITTEN_OUT = 1e6


def _value(text: str) -> float:
    return float(text.replace(",", ""))


def _crore(text: str) -> float | None:
    """What one of the first unit named in ``text`` is in crore."""
    found = _UNIT.search(text)
    return _CRORE.get(found[1].lower().rstrip("s")) if found else None


def _page_unit(text: str) -> float | None:
    """The one unit a page's tables are stated in, e.g. "(₹ in lakhs)"; None where it names two."""
    named = re.findall(rf"(?:₹|`|rs\.?|inr|rupees|amounts?|figures?|all)\s*(?:are\s*)?in\s+(?:₹|`|rs\.?|inr|indian rupees)?\s*{_UNITS}\b", text, re.I)
    units = {_crore(name) for name in named}
    return units.pop() if len(units) == 1 else None


def _after(label: str, text: str, column: int = 0) -> float | None:
    """The figure in a row after its label, past list marks, units and years; a dash or "nil" is nought."""
    found = re.search(label, text, re.I)
    if not found:
        return None
    tail = text[found.end(): found.end() + 100]
    tail = re.sub(rf"\(?\b(?:in|rs\.?|inr|₹|`|{_UNITS[1:-1]})\b\.?\)?|[₹`:|]", " ", tail, flags=re.I)
    tail = re.sub(r"\([^()]{0,40}\bnotes?\s+(?:no\.?\s*)?\d+[^()]{0,10}\)", " ", tail, flags=re.I)
    tail = re.sub(r"\b(?:fy\s?)?20\d\d\s?[-–]\s?(?:20)?\d\d\b|\b(?:31(?:st)?\s+)?march,?\s+(?:31,?\s+)?20\d\d|\bfy\s?'?\d{2,4}\b", " ", tail, flags=re.I)
    tail = re.sub(r"-{2,}\s*(?=\d)", " ", tail)
    figure = rf"(?<![\d.,]){_NUM}(?![\d.,]*\s*%)|(?<=\s)(-{{1,3}}|–|nil|—)(?=[\s),.;]|$)"
    first = re.match(rf"\D{{0,60}}?(?:{figure})", tail, re.I)
    if not first:
        return None
    if column:
        row = re.match(rf"\D{{0,60}}?((?:(?:{_NUM}|-|nil)\s+){{{column}}}){_NUM}", tail, re.I)
        if row:
            return _value(row[row.lastindex])
    return _value(first[1]) if first[1] else 0.0


def _amount(running, capital, total, unit, percent, said) -> dict[str, Any]:
    return {"kind": "amount", "running": running, "capital": capital, "total": total, "unit": unit, "percent": percent, "said": said[:300]}


def _percent(text: str) -> float | None:
    for pattern in (rf"{_NUM}\s*%\s*(?:of|to)\s[^.\d]{{0,30}}(?:turnover|revenue|sales|income)",
                    rf"(?:percent(?:age)?|%)\s*(?:of|to|on)\s[^%\d]{{0,70}}{_NUM}\s*%?"):
        if found := re.search(pattern, text, re.I):
            return _value(found[1])
    return None


def _capital_within(rest: str, total: float) -> float | None:
    """The capital part a sentence gives after its total: "(including Rs 4,687 crore on capital)"."""
    part = re.search(
        rf"includ[^.\d]{{0,30}}(?:{_MONEY})?{_NUM}\s*{_UNITS}[^.\d]{{0,30}}capital"
        rf"|cap(?:ital expenditure|ex)\b[^.\d]{{0,20}}{_MONEY}{_NUM}"
        rf"|{_MONEY}{_NUM}\s*{_UNITS}\s*(?:of|as|towards|for)\s*capital", rest, re.I)
    capital = _value(part[1] or part[3] or part[4]) if part else None
    return capital if capital is not None and capital <= total else None


def _at(text: str, anchor: re.Match) -> dict[str, Any] | None:
    """What one mention of research money says: an amount, or why there is none."""
    before = re.search(rf"{_MONEY}{_NUM}\s*{_UNITS}\s*(?:of|in|on|towards)?\s*$", text[max(0, anchor.start() - 40): anchor.start()], re.I)
    # "Rs 24,058 mn spend on R&D"; a sum after it as well leaves it unclear which is meant.
    if before and not re.match(rf"\W{{0,6}}{_MONEY}{_NUM}", text[anchor.end():]):
        total = _value(before[1])
        return _amount(total, None, total, _crore(before[2]), _percent(text[anchor.end(): anchor.end() + 90]), before[0] + anchor[0])
    if spent := re.search(rf"{_MONEY}{_NUM}\s*{_UNITS}\b", anchor[0], re.I):  # "spent Rs 37 crore for research"
        total, rest = _value(spent[1]), text[anchor.end(): anchor.end() + 160]
        capital = _capital_within(rest, total)
        return _amount(total - (capital or 0), capital, total, _crore(spent[2]), None, anchor[0] + rest)
    near = text[anchor.end(): anchor.end() + 520]
    stop = _STOP.search(near, 1)
    # A heading left empty, with the next one straight after it: that one's sum is not research.
    empty = re.match(r"\W*(?:[a-z]\W+)?foreign\s+exchange", near, re.I)
    near = "" if empty else near[: stop.start()] if stop and stop.start() > 3 else near
    head, zone = text[max(0, anchor.start() - 90): anchor.end()], near[:360]
    said = f"{head[-60:]}{zone}"
    unit = _crore(near[:140]) or _crore(head[-60:]) or _crore(zone) or _page_unit(text)
    percent = _percent(zone)

    # A sum right after the heading beats rows further on: "Rs 5,691 crore (including Rs 4,687 crore on capital)".
    direct = re.match(rf"(?:[^\d₹`]|\b20\d\d(?:-\d\d)?){{0,70}}?{_MONEY}{_NUM}\s*{_UNITS}\b", near, re.I)
    if direct and not re.search(r"capital|recurring|revenue", near[: direct.start(1)], re.I):
        total = _value(direct[1])
        capital = _capital_within(near[direct.end(): direct.end() + 160], total)
        return _amount(total - (capital or 0), capital, total, _crore(direct[2]), percent, said)
    # A row of a statement of accounts: "Research and development expenses 19 2,797.24 3,043.16".
    row = re.match(rf"\W{{0,6}}(?:\d{{1,2}}\s+)?{_NUM}\s+(?:{_NUM}|-)(?=\s)", near)
    if row and ("." in row[1] or ("," in row[1] and row[2] and "," in row[2] and _page_unit(text))):
        return _amount(_value(row[1]), None, _value(row[1]), unit, None, said)

    if both := re.search(rf"standalone[^\d]{{0,30}}{_NUM}\s*consolidated[^\d]{{0,30}}{_NUM}", zone[:160], re.I):
        total = _value(both[2])
        return _amount(total, None, total, unit, percent, said)
    column = 2 if re.search(r"standalone.{0,40}consolidated", zone[:120], re.I) else 0
    capital = _after(r"\bcapital\b(?:\s*(?:expenditure|exp\.?|expenses|cost))?", zone, column)
    running = _after(r"\b(?:recurring|revenue|charged to (?:the )?(?:statement of )?profit (?:and|&) loss)\b(?:\s*(?:expenditure|exp\.?|expenses|nature))*", zone, column)
    total = _after(r"\btotal\b(?!\s*(?:turnover|revenue|income|r\s?&\s?d expenditure as|research and development expenditure as))(?:\s*(?:expenditure|r\s?&\s?d|on))*", zone, column)
    if re.search(r"includ\w*\s+(?:\w+\s+)?capital", zone[:140], re.I):  # one sum for both
        capital, running, total = None, None, total or capital
    if capital or running or total:
        parts = (capital or 0) + (running or 0)
        if capital and running and total and total > 2 * parts:  # the total of something else, as sales
            total = parts
        total = parts if total is None or total < parts * (1 - _AGREE) else total  # a smaller "total" is another column's
        if running is None or running + (capital or 0) < total * (1 - _AGREE):  # a third row, or none, for the rest
            running = max(0.0, total - (capital or 0))
        return _amount(running, capital, total, unit, percent, said)
    if (capital, running) == (0, 0) or total == 0:
        return {"kind": "nil", "said": said[:300]}

    if sentence := re.search(rf"{_MONEY}{_NUM}\s*/?-?\s*\(?\s*([a-z]+)?|{_NUM}\s*{_UNITS}\b", zone[:200], re.I):
        value = _value(sentence[1] or sentence[3])
        if _OTHER_PERIOD.search(zone[:160]):
            return {"kind": "to date", "said": said[:300]}
        scale = _crore(f"{sentence[2] or sentence[4] or ''} ") or unit
        if value >= 1e6 or (scale is None and value >= 1000):
            scale = _RUPEES  # written out in rupees
        return _amount(value, None, value, scale, percent, said)
    if _INSIDE.search(head + near[:360]):
        return {"kind": "inside", "said": said[:300]}
    if _NONE_SAID.search(head + near[:120]) or _NIL.search(near[:220]):
        return {"kind": "nil", "said": said[:300]}
    if _NOT_APPLICABLE.search(near[:220]):
        return {"kind": "not applicable", "said": said[:300]}
    loose = re.match(rf"\W*[^\d%]{{0,60}}?(?<![\d.,]){_NUM}(?![\d.,]*\s*%)(?!\.?\s+[A-Z])", near[:220])
    if loose and unit and _value(loose[1]) not in (2024, 2025, 2026, 2027, 31):
        return _amount(_value(loose[1]), None, _value(loose[1]), unit, percent, said) | {"loose": True}
    return {"kind": "no amount", "said": said[:300]}


def read(pages: list[tuple[int, str]], sales: float | None = None) -> dict[str, Any]:
    """``{"state": ...}`` and, for "amount", running, capital and total in Rs crore.

    ``pages`` is ``(page number, text)``; ``sales`` (Rs crore) only checks. States: amount, nil, inside
    (it says the cost sits in other expenses), to date, not applicable, no amount, unclear, nothing found.
    """
    found = []
    for page, raw in pages:
        text = _RUPEE_GLYPH.sub("₹", re.sub(r"\s+", " ", raw))
        legal = bool(_LEGAL.search(text))
        for anchor in _ANCHOR.finditer(text):
            around = text[max(0, anchor.start() - 160): anchor.end() + 200]
            if _GREEN.search(around) or _PROCEEDS.search(text[max(0, anchor.start() - 300): anchor.end() + 300]) or (not legal and _NOT_SPEND.search(text[max(0, anchor.start() - 60): anchor.end() + 30])):
                continue
            if not legal and re.match(r",(?!\s*(?:amount|of|at|which)\w*)", text[anchor.end():]):
                continue  # one name in a list of expenses whose sum follows
            if hit := _at(text, anchor):
                found.append(hit | {"page": page, "legal": legal})

    money = []
    for hit in found:
        if hit["kind"] == "amount" and hit["unit"] and hit["total"]:
            hit |= {"unit": _RUPEES} if hit["total"] >= WRITTEN_OUT else {}
            scaled = {k: None if hit[k] is None else round_half_up(hit[k] * hit["unit"], 4) for k in ("running", "capital", "total")}
            adds_up = hit["capital"] is not None and abs(hit["capital"] + hit["running"] - hit["total"]) <= _AGREE * hit["total"]
            # A drug developer may spend more than it sells; a figure in the wrong unit rarely adds up.
            if not sales or (hit["legal"] and adds_up) or scaled["total"] / sales * 100 < MAX_SHARE_OF_SALES:
                money.append(hit | scaled)
    for hit in money:
        parts = hit["capital"] is not None and hit["running"] and abs(hit["capital"] + hit["running"] - hit["total"]) <= _AGREE * hit["total"]
        stated = hit["percent"] and sales and .6 < hit["percent"] / (hit["total"] / sales * 100) < 1.7
        twice = any(other["page"] != hit["page"] and abs(other["total"] - hit["total"]) <= _AGREE * hit["total"] for other in money)
        hit["checks"] = sum(map(bool, (parts, stated, twice)))
    money = [hit for hit in money if hit["legal"] or hit["checks"]]
    if money:
        best = max(money, key=lambda hit: (not hit.get("loose"), hit["legal"], hit["checks"], hit["capital"] is not None))
        # The legal section is the parent company's. The group's, where the report confirms one, is what its profit bears.
        group = [hit for hit in money if hit["checks"] and not hit.get("loose") and hit["total"] > best["total"] * 1.1 and sales
                 and hit["total"] / sales * 100 < GROUP_MAX_SHARE and not _OTHER_PERIOD.search(hit["said"])]
        if best["legal"] and group:
            parent, best = best, max(group, key=lambda hit: (hit["checks"], hit["capital"] is not None))
            if best["capital"] is None and parent["capital"]:  # the group's headline sum holds at least the parent's labs
                best = best | {"capital": parent["capital"], "running": round_half_up(best["total"] - parent["capital"], 4)}
        return {"state": "amount", **{k: best[k] for k in ("running", "capital", "total", "percent", "checks", "page", "said")}}
    for kind in ("nil", "inside", "to date", "not applicable", "no amount"):
        if hit := next((hit for hit in found if hit["legal"] and hit["kind"] == kind), None):
            return {"state": kind, "page": hit["page"], "said": hit["said"]}
    if hit := next((hit for hit in found if hit["kind"] == "amount"), None):
        return {"state": "unclear", "page": hit["page"], "said": hit["said"]}
    return {"state": "nothing found"}
