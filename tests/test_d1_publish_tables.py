"""The screener's publish path on D1 alone, through the repository, against the real D1 schema files."""

import sqlite3
import unittest
from pathlib import Path

from storage.d1_backend import D1Session
from storage.dashboard_repository import DashboardRepository

ROOT = Path(__file__).resolve().parents[1] / "storage" / "d1"


def d1_repository(market="NSE"):
    db = sqlite3.connect(":memory:")
    for name in ("core.sql", "screener_snapshot.sql", "history.sql"):
        db.executescript((ROOT / name).read_text())

    def execute(table, sql, args):
        before = db.total_changes
        cursor = db.execute(sql, args)
        columns = [c[0] for c in cursor.description or ()]
        rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
        db.commit()
        return rows, db.total_changes - before

    repo = DashboardRepository("https://example.supabase.co", "key", market=market)
    repo.session = D1Session(execute)
    return repo, db


def snapshot_row(symbol, **fields):
    return {"run_date": "2026-12-01", "symbol": symbol, "company": f"{symbol} Ltd", "adx_14": 20.0,
            "payload": {"big": 1}, **fields}


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.repo, self.db = d1_repository()
        self.repo.upsert_run({"run_date": "2026-12-01", "generated_at_utc": "2026-12-01T12:00:00Z", "row_count": 2})
        self.repo.replace_snapshot_rows("2026-12-01", [snapshot_row("A", investment_rank=1), snapshot_row("B")])

    def test_overflow_columns_are_packed_and_read_back_by_name(self):
        run_date, rows = self.repo.latest_snapshot_fields(["company", "adx_14"])
        self.assertEqual(run_date, "2026-12-01")
        self.assertEqual([(r["symbol"], r["company"], r["adx_14"]) for r in rows],
                         [("A", "A Ltd", 20.0), ("B", "B Ltd", 20.0)])

    def test_payload_is_not_stored(self):
        extra = self.db.execute("select extra from screener_snapshot where symbol = 'A'").fetchone()[0]
        self.assertNotIn("payload", extra)

    def test_a_partial_upsert_and_a_patch_keep_the_other_overflow_columns(self):
        self.repo.upsert_snapshot_logo_domains("2026-12-01", [{"symbol": "A", "logo_domain": "a.com"}])
        self.repo.patch_snapshot_row("2026-12-01", "A", {"pct_change_1d": 1.5, "adx_14": 30.0, "rsi_2": 9.0})
        _, rows = self.repo.latest_snapshot_fields(["logo_domain", "pct_change_1d", "adx_14", "rsi_2", "company"])
        self.assertEqual(rows[0], {"symbol": "A", "logo_domain": "a.com", "pct_change_1d": 1.5, "adx_14": 30.0,
                                   "rsi_2": 9.0, "company": "A Ltd"})

    def test_a_filter_and_an_order_on_an_overflow_column(self):
        self.repo.patch_snapshot_row("2026-12-01", "B", {"adx_14": 5.0})
        rows = self.repo._request("GET", "screener_snapshot", params=self.repo._scoped(
            {"select": "symbol", "adx_14": "lt.10", "order": "adx_14.asc"}))
        self.assertEqual(rows, [{"symbol": "B"}])

    def test_deleting_a_run_deletes_its_rows_and_prune_keeps_the_newest(self):
        self.repo.upsert_run({"run_date": "2026-12-02", "generated_at_utc": "x", "row_count": 1})
        self.repo.replace_snapshot_rows("2026-12-02", [snapshot_row("A", run_date="2026-12-02")])
        self.assertEqual(self.repo.prune_snapshots(keep_runs=1), 1)
        self.assertEqual(self.db.execute("select distinct run_date from screener_snapshot").fetchall(), [("2026-12-02",)])
        self.repo._request("DELETE", "screener_runs", params=self.repo._scoped({"run_date": "eq.2026-12-02"}))
        self.assertEqual(self.db.execute("select count(*) from screener_snapshot").fetchone()[0], 0)

    def test_an_unchanged_republish_writes_nothing(self):
        before = self.repo.session.rows_written
        self.repo.replace_snapshot_rows("2026-12-01", [snapshot_row("A", investment_rank=1), snapshot_row("B")])
        self.assertEqual(self.repo.session.rows_written, before)


class HistoryAndEventsTests(unittest.TestCase):
    def setUp(self):
        self.repo, self.db = d1_repository()

    def test_history_keeps_only_its_d1_columns(self):
        self.repo.upsert_history_rows([{"observed_on": "2026-12-01", "symbol": "A", "current_price": 10.0,
                                        "investment_rank": 1, "rsi_14": 50.0}])
        self.assertEqual(self.repo.history_closes("2026-12-01"), {"A": 10.0})
        self.assertEqual(self.repo.previous_completed_run_date("2026-12-02"), "2026-12-01")

    def test_events_are_numbered_and_recorded_once(self):
        event = {"symbol": "A", "kind": "results", "event_key": "Q2", "occurred_at": "2026-12-01", "detail": {}}
        self.assertEqual(self.repo.insert_market_events([event, {**event, "symbol": "B"}]), 2)
        self.assertEqual(self.repo.insert_market_events([event, {**event, "symbol": "C"}]), 1)
        # A skipped duplicate leaves a gap, as a Postgres sequence does.
        ids = dict(self.db.execute("select symbol, id from market_events").fetchall())
        self.assertEqual(sorted(ids), ["A", "B", "C"])
        self.assertLess(ids["B"], ids["C"])

    def test_a_copied_event_matches_the_stored_one_and_keeps_its_number(self):
        event = {"market": "NSE", "symbol": "A", "kind": "results", "event_key": "Q2",
                 "occurred_at": "2026-12-01", "detail": "{}"}
        self.repo.insert_market_events([{k: v for k, v in event.items() if k != "market"}])
        stored = self.db.execute("select id from market_events").fetchone()[0]
        # The backfill's form: no id, upserted on the natural key, twice (a re-read).
        for _ in range(2):
            self.repo.session.request(
                "POST", "https://d1/rest/v1/market_events?on_conflict=market,kind,symbol,event_key",
                json=[event, {**event, "symbol": "B"}],
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            ).raise_for_status()
        ids = dict(self.db.execute("select symbol, id from market_events").fetchall())
        self.assertEqual(ids["A"], stored)
        self.assertEqual(sorted(ids), ["A", "B"])


if __name__ == "__main__":
    unittest.main()
