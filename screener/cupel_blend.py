"""Cupel's Blend, the stricter one: every rated company marked 0-100 on fourteen measures and ranked.

The weights add to 100 and are the owner's judgement (25 Dec 2026), not fitted to returns. No measure blocks a
company: a strong one can carry a weak one. Absent evidence is not a zero: an unknown measure counts as the
middle, and one that cannot apply (a lender's pace against sales guidance) gives its weight to the rest.
A mark resting on peers or on the past, not on what the company itself guided, counts half above the middle.

The estimates inside (`ESTIMATES`) are for ranking: a viewer gets the place and the other marks (`for_viewers`),
an admin the estimates as well.
"""

from __future__ import annotations

import math
import statistics
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from screener import forecast
from screener.forecast import Accounts, Outlook
from screener.guidance import Guidance, none_given
from screener.numeric import round_half_up

WEIGHTS = {
    "call": 25,
    "momentum": 10, "average": 7, "stage": 4, "industry": 8,
    "quality": 11, "capital": 7,
    "future_growth": 6, "growth": 4, "pace": 3,
    "peg": 10, "return": 2, "value": 2,
    "steadiness": 1,
}
#: Marks made from our own forecasts, never shown to a viewer before SEBI registration.
ESTIMATES = {"future_growth", "peg", "return"}
#: What an entry says that was filed, said or traded: the figures behind the other marks.
FACTS = ("incremental_roce", "roe", "so_far", "guided", "industry_rs", "industry_rotation", "average_gap", "stage")
MIDDLE = 50.0
#: The snapshot's own factor scores, spread evenly by rank.
FACTORS = {"momentum": "momentum_score", "quality": "quality_score", "growth": "growth_score",
           "value": "value_score", "steadiness": "risk_score"}
STAGES = {"Stage 2": 100.0, "S2 Candidate": 75.0, "Stage 1": 50.0, "Stage 3": 50.0, "Stage 4": 0.0}
ROTATION = {"leading": 100.0, "improving": 70.0, "weakening": 35.0, "lagging": 0.0}

FINANCIAL = "Financial Services"
BANKS = {"Private Sector Bank", "Public Sector Bank", "Other Bank"}
#: Profit follows the loan book and its losses, so a PEG on sales says nothing.
LENDERS = BANKS | {"Non Banking Financial Company (NBFC)", "Housing Finance Company", "Microfinance Institutions",
                   "Other Financial Services"}

CALL_HALF_LIFE_DAYS, CALL_MAX_AGE_DAYS = 90, 180
#: More than this share of sales is a misread annual report, not research.
RESEARCH_CAP = 0.30
PEERS = {"sub": 2, "basic": 3}  # the guiding companies needed before a group speaks for a silent one
GROUP = 5  # the companies needed to compare within an industry


@dataclass(frozen=True)
class Industry:
    slug: str
    name: str
    rs: float | None
    rotation: str | None


@dataclass(frozen=True)
class Company:
    """Everything the blend reads of one company. Money in rupees."""

    symbol: str
    row: Mapping[str, Any]  # its snapshot row
    basic: Industry | None = None
    sub: Industry | None = None
    sector: str | None = None  # NSE's
    kind: str | None = None  # NSE's basic industry
    books: Accounts | None = None
    guided: Guidance = none_given()
    call: tuple[float, date] | None = None  # the latest call's score and day
    loan_growth: float | None = None  # a lender's own guidance, a fraction
    so_far: float | None = None  # sales this year so far against the same quarters last year
    research: float | None = None  # last year's running spend
    trailing_profit: float | None = None
    book_equity: float | None = None
    bank: tuple[dict[str, Any], ...] = ()  # its quarters, oldest first (`screener.bank_quality`)

    @property
    def financial(self) -> bool:
        return self.row.get("sector") == FINANCIAL

    @property
    def industry(self) -> Industry | None:
        return self.sub or self.basic

    @property
    def usable(self) -> Accounts | None:
        """Its accounts, where sales mean something (not a financial's) and its year and quarters agree."""
        return self.books if self.books and self.books.same_basis and not self.financial else None


def between(value: float | None, worst: float, middle: float, best: float) -> float | None:
    """0 at ``worst``, 50 at ``middle``, 100 at ``best``, in a straight line between them."""
    if value is None:
        return None
    if (value < middle) == (worst < best):
        mark = 50 * (value - worst) / (middle - worst)
    else:
        mark = 50 + 50 * (value - middle) / (best - middle)
    return min(100.0, max(0.0, mark))


def halved(mark: float) -> float:
    return mark if mark <= MIDDLE else MIDDLE + (mark - MIDDLE) / 2


def percentile(ordered: list[float], value: float) -> float:
    """Where ``value`` stands in ``ordered``, 0 to 100, ties in the middle of their run."""
    if len(ordered) < 2:
        return MIDDLE
    return (bisect_left(ordered, value) + bisect_right(ordered, value) - 1) / 2 / (len(ordered) - 1) * 100


def spread(values: Mapping[str, float | None]) -> dict[str, float]:
    known = {symbol: value for symbol, value in values.items() if value is not None}
    ordered = sorted(known.values())
    return {symbol: percentile(ordered, value) for symbol, value in known.items()}


def call_marks(companies: Iterable[Company], today: date) -> dict[str, float]:
    """The latest call against every other recent one, half as far from the middle every 90 days."""
    age = {c.symbol: (today - c.call[1]).days for c in companies if c.call}
    scores = {c.symbol: c.call[0] for c in companies if c.call and age[c.symbol] <= CALL_MAX_AGE_DAYS}

    def faded(marks: Mapping[str, float]) -> dict[str, float]:
        return {symbol: MIDDLE + math.exp(-math.log(2) * max(0, age[symbol]) / CALL_HALF_LIFE_DAYS) * (mark - MIDDLE)
                for symbol, mark in marks.items()}

    # Spread a second time: fading bunches the older calls at the middle, and the measure must still tell stocks apart.
    return faded(spread(faded(spread(scores))))


def average_mark(row: Mapping[str, Any]) -> float | None:
    """Against the 200-day average: 100 above a rising one, 65 above a falling one; below it 20 at the line and
    nothing from 5% under, halved while the average falls."""
    gap, slope = row.get("price_to_ma200_pct"), row.get("ma200_slope_pct") or 0
    if gap is None:
        return None
    if gap >= 0:
        return 100.0 if slope >= 0 else 65.0
    return max(0.0, 20 * (1 + gap / 5)) * (1 if slope >= 0 else 0.5)


def industry_mark(industry: Industry | None) -> float | None:
    if industry is None or industry.rs is None:
        return None
    return 0.7 * industry.rs + 0.3 * ROTATION.get(industry.rotation or "", MIDDLE)


def capital_mark(company: Company) -> float | None:
    """What the capital added over three years earns; a financial's return on equity."""
    if company.financial:
        equity_return = company.row.get("roe")
        return between(None if equity_return is None else equity_return * 100, 5, 15, 25)
    books = company.usable
    if books is None or books.incremental_roce is None or (books.equity or 0) <= 0:
        return None
    return between(books.incremental_roce * 100, -15, 15, 45)


def guided_this_year(company: Company) -> float | None:
    books, year = company.usable, 0
    if books is None:
        return None
    year = books.year + 1
    if year in company.guided.sales:
        return company.guided.sales[year].value / books.revenue - 1
    return company.guided.growth[year].value if year in company.guided.growth else None


def pace_mark(company: Company) -> float | None:
    guided = guided_this_year(company)
    if guided is None or company.so_far is None or not -0.5 < guided < 2:
        return None
    return between((company.so_far - guided) * 100, -15, 0, 15)


def _change(quarters: Mapping[str, dict[str, Any]], name: str, now: list[str], then: list[str]) -> float | None:
    """How far the average of a bank's ratio moved between two sets of quarters, in percentage points."""
    after, before = ([quarters.get(end, {}).get(name) for end in ends] for ends in (now, then))
    if None in after or None in before:
        return None
    return (statistics.mean(after) - statistics.mean(before)) * 100


def bank_marks(companies: Iterable[Company]) -> dict[str, float]:
    """A bank on three things, a third each: price to book against its kind, margin, and bad loans with their
    cost. Halves are compared with the year before, and what is not filed counts as the middle."""
    held = [c for c in companies if c.kind in BANKS and c.book_equity and c.book_equity > 0
            and c.trailing_profit is not None and c.row.get("market_cap")]
    price = {c.symbol: c.row["market_cap"] / c.book_equity for c in held}
    kinds: dict[str, list[float]] = defaultdict(list)
    for company in held:
        kinds[company.kind].append(price[company.symbol])
    marks = {}
    for company in held:
        if company.trailing_profit <= 0:
            marks[company.symbol] = 0.0
            continue
        parts = [between(price[company.symbol] / statistics.median(kinds[company.kind]), 2, 1, 0.5)]
        quarters = {str(row["period_end"])[:10]: row for row in company.bank}
        now = sorted(quarters)[-2:]
        then = [f"{int(end[:4]) - 1}{end[4:]}" for end in now]
        if len(now) == 2:
            margin = _change(quarters, "nim_calc", now, then)
            bad, cost = _change(quarters, "gnpa", now[-1:], then[-1:]), _change(quarters, "credit_cost", now, then)
            if margin is not None:
                parts.append(between(margin, -0.4, 0, 0.4))
            if bad is not None and cost is not None:
                parts.append((between(bad, 0.6, 0, -1) + between(cost, 0.6, 0, -0.6)) / 2)
        marks[company.symbol] = (sum(parts) + MIDDLE * (3 - len(parts))) / 3
    return marks


def peer_growth(companies: Iterable[Company]) -> dict[tuple[str, str], list[tuple[str, float]]]:
    """``{(level, industry slug): [(symbol, the yearly growth its own guidance gives)]}``."""
    found: dict[tuple[str, str], list[tuple[str, float]]] = defaultdict(list)
    for company in companies:
        books = company.usable
        if books is None or not company.guided.guides_sales:
            continue
        sales, own = forecast.sales_path(books, company.guided, None)
        # Its guided years come first, so the last of them is that many years on.
        if own and sales[books.year + own] > 0:
            rate = (sales[books.year + own] / books.revenue) ** (1 / own) - 1
            for level, industry in (("sub", company.sub), ("basic", company.basic)):
                if industry:
                    found[level, industry.slug].append((company.symbol, rate))
    return found


def _peer_of(company: Company, peers: Mapping[tuple[str, str], list[tuple[str, float]]]) -> float | None:
    for level, industry in (("sub", company.sub), ("basic", company.basic)):
        rates = [rate for symbol, rate in peers.get((level, industry.slug), []) if symbol != company.symbol] if industry else []
        if len(rates) >= PEERS[level]:
            return forecast.capped(statistics.median(rates))
    return None


def return_marks(companies: list[Company], views: Mapping[str, Outlook]) -> dict[str, dict[str, Any]]:
    """The yearly return today's price gives, marked by its place inside the company's own industry."""
    groups: dict[str, list[Company]] = defaultdict(list)
    for company in companies:
        books = company.usable
        if books and books.capital and books.capital > 0 and books.revenue_three_years_ago:
            for name in (company.sub and company.sub.slug, company.basic and company.basic.slug,
                         company.sector and f"sector:{company.sector}"):
                if name:
                    groups[name].append(company)
    home, found = {}, {}
    for company in companies:
        books, view = company.usable, views.get(company.symbol)
        names = (company.sub and company.sub.slug, company.basic and company.basic.slug, f"sector:{company.sector}")
        group = next((name for name in names if name and len(groups.get(name, ())) >= GROUP), None)
        if books is None or view is None or group is None or (books.equity or 0) <= 0:
            continue
        held = [other.usable for other in groups[group]]
        growth = (sum(b.revenue for b in held) / sum(b.revenue_three_years_ago for b in held)) ** (1 / 3) - 1
        value = forecast.expected_return(books, company.guided, view, growth)
        if value is not None:
            home[company.symbol], found[company.symbol] = group, value
    inside: dict[str, list[float]] = defaultdict(list)
    for symbol, value in found.items():
        inside[home[symbol]].append(value)
    everyone, out = sorted(found.values()), {}
    for symbol, value in found.items():
        near = sorted(inside[home[symbol]])
        ordered = near if len(near) >= GROUP else everyone
        mark = percentile(ordered, value)
        out[symbol] = {"mark": mark if views[symbol].guided else halved(mark), "value": value,
                       "median": statistics.median(ordered), "of": len(ordered), "own_industry": ordered is near}
    return out


def _peg_and_growth(company: Company, view: Outlook | None, banks: Mapping[str, float]) -> dict[str, Any]:
    """The marks for what is paid for growth, and for the growth itself, with the figures behind them."""
    none = {"peg": None, "growth": None, "peg_mark": None, "growth_mark": None, "basis": None}
    pe = company.row.get("pe_ratio")
    if company.financial:
        guided = company.loan_growth
        books = company.books
        rate = guided if guided is not None else (
            forecast.capped(books.trend) if books and books.trend is not None and pe and pe > 0
            and company.kind not in LENDERS else None)
        if rate is None:
            return none | {"peg_mark": banks.get(company.symbol)}
        full = guided is not None
        peg = None if not pe or pe <= 0 or (full and rate <= 0) else forecast.peg_of(pe, rate)
        mark, growth = between(peg, 3, 1.5, 0.5), between(rate * 100, 0, 15, 30)
        if not full:
            mark, growth = halved(mark), halved(growth)
        if company.kind in LENDERS:
            peg, mark = None, banks.get(company.symbol)
        return {"peg": peg, "growth": rate, "peg_mark": mark, "growth_mark": growth, "basis": "guided" if full else "trend"}
    if view is None:
        return none
    if view.profit_growth is None:
        return none
    mark, growth = between(view.peg, 3, 1.5, 0.5), between(view.sales_growth * 100, 0, 15, 30)
    if mark is not None and company.books and company.books.recovering:
        mark = min(mark, MIDDLE)
    if not view.guided:
        mark, growth = None if mark is None else halved(mark), halved(growth)
    return {"peg": view.peg, "growth": view.sales_growth, "peg_mark": mark, "growth_mark": growth,
            "basis": "guided" if view.guided else "peers or trend"}


def blended(marks: Mapping[str, float | None]) -> float | None:
    """The score: ``marks`` holds the measures that apply, None where one is unknown."""
    applies = sum(WEIGHTS[name] for name in marks)
    if all(mark is None for mark in marks.values()):
        return None
    return sum(WEIGHTS[name] * (MIDDLE if mark is None else mark) for name, mark in marks.items()) / applies


def rank(companies: Iterable[Company], today: date) -> list[dict[str, Any]]:
    """Every company with a score, best first: its place, percentile, score, marks and the figures behind them."""
    companies = sorted(companies, key=lambda company: company.symbol)
    factors = {name: spread({c.symbol: c.row.get(column) for c in companies}) for name, column in FACTORS.items()}
    industries = spread({c.symbol: industry_mark(c.industry) for c in companies})
    calls, banks, peers = call_marks(companies, today), bank_marks(companies), peer_growth(companies)
    views = {}
    for company in companies:
        books = company.usable
        if books:
            research = company.research if company.research and company.research < RESEARCH_CAP * books.revenue else None
            view = forecast.outlook(books, company.guided, _peer_of(company, peers), research)
            if view:
                views[company.symbol] = view
    returns = return_marks(companies, views)
    scored = []
    for company in companies:
        symbol, view = company.symbol, views.get(company.symbol)
        priced = _peg_and_growth(company, view, banks)
        marks: dict[str, float | None] = {
            "call": calls.get(symbol),
            "average": average_mark(company.row),
            "stage": STAGES.get(company.row.get("stage") or ""),
            "industry": industries.get(symbol),
            "capital": capital_mark(company),
            "future_growth": priced["growth_mark"],
            "peg": priced["peg_mark"],
            **{name: values.get(symbol) for name, values in factors.items()},
        }
        if not company.financial:
            marks |= {"pace": pace_mark(company), "return": returns.get(symbol, {}).get("mark")}
        score = blended(marks)
        if score is not None:
            scored.append((score, company, marks, priced, view, returns.get(symbol)))
    scored.sort(key=lambda item: (-item[0], item[1].symbol))
    return [_entry(place, len(scored), *item) for place, item in enumerate(scored, 1)]


def for_viewers(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The ranking as every viewer may read it: each company's percentile and its marks that are not our estimates."""
    return [{"symbol": row["symbol"], "percentile": row["percentile"],
             "marks": {name: mark for name, mark in row["marks"].items() if name not in ESTIMATES and mark is not None},
             **{name: row[name] for name in FACTS if row[name] is not None}}
            for row in rows]


def _margin_used(company: Company, view: Outlook) -> dict[str, Any]:
    """The EBITDA margin the future PEG and the return rest on, beside today's: guided, or today's held."""
    books = company.usable
    year = books.year + forecast.AHEAD
    margin = forecast.margin_in(books, company.guided, year)
    if margin is None or books.margin is None:
        return {}
    guided = bool(company.guided.margin_gain) or any(due is None or due <= year for due in company.guided.margin)
    return {"margin_now": round_half_up(books.margin * 100, 1), "margin_used": round_half_up(margin * 100, 1),
            "margin_year": year, "margin_guided": guided}


def _entry(place, count, score, company, marks, priced, view, expected) -> dict[str, Any]:
    def shown(value: float | None, digits: int = 1) -> float | None:
        return None if value is None else round_half_up(value, digits)

    def percent(value: float | None) -> float | None:
        return None if value is None else round_half_up(value * 100, 1)

    books, industry = company.usable, company.industry
    return {
        "symbol": company.symbol,
        "rank": place,
        "percentile": round_half_up(100 * (count - place) / max(1, count - 1), 2),
        "score": round_half_up(score, 2),
        "marks": {name: shown(marks[name]) for name in WEIGHTS if name in marks},
        "peg": shown(priced["peg"], 2),
        "peg_before_research": shown(view.peg_before_research, 2) if view else None,
        "growth": percent(priced["growth"]),
        "profit_growth": percent(view.profit_growth) if view and view.peg is not None else None,
        "basis": priced["basis"],
        "return": percent(expected["value"]) if expected else None,
        "return_median": percent(expected["median"]) if expected else None,
        "incremental_roce": percent(books.incremental_roce) if books else None,
        "roe": percent(company.row.get("roe")) if company.financial else None,
        "average_gap": shown(company.row.get("price_to_ma200_pct")),
        "stage": company.row.get("stage"),
        "so_far": percent(company.so_far) if "pace" in marks and marks["pace"] is not None else None,
        "guided": percent(guided_this_year(company)) if marks.get("pace") is not None else None,
        "industry": industry.name if industry else None,
        "industry_rs": industry.rs if industry else None,
        "industry_rotation": industry.rotation if industry else None,
        **(_margin_used(company, view) if view and (view.peg is not None or expected) else {}),
    }
