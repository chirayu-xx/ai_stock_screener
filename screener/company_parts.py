"""How a company's sales split between its parts: its filed segments, else the split management states.

Used only to weigh what a company guides for one part of itself (`screener.guidance.Part`). A split is whole or not
used: parts that do not add up to the company overlap (exports and a product line), and two cuts of one company
would count a sale twice.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

#: Stated shares are rounded, and "others" is often left unsaid.
WHOLE = (90.0, 103.0)
YEAR_QUARTERS = 4
_SHARE_OF_SALES = re.compile(
    r"(?:revenue|sales|turnover|top ?line)s? (?:mix|share|contribution)|(?:share|contribution|%) (?:of|to) (?:total )?(?:revenue|sales|turnover|top ?line)")
_OTHER_SHARE = re.compile(r"volume|r&d|spend|expense|cost|client|customer|top \d")

Shares = dict[str, float]


def _shares(amounts: Mapping[str, float]) -> Shares:
    total = sum(amounts.values())
    found = {name: amount / total for name, amount in amounts.items() if name and amount > 0} if total > 0 else {}
    return found if len(found) > 1 else {}


def filed_split(quarters: Iterable[Mapping[str, Any]]) -> Shares:
    """From a company's filed segment tables: the last four quarters where they name the same segments, else the last.

    A table that does not add up to the sales filed beside it is left out (`screener.filing_details` ``reconciled``).
    """
    quarters = list(quarters)
    for consolidated in (True, False):
        tables = [{row["name"]: row["revenue"] or 0.0 for row in quarter["segments"]["rows"]}
                  for quarter in sorted(quarters, key=lambda row: str(row["period_end"]), reverse=True)
                  if bool(quarter["is_consolidated"]) is consolidated and quarter["segments"].get("reconciled")]
        if tables:
            alike = [table for table in tables[:YEAR_QUARTERS] if table.keys() == tables[0].keys()]
            used = alike if len(alike) == YEAR_QUARTERS else tables[:1]
            return _shares({name: sum(table[name] for table in used) for name in tables[0]})
    return {}


def stated_split(readings: Iterable[Mapping[str, Any]]) -> Shares:
    """From the figures read in its calls and decks (`workers.company_facts`): the newest document's split that is whole."""
    for reading in sorted(readings, key=lambda row: str(row["filed_on"]), reverse=True):
        splits: dict[str, Shares] = defaultdict(dict)
        for fact in reading["facts"]:
            metric = str(fact.get("metric") or "").lower()
            if (fact.get("held") is None and fact.get("kind") == "actual" and fact.get("unit") == "%" and fact.get("period")
                    and fact.get("value_low") and str(fact.get("scope") or "company").lower() != "company"
                    and _SHARE_OF_SALES.search(metric) and not _OTHER_SHARE.search(metric)):
                splits[fact["period"]].setdefault(fact["scope"], float(fact["value_low"]))
        whole = [split for split in splits.values() if WHOLE[0] <= sum(split.values()) <= WHOLE[1]]
        if whole:
            return _shares(max(whole, key=len))
    return {}
