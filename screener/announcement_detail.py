"""One line of fact for a positive or negative announcement: the amount it states and who it concerns.

The model (``workers.announcement_details``) chooses the figure and copies it as the filing writes
it; it is converted here, never by the model: on 20 filings of 7-12 Dec 2026 both Llama 3.1 8B and
3.3 70B misread Indian digit grouping when asked for crore (INR 2,58,06,235 as 258 and as 26).
Choosing it was not left to rules: every rule for which figure is the event's size (the first after
a size word, the parts of an order added) read some filing wrong -- an insurer's payment added to the
claim, a flat's launch price to a project's value (12 Dec 2026).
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


#: How far after a foreign-currency figure its rupee equivalent may be printed: "(~₹5,000 crore)" and a word or two.
RUPEES_BESIDE = 40


def quoted_amount(amount: str | None, parts: list | None, text: str) -> tuple[float, float] | None:
    """The model's figure as (low, high) crore: ``amount``, else the sum of ``parts`` (one order's packages).

    Each must appear in the filing as written; a figure the model reworded or worked out
    (Petronet's two penalties added into one, 13 Dec 2026) is dropped. A part repeated counts once.
    A figure in another currency takes the rupee figure the filing prints right after it
    ("US$500 million (~₹5,000 crore)", BBOX, 14 Dec 2026)."""
    flat = re.sub(r"\s+", " ", text or "")

    def read(figure) -> tuple[float, float] | None:
        figure = str(figure or "").strip()
        found = rupee_amounts(figure)
        number = re.search(r"[0-9][0-9,.]*", figure)
        if found:
            return found[0][1:] if number and number.group(0).rstrip(".,") in flat else None
        at = flat.find(figure) if figure else -1
        beside = rupee_amounts(flat[at + len(figure):at + len(figure) + RUPEES_BESIDE]) if at >= 0 else []
        return beside[0][1:] if beside else None

    whole = read(amount)
    if whole:
        return whole
    values = []
    for part in parts or []:
        value = read(part)
        if value and value[0] == value[1] and value not in values:
            values.append(value)
    return (sum(low for low, _ in values),) * 2 if values else None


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


def per_share_rupees(figure: str | None, text: str) -> float | None:
    """The model's price a share in rupees, when the filing prints that number; None for a percentage or a figure it worked out."""
    figure = str(figure or "")
    number = re.search(r"[0-9][0-9,]*(?:\.[0-9]+)?", figure)
    if not number or "%" in figure or number.group(0) not in re.sub(r"\s+", " ", text or ""):
        return None
    value = float(number.group(0).replace(",", ""))
    return value if value > 0 else None


def payout_text(kind: str, rupees: float, price: float | None) -> str:
    """"Dividend ₹10 a share (1.25% of CMP)"; "Buyback at ₹1,450 a share (12.3% above CMP)". No CMP, no share of it."""
    figure = f"₹{rupees:,.2f}".removesuffix(".00")
    if kind == "dividend":
        return f"Dividend {figure} a share" + (f" ({rupees / price:.2%} of CMP)" if price else "")
    if not price:
        return f"Buyback at {figure} a share"
    gap = rupees / price - 1
    return f"Buyback at {figure} a share ({abs(gap):.1%} {'above' if gap >= 0 else 'below'} CMP)"


def detail_line(amount: tuple[float, float] | None, words: str | None, *, market_cap_crore: float | None = None,
                fact: str | None = None) -> str:
    """The stored line: the figure (and its share of the company's value, by the top of a range), then ``fact``
    (a price a share, a rating's move), before the model's words."""
    parts = []
    if amount is not None:
        share = amount[1] / market_cap_crore if market_cap_crore else 0
        parts.append(amount_text(*amount) + (f" ({share:.1%} of market cap)" if share >= 0.001 else ""))
    if fact:
        parts.append(fact)
    if words:
        parts.append(words)
    return " · ".join(parts)
