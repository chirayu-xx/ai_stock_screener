"""The R2 objects the Cloudflare dashboard reads in place of tables."""

import gzip
import json
import unittest

from tests.test_dashboard_repository import RecordingDashboardRepository


class MemoryStore:
    def __init__(self, fail=False):
        self.objects, self.fail = {}, fail

    def put(self, path, body, content_type="application/gzip"):
        if self.fail:
            raise RuntimeError("R2 down")
        self.objects[path] = body

    def get(self, path):
        return self.objects.get(path)


def repo(store):
    r = RecordingDashboardRepository()
    r._r2 = store
    return r


def rows_of(store, path):
    return json.loads(store.objects[path])["rows"]


class LiveObjectTests(unittest.TestCase):
    def test_quotes_keep_unquoted_symbols_and_drop_stale_ones(self):
        store = MemoryStore()
        r = repo(store)
        r.put_live_quotes_object(
            [{"symbol": "A", "price": 1, "fetched_at": "2026-11-01T00:00:00+00:00"},
             {"symbol": "B", "price": 2, "fetched_at": "2026-11-14T09:00:00+00:00"}],
            "2026-11-01T00:00:00+00:00",
        )
        r.put_live_quotes_object(
            [{"symbol": "C", "price": 3, "fetched_at": "2026-11-14T09:05:00+00:00"}],
            "2026-11-07T00:00:00+00:00",
        )
        self.assertEqual([q["symbol"] for q in rows_of(store, "live/NSE/quotes.json")], ["B", "C"])

    def test_an_unreadable_quotes_object_is_left_alone(self):
        store = MemoryStore()
        store.objects["live/NSE/quotes.json"] = b"not json"
        self.assertFalse(repo(store).put_live_quotes_object([{"symbol": "A"}], ""))
        self.assertEqual(store.objects["live/NSE/quotes.json"], b"not json")

    def test_a_replace_writes_its_whole_set(self):
        store = MemoryStore()
        repo(store).replace_index_members([{"index_name": "NIFTY 50", "position": 0, "symbol": "A", "company": "a"}])
        self.assertEqual([m["symbol"] for m in rows_of(store, "live/NSE/index-members.json")], ["A"])

    def test_the_concalls_page_reads_its_newest_calls_apart_from_the_rest(self):
        store = MemoryStore()
        calls = [{"symbol": f"S{n:03}", "quarter": "2026-09-30", "kind": "earnings", "call_date": "2026-10-30",
                  "stored_at": None, "outlook_detail": {"big": 1}} for n in range(150)]
        calls += [{**calls[0], "symbol": "NEW", "call_date": "2026-11-02"},
                  {**calls[0], "symbol": "LATE", "stored_at": "2026-11-03T00:00:00+00:00"}]
        repo(store).replace_concall_feed(calls, "2026-06-01")
        latest = rows_of(store, "live/NSE/concalls.json")
        self.assertEqual([row["symbol"] for row in latest[:3]], ["NEW", "LATE", "S000"])
        self.assertEqual((len(latest), len(rows_of(store, "live/NSE/concalls-all.json"))), (150, 152))
        self.assertNotIn("outlook_detail", latest[0])

    def test_the_upcoming_object_keeps_only_stocks_with_a_date(self):
        store = MemoryStore()
        repo(store).put_upcoming_object([{"symbol": "A", "next_result_date": "2027-01-09", "company": "a"}, {"symbol": "B"}])
        self.assertEqual(rows_of(store, "live/NSE/upcoming.json"),
                         [{"symbol": "A", "next_result_date": "2027-01-09", "next_call_at": None, "next_call_date": None}])

    def test_live_movers_object_carries_no_rating(self):
        store = MemoryStore()
        mover = {"symbol": "A", "price": 1, "change_pct": 2.5, "rated": True, "rating": "BUY"}
        repo(store).put_live_market_object({
            "session": "2026-12-18", "fetched_at": "2026-12-18T06:00:00+00:00", "traded_at": None,
            "indices": [{"name": "Nifty 50", "members": 50, "gainers": [mover], "losers": [{**mover, "change_pct": -1}]}],
        })
        body = json.loads(store.objects["live/NSE/market.json"])
        self.assertEqual(body["session"], "2026-12-18")
        index = body["rows"][0]
        self.assertEqual([index["gainers"][0]["rating"], index["losers"][0]["rating"]], [None, None])
        self.assertTrue(index["gainers"][0]["rated"])

    def test_an_r2_failure_never_fails_the_table_write(self):
        r = repo(MemoryStore(fail=True))
        self.assertEqual(r.replace_index_members([{"index_name": "X", "position": 0, "symbol": "A"}]), 1)
        self.assertFalse(r.put_live_quotes_object([{"symbol": "A"}], ""))

    def test_index_bar_names_from_the_directory_and_none_when_unreadable(self):
        store = MemoryStore()
        self.assertEqual(repo(store).index_bar_names(), [])
        store.objects["index-bars/NSE/directory.json"] = json.dumps({"indices": [{"name": "Nifty Auto"}]}).encode()
        self.assertEqual(repo(store).index_bar_names(), ["Nifty Auto"])
        store.objects["index-bars/NSE/directory.json"] = b"not json"
        self.assertEqual(repo(store).index_bar_names(), [])

    def test_without_r2_nothing_is_attempted(self):
        self.assertFalse(repo(None).put_live_quotes_object([{"symbol": "A"}], ""))
        self.assertIsNone(repo(None).archive_history("2026-11-14", [{}]))


class RunObjectTests(unittest.TestCase):
    def test_search_index_is_largest_first_and_carries_no_rating(self):
        store = MemoryStore()
        repo(store).put_search_index("2026-11-14", [
            {"symbol": "S", "company": "s", "market_cap": 5, "rating": "BUY", "rank": 1},
            {"symbol": "N", "company": "n", "market_cap": None, "final_score": 9},
            {"symbol": "L", "company": "l", "market_cap": 50, "sector": "IT", "logo_domain": "l.com"},
        ])
        entries = rows_of(store, "search-index/NSE/2026-11-14.json")
        self.assertEqual([e["symbol"] for e in entries], ["L", "S", "N"])
        self.assertEqual({k for e in entries for k in e}, {"symbol", "company", "logo_domain", "sector"})

    def test_company_facts_are_arrays_by_symbol_and_carry_no_rating(self):
        store = MemoryStore()
        self.assertTrue(repo(store).put_company_facts("2026-11-14", "2026-11-13", [
            {"symbol": "S", "company": "s", "industry": "Banks", "market_cap": 5.0, "rating": "BUY", "final_score": 9, "rank": 1},
            {"symbol": "A", "company": "a", "pe_ratio": 12.5, "median_turnover_20d_inr": 1e7, "logo_domain": "a.com"},
        ]))
        body = json.loads(store.objects["facts/NSE/latest.json"])
        self.assertEqual((body["run_date"], body["price_bar_as_of"]), ("2026-11-14", "2026-11-13"))
        self.assertEqual(body["fields"], ["symbol", "company", "industry", "market_cap", "median_turnover_20d_inr", "pe_ratio", "logo_domain"])
        self.assertEqual(body["rows"], [["A", "a", None, None, 1e7, 12.5, "a.com"], ["S", "s", "Banks", 5.0, None, None, None]])
        self.assertNotIn("BUY", store.objects["facts/NSE/latest.json"].decode())

    def test_company_facts_of_an_older_run_leave_a_newer_object(self):
        store = MemoryStore()
        repo(store).put_company_facts("2026-11-14", None, [{"symbol": "A"}])
        self.assertFalse(repo(store).put_company_facts("2026-11-13", None, [{"symbol": "B"}]))
        self.assertEqual(json.loads(store.objects["facts/NSE/latest.json"])["run_date"], "2026-11-14")
        self.assertTrue(repo(store).put_company_facts("2026-11-14", None, [{"symbol": "C"}]))

    def test_history_archive_reads_back_whole(self):
        store = MemoryStore()
        rows = [{"symbol": "A", "observed_on": "2026-11-14", "investment_rank": 3}]
        path = repo(store).archive_history("2026-11-14", rows)
        self.assertEqual(path, "archive/screener-history/NSE/2026-11-14.json.gz")
        self.assertEqual(json.loads(gzip.decompress(store.objects[path])), rows)

    def test_a_history_archive_that_differs_on_read_back_raises(self):
        store = MemoryStore()
        store.get = lambda path: b"other"
        with self.assertRaises(RuntimeError):
            repo(store).archive_history("2026-11-14", [{"symbol": "A"}])


if __name__ == "__main__":
    unittest.main()
