"""A bank's bad loans, margin and capital, quarter by quarter, from its results filings.

``parse`` reads one filing; ``series`` puts one bank's quarters in one unit and works out what needs more
than one of them, since a balance sheet is filed only every half year. `workers.bank_quality` stores both.
A bank is judged on these and on price to book, never on PEG. Display evidence: nothing scores it.
"""

from __future__ import annotations

from typing import Any

from backtest.xbrl import QUARTER_CONTEXT, extract_fact
from screener.filing_details import BALANCE_CONTEXT
from screener.numeric import round_half_up

QUARTER_TAGS = {
    "gnpa": "PercentageOfGrossNpa",
    "nnpa": "PercentageOfNpa",
    "gnpa_amount": "GrossNonPerformingAssets",
    "nnpa_amount": "NonPerformingAssets",
    "roa": "ReturnOnAssets",
    "cet1": "CET1Ratio",
    "interest_earned": "InterestEarned",
    "interest_expended": "InterestExpended",
    "other_income": "OtherIncome",
    "operating_profit": "OperatingProfitBeforeProvisionAndContingencies",
    "provisions": "ProvisionsOtherThanTaxAndContingencies",
    "net_profit": "ProfitLossForThePeriod",
}
BALANCE_TAGS = {
    "advances": "Advances",
    "deposits": "Deposits",
    "investments": "Investments",
    "total_assets": "Assets",
    "borrowings": "Borrowings",
    "capital": "Capital",
    "reserves": "ReservesAndSurplus",
}
#: Money lent to the RBI and other banks: it earns interest too.
CASH_TAGS = ("CashAndBalancesWithReserveBankOfIndia", "BalancesWithBanksAndMoneyAtCallAndShortNotice")
EARNING = ("advances", "investments", "cash")

#: A filed ratio this far from the filing's own amounts is another figure: of 387 filed gross NPA ratios
#: every one was inside it, and 4 of 392 returns on assets were not (Mar 2025 to Sep 2026).
NPA_WITHIN = 0.004
ROA_WITHIN = 0.004


def parse(text: str) -> dict[str, float | None]:
    """The figures as filed, amounts in rupees."""
    row = {name: extract_fact(text, (tag,), QUARTER_CONTEXT) for name, tag in QUARTER_TAGS.items()}
    row |= {name: extract_fact(text, (tag,), BALANCE_CONTEXT) for name, tag in BALANCE_TAGS.items()}
    cash = [value for tag in CASH_TAGS if (value := extract_fact(text, (tag,), BALANCE_CONTEXT)) is not None]
    return {**row, "cash": sum(cash) if cash else None}


def _between(rows: list[dict[str, Any]], place: int, name: str) -> float | None:
    """The balance at a quarter: its own, midway between the sheets either side, or the nearest one."""
    if rows[place][name]:
        return rows[place][name]
    before = next((row[name] for row in reversed(rows[:place]) if row[name]), None)
    after = next((row[name] for row in rows[place + 1:] if row[name]), None)
    return (before + after) / 2 if before and after else before or after


def _in_unit(filed: float | None, expected: float | None, scales: tuple[float, ...], within: float) -> float | None:
    """``filed`` as a fraction: banks file 0.61% as 0.0061, 0.61 or a hundredth of either.

    Settled by the filing's own amounts, and None where no reading of it agrees with them.
    """
    if not filed or expected is None:
        return None
    nearest = min((filed * scale for scale in scales), key=lambda value: abs(value - expected))
    return nearest if abs(nearest - expected) <= max(within, abs(expected) / 4) else None


def _rate(amount: float | None, base: float | None) -> float | None:
    """A quarter's amount as a year's rate."""
    return amount * 4 / base if amount is not None and base else None


def series(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One bank's quarters on one basis, oldest first, with ratios in one unit and the rates worked out.

    Run over its own output it changes nothing, so stored rows are passed back with a new quarter: a new
    balance sheet moves the interpolated quarter before it.
    """
    rows = sorted(rows, key=lambda row: str(row["period_end"]))
    out = []
    for place, row in enumerate(rows):
        advances, assets = _between(rows, place, "advances"), _between(rows, place, "total_assets")
        earning = sum(_between(rows, place, name) or 0 for name in EARNING)
        earned, paid = row["interest_earned"], row["interest_expended"]
        figures: dict[str, float | None] = {}
        for name in ("gnpa", "nnpa"):
            amount = row[f"{name}_amount"] or None  # a zero is a blank here: every bank has some
            figures[f"{name}_amount"] = amount
            share = amount / advances if amount and advances else None
            figures[name] = _in_unit(row[name], share, (1, 0.01, 100), NPA_WITHIN)
        figures["roa_calc"] = _rate(row["net_profit"], assets)
        # Some file the quarter's own return, not a year's.
        figures["roa"] = _in_unit(row["roa"], figures["roa_calc"], (1, 0.01, 4, 0.04), ROA_WITHIN)
        cet1 = row["cet1"] or None
        figures["cet1"] = cet1 / 100 if cet1 and cet1 > 1 else cet1
        figures["nim_calc"] = _rate(earned - paid if None not in (earned, paid) else None, earning)
        figures["credit_cost"] = _rate(row["provisions"], advances)
        out.append({**row, **{
            name: value if value is None or name.endswith("_amount") else round_half_up(value, 6)
            for name, value in figures.items()
        }})
    return out
