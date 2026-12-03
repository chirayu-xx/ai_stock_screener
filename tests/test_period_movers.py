"""Each index's movers over a week, month, year and the year to date (workers/period_movers.py)."""

import unittest

import pandas as pd

from workers import period_movers

# 300 weekday sessions ending on Wednesday 2 Dec 2026, across a year end.
SESSIONS = [day.date() for day in pd.bdate_range(end="2026-12-02", periods=300)]


def history(last, *, start=100.0, sessions=SESSIONS):
    """Closes rising linearly from `start` to `last` over `sessions`."""
    step = (last - start) / (len(sessions) - 1)
    return {day: start + step * i for i, day in enumerate(sessions)}


def member(index, symbol, position=1):
    return {"index_name": index, "position": position, "symbol": symbol, "company": f"{symbol} (provider)"}


class PeriodChangesTest(unittest.TestCase):
    def test_lookbacks_are_sessions_and_ytd_is_from_the_last_close_of_last_year(self):
        closes = pd.Series(history(200.0))
        changes = period_movers.period_changes(closes)
        last_of_2025 = closes[[d.year == 2025 for d in closes.index]].iloc[-1]
        self.assertAlmostEqual(changes["w1"], round((200.0 / closes.iloc[-6] - 1) * 100, 2))
        self.assertAlmostEqual(changes["m1"], round((200.0 / closes.iloc[-22] - 1) * 100, 2))
        self.assertAlmostEqual(changes["ytd"], round((200.0 / last_of_2025 - 1) * 100, 2))

    def test_short_history_is_missing_not_zero(self):
        recent = SESSIONS[-10:]
        changes = period_movers.period_changes(pd.Series(history(110.0, sessions=recent)))
        self.assertIsNotNone(changes["w1"])
        self.assertIsNone(changes["y1"])
        self.assertIsNone(changes["ytd"])  # listed this year: no close of the last one


class PeriodMoversTest(unittest.TestCase):
    def test_ranked_per_index_and_period_without_stale_names(self):
        observations = {
            "UP": history(150.0),
            "DOWN": history(60.0),
            "FLAT": dict.fromkeys(SESSIONS, 100.0),
            # Did not trade on the last session: in no list.
            "STALE": {day: 100.0 + i for i, day in enumerate(SESSIONS[:-1])},
        }
        members = [member("Nifty 50", s) for s in ("UP", "DOWN", "FLAT", "STALE")] + [member("Next 50", "UP", 2)]
        rows = period_movers.period_movers(
            observations, SESSIONS, members, names={"UP": "Up Ltd"}, rated={"UP"})
        self.assertEqual([(row["name"], row["members"]) for row in rows], [("Nifty 50", 4), ("Next 50", 1)])
        month = rows[0]["periods"]["m1"]
        self.assertEqual([m["symbol"] for m in month["gainers"]], ["UP"])
        self.assertEqual([m["symbol"] for m in month["losers"]], ["DOWN"])
        self.assertEqual(month["gainers"][0]["company"], "Up Ltd")
        self.assertEqual(month["losers"][0]["company"], "DOWN (provider)")
        self.assertEqual((month["gainers"][0]["rated"], month["losers"][0]["rated"]), (True, False))
        self.assertEqual(set(rows[0]["periods"]), {"w1", "m1", "y1", "ytd"})

    def test_limit_and_no_sessions(self):
        observations = {f"S{i}": history(100.0 + i + 1) for i in range(5)}
        members = [member("Nifty 50", symbol) for symbol in observations]
        rows = period_movers.period_movers(observations, SESSIONS, members, names={}, rated=set(), limit=2)
        self.assertEqual([m["symbol"] for m in rows[0]["periods"]["y1"]["gainers"]], ["S4", "S3"])
        self.assertEqual(period_movers.period_movers(observations, [], members, names={}, rated=set()), [])


if __name__ == "__main__":
    unittest.main()
