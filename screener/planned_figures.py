"""What a company plans for its sales, margin and profit, from the figures read in its calls and decks.

The stock page's Drivers tab shows these (`screener.business_figures`); here they are a second source of guidance
beside the promises ledger (`screener.guidance`), each put in a ledger entry's shape with the sentence it stands in.
The two agree on 92% of the 726 figures both hold (26 Dec 2026). What was measured there, and is left out here:
accounts on another basis (10 of 16 agree) and a sentence about older guidance, or of a sales
target that names no time. The rest are not taken at their
word: of 60 the ledger lacks, about 6 were not what they seemed ("my margin would have been 15%"), so each is
sorted by both models like any promise (`sentiment.promise_measures`).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping
from typing import Any

from screener.guidance import CRORE, due_year

#: The R2 object that keeps them, a row a company (`workers.company_facts` writes it).
OBJECT = "planned-figures"

_MONEY = re.compile(r"revenue|sales|turnover|top ?line|ebitda|operating (?:profit )?margin|\bpat\b|net profit|profit after tax")
#: What a slide's line must name. "15% CAGR" does not say of what, or whether it is past.
_LABEL = re.compile(r"revenue|sales|turnover|top ?line|growth|margin|ebitda|\bpat\b|profit", re.IGNORECASE)
_SALES = re.compile(r"revenue|sales|turnover|top ?line")
#: Words that date a sentence. A rupee sales target with none agrees with the ledger 81% of the time, not 94%; for
#: growth, margin and profit it makes no difference.
_TIME = re.compile(
    r"\b(?:this|current|next|coming|full|the|entire|whole|financial|fiscal|each|every|per)[- ](?:financial |fiscal )?(?:year|fiscal|fy)\b"
    r"|\bFY|'?\b20[23]\d\b|'2\d\b|\byear[- ](?:end|on)|\bannual|\bby (?:the )?(?:end|march)|\byears?\b|\byrs\b|\bfiscal\b", re.IGNORECASE)
#: Names that hold those words and measure something else.
_OTHER = re.compile(r"share|mix|contribution|ratio|debt|\bper\b|volume|quarter|month|run[- ]?rate|pre-?sales|booking|% of|"
                    r"as percent|same[- ]store|capacity|potential|incremental|additional|impact|spend|cost|change|qoq")
_OTHER_BASIS = re.compile(r"standalone|pre[- ]?ind|normali|adjust|pro ?forma|excluding|including|\bex[- ]", re.IGNORECASE)
#: Each phrase measured on its own: "last year" and "from 8% to" showed no error and are not here.
_OLDER = re.compile(
    r"\b(?:earlier|last (?:quarter|time|call)|had (?:guided|given|said|indicated|set|upped|shared|mentioned|told)|"
    r"(?:start|beginning) of the (?:year|fiscal)|instead of|up from|down from)\b", re.IGNORECASE)
_NUMBERS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7} | {str(n): n for n in range(1, 11)}
_NUMBER = "|".join(_NUMBERS)
_YEARS_ON = re.compile(
    rf"\b(?:next|within|over|in|another|coming)\b[^.\d]{{0,18}}?~?\s?\b({_NUMBER})\b(?:\s*(?:to|-|–|or)\s*({_NUMBER})\b)?\s*(?:years|yrs)"
    rf"|~\s?({_NUMBER})\s*(?:years|yrs)", re.IGNORECASE)
_BY_YEAR = re.compile(r"\bby (?:FY\s?'?|the year |financial year |year )?(?:20)?(2[7-9]|3[0-6])\b", re.IGNORECASE)


def _said_year(quote: str, said: str) -> str | None:
    """The financial year a sentence dates its target to: "by 2030", or the longer of "the next 3 to 4 years"."""
    if by := _BY_YEAR.search(quote):
        return f"FY{by[1]}"
    if on := _YEARS_ON.search(quote):
        this_year = int(said[2:4]) + (int(said[5:7]) > 3)
        return f"FY{this_year + max(_NUMBERS[word.lower()] for word in on.groups() if word)}"
    return None


def _entry(symbol: str, fact: Mapping[str, Any], said: str, deck: bool) -> dict[str, Any] | None:
    metric, quote = str(fact.get("metric") or "").lower(), " ".join(str(fact.get("quote") or "").split())
    money, low = fact.get("base_unit") == "INR", fact.get("value_low")
    if deck and not _LABEL.search(quote):  # "~11,000 FY27E": nothing left to judge it by
        return None
    if (fact.get("kind") not in ("guidance", "target") or fact.get("held") is not None or low is None
            or not (money and low > 0 or fact.get("base_unit") == "%") or not _MONEY.search(metric) or _OTHER.search(metric)
            or _OTHER_BASIS.search(f"{metric} {fact.get('basis') or ''}") or _OLDER.search(quote)):
        return None
    due = fact.get("period")
    if due is None and money:  # a rate with no year is for every year; a rupee target without one says nothing
        due = _said_year(quote, said)
    if due_year(due) == 0 or (due is None and money) or (money and _SALES.search(metric) and not _TIME.search(quote)):
        return None
    low, high = (value / (CRORE if money else 1) for value in (low, low if fact.get("value_high") is None else fact["value_high"]))
    part, unit = str(fact.get("part") or fact.get("scope") or "company"), "Rs crore" if money else "%"
    title = f"{'' if part.lower() == 'company' else part + ' '}{metric} of {low:g}-{high:g} {unit}"
    key = hashlib.sha256(f"{part}|{metric}|{due}|{quote}".encode()).hexdigest()[:8]
    return {"id": f"{symbol}-f{key}", "type": "guidance", "status": "stated", "title": title, "metric": metric, "unit": unit,
            "value_low": low, "value_high": high, "due": due, "last_call": said,
            "part": None if part.lower() == "company" else part,
            # Its figure was found in its sentence when it was read (`sentiment.company_facts.verify_fact`).
            "planned": True, "checks": [{"call_date": said, "quote": quote}]}


def planned(symbol: str, readings: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """A company's planned sales, margins and profits, a ledger entry each. ``readings``: its rows of ``fact_readings``."""
    found = {}
    for reading in readings:
        for fact in reading["facts"]:
            if entry := _entry(symbol, fact, str(reading["filed_on"])[:10], reading.get("source") == "presentation"):
                found.setdefault((entry["id"], entry["value_low"], entry["value_high"]), entry)
    return list(found.values())
