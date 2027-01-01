"""Intraday quotes for the dashboard, refreshed every five minutes.

Display only. Nothing here is scored: rank, rating and every technical feature
stay on the last completed session's adjusted close, as the screener writes
them. This worker writes the price the market is trading at now, so the grid,
the stock page and the Market page's movers can show it beside that model.

The Live quotes workflow runs it. cron-job.org dispatches the workflow every
five minutes (it must also call on a day with a special session, e.g. a
Sunday); outside the session (``MarketProfile.session_open`` to
``session_close``, with a few minutes' margin) the worker returns at once.
``market_calendar`` (screener/market_calendar.py, rebuilt here once a day)
refines that: a listed holiday returns before any fetch, and a special
session runs on its own hours without ``--force``. A holiday the calendar
lacks still fetches, finds no quote from today, and writes nothing.

One request per 500 symbols to Yahoo's quote endpoint -- the whole NSE
universe in about six seconds (measured October 2026) -- through yfinance's
own session, which carries the cookie and crumb the endpoint requires. Each
quote is one row per (market, symbol) in ``live_quotes``, overwritten in place.

The day's change is Yahoo's price over its previous close. Where an action
changes the unit between the two -- a split on its ex-date, before the vendor
restates the previous close -- that ratio is the unit change, not a move. On a
market whose opening auction is capped (``MarketProfile.max_open_gap``, NSE
20%) a ratio past the cap cannot have traded, so the change is stored as
unknown and the price alone is shown: the same rule
``backtest.corporate_actions.open_gap_factor`` applies to daily bars.

NSE index levels come from the exchange: one ``allIndices`` request returns every
index NSE computes, each stored under the name its page asks for (a tracked index's
label, else the archive name workers/index_bars.py lists in its directory), so every
index with candles has a live level. When NSE refuses, Yahoo's levels for the
profile's index tickers stand in; an index NSE answered is not asked of Yahoo.

Once a day the worker also re-reads the constituents of each index in
``MarketProfile.live_indices`` into ``index_members``, which is what the
Market page ranks the day's movers within.
"""

from __future__ import annotations

import argparse
import logging
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from screener import index_members
from screener.market_calendar import calendar_rows, entry_for, fetch_nse_holidays, parse_nse_holidays
from screener.markets import NSE, MarketProfile, ticker_for
from screener.markets import resolve as resolve_market
from screener.numeric import round_half_up, safe_float
from workers.index_bars import NSE_GROUPS_URL, NSE_HEADERS, index_slug, name_key
from workers.index_days import ChartFetcher, Day, has_hole, nse_chart, whole_day

logger = logging.getLogger(__name__)

QUOTE_URL = "https://query1.finance.yahoo.com/v7/finance/quote"
#: Symbols per quote request. 500 keeps the URL near 7 KB; the endpoint
#: answered every batch of the full universe at this size.
QUOTE_BATCH = 500

#: Minutes either side of the session in which the worker still runs: the
#: pre-open settles the opening price, and the last run after the close
#: records the final trades.
SESSION_MARGIN_MINUTES = 10

#: Constituents are re-read when the stored lists are older than this.
MEMBERS_MAX_AGE = timedelta(hours=20)

#: A quote no run has refreshed for this long belongs to a symbol that has
#: left both the universe and every index.
PRUNE_AFTER = timedelta(days=7)

#: Below this share of requested symbols quoted, the run reports failure, so
#: a vendor outage shows in the Actions history rather than as stale prices.
MIN_COVERAGE = 0.5

# Movers per index in live/{MARKET}/market.json: LIVE_MOVERS_LIMIT in dashboard/lib/live-market.ts.
LIVE_MOVERS_LIMIT = 10

KIND_STOCK = "stock"
KIND_INDEX = "index"

#: Today's line of each headline index, for the home page's 1D charts.
CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
INTRADAY_INTERVAL = "5m"

QuoteFetcher = Callable[[list[str]], dict[str, dict[str, Any]]]
IntradayFetcher = Callable[[list[str]], dict[str, dict[str, Any]]]
MembersFetcher = Callable[[str], list[tuple[str, str | None]]]
IndexLevelFetcher = Callable[[], Any]


def _clock(value: str) -> int:
    """Minutes past midnight for an ``HH:MM`` string."""
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


def in_session(now: datetime, profile: MarketProfile, entry: dict[str, Any] | None = None) -> bool:
    """Whether ``now`` (aware) falls within the session's margin on a trading day.

    ``entry`` is the day's ``market_calendar`` row, if any: a holiday is never
    in session, and a special session replaces the weekday rule and the hours
    (Muhurat trading on a Sunday). Without it, weekdays at the profile's hours.
    """
    local = now.astimezone(ZoneInfo(profile.timezone))
    special = entry if entry and entry["kind"] == "special_session" else None
    if (entry and entry["kind"] == "holiday") or (local.weekday() >= 5 and not special):
        return False
    minutes = local.hour * 60 + local.minute
    start = _clock(special["session_open"] if special else profile.session_open) - SESSION_MARGIN_MINUTES
    end = _clock(special["session_close"] if special else profile.session_close) + SESSION_MARGIN_MINUTES
    return start <= minutes <= end


def todays_calendar_entry(
    repo, profile: MarketProfile, now: datetime, fetch_holidays: Callable[[], dict[str, Any] | None], dry_run: bool
) -> dict[str, Any] | None:
    """Today's ``market_calendar`` row, rebuilding the table when it is a day old.

    Never raises: the table is applied by hand and may not exist yet, and the
    worker then keeps its weekday rule. A failed NSE fetch leaves the stored
    rows alone, since rebuilding without the feed would drop its holidays.
    """
    today = now.astimezone(ZoneInfo(profile.timezone)).date()
    try:
        rows = repo.market_calendar(today.isoformat())
        if members_due(repo.market_calendar_refreshed_at(), now):
            payload = fetch_holidays() if profile.code == "NSE" else None
            # A feed that parses to no holiday (an error body, a renamed key) is a failed feed.
            if profile.code != "NSE" or parse_nse_holidays(payload):
                rows = calendar_rows(profile.code, payload)
                if not dry_run:
                    repo.replace_market_calendar(rows)
                rows = [row for row in rows if row["day"] >= today.isoformat()]
        return entry_for(rows, today)
    except Exception as exc:
        logger.warning("Market calendar unavailable (%s); using the weekday rule", exc)
        return None


def yahoo_quotes(
    tickers: list[str],
    batch_size: int = QUOTE_BATCH,
    get: Callable[..., Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Quote dicts keyed by vendor ticker.

    A ticker the vendor does not know is simply absent; a batch that fails
    twice is logged and skipped, so one bad batch costs 500 symbols rather
    than the run.
    """
    if get is None:
        from yfinance.data import YfData

        get = YfData().get
    quotes: dict[str, dict[str, Any]] = {}
    for start in range(0, len(tickers), batch_size):
        chunk = tickers[start : start + batch_size]
        payload = None
        for attempt in range(2):
            try:
                response = get(QUOTE_URL, params={"symbols": ",".join(chunk)}, timeout=30)
                response.raise_for_status()
                payload = response.json()
                break
            except Exception as exc:  # noqa: BLE001 -- any vendor failure skips one batch
                if attempt:
                    logger.warning("Quote batch at %d failed twice: %s", start, exc)
                else:
                    time.sleep(2)
        results = ((payload or {}).get("quoteResponse") or {}).get("result") or []
        for quote in results:
            symbol = quote.get("symbol")
            if symbol:
                quotes[str(symbol)] = quote
    return quotes


def intraday_series(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    """One chart response as ``{"points": [[epoch seconds, level], ...]}``.

    A bar the vendor left empty (no trade in those five minutes) is skipped,
    not drawn as zero. None when the response holds no bar at all. The meta's
    previous close is not carried: after a holiday it is two sessions old (26
    Nov 2026), so the dashboard takes its baseline from the tile's own 1D.
    """
    results = ((payload or {}).get("chart") or {}).get("result") or []
    if not results:
        return None
    result = results[0]
    stamps = result.get("timestamp") or []
    closes = (((result.get("indicators") or {}).get("quote") or [{}])[0] or {}).get("close") or []
    points = [
        [int(stamp), round_half_up(level, 2)]
        for stamp, raw in zip(stamps, closes)
        if (level := _positive(raw)) is not None
    ]
    if not points:
        return None
    return {"points": points}


def yahoo_intraday(
    tickers: list[str],
    get: Callable[..., Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Today's five-minute levels keyed by vendor ticker; a ticker that fails is absent."""
    if get is None:
        from yfinance.data import YfData

        get = YfData().get
    series: dict[str, dict[str, Any]] = {}
    for ticker in tickers:
        try:
            response = get(
                CHART_URL.format(ticker=ticker),
                params={"range": "1d", "interval": INTRADAY_INTERVAL},
                timeout=30,
            )
            response.raise_for_status()
            parsed = intraday_series(response.json())
        except Exception as exc:  # noqa: BLE001 -- one index's line is not worth the run
            logger.warning("Intraday line for %s not read: %s", ticker, exc)
            continue
        if parsed:
            series[ticker] = parsed
    return series


def nse_index_levels() -> Any:
    """NSE's ``allIndices`` payload, every index's level in one request; None when NSE refuses."""
    import requests

    try:
        response = requests.get(NSE_GROUPS_URL, headers=NSE_HEADERS, timeout=20)
        response.raise_for_status()
        return response.json()
    except Exception as exc:  # noqa: BLE001 -- Yahoo's levels stand in
        logger.warning("NSE allIndices refused (%s); index levels from Yahoo", exc)
        return None


def _exchange_time(stamp: Any, profile: MarketProfile) -> float | None:
    """Epoch seconds of an ``allIndices`` timestamp ("04-Dec-2026 15:40"), read in exchange time."""
    for layout in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M"):
        try:
            local = datetime.strptime(str(stamp).strip(), layout)
        except ValueError:
            continue
        return local.replace(tzinfo=ZoneInfo(profile.timezone)).timestamp()
    return None


def nse_index_rows(payload: Any, names: Iterable[str], profile: MarketProfile, fetched_at: str) -> list[dict[str, Any]]:
    """``live_quotes`` index rows from ``allIndices``, one per index in ``names`` (matched
    case-blind), stored under that name. A later name wins a shared key. The payload's
    one timestamp is every level's trade time; NSE's previous close is current, unlike
    Yahoo's (quote_row), so it is taken as served.
    """
    data = payload.get("data") if isinstance(payload, dict) else None
    traded = _exchange_time(payload.get("timestamp"), profile) if isinstance(data, list) else None
    if traded is None:
        return []
    wanted = {name_key(name): name for name in names}
    rows: list[dict[str, Any]] = []
    for item in data:
        name = wanted.pop(name_key(str(item.get("index") or "")), None) if isinstance(item, dict) else None
        if name is None:
            continue
        quote = {
            "regularMarketPrice": item.get("last"),
            "regularMarketTime": traded,
            "regularMarketPreviousClose": item.get("previousClose"),
            "regularMarketDayHigh": item.get("high"),
            "regularMarketDayLow": item.get("low"),
        }
        row = quote_row(name, quote, profile, KIND_INDEX, fetched_at)
        if row:
            rows.append(row)
    return rows


def _positive(value: Any) -> float | None:
    number = safe_float(value)
    return round_half_up(number, 4) if number is not None and number > 0 else None


def quote_row(
    symbol: str,
    quote: dict[str, Any],
    profile: MarketProfile,
    kind: str,
    fetched_at: str,
) -> dict[str, Any] | None:
    """One ``live_quotes`` row, or None when the quote has no usable price."""
    price = _positive(quote.get("regularMarketPrice"))
    traded = safe_float(quote.get("regularMarketTime"))
    if price is None or traded is None or traded <= 0:
        return None
    traded_at = datetime.fromtimestamp(traded, UTC)
    # The previous close is the price less Yahoo's own change for the day.
    # Its regularMarketPreviousClose field is stale on index quotes -- an
    # older session's close on every NSE index measured (October 2026), so
    # Nifty 50 read +2.2% on a +0.55% day -- while the change agrees with
    # the price; the field is only the fallback.
    change = safe_float(quote.get("regularMarketChange"))
    previous = _positive(
        price - change if change is not None else quote.get("regularMarketPreviousClose")
    )

    change_pct = None
    if previous is not None:
        ratio = price / previous
        cap = profile.max_open_gap
        if kind == KIND_STOCK and cap and not (1 / cap <= ratio <= cap):
            # A unit change, not a move; see the module docstring.
            logger.info("Change for %s withheld: %.4f of the previous close", symbol, ratio)
        else:
            change_pct = round_half_up((ratio - 1) * 100, 4)

    volume = safe_float(quote.get("regularMarketVolume"))
    return {
        "symbol": symbol,
        "kind": kind,
        "price": price,
        "previous_close": previous,
        "change_pct": change_pct,
        "day_high": _positive(quote.get("regularMarketDayHigh")),
        "day_low": _positive(quote.get("regularMarketDayLow")),
        "volume": int(volume) if volume is not None and volume >= 0 else None,
        "traded_at": traded_at.isoformat(timespec="seconds"),
        "session": traded_at.astimezone(ZoneInfo(profile.timezone)).date().isoformat(),
        "fetched_at": fetched_at,
    }


def member_rows(profile: MarketProfile, fetch: MembersFetcher) -> list[dict[str, Any]] | None:
    """Every tracked index's constituents, or None if any list failed.

    All or nothing: replacing the table with a partial set would delete the
    lists that failed to download.
    """
    rows: list[dict[str, Any]] = []
    for position, index in enumerate(profile.live_indices):
        try:
            members = fetch(index.members_source)
        except Exception as exc:  # noqa: BLE001 -- keep yesterday's lists instead
            logger.warning("Constituents of %s unavailable: %s", index.label, exc)
            return None
        if not members:
            logger.warning("Constituents of %s came back empty", index.label)
            return None
        rows.extend(
            {"index_name": index.label, "position": position, "symbol": symbol, "company": company}
            for symbol, company in members
        )
    return rows


def members_due(refreshed_at: str | None, now: datetime) -> bool:
    if not refreshed_at:
        return True
    try:
        stamp = datetime.fromisoformat(refreshed_at.replace("Z", "+00:00"))
    except ValueError:
        return True
    return now - stamp > MEMBERS_MAX_AGE


def run(
    repo,
    profile: MarketProfile,
    *,
    now: datetime,
    fetch_quotes: QuoteFetcher = yahoo_quotes,
    fetch_members: MembersFetcher = index_members.fetch,
    dry_run: bool = False,
    force: bool = False,
    refresh_members: bool = False,
    fetch_holidays: Callable[[], dict[str, Any] | None] = fetch_nse_holidays,
    fetch_intraday: IntradayFetcher | None = None,
    fetch_index_levels: IndexLevelFetcher | None = None,
    fetch_index_chart: ChartFetcher = nse_chart,
) -> dict[str, Any]:
    """Refresh one market's quotes. Returns a summary for the log and tests.

    ``fetch_intraday`` (main passes ``yahoo_intraday``) also publishes today's
    line of each headline index; None leaves it out. ``fetch_index_levels``
    (main passes ``nse_index_levels`` on NSE) supplies index levels before Yahoo.
    """
    entry = todays_calendar_entry(repo, profile, now, fetch_holidays, dry_run)
    if not force and not in_session(now, profile, entry):
        logger.info("Outside the %s session; nothing to do", profile.code)
        return {"status": "outside_session"}

    fresh_members: list[dict[str, Any]] | None = None
    if profile.live_indices and (
        refresh_members or members_due(repo.index_members_refreshed_at(), now)
    ):
        fresh_members = member_rows(profile, fetch_members)
        if fresh_members and not dry_run:
            written = repo.replace_index_members(fresh_members)
            logger.info("Stored %d index constituents", written)

    # Listed IPOs too: the IPOs page shows their price now, weeks before the snapshot has them.
    screened = set(repo.latest_snapshot_symbols())
    symbols = screened | set(repo.index_member_symbols()) | set(repo.listed_ipo_symbols())
    symbols |= {row["symbol"] for row in fresh_members or []}
    stock_tickers = {ticker_for(symbol, profile): symbol for symbol in sorted(symbols)}
    index_tickers = {
        index.quote_symbol: index.label for index in profile.live_indices if index.quote_symbol
    }
    # The Market page's index charts draw today's level too. Their labels are
    # the names the charts already carry, so a chart finds its quote by name.
    for ticker, label in profile.headline_indices:
        index_tickers.setdefault(ticker, label)

    fetched_at = now.astimezone(UTC).isoformat(timespec="seconds")
    rows: list[dict[str, Any]] = []
    if fetch_index_levels is not None:
        # Labels last: a tracked index's page asks by its label, not the archive's spelling.
        names = [*repo.index_bar_names(), *(index.label for index in profile.live_indices), *index_tickers.values()]
        index_levels = fetch_index_levels()
        rows = nse_index_rows(index_levels, names, profile, fetched_at)
        covered = {row["symbol"] for row in rows}
        index_tickers = {ticker: label for ticker, label in index_tickers.items() if label not in covered}
    nse_indices = len(rows)
    quotes = fetch_quotes([*stock_tickers, *index_tickers])

    for tickers, kind in ((stock_tickers, KIND_STOCK), (index_tickers, KIND_INDEX)):
        for ticker, symbol in tickers.items():
            quote = quotes.get(ticker)
            row = quote_row(symbol, quote, profile, kind, fetched_at) if quote else None
            if row:
                rows.append(row)

    stocks = [row for row in rows if row["kind"] == KIND_STOCK]
    today = now.astimezone(ZoneInfo(profile.timezone)).date().isoformat()
    newest = max((row["session"] for row in stocks), default=None)
    summary: dict[str, Any] = {
        "status": "written",
        "requested": len(stock_tickers),
        "quoted": len(stocks),
        "indices": len(rows) - len(stocks),
        "nse_indices": nse_indices,
        "traded_today": sum(row["session"] == today for row in stocks),
        "change_withheld": sum(
            row["change_pct"] is None and row["previous_close"] is not None for row in stocks
        ),
        "session": newest,
    }
    if newest != today and not force:
        # A holiday, or a run in the margin before the first trade.
        summary["status"] = "no_session_today"
        logger.info("No %s quote is from %s; nothing written: %s", profile.code, today, summary)
        return summary

    if dry_run:
        summary["status"] = "dry_run"
    else:
        repo.upsert_live_quotes(rows)
        fire_watch_alerts(repo)
        cutoff = (now - PRUNE_AFTER).astimezone(UTC).isoformat(timespec="seconds")
        repo.prune_live_quotes(cutoff)
        repo.put_live_quotes_object(rows, cutoff)
        publish_live_sectors(repo, stocks)
        publish_live_market(repo, screened)
        publish_live_breadth(repo)
        if fetch_intraday is not None:
            publish_intraday(repo, profile, fetch_intraday, today)
        if nse_indices:
            index_rows = [row for row in rows if row["kind"] == KIND_INDEX]
            publish_index_days(repo, index_rows, today, lambda names: whole_day(names, index_levels, today, fetch_index_chart, profile))
    logger.info("Live quotes for %s: %s", profile.code, summary)
    if stock_tickers and len(stocks) < MIN_COVERAGE * len(stock_tickers):
        summary["status"] = "low_coverage"
    return summary


def publish_live_sectors(repo, stocks: list[dict[str, Any]]) -> None:
    """``live/{MARKET}/sectors.json`` and ``industries.json`` from this run's quotes (workers/sectors.py). Never fails the run."""
    from workers.industries import live_weights
    from workers.sectors import live_sector_changes

    weights = repo.sector_weights()
    if not weights:
        return
    quotes = {row["symbol"]: row for row in stocks}
    try:
        repo.put_live_sectors_object(live_sector_changes(weights, quotes))
    except Exception as exc:  # noqa: BLE001 -- a reading aid must not cost the quotes
        logger.warning("Live sectors not written: %s", exc)
    try:
        directory = repo.industry_directory()
        if directory:
            repo.put_live_industries_object(live_sector_changes(live_weights(directory, weights), quotes))
    except Exception as exc:  # noqa: BLE001 -- as above
        logger.warning("Live industries not written: %s", exc)


def fire_watch_alerts(repo) -> None:
    """The viewers' price alerts, checked against the quotes just stored: one statement in the
    database, nothing read back. Never fails the run (the schema may not be applied yet)."""
    try:
        repo.fire_watch_alerts()
    except Exception as exc:  # noqa: BLE001 -- an alert must not cost the quotes
        logger.warning("Price alerts not checked: %s", exc)


def publish_live_market(repo, screened: set[str]) -> None:
    """``live/{MARKET}/market.json``: ``live_market()``'s movers by index, asked once per
    run, so Home and the Market page read one small object instead of each view running
    the function (1.4-2.3 s from India). Every viewer reads it, so it carries no rating.
    ``rated`` (the row opens a stock page) is set from ``screened``, the latest run's symbols, and
    the name from its snapshot row: the function reads the run through a view that shows the
    worker, who is no signed-in viewer, no row, so its own answer rates no stock and names one
    only from its index's list, which in the US has no names. Never fails the run."""
    try:
        answer = repo.live_market(LIVE_MOVERS_LIMIT)
        if isinstance(answer, dict) and answer.get("indices"):
            movers = [
                mover for index in answer["indices"] for mover in [*(index.get("gainers") or []), *(index.get("losers") or [])]
            ]
            names = repo.company_names(sorted({mover["symbol"] for mover in movers}))
            for mover in movers:
                mover["rated"] = mover["symbol"] in screened
                mover["company"] = names.get(mover["symbol"]) or mover.get("company")
            repo.put_live_market_object(answer)
    except Exception as exc:  # noqa: BLE001 -- a reading aid must not cost the quotes
        logger.warning("Live movers not written: %s", exc)


def publish_live_breadth(repo) -> None:
    """``live/{MARKET}/breadth.json``: the whole market's live counts, worked out once per run rather than on
    every visit (0.8 s of Home, 28 Dec 2026). Never fails the run."""
    try:
        answer = repo.live_breadth()
        if isinstance(answer, dict) and answer.get("session"):
            repo.put_live_breadth_object(answer)
    except Exception as exc:  # noqa: BLE001 -- a reading aid must not cost the quotes
        logger.warning("Live breadth not written: %s", exc)


def publish_intraday(repo, profile: MarketProfile, fetch: IntradayFetcher, session: str) -> None:
    """``live/{MARKET}/intraday.json``: today's line of each index the vendor serves, under the
    name the home page's tiles carry. Rebuilt whole each run, so a missed run leaves
    no gap. Never fails the run."""
    try:
        charted = profile.charted_indices
        series = fetch(list(charted))
        rows = [{"name": label, **series[ticker]} for ticker, label in charted.items() if ticker in series]
        if rows:
            repo.put_live_intraday_object(rows, session)
    except Exception as exc:  # noqa: BLE001 -- a reading aid must not cost the quotes
        logger.warning("Intraday lines not written: %s", exc)


def publish_index_days(
    repo, rows: list[dict[str, Any]], session: str, fill: Callable[[list[str]], Day | None] = lambda names: None
) -> None:
    """``live/{MARKET}/index-days.json``: today's line of every index, one level a run, for the
    Indices page. This run's levels are added to the object's; a day that starts late or skips
    runs is first read whole from the exchange (``fill``, workers/index_days.py). The vendor's
    line (``publish_intraday``) stands where there is one. Never fails the run."""
    try:
        last = repo.live_index_days_object() or {}
        levels = {
            index_slug(row["symbol"]): (int(datetime.fromisoformat(row["traded_at"]).timestamp()), row["price"])
            for row in rows
            if row["session"] == session
        }
        if not levels:
            return
        day = last if last.get("session") == session else {}
        times, lines = add_levels(day, levels)
        if has_hole(times, session, resolve_market(NSE)):
            whole = fill([row["symbol"] for row in rows])
            if whole:
                times, lines = add_levels({"t": whole[0], "c": whole[1]}, levels)
        repo.put_live_index_days_object(times, lines, session)
    except Exception as exc:  # noqa: BLE001 -- a reading aid must not cost the quotes
        logger.warning("Index day lines not written: %s", exc)


def add_levels(
    last: dict[str, Any], levels: dict[str, tuple[int, float]]
) -> tuple[list[int], dict[str, list[float | None]]]:
    """The day's times and each index's level at them, with this run's ``{slug: (time, level)}`` as
    the last. One time holds the whole run; a run no later than the last one replaces it, and an
    index absent from a run is null there."""
    at = max(time for time, _ in levels.values())
    times = [time for time in last.get("t") or [] if time < at]
    before = last.get("c") or {}
    blank = [None] * len(times)
    return [*times, at], {
        slug: [*(before.get(slug) or blank)[: len(times)], levels[slug][1] if slug in levels else None]
        for slug in {**before, **levels}
    }


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--market", default="NSE")
    parser.add_argument("--dry-run", action="store_true", help="fetch without writing")
    parser.add_argument(
        "--force", action="store_true", help="run outside the session and on a holiday"
    )
    parser.add_argument(
        "--refresh-members", action="store_true", help="re-read index constituents now"
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    profile = resolve_market(args.market)

    from storage.dashboard_repository import DashboardRepository

    summary = run(
        DashboardRepository.from_environment(profile.code),
        profile,
        now=datetime.now(UTC),
        dry_run=args.dry_run,
        force=args.force,
        refresh_members=args.refresh_members,
        fetch_intraday=yahoo_intraday,
        fetch_index_levels=nse_index_levels if profile.code == "NSE" else None,
    )
    if summary["status"] == "low_coverage":
        logger.error("Fewer than %.0f%% of symbols were quoted", MIN_COVERAGE * 100)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
