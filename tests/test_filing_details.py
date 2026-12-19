"""Segments and balance sheets read from results filings, and their backfill."""

import json
import unittest
from pathlib import Path
from unittest import mock

from screener.filing_details import PARSER_VERSION, detail_row, parse_details
from storage.d1_layout import HAND_LAID
from tests.test_d1_backend import repository, sqlite_session
from tests.test_quarterly_filings import FakeRepository, FilingsRun, document, filing
from workers import filing_details


def fact(tag, value, context="OneD"):
    return f'<in-capmkt:{tag} contextRef="{context}" decimals="-5" unitRef="INR">{value}</in-capmkt:{tag}>'


def segment_document(rows, *, revenue, other_income=0, between=0, kind="Multi segment", note="", extra=""):
    """``rows``: (name, revenue, result, assets, liabilities), laid out as NSE's filings are."""
    facts = [
        fact("IsCompanyReportingMultisegmentOrSingleSegment", kind),
        fact("RevenueFromOperations", revenue),
        fact("OtherIncome", other_income),
        fact("InterSegmentRevenue", between),
        fact("SegmentRevenue", sum(row[1] for row in rows)),
        fact("DisclosureOfNotesOnSegmentsExplanatoryTextBlock", note),
    ]
    for place, (name, sales, result, assets, liabilities) in enumerate(rows, 1):
        for context, tag, value, held in (
            (f"OneReportable{place}", "SegmentRevenue", sales, "D"),
            (f"OneReportableFinance{place}", "SegmentProfitLossBeforeTaxAndFinanceCosts", result, "D"),
            (f"OneReportable3{place}", "SegmentAssets", assets, "I"),
            (f"OneReportable4{place}", "SegmentLiabilities", liabilities, "I"),
        ):
            facts.append(fact("DescriptionOfReportableSegment", name, f"{context}D"))
            facts.append(fact(tag, value, f"{context}{held}"))
        # The half year to date stands beside the quarter in every filing.
        facts.append(fact("DescriptionOfReportableSegment", name, f"FourReportable{place}D"))
        facts.append(fact("SegmentRevenue", sales * 2, f"FourReportable{place}D"))
    return f"<xbrli:xbrl>{''.join(facts)}{extra}</xbrli:xbrl>"


TWO = [("(a) Cement &amp; Clinker", 900, 120, 2000, 700), ("- Power", 150, 30, 400, 100)]


def segments_of(*args, taxonomy="INDAS", **kwargs):
    return parse_details(segment_document(*args, **kwargs), taxonomy)["segments"]


class SegmentTests(unittest.TestCase):
    def test_a_segment_is_one_row_of_its_four_figures(self):
        table = segments_of(TWO, revenue=1000, between=50)
        self.assertEqual(
            table["rows"][0],
            {"name": "Cement & Clinker", "revenue": 900, "result": 120, "assets": 2000, "liabilities": 700},
        )
        self.assertEqual([row["name"] for row in table["rows"]], ["Cement & Clinker", "Power"])
        self.assertEqual((table["basis"], table["inter_segment"], table["revenue"]), ("business", 50, 1000))
        self.assertTrue(table["reconciled"])
        self.assertNotIn("note", table)

    def test_segments_may_split_total_income(self):
        self.assertTrue(segments_of(TWO, revenue=1000, other_income=50)["reconciled"])

    def test_a_business_being_sold_is_not_in_revenue(self):
        rows = [*TWO, ("Surface Technologies - Discontinued", 80, 5, 60, 20)]
        self.assertTrue(segments_of(rows, revenue=1050)["reconciled"])
        self.assertFalse(segments_of([*TWO, ("Paints", 80, 5, 60, 20)], revenue=1050)["reconciled"])

    def test_segments_that_differ_from_revenue_keep_the_companys_reason(self):
        # Reliance, Sep 2026: segment revenue includes GST.
        table = segments_of(TWO, revenue=900, note="Includes 150 of GST &lt;br /&gt; recovered.")
        self.assertFalse(table["reconciled"])
        self.assertEqual(table["note"], "Includes 150 of GST recovered.")

    def test_a_table_filed_as_zeros_is_not_a_segment_table(self):
        self.assertIsNone(segments_of([("Exempted", 0, 0, 0, 0)], revenue=7327))

    def test_a_table_listing_other_segments_is_left_out_not_matched(self):
        text = segment_document(TWO, revenue=1050).replace(
            fact("DescriptionOfReportableSegment", "- Power", "OneReportable32D"),
            fact("DescriptionOfReportableSegment", "Unallocable", "OneReportable32D"),
        )
        rows = parse_details(text, "INDAS")["segments"]["rows"]
        self.assertEqual([row["assets"] for row in rows], [None, None])
        self.assertEqual([row["liabilities"] for row in rows], [700, 100])

    def test_the_basis_is_what_the_company_says(self):
        self.assertEqual(segments_of(TWO, revenue=1050, kind="Geographical")["basis"], "geography")
        single = fact("IsCompanyReportingMultisegmentOrSingleSegment", "Single segment") + fact(
            "DescriptionOfSingleSegment", "Hospitals"
        )
        self.assertEqual(parse_details(single, "INDAS")["segments"], {"basis": "single", "name": "Hospitals"})

    def test_a_banks_segments_add_up_to_its_total_income(self):
        text = segment_document(TWO, revenue=0).replace("RevenueFromOperations", "InterestEarned").replace(
            fact("InterestEarned", 0), fact("InterestEarned", 1000)
        ).replace(fact("OtherIncome", 0), fact("OtherIncome", 50))
        self.assertTrue(parse_details(text, "BANKING")["segments"]["reconciled"])


class BalanceTests(unittest.TestCase):
    def read(self, taxonomy="INDAS", **lines):
        return parse_details("".join(fact(tag, value, "OneI") for tag, value in lines.items()), taxonomy)["balance"]

    def test_borrowings_are_long_and_short_term(self):
        sheet = self.read(Assets=500, EquityAndLiabilities=500, Equity=300, BorrowingsNoncurrent=90, BorrowingsCurrent=10)
        self.assertEqual((sheet["equity"], sheet["borrowings"], sheet["total_assets"]), (300, 100, 500))

    def test_a_line_not_filed_is_not_a_zero(self):
        sheet = self.read(Assets=500, EquityAndLiabilities=500, BorrowingsNoncurrent=90, Goodwill=0)
        self.assertIsNone(sheet["borrowings"])
        self.assertIsNone(sheet["inventories"])
        self.assertEqual(sheet["goodwill"], 0)

    def test_no_sheet_where_none_is_filed_or_its_sides_differ(self):
        self.assertIsNone(self.read(Equity=300))
        self.assertIsNone(self.read(Assets=500, EquityAndLiabilities=400))
        self.assertIsNone(self.read(Assets=0, EquityAndLiabilities=0))

    def test_a_bank_files_its_own_sheet(self):
        sheet = self.read("BANKING", Assets=900, CapitalAndLiabilities=900, Capital=10, ReservesAndSurplus=80,
                          Deposits=700, Advances=600)
        self.assertEqual((sheet["equity"], sheet["deposits"], sheet["loans"]), (90, 700, 600))

    def test_an_insurer_is_not_read(self):
        self.assertIsNone(parse_details(segment_document(TWO, revenue=1), "LI"))


STORED = {"symbol": "KIMS", "period_end": "2026-09-30", "is_consolidated": True, "taxonomy": "INDAS",
          "document_url": "https://archive/1.xml"}


class BackfillRepository:
    market = "NSE"

    def __init__(self, filings, state=None):
        self.filings, self.state, self.written = filings, state or {}, []

    def stored_filing_documents(self):
        return self.filings

    def filing_detail_state(self):
        return self.state

    def upsert_filing_details(self, rows):
        self.written += rows
        return len(rows)


class Fetcher:
    def __init__(self, missing=(), forbidden=0):
        self.missing, self.forbidden, self.asked = missing, forbidden, []

    def fetch_many(self, urls):
        self.asked += urls
        return [None if url in self.missing else segment_document(TWO, revenue=1050) for url in urls]


def backfill(repo, fetcher, **options):
    return filing_details.run(
        repo, fetcher=fetcher, sleep=lambda _s: None, **{"time_budget_seconds": 60, **options}
    )


class BackfillTests(unittest.TestCase):
    key = ("KIMS", "2026-09-30", True)

    def test_only_what_is_not_read_from_its_document_is_due(self):
        current = {self.key: (STORED["document_url"], PARSER_VERSION)}
        self.assertEqual(filing_details.due_details([STORED], current), [])
        for stale in ({}, {self.key: ("https://archive/0.xml", PARSER_VERSION)},
                      {self.key: (STORED["document_url"], PARSER_VERSION - 1)}):
            self.assertEqual(filing_details.due_details([STORED], stale), [STORED])
        self.assertEqual(filing_details.due_details([{**STORED, "taxonomy": "LI"}], {}), [])

    def test_newest_quarters_are_read_first_and_a_failed_fetch_is_left_due(self):
        older = {**STORED, "period_end": "2025-06-30", "document_url": "https://archive/0.xml"}
        repo, fetcher = BackfillRepository([older, STORED]), Fetcher(missing=("https://archive/0.xml",))
        counts = backfill(repo, fetcher)
        self.assertEqual(fetcher.asked, ["https://archive/1.xml", "https://archive/0.xml"])
        self.assertEqual(counts, {"due": 2, "stored": 1, "failed": 1})
        self.assertEqual([row["period_end"] for row in repo.written], ["2026-09-30"])

    def test_it_stops_on_a_block_on_its_budget_and_writes_nothing_dry(self):
        many = [{**STORED, "symbol": f"S{n}"} for n in range(filing_details.BATCH_SIZE * 2)]
        refused = Fetcher(forbidden=filing_details.BATCH_SIZE)
        backfill(BackfillRepository(many), refused)
        self.assertEqual(len(refused.asked), filing_details.BATCH_SIZE)
        late = Fetcher()
        backfill(BackfillRepository(many), late, time_budget_seconds=0)
        self.assertEqual(late.asked, [])
        repo = BackfillRepository([STORED])
        backfill(repo, Fetcher(), dry_run=True)
        self.assertEqual(repo.written, [])


class DetailsRepository(FakeRepository):
    details_fail = False

    def upsert_filing_details(self, rows):
        if self.details_fail:
            raise RuntimeError("no such table")
        self.details = rows


class LiveTests(FilingsRun):
    def store(self, repo):
        return self.run_worker([filing("TCS", "30-SEP-2026", 1)], {"1": document(100, 10)}, repo)[0]

    def test_a_new_filings_details_are_stored_beside_it(self):
        repo = DetailsRepository()
        self.store(repo)
        (stored,), (details,) = repo.upserted, repo.details
        self.assertNotIn("segments", stored["lines"])
        for field in ("symbol", "period_end", "is_consolidated", "document_url"):
            self.assertEqual(details[field], stored[field])
        self.assertEqual(details["parser_version"], PARSER_VERSION)

    def test_details_that_cannot_be_stored_do_not_lose_the_result(self):
        repo = DetailsRepository()
        repo.details_fail = True
        with self.assertLogs("workers.quarterly_filings", "WARNING"):
            self.assertEqual(self.store(repo)["stored"], 1)
        self.assertEqual(len(repo.upserted), 1)

    def test_a_document_the_details_cannot_be_read_from_does_not_lose_the_result(self):
        repo = DetailsRepository()
        with (
            mock.patch("screener.filing_details.parse_details", side_effect=ValueError),
            self.assertLogs("workers.quarterly_filings", "WARNING"),
        ):
            self.store(repo)
        self.assertEqual(len(repo.upserted), 1)


class LayoutTests(unittest.TestCase):
    def test_the_table_holds_every_field_of_a_row(self):
        ddl = HAND_LAID["filing_details"].read_text()
        for column in ("market", *detail_row(STORED, segment_document(TWO, revenue=1050))):
            self.assertIn(f'"{column}"', ddl)

    def test_every_step_that_reads_filings_writes_the_table_to_d1(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/quarterly-filings.yml").read_text()
        for module in ("workers.quarterly_filings", "workers.filing_details", "workers.bse_filings"):
            step = workflow[: workflow.index(f"python -m {module}")].rsplit("- name:", 1)[1]
            self.assertIn("TABLE_BACKEND_D1: filing_details,", step)

    def test_a_row_is_written_and_read_back_through_d1(self):
        session, db = sqlite_session(HAND_LAID["filing_details"].read_text())
        repo, row = repository(session), detail_row(STORED, segment_document(TWO, revenue=1050))
        repo.upsert_filing_details([row])
        segments, balance = db.execute("SELECT segments, balance FROM filing_details").fetchone()
        self.assertEqual((json.loads(segments), balance), (row["segments"], None))
        self.assertEqual(
            repo.filing_detail_state(), {BackfillTests.key: (STORED["document_url"], PARSER_VERSION)}
        )


if __name__ == "__main__":
    unittest.main()
