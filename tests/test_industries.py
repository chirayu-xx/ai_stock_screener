"""Industries table: grouping, breadth shares, the level's RS rating and RRG rotation."""

import json
import unittest
from datetime import date, timedelta

import numpy as np

from storage.dashboard_repository import DashboardRepository
from workers import industries
from workers.market_breadth import UNDEFINED, breadth_panels

LENGTH = 320
SESSIONS = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(LENGTH)]


def points(closes):
    return {SESSIONS[offset]: (float(value), 1) for offset, value in enumerate(closes)}


def trend(start, step, sessions=LENGTH):
    return [start * (1 + step) ** offset for offset in range(sessions)]


class GroupingTests(unittest.TestCase):
    ROWS = [
        {"symbol": "A", "sector": "Tech", "industry": "Software", "market_cap": 10},
        {"symbol": "B", "sector": "Tech", "industry": "Software", "market_cap": 30},
        {"symbol": "C", "sector": "Energy", "industry": "Oil", "market_cap": 5},
        {"symbol": "D", "sector": "Energy", "industry": None, "market_cap": 5},
    ]

    def test_yahoo_industry_when_nothing_is_classified(self):
        groups = industries.industry_groups(self.ROWS)
        self.assertEqual(sorted(groups), ["oil", "software"])
        self.assertEqual(groups["software"]["sector"], "Tech")
        self.assertEqual([row["symbol"] for row in groups["software"]["members"]], ["B", "A"])

    def test_nse_basic_industry_one_spelling_and_unclassified_left_off(self):
        classified = {
            "A": {"basic": "Auto Parts & Equipment", "sector": "Automobile and Auto Components"},
            "B": {"basic": "Auto Parts and Equipment ", "sector": "Automobile and Auto Components"},
            "C": {"basic": "Auto Parts & Equipment", "sector": "Capital Goods"},
        }
        groups = industries.industry_groups(self.ROWS, classified)
        self.assertEqual(sorted(groups), ["auto-parts-and-equipment", "auto-parts-equipment"])
        group = groups["auto-parts-equipment"]
        self.assertEqual(group["name"], "Auto Parts & Equipment")
        self.assertEqual([row["symbol"] for row in group["members"]], ["A", "C"])
        self.assertNotIn("D", [row["symbol"] for g in groups.values() for row in g["members"]])

    def test_a_spelling_that_differs_only_in_case_is_one_group(self):
        classified = {
            "A": {"basic": "Cement & Cement Products", "sector": "Construction Materials"},
            "B": {"basic": "Cement & Cement Products", "sector": "Construction Materials"},
            "C": {"basic": "CEMENT & CEMENT PRODUCTS", "sector": "Construction Materials"},
        }
        groups = industries.industry_groups(self.ROWS, classified)
        self.assertEqual(list(groups), ["cement-cement-products"])
        self.assertEqual(groups["cement-cement-products"]["name"], "Cement & Cement Products")
        self.assertEqual(len(groups["cement-cement-products"]["members"]), 3)

    def test_sub_industries_split_a_basic_industry_into_two_or_more(self):
        rows = [{"symbol": s, "market_cap": cap} for s, cap in (("A", 1), ("B", 3), ("C", 2), ("D", 4), ("E", 5))]
        classified = {s: {"basic": "Pharmaceuticals", "sector": "Healthcare"} for s in "ABCD"}
        classified["E"] = {"basic": "Steel", "sector": "Metals"}
        basics = industries.industry_groups(rows, classified)
        tags = {"A": ("Pharmaceuticals", "Formulations"), "B": ("Pharmaceuticals", "Formulations"),
                "C": ("Pharmaceuticals", "API & Intermediates"),
                "D": ("Hospitals", "Chains"),  # tagged under a basic industry it no longer has
                "E": ("Steel", "Long Products")}  # the only sub-industry of its basic: no page
        subs = industries.sub_industry_groups(basics, tags)
        self.assertEqual(sorted(subs), ["pharmaceuticals--api-intermediates", "pharmaceuticals--formulations"])
        formulations = subs["pharmaceuticals--formulations"]
        self.assertEqual((formulations["name"], formulations["parent"], formulations["sector"]),
                         ("Formulations", "pharmaceuticals", "Healthcare"))
        self.assertEqual([row["symbol"] for row in formulations["members"]], ["B", "A"])


class MetricTests(unittest.TestCase):
    def test_breadth_share_counts_only_defined_flags(self):
        panel = np.array([[1, 0, UNDEFINED, 1]], dtype=np.int8)
        self.assertEqual(industries.breadth_share(panel, [0, 1, 2], 0), 50)
        self.assertIsNone(industries.breadth_share(panel, [2], 0))
        self.assertIsNone(industries.breadth_share(panel, [0], -1))

    def test_rs_needs_the_longest_horizon_and_ranks_one_to_ninety_nine(self):
        self.assertIsNone(industries.level_rs(np.ones(252)))
        self.assertAlmostEqual(industries.level_rs(np.ones(253)), 0.0)
        ratings = industries.rs_ratings({"a": 0.1, "b": 0.5, "c": None})
        self.assertEqual(ratings, {"a": 50, "b": 99})

    def test_rotation_quadrants(self):
        n = 260
        days, flat = SESSIONS[:n], points([100.0] * n)
        curve = np.exp(np.linspace(0, 1, n) ** 2)

        def quadrant(levels):
            return industries.rotation(days, np.array(levels), flat)[0]["quadrant"]

        # Outperforming faster and faster: leading; its mirror image: lagging.
        self.assertEqual(quadrant(100 * curve), "leading")
        self.assertEqual(quadrant(100 / curve), "lagging")
        # A long rise, then a slide: still above its mean, momentum gone.
        self.assertEqual(quadrant([*trend(100, 0.005, 220), *(100 * 1.005**219 * np.linspace(1, 0.95, 40))]), "weakening")
        # A long fall that has started to turn: below its mean, momentum back.
        self.assertEqual(quadrant([*trend(100, -0.005, 220), *(100 * 0.995**219 * np.linspace(1, 1.05, 40))]), "improving")
        shortest = industries.RATIO_SESSIONS + industries.MOMENTUM_SESSIONS
        self.assertIsNotNone(industries.rotation(days[:shortest], curve[:shortest], flat)[0])
        self.assertEqual(industries.rotation(days[: shortest - 1], curve[: shortest - 1], flat), (None, []))
        self.assertEqual(industries.rotation(days, curve, {}), (None, []))

    def test_a_short_dip_does_not_make_a_strong_industry_lagging(self):
        """Watches read "Lagging" with an RS rating of 89 after three weak weeks (22 Dec 2026)."""
        n = 260
        levels = [*trend(100, 0.003, 245), *(100 * 1.003**244 * np.linspace(1, 0.92, 15))]
        now, _ = industries.rotation(SESSIONS[:n], np.array(levels), points([100.0] * n))
        self.assertEqual(now["quadrant"], "weakening")

    def test_rotation_trail_is_one_point_a_week_ending_on_the_last_session(self):
        days = SESSIONS[:260]
        levels = 100 * np.exp(np.linspace(0, 1, 260) ** 2)
        now, trail = industries.rotation(days, levels, points([100.0] * 260))
        self.assertEqual(len(trail), industries.TRAIL_WEEKS)
        self.assertEqual(trail[-1]["d"], days[-1].isoformat())
        self.assertEqual({key: trail[-1][key] for key in now}, now)
        self.assertEqual(len({date.fromisoformat(p["d"]).isocalendar()[:2] for p in trail}), len(trail))

    def test_weekly_ema_flags(self):
        observations = {"UP": points(trend(100, 0.003)), "DOWN": points(trend(100, -0.003)), "NEW": {}}
        observations["NEW"] = {day: value for day, value in points(trend(10, 0.01)).items() if day >= SESSIONS[-40]}
        flags = industries.weekly_ema_flags(observations, SESSIONS, ["UP", "DOWN", "NEW"])
        self.assertEqual(sorted(flags), ["e20w", "e40w", "e4w"])
        self.assertEqual(flags["e40w"].shape, (2, 3))
        self.assertEqual(list(flags["e4w"][1]), [1, 0, 1])
        # Under 20 weekly closes: the 20- and 40-week lines are not defined for NEW.
        self.assertEqual(list(flags["e20w"][1]), [1, 0, UNDEFINED])
        self.assertEqual(list(flags["e40w"][0]), [1, 0, UNDEFINED])

    def test_stage_mix_counts_the_snapshot_stage_and_ties_go_to_the_larger_caps(self):
        members = [{"stage": "Stage 4"}, {"stage": "Stage 2"}, {"stage": "Stage 2"}, {"stage": "Stage 4"}, {}]
        self.assertEqual(industries.stage_mix(members), ({"Stage 2": 2, "Stage 4": 2}, "Stage 4"))
        self.assertEqual(industries.stage_mix([{}]), ({}, None))


class BuildTests(unittest.TestCase):
    def build(self, observations, rows, **kwargs):
        classification = {row["symbol"]: (row["sector"], row["industry"]) for row in rows}
        prepared = breadth_panels(observations, SESSIONS, classification, benchmark_points=kwargs.get("benchmark_points"))
        return industries.build_industries(observations, SESSIONS, rows, prepared=prepared, **kwargs)

    def test_table_and_detail(self):
        observations = {
            "UP1": points(trend(100, 0.003)),
            "UP2": points(trend(50, 0.002)),
            "DOWN": points(trend(100, -0.002)),
        }
        rows = [
            {"symbol": "UP1", "sector": "S", "industry": "Rising", "market_cap": 300, "company": "Up One",
             "stage": "Stage 2", "rs_rating": "91.0", "pct_change_1d": 0.5},
            {"symbol": "UP2", "sector": "S", "industry": "Rising", "market_cap": 100, "stage": "Stage 2"},
            {"symbol": "DOWN", "sector": "S", "industry": "Falling", "market_cap": 200, "stage": "Stage 4"},
        ]
        benchmark = points([100.0] * len(SESSIONS))
        run_date = SESSIONS[-2].isoformat()
        directory, objects = self.build(observations, rows, benchmark_points=benchmark, run_date=run_date)
        self.assertEqual(directory["last_session"], run_date)
        table = directory["industries"]
        self.assertEqual([entry["slug"] for entry in table], ["rising", "falling"])
        rising, falling = table
        self.assertNotIn("members", rising)
        self.assertEqual((rising["e4w"], rising["e40w"], rising["e4w_w"]), (100, 100, 0))
        self.assertEqual((falling["e4w"], falling["s2"]), (0, 0))
        # Two groups: the percentile rule (breadth's) puts the weaker one at the median.
        self.assertEqual((rising["rs"], falling["rs"]), (99, 50))
        self.assertEqual((rising["stage"], rising["dominant_stage"]), ("Stage 2", "Stage 2"))
        self.assertEqual(rising["rotation"]["quadrant"], "leading")
        self.assertGreater(rising["y1"], 0)
        self.assertLess(falling["w1"], 0)
        self.assertIsNone(rising["ytd"])  # every session is in 2025: no prior-year close

        detail = objects["rising"]
        self.assertEqual({key: detail[key] for key in rising if key != "m"}, {k: v for k, v in rising.items() if k != "m"})
        self.assertEqual(rising["m"], [member["s"] for member in detail["members"]])
        self.assertNotIn("m", detail)
        self.assertEqual(detail["stages"], {"Stage 2": 2})
        self.assertEqual(detail["level"]["series"][:11], '{"c":[10000')
        self.assertEqual(detail["trail"][-1]["d"], run_date)
        first = detail["members"][0]
        self.assertEqual(first, {"s": "UP1", "c": "Up One", "d1": 0.5})  # the rest is the screener's own row
        json.dumps(objects, allow_nan=False)  # what R2 is sent

    def test_sub_industries_are_rows_rated_within_their_level(self):
        observations = {s: points(trend(100, step)) for s, step in
                        (("A", 0.003), ("B", 0.002), ("C", -0.002), ("D", 0.001))}
        rows = [{"symbol": s, "sector": "S", "industry": None, "market_cap": 10} for s in observations]
        classified = {s: {"basic": "Pharma" if s != "D" else "Steel", "sector": "S"} for s in observations}
        tags = {"A": ("Pharma", "Formulations"), "B": ("Pharma", "Formulations"), "C": ("Pharma", "API")}
        directory, objects = self.build(observations, rows, classified=classified, sub_tags=tags)
        rows_by_slug = {entry["slug"]: entry for entry in directory["industries"]}
        self.assertEqual(sorted(rows_by_slug), ["pharma", "pharma--api", "pharma--formulations", "steel"])
        self.assertEqual(rows_by_slug["pharma--formulations"]["parent"], "pharma")
        self.assertIsNone(rows_by_slug["pharma"]["parent"])
        self.assertEqual((rows_by_slug["pharma--formulations"]["rs"], rows_by_slug["pharma--api"]["rs"]), (99, 50))
        self.assertEqual(objects["pharma--api"]["members"][0]["s"], "C")
        self.assertEqual(objects["pharma--api"]["parent_name"], "Pharma")
        self.assertEqual([sub["slug"] for sub in objects["pharma"]["subs"]], ["pharma--formulations", "pharma--api"])
        self.assertEqual(set(objects["pharma"]["subs"][0]), set(industries.SUB_FIELDS))
        self.assertNotIn("subs", objects["steel"])
        # The stock page's link is worked out from these two names: it must be a page.
        self.assertEqual(industries.member_subs(directory), {"A": "Formulations", "B": "Formulations", "C": "API"})

    def test_live_weights_take_each_stocks_cap_from_the_sectors(self):
        directory = {"last_session": "2026-12-24", "industries": [{"slug": "pharma", "m": ["A", "Z"]}, {"slug": "old"}]}
        weights = {"healthcare": {"last_session": "2026-12-24", "members": [["A", 3.0]]}}
        self.assertEqual(industries.live_weights(directory, weights), {
            "pharma": {"last_session": "2026-12-24", "members": [["A", 3.0], ["Z", None]]},
            "old": {"last_session": "2026-12-24", "members": []},
        })

    def test_a_group_with_no_prices_is_kept_with_nothing_reported(self):
        rows = [{"symbol": "GHOST", "sector": "S", "industry": "Empty", "market_cap": 1}]
        observations = {"REAL": points(trend(10, 0.001))}
        prepared = breadth_panels(observations, SESSIONS, {"REAL": ("S", "Other")})
        directory, objects = industries.build_industries(observations, SESSIONS, rows, prepared=prepared)
        (entry,) = directory["industries"]
        self.assertEqual(entry["count"], 1)
        for key in ("m1", "e4w", "s2", "rs", "rotation", "dominant_stage"):
            self.assertIsNone(entry[key], key)
        self.assertIsNone(objects["empty"]["level"])
        self.assertEqual(objects["empty"]["members"], [{"s": "GHOST", "c": None, "d1": None}])


class StoreTests(unittest.TestCase):
    def test_objects_then_directory_then_the_stale_ones_go(self):
        written, removed = [], []

        class Store:
            def put(self, path, data, content_type):
                written.append((path, json.loads(data)))

            def list(self, prefix):
                return [path for path, _ in written] + [f"{prefix}/retired.json"]

            def remove(self, paths):
                removed.extend(paths)
                return len(paths)

        repository = DashboardRepository.__new__(DashboardRepository)
        repository.market = "US"
        repository._r2 = Store()
        self.assertTrue(repository.put_industry_objects({"industries": []}, {"software": {"name": "Software"}}))
        self.assertEqual([path for path, _ in written], ["industries/US/software.json", "industries/US/directory.json"])
        self.assertEqual(written[1][1], {"market": "US", "industries": []})
        self.assertEqual(removed, ["industries/US/retired.json"])
        repository._r2 = None
        self.assertFalse(repository.put_industry_objects({}, {}))


if __name__ == "__main__":
    unittest.main()
