"""FII/DII flows on a recorded NSE payload (18 Nov 2026), stored in D1 (run on SQLite)."""

import json
import sqlite3
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from storage.d1_backend import D1Session
from storage.dashboard_repository import DashboardRepository
from workers import market_flows

FLOWS = json.loads((Path(__file__).parent / "fixtures" / "market_flows" / "fiidii_18112026.json").read_text())
DDL = (Path(__file__).parent.parent / "storage" / "d1" / "market_flows.sql").read_text()


class Store:
    """An R2 stand-in."""

    def __init__(self, body=None, fail_get=False):
        self.body, self.fail_get, self.puts = body, fail_get, []

    def get(self, path):
        if self.fail_get:
            raise RuntimeError("R2 down")
        return self.body

    def put(self, path, body, content_type):
        self.puts.append(path)
        self.body = body


def d1_repo(store=None):
    db = sqlite3.connect(":memory:")
    db.executescript(DDL)

    def execute(table, sql, args):
        before = db.total_changes
        cursor = db.execute(sql, args)
        columns = [c[0] for c in cursor.description or ()]
        rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
        db.commit()
        return rows, db.total_changes - before

    repo = DashboardRepository("https://example.supabase.co", "key", market="NSE")
    repo.session = D1Session(execute)
    repo._r2 = store
    return repo, db


class ParseTests(unittest.TestCase):
    def test_flows_read_both_categories_in_crore(self):
        rows = {row["category"]: row for row in market_flows.parse_flows(FLOWS)}
        self.assertEqual(rows["FII"], {"session_date": "2026-11-18", "category": "FII",
                                       "buy_value": 17913.16, "sell_value": 12046.38, "net_value": 5866.78})
        self.assertEqual(rows["DII"]["net_value"], -3159.9)

    def test_a_starred_category_is_read(self):
        self.assertEqual(market_flows.parse_flows([{**FLOWS[1], "category": "FII/FPI **"}])[0]["category"], "FII")


class MseiPageTests(unittest.TestCase):
    """NSE's API refuses scripts since 3 Dec 2026; MSEI's page carries the same combined table."""

    PAGE = (Path(__file__).parent / "fixtures" / "market_flows" / "msei_04122026.html").read_text()

    def test_the_page_reads_as_nses_rows(self):
        rows = {row["category"]: row for row in market_flows.parse_flows(market_flows.flows_from_page(self.PAGE))}
        self.assertEqual(rows["FII"], {"session_date": "2026-12-04", "category": "FII",
                                       "buy_value": 12452.48, "sell_value": 12908.79, "net_value": -456.31})
        self.assertEqual(rows["DII"]["net_value"], 743.19)

    def test_a_page_without_the_table_reads_nothing(self):
        self.assertEqual(market_flows.flows_from_page("<html>Access Denied</html>"), [])


class FetchFallbackTests(unittest.TestCase):
    """NSE first; MSEI when NSE refuses, serves nothing readable or is behind the session due."""

    class Response:
        def __init__(self, status=200, payload=None, text=""):
            self.status_code, self.payload, self.text = status, payload, text

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self):
            if self.payload is None:
                raise ValueError("not JSON")
            return self.payload

    class Session:
        def __init__(self, responses):
            self.responses, self.asked = responses, []

        def get(self, url, timeout):
            self.asked.append(url)
            return self.responses[url]

    def fetch(self, nse, due=None, msei=None):
        session = self.Session({market_flows.FLOWS_URL: nse,
                                market_flows.MSEI_FLOWS_URL: msei or self.Response(text=MseiPageTests.PAGE)})
        return market_flows.fetch_flows(session=session, due=due), session.asked

    def test_nse_answering_is_read_and_msei_never_asked(self):
        payload, asked = self.fetch(self.Response(payload=FLOWS))
        self.assertEqual(payload, FLOWS)
        self.assertEqual(asked, [market_flows.FLOWS_URL])

    def test_a_refusal_or_an_empty_payload_reads_msei(self):
        for nse in (self.Response(status=403, text="Access Denied"), self.Response(payload=[]),
                    self.Response(text="<html>Access Denied</html>")):
            payload, asked = self.fetch(nse)
            self.assertEqual(asked, [market_flows.FLOWS_URL, market_flows.MSEI_FLOWS_URL])
            self.assertEqual(market_flows.parse_flows(payload)[0]["session_date"], "2026-12-04")


    def test_nse_behind_the_session_due_reads_msei(self):
        payload, asked = self.fetch(self.Response(payload=FLOWS), due="2026-12-04")
        self.assertEqual(asked, [market_flows.FLOWS_URL, market_flows.MSEI_FLOWS_URL])
        self.assertEqual({row["session_date"] for row in market_flows.parse_flows(payload)}, {"2026-12-04"})

    def test_nse_holding_the_session_due_is_enough(self):
        payload, asked = self.fetch(self.Response(payload=FLOWS), due="2026-11-18")
        self.assertEqual(payload, FLOWS)
        self.assertEqual(asked, [market_flows.FLOWS_URL])

    def test_msei_behind_half_published_or_refusing_leaves_nses_answer(self):
        half = MseiPageTests.PAGE.replace("DII", "DEBT")
        self.assertEqual({row["category"] for row in market_flows.parse_flows(market_flows.flows_from_page(half))}, {"FII"})
        for due, msei in (("2026-12-07", None), ("2026-12-04", self.Response(text=half)),
                          ("2026-12-04", self.Response(status=503))):
            payload, _ = self.fetch(self.Response(payload=FLOWS), due=due, msei=msei)
            self.assertEqual(payload, FLOWS)


class DueSessionTests(unittest.TestCase):
    def test_a_session_is_due_from_its_close_until_it_is_stored(self):
        close = datetime(2026, 12, 29, 15, 30)  # a Tuesday
        self.assertEqual(market_flows.due_session("2026-12-28", close), "2026-12-29")
        self.assertEqual(market_flows.due_session(None, close), "2026-12-29")
        self.assertIsNone(market_flows.due_session("2026-12-29", close))
        self.assertIsNone(market_flows.due_session("2026-12-28", close - timedelta(minutes=1)))
        self.assertIsNone(market_flows.due_session("2026-12-24", datetime(2026, 12, 26, 18, 0)))  # Saturday


class RunTests(unittest.TestCase):
    def test_a_session_is_stored_in_d1_and_on_r2_once(self):
        store = Store()
        repo, db = d1_repo(store)
        self.assertEqual(market_flows.run(repo, flows_loader=lambda: FLOWS), {"flows": 2})
        self.assertEqual(db.execute("select count(*) from fii_dii_flows where market = 'NSE'").fetchone(), (2,))
        self.assertEqual(store.puts, ["live/NSE/fii-dii-flows.json"])
        self.assertEqual(len(json.loads(store.body)["rows"]), 2)
        # the next run, same payload: nothing written, the object left alone
        self.assertEqual(market_flows.run(repo, flows_loader=lambda: FLOWS), {"flows": 0})
        self.assertEqual(len(store.puts), 1)

    def test_a_block_page_or_changed_layout_degrades(self):
        repo, db = d1_repo()
        for loader in (lambda: "<html>Access Denied</html>", lambda: [{**FLOWS[0], "date": "18/11/2026"}]):
            self.assertEqual(market_flows.run(repo, flows_loader=loader), {"flows": 0})
        self.assertEqual(db.execute("select count(*) from fii_dii_flows").fetchone(), (0,))

    def test_dry_run_writes_nothing(self):
        repo, db = d1_repo(Store())
        self.assertEqual(market_flows.run(repo, flows_loader=lambda: FLOWS, dry_run=True), {"flows": 2})
        self.assertEqual(db.execute("select count(*) from fii_dii_flows").fetchone(), (0,))

    def test_us_has_nothing(self):
        repo = DashboardRepository("https://example.supabase.co", "key", market="US")
        self.assertEqual(market_flows.run(repo, flows_loader=self.fail), {})


class LiveObjectTests(unittest.TestCase):
    def stored(self, store):
        repo, _ = d1_repo(store)
        repo.upsert_fii_dii_flows(market_flows.parse_flows(FLOWS))
        return repo

    def test_a_missed_put_heals_on_the_next_run(self):
        store = Store(body=json.dumps({"rows": [{"session_date": "2026-11-17"}]}).encode())
        self.assertTrue(self.stored(store).sync_fii_dii_object())
        self.assertEqual({row["session_date"] for row in json.loads(store.body)["rows"]}, {"2026-11-18"})

    def test_an_unreadable_object_is_rebuilt(self):
        store = Store(fail_get=True)
        self.assertTrue(self.stored(store).sync_fii_dii_object())
        self.assertEqual(store.puts, ["live/NSE/fii-dii-flows.json"])

    def test_a_history_past_one_page_is_read_whole_and_in_order(self):
        store = Store()
        repo, _ = d1_repo(store)
        start = date(2020, 1, 1)
        repo.upsert_fii_dii_flows([
            {"session_date": (start + timedelta(days=day)).isoformat(), "category": category,
             "buy_value": 1.0, "sell_value": 0.0, "net_value": 1.0}
            for day in range(1200) for category in ("FII", "DII")
        ])  # 2,400 rows: three pages of 1,000
        self.assertTrue(repo.sync_fii_dii_object())
        body = json.loads(store.body)
        kept = [(row["session_date"], row["category"]) for row in body["rows"]]
        self.assertEqual(len(kept), 520)
        self.assertEqual(kept, sorted(kept))
        self.assertEqual(sum(y["sessions"] for y in body["years"] if y["category"] == "FII"), 1200)

    def test_the_object_carries_calendar_year_totals(self):
        store = Store()
        repo = self.stored(store)
        repo.upsert_fii_dii_flows([
            {"session_date": "2025-12-31", "category": "FII", "buy_value": 100.0, "sell_value": 150.5, "net_value": -50.5},
            {"session_date": "2026-01-02", "category": "FII", "buy_value": 10.0, "sell_value": 4.0, "net_value": 6.0},
        ])
        self.assertTrue(repo.sync_fii_dii_object())
        years = {(y["year"], y["category"]): y for y in json.loads(store.body)["years"]}
        self.assertEqual(years[(2026, "FII")]["net_value"], 5872.78)
        self.assertEqual(years[(2026, "FII")]["sessions"], 2)
        self.assertEqual(years[(2025, "FII")]["net_value"], -50.5)
        self.assertEqual(years[(2026, "DII")]["net_value"], -3159.9)

    def test_without_r2_nothing_is_asked(self):
        self.assertFalse(self.stored(None).sync_fii_dii_object())



class D1RegistryTests(unittest.TestCase):
    def test_the_table_is_laid_in_d1_and_never_copied(self):
        from tools import d1_tables

        self.assertEqual(d1_tables.TABLES["fii_dii_flows"], "evidence")
        self.assertIn("fii_dii_flows", d1_tables.HAND_LAID)
        self.assertNotIn("fii_dii_flows", d1_tables.ORDER)
        with self.assertRaises(SystemExit):
            d1_tables.main(["backfill", "fii_dii_flows"])


if __name__ == "__main__":
    unittest.main()
