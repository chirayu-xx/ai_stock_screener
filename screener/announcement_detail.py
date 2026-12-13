"""One line of fact for a positive or negative announcement: the amount it states and who it concerns.

The amount is read here, by rule, never by a model: on 20 filings of 7-12 Dec 2026 both Llama
3.1 8B and 3.3 70B misread Indian digit grouping (INR 2,58,06,235 as 258 crore and as 26 crore).
The model (``workers.announcement_details``) writes only the words: the counterparty, person or
authority, and what was ordered, resigned or levied.
"""

from __future__ import annotations

import re

#: A rupee figure: the marker, the number (Indian or Western grouping), and a unit if one follows.
_AMOUNT = re.compile(
    r"(?:₹|\bRs\.?|\bINR|\bRupees)\s*([0-9][0-9,]*(?:\.[0-9]+)?)(?:\s*[-–]\s*([0-9][0-9,]*(?:\.[0-9]+)?))?\s*(?:/-)?\s*"
    r"(crores?|cr\b|lakhs?|lacs?|million|mn\b|billion|bn\b)?",
    re.IGNORECASE,
)
_UNIT_CRORE = {"crore": 1.0, "cr": 1.0, "lakh": 0.01, "lac": 0.01, "million": 0.1, "mn": 0.1, "billion": 100.0, "bn": 100.0}
#: Words that name the figure a filing is about, read in the 160 characters before it (the disclosure
#: tables say "size of order", "value", "penalty", "investment required").
_SIZE_WORDS = re.compile(
    r"\b(?:size|value|worth|amount(?:ing)?|consideration|penalty|fine|demand|liability|tender|contract price|order of|investment|outlay|capex)\b",
    re.IGNORECASE,
)
#: "Face value" names a share's par, never the event's size.
_FACE_VALUE = re.compile(r"face\s+value", re.IGNORECASE)
#: A share's face value or issue price is not what the filing is about.
_NOT_SIZE = re.compile(r"face value|per (?:equity )?share|each\b", re.IGNORECASE)
#: A part of one order, labelled in the 40 characters before its figure ("2.Package II (DCP-II) Nu/INR 1,475").
_PART = re.compile(r"\b(?:package|lot|tranche)\b", re.IGNORECASE)
PART_CHARS = 40
#: How far a disclosure item's figures run after its first, when no "Whether" ends it sooner.
ITEM_CHARS = 400
#: Below this (₹10,000) a figure is a fee or a face value, not the event's size.
MIN_CRORE = 0.001


def rupee_amounts(text: str) -> list[tuple[int, float, float]]:
    """Every rupee figure in ``text`` as (position, low, high) in crore; high equals low but for a range."""
    found = []
    for match in _AMOUNT.finditer(text):
        try:
            low = float(match.group(1).replace(",", ""))
            high = float(match.group(2).replace(",", "")) if match.group(2) else low
        except ValueError:
            continue
        unit = (match.group(3) or "").lower().rstrip("s")
        scale = _UNIT_CRORE[unit] if unit else 1e-7
        if low * scale >= MIN_CRORE and high >= low:
            found.append((match.start(), low * scale, high * scale))
    return found


def stated_amount(text: str) -> tuple[float, float] | None:
    """The figure the filing is about, as (low, high) crore: the first one a size word introduces, else none.

    A figure with no such word is left out, even the only one: a filing's paid-up capital is not its size.
    When the item lists its parts, each labelled a package, lot or tranche, they are added, up to the
    form's next question ("Whether"): Patel Engineering's three packages of 11 Dec 2026, INR 1,861 +
    1,475 + 1,198.08 crore. Any other later figure is not a part: adding every one read an insurer's
    ₹18 cr payment plus the ₹82.3 cr claim as ₹100.3 cr (Fiem, 12 Dec 2026). A range is never added to."""
    text = re.sub(r"\s+", " ", text or "")
    amounts = rupee_amounts(text)
    for index, (position, low, high) in enumerate(amounts):
        before = _FACE_VALUE.sub("", text[max(0, position - 160):position])
        after = text[position:position + 60]
        if not _SIZE_WORDS.search(before) or _NOT_SIZE.search(after):
            continue
        if low != high:
            return low, high
        end = text.find("Whether", position)
        end = position + ITEM_CHARS if end < 0 else min(end, position + ITEM_CHARS)
        if not _PART.search(text[max(0, position - PART_CHARS):position]):
            return low, high
        parts = [low]
        for later, part, part_high in amounts[index + 1:]:
            if later >= end:
                break
            if part == part_high and _PART.search(text[max(0, later - PART_CHARS):later]):
                parts.append(part)
        return sum(parts), sum(parts)
    return None


def crore_text(crore: float) -> str:
    """2.58 cr, 138 cr, 2,250 cr, 4.5 lakh (no rupee sign: ``amount_text`` puts one before a range)."""
    if crore < 0.1:
        return f"{crore * 100:.3g} lakh"
    return f"{crore:,.0f} cr" if crore >= 100 else f"{crore:.3g} cr"


def amount_text(low: float, high: float) -> str:
    """₹2.58 cr; a range as ₹2,000–2,500 cr."""
    if high == low:
        return "₹" + crore_text(low)
    low_text, high_text = crore_text(low), crore_text(high)
    if low_text.split()[1] == high_text.split()[1]:
        return f"₹{low_text.split()[0]}–{high_text}"
    return f"₹{low_text}–{high_text}"


def detail_line(amount: tuple[float, float] | None, words: str | None, *, market_cap_crore: float | None = None) -> str:
    """The stored line: the figure (and its share of the company's value, by the top of a range) before the model's words."""
    parts = []
    if amount is not None:
        share = amount[1] / market_cap_crore if market_cap_crore else 0
        parts.append(amount_text(*amount) + (f" ({share:.1%} of market cap)" if share >= 0.001 else ""))
    if words:
        parts.append(words)
    return " · ".join(parts)
