"""Shareholding patterns and bulk/block deals, read from NSE's own disclosures.

The figures in the fixtures are ONWARDTEC's September 2026 filing, which
StockScans prints as Promoter 40.20, FII 9.28, DII 1.74, Public 48.78.
"""

import unittest
from datetime import date
from unittest import mock

from screener.shareholding import (
    PARSER_VERSION,
    company_symbols,
    fetch_archive_deals,
    fetch_archive_index_records,
    fetch_index_records,
    parse_archive_index,
    parse_deals,
    parse_pattern,
    quarter_filings,
)
from workers.shareholding import PacedFetcher, run

PCT = "ShareholdingAsAPercentageOfTotalNumberOfShares"


def document(categories, holders=(), *, scale=1.0):
    """A shareholding-pattern XBRL instance with the given facts.

    ``categories``: member -> fraction of shares; ``holders``: (axis, name,
    fraction, extra facts). ``scale`` 100 writes percentages, as filings did
    before mid-2025.
    """
    contexts, facts = [], []
    for member, fraction in categories.items():
        cid = f"{member}_I"
        contexts.append(
            f'<xbrli:context id="{cid}"><xbrli:entity><xbrli:segment>'
            f'<xbrldi:explicitMember dimension="in-bse-shp:CategoryOfShareholdersAxis">'
            f"in-bse-shp:{member}</xbrldi:explicitMember>"
            "</xbrli:segment></xbrli:entity></xbrli:context>"
        )
        facts.append(f'<in-bse-shp:{PCT} contextRef="{cid}">{fraction * scale:g}</in-bse-shp:{PCT}>')
        if member == "ShareholdingPatternMember":
            facts.append(
                f'<in-bse-shp:NumberOfShareholders contextRef="{cid}">21521</in-bse-shp:NumberOfShareholders>'
            )
    for index, (axis, name, fraction, extra) in enumerate(holders):
        for cid in (f"D_{index}", f"H_{index}"):
            contexts.append(
                f'<xbrli:context id="{cid}"><xbrli:entity><xbrli:segment>'
                f'<xbrldi:typedMember dimension="in-bse-shp:{axis}"><x>{index}</x></xbrldi:typedMember>'
                "</xbrli:segment></xbrli:entity></xbrli:context>"
            )
        facts.append(f'<in-bse-shp:NameOfTheShareholder contextRef="D_{index}">{name}</in-bse-shp:NameOfTheShareholder>')
        facts.append(f'<in-bse-shp:{PCT} contextRef="H_{index}">{fraction * scale:g}</in-bse-shp:{PCT}>')
        for tag, value in extra.items():
            facts.append(f'<in-bse-shp:{tag} contextRef="D_{index}">{value}</in-bse-shp:{tag}>')
    return (
        '<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" '
        'xmlns:xbrldi="http://xbrl.org/2006/xbrldi" xmlns:in-bse-shp="http://example/shp">'
        + "".join(contexts) + "".join(facts) + "</xbrli:xbrl>"
    )


ONWARD = {
    "ShareholdingPatternMember": 1,
    "ShareholdingOfPromoterAndPromoterGroupMember": 0.402,
    "InstitutionsForeignMember": 0.0928,
    "InstitutionsDomesticMember": 0.0174,
    "PublicShareholdingMember": 0.5828,
}
ONWARD_HOLDERS = [
    ("DetailsOfSharesHeldByOthersIndianShareholdersAxis", "Jhm Enterprises Private Limited",
     0.3539, {"TypeOfPromoterShareholding": "Promoter Group"}),
    ("DetailsOfSharesHeldByInstitutionsForeignPortfolioInvestorOneAxis",
     "INFINITY PORTFOLIO HOLDINGS", 0.0829, {}),
    ("DetailsOfSharesHeldByMutualFundsOrUTIAxis", "ICICI PRUDENTIAL TECHNOLOGY FUND", 0.0143, {}),
    ("DetailsOfSharesHeldByForeignCompaniesAxis", "INFINITY DIRECT HOLDINGS", 0.0855, {}),
    # A category's total, named after the category.
    ("DetailsOfSharesHeldByOtherNonInstitutionsAxis", "HUF", 0.0225,
     {"CategoryOfOtherNonInstitutions": "HUF"}),
    # Below 1%: a category total, not a holder the format names.
    ("DetailsOfSharesHeldByOtherNonInstitutionsAxis", "Clearing Members", 0.0007, {}),
]


class ParsePatternTest(unittest.TestCase):
    def test_groups_are_the_exchanges_subtotals(self):
        parsed = parse_pattern(document(ONWARD, ONWARD_HOLDERS))
        self.assertEqual(
            (parsed["promoter"], parsed["fii"], parsed["dii"], parsed["public"]),
            (40.2, 9.28, 1.74, 48.78),
        )
        self.assertEqual(parsed["shareholders"], 21521)

    def test_named_holders_are_grouped_and_category_totals_dropped(self):
        holders = parse_pattern(document(ONWARD, ONWARD_HOLDERS))["holders"]
        self.assertEqual(
            [(h["group"], h["pct"]) for h in holders],
            [("promoter", 35.39), ("public", 8.55), ("fii", 8.29), ("dii", 1.43)],
        )

    def test_percent_filings_read_the_same_and_promoters_by_their_table(self):
        # Before mid-2025: percentages rather than fractions, and no
        # TypeOfPromoterShareholding on promoter rows.
        holders = [(axis, name, share, {}) for axis, name, share, _ in ONWARD_HOLDERS[:2]]
        parsed = parse_pattern(document(ONWARD, holders, scale=100))
        self.assertEqual(parsed["promoter"], 40.2)
        self.assertEqual([h["group"] for h in parsed["holders"]], ["promoter", "fii"])

    def test_a_group_nobody_is_in_is_zero_not_missing(self):
        no_promoter = {k: v for k, v in ONWARD.items() if "Promoter" not in k}
        no_promoter.pop("InstitutionsDomesticMember")
        parsed = parse_pattern(document(no_promoter))
        self.assertEqual((parsed["promoter"], parsed["dii"]), (0.0, 0.0))
        self.assertEqual(parsed["public"], 90.72)

    def test_no_grand_total_reads_nothing(self):
        parsed = parse_pattern(document({"InstitutionsForeignMember": 0.1}))
        self.assertIsNone(parsed["promoter"])
        self.assertIsNone(parsed["public"])


def index_record(symbol, quarter, record_id, broadcast):
    return {
        "symbol": symbol,
        "date": quarter,
        "recordId": record_id,
        "broadcastDate": broadcast,
        "xbrl": f"https://archive.example/SHP_{record_id}_WEB.xml",
        "name": f"{symbol} Limited",
    }


class QuarterFilingsTest(unittest.TestCase):
    def test_keeps_quarter_ends_and_the_latest_revision(self):
        rows = quarter_filings([
            index_record("ONWARDTEC", "30-SEP-2026", "1", "12-OCT-2026 14:51:34"),
            index_record("ONWARDTEC", "30-SEP-2026", "2", "14-OCT-2026 10:00:00"),
            # Filed for an allotment, as of that day.
            index_record("ONWARDTEC", "11-JUN-2026", "3", "19-JUN-2026 17:33:47"),
        ])
        self.assertEqual([(r["period_end"], r["record_id"]) for r in rows], [(date(2026, 9, 30), "2")])


class IndexTest(unittest.TestCase):
    def test_the_board_asked_of_the_exchange_is_the_index_given(self):
        asked = []

        def get(_url, params, **_kwargs):
            asked.append(params["index"])
            return mock.Mock(raise_for_status=lambda: None, json=lambda: [])

        session = mock.Mock(get=get)
        fetch_index_records(date(2026, 10, 1), date(2026, 11, 1), session=session)
        fetch_index_records(date(2026, 10, 1), date(2026, 11, 1), index="sme", session=session)
        self.assertEqual(asked, ["equities", "sme"])


class ParseDealsTest(unittest.TestCase):
    def test_reads_the_export(self):
        text = (
            '﻿"Date ","Symbol ","Security Name ","Client Name ","Buy / Sell ",'
            '"Quantity Traded ","Trade Price / Wght. Avg. Price ","Remarks "\n'
            '"16-OCT-2026","AAATECH","AAA Technologies Limited","M7 GLOBAL FUND","SELL",'
            '"4,80,999","1,113.66","-"\n'
        )
        self.assertEqual(parse_deals(text, "bulk"), [{
            "kind": "bulk", "deal_date": "2026-10-16", "symbol": "AAATECH",
            "client_name": "M7 GLOBAL FUND", "side": "SELL", "quantity": 480999,
            "price": 1113.66, "remarks": None,
        }])


# Lines from NSE's archive files of 3 Dec 2026.
EQUITY_L = (
    "SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n"
    "360ONE,360 ONE WAM Limited,EQ,19-SEP-2019,1,1,INE466L01038,1\n"
    "GMRP&UI,GMR Power and Urban Infra Ltd.,EQ,12-JAN-2022,5,1,INE0CU601026,5\n"
    "JISLJALEQS,Jain Irrigation Systems Limited,EQ,08-AUG-2005,2,1,INE175A01038,2\n"
    "JISLDVREQS,Jain Irrigation Systems Limited,DR,26-SEP-2014,2,1,IN9175A01010,2\n"
)
SME_EQUITY_L = (
    "SYMBOL,NAME_OF_COMPANY,SERIES,DATE_OF_LISTING,PAID_UP_VALUE,ISIN_NUMBER,FACE_VALUE,\n"
    "MKJEWELS,M. K. Sons Fine Jewels Limited,ST,19-Jun-25,10,INE0WMV01011,10,\n"
)


def feed_item(title, link, as_on, pub_date):
    return (
        f"<item><title>{title}</title><link>{link}</link>"
        f"<description>AS ON DATE : {as_on} | PR_AND_PRGRP: 42.24 | PUBLIC_VAL: 57.41 | "
        f"SUBMISSION_DT: 03-Dec-2026 | REVISION_DT: -</description>"
        f"<pubDate>{pub_date}</pubDate></item>"
    )


FEED = (
    '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
    + feed_item("360 ONE WAM LIMITED",
                "https://nsearchives.nseindia.com/corporate/xbrl/SHP_1751875_03112026050144_WEB.xml",
                "30-Sep-2026", "03-Dec-2026 11:34:29")
    + feed_item("GMR Power and Urban Infra Limited",
                "https://nsearchives.nseindia.com/corporate/xbrl/SHP_1762347_30112026052821_WEB.xml",
                "30-Sep-2026", "02-Dec-2026 15:42:00")
    + feed_item("M. K. Sons Fine Jewels Limited",
                "https://nsearchives.nseindia.com/corporate/xbrl/SHP_1763080_03122026021827_WEB.xml",
                "03-Nov-2026", "03-Dec-2026 17:04:55")
    + feed_item("Jain Irrigation Systems Limited",
                "https://nsearchives.nseindia.com/corporate/xbrl/SHP_1700000_03122026021827_WEB.xml",
                "30-Sep-2026", "03-Dec-2026 10:00:00")
    + feed_item("A BSE Only Company Limited",
                "https://nsearchives.nseindia.com/corporate/xbrl/SHP_1700001_03122026021827_WEB.xml",
                "30-Sep-2026", "03-Dec-2026 10:00:00")
    + "</channel></rss>"
)
BULK = (
    "Date,Symbol,Security Name,Client Name,Buy/Sell,Quantity Traded,Trade Price / Wght. Avg. Price,Remarks\n"
    "03-DEC-2026,ACCORD,Accord Synergy Limited,MANOJ AGARWAL,BUY,57000,87.55,-\n"
    "02-DEC-2026,ACCORD,Accord Synergy Limited,MANOJ AGARWAL,SELL,57000,86.00,-\n"
)
BLOCK = (
    "Date,Symbol,Security Name,Client Name,Buy/Sell,Quantity Traded,Trade Price / Wght. Avg. Price\n"
    "03-DEC-2026,HATSUN,Hatsun Agro Product Ltd.,CHANDRAMOGAN R G,BUY,249000,1110.00\n"
)


def archive_session(files):
    asked = []

    def get(url, **_kwargs):
        asked.append(url)
        return mock.Mock(raise_for_status=lambda: None, content=files[url].encode())

    return mock.Mock(get=get), asked


class ArchiveTest(unittest.TestCase):
    def test_company_names_map_to_one_symbol_across_both_lists(self):
        symbols = company_symbols(EQUITY_L, SME_EQUITY_L)
        self.assertEqual(symbols["GMR POWER AND URBAN INFRA LIMITED"], "GMRP&UI")  # "Ltd." is "Limited"
        self.assertEqual(symbols["M K SONS FINE JEWELS LIMITED"], "MKJEWELS")
        # A company and its DVR shares share a name: neither is guessed.
        self.assertNotIn("JAIN IRRIGATION SYSTEMS LIMITED", symbols)

    def test_feed_items_become_the_index_records_the_worker_reads(self):
        records = parse_archive_index(FEED, company_symbols(EQUITY_L, SME_EQUITY_L))
        self.assertEqual([r["symbol"] for r in records], ["360ONE", "GMRP&UI", "MKJEWELS"])
        self.assertEqual(records[0], {
            "symbol": "360ONE", "date": "30-Sep-2026", "broadcastDate": "03-Dec-2026 11:34:29",
            "xbrl": "https://nsearchives.nseindia.com/corporate/xbrl/SHP_1751875_03112026050144_WEB.xml",
            "recordId": "shp:1751875", "name": "360 ONE WAM LIMITED",
        })
        # The allotment-day filing (3 Nov) is left to quarter_filings, which drops it.
        self.assertEqual([r["symbol"] for r in quarter_filings(records)], ["360ONE", "GMRP&UI"])

    def test_fetch_keeps_the_filings_broadcast_in_the_window(self):
        session, _ = archive_session({
            "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv": EQUITY_L,
            "https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv": SME_EQUITY_L,
            "https://nsearchives.nseindia.com/content/RSS/Shareholding_Pattern.xml": FEED,
        })
        records = fetch_archive_index_records(date(2026, 12, 3), date(2026, 12, 3), session=session)
        self.assertEqual([r["symbol"] for r in records], ["360ONE", "MKJEWELS"])

    def test_the_days_deal_files_are_read_within_the_window(self):
        session, asked = archive_session({
            "https://nsearchives.nseindia.com/content/equities/bulk.csv": BULK,
            "https://nsearchives.nseindia.com/content/equities/block.csv": BLOCK,
        })
        bulk = fetch_archive_deals("bulk", date(2026, 12, 3), date(2026, 12, 3), session=session)
        block = fetch_archive_deals("block", date(2026, 11, 26), date(2026, 12, 3), session=session)
        self.assertEqual(bulk, [{
            "kind": "bulk", "deal_date": "2026-12-03", "symbol": "ACCORD", "client_name": "MANOJ AGARWAL",
            "side": "BUY", "quantity": 57000, "price": 87.55, "remarks": None,
        }])
        # The block file prints no remarks column.
        self.assertEqual([(d["symbol"], d["side"], d["remarks"]) for d in block], [("HATSUN", "BUY", None)])
        self.assertEqual(len(asked), 2)


class FakeFetcher:
    def __init__(self, documents):
        self.documents = documents
        self.asked = []

    def fetch_many(self, urls):
        self.asked += urls
        return [self.documents.get(url) for url in urls]


class FakeRepository:
    def __init__(self, market="NSE", stored=None):
        self.market = market
        self.stored = stored or {}
        self.patterns, self.deals = [], []
        self.state_reads = []

    def has_rows(self, table):
        return bool(self.stored)

    def shareholding_state(self, symbols=None):
        self.state_reads.append(None if symbols is None else sorted(set(symbols)))
        return {k: v for k, v in self.stored.items() if symbols is None or k[0] in set(symbols)}

    def upsert_shareholding_patterns(self, rows):
        self.patterns += rows

    def upsert_bulk_block_deals(self, rows):
        self.deals += rows


DEAL = {"kind": "bulk", "deal_date": "2026-10-16", "symbol": "ONWARDTEC", "client_name": "X",
        "side": "BUY", "quantity": 100, "price": 1.0, "remarks": None}


class WorkerTest(unittest.TestCase):
    def _run(self, repo, records, documents, **kwargs):
        fetcher = FakeFetcher(documents)
        counts = run(
            repo,
            index_loader=lambda start, end: records if end == date(2026, 10, 18) else [],
            deals_loader=lambda kind, start, end: [dict(DEAL, kind=kind)] * 2,
            fetcher=fetcher,
            today=date(2026, 10, 18),
            **kwargs,
        )
        return counts, fetcher

    def test_stores_new_filings_and_skips_what_is_stored(self):
        records = [
            index_record("ONWARDTEC", "30-SEP-2026", "9", "12-OCT-2026 14:51:34"),
            index_record("TCS", "30-SEP-2026", "7", "11-OCT-2026 10:00:00"),
        ]
        repo = FakeRepository(stored={
            ("TCS", "2026-09-30"): {"record_id": "7", "parser_version": PARSER_VERSION},
        })
        documents = {"https://archive.example/SHP_9_WEB.xml": document(ONWARD)}
        counts, fetcher = self._run(repo, records, documents)
        self.assertEqual(fetcher.asked, ["https://archive.example/SHP_9_WEB.xml"])
        self.assertEqual([r["symbol"] for r in repo.patterns], ["ONWARDTEC"])
        self.assertEqual(repo.patterns[0]["filed_at"], "2026-10-12T14:51:34+05:30")
        # A trade printed twice is one row; each kind is read.
        self.assertEqual(sorted(d["kind"] for d in repo.deals), ["block", "bulk"])
        self.assertEqual(counts["stored"], 1)

    def test_an_incremental_run_reads_the_indexed_companies_keys_and_replaces_a_revision(self):
        # TCS's stored pattern is revised (record 8 for 7): its row is replaced.
        # INFY, outside the window, is neither read nor written.
        records = [index_record("TCS", "30-SEP-2026", "8", "13-OCT-2026 10:00:00")]
        repo = FakeRepository(stored={
            ("TCS", "2026-09-30"): {"record_id": "7", "parser_version": PARSER_VERSION},
            ("INFY", "2026-09-30"): {"record_id": "3", "parser_version": PARSER_VERSION},
        })
        documents = {"https://archive.example/SHP_8_WEB.xml": document(ONWARD)}
        counts, fetcher = self._run(repo, records, documents)
        self.assertEqual(repo.state_reads, [["TCS"]])
        self.assertEqual(fetcher.asked, ["https://archive.example/SHP_8_WEB.xml"])
        self.assertEqual([(r["symbol"], r["record_id"]) for r in repo.patterns], [("TCS", "8")])

    def test_a_full_run_reads_every_stored_key(self):
        repo = FakeRepository(stored={("TCS", "2026-09-30"): {"record_id": "7", "parser_version": PARSER_VERSION}})
        self._run(repo, [], {}, full=True, source="api")
        self.assertEqual(repo.state_reads, [None])

    def test_the_archive_has_no_full_sweep(self):
        # The archive holds recent filings alone, so a full run reads only the indexed keys.
        repo = FakeRepository(stored={("TCS", "2026-09-30"): {"record_id": "7", "parser_version": PARSER_VERSION}})
        self._run(repo, [], {}, full=True)
        self.assertEqual(repo.state_reads, [[]])

    def test_a_refused_batch_stops_the_run(self):
        records = [
            index_record(f"S{i}", "30-SEP-2026", str(i), "12-OCT-2026 14:51:34")
            for i in range(130)
        ]
        repo = FakeRepository(stored={("TCS", "2026-09-30"): {}})
        with mock.patch("workers.shareholding._answer", return_value="HTTP 403"):
            counts, fetcher = self._run(repo, records, {})
        self.assertEqual(len(fetcher.asked), 60)
        self.assertEqual((counts["failed"], counts["deferred"]), (60, 70))
        # Deals come from a different host and are still stored.
        self.assertTrue(repo.deals)

    def test_a_dry_run_writes_nothing(self):
        repo = FakeRepository(stored={("TCS", "2026-09-30"): {}})
        records = [index_record("ONWARDTEC", "30-SEP-2026", "9", "12-OCT-2026 14:51:34")]
        self._run(repo, records, {"https://archive.example/SHP_9_WEB.xml": document(ONWARD)},
                  dry_run=True)
        self.assertEqual((repo.patterns, repo.deals), ([], []))

    def test_us_has_nothing_to_store(self):
        self.assertEqual(run(FakeRepository(market="US")), {})


class PacedFetcherTest(unittest.TestCase):
    def test_requests_are_spaced_to_the_rate(self):
        now = [0.0]
        waits = []

        def sleep(seconds):
            waits.append(round(seconds, 3))
            now[0] += seconds

        inner = mock.Mock()
        inner.fetch_one.side_effect = lambda url: url.upper()
        paced = PacedFetcher(3, fetcher=inner, clock=lambda: now[0], sleep=sleep)
        self.assertEqual(paced.fetch_many(["a", "b", "c"]), ["A", "B", "C"])
        self.assertEqual(waits, [0.333, 0.333])


if __name__ == "__main__":
    unittest.main()
