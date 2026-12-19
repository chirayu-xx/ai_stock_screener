"""Segments and the balance sheet from one results filing.

`screener.quarterly_results` reads a filing's income statement; this reads the two tables
beside it: revenue, result, assets and liabilities by segment (every quarter), and the
balance sheet (every half year). `workers.filing_details` stores them. Display
evidence: nothing scores them.

Insurers are not read: their segments are funds and lines of cover, in tables of their own.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, datetime
from html import unescape
from typing import Any

from backtest.xbrl import QUARTER_CONTEXT
from screener.numeric import safe_float
from screener.quarterly_results import statement_days

#: Bumped when a stored filing would be read differently; the backfill then reads it again.
PARSER_VERSION = 1

BALANCE_CONTEXT = "OneI"

#: Line -> the tags it is the sum of. Every tag must be filed, or the line is None.
_COMPANY = {
    "share_capital": ("EquityShareCapital",),
    "equity": ("Equity",),
    "minority_interest": ("NonControllingInterest",),
    "total_assets": ("Assets",),
    "ppe": ("PropertyPlantAndEquipment",),
    "cwip": ("CapitalWorkInProgress",),
    "goodwill": ("Goodwill",),
    "cash": ("CashAndCashEquivalents",),
    "bank_balances": ("BankBalanceOtherThanCashAndCashEquivalents",),
    "inventories": ("Inventories",),
}
BALANCE_TAGS: dict[str, dict[str, tuple[str, ...]]] = {
    "INDAS": {
        **_COMPANY,
        "borrowings": ("BorrowingsNoncurrent", "BorrowingsCurrent"),
        "current_investments": ("CurrentInvestments",),
        "receivables": ("TradeReceivablesCurrent",),
        "payables": ("TradePayablesCurrent",),
        "current_assets": ("CurrentAssets",),
        "current_liabilities": ("CurrentLiabilities",),
    },
    "NONINDAS": {
        **_COMPANY,
        "share_capital": ("ShareCapital",),
        "equity": ("ShareholdersFunds",),  # before the minority's share, unlike Ind-AS `Equity`
        "minority_interest": ("MinorityInterest",),
        "cwip": ("PropertyPlantAndEquipmentCapitalWorkInProgress",),
        "borrowings": ("LongTermBorrowings", "ShortTermBorrowings"),
        "current_investments": ("CurrentInvestments",),
        "receivables": ("TradeReceivables",),
        "payables": ("TradePayables",),
        "current_assets": ("CurrentAssets",),
        "current_liabilities": ("CurrentLiabilities",),
    },
    "NBFC": {
        **_COMPANY,
        "borrowings": ("Borrowings",),
        "debt_securities": ("DebtSecurities",),
        "subordinated_debt": ("SubordinatedLiabilities",),
        "deposits": ("Deposits",),
        "loans": ("Loans",),
        "investments": ("Investments",),
    },
    "BANKING": {
        "share_capital": ("Capital",),
        "equity": ("Capital", "ReservesAndSurplus"),
        "total_assets": ("Assets",),
        "borrowings": ("Borrowings",),
        "deposits": ("Deposits",),
        "loans": ("Advances",),
        "investments": ("Investments",),
    },
}
_TOTAL_TAGS = ("EquityAndLiabilities", "CapitalAndLiabilities")

#: A segment row's field -> its tag. Each is a table of its own, listing the segments again.
SEGMENT_TAGS = {
    "revenue": "SegmentRevenue",
    "result": "SegmentProfitLossBeforeTaxAndFinanceCosts",
    "assets": "SegmentAssets",
    "liabilities": "SegmentLiabilities",
}
SEGMENT_TOLERANCE = 0.01
NOTE_CHARS = 600

_FACT_RE = re.compile(r'<(?:[\w-]+:)?(\w+)\s[^>]*?contextRef="([^"]+)"[^>]*?(?:/>|>([^<]*)<)')
_SEGMENT_CONTEXT_RE = re.compile(r"OneReportable\w*\d([DI])")
_BULLET_RE = re.compile(r"^\W*(?:\(?(?:[a-z]|[ivx]+|\d{1,2})[).]\s*)?[-\s]*", re.IGNORECASE)
_MARKUP_RE = re.compile(r"<[^>]+>")
_DISCONTINUED_RE = re.compile(r"discont|held for sale", re.IGNORECASE)


def _facts(text: str) -> dict[str, dict[str, str]]:
    """Context -> tag -> value as printed, in the document's order."""
    facts: dict[str, dict[str, str]] = defaultdict(dict)
    for tag, context, value in _FACT_RE.findall(text):
        facts[context].setdefault(tag, unescape(value).strip())
    return facts


def _sum(facts: dict[str, str], tags: tuple[str, ...]) -> float | None:
    values = [safe_float(facts.get(tag)) for tag in tags]
    return None if None in values else sum(values)


def _close(left: float | None, right: float | None, tolerance: float) -> bool:
    return None not in (left, right) and abs(left - right) <= tolerance * abs(right)


def balance_sheet(facts: dict[str, dict[str, str]], taxonomy: str) -> dict[str, float | None] | None:
    """The balance sheet's main lines, or None where none is filed or its two sides differ."""
    filed = facts.get(BALANCE_CONTEXT, {})
    assets = safe_float(filed.get("Assets"))
    total = next((filed[tag] for tag in _TOTAL_TAGS if tag in filed), None)
    if not assets or not _close(assets, safe_float(total), 0.001):
        return None
    return {line: _sum(filed, tags) for line, tags in BALANCE_TAGS[taxonomy].items()}


def _segment_rows(facts: dict[str, dict[str, str]]) -> list[dict[str, Any]]:
    """One row a segment. The four tables list the same segments in the same order."""
    tables: dict[str, list[tuple[str, float | None]]] = {field: [] for field in SEGMENT_TAGS}
    for context, values in list(facts.items()):
        if not (match := _SEGMENT_CONTEXT_RE.fullmatch(context)):
            continue
        # An instant's name is filed against the duration of the same number.
        named = values if match[1] == "D" else facts.get(f"{context[:-1]}D", {})
        name = _BULLET_RE.sub("", named.get("DescriptionOfReportableSegment", ""))
        for field, tag in SEGMENT_TAGS.items():
            if tag in values:
                tables[field].append((name, safe_float(values[tag])))
    names = [name for name, _ in tables["revenue"]]
    rows: list[dict[str, Any]] = [{"name": name} for name in names]
    for field, table in tables.items():
        aligned = [name for name, _ in table] == names
        for position, row in enumerate(rows):
            row[field] = table[position][1] if aligned else None
    return rows


def segments(facts: dict[str, dict[str, str]]) -> dict[str, Any] | None:
    """The segment table, or None where the filing has none or files it as zeros.

    ``reconciled`` says the segments add up to the company's own revenue, or to its total
    income, which some companies split instead. A business being sold is in the segment table
    and not in revenue from operations, so it may be what separates the two. A table that does
    not is kept as filed with the company's ``note``, which often says why: Reliance's segments
    include GST, United Spirits' leave out excise duty.
    """
    company = facts.get(QUARTER_CONTEXT, {})
    kind = company.get("IsCompanyReportingMultisegmentOrSingleSegment", "").lower()
    if kind.startswith("single"):
        return {"basis": "single", "name": company.get("DescriptionOfSingleSegment") or None}
    rows = _segment_rows(facts)
    if not any(row["revenue"] for row in rows):
        return None
    between = safe_float(company.get("InterSegmentRevenue")) or 0.0
    net = sum(row["revenue"] or 0.0 for row in rows) - between
    other = safe_float(company.get("OtherIncome")) or 0.0
    sales = safe_float(company.get("RevenueFromOperations", company.get("InterestEarned")))
    selling = sum(row["revenue"] or 0.0 for row in rows if _DISCONTINUED_RE.search(row["name"]))
    reconciled = sales is not None and any(
        _close(figure, total, SEGMENT_TOLERANCE)
        for figure in (net, net - selling)
        for total in (sales, sales + other)
    )
    table = {
        "basis": "geography" if kind.startswith("geo") else "business",
        "rows": rows,
        "inter_segment": between,
        "revenue": net,
        "reconciled": reconciled,
    }
    if not reconciled:
        note = company.get("DisclosureOfNotesOnSegmentsExplanatoryTextBlock", "")
        table["note"] = " ".join(_MARKUP_RE.sub(" ", note).split())[:NOTE_CHARS] or None
    return table


def parse_details(text: str, taxonomy: str) -> dict[str, Any] | None:
    """Both tables and the length in days of the period they cover; None for an insurer."""
    if taxonomy not in BALANCE_TAGS:
        return None
    facts = _facts(text)
    return {
        "period_days": statement_days(text),
        "segments": segments(facts),
        "balance": balance_sheet(facts, taxonomy),
    }


def detail_row(filing: dict[str, Any], text: str) -> dict[str, Any] | None:
    """The ``filing_details`` row for a stored ``quarterly_filings`` row and its document."""
    details = parse_details(text, filing["taxonomy"])
    if details is None:
        return None
    return {
        "symbol": filing["symbol"],
        "period_end": str(filing["period_end"])[:10],
        "is_consolidated": bool(filing["is_consolidated"]),
        "document_url": filing["document_url"],
        **details,
        "parser_version": PARSER_VERSION,
        "parsed_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
