"""The stricter Blend: what a company guided, what that makes of its next three years, and its place."""

import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from screener import cupel_blend, forecast, guidance
from screener.cupel_blend import Company, Industry
from screener.guidance import CRORE, Target, none_given
from storage.dashboard_repository import DashboardRepository
from workers import cupel_blend as worker

TODAY = date(2026, 12, 23)
QUARTER = date(2026, 9, 30)


def entry(title, low, *, high=None, unit="%", metric="revenue growth", due="FY27", said="2026-11-05", quote=None, **more):
    return {
        "id": "KMEW-1", "type": "guidance", "status": "open", "title": title, "metric": metric, "unit": unit, "due": due,
        "value_low": low, "value_high": high, "last_call": said,
        "checks": [{"call_date": said, "quote": title if quote is None else quote}], **more,
    }


def read(*entries, sales=100 * CRORE, printed=guidance.in_quotes, names=frozenset(), **sorted_as):
    return guidance.read(entries, since="2026-04-01", sales=sales, names=set(names), printed=printed, **sorted_as)


def books(revenue=(60, 72, 85, 100), profit=10, *, trailing=110, cap=300, **basis):
    """A company's accounts in crore: 10% profit, 20% EBITDA."""
    years = [f"{2027 - len(revenue) + at}-03-31" for at in range(len(revenue))]
    income = {
        "revenue": [value * CRORE for value in revenue],
        "operating_profit": [value * 0.2 * CRORE for value in revenue],
        "pbt": [value * profit / 75 * CRORE for value in revenue],
        "tax": [value * profit / 300 * CRORE for value in revenue],
        "net_profit": [value * profit / 100 * CRORE for value in revenue],
        "depreciation": [value * 0.0667 * CRORE for value in revenue],
    }
    sheet = {"shareholders_equity": [value * 0.6 * CRORE for value in revenue]}
    row = {"revenue_ttm": trailing * CRORE, "ebitda_ttm": trailing * 0.2 * CRORE,
           "net_profit_ttm": trailing * profit / 100 * CRORE, "period_end": "2026-09-30", **basis}
    return forecast.accounts(
        {"income": {"periods": years, "rows": income}, "balance": {"periods": years, "rows": sheet}},
        row, cap * CRORE, since_year=26, quarter_end=QUARTER)


def part(share, *, growth=None, sales=None):
    return guidance.Part(share, sales or {}, growth or {})


def target(value, said="2026-11-05", title="Revenue growth"):
    return Target(value, said, title)


class GuidanceTests(unittest.TestCase):
    def test_a_target_is_read_with_its_year_and_the_low_end_of_its_range(self):
        found = read(entry("Revenue growth of 60-80% in FY27", 60, high=80))
        self.assertAlmostEqual(found.growth[27].value, 0.60)

    def test_only_a_target_about_the_whole_company_counts(self):
        self.assertEqual(read(entry("Export revenue growth of 40% in FY27", 40)), none_given())
        named = entry("Knowledge Marine revenue growth of 40% in FY27", 40)
        self.assertIn(27, read(named, names=guidance.name_words("Knowledge Marine & Engineering", "KMEW")).growth)

    def test_a_figure_no_call_prints_is_refused(self):
        self.assertFalse(read(entry("Revenue growth of 40% in FY27", 40, quote="we will grow well")).growth)
        self.assertTrue(read(entry("Double-digit revenue growth in FY27", 10, quote="low double-digit growth")).growth)

    def test_a_figure_beside_the_quoted_sentence_is_printed(self):
        said = entry("Revenue growth of 80% in FY27", 80, quote="Yes, that is what we expect this year.")
        call = "Analyst: so 80% growth this year? Management: Yes, that is what we expect this year. Thank you."
        self.assertFalse(guidance.in_quotes(said))
        self.assertTrue(guidance.near_quote(said, said["checks"][0]["quote"], call))
        self.assertFalse(guidance.near_quote(said, said["checks"][0]["quote"], call.replace("80%", "180%")))

    def test_a_margin_management_expects_to_hold_is_guided(self):
        """Alembic, 10 Nov 2026: the figure stands in the sentence before the one stored."""
        held = entry("FY27 EBITDA margin improvement over FY26", 22, metric="EBITDA margin",
                     quote="So we should expect the margin profile to hold for the rest of the year.")
        call = ("for the first half, we have about 22%EBITDA margins, which we expect to continue towards the second half "
                "as well. So we should expect the margin profile to hold for the rest of the year.")
        printed = lambda e: guidance.near_quote(e, e["checks"][0]["quote"], call)  # noqa: E731
        self.assertAlmostEqual(read(held, printed=printed).margin[27].value, 0.22)

    def test_the_newest_call_wins_and_of_two_in_one_call_the_lower(self):
        old = entry("Revenue growth of 50% in FY27", 50, said="2026-05-10")
        new, lower = entry("Revenue growth of 30% in FY27", 30), entry("Revenue growth of 25% in FY27", 25)
        self.assertAlmostEqual(read(old, new).growth[27].value, 0.30)
        self.assertAlmostEqual(read(new, lower, old).growth[27].value, 0.25)

    def test_stale_dropped_and_wrong_sized_targets_are_left_out(self):
        fresh = entry("Revenue growth of 20% in FY28", 20, due="FY28")
        self.assertNotIn(27, read(entry("Revenue growth of 50% in FY27", 50, said="2025-11-10"), fresh).growth)
        self.assertFalse(read(entry("Revenue growth of 50% in FY27", 50, status="dropped")).growth)
        lone = entry("Revenue of Rs 5,000 crore in FY27", 5000, unit="Rs crore", metric="revenue")
        self.assertFalse(read(lone).sales)
        self.assertEqual(read(lone, sales=4000 * CRORE).sales[27].value, 5000 * CRORE)

    def test_words_no_rule_knows_are_read_as_the_models_say(self):
        """Aarti Pharmalabs, 4 Nov 2026: read as no guidance, its future PEG said its profit was falling."""
        said = entry("15-18% growth in revenue and EBITDA for next 3-4 years", 15, high=18,
                     metric="revenue and EBITDA growth", due="FY30")
        self.assertEqual(read(said), none_given())
        found = read(said, meant=lambda entry: [["", "sales_growth", 15, 18], ["", "ebitda_growth", 15, 18]])
        self.assertAlmostEqual(found.growth[30].value, 0.15)
        self.assertFalse(read(said, meant=lambda entry: [["", "sales_growth", 25, 25]]).growth, "not in the call")

    def test_a_segment_is_read_apart_from_the_company(self):
        said = entry("Electronics division revenue growth of ~40% in FY27", 40)
        meant = lambda entry: [["Electronics", "sales_growth", 40, 40]]  # noqa: E731
        found = read(said, meant=meant, shares={"Electronics": 0.5, "Railway": 0.5})
        self.assertFalse(found.guides_sales)
        self.assertEqual(list(found.parts), ["Electronics"])
        self.assertAlmostEqual(found.parts["Electronics"].growth[27].value, 0.40)
        self.assertFalse(read(said, meant=meant).parts, "a split that no longer names it")

    def test_a_segments_rupee_target_is_sized_against_the_segment(self):
        said = entry("CDMO revenue of Rs 20 crore in FY27", 20, unit="Rs crore", metric="CDMO revenue")
        meant = lambda entry: [["CDMO", "sales", 20, 20]]  # noqa: E731
        self.assertEqual(read(said, meant=meant, shares={"CDMO": 0.13}).parts["CDMO"].sales[27].value, 20 * CRORE)
        self.assertFalse(read(said, meant=meant, shares={"CDMO": 0.9}).parts)

    def test_due_dates(self):
        self.assertEqual([guidance.due_year(due) for due in ("FY27", "FY'27", "2027", "FY27-FY29", None, "next year")],
                         [27, 27, 27, 29, None, 0])

    def test_an_outlook_fills_only_a_year_the_ledger_leaves_empty(self):
        said = {"growth_pct": 15, "scope": "company", "growth_metric": "revenue", "period": "FY 27"}
        self.assertAlmostEqual(worker.with_outlook(none_given(), said, "2026-11-05").growth[27].value, 0.15)
        held = read(entry("Revenue growth of 40% in FY27", 40))
        self.assertIs(worker.with_outlook(held, said, "2026-11-05"), held)

    def test_an_outlook_with_no_year_is_for_this_year_and_the_next(self):
        """Sakar, 2 Nov 2026: FY27 in rupees in the ledger, and "35% ... in this year and the coming year"."""
        said = {"growth_pct": 35, "scope": "company", "growth_metric": "revenue", "period": None}
        this_year = read(entry("Revenue growth of 40% in FY27", 40))
        found = worker.with_outlook(this_year, said, "2026-11-02").growth
        self.assertEqual({due: round(target.value, 2) for due, target in found.items()}, {27: 0.40, 28: 0.35})
        later = read(entry("Revenue growth of 20% in FY28", 20, due="FY28"))
        self.assertIs(worker.with_outlook(later, said, "2026-11-02"), later)
        half = said | {"period": "H2 FY27"}
        self.assertIs(worker.with_outlook(this_year, half, "2026-11-02"), this_year)


class SalesPathTests(unittest.TestCase):
    def test_a_target_naming_the_year_beats_a_newer_general_one(self):
        """KMEW (80% in FY27) and Shadowfax (38%) were given a general, lower rate."""
        guided = none_given()._replace(growth={27: target(0.80, "2026-08-01"), None: target(0.25, title="25% a year")})
        sales, own = forecast.sales_path(books(), guided, None)
        self.assertAlmostEqual(sales[27] / CRORE, 180)
        self.assertAlmostEqual(sales[28] / sales[27], 1.25)
        self.assertEqual(own, 3)

    def test_a_later_sales_target_sets_the_years_on_the_way(self):
        guided = none_given()._replace(growth={27: target(0.80)}, sales={29: target(1000 * CRORE)})
        sales, _ = forecast.sales_path(books(), guided, None)
        self.assertAlmostEqual(sales[29] / CRORE, 1000)
        self.assertAlmostEqual(sales[28] / sales[27], sales[29] / sales[28])

    def test_an_unguided_year_takes_the_lower_of_peers_and_its_own_trend(self):
        guided = none_given()._replace(growth={27: target(0.50)})
        sales, own = forecast.sales_path(books(), guided, 0.12)
        self.assertAlmostEqual(sales[28] / sales[27], 1.12)
        self.assertEqual(own, 1)

    def test_the_first_year_is_at_least_what_is_already_sold(self):
        sales, _ = forecast.sales_path(books(trailing=130), none_given(), 0.05)
        self.assertAlmostEqual(sales[27] / CRORE, 130)

    def test_a_short_history_is_its_trend_not_nothing(self):
        """Rubicon had three years of accounts: its growth was read as zero and its PEG as 91."""
        self.assertAlmostEqual(books(revenue=(80, 100)).trend, 0.25)
        self.assertIsNone(books(revenue=(100,)).trend)
        self.assertEqual(books(revenue=(120, 110, 105, 100), trailing=100).trend, 0.0)


    def test_guided_segments_add_up_to_the_companys_sales(self):
        """Amber guides each division and no total: 47% at 40%, 6% at 15% and 47% at 20% is 29% in all."""
        held = books(trailing=100)
        parts = {"Electronics": part(0.47, growth={27: target(0.40)}), "Railway": part(0.06, growth={27: target(0.15)}),
                 "Consumer": part(0.47, growth={27: target(0.20)})}
        guided = none_given()._replace(parts=parts)
        sales, own = forecast.sales_path(held, guided, 0.05)
        self.assertAlmostEqual(sales[27] / held.revenue - 1, 0.291)
        self.assertEqual(own, 0, "its own total is still not guided")
        self.assertTrue(guided.guides_most_sales)

    def test_the_rest_of_the_company_grows_at_the_unguided_rate(self):
        held = books(trailing=100)
        guided = none_given()._replace(parts={"CDMO": part(0.13, growth={27: target(0.40)})})
        sales, _ = forecast.sales_path(held, guided, 0.0)
        self.assertAlmostEqual(sales[27] / held.revenue - 1, 0.052)
        self.assertFalse(guided.guides_most_sales)

    def test_the_companys_own_figure_beats_its_segments(self):
        held = books(trailing=100)
        guided = none_given()._replace(growth={27: target(0.15)}, parts={"CDMO": part(0.5, growth={27: target(0.40)})})
        self.assertAlmostEqual(forecast.sales_path(held, guided, 0.0)[0][27] / held.revenue - 1, 0.15)


class OutlookTests(unittest.TestCase):
    def test_nobody_says_how_it_will_grow(self):
        self.assertIsNone(forecast.outlook(books(revenue=(100,)), none_given(), None, None))

    def test_peg_is_todays_pe_over_profit_growth(self):
        view = forecast.outlook(books(), none_given()._replace(growth={None: target(0.20, title="20% a year")}), None, None)
        self.assertAlmostEqual(view.sales_growth, 0.20)
        self.assertAlmostEqual(view.pe, 300 / 11)
        self.assertAlmostEqual(view.peg, view.pe / (100 * view.profit_growth))

    def test_research_is_added_back_to_both_ends(self):
        guided = none_given()._replace(growth={None: target(0.20, title="20% a year")})
        view = forecast.outlook(books(), guided, None, 5 * CRORE)
        self.assertLess(view.peg, view.peg_before_research)
        self.assertAlmostEqual(view.pe, 300 / (11 + 0.75 * 0.05 * 110))

    def test_accounts_on_two_bases_say_nothing(self):
        self.assertFalse(books(trailing=400).same_basis)
        self.assertIsNone(forecast.outlook(books(trailing=400), none_given(), 0.2, None))

    def test_growth_no_guidance_supports_has_no_peg(self):
        view = forecast.outlook(books(profit=1), none_given()._replace(
            growth={None: target(0.9, title="90% a year")}, margin={None: target(0.35)}), None, None)
        self.assertGreater(view.profit_growth, forecast.GROWTH_HELD)
        self.assertIsNone(view.peg)

    def test_a_yearly_margin_gain_builds_and_a_single_one_does_not(self):
        each = none_given()._replace(margin_gain={None: target(0.01, title="100 bps margin expansion every year")})
        once = none_given()._replace(margin_gain={None: target(0.01, title="100 bps margin expansion over two years")})
        self.assertAlmostEqual(forecast.margin_in(books(), each, 29), 0.23)
        self.assertAlmostEqual(forecast.margin_in(books(), once, 29), 0.21)

    def test_a_dearer_price_returns_less(self):
        def at(cap):
            held = books(cap=cap)
            return forecast.expected_return(held, none_given(), forecast.outlook(held, none_given(), 0.15, None), 0.10)

        self.assertGreater(at(150), at(300))


def company(symbol="A", *, row=None, **more):
    scores = dict.fromkeys(("quality_score", "growth_score", "momentum_score", "value_score", "risk_score"), 50)
    return Company(symbol=symbol, row={"sector": "Industrials", "market_cap": 300 * CRORE, **scores, **(row or {})}, **more)


class MarkTests(unittest.TestCase):
    def test_the_weights_add_to_a_hundred(self):
        self.assertEqual(sum(cupel_blend.WEIGHTS.values()), 100)

    def test_below_the_200_day_average_costs_nearly_everything(self):
        def mark(gap, slope=1):
            return cupel_blend.average_mark({"price_to_ma200_pct": gap, "ma200_slope_pct": slope})

        self.assertEqual([mark(5), mark(5, -1), mark(-0.0001) > 19, mark(-5), mark(-28)], [100, 65, True, 0, 0])
        self.assertEqual(mark(-2.5, -1), 5)
        self.assertIsNone(cupel_blend.average_mark({}))

    def test_stage_two_marks_highest(self):
        self.assertEqual(max(cupel_blend.STAGES, key=cupel_blend.STAGES.get), "Stage 2")
        self.assertEqual(cupel_blend.STAGES["Stage 4"], 0)

    def test_between(self):
        self.assertEqual([cupel_blend.between(peg, 3, 1.5, 0.5) for peg in (4, 3, 1.5, 1, 0.5, 0.1)], [0, 0, 50, 75, 100, 100])
        self.assertIsNone(cupel_blend.between(None, 0, 1, 2))

    def test_unknown_counts_as_the_middle_and_inapplicable_shares_its_weight(self):
        self.assertAlmostEqual(cupel_blend.blended({"call": 100, "momentum": None}), (25 * 100 + 10 * 50) / 35)
        self.assertEqual(cupel_blend.blended({"call": 100}), 100)
        self.assertIsNone(cupel_blend.blended({"call": None}))

    def test_an_old_call_moves_a_stock_less(self):
        def marks(newest):
            return cupel_blend.call_marks(
                [company(symbol, call=(score, day)) for symbol, score, day in (
                    ("A", 90, newest), ("B", 60, TODAY), ("C", 30, TODAY))], TODAY)

        self.assertEqual(marks(TODAY)["A"], 100)
        self.assertLess(marks(date(2026, 9, 24))["A"], 80)
        self.assertNotIn("A", marks(date(2026, 5, 1)))

    def test_a_bank_is_judged_on_price_margin_and_bad_loans(self):
        def bank(symbol, cap, gnpa):
            quarters = [{"period_end": f"{year}-{end}", "nim_calc": 0.03, "credit_cost": 0.01, "gnpa": bad}
                        for year, bad in ((2025, 0.03), (2026, gnpa)) for end in ("06-30", "09-30")]
            return company(symbol, row={"sector": cupel_blend.FINANCIAL, "market_cap": cap}, kind="Private Sector Bank",
                           book_equity=100, trailing_profit=10, bank=tuple(quarters))

        marks = cupel_blend.bank_marks([bank("CHEAP", 100, 0.02), bank("SAME", 200, 0.03), bank("DEAR", 400, 0.036)])
        # Price, margin and bad loans, a third each: margins all stood still.
        self.assertAlmostEqual(marks["CHEAP"], (100 + 50 + 75) / 3)
        self.assertAlmostEqual(marks["SAME"], 50)
        self.assertAlmostEqual(marks["DEAR"], (0 + 50 + 25) / 3)


class RankTests(unittest.TestCase):
    def test_no_rule_blocks_a_company_and_the_place_is_across_all(self):
        """A stock below its average or with nothing known is ranked, never left out."""
        rows = cupel_blend.rank([
            company("STRONG", books=books(), row={"momentum_score": 90, "stage": "Stage 2", "price_to_ma200_pct": 20}),
            company("FALLING", books=books(), row={"momentum_score": 90, "stage": "Stage 4", "price_to_ma200_pct": -20}),
            company("BLANK"),
        ], TODAY)
        self.assertEqual({row["symbol"] for row in rows}, {"STRONG", "FALLING", "BLANK"})
        self.assertEqual((rows[0]["symbol"], rows[0]["rank"], rows[0]["percentile"]), ("STRONG", 1, 100))
        self.assertEqual(rows[-1]["percentile"], 0)

    def test_a_silent_company_takes_its_peers_growth_at_half_marks(self):
        slug = Industry("dredging", "Dredging", 90, "leading")
        guided = none_given()._replace(growth={None: target(0.25, title="25% a year")})
        rows = {row["symbol"]: row for row in cupel_blend.rank([
            *(company(f"P{at}", books=books(), guided=guided, basic=slug) for at in range(3)),
            company("QUIET", books=books(revenue=(40, 55, 75, 100)), basic=slug),
        ], TODAY)}
        self.assertEqual(rows["P0"]["basis"], "guided")
        self.assertEqual(rows["QUIET"]["basis"], "peers or trend")
        self.assertAlmostEqual(rows["QUIET"]["growth"], 25, delta=0.1)
        self.assertAlmostEqual(rows["QUIET"]["marks"]["future_growth"] - 50, (rows["P0"]["marks"]["future_growth"] - 50) / 2, delta=0.1)

    def test_a_financial_has_no_pace_or_return_to_mark(self):
        row = cupel_blend.rank([company("BANK", row={"sector": cupel_blend.FINANCIAL, "roe": 0.15}), company()], TODAY)
        marks = next(item["marks"] for item in row if item["symbol"] == "BANK")
        self.assertNotIn("pace", marks)
        self.assertNotIn("return", marks)
        self.assertEqual(marks["capital"], 50)

    def test_pace_is_this_year_against_what_was_guided(self):
        guided = none_given()._replace(growth={27: target(0.20)})
        self.assertAlmostEqual(cupel_blend.pace_mark(company(books=books(), guided=guided, so_far=0.05)), 0)
        self.assertAlmostEqual(cupel_blend.pace_mark(company(books=books(), guided=guided, so_far=0.20)), 50)
        self.assertIsNone(cupel_blend.pace_mark(company(books=books(), so_far=0.20)))

    def test_an_entry_says_which_margin_it_rests_on(self):
        rate = {"growth": {None: target(0.25, title="25% a year")}}
        rows = {row["symbol"]: row for row in cupel_blend.rank([
            company("HELD", books=books(), guided=none_given()._replace(**rate)),
            company("UP", books=books(), guided=none_given()._replace(**rate, margin={28: target(0.24)})),
            company("LATER", books=books(), guided=none_given()._replace(**rate, margin={31: target(0.24)})),
            company("BLANK"),
        ], TODAY)}

        def used(symbol):
            return tuple(rows[symbol].get(name) for name in ("margin_now", "margin_used", "margin_year", "margin_guided"))

        self.assertEqual(used("HELD"), (20.0, 20.0, 29, False))
        self.assertEqual(used("UP"), (20.0, 24.0, 29, True))
        self.assertEqual(used("LATER"), (20.0, 20.0, 29, False))
        self.assertEqual(used("BLANK"), (None,) * 4)
        self.assertNotIn("margin_used", cupel_blend.for_viewers(rows.values())[0])

    def test_a_viewer_gets_the_place_and_no_estimate(self):
        guided = none_given()._replace(growth={None: target(0.25, title="25% a year")})
        rows = cupel_blend.rank([company("A", books=books(), guided=guided), company("B")], TODAY)
        self.assertIsNotNone(rows[0]["marks"]["peg"])
        viewers = cupel_blend.for_viewers(rows)
        self.assertEqual([(row["symbol"], row["percentile"]) for row in viewers], [("A", 100), ("B", 0)])
        for row in viewers:
            self.assertLessEqual(set(row), {"symbol", "percentile", "marks", *cupel_blend.FACTS})
            self.assertFalse(set(row["marks"]) & cupel_blend.ESTIMATES)

    def test_a_misread_research_figure_is_ignored(self):
        """Uno Minda's was once read as ₹37,000 crore."""
        guided = none_given()._replace(growth={None: target(0.25, title="25% a year")})
        rows = cupel_blend.rank([company("A", books=books(), guided=guided, research=60 * CRORE)], TODAY)
        self.assertIsNone(rows[0]["peg_before_research"])


class WorkflowTests(unittest.TestCase):
    def test_it_ranks_the_scores_just_published(self):
        """In Market breadth (20:00 IST) it read the evening before's: the screener starts at 20:37."""
        workflows = Path(__file__).resolve().parents[1] / ".github" / "workflows"
        screener = (workflows / "daily-stock-screener.yml").read_text()
        self.assertGreater(screener.index("-m workers.cupel_blend"), screener.index("-m workers.dashboard_publisher"))
        self.assertNotIn("workers.cupel_blend", (workflows / "market-breadth.yml").read_text())


class WorkerTests(unittest.TestCase):
    def test_the_quarter_and_year_every_company_has_filed(self):
        self.assertEqual(worker.results_due(date(2026, 12, 23)), (QUARTER, 26))
        self.assertEqual(worker.results_due(date(2026, 11, 10)), (date(2026, 6, 30), 26))
        self.assertEqual(worker.results_due(date(2027, 2, 14)), (date(2026, 12, 31), 26))
        # The new year is asked for only once the vendor has had time to carry it.
        self.assertEqual(worker.results_due(date(2027, 5, 30)), (date(2027, 3, 31), 26))
        self.assertEqual(worker.results_due(date(2027, 7, 29)), (date(2027, 3, 31), 27))

    def test_a_missing_input_stops_the_ranking(self):
        """An empty read marks every company "unknown" on it: a wrong ranking that looks like a right one."""
        rated = {"symbol": "A", "unrated_reason": None, "final_score": 50}
        repo = mock.Mock()
        repo.latest_snapshot_fields.return_value = ("2026-12-23", [rated])
        repo.industry_directory.return_value = {"industries": []}
        for read in (repo.valuation_bases, repo.result_lines, repo.bank_quality, repo.commitment_timelines,
                     repo.calls_since, repo.scored_calls):
            read.return_value = []
        repo.annual_statements.return_value = {}
        repo.nse_sectors_object.return_value = {"rows": [{"symbol": "A"}]}
        with self.assertRaisesRegex(RuntimeError, "valuation bases, annual statements, quarterly sales, promises ledgers"):
            worker.gather(repo, lambda symbol, day: None, TODAY)

    def test_a_flat_forecast_beside_rising_sales_is_named(self):
        rows = [{"symbol": symbol, "growth": 0.0, "peg": 99.0} for symbol in "ABC"]
        guided = none_given()._replace(growth={27: target(0.0)})
        held = [Company("A", {}, so_far=0.42), Company("B", {}, so_far=0.05), Company("C", {}, so_far=0.42, guided=guided)]
        self.assertEqual(worker.doubtful(rows, held), ["A"])

    def test_sales_so_far_use_the_quarters_filed_this_year(self):
        held = books()
        quarters = {True: {"2026-06-30": 30, "2026-09-30": 30, "2025-06-30": 20, "2025-09-30": 30}}
        self.assertAlmostEqual(worker.sales_so_far(quarters, held, QUARTER), 0.2)
        self.assertAlmostEqual(worker.sales_so_far(quarters, held, date(2026, 6, 30)), 0.5)
        self.assertIsNone(worker.sales_so_far(quarters, held, date(2026, 3, 31)))

    def test_a_planned_figure_the_quarters_rule_out_is_dropped(self):
        """Puravankara's bookings of Rs 11,200 crore were read as its sales: five times the first half's pace."""
        def left(value, *, last_year=(20, 20, 30, 30)):
            ends = ("2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31")
            quarters = {True: {"2026-06-30": 25 * CRORE, "2026-09-30": 25 * CRORE, **{
                end: sale * CRORE for end, sale in zip(ends, last_year)}}}
            planned = none_given()._replace(sales={27: target(value * CRORE), 28: target(900 * CRORE)})
            return list(worker.within_reach(planned, books(), quarters, QUARTER).sales)

        self.assertEqual(left(150), [27, 28])
        self.assertEqual(left(300), [28])
        self.assertEqual(left(40), [28], "less than it has sold already")
        self.assertEqual(left(250, last_year=(10, 10, 40, 40)), [27, 28], "it sells late every year")
        growth = none_given()._replace(growth={27: target(4.0)})
        self.assertFalse(worker.within_reach(growth, books(), {True: {"2026-06-30": 25 * CRORE, "2026-09-30": 25 * CRORE}}, QUARTER).growth)

    def test_a_new_listing_takes_last_year_less_the_quarters_it_filed(self):
        quarters = {False: {"2026-06-30": 25 * CRORE, "2026-09-30": 35 * CRORE,
                            "2025-12-31": 25 * CRORE, "2026-03-31": 25 * CRORE}}
        self.assertAlmostEqual(worker.sales_so_far(quarters, books(), QUARTER), 0.2)

    def test_an_investor_meeting_does_not_replace_the_results_call(self):
        """Coforge fell from 12th to outside the top 50 on an investor meeting (10 Dec 2026)."""
        asked = {}
        repo = DashboardRepository("https://example.test", "key", market="NSE")
        repo._keyed = lambda table, params: asked.update({table: params}) or []
        repo.scored_calls("2026-06-26")
        self.assertEqual(asked["concall_feed"]["kind"], "eq.earnings")

        def call(day, growth):
            said = {"growth_pct": growth, "scope": "company", "growth_metric": "revenue", "period": "FY27"}
            return {"symbol": "A", "call_date": day, "transcript_outlooks": [{"created_at": day, "extraction": {"guidance": said}}]}

        found = worker.outlooks_said([call("2026-10-23", 20), call("2026-12-10", None)])
        self.assertEqual((found["A"][0], found["A"][1]["growth_pct"]), ("2026-10-23", 20))

    def test_a_call_is_read_once_and_an_unreadable_one_is_asked_again(self):
        said = entry("Revenue growth of 80% in FY27", 80, quote="Yes, that is what we expect this year.")
        printed = worker.Printed({})
        self.assertFalse(printed(said))
        printed.settle(lambda symbol, day: None)
        self.assertEqual(printed.answers, {})
        self.assertFalse(printed(said))
        printed.settle(lambda symbol, day: "So 80% growth? Yes, that is what we expect this year.")
        self.assertTrue(printed(said))
        again = worker.Printed(printed.answers)
        self.assertTrue(again(said))
        self.assertEqual(again.wanted, {})


if __name__ == "__main__":
    unittest.main()
