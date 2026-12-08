"""The US Results page's rows: derived from stored statements, redrawn keeping their first-seen time, never mixed with NSE's."""

import unittest
from datetime import UTC, datetime

from workers.us_results import filing_rows, quarter_lines, run, stocks_to_read

PERIODS = ["2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]


def statement(symbol="AAPL", revenue=(94, 102, 143, 111, 109), net_profit=(23, 27, 42, 29, 29),
              fetched_at="2026-10-31T03:00:00+00:00", filed_on=None, operating_profit=(None,) * 5):
    return {
        "symbol": symbol,
        "fetched_at": fetched_at,
        "statements": {"quarterly": {"income": {"periods": PERIODS, "filed_on": filed_on or {}, "rows": {
            "revenue": list(revenue), "net_profit": list(net_profit), "pbt": [28, 32, 51, 35, 36],
            "interest": [None] * 5, "eps": [1.5] * 5, "operating_profit": list(operating_profit),
        }}}},
    }


class QuarterLinesTests(unittest.TestCase):
    def test_lines_are_the_vendors_rows_with_pat(self):
        lines = quarter_lines(statement()["statements"]["quarterly"]["income"]["rows"], 4)
        self.assertEqual((lines["revenue"], lines["net_profit"], lines["pat"], lines["interest"]), (109, 29, 29, None))
        self.assertIsNone(lines["depreciation"])

    def test_a_nan_or_text_value_is_not_reported(self):
        lines = quarter_lines({"revenue": [float("nan")], "net_profit": ["n/a"]}, 0)
        self.assertEqual((lines["revenue"], lines["net_profit"], lines["pat"]), (None, None, None))


class FilingRowTests(unittest.TestCase):
    def rows(self, stored=(), first_seen=None, **kwargs):
        held = stored if isinstance(stored, dict) else {period: {} for period in stored}
        return filing_rows(statement(**kwargs), held, first_seen or {}, "Apple Inc.")

    def test_each_new_quarter_is_one_consolidated_row_without_a_document(self):
        rows = self.rows()
        self.assertEqual([r["period_end"] for r in rows], PERIODS)
        row = rows[-1]
        self.assertEqual((row["is_consolidated"], row["document_url"], row["viewer_url"], row["company"]), (True, "", None, "Apple Inc."))
        self.assertEqual(row["lines"]["revenue"], 109)

    def test_a_stored_quarter_is_redrawn_keeping_when_it_was_first_seen(self):
        # 8 Dec 2026: quarters stored before EDGAR's EBITDA showed no operating profit for good.
        stored = {"2026-09-30": {"broadcast_at": "2026-11-01T03:00:00+00:00"}}
        rows = self.rows(stored=stored, operating_profit=(30, 34, 55, 38, 40), filed_on={"2026-09-30": "2026-10-30"})
        self.assertEqual([r["period_end"] for r in rows], ["2026-09-30"])
        self.assertEqual((rows[0]["lines"]["operating_profit"], rows[0]["broadcast_at"], rows[0]["filed_at"]),
                         (40, "2026-11-01T03:00:00+00:00", "2026-10-30"))

    def test_an_older_quarter_never_stored_is_not_written_as_a_new_result(self):
        self.assertEqual([r["period_end"] for r in self.rows(stored=PERIODS[1:4])], PERIODS[1:])

    def test_first_seen_is_the_bells_time_else_the_fetch(self):
        rows = self.rows(first_seen={("AAPL", "2026-09-30"): "2026-10-31T03:37:35+00:00"})
        self.assertEqual(rows[-1]["broadcast_at"], "2026-10-31T03:37:35+00:00")
        self.assertEqual(rows[0]["broadcast_at"], "2026-10-31T03:00:00+00:00")
        self.assertEqual(rows[-1]["filed_at"], rows[-1]["broadcast_at"])  # no 10-Q date: when first seen

    def test_filed_at_is_the_date_of_the_filing_that_first_reported_the_quarter(self):
        rows = self.rows(filed_on={"2026-09-30": "2026-10-30"})
        self.assertEqual((rows[-1]["filed_at"], rows[-1]["broadcast_at"]), ("2026-10-30", "2026-10-31T03:00:00+00:00"))

    def test_a_quarter_with_neither_revenue_nor_profit_is_not_a_result(self):
        rows = self.rows(revenue=(None,) * 5, net_profit=(None, None, None, None, 5))
        self.assertEqual([r["period_end"] for r in rows], ["2026-09-30"])


class StocksToReadTests(unittest.TestCase):
    def test_stocks_with_a_later_quarter_than_stored_or_fetched_since(self):
        state = {
            "AAA": {"has_data": True, "latest_quarter": "2026-09-30"},
            "BBB": {"has_data": True, "latest_quarter": "2026-06-30", "fetched_at": "2026-12-06T03:00:00+00:00"},
            "CCC": {"has_data": False, "latest_quarter": None},
            "DDD": {"has_data": True, "latest_quarter": "2026-06-30"},
            "EEE": {"has_data": True, "latest_quarter": "2026-06-30", "fetched_at": "2026-12-08T03:00:00+00:00"},
        }
        stored = {"AAA": "2026-06-30", "BBB": "2026-06-30", "EEE": "2026-06-30"}
        self.assertEqual(stocks_to_read(state, stored, "2026-12-07T09:00:00+00:00"), ["AAA", "DDD", "EEE"])


class FakeRepo:
    def __init__(self, market="US", unreadable=False, msft_fetched="2026-10-01T03:00:00+00:00"):
        self.market, self.unreadable, self.written = market, unreadable, []
        self.msft_fetched = msft_fetched

    def quarterly_filing_state(self, symbols=None, *, keys_only=False):
        if self.unreadable:
            raise RuntimeError("relation does not exist")
        stored = {("MSFT", "2026-06-30", True): {"broadcast_at": "2026-07-30T21:00:00+00:00"}}
        return {key: row for key, row in stored.items() if symbols is None or key[0] in symbols}

    def financial_statement_state(self):
        return {"AAPL": {"has_data": True, "latest_quarter": "2026-09-30"},
                "MSFT": {"has_data": True, "latest_quarter": "2026-06-30", "fetched_at": self.msft_fetched}}

    def result_first_seen(self):
        return {}

    def snapshot_companies(self):
        return {"AAPL": "Apple Inc."}

    def financial_statement_rows(self, symbols):
        return [statement(symbol) for symbol in symbols]

    def upsert_quarterly_filings(self, rows):
        self.written += rows
        return len(rows)


NOW = datetime(2026, 12, 8, 9, tzinfo=UTC)


class RunTests(unittest.TestCase):
    def test_new_quarters_are_written_for_the_stocks_that_gained_one(self):
        repo = FakeRepo()
        counts = run(repo, now=NOW)
        self.assertEqual((counts["stocks"], counts["written"]), (1, 5))
        self.assertEqual({row["symbol"] for row in repo.written}, {"AAPL"})

    def test_a_stock_fetched_in_the_last_day_has_its_stored_quarters_redrawn(self):
        repo = FakeRepo(msft_fetched="2026-12-08T03:00:00+00:00")
        run(repo, now=NOW)
        msft = [row for row in repo.written if row["symbol"] == "MSFT"]
        self.assertEqual([row["period_end"] for row in msft], ["2026-06-30", "2026-09-30"])
        self.assertEqual(msft[0]["broadcast_at"], "2026-07-30T21:00:00+00:00")

    def test_a_dry_run_writes_nothing(self):
        repo = FakeRepo()
        self.assertEqual((run(repo, dry_run=True, now=NOW)["rows"], repo.written), (5, []))

    def test_it_refuses_the_nse_market(self):
        repo = FakeRepo(market="NSE")
        with self.assertLogs("workers.us_results", "WARNING"):
            self.assertEqual(run(repo)["written"], 0)

    def test_a_missing_table_is_a_warning_not_a_failure(self):
        with self.assertLogs("workers.us_results", "WARNING"):
            self.assertEqual(run(FakeRepo(unreadable=True))["written"], 0)


if __name__ == "__main__":
    unittest.main()
