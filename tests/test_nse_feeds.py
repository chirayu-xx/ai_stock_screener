"""NSE's archive feeds, kept in R2 and turned into the index records the workers read.

The items and document lines are NSE's own, from 3 Dec 2026.
"""

import io
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest.mock import patch

from screener import nse_archive, quarterly_results
from screener.shareholding import quarter_filings
from workers import nse_feeds

RESULTS_LINK = "https://nsearchives.nseindia.com/corporate/xbrl/INTEGRATED_FILING_INDAS_1763189_03122026064233_WEB.xml"
REVISED_LINK = "https://nsearchives.nseindia.com/corporate/xbrl/INTEGRATED_FILING_INDAS_1763143_03122026051803_WEB.xml"
SHP_LINK = "https://nsearchives.nseindia.com/corporate/xbrl/SHP_1751875_03112026050144_WEB.xml"


def item(title, link, description, published):
    return (f"<item><title>{title}</title><link>{link}</link>"
            f"<description>{description}</description><pubDate>{published}</pubDate></item>")


def feed(*items):
    return '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>' + "".join(items) + "</channel></rss>"


RESULTS_FEED = feed(
    item("J.K.Shah Commerce Education Limited", RESULTS_LINK,
         "Integrated Filing- Financials|Original|", "03-Dec-2026 18:42:22"),
    item("Avio Smart Market Stack Limited", REVISED_LINK,
         "Integrated Filing- Financials|Revision|inadvertent omission of cash flow statement",
         "03-Dec-2026 17:17:07"),
)
SHP_FEED = feed(item(
    "360 ONE WAM LIMITED", SHP_LINK,
    "AS ON DATE : 30-Sep-2026 | PR_AND_PRGRP: 6.18 | PUBLIC_VAL: 16.18 | SUBMISSION_DT: 03-Nov-2026",
    "03-Dec-2026 11:34:29",
))


def results_document(symbol, nature="Consolidated", end="2026-09-30"):
    return (
        '<xbrli:xbrl><in-capmkt:DateOfEndOfReportingPeriod contextRef="OneD">'
        f'{end}</in-capmkt:DateOfEndOfReportingPeriod>'
        f'<in-capmkt:NatureOfReportStandaloneConsolidated contextRef="OneD">{nature}'
        '</in-capmkt:NatureOfReportStandaloneConsolidated>'
        f'<in-capmkt:Symbol contextRef="OneD">{symbol}</in-capmkt:Symbol></xbrli:xbrl>'
    )


SHP_DOCUMENT = '<xbrli:xbrl><in-bse-shp:Symbol contextRef="MainD">360ONE</in-bse-shp:Symbol></xbrli:xbrl>'
SYMBOL_CHANGES = (
    "NAME OF THE COMPANY,OLD SYMBOL,NEW SYMBOL,EFFECTIVE DATE\n"
    "ICICI Life Insurance Limited,ICICIPRULI,ICICILIFE,23-OCT-2026\n"
    "A Limited,AAA,BBB,01-JAN-2020\n"
    "A Limited,BBB,CCC,01-JAN-2021\n"
    "Old Co Limited,OLDCO,NEWCO,01-JAN-2019\n"
    "Another Limited,ZETA,OLDCO,01-JAN-2022\n"
)


class RecordTest(unittest.TestCase):
    def test_a_results_item_and_its_document_are_an_index_record(self):
        original, revised = nse_archive.parse_feed(RESULTS_FEED)
        record = nse_archive.results_record(original, results_document("JKSHAH"))
        self.assertEqual(record, {
            "symbol": "JKSHAH", "qe_Date": "30-Sep-2026", "consolidated": "Consolidated",
            "seq_Id": "if:1763189", "xbrl": RESULTS_LINK,
            "cmName": "J.K.Shah Commerce Education Limited", "broadcast_Date": "03-Dec-2026 18:42:22",
        })
        # A revision restates a quarter; its time is not the quarter's first broadcast.
        revision = nse_archive.results_record(revised, results_document("AVIOSMART", "Standalone"))
        self.assertNotIn("broadcast_Date", revision)
        self.assertEqual(revision["revised_Date"], "03-Dec-2026 17:17:07")

        index = quarterly_results.normalise_index([record, revision])
        self.assertEqual(
            [(r["Symbol"], r["Is_Consolidated"], r["Taxonomy"]) for r in index.to_dict("records")],
            [("AVIOSMART", False, "INDAS"), ("JKSHAH", True, "INDAS")],
        )
        self.assertEqual(list(quarterly_results.first_filings([record, revision])), [("JKSHAH", date(2026, 9, 30))])

    def test_an_escaped_symbol_is_read_as_traded(self):
        original, _ = nse_archive.parse_feed(RESULTS_FEED)
        self.assertEqual(nse_archive.results_record(original, results_document("GMRP&amp;UI"))["symbol"], "GMRP&UI")

    def test_a_document_that_names_no_symbol_is_no_record(self):
        original, _ = nse_archive.parse_feed(RESULTS_FEED)
        self.assertIsNone(nse_archive.results_record(original, "<xbrli:xbrl/>"))

    def test_a_shareholding_item_and_its_document_are_an_index_record(self):
        (entry,) = nse_archive.parse_feed(SHP_FEED)
        record = nse_archive.shareholding_record(entry, SHP_DOCUMENT)
        self.assertEqual(record["recordId"], "shp:1751875")
        self.assertEqual([(r["symbol"], r["period_end"]) for r in quarter_filings([record])],
                         [("360ONE", date(2026, 9, 30))])

    def test_symbol_changes_follow_to_the_current_symbol(self):
        changes = nse_archive.symbol_changes(SYMBOL_CHANGES)
        self.assertEqual(changes["ICICIPRULI"], "ICICILIFE")
        self.assertEqual((changes["AAA"], changes["BBB"]), ("CCC", "CCC"))
        # OLDCO was taken up again by another company: it is current, not renamed.
        self.assertNotIn("OLDCO", changes)


EQUITY_L = ("SYMBOL,NAME OF COMPANY, SERIES\n"
            "CRYSTALCP,Crystal Crop Protection Limited,EQ\n"
            "UPL,UPL Limited,EQ\nUPL-DVR,UPL Limited,EQ\n"
            "NAVKAR9,Navkar Urbanstructure Ltd.,EQ\n")
SME_L = "SYMBOL,NAME_OF_COMPANY,SERIES\nWATRANA,Watrana Rentals Limited,SM\n"
ARCHIVE = "https://nsearchives.nseindia.com/corporate/"
MEETINGS_FEED = feed(
    item("Crystal Crop Protection Limited", ARCHIVE + "alcrop_03122026134931_Board_meeting_Intimation.pdf",
         "Financial Results |Meeting Date: 08-Dec-2026", "03-Dec-2026 13:49:31"),
    item("Watrana Rentals Limited", ARCHIVE + "122026175621_Watrana_Intimation_of_BM_08122026.pdf",
         "Watrana Rentrals Limited has informed the Exchange about Board Meeting", "03-Dec-2026 17:56:21"),
    item("UPL Limited", ARCHIVE + "122026084429_Prior_Board_Meeting_Intimation_vf.pdf",
         "Fund Raising |Meeting Date: 08-Dec-2026", "03-Dec-2026 08:44:29"),
    item("Some Mutual Fund", ARCHIVE + "NAV_03122026.pdf", "NAV |Meeting Date: 08-Dec-2026", "03-Dec-2026 08:00:00"),
)


class NamedRecordTest(unittest.TestCase):
    symbols = nse_archive.company_symbols(EQUITY_L, SME_L)

    def test_company_names_map_to_symbols_on_both_boards(self):
        self.assertEqual(self.symbols["CRYSTAL CROP PROTECTION LIMITED"], "CRYSTALCP")
        self.assertEqual(self.symbols["WATRANA RENTALS LIMITED"], "WATRANA")
        # "Ltd." is "Limited"; a name two symbols share (a DVR) maps to neither.
        self.assertEqual(self.symbols["NAVKAR URBANSTRUCTURE LIMITED"], "NAVKAR9")
        self.assertNotIn("UPL LIMITED", self.symbols)

    def test_a_row_with_a_stray_field_is_read(self):
        # 11 Dec 2026: a list row with one comma too many failed the feeds job.
        symbols = nse_archive.company_symbols(EQUITY_L + "ABC,ABC Limited,EQ,extra\n")
        self.assertEqual(symbols["ABC LIMITED"], "ABC")
        self.assertEqual(symbols["CRYSTAL CROP PROTECTION LIMITED"], "CRYSTALCP")

    def test_an_item_is_placed_by_its_name_else_its_file_name(self):
        by_file = {"title": "Navkar Urban Structure", "link": ARCHIVE + "NAVKAR9_03122026165432_BM_Intimation.pdf"}
        self.assertEqual(nse_archive.symbol_for(by_file, self.symbols), "NAVKAR9")
        fund = {"title": "Some Mutual Fund", "link": ARCHIVE + "NAV_03122026.pdf"}
        self.assertIsNone(nse_archive.symbol_for(fund, self.symbols))

    def test_an_announcement_item_is_the_apis_record(self):
        entry = {"title": "UPL Limited", "link": ARCHIVE + "x.pdf", "published": "03-Dec-2026 18:42:22",
                 "description": "Schedule of analyst meet |SUBJECT: Analysts/Institutional Investor Meet/Con. Call Updates"}
        record = nse_archive.announcement_record(entry, "UPL")
        self.assertEqual((record["desc"], record["attchmntText"], record["seq_id"]),
                         ("Analysts/Institutional Investor Meet/Con. Call Updates", "Schedule of analyst meet",
                          ARCHIVE + "x.pdf"))
        bare = nse_archive.announcement_record({**entry, "description": "Outcome of board meeting"}, "UPL")
        self.assertEqual((bare["desc"], bare["attchmntText"]), ("", "Outcome of board meeting"))

    def test_a_meeting_item_is_the_apis_record_when_it_names_a_date(self):
        first, watrana, *_ = nse_archive.parse_feed(MEETINGS_FEED)
        self.assertEqual(
            nse_archive.meeting_record(first, "CRYSTALCP"),
            {"bm_symbol": "CRYSTALCP", "bm_date": "08-Dec-2026", "bm_purpose": "Financial Results",
             "bm_timestamp": "03-Dec-2026 13:49:31", "sm_name": "Crystal Crop Protection Limited"},
        )
        self.assertIsNone(nse_archive.meeting_record(watrana, "WATRANA"))

    def test_a_zip_is_saved_as_the_file_inside_it(self):
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as archive:
            archive.writestr("notice.pdf", b"%PDF-")
        answer = type("Answer", (), {"content": packed.getvalue(), "raise_for_status": lambda self: None})()
        with tempfile.TemporaryDirectory() as folder, patch("requests.get", return_value=answer):
            path = nse_archive.download(ARCHIVE + "notice.zip", Path(folder))
            self.assertEqual((path.name, path.read_bytes(), sorted(p.name for p in Path(folder).iterdir())),
                             ("notice.pdf", b"%PDF-", ["notice.pdf"]))


class FakeRepository:
    def __init__(self, held=None):
        self.held = held
        self.written = []

    def feed_object(self, feed):
        return self.held

    def put_feed_object(self, feed, rows):
        self.written.append(rows)
        self.held = rows


class FakeFetcher:
    def __init__(self, documents):
        self.documents = documents
        self.asked = []

    def fetch_many(self, urls):
        self.asked += urls
        return [self.documents.get(url) for url in urls]


def fetch(feeds):
    return lambda url: feeds[url]


class CollectTest(unittest.TestCase):
    TODAY = date(2026, 12, 3)

    def _collect(self, repo, documents, feed_text=RESULTS_FEED, **kwargs):
        fetcher = FakeFetcher(documents)
        rows = nse_feeds.collect(
            repo, "results", today=self.TODAY, fetcher=fetcher,
            fetch=fetch({nse_archive.FEEDS["results"]: feed_text,
                         nse_archive.SYMBOL_CHANGES_URL: SYMBOL_CHANGES}),
            **kwargs,
        )
        return rows, fetcher

    def test_new_items_are_read_once_and_kept(self):
        repo = FakeRepository(held=[])
        documents = {RESULTS_LINK: results_document("ICICIPRULI"), REVISED_LINK: results_document("AVIOSMART")}
        rows, fetcher = self._collect(repo, documents)
        self.assertEqual(fetcher.asked, [RESULTS_LINK, REVISED_LINK])
        # The document's symbol, as it trades now.
        self.assertEqual([r["record"]["symbol"] for r in rows], ["ICICILIFE", "AVIOSMART"])
        self.assertEqual(len(repo.written), 1)

        rows, fetcher = self._collect(repo, documents)
        self.assertEqual((fetcher.asked, len(repo.written)), ([], 1))
        self.assertEqual(len(rows), 2)

    def test_an_item_the_feed_dropped_is_still_kept(self):
        repo = FakeRepository(held=[])
        self._collect(repo, {RESULTS_LINK: results_document("JKSHAH"), REVISED_LINK: results_document("AVIOSMART")})
        rows, _ = self._collect(repo, {}, feed_text=feed())
        self.assertEqual(len(rows), 2)

    def test_an_unread_document_is_asked_again_up_to_the_limit(self):
        repo = FakeRepository(held=[])
        for _ in range(nse_feeds.MAX_TRIES + 1):
            rows, fetcher = self._collect(repo, {REVISED_LINK: results_document("AVIOSMART")})
        self.assertEqual(fetcher.asked, [])
        self.assertIsNone(rows[0]["record"])
        self.assertEqual(rows[0]["tries"], nse_feeds.MAX_TRIES)

    def test_old_items_age_out(self):
        old = {"title": "X", "link": "https://archive/X_1_2_WEB.xml", "description": "",
               "published": "01-Nov-2026 10:00:00", "record": {"symbol": "X"}, "tries": 1}
        repo = FakeRepository(held=[old])
        rows, _ = self._collect(repo, {}, feed_text=feed())
        self.assertEqual((rows, repo.written), ([], [[]]))

    def test_a_dry_run_or_no_r2_writes_nothing(self):
        documents = {RESULTS_LINK: results_document("JKSHAH"), REVISED_LINK: results_document("AVIOSMART")}
        repo = FakeRepository(held=[])
        self._collect(repo, documents, dry_run=True)
        self.assertEqual(repo.written, [])
        repo = FakeRepository(held=None)  # R2 off: the live feed alone
        rows, _ = self._collect(repo, documents)
        self.assertEqual((len(rows), repo.written), (2, []))

    def test_an_unreadable_feed_leaves_what_is_kept(self):
        def broken(url):
            raise OSError("refused")
        kept = {"title": "X", "link": RESULTS_LINK, "description": "", "published": "03-Dec-2026 10:00:00",
                "record": {"symbol": "JKSHAH"}, "tries": 1}
        repo = FakeRepository(held=[kept])
        rows = nse_feeds.collect(repo, "results", today=self.TODAY, fetch=broken, fetcher=FakeFetcher({}))
        self.assertEqual(rows, [kept])

    def test_a_named_feed_keeps_the_items_a_company_list_places_and_reads_no_document(self):
        repo = FakeRepository(held=[])
        fetcher = FakeFetcher({})
        rows = nse_feeds.collect(
            repo, "board-meetings", today=self.TODAY, fetcher=fetcher,
            fetch=fetch({nse_archive.FEEDS["board-meetings"]: MEETINGS_FEED}),
            symbols=nse_archive.company_symbols(EQUITY_L, SME_L),
        )
        # Watrana names no date; UPL's name is shared by its DVR; the fund is not listed.
        self.assertEqual([row["record"]["bm_symbol"] for row in rows], ["CRYSTALCP"])
        self.assertEqual(set(rows[0]), {"link", "published", "record"})
        self.assertEqual((fetcher.asked, len(repo.written)), ([], 1))

    def test_the_loader_gives_the_records_published_in_the_window(self):
        repo = FakeRepository(held=[])
        load = nse_feeds.index_loader(
            repo, "results", today=self.TODAY,
            fetcher=FakeFetcher({RESULTS_LINK: results_document("JKSHAH")}),
            fetch=fetch({nse_archive.FEEDS["results"]: RESULTS_FEED,
                         nse_archive.SYMBOL_CHANGES_URL: SYMBOL_CHANGES}),
        )
        # The revision's document was not read, so it is not an index record yet.
        self.assertEqual([r["symbol"] for r in load(date(2026, 12, 3), date(2026, 12, 3))], ["JKSHAH"])
        self.assertEqual(load(date(2026, 12, 4), date(2026, 12, 5)), [])


if __name__ == "__main__":
    unittest.main()
