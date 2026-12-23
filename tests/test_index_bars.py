import gzip
import json
import unittest
import unittest.mock
from datetime import date

from screener.index_members import nifty_constituents
from workers import index_bars as ib

HEADER = (
    "Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value,"
    "Points Change,Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,Div Yield\n"
)


def day_file(stamp: str, rows: list[tuple[str, float]]) -> str:
    """One session's file in NSE's layout: each index at the given close, a 1% range around it."""
    lines = [
        f"{name},{stamp},{close * 0.995:.2f},{close * 1.01:.2f},{close * 0.99:.2f},{close},1,.1,1000,1,20,3,1"
        for name, close in rows
    ]
    return HEADER + "\n".join(lines) + "\n"


class Response:
    def __init__(self, status_code, text=""):
        self.status_code = status_code
        self.text = text


class Store:
    def __init__(self):
        self.objects: dict[str, bytes] = {}

    def get(self, path):
        return self.objects.get(path)

    def put(self, path, body, content_type="application/gzip"):
        self.objects[path] = body


GROUPS_PAYLOAD = {
    "data": [
        {"key": "INDICES ELIGIBLE IN DERIVATIVES", "index": "NIFTY 50"},
        {"key": "THEMATIC INDICES", "index": "NIFTY CAPITAL MARKETS"},
        {"key": "BROAD MARKET INDICES", "index": "INDIA VIX"},
        {"key": "FIXED INCOME INDICES", "index": "NIFTY 10 YR BENCHMARK G-SEC"},
        {"key": "SECTORAL INDICES", "index": "NIFTY OIL & GAS"},
    ]
}


class ParseTests(unittest.TestCase):
    def test_reads_ohlcv_for_the_session_asked_only(self):
        text = day_file("04-12-2026", [("Nifty 50", 25698.9)]) + "Nifty Bank,03-12-2026,1,1,1,1,0,0,0,0,0,0,0\n"
        rows = ib.parse_index_file(text, date(2026, 12, 4))
        self.assertEqual(list(rows), ["Nifty 50"])
        self.assertEqual(rows["Nifty 50"]["close"], 25698.9)
        self.assertEqual(rows["Nifty 50"]["volume"], 1000)

    def test_a_close_alone_is_kept_with_the_rest_none(self):
        rows = ib.parse_index_file("Index Name,Index Date,Closing Index Value\nNifty 50,29-09-2026,23140.5\n", date(2026, 9, 29))
        self.assertEqual(rows["Nifty 50"]["close"], 23140.5)
        self.assertIsNone(rows["Nifty 50"]["open"])

    def test_groups_keep_equity_indices_and_drop_the_excluded(self):
        groups = ib.nse_groups(GROUPS_PAYLOAD)
        self.assertEqual(groups, {"NIFTY 50": "Derivatives", "NIFTY CAPITAL MARKETS": "Thematic", "NIFTY OIL & GAS": "Sectoral"})
        self.assertEqual(ib.nse_groups(None), {})
        self.assertEqual(ib.nse_groups({"data": "refused"}), {})

    def test_slug_matches_the_dashboards_index_slug(self):
        # The same vectors are in dashboard/lib/indices.test.mjs.
        self.assertEqual(ib.index_slug("Nifty Oil & Gas"), "nifty-oil-gas")
        self.assertEqual(ib.index_slug("Nifty500 Multicap 50:25:25"), "nifty500-multicap-50-25-25")
        self.assertEqual(ib.index_slug("NIFTY Midcap 100"), "nifty-midcap-100")
        self.assertEqual(ib.index_slug("Nifty India Select 5 Corporate Groups (MAATR)"), "nifty-india-select-5-corporate-groups-maatr")


class SessionTests(unittest.TestCase):
    def test_cold_start_walks_back_newest_first_without_weekends(self):
        forward, back = ib.sessions_to_fetch([], date(2026, 12, 6), history_days=8)
        self.assertEqual(forward, [])
        self.assertEqual(back, [date(2026, 12, 4), date(2026, 12, 3), date(2026, 12, 2), date(2026, 12, 1), date(2026, 11, 30)])

    def test_a_stored_span_is_never_asked_again(self):
        forward, back = ib.sessions_to_fetch(["2026-12-01", "2026-12-03"], date(2026, 12, 7), history_days=9)
        self.assertEqual(forward, [date(2026, 12, 4), date(2026, 12, 7)])
        self.assertEqual(back, [date(2026, 11, 30)])

    def test_a_failed_download_stops_its_pass_and_a_404_does_not(self):
        asked = []
        answers = {
            date(2026, 12, 1): Response(200, day_file("01-12-2026", [("Nifty 50", 100.0)])),
            date(2026, 12, 2): Response(404),
            date(2026, 12, 3): Response(200, day_file("03-12-2026", [("Nifty 50", 101.0)])),
            date(2026, 12, 4): Response(503),
            date(2026, 12, 7): Response(200, day_file("07-12-2026", [("Nifty 50", 102.0)])),
        }

        def get(url):
            day = next(d for d in answers if d.strftime("%d%m%Y") in url)
            asked.append(day)
            return answers[day]

        found = ib.fetch_sessions([sorted(answers)], get)
        self.assertEqual(sorted(found), ["2026-12-01", "2026-12-03"])
        self.assertNotIn(date(2026, 12, 7), asked)

    def test_an_index_with_no_volume_keeps_its_candle(self):
        text = HEADER + "Nifty50 USD,04-12-2026,9558.7,9632,9384.9,9576.71,18.0,.19,-,-,-,-,-\n"
        found = ib.fetch_sessions([[date(2026, 12, 4)]], lambda url: Response(200, text))
        self.assertEqual(found["2026-12-04"]["Nifty50 USD"], (9558.7, 9632.0, 9384.9, 9576.71, 0.0))

    def test_the_request_limit_holds(self):
        calls = []
        ib.fetch_sessions(
            [[date(2026, 12, 1), date(2026, 12, 2)], [date(2026, 11, 30)]],
            lambda url: calls.append(url) or Response(404),
            limit=2,
        )
        self.assertEqual(len(calls), 2)


class RunTests(unittest.TestCase):
    FILES = {
        "01122026": day_file("01-12-2026", [("Nifty 50", 100.0), ("Nifty Capital Markets", 50.0), ("India VIX", 12.0)]),
        "02122026": day_file("02-12-2026", [("Nifty 50", 102.0), ("Nifty Capital Markets", 51.0), ("India VIX", 13.0)]),
    }

    def get(self, url):
        for stamp, text in self.FILES.items():
            if stamp in url:
                return Response(200, text)
        return Response(404)

    def test_writes_each_grouped_index_then_the_directory(self):
        store = Store()
        written = ib.run(store, self.get, date(2026, 12, 2), limit=10, groups_payload=GROUPS_PAYLOAD)
        self.assertEqual(written, 2)
        directory = json.loads(store.objects[ib.DIRECTORY_KEY])
        self.assertEqual([e["name"] for e in directory["indices"]], ["Nifty 50", "Nifty Capital Markets"])
        self.assertEqual(
            directory["indices"][1],
            {
                "name": "Nifty Capital Markets",
                "slug": "nifty-capital-markets",
                "group": "Thematic",
                "last_session": "2026-12-02",
                "close": 51.0,
                "d1": 2.0,
                "m1": None,
                "y1": None,
            },
        )
        bars = json.loads(gzip.decompress(store.objects["index-bars/NSE/nifty-capital-markets.json.gz"]))
        self.assertEqual(bars["d"], ["2026-12-01", "2026-12-02"])
        self.assertEqual(bars["c"], [50.0, 51.0])
        self.assertEqual(bars["v"], [1000, 1000])
        self.assertNotIn("index-bars/NSE/india-vix.json.gz", store.objects)
        # The history keeps every index, VIX included, for a group NSE adds later.
        self.assertIn("India VIX", ib.read_history(store.objects[ib.HISTORY_KEY])["2026-12-01"])

    def test_a_refused_group_list_keeps_the_last_directorys_groups(self):
        store = Store()
        ib.run(store, self.get, date(2026, 12, 2), limit=10, groups_payload=GROUPS_PAYLOAD)
        written = ib.run(store, self.get, date(2026, 12, 2), limit=10, groups_payload=None)
        self.assertEqual(written, 2)
        self.assertEqual(json.loads(store.objects[ib.DIRECTORY_KEY])["indices"][0]["group"], "Derivatives")

    def test_constituents_are_stored_and_counted_and_a_miss_keeps_the_last_count(self):
        store = Store()
        asked = []

        def members(sizes):
            asked.append(sizes)
            return {"Nifty Capital Markets": [("BSE", "BSE Ltd."), ("CDSL", None)]}

        payload = {"data": [*GROUPS_PAYLOAD["data"][:1], {**GROUPS_PAYLOAD["data"][1], "advances": "1", "declines": "1", "unchanged": "0"}]}
        ib.run(store, self.get, date(2026, 12, 2), limit=10, groups_payload=payload, fetch_members=members)
        self.assertEqual(asked, [{"Nifty 50": None, "Nifty Capital Markets": 2}])
        self.assertEqual(
            json.loads(store.objects["index-members/NSE/nifty-capital-markets.json"]),
            {"name": "Nifty Capital Markets", "members": [{"symbol": "BSE", "company": "BSE Ltd."}, {"symbol": "CDSL", "company": None}]},
        )
        indices = json.loads(store.objects[ib.DIRECTORY_KEY])["indices"]
        self.assertEqual([entry.get("members") for entry in indices], [None, 2])

        def refused(sizes):
            raise OSError("refused")

        ib.run(store, self.get, date(2026, 12, 2), limit=10, groups_payload=payload, fetch_members=refused)
        self.assertEqual(json.loads(store.objects[ib.DIRECTORY_KEY])["indices"][1]["members"], 2)

    def test_each_stock_maps_to_its_indices_the_stored_list_standing_for_a_miss(self):
        store = Store()
        lists = {"Nifty 50": [("RELIANCE", None), ("BSE", None)], "Nifty Capital Markets": [("BSE", None), ("CDSL", None)]}
        ib.run(store, self.get, date(2026, 12, 2), limit=10, groups_payload=GROUPS_PAYLOAD, fetch_members=lambda sizes: lists)
        expected = {"RELIANCE": ["nifty-50"], "BSE": ["nifty-50", "nifty-capital-markets"], "CDSL": ["nifty-capital-markets"]}
        self.assertEqual(json.loads(store.objects[ib.SYMBOLS_KEY]), expected)
        # Nifty 50's list missed this run: its stored list still maps its stocks.
        ib.run(store, self.get, date(2026, 12, 2), limit=10, groups_payload=GROUPS_PAYLOAD,
               fetch_members=lambda sizes: {"Nifty Capital Markets": lists["Nifty Capital Markets"]})
        self.assertEqual(json.loads(store.objects[ib.SYMBOLS_KEY]), expected)


class ChangesTests(unittest.TestCase):
    def test_changes_count_sessions_of_the_index_own_bars(self):
        # Closes 1..300 on 300 sessions; another index's extra session does not shift the lookback.
        history = {f"2025-{i:04d}": {"X": (0, 0, 0, float(i), 0)} for i in range(1, 301)}
        history["2025-0000"] = {"Y": (0, 0, 0, 1.0, 0)}
        self.assertEqual(ib.changes("X", history), {"close": 300.0, "d1": 0.33, "m1": 7.53, "y1": 525.0})

    def test_a_change_further_back_than_the_bars_reach_is_none(self):
        history = {"2026-12-01": {"X": (0, 0, 0, 10.0, 0)}, "2026-12-02": {"X": (0, 0, 0, 11.0, 0)}, "2026-12-03": {"Y": (0, 0, 0, 1.0, 0)}}
        self.assertEqual(ib.changes("X", history), {"close": 11.0, "d1": 10.0, "m1": None, "y1": None})
        self.assertEqual(ib.changes("Z", history), {"close": None, "d1": None, "m1": None, "y1": None})

    def test_history_round_trips(self):
        history = {"2026-12-01": {"Nifty 50": (99.5, 101.0, 99.0, 100.0, 1000.0)}}
        self.assertEqual(ib.read_history(ib.write_history(history)), history)


MENU = """
<li><a href="/indices/equity/thematic-indices/nifty-capital-markets">Nifty Capital Markets</a></li>
<li><a href="/indices/equity/sectoral-indices/nifty-oil-and-gas-index">Nifty Oil and Gas Index</a></li>
<li><a href="/indices/equity/strategy-indices/nifty-top-15-equal-weight">Nifty Top 15 Equal Weight</a></li>
<li><a href="/indices/equity/strategy-indices/nifty-top15-equal-weight">Nifty Top 15 Equal Weight</a></li>
"""


def index_page(name, file):
    return (
        f'<input type="hidden" id="hdnSet" value="{name}" />'
        f'<a id="exportArchives" href="https://www.niftyindices.com//IndexConstituent/{file}.csv">Index Constituent</a>'
    )


def members_csv(*symbols):
    return "Company Name,Industry,Symbol,Series,ISIN Code\n" + "".join(f"{s} Ltd.,X,{s},EQ,INE0\n" for s in symbols)


class NiftyConstituentsTests(unittest.TestCase):
    SITE = {
        "https://www.niftyindices.com/": MENU,
        "https://www.niftyindices.com/indices/equity/thematic-indices/nifty-capital-markets": index_page("Nifty Capital Markets", "ind_cm"),
        "https://www.niftyindices.com/indices/equity/sectoral-indices/nifty-oil-and-gas-index": index_page("Nifty Oil and Gas Index", "ind_og"),
        # The site's own error: a second Top 15 page links another index's file.
        "https://www.niftyindices.com/indices/equity/strategy-indices/nifty-top-15-equal-weight": index_page("Nifty Top 15 Equal Weight", "ind_mob"),
        "https://www.niftyindices.com/indices/equity/strategy-indices/nifty-top15-equal-weight": index_page("Nifty Top 15 Equal Weight", "ind_t15"),
        "https://www.niftyindices.com/IndexConstituent/ind_cm.csv": members_csv("BSE", "CDSL"),
        "https://www.niftyindices.com/IndexConstituent/ind_og.csv": members_csv("ONGC"),
        "https://www.niftyindices.com/IndexConstituent/ind_mob.csv": members_csv(*[f"M{i}" for i in range(30)]),
        "https://www.niftyindices.com/IndexConstituent/ind_t15.csv": members_csv(*[f"T{i}" for i in range(15)]),
    }

    def get(self, url):
        text = self.SITE.get(url)
        response = Response(200 if text is not None else 404, text or "")
        response.raise_for_status = lambda: None if text is not None else (_ for _ in ()).throw(OSError(url))
        return response

    def test_each_index_takes_the_file_its_own_page_links(self):
        found = nifty_constituents({"NIFTY CAPITAL MARKETS": 2, "NIFTY OIL & GAS": None, "NIFTY IT": 10}, self.get)
        self.assertEqual(found["NIFTY CAPITAL MARKETS"], [("BSE", "BSE Ltd."), ("CDSL", "CDSL Ltd.")])
        self.assertEqual(found["NIFTY OIL & GAS"], [("ONGC", "ONGC Ltd.")])
        self.assertNotIn("NIFTY IT", found)  # no page: nothing guessed

    def test_a_list_not_nses_size_is_refused_for_the_next_page(self):
        found = nifty_constituents({"NIFTY TOP 15 EQUAL WEIGHT": 15}, self.get)
        self.assertEqual([symbol for symbol, _ in found["NIFTY TOP 15 EQUAL WEIGHT"]], [f"T{i}" for i in range(15)])

    def test_a_page_naming_another_index_is_skipped(self):
        site = {**self.SITE, "https://www.niftyindices.com/indices/equity/thematic-indices/nifty-capital-markets": index_page("Nifty Mobility", "ind_cm")}
        with unittest.mock.patch.dict(self.SITE, site):
            self.assertEqual(nifty_constituents({"NIFTY CAPITAL MARKETS": None}, self.get), {})

    def test_nse_sizes_add_advances_declines_and_unchanged(self):
        payload = {"data": [{"index": "NIFTY 50", "advances": "30", "declines": "19", "unchanged": "1"}, {"index": "INDIA VIX"}]}
        self.assertEqual(ib.nse_sizes(payload), {"NIFTY 50": 50})


if __name__ == "__main__":
    unittest.main()


def read_lines(body):
    return json.loads(gzip.decompress(body))


class LineTests(unittest.TestCase):
    ENTRIES = [
        {"name": "Nifty 50", "slug": "nifty-50", "group": "Derivatives", "headline": 0},
        {"name": "Nifty Auto", "slug": "nifty-auto", "group": "Sectoral", "headline": None},
    ]

    def test_closes_are_hundredths_from_the_last_one_with_gaps_null(self):
        closes = {"Nifty 50": {"2026-12-01": 100.0, "2026-12-03": 100.55}, "Nifty Auto": {"2026-12-02": 7.0}}
        body = read_lines(ib.lines_object(self.ENTRIES, closes, ["2026-12-01", "2026-12-02", "2026-12-03"]))
        self.assertEqual(body["c"], {"nifty-50": [10000, None, 55], "nifty-auto": [None, 700, None]})
        self.assertEqual(body["indices"], self.ENTRIES)

    def test_a_week_ends_on_its_last_session(self):
        # Friday 4 December was a holiday here; the 31st and the 1st share an ISO week.
        days = ["2026-11-30", "2026-12-03", "2026-12-07", "2026-12-08", "2026-12-31", "2027-01-01"]
        self.assertEqual(ib.week_ends(days), ["2026-12-03", "2026-12-08", "2027-01-01"])

    def test_the_run_writes_both_lines_with_the_markets_own_indices_marked(self):
        store = Store()
        text = day_file("04-12-2026", [("Nifty 50", 100.0), ("Nifty Oil & Gas", 50.0)])
        get = lambda url: Response(200, text) if "04122026" in url else Response(404)  # noqa: E731
        ib.run(store, get, date(2026, 12, 4), limit=3, groups_payload=GROUPS_PAYLOAD)
        for key in ("index-bars/NSE/lines.json.gz", "index-bars/NSE/lines-long.json.gz"):
            body = read_lines(store.objects[key])
            self.assertEqual(body["d"], ["2026-12-04"])
            self.assertEqual({row["slug"]: row["headline"] for row in body["indices"]}, {"nifty-50": 0, "nifty-oil-gas": None})
