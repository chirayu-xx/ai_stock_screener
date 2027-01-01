"""Price alerts on watched stocks: ``fire_watch_alerts`` itself, run on SQLite.

What must hold: a reached level fires once and is cleared, the other side keeps
waiting, and a quote of another market or another unit fires nothing.
"""

import re
import sqlite3
import unittest
from pathlib import Path

from storage.dashboard_repository import DashboardRepository

SCHEMA = Path(__file__).resolve().parents[1] / "storage" / "watchlist_alerts_schema.sql"


def function_body():
    text = SCHEMA.read_text(encoding="utf-8")
    body = re.search(r"function fire_watch_alerts\(p_market text\).*?as \$\$(.*?)\$\$;", text, re.S).group(1)
    return re.sub(r"\bp_market\b", ":market", body)


def fire(items, quotes, market="NSE"):
    """Items ``(list, symbol, above, below)`` after one check against ``quotes`` ``(market, symbol, kind, price, change)``."""
    db = sqlite3.connect(":memory:")
    db.create_function("now", 0, lambda: "fired")
    db.execute("create table watchlists (id text, market text)")
    db.executemany("insert into watchlists values (?, ?)", [("in", "NSE"), ("us", "US")])
    db.execute(
        "create table watchlist_items (watchlist_id text, symbol text, alert_above real, alert_below real,"
        " alert_hit_at text, alert_hit_side text, alert_hit_level real)"
    )
    db.executemany("insert into watchlist_items values (?, ?, ?, ?, null, null, null)", items)
    db.execute("create table live_quotes (market text, symbol text, kind text, price real, change_pct real)")
    db.executemany("insert into live_quotes values (?, ?, ?, ?, ?)", quotes)
    db.execute(function_body(), {"market": market})
    return db.execute(
        "select alert_above, alert_below, alert_hit_at, alert_hit_side, alert_hit_level from watchlist_items order by rowid"
    ).fetchall()


class FireTests(unittest.TestCase):
    def test_a_reached_level_fires_and_the_other_side_keeps_waiting(self):
        up, down, exact = fire(
            [("in", "UP", 110, 90), ("in", "DOWN", 110, 90), ("in", "EXACT", 100, None)],
            [("NSE", "UP", "stock", 111, 2), ("NSE", "DOWN", "stock", 89, -2), ("NSE", "EXACT", "stock", 100, 0)],
        )
        self.assertEqual(up, (None, 90, "fired", "above", 110))
        self.assertEqual(down, (110, None, "fired", "below", 90))
        self.assertEqual(exact, (None, None, "fired", "above", 100))

    def test_a_level_not_reached_is_left_alone(self):
        self.assertEqual(
            fire([("in", "AAA", 110, 90), ("in", "BBB", None, None)], [("NSE", "AAA", "stock", 100, 1), ("NSE", "BBB", "stock", 100, 1)]),
            [(110, 90, None, None, None), (None, None, None, None, None)],
        )

    def test_another_markets_company_of_the_same_symbol_fires_nothing(self):
        items = [("in", "TCS", 110, None), ("us", "TCS", 110, None)]
        quotes = [("NSE", "TCS", "stock", 100, 1), ("US", "TCS", "stock", 120, 1)]
        self.assertEqual([row[2] for row in fire(items, quotes, "NSE")], [None, None])
        self.assertEqual([row[2] for row in fire(items, quotes, "US")], [None, "fired"])

    def test_a_change_of_unit_and_an_index_fire_nothing(self):
        items = [("in", "SPLIT", None, 90), ("in", "Nifty 50", 110, None)]
        quotes = [("NSE", "SPLIT", "stock", 50, None), ("NSE", "Nifty 50", "index", 120, 1)]
        self.assertEqual([row[2] for row in fire(items, quotes)], [None, None])

    def test_only_the_quote_run_may_call_it(self):
        text = SCHEMA.read_text(encoding="utf-8")
        self.assertIn("revoke all on function fire_watch_alerts(text) from public, anon, authenticated;", text)
        self.assertIn("grant execute on function fire_watch_alerts(text) to service_role;", text)


class RepositoryTests(unittest.TestCase):
    def test_the_check_is_one_call_naming_the_market(self):
        repo = DashboardRepository.__new__(DashboardRepository)
        repo.market = "US"
        calls = []
        repo._request = lambda *args, **kwargs: calls.append((args, kwargs))
        repo.fire_watch_alerts()
        self.assertEqual(calls, [(("POST", "rpc/fire_watch_alerts"), {"json": {"p_market": "US"}})])
