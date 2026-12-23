import gzip
import json
import unittest
import unittest.mock
from datetime import UTC, datetime

from screener.markets import resolve
from workers import index_bars, index_days

NSE = resolve("NSE")
DAY = "2026-12-23"


def wall(clock: str, day: str = DAY) -> int:
    """The chart's stamp: the exchange's wall clock written as if it were UTC, in ms."""
    return int(datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=UTC).timestamp() * 1000)


def epoch(clock: str) -> int:
    return int(datetime.fromisoformat(f"{DAY}T{clock}+05:30").timestamp())


def chart(*rows):
    return {"data": {"grapthData": [[wall(clock), level, flag, 0, 0] for clock, level, flag in rows]}}


ALL_INDICES = {
    "timestamp": "23-Dec-2026 15:40",
    "data": [{"index": "NIFTY 50", "indexSymbol": "NIFTY 50"}, {"index": "NIFTY OIL & GAS", "indexSymbol": "NIFTY OIL AND GAS"}],
}


class DayLevelsTests(unittest.TestCase):
    def test_marks_take_the_last_traded_level_and_leave_the_auctions_out(self):
        levels = index_days.day_levels(
            chart(("09:00:00", 90.0, "PO"), ("09:14:59", 100.0, "NM"), ("09:18:00", 101.0, "NM"), ("09:20:30", 102.0, "NM")), DAY, NSE
        )
        self.assertEqual(levels, {epoch("09:15:00"): 100.0, epoch("09:20:00"): 101.0})

    def test_the_close_is_the_level_the_auction_settled(self):
        levels = index_days.day_levels(
            chart(("09:15:00", 100.0, "NM"), ("15:29:59", 110.0, "NM"), ("15:31:00", 500.0, "IC"), ("15:50:00", 112.0, "NM")), DAY, NSE
        )
        self.assertEqual(levels[epoch("15:25:00")], 100.0)
        self.assertEqual(levels[epoch("15:30:00")], 112.0)
        self.assertEqual(max(levels), epoch("15:30:00"))

    def test_another_sessions_line_and_a_refusal_are_nothing(self):
        self.assertEqual(index_days.day_levels(chart(("09:20:00", 1.0, "NM")), "2026-12-24", NSE), {})
        self.assertEqual(index_days.day_levels({"data": None}, DAY, NSE), {})
        self.assertEqual(index_days.day_levels(None, DAY, NSE), {})


class HoleTests(unittest.TestCase):
    def test_a_late_start_or_a_skipped_run_is_a_hole(self):
        self.assertFalse(index_days.has_hole([epoch("09:20:00"), epoch("09:25:00")], DAY, NSE))
        self.assertTrue(index_days.has_hole([epoch("11:00:00")], DAY, NSE))
        self.assertTrue(index_days.has_hole([epoch("09:20:00"), epoch("10:00:00")], DAY, NSE))


class WholeDayTests(unittest.TestCase):
    def test_each_index_is_asked_by_its_chart_name_and_shares_the_marks(self):
        charts = {
            "NIFTY 50": chart(("09:15:00", 100.0, "NM"), ("09:20:00", 101.0, "NM")),
            "NIFTY OIL AND GAS": chart(("09:18:00", 50.0, "NM"), ("09:20:00", 51.0, "NM")),
        }
        times, lines = index_days.whole_day(["Nifty 50", "Nifty Oil & Gas", "Unknown"], ALL_INDICES, DAY, charts.get)
        self.assertEqual(times, [epoch("09:15:00"), epoch("09:20:00")])
        self.assertEqual(lines, {"nifty-50": [100.0, 101.0], "nifty-oil-gas": [None, 51.0]})

    def test_the_exchange_is_left_alone_after_a_few_refusals(self):
        payload = {"data": [{"index": f"N{n}", "indexSymbol": f"N{n}"} for n in range(100)]}
        asked = []

        def refuse(symbol):
            asked.append(symbol)
            raise RuntimeError("403")

        self.assertIsNone(index_days.whole_day([f"N{n}" for n in range(100)], payload, DAY, refuse))
        self.assertLess(len(asked), index_days.MAX_FAILURES + index_days.WORKERS)


class EveningTests(unittest.TestCase):
    def test_the_evening_run_writes_every_index_whole_day(self):
        lines = gzip.compress(json.dumps({"indices": [{"name": "Nifty 50"}]}).encode())
        written = {}
        store = unittest.mock.Mock(get=lambda key: lines, put=lambda key, body, kind: written.__setitem__(key, json.loads(body)))
        with unittest.mock.patch.object(index_days, "nse_chart", lambda symbol: chart(("09:15:00", 100.0, "NM"), ("15:50:00", 101.0, "NM"))):
            index_bars.publish_day(store, ALL_INDICES)
            index_bars.publish_day(store, None)
        body = written["live/NSE/index-days.json"]
        self.assertEqual(body["session"], DAY)
        self.assertEqual(len(body["t"]), 76)
        self.assertEqual((body["c"]["nifty-50"][0], body["c"]["nifty-50"][-1]), (100.0, 101.0))
