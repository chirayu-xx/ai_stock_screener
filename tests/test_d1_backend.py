"""The D1 table backend, run against SQLite: what D1 itself is."""

import sqlite3
import unittest
from pathlib import Path
from unittest import mock

import requests

from storage.d1_backend import (
    D1Session,
    DualSession,
    TableRouter,
    UnsupportedQuery,
    WriteCeilingReached,
    table_session,
    translate,
)
from storage.dashboard_repository import DashboardRepository

SCHEMA = """
create table valuation_basis (market text, symbol text, profit real, detail text,
    updated_at text, primary key (market, symbol));
create table bulk_block_deals (market text, kind text, deal_date text, symbol text,
    client_name text, side text, quantity integer, price real, remarks text,
    primary key (market, kind, deal_date, symbol, client_name, side, quantity, price));
"""
# Production's own tables, for what their keys and NOT NULLs let SQLite's planner do.
D1_SCHEMA = "".join((Path(__file__).resolve().parents[1] / "storage" / "d1" / name).read_text()
                    for name in ("core.sql", "evidence.sql"))


def sqlite_session(schema=SCHEMA):
    db = sqlite3.connect(":memory:")
    db.executescript(schema)

    def execute(table, sql, args):
        before = db.total_changes
        cursor = db.execute(sql, args)
        columns = [c[0] for c in cursor.description or ()]
        rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
        db.commit()
        if sql.lstrip().upper().startswith("SELECT"):
            selects.append((sql, args))
        return rows, db.total_changes - before

    selects: list = []
    session = D1Session(execute)
    session.selects = selects  # what was read, to check its query plan
    return session, db


def repository(session):
    repo = DashboardRepository("https://example.supabase.co", "key", market="NSE")
    repo.session = session
    return repo


class BackendChoiceTests(unittest.TestCase):
    def test_unset_is_supabase_as_before(self):
        self.assertIs(type(table_session({})), requests.Session)
        self.assertIs(type(table_session({"TABLE_BACKEND": ""})), requests.Session)

    def test_unknown_backend_is_refused(self):
        with self.assertRaises(ValueError):
            table_session({"TABLE_BACKEND": "postgres"})

    def test_d1_needs_its_credentials(self):
        with self.assertRaises(ValueError):
            table_session({"TABLE_BACKEND": "d1"})

    def test_a_listed_table_takes_its_own_mode_and_the_rest_the_default(self):
        creds = {"D1_ACCOUNT_ID": "a", "D1_API_TOKEN": "t", "D1_DATABASE_ID": "d"}
        session = table_session({**creds, "TABLE_BACKEND_DUAL": "concall_feed",
                                 "TABLE_BACKEND_DUAL_D1": " Valuation_Basis ", "TABLE_BACKEND_D1": "live_quotes"})
        self.assertIsInstance(session, TableRouter)
        self.assertIs(type(session.default), requests.Session)
        self.assertFalse(session.by_table["concall_feed"].read_mirror)
        self.assertTrue(session.by_table["valuation_basis"].read_mirror)
        self.assertIsInstance(session.by_table["live_quotes"], D1Session)
        # one D1 session, so one write ceiling for the run
        self.assertIs(session.by_table["concall_feed"].mirror, session.by_table["live_quotes"])

    def test_a_table_in_two_lists_is_refused(self):
        with self.assertRaises(ValueError):
            table_session({"TABLE_BACKEND_DUAL": "a", "TABLE_BACKEND_D1": "a"})

    def test_every_step_that_routes_tables_passes_every_list(self):
        # A list a step leaves out is a mode the owner can set and no job ever sees.
        from pathlib import Path

        from storage.d1_backend import TABLE_MODE_LISTS

        routing = [
            (path.name, script)
            for path in sorted(Path(".github/workflows").glob("*.yml"))
            for script in path.read_text().split("run: |")
            if 'echo "TABLE_BACKEND_' in script
        ]
        self.assertTrue(routing)
        for name, script in routing:
            for variable in TABLE_MODE_LISTS:
                self.assertIn(f'echo "{variable}=${{{{ vars.{variable} }}}}"', script, name)


class WriteTests(unittest.TestCase):
    def setUp(self):
        self.session, self.db = sqlite_session()
        self.repo = repository(self.session)

    def test_an_unchanged_upsert_writes_nothing(self):
        rows = [
            {"symbol": "A", "profit": 10.5, "detail": {"q": [1, 2]}, "updated_at": "2026-11-13"},
            {"symbol": "B", "profit": 7.0, "detail": None, "updated_at": "2026-11-13"},
        ]
        self.repo.upsert_valuation_basis(rows)
        self.assertEqual(self.session.rows_written, 2)
        # The next run sends the same rows, stamped again; only B changed.
        again = [{**rows[0], "updated_at": "2026-11-14"}, {**rows[1], "profit": 8.0, "updated_at": "2026-11-14"}]
        self.repo.upsert_valuation_basis(again)
        self.assertEqual(self.session.rows_written, 3)
        stored = dict(self.db.execute("select symbol, updated_at from valuation_basis").fetchall())
        self.assertEqual(stored, {"A": "2026-11-13", "B": "2026-11-14"})

    def test_a_stored_deal_is_never_rewritten(self):
        deal = {"kind": "bulk", "deal_date": "2026-11-13", "symbol": "A", "client_name": "X",
                "side": "BUY", "quantity": 100, "price": 12.5, "remarks": None}
        self.repo.upsert_bulk_block_deals([deal])
        self.repo.upsert_bulk_block_deals([deal, {**deal, "quantity": 200}])
        self.assertEqual(self.session.rows_written, 2)

    def test_the_ceiling_stops_writes_loudly(self):
        self.session.max_rows_written = 1
        self.repo.upsert_valuation_basis([{"symbol": "A", "profit": 1.0}, {"symbol": "B", "profit": 2.0}])
        with self.assertRaises(WriteCeilingReached):
            self.repo.upsert_valuation_basis([{"symbol": "C", "profit": 3.0}])

    def test_reads_filter_order_and_page_as_postgrest(self):
        self.repo.upsert_valuation_basis(
            [{"symbol": s, "profit": p, "detail": {"k": s}} for s, p in (("A", 3.0), ("B", None), ("C", 1.0))]
        )
        rows = self.repo._paged("valuation_basis", {"select": "symbol,profit,detail", "order": "profit.desc"}, page=2)
        self.assertEqual([r["symbol"] for r in rows], ["B", "A", "C"])  # nulls first descending
        self.assertEqual(rows[1]["detail"], {"k": "A"})
        picked = self.repo._request(
            "GET", "valuation_basis", params={"symbol": 'in.(A,"C")', "profit": "not.is.null", "select": "symbol"}
        )
        self.assertEqual(sorted(r["symbol"] for r in picked), ["A", "C"])


    def test_an_unchanged_merge_still_returns_its_row(self):
        # upsert_filing, the transcript writers and save_sentiment read rows[0].
        prefer = {"Prefer": "resolution=merge-duplicates,return=representation"}
        row = [{"market": "NSE", "symbol": "A", "profit": 1.0}]
        for _ in range(2):
            got = self.repo._request("POST", "valuation_basis?on_conflict=market,symbol", json=row, headers=prefer)
            self.assertEqual(got[0]["symbol"], "A")

    def test_boolean_filters_match_stored_zero_and_one(self):
        self.db.execute("alter table valuation_basis add column eligible integer")
        self.repo.upsert_valuation_basis([{"symbol": "A", "eligible": True}, {"symbol": "B", "eligible": False}])
        got = self.repo._request("GET", "valuation_basis", params={"eligible": "eq.true", "select": "symbol"})
        self.assertEqual([r["symbol"] for r in got], ["A"])

    def test_a_long_in_list_binds_one_parameter(self):
        sql, args = translate("GET", "https://x/rest/v1/t", {"symbol": "in.(" + ",".join(f"S{i}" for i in range(500)) + ")"}, None)
        self.assertEqual(len(args), 1)


class ReadCostTests(unittest.TestCase):
    """D1 bills every row a statement steps over, those an OFFSET skips included."""

    def setUp(self):
        self.session, self.db = sqlite_session(D1_SCHEMA)
        self.repo = repository(self.session)

    def plans(self):
        return [
            " | ".join(row[3] for row in self.db.execute("EXPLAIN QUERY PLAN " + sql, args))
            for sql, args in self.session.selects
        ]

    def test_whole_table_reads_page_by_key_and_read_each_row_once(self):
        self.db.executemany(
            "insert into upcoming_events (market, symbol, next_result_date) values ('NSE', ?, '2026-12-10')",
            [(f"S{i:04d}",) for i in range(2500)],
        )
        self.db.executemany(
            "insert into financial_statements (market, symbol, statements, currency, source, latest_quarter)"
            " values ('NSE', ?, '{}', 'INR', 'yahoo', '2026-09-30')",
            [(f"S{i:04d}",) for i in range(2500)],
        )
        self.db.execute("insert into upcoming_events (market, symbol) values ('US', 'S0001')")
        self.assertEqual(len(self.repo.upcoming_events()), 2500)
        self.assertEqual(len(self.repo.financial_statement_state()), 2500)
        self.assertEqual(len(self.session.selects), 6)  # three pages each
        for (_, args), plan in zip(self.session.selects, self.plans(), strict=True):
            self.assertEqual(args[-1], 0)  # the OFFSET: no page re-reads the rows before it
            self.assertIn("(market=?", plan)
            self.assertNotIn("TEMP B-TREE", plan)

    def test_a_key_shared_by_rows_pages_whole_groups(self):
        self.db.executemany(
            "insert into quarterly_filings (market, symbol, period_end, is_consolidated, seq_id, filed_at,"
            " taxonomy, document_url, lines, parser_version) values ('NSE', ?, ?, ?, '1', '', '', '', '{}', 4)",
            [(f"S{i:03d}", quarter, basis) for i in range(600)
             for quarter in ("2026-06-30", "2026-09-30") for basis in (0, 1)],
        )
        state = self.repo.quarterly_filing_state(keys_only=True)
        self.assertEqual(len(state), 2400)  # each row once, though pages end mid-symbol
        self.assertEqual(len(self.session.selects), 3)
        for (_, args), plan in zip(self.session.selects, self.plans(), strict=True):
            self.assertEqual(args[-1], 0)
            self.assertNotIn("TEMP B-TREE FOR ORDER BY", plan)

    def test_publisher_reads_walk_the_key_once_not_a_scan_per_page(self):
        self.db.executemany(
            "insert into quarterly_filings (market, symbol, period_end, is_consolidated, seq_id, filed_at,"
            " taxonomy, document_url, lines, parser_version, broadcast_at) values ('NSE', ?, ?, ?, '1', '', '', '',"
            " '{}', 4, ?)",
            [(f"S{i:04d}", quarter, basis, f"{quarter}T10:00:00+00:00") for i in range(700)
             for quarter in ("2026-06-30", "2026-09-30") for basis in (0, 1)],
        )
        self.db.executemany(
            "insert into shareholding_patterns (market, symbol, period_end, record_id, filed_at, document_url,"
            " holders, parser_version, promoter) values ('NSE', ?, ?, '1', '', '', '[]', 1, 50)",
            [(f"S{i:04d}", quarter) for i in range(700) for quarter in ("2026-06-30", "2026-09-30")],
        )
        self.session.selects.clear()
        self.assertEqual(len(self.repo.result_broadcasts_since("2026-09-01")), 1400)
        self.assertEqual(len(self.repo.shareholding_since("2026-06-01")), 1400)
        self.assertEqual(len(self.session.selects), 4)  # two pages each, by symbol
        for (_, args), plan in zip(self.session.selects, self.plans(), strict=True):
            self.assertEqual(args[-1], 0)  # no page skips rows it read
            self.assertIn("USING PRIMARY KEY", plan)
            self.assertNotIn("TEMP B-TREE", plan)

    def test_the_publishers_shareholding_read_seeks_each_symbol_from_the_date(self):
        self.db.executemany(
            "insert into shareholding_patterns (market, symbol, period_end, record_id, filed_at, document_url,"
            " holders, parser_version, promoter) values ('NSE', ?, ?, '1', '', '', '[]', 1, 50)",
            [(f"S{i:04d}", quarter) for i in range(700)
             for quarter in ("2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30")],
        )
        self.session.selects.clear()
        got = self.repo.shareholding_since("2026-06-01", ["S0002", "S0001"])
        self.assertEqual([(r["symbol"], r["period_end"]) for r in got], [
            ("S0001", "2026-06-30"), ("S0001", "2026-09-30"), ("S0002", "2026-06-30"), ("S0002", "2026-09-30")])
        (plan,) = self.plans()  # one key range per symbol, not the table walked
        self.assertIn("USING PRIMARY KEY (market=? AND symbol=? AND period_end>?)", plan)

    def test_the_bell_the_prune_and_the_concalls_read_through_an_index(self):
        # The dashboard's own statements (lib/db/table-query.mjs), as D1's analytics recorded them.
        statements = {
            "market_events_symbol_idx": 'SELECT "id", "occurred_at" FROM "market_events" WHERE "market" = ? AND'
            ' "baseline" = ? AND "symbol" IN (SELECT value FROM json_each(?)) ORDER BY "occurred_at" DESC'
            ' NULLS FIRST, "id" DESC NULLS FIRST LIMIT ? OFFSET ?',
            "market_events_detected_idx": 'SELECT COUNT(*) AS "n" FROM "market_events" WHERE "market" = ? AND'
            ' "baseline" = ? AND "detected_at" > ?',
            "concall_feed_call_date_idx": 'SELECT "symbol", "call_date", "outlook_score" FROM "concall_feed"'
            ' WHERE "market" = ? AND "call_date" >= ? AND NOT ("outlook_score" IS NULL) ORDER BY "call_date"'
            ' DESC NULLS FIRST, "symbol" ASC NULLS LAST LIMIT ? OFFSET ?',
            # Home's "lined up" card (lib/home-data.ts): the results due in the next fortnight.
            "upcoming_events_result_date_idx": 'SELECT "symbol", "next_result_date" FROM "upcoming_events" WHERE'
            ' "market" = ? AND "next_result_date" >= ? AND "next_result_date" < ? ORDER BY "symbol" ASC NULLS LAST'
            ' LIMIT ? OFFSET ?',
        }
        args = {"market_events_symbol_idx": ("NSE", 0, '["A"]', 30, 0),
                "market_events_detected_idx": ("NSE", 0, "2026-12-01"),
                "concall_feed_call_date_idx": ("NSE", "2026-09-01", 1000, 0),
                "upcoming_events_result_date_idx": ("NSE", "2026-12-05", "2026-12-19", 1000, 0)}
        for index, sql in statements.items():
            plan = " | ".join(row[3] for row in self.db.execute("EXPLAIN QUERY PLAN " + sql, args[index]))
            self.assertIn(index, plan)
        prune = " | ".join(row[3] for row in self.db.execute(  # the prune's delete, as d1_backend writes it
            'EXPLAIN QUERY PLAN DELETE FROM "market_events" WHERE "detected_at" < ? AND "market" = ?', ("x", "NSE")))
        self.assertIn("market_events_detected_idx", prune)

    def test_a_key_that_fills_a_page_is_refused_not_looped(self):
        self.db.executemany(
            "insert into upcoming_events (market, symbol) values ('NSE', ?)", [("A",), ("B",)]
        )
        with self.assertRaises(RuntimeError):
            self.repo._keyed("upcoming_events", {"select": "market"}, key="market", page=2)

    def test_recent_deals_are_reached_through_the_primary_key(self):
        self.repo.upsert_bulk_block_deals([
            {"kind": kind, "deal_date": day, "symbol": "A", "client_name": "X", "side": "BUY",
             "quantity": 100, "price": 10.0, "remarks": None}
            for kind in ("bulk", "block") for day in ("2025-01-02", "2026-11-20")
        ])
        self.session.selects.clear()
        deals = self.repo.bulk_block_deals_since("2026-11-01")
        self.assertEqual([d["deal_date"] for d in deals], ["2026-11-20", "2026-11-20"])
        for plan in self.plans():  # one per kind; a day's deals are sorted, never the whole match
            self.assertIn("(market=? AND kind=? AND deal_date>?)", plan)
            self.assertNotIn("TEMP B-TREE FOR ORDER BY", plan)

    def test_the_newest_deal_day_is_counted_through_the_primary_key(self):
        self.repo.upsert_bulk_block_deals([
            {"kind": "bulk", "deal_date": day, "symbol": symbol, "client_name": "X", "side": "BUY",
             "quantity": 100, "price": 10.0, "remarks": None}
            for day, symbol in (("2026-11-19", "A"), ("2026-11-20", "A"), ("2026-11-20", "B"))
        ])
        self.session.selects.clear()
        self.assertEqual(self.repo.newest_deals(), {"bulk": ["2026-11-20", 2], "block": [None, 0]})
        for plan in self.plans():  # a day's rows, never the whole kind
            self.assertIn("USING", plan)
            self.assertNotIn("TEMP B-TREE", plan)

    def test_event_reads_page_by_symbol_without_a_sort(self):
        self.db.executemany(
            "insert into market_events (id, market, kind, symbol, event_key, occurred_at, detail)"
            " values (?, ?, 'results', ?, ?, '', '{}')",
            [(1, "NSE", "A", "2026-06-30"), (2, "NSE", "A", "2026-09-30"), (3, "NSE", "B", "2026-09-30"),
             (4, "US", "A", "2027-01-01")],
        )
        self.assertEqual(self.repo.recorded_event_keys("results"), {"A": "2026-09-30", "B": "2026-09-30"})
        self.assertEqual(set(self.repo.result_first_seen()), {("A", "2026-06-30"), ("A", "2026-09-30"), ("B", "2026-09-30")})
        for plan in self.plans():
            self.assertIn("market_events_natural_key", plan)
            self.assertNotIn("TEMP B-TREE", plan)


class TranslateTests(unittest.TestCase):
    def test_embedded_resources_are_refused_not_guessed(self):
        with self.assertRaises(UnsupportedQuery):
            translate("GET", "https://x/rest/v1/transcripts", {"select": "id,transcript_documents!inner(x)"}, None)

    def test_an_unfiltered_delete_is_refused(self):
        with self.assertRaises(UnsupportedQuery):
            translate("DELETE", "https://x/rest/v1/live_quotes", {}, None)

    def test_rpc_has_no_d1_form_yet(self):
        with self.assertRaises(UnsupportedQuery):
            translate("POST", "https://x/rest/v1/rpc/prune_screener_snapshots", {}, {})


class DualTests(unittest.TestCase):
    def test_writes_are_copied_and_a_failed_copy_never_fails_the_run(self):
        primary = mock.Mock()
        primary.request.return_value = mock.Mock(ok=True)
        mirror = mock.Mock()
        mirror.request.side_effect = RuntimeError("D1 down")
        session = DualSession(primary, mirror)
        self.assertTrue(session.request("POST", "https://x/rest/v1/live_quotes", json=[{}]).ok)
        mirror.request.assert_called_once()

    def test_the_mirror_is_switched_off_after_three_failures(self):
        primary = mock.Mock()
        primary.request.return_value = mock.Mock(ok=True)
        mirror = mock.Mock()
        mirror.request.side_effect = RuntimeError("D1 down")
        session = DualSession(primary, mirror)
        for _ in range(5):
            session.request("POST", "https://x/rest/v1/live_quotes", json=[{}])
        self.assertEqual(mirror.request.call_count, 3)
        self.assertEqual(primary.request.call_count, 5)

    def test_the_ceiling_switches_the_mirror_off_at_once(self):
        primary = mock.Mock()
        primary.request.return_value = mock.Mock(ok=True)
        mirror = mock.Mock()
        mirror.request.side_effect = WriteCeilingReached("ceiling")
        session = DualSession(primary, mirror)
        session.request("POST", "https://x/rest/v1/a", json=[{}])
        session.request("POST", "https://x/rest/v1/a", json=[{}])
        self.assertEqual(mirror.request.call_count, 1)

    def test_reads_stay_on_supabase(self):
        primary, mirror = mock.Mock(), mock.Mock()
        DualSession(primary, mirror).request("GET", "https://x/rest/v1/live_quotes")
        mirror.request.assert_not_called()


    def test_dual_d1_reads_d1_and_writes_both(self):
        primary, mirror = mock.Mock(), mock.Mock()
        primary.request.return_value = mock.Mock(ok=True)
        session = DualSession(primary, mirror, read_mirror=True)
        session.request("GET", "https://x/rest/v1/valuation_basis")
        primary.request.assert_not_called()
        session.request("POST", "https://x/rest/v1/valuation_basis", json=[{}])
        primary.request.assert_called_once()
        self.assertEqual(mirror.request.call_count, 2)

    def test_a_failed_d1_read_is_answered_by_supabase(self):
        # Past D1's daily read limit every query fails until 00:00 UTC; the run must not.
        primary, mirror = mock.Mock(), mock.Mock()
        mirror.request.side_effect = RuntimeError("D1 429: daily limit")
        primary.request.return_value = mock.Mock(ok=True, status_code=200)
        session = DualSession(primary, mirror, read_mirror=True)
        self.assertIs(session.request("GET", "https://x/rest/v1/valuation_basis"), primary.request.return_value)

    def test_dual_d1_reads_supabase_once_a_copy_is_missed(self):
        for failure in (WriteCeilingReached("ceiling"), RuntimeError("D1 down")):
            primary, mirror = mock.Mock(), mock.Mock()
            primary.request.return_value = mock.Mock(ok=True)
            mirror.request.side_effect = failure
            session = DualSession(primary, mirror, read_mirror=True)
            session.request("POST", "https://x/rest/v1/valuation_basis", json=[{}])
            session.request("GET", "https://x/rest/v1/valuation_basis")
            self.assertEqual(mirror.request.call_count, 1)
            self.assertEqual(primary.request.call_count, 2)

    def test_the_router_sends_each_table_to_its_session(self):
        default, moved = mock.Mock(), mock.Mock()
        router = TableRouter(default, {"valuation_basis": moved})
        router.request("GET", "https://x/rest/v1/valuation_basis", params={"select": "*"})
        router.request("GET", "https://x/rest/v1/screener_runs")
        moved.request.assert_called_once_with("GET", "https://x/rest/v1/valuation_basis", params={"select": "*"})
        default.request.assert_called_once()


if __name__ == "__main__":
    unittest.main()
