"""The Results pages' R2 objects: who reported a quarter, and every filing's figures."""

import json
import unittest
from datetime import date

from tests.test_cloudflare_objects import MemoryStore, repo
from workers import result_objects
from workers.result_objects import FEED_FIELDS, LINE_FIELDS, feed_rows, line_rows, publish, quarter_of, quarters_kept

SEP = "2026-09-30"


def filing(symbol="A", period=SEP, consolidated=True, at="2026-10-28T10:00:00+00:00", lines=None, **fields):
    return {"symbol": symbol, "period_end": period, "is_consolidated": consolidated, "filed_at": at, "broadcast_at": at,
            "company": f"{symbol} Ltd", "document_url": f"{symbol}.xml", "viewer_url": None,
            "lines": {"revenue": 100.0, "net_profit": 10.0, "eps": 1.5} if lines is None else lines, **fields}


HALF_YEAR = {"revenue": None, "net_profit": None, "period_days": 182, "cumulative": {"revenue": 60.0, "net_profit": 6.0}}


class QuarterTests(unittest.TestCase):
    def test_the_running_quarter_and_a_year_before_the_analysis_tabs_oldest_are_kept(self):
        kept = quarters_kept(date(2026, 12, 23))
        self.assertEqual((kept[0], kept[1], kept[-1], len(kept)), ("2026-12-31", SEP, "2023-12-31", 13))
        self.assertEqual(quarters_kept(date(2027, 1, 1))[:2], ["2027-03-31", "2026-12-31"])

    def test_a_us_quarter_is_the_one_whose_window_holds_it(self):
        # dashboard/lib/results.mjs quarterWindow: 15 Aug to 14 Nov 2026 is the Sep 2026 quarter.
        self.assertEqual([quarter_of(day, "US") for day in ("2026-08-14", "2026-08-15", "2026-10-31", "2026-11-14", "2026-11-15")],
                         ["2026-06-30", SEP, SEP, SEP, "2026-12-31"])
        self.assertEqual((quarter_of(SEP, "NSE"), quarter_of("2026-08-31", "NSE")), (SEP, None))


class RowTests(unittest.TestCase):
    def test_a_company_is_one_row_at_its_first_announcement_with_both_bases_links(self):
        rows = feed_rows([
            filing(at="2026-10-29T10:00:00+00:00"),
            filing(consolidated=False, viewer_url="A.html"),
            filing("B", at="2026-11-02T10:00:00+00:00"),
            filing("D", at=None),
        ])
        self.assertEqual([row[0] for row in rows], ["B", "A", "D"], "newest first, no time last")
        self.assertEqual(rows[1][2], "2026-10-28T10:00:00+00:00")
        self.assertEqual([link[2] for link in rows[1][4]], ["A.xml", "A.html"])

    def test_a_filing_with_neither_revenue_nor_profit_is_no_result(self):
        self.assertEqual(feed_rows([filing(lines={"eps": 1.0})]), [])
        self.assertEqual(len(feed_rows([filing(lines=HALF_YEAR)])), 1)

    def test_a_half_year_carries_its_own_figures_and_its_length(self):
        quarter, half = line_rows([filing(), filing("B", lines=HALF_YEAR)])
        self.assertEqual(dict(zip(LINE_FIELDS, quarter, strict=True))["period_days"], None)
        self.assertEqual((half[3], half[4]), (182, 60.0))


class PublishTests(unittest.TestCase):
    def publish(self, store, *args, rows=()):
        r = repo(store)
        r.result_filings_after = lambda since: [row for row in rows if row["period_end"] > since]
        return publish(r, *args, today=date(2026, 12, 23))

    def test_a_run_rewrites_only_the_quarters_it_stored(self):
        store = MemoryStore()
        self.assertEqual(self.publish(store, {SEP}, rows=[filing(), filing(period="2026-12-31")]), 1)
        self.assertEqual(set(store.objects), {f"live/NSE/results/{SEP}.json", f"live/NSE/results-lines/{SEP}.json"})
        body = json.loads(store.objects[f"live/NSE/results/{SEP}.json"])
        self.assertEqual((body["fields"], body["rows"][0][:2]), (list(FEED_FIELDS), ["A", SEP]))

    def test_the_daily_run_writes_every_quarter_the_empty_ones_too(self):
        store = MemoryStore()
        self.assertEqual(self.publish(store, rows=[filing()]), result_objects.QUARTERS_KEPT)
        self.assertEqual(json.loads(store.objects["live/NSE/results/2026-12-31.json"])["rows"], [])

    def test_nothing_is_read_without_r2_or_with_nothing_stored(self):
        self.assertEqual(self.publish(None, {SEP}, rows=[filing()]), 0)
        self.assertEqual(self.publish(MemoryStore(), set()), 0)

    def test_an_unreadable_table_leaves_the_objects_and_the_run_alone(self):
        store = MemoryStore()
        r = repo(store)
        r.result_filings_after = lambda since: 1 / 0
        self.assertEqual(publish(r, {SEP}, today=date(2026, 12, 23)), 0)
        self.assertEqual(store.objects, {})
