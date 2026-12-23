"""Storing the exchange's results filings once, for every job that reads them.

Regression for the October 2026 results season: the notification bell
announced a result from the exchange's index while the stock page, which drew
its quarters from the vendor and only reconciled a filing against it, showed
nothing for that quarter.
"""

import json
import os
import re
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from screener.quarterly_results import PARSER_VERSION, facts_frame
from workers.quarterly_filings import (
    DEFAULT_LOOKBACK_DAYS,
    FULL_LOOKBACK_DAYS,
    refresh_valuation_basis,
)
from workers.quarterly_filings import run as run_with_pauses

TODAY = date(2026, 10, 13)


def run(*args, **kwargs):
    """The worker without its real pauses between batches."""
    return run_with_pauses(*args, **{"sleep": lambda seconds: None, **kwargs})

ARCHIVE = "https://archive.example/xbrl"


def filing(symbol, quarter, seq, *, consolidated=True, taxonomy="INDAS",
           broadcast="13-Oct-2026 17:23:17", revised=None):
    """One row of the exchange's filing index, as it is served."""
    return {
        "symbol": symbol,
        "qe_Date": quarter,
        "consolidated": "Consolidated" if consolidated else "Standalone",
        "seq_Id": str(seq),
        "broadcast_Date": broadcast,
        "revised_Date": revised,
        "xbrl": f"{ARCHIVE}/INTEGRATED_FILING_{taxonomy}_{seq}_WEB.xml",
        "ixbrl": f"{ARCHIVE}/INTEGRATED_FILING_{taxonomy}_{seq}_iXBRL_WEB.html",
        "cmName": f"{symbol} Limited",
    }


def document(revenue, profit, *, start=None, end="2026-09-30"):
    """A results document; ``start`` gives its quarter context a period."""
    period = (
        f'<xbrli:context id="OneD"><xbrli:period><xbrli:startDate>{start}'
        f"</xbrli:startDate><xbrli:endDate>{end}</xbrli:endDate></xbrli:period>"
        "</xbrli:context>"
        if start
        else ""
    )
    return (
        f"<xbrli:xbrl>{period}"
        f'<in-capmkt:RevenueFromOperations contextRef="OneD">{revenue}'
        "</in-capmkt:RevenueFromOperations>"
        f'<in-capmkt:ProfitLossForPeriod contextRef="OneD">{profit}'
        "</in-capmkt:ProfitLossForPeriod>"
        "</xbrli:xbrl>"
    )


def _seq(url):
    return re.search(r"_(\d+)_WEB", url).group(1)


class FakeFetcher:
    def __init__(self, documents):
        self.documents = documents
        self.asked = []

    def fetch_many(self, urls):
        self.asked += [_seq(url) for url in urls]
        return [self.documents.get(_seq(url)) for url in urls]


class FakeRepository:
    def __init__(self, market="NSE", stored=None):
        self.market = market
        self.stored = dict(stored or {})
        self.upserted = []
        self.filing_reads = []
        self.state_reads = []
        self.filings = {}
        self.basis = {}
        self.basis_writes = []
        self.publish = None

    def latest_publish_time(self):
        return self.publish

    def has_rows(self, table):
        return bool(self.stored)

    def quarterly_filing_state(self, symbols=None):
        self.state_reads.append(None if symbols is None else sorted(set(symbols)))
        return {k: v for k, v in self.stored.items() if symbols is None or k[0] in set(symbols)}

    def upsert_quarterly_filings(self, rows):
        self.upserted += rows
        return len(rows)

    # What `workers.result_objects` reads and writes: this run's filings as the table now holds them.
    def writes_objects(self):
        return True

    def result_filings_after(self, period_end):
        return [row for row in self.upserted if row["period_end"] > period_end]

    def put_result_quarter(self, end, feed_fields, feed, line_fields, lines):
        self.result_quarters = {**getattr(self, "result_quarters", {}), end: (feed, lines)}
        return True

    # What `recompose_quarters` reads and writes; the valuation basis reads
    # the same filings after it.
    def quarterly_filings(self, symbols):
        self.filing_reads.append(list(symbols))
        return {s: self.filings[s] for s in symbols if s in self.filings}

    @property
    def redrawn(self):
        return self.filing_reads[0] if self.filing_reads else []

    def valuation_basis_periods(self, symbols):
        return {s: self.basis[s] for s in symbols if s in self.basis}

    def upsert_valuation_basis(self, rows):
        self.basis_writes.append(rows)
        return len(rows)

    def financial_statement_rows(self, symbols):
        return []

    def upsert_financial_statements(self, rows):
        return len(rows)


class FilingsRun(unittest.TestCase):
    def run_worker(self, records, documents, repo=None, **kwargs):
        repo = repo or FakeRepository()
        fetcher = FakeFetcher(documents)
        windows = []

        def loader(start, end):
            windows.append((end - start).days)
            return records

        counts = run(
            repo, index_records_loader=loader, fetcher=fetcher, today=TODAY, **kwargs
        )
        return counts, repo, fetcher, windows


class StoreTests(FilingsRun):
    RECORDS = [
        filing("AAA", "30-SEP-2026", 2, broadcast="13-Oct-2026 17:24:12"),
        filing("AAA", "30-SEP-2026", 1, consolidated=False),
    ]
    DOCUMENTS = {"1": document(2700, 420), "2": document(2732, 419)}

    def test_an_empty_table_is_built_from_the_whole_index(self):
        _, _, _, windows = self.run_worker(self.RECORDS, self.DOCUMENTS)
        self.assertEqual(windows, [FULL_LOOKBACK_DAYS])

    def test_each_filing_is_stored_parsed_and_stamped_in_exchange_time(self):
        counts, repo, _, _ = self.run_worker(self.RECORDS, self.DOCUMENTS)
        self.assertEqual(counts["stored"], 2)
        row = next(r for r in repo.upserted if r["is_consolidated"])
        self.assertEqual(
            (row["symbol"], row["period_end"], row["seq_id"], row["taxonomy"]),
            ("AAA", "2026-09-30", "2", "INDAS"),
        )
        self.assertEqual(row["lines"]["revenue"], 2732)
        self.assertEqual(row["lines"]["pat"], 419)
        self.assertIsNone(row["lines"]["pbt"])
        self.assertEqual(row["filed_at"], "2026-10-13T17:24:12+05:30")
        # The quarter was first announced by the standalone filing a minute
        # earlier; both bases carry that time.
        self.assertEqual(row["broadcast_at"], "2026-10-13T17:23:17+05:30")
        self.assertEqual(row["parser_version"], PARSER_VERSION)
        # What the Results page shows and links to.
        self.assertEqual(row["company"], "AAA Limited")
        self.assertEqual(row["viewer_url"], f"{ARCHIVE}/INTEGRATED_FILING_INDAS_2_iXBRL_WEB.html")

    def test_a_filing_without_a_name_or_rendering_beside_one_with_them_is_written(self):
        # One row with both fields and one without: pandas would give the
        # second NaN, which no JSON body can carry.
        bare = {**self.RECORDS[1], "cmName": None, "ixbrl": None}
        _, repo, _, _ = self.run_worker([self.RECORDS[0], bare], self.DOCUMENTS)
        row = next(r for r in repo.upserted if not r["is_consolidated"])
        self.assertIsNone(row["company"])
        self.assertIsNone(row["viewer_url"])
        json.dumps(repo.upserted, allow_nan=False)

    def test_an_absent_rendering_is_stored_as_none_not_as_the_archive_folder(self):
        records = [{**self.RECORDS[0], "ixbrl": "https://archive.example/corporate/null"}]
        _, repo, _, _ = self.run_worker(records, self.DOCUMENTS)
        self.assertIsNone(repo.upserted[0]["viewer_url"])

    def test_the_companies_stored_for_are_redrawn_on_the_stock_page(self):
        _, repo, _, _ = self.run_worker(self.RECORDS, self.DOCUMENTS)
        self.assertEqual(repo.redrawn, ["AAA"])

    def test_a_half_year_revision_keeps_the_quarter_it_revised(self):
        # J&KBANK, Sep 2026: a minute after the quarter's filing, a revision
        # carrying only the half year. Read as the quarter it doubled revenue.
        records = [
            filing("JKB", "30-SEP-2026", 5, broadcast="22-Oct-2026 15:11:12"),
            filing("JKB", "30-SEP-2026", 6, broadcast=None, revised="22-OCT-2026 15:12:10"),
        ]
        documents = {
            "5": document(1822, 553, start="2026-07-01"),
            "6": document(3539, 982, start="2026-04-01"),
        }
        counts, repo, fetcher, _ = self.run_worker(records, documents)
        (row,) = repo.upserted
        self.assertEqual(row["lines"]["revenue"], 1822)
        self.assertEqual(row["document_url"], records[0]["xbrl"])
        # Stored under the revision's id, so the next run does not fetch it again.
        self.assertEqual(row["seq_id"], "6")
        self.assertEqual(fetcher.asked, ["6", "5"])
        self.assertEqual(counts["failed"], 0)

    def test_a_half_year_with_no_quarter_beside_it_is_stored_as_nothing(self):
        # BETA, Sep 2025, filed as an SME: its half year showed as the quarter.
        records = [filing("BETA", "30-SEP-2025", 7)]
        _, repo, _, _ = self.run_worker(
            records, {"7": document(204, 24, start="2025-04-01", end="2025-09-30")}
        )
        (row,) = repo.upserted
        self.assertIsNone(row["lines"]["revenue"])
        self.assertIsNone(row["lines"]["net_profit"])

    def test_an_sme_half_year_is_stored_as_filed_beside_empty_quarter_lines(self):
        # ANAWIL, Sep 2026: one filing, 1 Apr - 30 Sep. No reader of a quarter may see it.
        records = [filing("ANAWIL", "30-SEP-2026", 9, consolidated=False, taxonomy="NONINDAS")]
        _, repo, _, _ = self.run_worker(
            records, {"9": document(1539672000, 143869000, start="2026-04-01")}
        )
        (row,) = repo.upserted
        lines = row["lines"]
        self.assertIsNone(lines["revenue"])
        self.assertEqual(lines["period_days"], 182)
        self.assertEqual(lines["cumulative"]["revenue"], 1539672000)
        self.assertEqual(lines["cumulative"]["pat"], 143869000)

    def test_a_stored_half_year_gives_the_screen_no_quarter_to_grow_from(self):
        flat = {"symbol": "ANAWIL", "period_end": "2026-09-30", "filed_at": "2026-11-06T18:23:42+05:30", "taxonomy": "NONINDAS", "revenue": 1539672000, "net_profit": 143869000, "period_days": 182}
        self.assertTrue(facts_frame([flat], "Asia/Kolkata").empty)

    def test_a_quarter_is_stored_without_a_period_length(self):
        _, repo, _, _ = self.run_worker(
            [filing("AAA", "30-SEP-2026", 1)], {"1": document(100, 10, start="2026-07-01")}
        )
        self.assertNotIn("period_days", repo.upserted[0]["lines"])

    def test_a_half_year_is_stored_as_the_quarter_after_the_first_quarter(self):
        # MTARTECH, Oct 2026: the only Sep filing stated 1 Apr - 30 Sep. Stored
        # as nothing, the feed hid the company's result.
        q1 = {"revenue": 3607, "net_profit": 505, "pat": 505, "pbt": 676,
              "interest": 158, "depreciation": 95, "tax": 171, "other_income": 80,
              "eps": 16.4, "operating_profit": 929}
        repo = FakeRepository()
        repo.filings = {"MTAR": [{"period_end": "2026-06-30", "is_consolidated": False, "lines": q1}]}
        records = [filing("MTAR", "30-SEP-2026", 8, consolidated=False)]
        counts, repo, _, _ = self.run_worker(
            records,
            {"8": document(7675, 1101, start="2026-04-01")},
            repo=repo,
        )
        row = repo.upserted[-1]
        self.assertEqual(row["lines"]["revenue"], 7675 - 3607)
        self.assertEqual(row["lines"]["net_profit"], 1101 - 505)
        self.assertIsNone(row["lines"]["eps"])
        self.assertEqual(counts["derived"], 1)

    def test_a_half_year_is_not_read_against_the_other_basis(self):
        q1 = {"revenue": 3607, "net_profit": 505}
        repo = FakeRepository()
        repo.filings = {"MTAR": [{"period_end": "2026-06-30", "is_consolidated": True, "lines": q1}]}
        counts, repo, _, _ = self.run_worker(
            [filing("MTAR", "30-SEP-2026", 8, consolidated=False)],
            {"8": document(7675, 1101, start="2026-04-01")},
            repo=repo,
        )
        self.assertEqual(counts["derived"], 0)
        self.assertIsNone(repo.upserted[-1]["lines"]["revenue"])

    def test_a_blocked_archive_stops_the_run_after_the_batch(self):
        # 30 Oct 2026: the archive answered a burst with 403; the run asked for
        # all 680 anyway. It stops after the batch that was mostly refused.
        records = [filing(f"S{n}", "30-SEP-2026", 100 + n) for n in range(130)]

        class Blocked(FakeFetcher):
            forbidden = 0

            def fetch_many(self, urls):
                self.forbidden = len(urls)
                return super().fetch_many(urls)

        repo = FakeRepository()
        fetcher = Blocked({})
        counts = run(repo, index_records_loader=lambda a, b: records, fetcher=fetcher, today=TODAY)
        self.assertEqual(len(fetcher.asked), 60)
        self.assertEqual(counts["deferred"], 70)

    def _blocked_run(self, total, refused):
        records = [filing(f"S{n}", "30-SEP-2026", 100 + n) for n in range(total)]

        class Partly(FakeFetcher):
            forbidden = 0

            def fetch_many(self, urls):
                self.forbidden = len(urls) * refused // 100
                return super().fetch_many(urls)

        fetcher = Partly({})
        counts = run(
            FakeRepository(), index_records_loader=lambda a, b: records,
            fetcher=fetcher, today=TODAY,
        )
        return counts, fetcher

    def test_a_batch_refused_by_under_half_does_not_stop_the_run(self):
        counts, fetcher = self._blocked_run(130, refused=30)  # percent of each batch
        self.assertEqual(len(fetcher.asked), 130)
        self.assertEqual(counts["blocked"], 0)

    def test_a_block_on_the_last_batch_defers_nothing(self):
        counts, _ = self._blocked_run(50, refused=100)
        self.assertEqual((counts["blocked"], counts["deferred"]), (1, 0))

    def test_each_batch_takes_at_least_the_minimum_time(self):
        # The archive refuses a burst; the pause per batch keeps the rate down.
        records = [filing(f"S{n}", "30-SEP-2026", 100 + n) for n in range(130)]
        now = [0.0]
        pauses = []

        def sleep(seconds):
            pauses.append(seconds)
            now[0] += seconds

        run(
            FakeRepository(), index_records_loader=lambda a, b: records,
            fetcher=FakeFetcher({}), today=TODAY, clock=lambda: now[0], sleep=sleep,
        )
        self.assertEqual(pauses, [2.5, 2.5, 2.5])

    def test_an_unfetchable_earlier_filing_is_asked_for_again(self):
        records = [
            filing("JKB", "30-SEP-2026", 5, broadcast="22-Oct-2026 15:11:12"),
            filing("JKB", "30-SEP-2026", 6, broadcast=None, revised="22-OCT-2026 15:12:10"),
        ]
        counts, repo, _, _ = self.run_worker(
            records, {"6": document(3539, 982, start="2026-04-01")}
        )
        self.assertEqual(repo.upserted, [])
        self.assertEqual(counts["failed"], 1)

    def test_a_taxonomy_that_is_not_read_is_never_fetched(self):
        records = [filing("XYZ", "30-SEP-2026", 9, taxonomy="UNKNOWN")]
        _, repo, fetcher, _ = self.run_worker(records, {"9": document(1, 1)})
        self.assertEqual(fetcher.asked, [])
        self.assertEqual(repo.upserted, [])

    def test_a_bank_is_stored_from_its_own_statement(self):
        # SOUTHBANK, 15 Oct 2026: filed that evening, absent from the page
        # for a week while the worker left banks to the vendor.
        bank = (
            '<xbrli:xbrl><in-capmkt:InterestEarned contextRef="OneD">2796'
            '</in-capmkt:InterestEarned><in-capmkt:InterestExpended contextRef="OneD">1680'
            '</in-capmkt:InterestExpended><in-capmkt:OtherIncome contextRef="OneD">468'
            '</in-capmkt:OtherIncome><in-capmkt:ProfitLossForThePeriod contextRef="OneD">426'
            "</in-capmkt:ProfitLossForThePeriod></xbrli:xbrl>"
        )
        records = [filing("BNK", "30-SEP-2026", 9, taxonomy="BANKING")]
        _, repo, _, _ = self.run_worker(records, {"9": bank})
        lines = repo.upserted[0]["lines"]
        self.assertEqual((lines["revenue"], lines["net_profit"]), (1584, 426))
        self.assertEqual(repo.redrawn, ["BNK"])

    def test_a_document_that_cannot_be_fetched_is_asked_for_next_run(self):
        counts, repo, _, _ = self.run_worker(self.RECORDS, {"2": document(2732, 419)})
        self.assertEqual(counts["failed"], 1)
        self.assertEqual([r["seq_id"] for r in repo.upserted], ["2"])

    def attempts(self, records, documents, **kwargs):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "attempts.json")
            result = self.run_worker(records, documents, attempts_path=path, **kwargs)
            written = json.loads(Path(path).read_text()) if os.path.exists(path) else None
        return written, result

    def test_a_failed_fetch_is_written_with_the_archives_answer(self):
        written, _ = self.attempts(self.RECORDS, {"2": document(2732, 419)})
        self.assertEqual(
            [(a["seq_id"], a["status"], a["http_code"]) for a in written["attempts"]],
            [("1", "fetch_failed", 0)],
        )

    def test_a_stored_filing_is_not_listed(self):
        written, _ = self.attempts(self.RECORDS, self.DOCUMENTS)
        self.assertEqual(written["attempts"], [])

    def test_a_format_the_parser_does_not_read_is_listed_on_a_full_run_only(self):
        records = [*self.RECORDS, filing("STAR", "30-SEP-2026", 9, taxonomy="UNKNOWN")]
        written, (_, _, fetcher, _) = self.attempts(records, self.DOCUMENTS, full=True)
        self.assertNotIn("9", fetcher.asked)
        self.assertEqual(
            [(a["symbol"], a["status"]) for a in written["attempts"]],
            [("STAR", "unsupported_format")],
        )
        short = FakeRepository(stored={("OLD", "2026-06-30", True): stored_row(7)})
        written, _ = self.attempts(records, self.DOCUMENTS, repo=short)
        self.assertEqual(written["attempts"], [])

    def test_an_unwritable_attempts_file_does_not_fail_the_run(self):
        counts, _, _, _ = self.run_worker(
            self.RECORDS, self.DOCUMENTS, attempts_path="/nonexistent-folder/a.json"
        )
        self.assertEqual(counts["stored"], 2)

    def test_dry_run_writes_nothing(self):
        counts, repo, _, _ = self.run_worker(self.RECORDS, self.DOCUMENTS, dry_run=True)
        self.assertEqual(counts["stored"], 2)
        self.assertEqual(repo.upserted, [])
        self.assertEqual(repo.redrawn, [])

    def test_a_market_with_no_filing_index_does_nothing(self):
        _, repo, fetcher, windows = self.run_worker(
            self.RECORDS, self.DOCUMENTS, repo=FakeRepository("US")
        )
        self.assertEqual((windows, fetcher.asked, repo.upserted), ([], [], []))


def stored_row(seq, *, version=PARSER_VERSION, broadcast="2026-07-14T19:04:04+05:30"):
    return {"seq_id": str(seq), "parser_version": version, "broadcast_at": broadcast}


class IncrementalTests(FilingsRun):
    def test_a_stored_filing_is_not_fetched_again(self):
        repo = FakeRepository(stored={("AAA", "2026-09-30", True): stored_row(2)})
        counts, _, fetcher, windows = self.run_worker(
            [filing("AAA", "30-SEP-2026", 2)], {"2": document(1, 1)}, repo=repo
        )
        self.assertEqual(windows, [DEFAULT_LOOKBACK_DAYS])
        self.assertEqual(fetcher.asked, [])
        self.assertEqual(counts["due"], 0)

    def test_a_revision_replaces_the_stored_filing_and_keeps_its_first_broadcast(self):
        repo = FakeRepository(stored={("AAA", "2026-06-30", True): stored_row(1)})
        records = [
            filing("AAA", "30-JUN-2026", 5, broadcast=None, revised="12-Oct-2026 16:37:14")
        ]
        _, repo, fetcher, _ = self.run_worker(records, {"5": document(9, 1)}, repo=repo)
        self.assertEqual(fetcher.asked, ["5"])
        row = repo.upserted[0]
        self.assertEqual(row["filed_at"], "2026-10-12T16:37:14+05:30")
        self.assertEqual(row["broadcast_at"], "2026-07-14T19:04:04+05:30")

    def test_a_filing_parsed_by_an_older_parser_is_read_again(self):
        repo = FakeRepository(
            stored={("AAA", "2026-09-30", True): stored_row(2, version=PARSER_VERSION - 1)}
        )
        _, _, fetcher, _ = self.run_worker(
            [filing("AAA", "30-SEP-2026", 2)], {"2": document(1, 1)}, repo=repo
        )
        self.assertEqual(fetcher.asked, ["2"])

    def test_full_reads_the_whole_index_even_when_the_table_is_built(self):
        repo = FakeRepository(stored={("AAA", "2026-09-30", True): stored_row(2)})
        _, _, _, windows = self.run_worker([], {}, repo=repo, full=True)
        self.assertEqual(windows, [FULL_LOOKBACK_DAYS])
        self.assertEqual(repo.state_reads, [None])  # every stored key

    def test_the_results_pages_quarter_is_rewritten_with_the_filings_stored(self):
        repo = FakeRepository(stored={("AAA", "2026-09-30", True): stored_row(1)})
        self.run_worker([filing("AAA", "30-SEP-2026", 2)], {"2": document(2732, 419)}, repo=repo)
        self.assertEqual(list(repo.result_quarters), ["2026-09-30"])
        feed, lines = repo.result_quarters["2026-09-30"]
        self.assertEqual((feed[0][0], lines[0][0]), ("AAA", "AAA"))

    def test_the_daily_run_rewrites_every_quarters_results_and_a_dry_run_none(self):
        repo = FakeRepository()
        self.run_worker([], {}, repo=repo, full=True)
        self.assertEqual(len(repo.result_quarters), 13)
        dry = FakeRepository()
        self.run_worker([], {}, repo=dry, full=True, dry_run=True)
        self.assertFalse(hasattr(dry, "result_quarters"))

    def test_an_incremental_run_reads_the_stored_keys_of_the_indexed_companies_only(self):
        # A revision of AAA's stored quarter still replaces its row, AAA's
        # unrevised quarter is not fetched again, and ZZZ -- outside the
        # window -- is neither read nor re-stored.
        repo = FakeRepository(stored={
            ("AAA", "2026-06-30", True): stored_row(1),
            ("AAA", "2026-09-30", True): stored_row(2),
            ("ZZZ", "2026-09-30", True): stored_row(3),
        })
        records = [
            filing("AAA", "30-JUN-2026", 5, broadcast=None, revised="12-Oct-2026 16:37:14"),
            filing("AAA", "30-SEP-2026", 2),
        ]
        _, repo, fetcher, windows = self.run_worker(
            records, {"5": document(9, 1), "2": document(1, 1)}, repo=repo
        )
        self.assertEqual(windows, [DEFAULT_LOOKBACK_DAYS])
        self.assertEqual(repo.state_reads, [["AAA"]])
        self.assertEqual(fetcher.asked, ["5"])
        self.assertEqual(
            [(r["symbol"], r["period_end"], r["seq_id"]) for r in repo.upserted],
            [("AAA", "2026-06-30", "5")],
        )

    def test_an_empty_index_window_reads_no_stored_key(self):
        repo = FakeRepository(stored={("AAA", "2026-09-30", True): stored_row(2)})
        counts, repo, _, _ = self.run_worker([], {}, repo=repo)
        self.assertEqual((repo.state_reads, counts["due"]), ([[]], 0))

    def test_tonights_results_come_before_older_filings_when_time_runs_out(self):
        records = [
            filing("OLD", "30-JUN-2026", 1, broadcast="14-Jul-2026 19:00:00"),
            filing("NEW", "30-SEP-2026", 2, broadcast="13-Oct-2026 17:00:00"),
        ]
        ticks = iter([0, 0, 0, 0, 100])
        with mock.patch("workers.quarterly_filings.BATCH_SIZE", 1):
            counts, _, fetcher, _ = self.run_worker(
                records,
                {"1": document(1, 1), "2": document(2, 2)},
                time_budget_seconds=50,
                clock=lambda: next(ticks),
            )
        self.assertEqual(fetcher.asked, ["2"])
        self.assertEqual(counts["deferred"], 1)


class WorkflowTests(unittest.TestCase):
    def text(self, name):
        return (Path(__file__).resolve().parents[1] / ".github" / "workflows" / name).read_text()

    def test_the_filings_workflow_stores_then_records_events(self):
        text = self.text("quarterly-filings.yml")
        self.assertIn("python -m workers.quarterly_filings", text)
        self.assertLess(
            text.index("python -m workers.quarterly_filings"),
            text.index("python -m workers.market_events"),
        )

    def test_the_filings_workflow_is_dispatched_from_outside_only(self):
        # cron-job.org dispatches it; a GitHub schedule beside that would run
        # every slot twice.
        text = self.text("quarterly-filings.yml")
        self.assertIn("workflow_dispatch:", text)
        self.assertNotIn("schedule:", text)
        self.assertIn("inputs.full && '--full'", text)

    def test_the_screener_reads_the_store_and_keeps_no_filings_cache(self):
        text = self.text("daily-stock-screener.yml")
        self.assertNotIn("quarterly_results_cache", text)


def stored_quarter(symbol, period_end, net_profit, *, operating_profit=200.0):
    """A stored filing as `quarterly_filings` returns it."""
    return {
        "symbol": symbol,
        "period_end": period_end,
        "is_consolidated": True,
        "filed_at": "2026-10-08T18:00:00+05:30",
        "taxonomy": "INDAS",
        "lines": {
            "revenue": 1000.0, "pat": net_profit, "net_profit": net_profit,
            "operating_profit": operating_profit, "pbt": 130.0, "interest": 10.0,
            "other_income": 20.0,
        },
    }


class BasisScopeTests(FilingsRun):
    """The valuation basis: touched companies every run, the window once per publish."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.marker = os.path.join(folder.name, "basis-marker")
        self.repo = FakeRepository(stored={
            ("AAA", "2026-09-30", True): stored_row(2),
            ("BBB", "2026-09-30", True): stored_row(3),
        })
        self.records = [filing("AAA", "30-SEP-2026", 2), filing("BBB", "30-SEP-2026", 3)]

    def basis_reads(self, **kwargs):
        before = len(self.repo.filing_reads)
        self.run_worker(self.records, {}, repo=self.repo, basis_marker_path=self.marker, **kwargs)
        return [sorted(read) for read in self.repo.filing_reads[before:]]

    def test_a_publish_triggers_the_window_refresh_exactly_once(self):
        self.repo.publish = "2026-11-16T15:40:00+00:00"
        self.assertEqual(self.basis_reads(), [["AAA", "BBB"]])
        self.assertEqual(self.basis_reads(), [])  # nothing stored, publish covered
        self.assertEqual(self.basis_reads(), [])
        self.repo.publish = "2026-11-16T17:40:00+00:00"  # the next publish
        self.assertEqual(self.basis_reads(), [["AAA", "BBB"]])
        self.assertEqual(self.basis_reads(), [])

    def test_a_run_refreshes_the_companies_it_stored(self):
        self.repo.publish = "2026-11-16T15:40:00+00:00"
        self.basis_reads()
        self.records.append(filing("AAA", "30-JUN-2026", 7))
        _, repo, _, _ = self.run_worker(
            self.records, {"7": document(9, 1)}, repo=self.repo, basis_marker_path=self.marker
        )
        # The stock page redraw, then the basis: AAA alone, not the window.
        self.assertEqual(repo.filing_reads[-2:], [["AAA"], ["AAA"]])

    def test_a_full_run_refreshes_the_window_even_when_the_publish_is_covered(self):
        self.repo.publish = "2026-11-16T15:40:00+00:00"
        self.basis_reads()
        self.assertEqual(self.basis_reads(full=True), [["AAA", "BBB"]])

    def test_a_failed_refresh_leaves_the_publish_to_the_next_run(self):
        self.repo.publish = "2026-11-16T15:40:00+00:00"
        broken = self.repo.upsert_valuation_basis
        self.repo.upsert_valuation_basis = lambda rows: (_ for _ in ()).throw(RuntimeError("down"))
        self.repo.filings = {"AAA": [stored_quarter("AAA", q, 1.0) for q in ValuationBasisRefresh.QUARTERS]}
        self.basis_reads()
        self.repo.upsert_valuation_basis = broken
        self.assertEqual(self.basis_reads(), [["AAA", "BBB"]])

    def test_without_a_marker_every_run_refreshes_the_window(self):
        self.repo.publish = "2026-11-16T15:40:00+00:00"
        for _ in range(2):
            self.run_worker(self.records, {}, repo=self.repo)
        self.assertEqual([sorted(r) for r in self.repo.filing_reads], [["AAA", "BBB"]] * 2)


class ValuationBasisRefresh(unittest.TestCase):
    QUARTERS = ("2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30")

    def refresh(self, filings, basis=None):
        repo = FakeRepository()
        repo.filings = filings
        repo.basis = basis or {}
        refresh_valuation_basis(repo, list(filings), TODAY, "Asia/Kolkata")
        return [row for rows in repo.basis_writes for row in rows]

    def test_a_filed_quarter_moves_the_trailing_year_the_same_evening(self):
        filings = {"AAA": [stored_quarter("AAA", q, 100.0) for q in self.QUARTERS]}
        filings["AAA"][-1]["lines"]["net_profit"] = 500.0
        [row] = self.refresh(filings, {"AAA": "2026-06-30"})
        self.assertEqual(row["net_profit_ttm"], 800.0)
        self.assertEqual(row["ebitda_ttm"], 800.0)
        self.assertEqual(row["period_end"], "2026-09-30")
        self.assertEqual(row["statement_basis"], "consolidated")
        # Never the evening run's columns: shares and equity stand.
        self.assertNotIn("shares_outstanding", row)

    def test_a_vendor_year_running_later_is_left_alone(self):
        filings = {"AAA": [stored_quarter("AAA", q, 100.0) for q in self.QUARTERS]}
        self.assertEqual(self.refresh(filings, {"AAA": "2026-12-31"}), [])

    def test_a_line_the_filings_cannot_support_is_not_written(self):
        filings = {
            "AAA": [stored_quarter("AAA", q, 100.0) for q in self.QUARTERS],
            "BBB": [stored_quarter("BBB", q, 50.0) for q in self.QUARTERS],
        }
        filings["AAA"][0]["lines"]["operating_profit"] = None
        rows = {row["symbol"]: row for row in self.refresh(filings)}
        self.assertNotIn("ebitda_ttm", rows["AAA"])
        self.assertEqual(rows["AAA"]["net_profit_ttm"], 400.0)
        self.assertEqual(rows["BBB"]["ebitda_ttm"], 800.0)


if __name__ == "__main__":
    unittest.main()


class FetcherStatusTests(unittest.TestCase):
    def test_an_error_page_served_with_200_is_logged_as_no_document(self):
        from screener.quarterly_results import DocumentFetcher

        class Session:
            def get(self, url, timeout):
                return SimpleNamespace(status_code=200, text="<html>Access Denied</html>")

        fetcher = DocumentFetcher(retries=1, session_factory=Session)
        self.assertEqual(fetcher.fetch_many(["u"]), [None])
        self.assertEqual(fetcher.statuses, {"u": 0})
