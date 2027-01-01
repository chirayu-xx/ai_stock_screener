"""Intraday quotes for display.

What must hold: the worker does nothing outside the session or on a holiday,
a change of unit is never published as a move, one failed constituent list
never wipes the others, and a vendor outage fails the run instead of
quietly leaving prices stale.
"""

import unittest
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest import mock

from screener.index_members import parse_nse_index_csv
from screener.market_calendar import calendar_rows, parse_nse_holidays
from screener.markets import resolve as resolve_market
from screener.numeric import round_half_up
from storage.dashboard_repository import DashboardRepository
from workers.live_quotes import (
    add_levels,
    in_session,
    intraday_series,
    member_rows,
    members_due,
    nse_index_rows,
    publish_index_days,
    quote_row,
    run,
    yahoo_intraday,
    yahoo_quotes,
)

NSE = resolve_market("NSE")
US = resolve_market("US")

# 11:45 IST on a Friday.
IN_SESSION = datetime(2026, 10, 16, 6, 15, tzinfo=UTC)
# 11:44 IST that day, as a vendor epoch.
TRADED = int(datetime(2026, 10, 16, 6, 14, tzinfo=UTC).timestamp())
FETCHED = "2026-10-16T06:15:00+00:00"


def quote(price, previous=100.0, traded=TRADED, **extra):
    return {
        "regularMarketPrice": price,
        "regularMarketPreviousClose": previous,
        "regularMarketTime": traded,
        **extra,
    }


def must_not_fetch(*args):
    raise AssertionError("must not fetch")


class FakeRepo:
    def __init__(self, snapshot=(), members=(), refreshed_at="2026-10-16T03:00:00+00:00"):
        self.snapshot = list(snapshot)
        self.members = list(members)
        self.refreshed_at = refreshed_at
        self.quotes = None
        self.replaced = None
        self.pruned = None

    def index_members_refreshed_at(self):
        return self.refreshed_at

    def latest_snapshot_symbols(self):
        return self.snapshot

    def index_member_symbols(self):
        return self.members

    ipos = ()

    def listed_ipo_symbols(self):
        return list(self.ipos)

    def replace_index_members(self, rows):
        self.replaced = rows
        return len(rows)

    def upsert_live_quotes(self, rows):
        self.quotes = rows
        return len(rows)

    alerts = None

    def fire_watch_alerts(self):
        if self.alerts:
            raise self.alerts
        # What was stored when the alerts were checked: they compare with the table.
        self.checked_against = self.quotes

    def put_live_quotes_object(self, rows, before):
        self.quote_objects = getattr(self, "quote_objects", 0) + 1

    def prune_live_quotes(self, before):
        self.pruned = before

    weights = None
    live_sectors = None

    def sector_weights(self):
        return self.weights

    def put_live_sectors_object(self, rows):
        self.live_sectors = rows

    industries = None
    live_industries = None

    def industry_directory(self):
        return self.industries

    def put_live_industries_object(self, rows):
        self.live_industries = rows

    movers = None
    live_movers = None
    names = {}

    def company_names(self, symbols):
        return {symbol: self.names[symbol] for symbol in symbols if symbol in self.names}

    def live_market(self, limit):
        if isinstance(self.movers, Exception):
            raise self.movers
        return self.movers

    def put_live_market_object(self, answer):
        self.live_movers = answer

    breadth = None
    live_breadth_object = None

    def live_breadth(self):
        if isinstance(self.breadth, Exception):
            raise self.breadth
        return self.breadth

    def put_live_breadth_object(self, answer):
        self.live_breadth_object = answer

    bar_names = ()

    def index_bar_names(self):
        return list(self.bar_names)

    intraday = None

    def put_live_intraday_object(self, rows, session):
        self.intraday = (session, rows)

    index_days = None

    def live_index_days_object(self):
        return self.index_days

    def put_live_index_days_object(self, times, lines, session):
        self.index_days = {"session": session, "t": times, "c": lines}


def fetcher(quotes):
    requested = []

    def fetch(tickers):
        requested.extend(tickers)
        return quotes

    return fetch, requested


class SessionTests(unittest.TestCase):
    def test_session_hours_with_margin(self):
        def at(hour, minute, day=16):
            # IST is UTC+5:30.
            return datetime(2026, 10, day, hour, minute, tzinfo=UTC)

        self.assertFalse(in_session(at(3, 30), NSE))  # 09:00 IST
        self.assertTrue(in_session(at(3, 35), NSE))  # 09:05, the pre-open margin
        self.assertTrue(in_session(IN_SESSION, NSE))
        self.assertTrue(in_session(at(10, 10), NSE))  # 15:40, the closing margin
        self.assertFalse(in_session(at(10, 15), NSE))  # 15:45
        self.assertFalse(in_session(at(6, 15, day=17), NSE))  # a Saturday

    def test_each_market_in_its_own_clock(self):
        # 11:45 IST is 02:15 in New York.
        self.assertFalse(in_session(IN_SESSION, US))
        self.assertTrue(in_session(datetime(2026, 10, 16, 15, 0, tzinfo=UTC), US))


MUHURAT = {"day": "2026-11-08", "kind": "special_session", "reason": "Muhurat trading", "session_open": "14:20", "session_close": "15:30"}
HOLIDAY = {"day": "2026-10-16", "kind": "holiday", "reason": "Test holiday", "session_open": None, "session_close": None}
# 14:30 IST on Sunday 8 November 2026.
SUNDAY_MUHURAT = datetime(2026, 11, 8, 9, 0, tzinfo=UTC)


class CalendarTests(unittest.TestCase):
    def test_special_session_runs_on_a_sunday_in_its_own_hours(self):
        self.assertFalse(in_session(SUNDAY_MUHURAT, NSE))
        self.assertTrue(in_session(SUNDAY_MUHURAT, NSE, MUHURAT))
        self.assertFalse(in_session(datetime(2026, 11, 8, 4, 0, tzinfo=UTC), NSE, MUHURAT))  # 09:30, normal hours do not apply

    def test_a_holiday_is_out_of_session_and_fetches_nothing(self):
        self.assertFalse(in_session(IN_SESSION, NSE, HOLIDAY))
        repo = FakeRepo(snapshot=["AAA"])
        repo.market_calendar = lambda since: [HOLIDAY]
        repo.market_calendar_refreshed_at = lambda: FETCHED
        self.assertEqual(run(repo, NSE, now=IN_SESSION, fetch_quotes=must_not_fetch)["status"], "outside_session")

    def test_a_missing_calendar_keeps_the_weekday_rule(self):
        self.assertEqual(run(FakeRepo(snapshot=["AAA"]), NSE, now=SUNDAY_MUHURAT, fetch_quotes=must_not_fetch)["status"], "outside_session")

    def test_a_stale_calendar_is_rebuilt_and_a_failed_feed_leaves_it_alone(self):
        repo = FakeRepo(snapshot=["AAA"])
        repo.market_calendar = lambda since: []
        repo.market_calendar_refreshed_at = lambda: None
        written = []
        repo.replace_market_calendar = written.append
        run(repo, NSE, now=SUNDAY_MUHURAT, fetch_quotes=lambda t: {}, fetch_holidays=lambda: None)
        self.assertEqual(written, [])  # no feed, no rebuild: it would drop the holidays
        for unusable in ({"message": "error"}, {"CM": []}):  # a feed with no holiday is a failed feed
            run(repo, NSE, now=SUNDAY_MUHURAT, fetch_quotes=lambda t: {}, fetch_holidays=lambda unusable=unusable: unusable)
        self.assertEqual(written, [])
        good = {"CM": [{"tradingDate": "24-Nov-2026", "description": "Guru Nanak"}]}
        run(repo, NSE, now=SUNDAY_MUHURAT, fetch_quotes=lambda t: {}, fetch_holidays=lambda: good)
        self.assertEqual([r["day"] for r in written[0]], ["2026-11-08", "2026-11-24"])

    def test_a_fresh_stamp_means_no_fetch_even_with_no_future_rows(self):
        repo = FakeRepo(snapshot=["AAA"])
        repo.market_calendar = lambda since: []
        repo.market_calendar_refreshed_at = lambda: "2026-11-08T08:00:00+00:00"
        fetched = []  # not must_not_fetch: the calendar step swallows every exception
        run(repo, NSE, now=SUNDAY_MUHURAT, fetch_quotes=lambda t: {}, fetch_holidays=lambda: fetched.append(1))
        self.assertEqual(fetched, [])

    def test_replace_posts_before_it_deletes_and_does_nothing_for_no_rows(self):
        calls = []
        repo = DashboardRepository.__new__(DashboardRepository)
        repo.market = "NSE"
        repo._request = lambda method, path, **kw: calls.append(method)
        self.assertEqual(repo.replace_market_calendar([]), 0)
        self.assertEqual(calls, [])
        repo.replace_market_calendar([MUHURAT])
        self.assertEqual(calls, ["POST", "DELETE"])

    def test_nse_list_keeps_weekday_holidays_and_the_special_session_wins_its_day(self):
        payload = {"CM": [
            {"tradingDate": "24-Nov-2026", "description": "Prakash Gurpurb Sri Guru Nanak Dev"},
            {"tradingDate": "08-Nov-2026", "description": "Diwali Laxmi Pujan*"},
            {"tradingDate": "15-Feb-2026", "description": "Mahashivratri"},
        ]}
        self.assertEqual([r["day"] for r in parse_nse_holidays(payload)], ["2026-11-24"])  # the Sundays are not holidays
        kinds = {r["day"]: r["kind"] for r in calendar_rows("NSE", payload)}
        self.assertEqual(kinds, {"2026-11-08": "special_session", "2026-11-24": "holiday"})
        self.assertIn("2026-11-26", {r["day"] for r in calendar_rows("US")})


class QuoteRowTests(unittest.TestCase):
    def test_row_from_a_quote(self):
        extra = {"regularMarketDayHigh": 102, "regularMarketDayLow": 99.5, "regularMarketVolume": 1234}
        row = quote_row("AAA", quote(101.5, **extra), NSE, "stock", FETCHED)
        self.assertEqual(row["price"], 101.5)
        self.assertEqual(row["change_pct"], 1.5)
        self.assertEqual(row["day_high"], 102)
        self.assertEqual(row["volume"], 1234)
        self.assertEqual(row["traded_at"], "2026-10-16T06:14:00+00:00")
        self.assertEqual(row["session"], "2026-10-16")
        self.assertEqual(row["fetched_at"], FETCHED)

    def test_session_is_the_exchange_date(self):
        # 23:00 UTC is already the next morning in India.
        late = int(datetime(2026, 10, 15, 23, 0, tzinfo=UTC).timestamp())
        row = quote_row("AAA", quote(100, traded=late), NSE, "stock", FETCHED)
        self.assertEqual(row["session"], "2026-10-16")

    def test_no_price_no_row(self):
        for bad in (None, 0, -1, "n/a", float("nan")):
            self.assertIsNone(quote_row("AAA", quote(bad), NSE, "stock", FETCHED), bad)
        self.assertIsNone(quote_row("AAA", quote(100, traded=None), NSE, "stock", FETCHED))

    def test_previous_close_from_the_days_change_not_the_stale_field(self):
        # The index shape: the field names an older close, the change is right.
        stale = quote(23124.05, previous=22622.7, regularMarketChange=126.7)
        row = quote_row("Index", stale, NSE, "index", FETCHED)
        self.assertEqual(row["previous_close"], 22997.35)
        self.assertEqual(row["change_pct"], round_half_up((23124.05 / 22997.35 - 1) * 100, 4))

    def test_missing_previous_close_keeps_the_price(self):
        row = quote_row("AAA", quote(100, previous=None), NSE, "stock", FETCHED)
        self.assertEqual(row["price"], 100)
        self.assertIsNone(row["change_pct"])

    def test_change_past_the_auction_cap_is_withheld(self):
        # Half the previous close on NSE: a split's ex-date, not a trade.
        split = quote_row("AAA", quote(50, previous=100), NSE, "stock", FETCHED)
        self.assertEqual(split["price"], 50)
        self.assertIsNone(split["change_pct"])
        # Within the cap it is a move.
        capped = quote_row("AAA", quote(120, previous=100), NSE, "stock", FETCHED)
        self.assertEqual(capped["change_pct"], 20)

    def test_uncapped_market_publishes_any_move(self):
        row = quote_row("AAA", quote(50, previous=100), US, "stock", FETCHED)
        self.assertEqual(row["change_pct"], -50)

    def test_an_index_is_never_capped(self):
        row = quote_row("Index", quote(50, previous=100), NSE, "index", FETCHED)
        self.assertEqual(row["change_pct"], -50)


class FetchTests(unittest.TestCase):
    def test_batches_and_a_failed_batch(self):
        calls = []

        class Response:
            def __init__(self, symbols):
                self.symbols = symbols

            def raise_for_status(self):
                if "C.NS" in self.symbols:
                    raise RuntimeError("503")

            def json(self):
                return {"quoteResponse": {"result": [{"symbol": s} for s in self.symbols]}}

        def get(url, params, timeout):
            symbols = params["symbols"].split(",")
            calls.append(symbols)
            return Response(symbols)

        with mock.patch("workers.live_quotes.time.sleep"):
            quotes = yahoo_quotes(["A.NS", "B.NS", "C.NS"], batch_size=2, get=get)
        self.assertEqual(sorted(quotes), ["A.NS", "B.NS"])
        # The failing batch is retried once, then skipped.
        self.assertEqual(calls, [["A.NS", "B.NS"], ["C.NS"], ["C.NS"]])


class MembersTests(unittest.TestCase):
    def test_parse_nse_constituent_file(self):
        text = (
            "﻿Company Name,Industry, Symbol ,Series,ISIN Code\n"
            "Alpha Ltd.,Services,AAA,EQ,INE000A01010\n"
            ",,,,\n"
            "Alpha Ltd.,Services,AAA,EQ,INE000A01010\n"
            "Beta Ltd.,Metals,bbb,EQ,INE000B01010\n"
        )
        self.assertEqual(parse_nse_index_csv(text), [("AAA", "Alpha Ltd."), ("BBB", "Beta Ltd.")])

    def test_rows_in_display_order(self):
        profile = SimpleNamespace(
            live_indices=(
                SimpleNamespace(label="First", members_source="x:first"),
                SimpleNamespace(label="Second", members_source="x:second"),
            )
        )
        rows = member_rows(profile, lambda source: [(source.upper(), None)])
        self.assertEqual(
            [(row["index_name"], row["position"], row["symbol"]) for row in rows],
            [("First", 0, "X:FIRST"), ("Second", 1, "X:SECOND")],
        )

    def test_one_failed_list_keeps_all_of_yesterdays(self):
        profile = SimpleNamespace(
            live_indices=(
                SimpleNamespace(label="First", members_source="first"),
                SimpleNamespace(label="Second", members_source="second"),
            )
        )

        def fetch(source):
            if source == "second":
                raise OSError("timeout")
            return [("AAA", None)]

        self.assertIsNone(member_rows(profile, fetch))
        self.assertIsNone(member_rows(profile, lambda source: []))

    def test_refresh_due_once_a_day(self):
        self.assertTrue(members_due(None, IN_SESSION))
        self.assertTrue(members_due("garbage", IN_SESSION))
        self.assertTrue(members_due("2026-10-15T06:00:00Z", IN_SESSION))
        self.assertFalse(members_due("2026-10-16T03:00:00+00:00", IN_SESSION))


class RunTests(unittest.TestCase):
    def test_outside_the_session_fetches_nothing(self):
        repo = FakeRepo(snapshot=["AAA"])
        evening = datetime(2026, 10, 16, 12, 0, tzinfo=UTC)
        summary = run(repo, NSE, now=evening, fetch_quotes=must_not_fetch)
        self.assertEqual(summary["status"], "outside_session")
        self.assertIsNone(repo.quotes)

    def test_writes_stocks_and_index_levels(self):
        repo = FakeRepo(snapshot=["AAA"], members=["AAA", "BBB"])
        fetch, requested = fetcher(
            {"AAA.NS": quote(101), "BBB.NS": quote(99), "^NSEI": quote(25000, previous=24900)}
        )
        summary = run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch, fetch_members=must_not_fetch)
        self.assertEqual(summary["status"], "written")
        self.assertEqual((summary["requested"], summary["quoted"], summary["indices"]), (2, 2, 1))
        self.assertIn("AAA.NS", requested)
        self.assertIn("^NSEI", requested)
        by_symbol = {row["symbol"]: row for row in repo.quotes}
        self.assertEqual(by_symbol["Nifty 50"]["kind"], "index")
        self.assertEqual(by_symbol["BBB"]["change_pct"], -1)
        self.assertEqual(repo.pruned, "2026-10-09T06:15:00+00:00")
        self.assertIsNone(repo.live_sectors)  # no weights published yet: nothing written

    def test_a_listed_ipo_not_yet_in_the_snapshot_is_quoted(self):
        repo = FakeRepo(snapshot=["AAA"])
        repo.ipos = ["VPFL"]
        fetch, requested = fetcher({"AAA.NS": quote(101), "VPFL.NS": quote(88)})
        run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch, fetch_members=must_not_fetch)
        self.assertIn("VPFL.NS", requested)
        self.assertEqual({row["symbol"]: row["price"] for row in repo.quotes}["VPFL"], 88)

    def test_writes_each_sectors_live_change(self):
        repo = FakeRepo(snapshot=["AAA", "BBB"])
        repo.weights = {"energy": {"last_session": "2026-10-15", "members": [["AAA", 3.0], ["BBB", 1.0]]}}
        fetch, _ = fetcher({"AAA.NS": quote(101), "BBB.NS": quote(99)})
        run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch, fetch_members=must_not_fetch)
        self.assertEqual([(row["slug"], row["d1"], row["traded"]) for row in repo.live_sectors], [("energy", 0.5, 2)])
        self.assertIsNone(repo.live_industries)  # no industries published yet: nothing written

    def test_writes_each_industrys_live_change(self):
        # 28 Dec 2026: the evening build ends on the last screener run, so the menu showed Thursday's industries on Monday.
        repo = FakeRepo(snapshot=["AAA", "BBB"])
        repo.weights = {"energy": {"last_session": "2026-10-15", "members": [["AAA", 3.0], ["BBB", 1.0]]}}
        repo.industries = {"last_session": "2026-10-15", "industries": [{"slug": "gas", "m": ["AAA", "BBB"]}, {"slug": "coal", "m": ["BBB"]}]}
        fetch, _ = fetcher({"AAA.NS": quote(101), "BBB.NS": quote(99)})
        run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch, fetch_members=must_not_fetch)
        self.assertEqual([(row["slug"], row["d1"]) for row in repo.live_industries], [("gas", 0.5), ("coal", -1.0)])

    def test_checks_price_alerts_against_the_quotes_it_stored(self):
        repo = FakeRepo(snapshot=["AAA"])
        fetch, _ = fetcher({"AAA.NS": quote(101)})
        run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch, fetch_members=must_not_fetch)
        self.assertEqual([row["symbol"] for row in repo.checked_against], ["AAA"])

    def test_a_failed_alert_check_does_not_cost_the_quotes(self):
        repo = FakeRepo(snapshot=["AAA"])
        repo.alerts = RuntimeError("function fire_watch_alerts does not exist")
        fetch, _ = fetcher({"AAA.NS": quote(101)})
        self.assertEqual(run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch, fetch_members=must_not_fetch)["status"], "written")
        self.assertIsNotNone(repo.pruned)

    def test_stores_the_live_movers_once_per_run(self):
        repo = FakeRepo(snapshot=["AAA"])
        repo.movers = {"session": "2026-10-16", "indices": [{"name": "Nifty 50", "gainers": [], "losers": []}]}
        fetch, _ = fetcher({"AAA.NS": quote(101)})
        run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch, fetch_members=must_not_fetch)
        self.assertEqual(repo.live_movers, repo.movers)

    def test_a_live_mover_is_rated_when_the_latest_run_has_it(self):
        # The function answers false for every stock when the worker asks (28 Dec 2026: 0 of 132),
        # which left Home's movers and tape with no links.
        repo = FakeRepo(snapshot=["AAA", "BBB"])
        mover = lambda symbol: {"symbol": symbol, "price": 1, "change_pct": 1, "rated": False}  # noqa: E731
        repo.movers = {
            "session": "2026-10-16",
            "indices": [{"name": "Nifty 50", "gainers": [mover("AAA"), mover("NOPAGE")], "losers": [mover("BBB")]}],
        }
        fetch, _ = fetcher({"AAA.NS": quote(101), "BBB.NS": quote(99)})
        run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch, fetch_members=must_not_fetch)
        index = repo.live_movers["indices"][0]
        self.assertEqual([row["rated"] for row in index["gainers"] + index["losers"]], [True, False, True])

    def test_a_live_mover_is_named_by_the_run_else_by_its_index(self):
        # The US index lists hold no names: 80 of 80 US movers read "—" on Home (28 Dec 2026).
        repo = FakeRepo(snapshot=["AAA"])
        repo.names = {"AAA": "Alpha Inc.", "BBB": "Beta Inc."}
        mover = lambda symbol, company: {"symbol": symbol, "price": 1, "change_pct": 1, "company": company}  # noqa: E731
        repo.movers = {
            "session": "2026-10-16",
            "indices": [{"name": "S&P 500", "gainers": [mover("AAA", None), mover("CCC", "Gamma Ltd.")], "losers": [mover("BBB", "Beta")]}],
        }
        fetch, _ = fetcher({"AAA.NS": quote(101)})
        run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch, fetch_members=must_not_fetch)
        index = repo.live_movers["indices"][0]
        self.assertEqual([row["company"] for row in index["gainers"] + index["losers"]], ["Alpha Inc.", "Gamma Ltd.", "Beta Inc."])

    def test_stores_the_live_breadth_once_per_run_and_never_fails_it(self):
        for breadth, stored in (({"session": "2026-10-16", "counts": {"e50": 3}}, True), ({"session": None}, False), (RuntimeError("slow"), False)):
            repo = FakeRepo(snapshot=["AAA"])
            repo.breadth = breadth
            fetch, _ = fetcher({"AAA.NS": quote(101)})
            summary = run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch, fetch_members=must_not_fetch)
            self.assertEqual(summary["status"], "written")
            self.assertEqual(repo.live_breadth_object, breadth if stored else None)

    def test_a_failing_movers_read_still_writes_the_quotes(self):
        repo = FakeRepo(snapshot=["AAA"])
        repo.movers = RuntimeError("function timed out")
        fetch, _ = fetcher({"AAA.NS": quote(101)})
        summary = run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch, fetch_members=must_not_fetch)
        self.assertEqual(summary["status"], "written")
        self.assertIsNone(repo.live_movers)

    def test_no_movers_object_without_indices(self):
        repo = FakeRepo(snapshot=["AAA"])
        repo.movers = {"session": None, "indices": []}
        fetch, _ = fetcher({"AAA.NS": quote(101)})
        run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch, fetch_members=must_not_fetch)
        self.assertIsNone(repo.live_movers)

    def test_charted_indices_are_quoted_without_a_movers_list(self):
        # The Nasdaq Composite and Russell 2000 have no movers list, but the
        # US Market page charts them.
        ten_am_et = datetime(2026, 10, 16, 14, 0, tzinfo=UTC)
        traded = int(datetime(2026, 10, 16, 13, 59, tzinfo=UTC).timestamp())
        levels = {ticker: quote(5000, previous=4990, traded=traded) for ticker, _ in US.headline_indices}
        fetch, requested = fetcher({"AAA": quote(101, traded=traded), **levels})
        summary = run(FakeRepo(snapshot=["AAA"]), US, now=ten_am_et, fetch_quotes=fetch)
        self.assertEqual(summary["indices"], len(US.headline_indices))
        for ticker, _ in US.headline_indices:
            self.assertIn(ticker, requested)

    def test_a_charted_index_with_a_movers_list_is_asked_for_once(self):
        fetch, requested = fetcher({"AAA.NS": quote(101)})
        run(FakeRepo(snapshot=["AAA"]), NSE, now=IN_SESSION, fetch_quotes=fetch, fetch_members=must_not_fetch)
        self.assertEqual(requested.count("^NSEI"), 1)
        charted = {label for _, label in NSE.headline_indices}
        self.assertLessEqual(charted, {index.label for index in NSE.live_indices})

    def test_holiday_writes_nothing(self):
        yesterday = int(datetime(2026, 10, 15, 10, 0, tzinfo=UTC).timestamp())
        repo = FakeRepo(snapshot=["AAA"])
        fetch, _ = fetcher({"AAA.NS": quote(101, traded=yesterday)})
        summary = run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch)
        self.assertEqual(summary["status"], "no_session_today")
        self.assertIsNone(repo.quotes)

    def test_stale_constituents_are_refreshed_first(self):
        repo = FakeRepo(snapshot=["AAA"], refreshed_at=None)
        fetch, requested = fetcher({"AAA.NS": quote(101)})
        run(
            repo, NSE, now=IN_SESSION, fetch_quotes=fetch,
            fetch_members=lambda source: [("NEW", "New Ltd")],
        )
        self.assertEqual({row["symbol"] for row in repo.replaced}, {"NEW"})
        self.assertEqual(len({row["index_name"] for row in repo.replaced}), len(NSE.live_indices))
        # A member the screener does not rate is quoted on the same run.
        self.assertIn("NEW.NS", requested)

    def test_dry_run_writes_nothing(self):
        repo = FakeRepo(snapshot=["AAA"], refreshed_at=None)
        fetch, _ = fetcher({"AAA.NS": quote(101)})
        summary = run(
            repo, NSE, now=IN_SESSION, fetch_quotes=fetch,
            fetch_members=lambda source: [("AAA", None)], dry_run=True,
        )
        self.assertEqual(summary["status"], "dry_run")
        self.assertIsNone(repo.quotes)
        self.assertIsNone(repo.replaced)

    def test_vendor_outage_is_a_failure(self):
        repo = FakeRepo(snapshot=["AAA", "BBB", "CCC"])
        fetch, _ = fetcher({"AAA.NS": quote(101)})
        summary = run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch)
        self.assertEqual(summary["status"], "low_coverage")
        # What did arrive is still written.
        self.assertEqual([row["symbol"] for row in repo.quotes], ["AAA"])


if __name__ == "__main__":
    unittest.main()


def chart(stamps, closes, previous=24900.0):
    return {"chart": {"result": [{"meta": {"chartPreviousClose": previous}, "timestamp": stamps, "indicators": {"quote": [{"close": closes}]}}]}}


def all_indices(*levels, timestamp="16-Oct-2026 11:44"):
    """An ``allIndices`` payload: (NSE name, last, previous close) per index."""
    return {
        "timestamp": timestamp,
        "data": [
            {"index": name, "last": last, "previousClose": previous, "high": last + 10, "low": previous - 10}
            for name, last, previous in levels
        ],
    }


class NseIndexTests(unittest.TestCase):
    def test_each_named_index_is_stored_under_its_name_in_exchange_time(self):
        payload = all_indices(("NIFTY 50", 25000, 24900), ("NIFTY AUTO", 101, 100), ("INDIA VIX", 12, 11))
        rows = {row["symbol"]: row for row in nse_index_rows(payload, ["Nifty Auto", "Nifty 50"], NSE, FETCHED)}
        self.assertEqual(sorted(rows), ["Nifty 50", "Nifty Auto"])  # VIX was not asked for
        nifty = rows["Nifty 50"]
        self.assertEqual((nifty["kind"], nifty["price"], nifty["previous_close"]), ("index", 25000, 24900))
        self.assertEqual(nifty["change_pct"], round_half_up((25000 / 24900 - 1) * 100, 4))
        self.assertEqual((nifty["day_high"], nifty["day_low"]), (25010, 24890))
        self.assertEqual(nifty["traded_at"], "2026-10-16T06:14:00+00:00")  # 11:44 IST
        self.assertEqual(nifty["session"], "2026-10-16")

    def test_a_later_name_wins_a_shared_key(self):
        rows = nse_index_rows(all_indices(("NIFTY 50", 25000, 24900)), ["NIFTY 50", "Nifty 50"], NSE, FETCHED)
        self.assertEqual([row["symbol"] for row in rows], ["Nifty 50"])

    def test_an_unusable_payload_is_no_rows(self):
        for payload in (None, {"data": []}, {"timestamp": "yesterday", "data": [{"index": "NIFTY 50", "last": 1}]}, "<html>"):
            self.assertEqual(nse_index_rows(payload, ["Nifty 50"], NSE, FETCHED), [])
        self.assertEqual(nse_index_rows(all_indices(("NIFTY 50", 0, 24900)), ["Nifty 50"], NSE, FETCHED), [])

    def test_nse_levels_replace_yahoos_and_yahoo_covers_the_rest(self):
        repo = FakeRepo(snapshot=["AAA"])
        repo.bar_names = ["Nifty Auto"]
        fetch, requested = fetcher({"AAA.NS": quote(101), "^NSEBANK": quote(50000, previous=49000)})
        payload = all_indices(("NIFTY 50", 25000, 24900), ("NIFTY AUTO", 101, 100))
        summary = run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch, fetch_members=must_not_fetch,
                      fetch_index_levels=lambda: payload)
        self.assertNotIn("^NSEI", requested)
        self.assertIn("^NSEBANK", requested)  # not in this payload
        by_symbol = {row["symbol"]: row for row in repo.quotes}
        self.assertEqual(by_symbol["Nifty 50"]["previous_close"], 24900)
        self.assertEqual(by_symbol["Nifty Auto"]["price"], 101)
        self.assertEqual(by_symbol["Nifty Bank"]["price"], 50000)
        self.assertEqual((summary["nse_indices"], summary["indices"]), (2, 3))

    def test_nse_refusing_leaves_every_index_to_yahoo(self):
        repo = FakeRepo(snapshot=["AAA"])
        fetch, requested = fetcher({"AAA.NS": quote(101), "^NSEI": quote(25000, previous=24900)})
        summary = run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch, fetch_members=must_not_fetch,
                      fetch_index_levels=lambda: None)
        self.assertIn("^NSEI", requested)
        self.assertEqual((summary["nse_indices"], summary["indices"]), (0, 1))


class IntradayTests(unittest.TestCase):
    def test_a_chart_response_becomes_points_with_empty_bars_skipped(self):
        series = intraday_series(chart([100, 400, 700], [25001.234, None, 25010.0]))
        self.assertEqual(series, {"points": [[100, 25001.23], [700, 25010.0]]})

    def test_no_bars_is_no_series(self):
        self.assertIsNone(intraday_series(chart([], [])))
        self.assertIsNone(intraday_series({"chart": {"result": None, "error": {"code": "Not Found"}}}))
        self.assertIsNone(intraday_series(None))

    def test_a_ticker_that_fails_is_left_out(self):
        class Response:
            def __init__(self, payload):
                self.payload = payload

            def raise_for_status(self):
                if self.payload is None:
                    raise RuntimeError("500")

            def json(self):
                return self.payload

        answers = {"^NSEI": chart([100], [25000.0]), "^CRSLDX": None}
        get = lambda url, params, timeout: Response(answers[url.rsplit("/", 1)[1]])  # noqa: E731
        series = yahoo_intraday(["^NSEI", "^CRSLDX"], get=get)
        self.assertEqual(list(series), ["^NSEI"])

    def test_the_run_publishes_each_index_the_vendor_serves_under_its_tile_name(self):
        repo = FakeRepo(snapshot=["AAA"])
        fetch, _ = fetcher({"AAA.NS": quote(101)})
        asked = []

        def intraday(tickers):
            asked.extend(tickers)
            return {"^NSEI": {"points": [[1, 25000.0]]}}

        run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch, fetch_members=must_not_fetch, fetch_intraday=intraday)
        self.assertEqual(asked, list(NSE.charted_indices))
        # Home's tiles take the headline indices, so they stay first.
        self.assertEqual(asked[:4], [ticker for ticker, _ in NSE.headline_indices])
        session, rows = repo.intraday
        self.assertEqual(session, "2026-10-16")
        self.assertEqual(rows, [{"name": "Nifty 50", "points": [[1, 25000.0]]}])

    def test_a_failing_intraday_read_still_writes_the_quotes(self):
        repo = FakeRepo(snapshot=["AAA"])
        fetch, _ = fetcher({"AAA.NS": quote(101)})

        def broken(tickers):
            raise RuntimeError("vendor down")

        summary = run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch, fetch_members=must_not_fetch, fetch_intraday=broken)
        self.assertEqual(summary["status"], "written")
        self.assertIsNone(repo.intraday)

    def test_without_a_fetcher_no_line_is_published(self):
        repo = FakeRepo(snapshot=["AAA"])
        fetch, _ = fetcher({"AAA.NS": quote(101)})
        run(repo, NSE, now=IN_SESSION, fetch_quotes=fetch, fetch_members=must_not_fetch)
        self.assertIsNone(repo.intraday)


class IndexDayTests(unittest.TestCase):
    """Today's line of every index, one level a run (publish_index_days)."""

    def row(self, name, price, at="2026-10-16T05:00:00+00:00", session="2026-10-16"):
        return {"symbol": name, "price": price, "traded_at": at, "session": session}

    def test_each_run_adds_one_level_and_a_missed_index_is_null(self):
        repo = FakeRepo()
        publish_index_days(repo, [self.row("Nifty Auto", 100.0), self.row("Nifty IT", 50.0)], "2026-10-16")
        publish_index_days(repo, [self.row("Nifty Auto", 101.0, "2026-10-16T05:05:00+00:00")], "2026-10-16")
        first = repo.index_days["t"][0]
        self.assertEqual(repo.index_days["t"], [first, first + 300])
        self.assertEqual(repo.index_days["c"], {"nifty-auto": [100.0, 101.0], "nifty-it": [50.0, None]})

    def test_an_index_first_seen_mid_session_is_null_before_it(self):
        times, lines = add_levels({"t": [1, 2], "c": {"a": [5.0, 6.0]}}, {"a": (3, 7.0), "b": (3, 9.0)})
        self.assertEqual(times, [1, 2, 3])
        self.assertEqual(lines, {"a": [5.0, 6.0, 7.0], "b": [None, None, 9.0]})

    def test_the_same_trade_time_replaces_the_last_level(self):
        self.assertEqual(add_levels({"t": [1, 2], "c": {"a": [5.0, 6.0]}}, {"a": (2, 6.5)}), ([1, 2], {"a": [5.0, 6.5]}))

    def test_a_day_with_a_hole_is_filled_whole_and_a_sound_one_asks_nothing(self):
        asked = []
        start = int(datetime(2026, 10, 16, 3, 45, tzinfo=UTC).timestamp())

        def fill(names):
            asked.append(names)
            return [start, start + 300], {"nifty-auto": [97.0, 98.0]}

        repo = FakeRepo()
        publish_index_days(repo, [self.row("Nifty Auto", 100.0)], "2026-10-16", fill)
        self.assertEqual(repo.index_days["c"], {"nifty-auto": [97.0, 98.0, 100.0]})
        self.assertEqual(asked, [["Nifty Auto"]])
        early = FakeRepo()
        publish_index_days(early, [self.row("Nifty Auto", 100.0, "2026-10-16T03:50:00+00:00")], "2026-10-16", fill)
        self.assertEqual(len(asked), 1)

    def test_a_refused_fill_keeps_this_runs_level(self):
        repo = FakeRepo()
        publish_index_days(repo, [self.row("Nifty Auto", 100.0)], "2026-10-16", lambda names: None)
        self.assertEqual(repo.index_days["c"], {"nifty-auto": [100.0]})

    def test_a_new_session_starts_afresh(self):
        repo = FakeRepo()
        repo.index_days = {"session": "2026-10-15", "t": [1], "c": {"nifty-auto": [90.0]}}
        publish_index_days(repo, [self.row("Nifty Auto", 100.0)], "2026-10-16")
        self.assertEqual(repo.index_days["c"], {"nifty-auto": [100.0]})

    def test_yesterdays_levels_write_nothing(self):
        repo = FakeRepo()
        publish_index_days(repo, [self.row("Nifty Auto", 100.0, session="2026-10-15")], "2026-10-16")
        self.assertIsNone(repo.index_days)

    def test_a_failure_never_raises(self):
        repo = FakeRepo()
        repo.live_index_days_object = lambda: (_ for _ in ()).throw(RuntimeError("R2 down"))
        publish_index_days(repo, [self.row("Nifty Auto", 100.0)], "2026-10-16")
        self.assertIsNone(repo.index_days)
