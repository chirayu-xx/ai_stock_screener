"""Three years of sales and profit for a company, from what it guides and what it has done.

Used only to rank (`screener.cupel_blend`); never shown to a viewer as a forecast. The order of trust, for a
year: a target that names the year; a general one ("25% a year"); the way to a later year's sales target; what its
segments guide, each by its share of sales; and where nobody has guided it, the lower of what its peers guide and its own trend, held to 30% a year.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from screener.guidance import Guidance, Part, Target

TREND_CAP = 0.30
#: Years after the last filed one.
AHEAD = 3
#: Trailing sales this far from the year's are another basis: excise, another currency, a merger.
SAME_BASIS = (0.33, 3.0)
#: The second half as a share of a year of the same basis is never this high.
SECOND_HALF_CAP = 0.8
#: Profit growth no guidance supports: a base year near nothing.
GROWTH_HELD = 0.60

DISCOUNT_FLOOR, DISCOUNT_CEILING = 0.042, 0.80
LONG_RUN_GROWTH = 0.04


@dataclass(frozen=True)
class Accounts:
    """One company's last filed year and its trailing twelve months, in rupees."""

    year: int  # the last filed financial year, two digits
    revenue: float
    trailing_revenue: float
    trailing_ebitda: float | None
    trailing_profit: float | None
    market_cap: float | None
    net_debt: float
    pbt: float
    tax: float
    depreciation: float
    interest: float
    other_income: float
    operating_profit: float | None
    net_profit: float | None
    equity: float | None
    usual_margin: float | None  # the last three years' average
    trend: float | None  # sales a year over up to three years, held between nothing and 30%
    roce: float | None
    incremental_roce: float | None  # on the capital added over three years, plants not yet live left out
    capital: float | None
    earned: float | None  # before interest and tax
    revenue_three_years_ago: float | None
    trailing_end: date  # the last day of the twelve months
    same_basis: bool

    @property
    def tax_rate(self) -> float:
        return min(0.30, max(0.15, self.tax / self.pbt)) if self.pbt > 0 else 0.25

    @property
    def margin(self) -> float | None:
        return self.trailing_ebitda / self.trailing_revenue if self.trailing_ebitda else None

    @property
    def recovering(self) -> bool:
        """Its margin is well under its usual one, so growth from here is a recovery."""
        return bool(self.usual_margin and self.margin and self.margin < 0.7 * self.usual_margin)

    def years_to(self, year: int) -> float:
        """From the end of the trailing twelve months to the end of ``year``."""
        return (date(2000 + year, 3, 31) - self.trailing_end).days / 365.25


def growth_a_year(sales: list[float]) -> float | None:
    """The yearly rate over the last three years, or the one or two there are."""
    back = min(3, len(sales) - 1)
    if back < 1 or sales[-1 - back] <= 0 or sales[-1] <= 0:
        return None
    return (sales[-1] / sales[-1 - back]) ** (1 / back) - 1


def capped(growth: float) -> float:
    return min(TREND_CAP, max(0.0, growth))


def accounts(
    annual: dict[str, Any],
    basis: dict[str, Any],
    market_cap: float | None,
    *,
    since_year: int,
    quarter_end: date,
    second_half: float | None = None,
) -> Accounts | None:
    """A company's accounts, or None where the last March year is not filed. ``basis``: its `valuation_basis` row.

    ``second_half``: that year's sales from its quarterly results, to tell a year on another basis.
    """
    income, balance = annual.get("income") or {}, annual.get("balance") or {}
    periods = income.get("periods") or []
    if not periods or periods[-1][5:7] != "03" or int(periods[-1][2:4]) < since_year:
        return None
    rows, sheet = income.get("rows") or {}, balance.get("rows") or {}

    def line(table: dict[str, Any], name: str, place: int = -1) -> float | None:
        values = table.get(name) or []
        return values[place] if len(values) >= abs(place) else None

    revenue, pbt, trailing = line(rows, "revenue"), line(rows, "pbt"), basis.get("revenue_ttm")
    if not revenue or revenue <= 0 or not trailing or trailing <= 0 or pbt is None:
        return None
    trend = growth_a_year([value for value in rows.get("revenue") or [] if value])
    margins = [profit / sale for profit, sale in zip(rows.get("operating_profit") or [], rows.get("revenue") or [])
               if profit is not None and sale]
    capital: list[tuple[float, float] | None] = []
    if balance.get("periods") == periods:
        for place in range(-len(periods), 0):
            equity, profit = line(sheet, "shareholders_equity", place), line(rows, "pbt", place)
            capital.append(None if equity is None or profit is None else (
                profit + (line(rows, "interest", place) or 0),
                equity + (line(sheet, "borrowings", place) or 0) - (line(sheet, "cwip", place) or 0)))
    roce = incremental = None
    if len(capital) >= 4 and capital[-1] and capital[-4]:
        (then, before), (now, after) = capital[-4], capital[-1]
        roce = now / after if after > 0 else None
        if before > 0 and after > 0 and (after - before) / before >= 0.1:
            incremental = (now - then) / (after - before)
    filed_to = date.fromisoformat(str(basis["period_end"])[:10]) if basis.get("period_end") else quarter_end
    low, high = SAME_BASIS
    return Accounts(
        year=int(periods[-1][2:4]), revenue=revenue, trailing_revenue=trailing,
        trailing_ebitda=basis.get("ebitda_ttm"), trailing_profit=basis.get("net_profit_ttm"),
        market_cap=market_cap, net_debt=(basis.get("total_debt") or 0) - (basis.get("total_cash") or 0),
        pbt=pbt, tax=line(rows, "tax") or 0, depreciation=line(rows, "depreciation") or 0,
        interest=line(rows, "interest") or 0, other_income=line(rows, "other_income") or 0,
        operating_profit=line(rows, "operating_profit"), net_profit=line(rows, "net_profit"),
        equity=line(sheet, "shareholders_equity"), usual_margin=statistics.mean(margins[-3:]) if margins else None,
        trend=None if trend is None else capped(trend), roce=roce, incremental_roce=incremental,
        capital=capital[-1][1] if capital and capital[-1] else None,
        earned=capital[-1][0] if capital and capital[-1] else None,
        revenue_three_years_ago=line(rows, "revenue", -4), trailing_end=max(filed_to, quarter_end),
        same_basis=low <= trailing / revenue <= high and not (second_half and second_half / revenue > SECOND_HALF_CAP),
    )


def _grown(target: Target, before: float) -> tuple[str, float]:
    return target.said, before * (1 + target.value)


def _newest_lowest(offers: list[tuple[str, float]]) -> float:
    newest = max(said for said, _ in offers)
    return min(value for said, value in offers if said == newest)


def _guided_sales(guided: Guidance | Part, before: float, year: int, last: int) -> float | None:
    """Sales in ``year`` by its own targets: one naming the year, else a general one, else the way to a later one."""
    named = [(guided.sales[year].said, guided.sales[year].value)] if year in guided.sales else []
    named += [_grown(guided.growth[year], before)] if year in guided.growth else []
    general = [_grown(target, before) for due, target in guided.growth.items() if due is None or (
        due > year and (target.spans_years or due >= last))]
    towards = [(target.said, before * (target.value / before) ** (1 / (due - year + 1)))
               for due, target in guided.sales.items() if due and due > year and target.value > 0]
    offers = named or general or towards
    return _newest_lowest(offers) if offers else None


def sales_path(books: Accounts, guided: Guidance, fallback: float | None) -> tuple[dict[int, float], int]:
    """Sales by year to three ahead, and how many of those years its own guidance gave.

    ``fallback``: growth for the first year if it guides none (its peers', or its own trend). After the last
    guided year growth fades to the lower of the fallback and its own trend. The first year is at least the
    twelve months already sold. In a year the whole company is not guided for, a segment that is guided takes its
    own growth and the rest of the company the unguided rate.
    """
    first, last = books.year + 1, books.year + AHEAD
    sales, own, grew = {books.year: books.revenue}, 0, 0.0
    held = {name: part.share * books.revenue for name, part in guided.parts.items()}
    for year in range(first, last + 1):
        before = sales[year - 1]
        stated = _guided_sales(guided, before, year, last)
        by_part = {name: _guided_sales(part, held[name], year, last) for name, part in guided.parts.items()}
        usual = min((rate for rate in (fallback, books.trend) if rate is not None), default=0.10)
        if year == first and fallback is not None:
            rate = fallback
        elif year == first or grew < 0:
            rate = usual
        else:
            rate = min(grew, usual)
        rest = max(0.0, before - sum(held.values()))
        held = {name: held[name] * (1 + rate) if value is None else value for name, value in by_part.items()}
        if stated is not None:
            sales[year] = stated
            own += 1
        else:
            sales[year] = rest * (1 + rate) + sum(held.values())
        grew = sales[year] / before - 1
        if year == first and books.same_basis and books.revenue <= sales[year] < books.trailing_revenue:
            sales[year] = books.trailing_revenue
    return sales, own


def margin_in(books: Accounts, guided: Guidance, year: int) -> float | None:
    """Its guided EBITDA margin, the newest year's up to ``year``; today's plus a guided gain; else today's."""
    stated = {due or 0: target.value for due, target in guided.margin.items() if due is None or due <= year}
    if stated:
        return stated[max(stated)]
    margin = books.margin
    if margin is None or not guided.margin_gain:
        return margin
    due, gain = max(guided.margin_gain.items(), key=lambda item: item[1].said)
    last = books.operating_profit / books.revenue if books.operating_profit else margin
    times = min(due or books.year + AHEAD, year) - books.year if gain.each_year else 1
    return max(margin, last + gain.value * times)


def _profit_on(books: Accounts, sales: float, margin: float) -> float:
    before_tax = (sales * margin - books.depreciation / books.revenue * sales - books.interest + books.other_income)
    after_tax = books.pbt - books.tax
    # The share left to its own holders, once minorities have theirs.
    kept = (min(1.0, max(0.5, books.net_profit / after_tax))
            if books.pbt > 0 and after_tax > 0 and books.net_profit and books.net_profit > 0 else 1.0)
    return before_tax * (1 - books.tax_rate) * kept


def profit_in(books: Accounts, guided: Guidance, sales: dict[int, float], year: int) -> float | None:
    """Profit in ``year``, tied to the profit really made: at today's sales and margin it gives today's."""
    margin = margin_in(books, guided, year)
    if margin is None:
        return None
    profit = _profit_on(books, sales[year], margin)
    today = _profit_on(books, books.trailing_revenue, books.margin) if books.margin is not None else 0
    actual = books.trailing_profit or 0
    if today > 0 and actual > 0 and 0.6 <= today / actual <= 1.6:
        profit *= actual / today
    return profit


@dataclass(frozen=True)
class Outlook:
    """What the blend reads of a company's next three years. Rates are fractions a year."""

    guided: bool  # its own guidance gives the sales, not its peers or its trend
    sales: dict[int, float]
    sales_growth: float  # over the three years
    profit_growth: float | None
    pe: float | None
    peg: float | None  # 99 where profit is not growing
    #: The PEG before research was added back, where it was.
    peg_before_research: float | None = None


def peg_of(pe: float, growth: float) -> float:
    return pe / (100 * growth) if growth > 0.005 else 99.0


def outlook(books: Accounts, guided: Guidance, peer: float | None, research: float | None) -> Outlook | None:
    """None where nothing says how it will grow. ``peer``: what its peers guide. ``research``: its yearly running
    spend on research, in rupees: added back after 25% tax, today and in the last year at the same share of
    sales, since it is spent now for later profit."""
    if not books.same_basis:
        return None
    if guided.guides_sales:
        fallback = peer
    else:
        rates = [rate for rate in (peer, books.trend) if rate is not None]
        if not rates:
            return None
        fallback = capped(min(rates))
    last = books.year + AHEAD
    sales, _ = sales_path(books, guided, fallback)
    if sales[last] <= 0:
        return None
    profit, year = profit_in(books, guided, sales, last), last
    # A profit it states itself beats one worked out from sales and margin.
    for due in sorted(due for due in guided.profit if due and last - 1 <= due <= last + 1):
        profit, year = guided.profit[due].value, due
    now = books.trailing_profit
    result = Outlook(guided.guides_most_sales, sales, (sales[last] / books.revenue) ** (1 / AHEAD) - 1, None, None, None)
    if not profit or not now or profit <= 0 or now <= 0 or not books.market_cap:
        return result
    growth, pe = (profit / now) ** (1 / books.years_to(year)) - 1, books.market_cap / now
    if growth > GROWTH_HELD:
        return replace(result, profit_growth=growth, pe=pe)
    peg = peg_of(pe, growth)
    if not research:
        return replace(result, profit_growth=growth, pe=pe, peg=peg)
    share = 0.75 * research / books.revenue
    span = books.years_to(last)
    now_added = now + share * books.trailing_revenue
    then_added = now * (1 + growth) ** span + share * sales[last]
    growth = (then_added / now_added) ** (1 / span) - 1
    pe = books.market_cap / now_added
    return replace(result, profit_growth=growth, pe=pe, peg=peg_of(pe, growth), peg_before_research=peg)


def expected_return(books: Accounts, guided: Guidance, view: Outlook, industry_growth: float) -> float | None:
    """The yearly return today's price gives if it grows as expected for three years, as its industry has for
    ten, then at 4%; None where the sum would not mean anything. Research is a cost here.

    Growth has to be paid for: at each year's rate over the return it earns on capital.
    """
    margin = margin_in(books, guided, books.year + AHEAD)
    if books.margin is None or margin is None or books.roce is None or not books.market_cap or books.recovering:
        return None
    keep, wear, last = 1 - books.tax_rate, books.depreciation / books.revenue, view.sales[books.year + AHEAD]
    now = (books.margin - wear) * books.trailing_revenue * keep
    then = (margin - wear) * last * keep
    price = books.market_cap + books.net_debt
    if now <= 0 or then <= 0 or price <= 0:
        return None
    soon = (then / now) ** (1 / books.years_to(books.year + AHEAD)) - 1
    if soon > GROWTH_HELD:
        return None
    on_capital = min(0.6, max(0.12, max(books.incremental_roce or 0, books.roce) * keep))
    later = min(0.25, max(LONG_RUN_GROWTH, industry_growth))
    earned, flows = now, []
    for year in range(1, 16):
        if year <= 2:
            growth = soon
        elif year == 3:
            growth = ((1 + soon) * (1 + later)) ** 0.5 - 1
        elif year <= 10:
            growth = later
        else:
            growth = later + (LONG_RUN_GROWTH - later) * (year - 10) / 5
        earned *= 1 + growth
        flows.append(earned * (1 - max(0.0, growth) / on_capital))
    after = earned * (1 + LONG_RUN_GROWTH) * (1 - LONG_RUN_GROWTH / on_capital)

    def worth(rate: float) -> float:
        total = sum(flow / (1 + rate) ** year for year, flow in enumerate(flows, 1))
        return total + after / (rate - LONG_RUN_GROWTH) / (1 + rate) ** 15

    low, high = DISCOUNT_FLOOR, DISCOUNT_CEILING
    if worth(low) < price:
        return low
    for _ in range(45):
        middle = (low + high) / 2
        low, high = (middle, high) if worth(middle) > price else (low, middle)
    return low
