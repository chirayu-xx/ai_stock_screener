"""Market profiles: the per-exchange facts the shared pipeline needs.

The scoring layer is market-agnostic already. Every score in ``screener/scoring``,
every factor percentile in ``screener/factors.py`` and every stage label in
``screener/stage.py`` is cross-sectional *within one run's frame*, so a US run
ranks US stocks against US stocks without a single change to the model. What is
genuinely exchange-specific is a short list of plumbing facts -- which suffix
yfinance wants, which index is the benchmark, when the daily bar closes -- and
this module is where that list lives instead of being scattered as literals.

A profile supplies **defaults only**. Every environment variable keeps the name
and the precedence it has always had, so a run with ``MARKET`` unset resolves to
exactly the values the NSE pipeline used before this module existed. That is the
property that lets a second market land without disturbing the first.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

NSE = "NSE"
US = "US"

DEFAULT_MARKET = NSE

# Yahoo's suffix for a BSE listing, looked up by the exchange's symbol (the
# numeric scrip code serves a tenth as many names).
BSE_SUFFIX = ".BO"


@dataclass(frozen=True)
class LiveIndex:
    """An index whose members the Market page ranks by today's move.

    ``quote_symbol`` is the vendor's ticker for the index level, or None where
    the vendor serves no level (the page then shows the movers without one).
    ``members_source`` names the constituent list in ``screener.index_members``.
    """

    label: str
    quote_symbol: str | None
    members_source: str


@dataclass(frozen=True)
class MarketProfile:
    """Exchange-specific defaults for one market."""

    code: str
    label: str
    # Appended to a bare symbol for yfinance. NSE needs ".NS"; US tickers are
    # already the vendor's own identifiers, so the suffix is empty rather than
    # special-cased at each call site.
    ticker_suffix: str
    currency: str
    currency_symbol: str
    timezone: str
    # Local wall-clock time after which the session's daily bar is treated as
    # final. NSE permits trade modifications through 16:15; the US close is
    # 16:00 ET with no equivalent modification window.
    bar_complete_after: str
    benchmark_symbol: str
    benchmark_fallback: str
    # Key into the registry in ``screener.universe``.
    universe_source: str
    # NSE publishes a monthly security-category and impact-cost file that the
    # execution overlay joins against. No US equivalent is freely available, so
    # this is None there and the overlay degrades to "Unavailable" rather than
    # inventing a number.
    liquidity_provider: str | None
    # Default for CUSTOM_WATCHLIST: a handful of the most liquid names, used
    # when SCAN_ALL_NSE is off and the run is a smoke test rather than a scan.
    fallback_symbols: tuple[str, ...]
    # Unioned into the fetched universe so a vendor outage degrades the run to
    # the most liquid names rather than emptying it. On a healthy run these are
    # already in the fetched list and the union is a no-op.
    safety_net_symbols: tuple[str, ...]
    # Headline indices for the Market page, as (yfinance symbol, label), in
    # display order. Chosen from what Yahoo actually serves: Nifty Microcap 250
    # has no Yahoo series, so the NSE set stops at Smallcap 250.
    headline_indices: tuple[tuple[str, str], ...] = ()
    # Key into ``screener.quarterly_results``: the exchange's own index of
    # results filings, from which latest-quarter growth is measured ahead of
    # the vendor republishing it. None where no such index is wired, and the
    # vendor's two growth figures are scored as served.
    quarterly_results_provider: str | None = None
    # Key into ``screener.session_bars``: where the expected session's bar can
    # be taken from when the price vendor has not served it. NSE publishes the
    # bhavcopy every evening; no free US equivalent exists, so it is None there
    # and a vendor gap fails the alignment guard as before.
    session_bar_fallback: str | None = None
    # Key into ``screener.price_basis``: the feed naming which symbols had a
    # demerger or a rights issue, so their vendor history can be restated
    # across the ex-date. Yahoo adjusts for neither on NSE; no US feed is
    # wired, so it is None there.
    action_ledger: str | None = None
    # The furthest an open can sit from the previous close, as a ratio, before
    # it can only be a change in the unit rather than a trade. NSE's opening
    # auction is capped at 20% either way, so 1.30 leaves a margin. None where
    # the open is uncapped and a gap of any size can be real, as in the US.
    max_open_gap: float | None = None
    # The regular session in local time, for the intraday quote worker
    # (workers/live_quotes.py): it does nothing outside these hours.
    session_open: str = "09:15"
    session_close: str = "15:30"
    # Indices the Market page lists the day's movers for, in display order.
    live_indices: tuple[LiveIndex, ...] = ()
    # Reverse-DCF growth adjustment by company size, as (minimum market cap in
    # rupees, adjustment), largest first: Rs 2,00,000 cr, 20,000 cr, 5,000 cr.
    # The one source for every market -- a run in another currency converts
    # its caps to rupees at the run-time rate (screener.valuation).
    dcf_size_bands: tuple[tuple[float, float], ...] = (
        (2e12, -0.03), (2e11, -0.015), (5e10, 0.0),
    )
    dcf_small_cap_adjustment: float = 0.02
    # True where ``workers/new_listings.py`` shows young mainboard listings apart
    # (NSE, by listing date). Elsewhere the run itself publishes them unrated: a
    # snapshot row would read as "rated" to that worker and drop it from its table.
    new_listings_worker: bool = False
    # 20-day median daily turnover, in market currency, at or above which a stock with
    # no exchange liquidity group is graded liquid, then less liquid; below both, or
    # trading on too few days, illiquid. None where the exchange grades every stock
    # (NSE's impact-cost groups), so its ungrouped rows stay "Proxy only". The US has
    # no such file, and its position-size rule passes every stock (Dec 2026).
    turnover_grade_floors: tuple[float, float] | None = None

    @property
    def charted_indices(self) -> dict[str, str]:
        """``{vendor ticker: label}`` of every index the vendor serves a level for, the headline ones first."""
        quoted = ((index.quote_symbol, index.label) for index in self.live_indices if index.quote_symbol)
        return dict(self.headline_indices) | dict(quoted)


_NSE_PROFILE = MarketProfile(
    code=NSE,
    label="NSE",
    ticker_suffix=".NS",
    currency="INR",
    currency_symbol="₹",
    timezone="Asia/Kolkata",
    bar_complete_after="16:15",
    # Nifty 500 is the broadest liquid total-market proxy Yahoo serves for
    # India; ^NSEI is the fallback when it is unavailable.
    benchmark_symbol="^CRSLDX",
    benchmark_fallback="^NSEI",
    universe_source="nse_equity_l",
    liquidity_provider="nse_impact_cost",
    fallback_symbols=(
        "RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK",
        "HINDUNILVR", "ITC", "SBIN", "BHARTIARTL", "KOTAKBANK",
    ),
    safety_net_symbols=(
        "RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK", "HINDUNILVR", "ITC",
        "SBIN", "BHARTIARTL", "KOTAKBANK", "LT", "AXISBANK", "ASIANPAINT",
        "MARUTI", "SUNPHARMA", "TITAN", "ULTRACEMCO", "BAJFINANCE", "HCLTECH",
        "WIPRO", "NESTLEIND", "POWERGRID", "NTPC", "M&M", "TMCV", "ONGC",
        "JSWSTEEL", "TATASTEEL", "ADANIENT", "COALINDIA", "DRREDDY", "CIPLA",
        "DIVISLAB", "TECHM", "GRASIM", "BRITANNIA", "EICHERMOT", "APOLLOHOSP",
        "HEROMOTOCO", "UPL", "BANKBARODA", "LICI", "ETERNAL", "DELHIVERY",
        "HUDCO", "IREDA",
    ),
    headline_indices=(
        ("^NSEI", "Nifty 50"),
        ("^CRSLDX", "Nifty 500"),
        ("NIFTYMIDCAP150.NS", "Nifty Midcap 150"),
        ("NIFTYSMLCAP250.NS", "Nifty Smallcap 250"),
    ),
    quarterly_results_provider="nse_integrated_filings",
    session_bar_fallback="nse_bhavcopy",
    action_ledger="nse_actions",
    max_open_gap=1.30,
    new_listings_worker=True,
    session_open="09:15",
    session_close="15:30",
    # Nifty Microcap 250 has no Yahoo level (see headline_indices), so its
    # movers are listed without one.
    live_indices=(
        LiveIndex("Nifty 50", "^NSEI", "nse:ind_nifty50list"),
        LiveIndex("Nifty Next 50", "^NSMIDCP", "nse:ind_niftynext50list"),
        LiveIndex("Nifty Bank", "^NSEBANK", "nse:ind_niftybanklist"),
        LiveIndex("Nifty Midcap 150", "NIFTYMIDCAP150.NS", "nse:ind_niftymidcap150list"),
        LiveIndex("Nifty Smallcap 250", "NIFTYSMLCAP250.NS", "nse:ind_niftysmallcap250list"),
        LiveIndex("Nifty Microcap 250", None, "nse:ind_niftymicrocap250_list"),
        LiveIndex("Nifty 500", "^CRSLDX", "nse:ind_nifty500list"),
    ),
)

_US_PROFILE = MarketProfile(
    code=US,
    label="US",
    ticker_suffix="",
    currency="USD",
    currency_symbol="$",
    timezone="America/New_York",
    bar_complete_after="16:00",
    # ^GSPC is the S&P 500 index itself rather than the SPY tracker, so the
    # regime overlay reads index level rather than a fund's NAV. ^DJI is the
    # fallback purely because Yahoo serves it when ^GSPC is briefly missing.
    benchmark_symbol="^GSPC",
    benchmark_fallback="^DJI",
    universe_source="sp1500",
    liquidity_provider=None,
    fallback_symbols=(
        "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL",
        "META", "BRK-B", "JPM", "XOM", "UNH",
    ),
    # Every one of these is an S&P 500 member, so on a healthy run this union
    # adds nothing and cannot widen the universe past the configured index.
    safety_net_symbols=(
        "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "BRK-B", "JPM",
        "XOM", "UNH", "V", "MA", "JNJ", "PG", "HD", "CVX", "LLY", "ABBV",
        "MRK", "KO", "PEP", "WMT", "COST", "CSCO", "ORCL", "CRM", "ADBE",
        "AMD", "INTC", "QCOM", "TXN", "CAT", "BA", "GE", "HON", "UNP",
        "T", "VZ", "DIS", "NFLX", "PFE", "TMO", "ABT", "MCD", "NKE",
    ),
    headline_indices=(
        ("^GSPC", "S&P 500"),
        ("^IXIC", "Nasdaq Composite"),
        ("^DJI", "Dow Jones Industrial"),
        ("^RUT", "Russell 2000"),
    ),
    session_open="09:30",
    session_close="16:00",
    # $20M / $5M: 57% / 24% / 19% of the US universe on 11 Dec 2026 (owner's pick).
    turnover_grade_floors=(20_000_000.0, 5_000_000.0),
    # Only indices with a free, complete constituent list: the Nasdaq
    # Composite and Russell 2000 have none, so they are charted without one.
    live_indices=(
        LiveIndex("S&P 500", "^GSPC", "wiki:sp500"),
        LiveIndex("S&P MidCap 400", "^SP400", "wiki:sp400"),
        LiveIndex("S&P SmallCap 600", "^SP600", "wiki:sp600"),
        LiveIndex("Nasdaq-100", "^NDX", "wiki:ndx100"),
    ),
)

MARKETS: dict[str, MarketProfile] = {
    NSE: _NSE_PROFILE,
    US: _US_PROFILE,
}


def normalize_market(value) -> str:
    """Return a canonical market code, defaulting to NSE for empty input."""
    text = str(value or "").strip().upper()
    return text or DEFAULT_MARKET


def resolve(code) -> MarketProfile:
    """Return the profile for ``code``.

    Raises rather than falling back to NSE: a typo in ``MARKET`` would
    otherwise publish a US run's rows under the NSE market silently, which is
    the one failure mode that corrupts data instead of stopping the run.
    """
    market = normalize_market(code)
    try:
        return MARKETS[market]
    except KeyError:
        known = ", ".join(sorted(MARKETS))
        raise ValueError(f"Unknown market {market!r}; expected one of: {known}") from None


def active_profile(config=None) -> MarketProfile:
    """Resolve the market for a run from its config, then the environment.

    ``config`` may be a stub that predates this module -- the test suite is full
    of ``SimpleNamespace`` configs -- so a missing attribute falls through to
    ``MARKET`` and then to NSE rather than raising.
    """
    if config is not None:
        declared = getattr(config, "MARKET", None)
        if declared:
            return resolve(declared)
    return resolve(os.getenv("MARKET", DEFAULT_MARKET))


def ticker_for(symbol, profile: MarketProfile) -> str:
    """Return the vendor ticker for a bare symbol on this market.

    A company listed on BSE alone is carried in the NSE run under its vendor
    ticker (``screener.universe.nse_with_bse_only``), so it is already whole.
    """
    text = str(symbol).strip().upper()
    if is_bse_only(text):
        return text
    return f"{text}{profile.ticker_suffix}"


def is_bse_only(symbol) -> bool:
    """True for a company carried in the NSE run because it is listed on BSE alone."""
    return str(symbol).strip().upper().endswith(BSE_SUFFIX)


def bare_symbol(ticker, profile: MarketProfile) -> str:
    """Inverse of :func:`ticker_for`; tolerates an already-bare symbol."""
    text = str(ticker).strip().upper()
    suffix = profile.ticker_suffix
    if suffix and text.endswith(suffix):
        return text[: -len(suffix)]
    return text
