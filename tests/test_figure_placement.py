"""Placing figures on a company's own lines: what the model is told, what code does with its answer, and what is shown.

No model is asked here. How often the placing is right was measured by hand: docs/figure_accuracy_design.md.
"""

import json
import unittest
from datetime import UTC, datetime
from unittest import mock

from screener.business_figures import drivers_of, fold
from sentiment import figure_placement as placing
from sentiment.company_facts import verified_facts
from sentiment.llm_provider import Provider
from sentiment.outlook import ExtractionError
from tests.test_commitments_worker import Busy
from tests.test_company_figure_rules import charted, fact, reading
from workers import company_facts as worker

INDUSTRY, GROUP = "Industrial Minerals", "mining"
DRIVERS = drivers_of(GROUP)
BY_KEY = {driver["key"]: driver for driver in DRIVERS}
CALL = ("Analyst: Any sense on the volumes of pellets? Management: This year, our volume should touch about 8 million tons. "
        "And next year, it should be around 9.5 million tons. Analyst: Thank you.")


def tonnes(value, scope, period, **more):
    return fact("production", value, "tonnes", scope, period, **more)


def plan(value=9.5e6, scope="iron ore", period="FY28", quote="And next year, it should be around 9.5 million tons.", **more):
    return tonnes(value, scope, period, kind="guidance", quote=quote, **{"figure": "9.5 million tons", "page": None, **more})


def books():
    """A deck that knows both products."""
    return reading(tonnes(2.2e7, "iron ore", "FY26"), tonnes(3e6, "Pellets", "FY26"), tonnes(2.6e7, "iron ore", "FY27", kind="guidance"))


def call(*facts, filed_on="2026-11-09"):
    return reading(*facts, source="transcript", source_id="call", filed_on=filed_on)


def asked_of(said, *others, text=CALL, symbol="ORE", promises=()):
    """The one question about a document's figures."""
    readings = [said, *others]
    (question,) = placing.questions(said, text, fold(symbol, INDUSTRY, readings), symbol, DRIVERS, promises)
    return question


def answer(question, name=None, driver="production", **said):
    """A model's answer: the line by its name, everything else as the figure was read."""
    number = next((n for n, line in enumerate(question.lines, 1) if (line.driver["key"], line.name) == (driver, name)), None)
    return {"line": f"L{number}" if number else "none", "sentence": 1, "is": "total", "spans": "year", "period": "not said",
            "state": "aim", "low": 0, "high": 0, **said}


def settle(question, *answers):
    for n, said in enumerate(answers):
        placing.settle(question.facts[0], said, question, f"model {n}", DRIVERS)
    return question.facts[0]["placed"]


def plans(*readings, symbol="ORE"):
    return {(p["driver"], p["scope"], p["period"], p["low"]) for p in fold(symbol, INDUSTRY, list(readings))["planned"]}


class MemoryTests(unittest.TestCase):
    def test_the_model_is_shown_every_product_with_what_is_known_of_it(self):
        text = asked_of(call(plan()), books()).messages()[1]["content"]
        self.assertRegex(text, r"L\d+\. Production \| iron ore \| tonnes \| FY26: 22 million; FY27 plan: 26 million")
        self.assertRegex(text, r"L\d+\. Production \| Pellets \| tonnes \| FY26: 3 million")

    def test_a_figure_never_vouches_for_itself(self):
        """Its own line stands in the list, without what it says and without a word that it was read there."""
        text = asked_of(call(plan(scope="Dolomite")), books()).messages()[1]["content"]
        self.assertRegex(text, r"Production \| Dolomite \| tonnes \| no figures yet")
        self.assertNotIn("9.5 million;", text.split("Document:")[0])

    def test_open_promises_stand_beside_the_lines(self):
        promise = {"title": "FY28 pellet production of 9.5 million tons", "due": "FY28", "status": "new"}
        self.assertIn("- FY28 pellet production of 9.5 million tons (due FY28, new)",
                      asked_of(call(plan()), books(), promises=[promise]).messages()[1]["content"])

    def test_the_asked_measures_come_first_where_lines_are_many(self):
        crowd = reading(*(fact("EBITDA margin", 10 + n / 10, "%", f"Unit {n}", "FY26") for n in range(60)))
        lines = asked_of(call(plan()), books(), crowd).lines
        self.assertEqual(len(lines), placing.MOST_LINES)
        self.assertLessEqual({"iron ore", "Pellets"}, {line.name for line in lines})

    def test_rupees_are_told_in_crore_and_tonnes_in_millions(self):
        self.assertEqual(placing._said(5e10, 6e10, "INR"), "5,000 crore to 6,000 crore")
        self.assertEqual(placing._said(4.84e5, 4.84e5, "tonnes"), "484,000")


class QuestionTests(unittest.TestCase):
    def test_every_plan_and_a_calls_actuals_are_asked_and_a_decks_actuals_are_not(self):
        deck, said = reading(tonnes(3e6, "Pellets", "FY26"), plan(page=3)), call(plan(), tonnes(4e6, "iron ore", "Q2 FY27"))
        self.assertEqual(len(placing.placeable(deck, "ORE", DRIVERS)), 1)
        self.assertEqual(len(placing.placeable(said, "ORE", DRIVERS)), 2)

    def test_what_is_held_or_on_no_chart_is_not_asked(self):
        said = call(plan(held="no scope"), fact("dust collected", 5.0, "bags", "company"))
        self.assertEqual(placing.placeable(said, "ORE", DRIVERS), [])

    def test_the_question_before_the_answer_is_read_with_it(self):
        self.assertIn("volumes of pellets?", " ".join(asked_of(call(plan()), books()).text))

    def test_figures_far_apart_in_a_call_are_asked_apart_with_their_own_passages(self):
        early, late = "Pellets will reach 8 million tons in FY27.", "Iron ore stays at 26 million tons in FY27."
        text = f"{early} {'We thank everyone here. ' * 900}{late}"
        said = call(plan(8e6, "Pellets", "FY27", early, figure="8 million tons"), plan(2.6e7, "iron ore", "FY27", late, figure="26 million tons"))
        one, two = placing.questions(said, text, None, "ORE", DRIVERS)
        self.assertNotIn(late, " ".join(one.text))
        self.assertIn(late, " ".join(two.text))
        self.assertLess(len(" ".join(two.text)), placing.BEFORE + placing.AFTER + 100)

    def test_a_decks_figures_are_asked_by_slide(self):
        deck = reading(plan(page=1, quote="Pellets 9.5"), plan(2.6e7, page=2, quote="Iron ore 26", figure="26"))
        one, two = placing.questions(deck, "Pellets    9.5\fIron ore    26", None, "ORE", DRIVERS)
        self.assertEqual((one.text, two.text), (["Pellets    9.5"], ["Iron ore    26"]))

    def test_a_settled_figure_is_asked_again_only_when_the_question_changes(self):
        said = call(plan())
        question = asked_of(said, books())
        settle(question, answer(question, "iron ore"))
        self.assertEqual(placing.questions(said, CALL, None, "ORE", DRIVERS), [])
        with mock.patch.object(placing, "VERSION", "another"):
            self.assertEqual(len(placing.questions(said, CALL, None, "ORE", DRIVERS)), 1)

    def test_a_reply_that_leaves_figures_out_is_no_answer(self):
        question = asked_of(call(plan()), books())
        with (mock.patch.object(placing, "_post", return_value=({"figures": []}, {"cost": 0.001})),
              self.assertRaises(ExtractionError) as failed):
            placing.request_placements(None, Provider("openrouter", "url", "key", "m"), question)
        self.assertEqual(failed.exception.cost_usd, 0.001)

    def test_a_line_that_is_not_on_the_list_is_none(self):
        question = asked_of(call(plan()), books())
        for said in ("L99", "L0", "Pellets", "none", None, ""):
            self.assertIsNone(question.line(said), said)
        self.assertEqual(question.line("1"), question.line("L1"))


class ObjectionTests(unittest.TestCase):
    def against(self, read, driver="production", **said):
        return placing.objections(read, {"is": "total", "spans": "year", "period": "not said", "state": "aim", **said}, BY_KEY[driver])

    def test_what_the_passage_says_of_the_figure_itself(self):
        for said, against in (({"is": "added"}, ["added"]), ({"state": "replaced"}, ["replaced"]), ({"state": "over"}, ["over"]),
                              ({"state": "supposed"}, ["supposed"]), ({"state": "reached"}, ["reached"]), ({}, [])):
            with self.subTest(said):
                self.assertEqual(self.against(plan(), **said), against)

    def test_last_years_figure_is_over_and_right(self):
        """Six of the eight good figures the first hand check lost were the year before's, said beside this year's (30 Dec 2026)."""
        for state in ("over", "reached", "replaced"):
            self.assertEqual(self.against(tonnes(3e7, "iron ore", "H1 FY26"), state=state, spans="half year"), [], state)

    def test_an_exit_rate_is_not_what_the_year_adds_up_to(self):
        self.assertEqual(self.against(plan(period="FY27"), **{"is": "pace"}), ["a pace"])
        margin = fact(value=30.0, period="FY27", kind="guidance")
        self.assertEqual(self.against(margin, "ebitda_margin", low=30, **{"is": "pace"}), [])

    def test_a_months_or_a_quarters_sum_is_no_longer_periods(self):
        self.assertEqual(self.against(plan(period="H2 FY27"), spans="quarter"), ["a quarter's"])
        self.assertEqual(self.against(plan(period="Q3 FY27"), spans="month"), ["a month's"])
        self.assertEqual(self.against(plan(period="Q3 FY27"), spans="quarter"), [])

    def test_a_margin_has_no_length(self):
        margin = fact(value=30.0, period="H2 FY27", kind="guidance")
        self.assertEqual(self.against(margin, "ebitda_margin", spans="quarter", low=30), [])

    def test_two_periods_that_end_together_are_one_for_a_level_and_two_for_a_sum(self):
        margin = fact(value=30.0, period="FY27", kind="guidance")
        self.assertEqual(self.against(margin, "ebitda_margin", period="Q4 FY27", low=30), [])
        self.assertEqual(self.against(margin, "ebitda_margin", period="Q3 FY27", low=30), ["of Q3 FY27"])
        self.assertEqual(self.against(plan(period="FY27"), period="Q4 FY27"), ["of Q4 FY27"])

    def test_a_share_read_as_another_size(self):
        forties = fact(value=40.0, figure="high 40s", kind="guidance", period=None)
        self.assertEqual(self.against(forties, "ebitda_margin", low=47, high=49), ["47%"])
        self.assertEqual(self.against(forties, "ebitda_margin", low=41, high=41), [])

    def test_a_reached_figure_is_what_an_actual_is(self):
        self.assertEqual(self.against(tonnes(4e6, "iron ore", "Q2 FY27"), state="reached", spans="quarter"), [])

    def test_what_a_pipeline_counts_is_added_and_already_signed(self):
        beds = next(d for d in drivers_of("hospitals") if d["label"] == "Planned beds")
        said = {"is": "added", "spans": "point", "period": "not said", "state": "reached"}
        self.assertEqual(placing.objections(fact("planned beds", 500, "beds", kind="guidance", period=None), said, beds), [])


class SettleTests(unittest.TestCase):
    def test_a_figure_its_passage_agrees_with_is_kept_at_once(self):
        question = asked_of(call(plan()), books())
        self.assertEqual(settle(question, answer(question, "iron ore"))["does"], "kept")

    def test_two_models_move_a_figure_to_the_line_both_name(self):
        """Lloyds' 9.5 million tons, FY28: read as iron ore, said of pellets."""
        said = call(plan())
        question = asked_of(said, books())
        self.assertEqual(settle(question, answer(question, "Pellets"))["does"], "asked")
        self.assertEqual(plans(said, books()), {("production", "iron ore", "FY27", 2.6e7)})  # not shown while in doubt
        settle(question, answer(question, "Pellets"))
        self.assertEqual(plans(said, books()), {("production", "iron ore", "FY27", 2.6e7), ("production", "Pellets", "FY28", 9.5e6)})

    def test_one_model_is_enough_where_the_line_has_that_very_figure(self):
        """One plant under two names: the second is a repeat."""
        other = reading(plan(2.26e7, "All India", "FY28", "All India 22.6", figure="22.6"))
        said = call(plan(2.26e7, "Kiln Co", "FY28", "That makes 22.6 next year.", figure="22.6"))
        question = asked_of(said, other, text="That makes 22.6 next year.")
        self.assertEqual(settle(question, answer(question, "All India"))["does"], "moved")
        self.assertEqual(plans(said, other), {("production", "All India", "FY28", 2.26e7)})

    def test_an_objection_only_one_model_has_hides_nothing(self):
        for first, second in (({"state": "replaced"}, {}), ({"is": "added"}, {"line": None})):
            with self.subTest(first):
                question = asked_of(call(plan()), books())
                other = answer(question, "Pellets") if "line" in second else answer(question, "iron ore")
                self.assertEqual(settle(question, answer(question, "iron ore", **first), other)["does"], "kept")

    def test_what_both_object_to_is_held_with_its_reasons(self):
        said = call(plan())
        question = asked_of(said, books())
        placed = settle(question, answer(question, "iron ore", state="replaced"), answer(question, "iron ore", state="over"))
        self.assertEqual((placed["does"], placed["why"]), ("held", ["over", "replaced"]))
        self.assertNotIn(9.5e6, {row[-1] for row in plans(said, books())})
        self.assertEqual(fold("ORE", INDUSTRY, [said, books()])["held"]["not its line"], 1)

    def test_two_models_move_a_figure_to_the_measure_both_name(self):
        said = call(plan())
        question = asked_of(said, books(), reading(fact("dispatch", 4e6, "tonnes", "iron ore", "Q1 FY27")))
        settle(question, *[answer(question, "iron ore", "offtake")] * 2)
        self.assertIn(("offtake", "iron ore", "FY28", 9.5e6), plans(said, books()))

    def test_a_figure_that_fits_no_line_for_either_is_held(self):
        question = asked_of(call(plan()), books())
        self.assertEqual(settle(question, answer(question), answer(question))["does"], "held")

    def test_what_both_say_is_so_already_is_no_plan(self):
        said = call(plan(4e6, "iron ore", "Q2 FY27", figure="9.5 million tons"))
        question = asked_of(said, books())
        placed = settle(question, *[answer(question, "iron ore", state="reached", spans="quarter")] * 2)
        self.assertEqual((placed["does"], placed["kind"]), ("kept", "actual"))
        out = fold("ORE", INDUSTRY, [said, books()])
        self.assertIn(("production", "iron ore", None, "Q2 FY27", 4e6, 4e6), charted(out))
        self.assertEqual({p["period"] for p in out["planned"]}, {"FY27"})

    def test_a_check_of_the_deck_again_keeps_where_a_figure_was_placed(self):
        stored = fact(quote="EBITDA margin 18.0%", figure="18.0%", placed={"does": "kept", "version": "v", "by": ["m"]})
        (checked,) = verified_facts([stored], "EBITDA margin 18.0%", "presentation")
        self.assertEqual(checked["placed"], stored["placed"])


class JoinsItsLineTests(unittest.TestCase):
    """What a moved figure may do to the line it joins: fill a gap, and nothing else (the 20-company trial, 30 Dec 2026)."""

    def moved(self, value, period, **more):
        return fact("gross margin of loans", value, "%", "LAP business", period, page=None, **more,
                    placed={"does": "moved", "driver": "ebitda_margin", "part": "Property Loans", "version": placing.VERSION, "by": ["a", "b"]})

    def series(self, *readings):
        return {(row[1], row[3]): row[4] for row in charted(fold("ORE", INDUSTRY, list(readings)))}

    def test_it_takes_the_accounts_of_the_lines_own_figures(self):
        """Its line was "managed" throughout: a plain figure beside it hid the three quarters before."""
        own = reading(*(fact(value=value, scope="Property Loans", period=period, basis="managed")
                        for value, period in ((20.0, "Q2 FY26"), (21.0, "Q1 FY27"), (22.0, "Q2 FY27"))))
        self.assertEqual(self.series(own, call(self.moved(23.0, "Q3 FY26"))),
                         {("Property Loans", "Q2 FY26"): 20.0, ("Property Loans", "Q3 FY26"): 23.0,
                          ("Property Loans", "Q1 FY27"): 21.0, ("Property Loans", "Q2 FY27"): 22.0})

    def test_it_never_replaces_the_lines_own_figure(self):
        """"3.4 lakh crores" on the call stood in for the deck's Rs 3,41,415 crore."""
        own = reading(fact(value=22.43, scope="Property Loans"))
        self.assertEqual(self.series(own, call(self.moved(22.0, "Q2 FY27"))), {("Property Loans", "Q2 FY27"): 22.43})

    def test_a_company_called_limited_is_the_company(self):
        own = reading(fact(value=70.1, scope="Adani Power Limited"), fact(value=62.8, period="Q2 FY26"))
        out = fold("ADANIPOWER", INDUSTRY, [own])
        self.assertEqual({row[1] for row in charted(out)}, {""})


class LatestWordTests(unittest.TestCase):
    """Lloyds' deck aimed at 8,000-10,000 tonnes of copper; six days on its call said 5,850 (Q2 FY27)."""

    def copper(self, **placed):
        deck = reading(plan(9_000, "Copper", "FY27", "Copper 9,000", figure="9,000"))
        return deck, call(plan(5_850, "Copper", "FY27", "5,850 is the target", figure="5,850", **placed))

    def test_a_placed_later_word_ends_the_older_target(self):
        self.assertEqual({row[-1] for row in plans(*self.copper(placed={"does": "kept"}))}, {5_850})

    def test_unplaced_the_two_contradict_and_neither_is_shown(self):
        self.assertIsNone(fold("ORE", INDUSTRY, list(self.copper())))

    def test_nothing_of_the_placing_reaches_the_published_file(self):
        self.assertNotIn("placed", json.dumps(fold("ORE", INDUSTRY, list(self.copper(placed={"does": "kept"})))))


class StandaloneTests(unittest.TestCase):
    """The parent's iron ore is the group's; its margin is not."""

    def shown(self, *facts):
        return {(row[0], row[3]) for row in charted(fold("ORE", INDUSTRY, [reading(*facts)]))}

    def test_tonnes_said_of_the_standalone_company_fill_the_periods_missing(self):
        self.assertEqual(self.shown(tonnes(2.2e7, "iron ore", "FY26"), tonnes(4e6, "iron ore", "Q2 FY27", basis="standalone")),
                         {("production", "FY26"), ("production", "Q2 FY27")})

    def test_not_where_the_two_differ_on_a_period_both_have(self):
        self.assertEqual(self.shown(tonnes(2.2e7, "steel", "FY26"), tonnes(1.5e7, "steel", "FY26", basis="standalone"),
                                    tonnes(4e6, "steel", "Q2 FY27", basis="standalone")), {("production", "FY26")})

    def test_not_for_the_whole_company_unless_one_period_agrees(self):
        whole, own = tonnes(2.2e7, "company", "FY26"), tonnes(4e6, "company", "Q2 FY27", basis="standalone")
        self.assertEqual(self.shown(whole, own), {("production", "FY26")})
        self.assertEqual(self.shown(whole, own, tonnes(2.2e7, "company", "FY26", basis="standalone")),
                         {("production", "FY26"), ("production", "Q2 FY27")})

    def test_never_a_margin(self):
        self.assertEqual(self.shown(fact(value=30.0, period="FY26"), fact(value=37.0, basis="standalone")), {("ebitda_margin", "FY26")})


FREE = [Provider("openrouter", "url", "key", name) for name in ("one:free", "two:free")]
PAID = Provider("openrouter", "url", "key", "paid")


class Repository:
    def __init__(self, *readings):
        self.readings = [dict(one, read_at="2026-11-10T00:00:00+00:00") for one in readings]
        self.stored = []

    def fact_readings(self, symbol):
        return self.readings

    def quarterly_filings(self, symbols):
        return {}

    def commitment_ledgers(self, symbols):
        return {}

    def store_settled_facts(self, symbol, reading):
        self.stored.append((symbol, reading["source_id"]))


class PlaceTests(unittest.TestCase):
    def setUp(self):
        self.asked = []

    def placers(self, says, max_cost=0.0, cost=0.0):
        """``says``: a model's name -> the line it names, or the error it raises."""
        def request(session, provider, question):
            self.asked.append(provider.model)
            if isinstance(says[provider.model], Exception):
                raise says[provider.model]
            return {n: answer(question, says[provider.model]) for n in range(len(question.facts))}, {"cost": cost}
        return worker.Placers(None, FREE, PAID, max_cost, request=request)

    @staticmethod
    def text(symbol, reading):
        return CALL if reading["source"] == "transcript" else "Title\fContents\firon ore    26"

    def place(self, placers, *readings, text=text, **options):
        self.repo = Repository(*readings)
        return worker.place(self.repo, placers, {"ORE"}, {"ORE": INDUSTRY}, text, workers=1, **options)

    def test_only_a_surprise_is_asked_of_a_second_model(self):
        self.assertEqual(self.place(self.placers({"one:free": "iron ore", "two:free": "iron ore"}), call(plan()), books())["kept"], 2)
        self.assertEqual(self.asked.count("two:free"), 0)

    def test_the_second_opinion_is_another_models(self):
        said = call(plan())
        self.place(self.placers({"one:free": "Pellets", "two:free": "Pellets"}), said, books())
        placed = said["facts"][0]["placed"]
        self.assertEqual((placed["does"], placed["by"]), ("moved", ["one:free", "two:free"]))

    def test_figures_two_models_were_surprised_by_are_asked_apart(self):
        """Asked together, both models had been heard, and four good figures waited for ever (30 Dec 2026)."""
        doubt = {"version": placing.VERSION, "does": "asked", "said": {"against": ["added"], "elsewhere": False, "to": {}}}
        said = call(plan(placed={**doubt, "by": ["one:free"]}),
                    plan(8e6, period="FY27", figure="8 million tons", quote="This year, our volume should touch about 8 million tons.",
                         placed={**doubt, "by": ["two:free"]}))
        counts = self.place(self.placers({"one:free": "iron ore", "two:free": "iron ore"}), said, books())
        self.assertEqual((counts["kept"], sorted(self.asked)), (3, ["one:free", "one:free", "two:free"]))

    def test_a_busy_pool_passes_the_question_on_and_is_left_alone(self):
        self.place(self.placers({"one:free": Busy(), "two:free": "iron ore"}), call(plan()), books())
        self.assertEqual(self.asked.count("one:free"), 1)
        self.assertEqual(self.repo.readings[0]["facts"][0]["placed"]["by"], ["two:free"])

    def test_with_every_free_model_busy_nothing_is_paid_and_the_figure_waits(self):
        counts = self.place(self.placers({"one:free": Busy(), "two:free": Busy(), "paid": "iron ore"}), call(plan()))
        self.assertNotIn("paid", self.asked)
        self.assertEqual((self.repo.stored, "placed" in self.repo.readings[0]["facts"][0]), ([], False))
        self.assertGreater(counts["left"], 0)

    def test_the_paid_model_is_asked_within_its_budget_hours_after_the_reading(self):
        busy = {"one:free": Busy(), "two:free": Busy(), "paid": "iron ore"}
        self.place(self.placers(busy, max_cost=0.05, cost=0.001), call(plan()))
        self.assertIn("paid", self.asked)
        self.asked.clear()
        placers = self.placers(busy, max_cost=0.05, cost=0.06)
        self.place(placers, call(plan()), books())  # two documents: the first spends it all
        self.assertEqual((self.asked.count("paid"), placers.spent), (1, 0.06))
        self.asked.clear()
        with mock.patch.object(worker, "datetime", mock.Mock(now=lambda zone: datetime(2026, 11, 10, 2, tzinfo=UTC),
                                                              fromisoformat=datetime.fromisoformat)):
            self.place(self.placers(busy, max_cost=0.05), call(plan()))
        self.assertNotIn("paid", self.asked)

    def test_the_free_days_reserve_is_left(self):
        counts = self.place(self.placers({"one:free": "iron ore", "two:free": "iron ore"}), call(plan()), free_left=worker.FREE_RESERVE)
        self.assertEqual((self.asked, counts), ([], {}))

    def test_a_document_that_cannot_be_had_leaves_the_others(self):
        def text(symbol, reading):
            if reading["source"] == "presentation":
                raise ValueError("403")
            return CALL
        counts = self.place(self.placers({"one:free": "iron ore", "two:free": "iron ore"}), call(plan()), books(), text=text)
        self.assertEqual((counts["documents not to be had"], counts["kept"]), (1, 1))

    def test_a_placing_can_be_taken_back(self):
        said = call(plan())
        as_read = json.dumps(said["facts"])
        self.place(self.placers({"one:free": "Pellets", "two:free": "Pellets"}), said, books())
        kept = {}
        self.repo.store_settled_facts = lambda symbol, reading: kept.update({reading["source_id"]: reading["facts"]})
        self.assertEqual(worker.unplace(self.repo, {"ORE"}), 2)
        self.assertEqual(json.dumps(kept["call"]), as_read)

    def test_taking_back_needs_the_companies_named(self):
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            worker.main(["--unplace"])

    def test_none_of_the_placers_is_the_model_that_read_the_figures(self):
        self.assertFalse([model for model in (*worker.PLACERS, worker.PAID_PLACER) if "glm" in model])
        self.assertTrue(all(model.endswith(":free") for model in worker.PLACERS))
