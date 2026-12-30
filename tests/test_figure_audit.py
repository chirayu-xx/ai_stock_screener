"""The audit of every company's figures: what backs or doubts one, the order of the second look, and the week's score."""

import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock

from screener import figure_checks
from sentiment import figure_placement
from workers import figure_audit as worker
from workers.company_facts import worst_first

GROUP = "Steel"


def driver(key, unit, **more):
    return {"key": key, "label": key, "unit": unit, "means": "", "names": [key], **more}


DRIVERS = [driver("volume", "tonnes", means="Tonnes sold in the period", better="up"), driver("beds", "beds", level=True, better="up"),
           driver("ebitda_margin", "%", better="up"), driver("pipeline", "beds", level=True, better="up", means="Beds being built")]


def point(period, value, figure=None, source=0, **more):
    return {"period": period, "low": value, "high": value, "figure": figure or f"{value:,}", "source": source, "quote": f"{period} {value}", **more}


def body(**lines):
    """A company's file: ``volume=[points]`` for the company, ``volume__Pune=[points]`` for a part, ``plans=[...]``."""
    drivers: dict = {}
    for name, points in lines.items():
        if name != "plans":
            key, _, scope = name.partition("__")
            drivers.setdefault(key, []).append({"scope": scope, "basis": None, "points": points})
    by_key = {d["key"]: d for d in DRIVERS}
    return {"group": GROUP, "drivers": [{**{k: by_key[key][k] for k in ("key", "label", "unit", "better")}, "parts": parts} for key, parts in drivers.items()],
            "planned": [{"driver": key, "label": key, "unit": by_key[key]["unit"], "scope": "", **plan} for key, plan in lines.get("plans", [])],
            "sources": [{"kind": "transcript", "id": "call", "filed_on": "2026-11-05"}, {"kind": "presentation", "id": "deck", "filed_on": "2026-11-04"}]}


def fact(period, value, unit, scope="company", **more):
    return {"scope": scope, "period": period, "value_low": value, "value_high": value, "base_unit": unit, "figure": f"{value:,}", "quote": f"{period} {value}", **more}


class Checks(unittest.TestCase):
    def setUp(self):
        for module in (figure_checks, worker):
            patch = mock.patch.object(module, "drivers_of", return_value=DRIVERS)
            patch.start()
            self.addCleanup(patch.stop)

    def seen(self, file, readings=(), filings=()):
        """(driver, part, period) -> the figure as checked."""
        return {(one["driver"], one["scope"], one["period"], one["planned"]): one for one in figure_checks.checked("ABC", file, list(readings), filings)}

    def doubts(self, file, **more):
        return {(key[0], key[2]): one["doubts"] for key, one in self.seen(file, **more).items() if one["doubts"]}


class BackingTests(Checks):
    def test_a_second_document_backs_a_figure_the_same_one_twice_does_not(self):
        file = body(beds=[point("Q2 FY27", 500)])
        call = {"source_id": "call", "facts": [fact("Q2 FY27", 500, "beds"), fact("Q2 FY27", 500, "beds")]}
        key = ("beds", "", "Q2 FY27", False)
        self.assertEqual(self.seen(file, [call])[key]["backed"], [])
        for facts, backed in (([fact("Q2 FY27", 500, "beds")], ["another document"]), ([fact("Q2 FY27", 620, "beds")], []),
                              ([fact("Q2 FY27", 500, "beds", scope="Pune")], []), ([fact("Q1 FY27", 500, "beds")], [])):
            with self.subTest(facts=facts):
                self.assertEqual(self.seen(file, [call, {"source_id": "deck", "facts": facts}])[key]["backed"], backed)

    def test_quarters_that_add_up_to_their_half_back_it_and_each_other(self):
        seen = self.seen(body(volume=[point("Q1 FY27", 100), point("Q2 FY27", 110), point("H1 FY27", 210)]))
        self.assertTrue(all(one["backed"] == ["adds up"] for one in seen.values()))
        year = self.seen(body(volume=[*(point(f"Q{n} FY26", 50 + n) for n in (1, 2, 3, 4)), point("FY26", 210)]))
        self.assertTrue(all(one["backed"] == ["adds up"] for one in year.values()))

    def test_a_level_is_not_added_up(self):
        seen = self.seen(body(beds=[point("Q1 FY27", 100), point("Q2 FY27", 110), point("H1 FY27", 110)]))
        self.assertFalse(any(one["backed"] or one["doubts"] for one in seen.values()))

    def test_the_companys_margin_is_backed_by_its_filing(self):
        filing = {"period_end": "2026-09-30", "lines": {"revenue": 1000, "operating_profit": 220, "other_income": 20}}
        seen = self.seen(body(ebitda_margin=[point("Q2 FY27", 21.0), point("Q1 FY27", 21.0)], ebitda_margin__Pune=[point("Q2 FY27", 21.0)]), filings=[filing])
        self.assertEqual([key for key, one in seen.items() if one["backed"]], [("ebitda_margin", "", "Q2 FY27", False)])


class DoubtTests(Checks):
    def test_quarters_far_from_their_half_doubt_all_three(self):
        self.assertEqual(self.doubts(body(volume=[point("Q1 FY27", 27_330), point("Q2 FY27", 29_919), point("H1 FY27", 44_000)])),
                         {("volume", period): ["does not add up"] for period in ("Q1 FY27", "Q2 FY27", "H1 FY27")})
        self.assertEqual(self.doubts(body(volume=[point("Q1 FY27", 100), point("Q2 FY27", 110), point("H1 FY27", 202)])), {}, "each rounded its own way")

    def test_a_figure_that_lost_its_thousand(self):
        plans = [("beds", {**point("FY31", 132)}), ("beds", {**point("FY30", 140_000)})]
        self.assertEqual(self.doubts(body(beds=[point("FY25", 59_000), point("FY26", 64_500)], plans=plans))["beds", "FY31"], ["another size", "a plan far below today"])
        # A small part of a large company is small, and one printed with its scale lost none.
        self.assertEqual(self.doubts(body(beds=[point("FY26", 64_500)], beds__Pune=[point("FY26", 900)])), {})
        self.assertEqual(self.doubts(body(beds=[point("FY25", 59_000), point("FY26", 64_500)], beds__Pune=[point("FY26", 60, "0.06k")])), {})

    def test_what_is_to_be_added_read_as_what_there_will_be(self):
        now = [point("Q2 FY27", 720)]
        self.assertEqual(self.doubts(body(beds=now, plans=[("beds", point("H2 FY27", 320))])), {("beds", "H2 FY27"): ["a plan far below today"]})
        self.assertEqual(self.doubts(body(beds=now, plans=[("beds", point("FY28", 700)), ("pipeline", point("FY28", 320))])), {}, "a pipeline is what is added")

    def test_a_leap_from_one_quarter_to_the_next(self):
        self.assertEqual(self.doubts(body(beds=[point("Q1 FY27", 2_000), point("Q2 FY27", 9_000)])), {("beds", "Q2 FY27"): ["leaps"]})
        self.assertEqual(self.doubts(body(beds=[point("Q2 FY22", 2_000), point("Q2 FY27", 9_000)])), {}, "five years is no leap")
        self.assertEqual(self.doubts(body(volume=[point("Q2 FY27", 2_000), point("FY27", 9_000)])), {}, "a year is not beside a quarter")

    def test_one_plan_with_its_date_and_without_is_told_twice(self):
        self.assertEqual(self.doubts(body(plans=[("beds", point("FY30", 900)), ("beds", point(None, 900))])), {("beds", None): ["told twice"]})
        self.assertEqual(self.doubts(body(plans=[("beds", point("FY28", 900)), ("beds", point("FY30", 900))])), {}, "two dates may be two plans")

    def test_a_doubt_stands_though_two_documents_say_it(self):
        self.assertEqual(figure_checks.state({"doubts": ["leaps"], "backed": ["another document"]}), "doubted")


class OrderTests(Checks):
    def test_the_whole_companys_latest_doubt_is_worst(self):
        def harm(scope="", period="Q2 FY27", doubts=("leaps",), backed=()):
            return figure_checks.harm({"scope": scope, "period": period, "planned": False, "doubts": list(doubts), "backed": list(backed)}, (27, 20))

        self.assertGreater(harm(), harm(scope="Pune"))
        self.assertGreater(harm(), harm(period="Q2 FY24"))
        self.assertGreater(harm(doubts=["another size"]), harm())
        self.assertGreater(harm(doubts=()), 0)
        self.assertEqual(harm(doubts=(), backed=["adds up"]), 0)

    def test_the_second_look_takes_the_worst_company_first(self):
        audit = {"A": {"harm": 1.0}, "B": {"harm": 9.0}}
        self.assertEqual(worst_first({"C", "A", "B"}, audit), ["B", "A", "C"])
        self.assertEqual(worst_first({"C", "A"}, {}), ["A", "C"])

    def test_a_companys_row_counts_every_figure_once(self):
        file = body(volume=[point("Q1 FY27", 100), point("Q2 FY27", 110), point("H1 FY27", 210)], beds=[point("Q1 FY27", 2_000), point("Q2 FY27", 9_000)])
        row = figure_checks.summary("ABC", figure_checks.checked("ABC", file, []))
        self.assertEqual({k: row[k] for k in ("figures", "backed", "alone", "doubted")}, {"figures": 5, "backed": 3, "alone": 1, "doubted": 1})
        self.assertEqual(row["doubts"], [{"driver": "beds", "scope": "", "period": "Q2 FY27", "figure": "9,000", "planned": False, "why": ["leaps"]}])


class ScoreTests(Checks):
    NOW = datetime(2026, 12, 30, 6, tzinfo=UTC)

    def test_every_figure_is_as_likely_to_be_drawn_as_another(self):
        rows = {"BIG": {"figures": 900}, "SMALL": {"figures": 100}}
        chosen = worker.drawn(rows, 200, "2026-12-30")
        self.assertEqual(sum(map(len, chosen.values())), 200)
        self.assertAlmostEqual(len(chosen["BIG"]) / 200, 0.9, delta=0.08)
        self.assertEqual(chosen, worker.drawn(rows, 200, "2026-12-30"))
        self.assertNotEqual(chosen, worker.drawn(rows, 200, "2027-01-06"))
        self.assertEqual(sum(map(len, worker.drawn({"SMALL": {"figures": 3}}, 200, "x").values())), 3)

    def look(self, *decisions):
        """One figure looked at, each model's answer leading to the next of ``decisions``."""
        file, readings = body(beds=[point("Q2 FY27", 500)]), [{"source": "transcript", "source_id": "call", "filed_on": "2026-11-05", "facts": [
            fact("Q2 FY27", 500, "beds", placed={"does": "held"})]}]
        [one] = figure_checks.checked("ABC", file, readings)
        asked = mock.Mock(facts=[], symbol="ABC")
        left = iter(decisions)

        def settle(copy, *_):
            self.assertTrue("placed" not in copy or copy["placed"]["does"] == "asked", "what an earlier look decided is not leaned on")
            copy["placed"] = next(left)

        placers = mock.Mock()
        placers.answer.side_effect = [("m", {0: {}}) for _ in decisions] + [None]
        with mock.patch.multiple(figure_placement, memory=mock.DEFAULT, about=mock.Mock(return_value=[asked]), heard=mock.DEFAULT, settle=settle):
            said = worker.looked_at(one, "ABC", file, readings, [], lambda reading: "text", placers)
        self.assertEqual(readings[0]["facts"][0]["placed"], {"does": "held"}, "nothing stored is changed")
        self.assertTrue(all(call.args[2] is False for call in placers.answer.call_args_list), "never paid for")
        return said

    def test_a_figure_is_wrong_only_when_two_models_say_so(self):
        asked = {"does": "asked"}
        self.assertEqual(self.look({"does": "kept"}), ("right", []))
        self.assertEqual(self.look(asked, {"does": "held", "why": ["added"]}), ("wrong", ["added"]))
        self.assertEqual(self.look(asked, {"does": "moved"}), ("wrong", ["on another line's place"]))
        self.assertEqual(self.look(asked, {"does": "kept"}), ("right", []))
        self.assertEqual(self.look(asked), ("undecided", []), "the second model was busy")

    def test_the_share_says_how_far_off_it_can_be(self):
        found = worker.share(94, 100)
        self.assertEqual((found["share"], found["low"], found["high"]), (94.0, 87.5, 97.2))
        self.assertLess(worker.share(376, 400)["high"] - worker.share(376, 400)["low"], found["high"] - found["low"])
        self.assertEqual(worker.share(0, 0), {"share": None, "low": None, "high": None})
        weeks = [{"right": 90, "wrong": 10}] * 6
        self.assertEqual(worker.together(weeks), worker.share(360, 400))

    def test_a_week_is_counted_by_verdict_and_by_what_code_had_said(self):
        rows = {"ABC": {"figures": 2}, "GONE": {"figures": 1}}
        file = body(beds=[point("Q1 FY27", 2_000), point("Q2 FY27", 9_000)])
        repository = mock.Mock(quarterly_filings=mock.Mock(return_value={}), commitment_ledgers=mock.Mock(return_value={}))
        verdicts = {"Q1 FY27": ("right", []), "Q2 FY27": ("wrong", ["added"])}
        with (mock.patch.object(worker, "company", side_effect=lambda _, symbol, *rest: (file, []) if symbol == "ABC" else None),
              mock.patch.object(worker, "looked_at", side_effect=lambda one, *rest: verdicts[one["period"]])):
            week = worker.score(repository, rows, {}, mock.Mock(asked=0), None, size=3, day="2026-12-30")
            self.assertEqual((week["right"], week["wrong"], week["share"], week["kinds"]), (1, 1, 50.0, {"added": 1}))
            self.assertEqual((week["by_state"]["alone"], week["by_state"]["doubted"]), ([1, 0], [0, 1]))
            none = worker.score(repository, rows, {}, mock.Mock(asked=0), None, size=3, day="2026-12-30", free_left=worker.RESERVE)
        self.assertEqual((none["right"], none["share"]), (0, None), "the calls' and decks' requests are left alone")

    def test_a_day_and_a_week_must_have_passed(self):
        def written(**ago):
            return {"written_at": (self.NOW - timedelta(**ago)).isoformat()}

        self.assertTrue(worker.due(None, worker.AUDIT_EVERY, self.NOW))
        self.assertFalse(worker.due(written(hours=5), worker.AUDIT_EVERY, self.NOW))
        self.assertTrue(worker.due(written(hours=23, minutes=5), worker.AUDIT_EVERY, self.NOW))
        self.assertFalse(worker.due(written(days=6), worker.SCORE_EVERY, self.NOW))

    def test_one_companys_failure_costs_the_others_nothing(self):
        repository = mock.Mock(quarterly_filings=mock.Mock(return_value={}))
        found = mock.patch.object(worker, "company", side_effect=lambda _, symbol, *rest: (body(beds=[point("Q2 FY27", 5)]), []) if symbol == "ABC" else 1 / 0)
        with found, self.assertLogs(worker.logger, "ERROR"):
            rows = worker.audit(repository, {"ABC", "BAD"}, {})
        self.assertEqual(list(rows), ["ABC"])
        text = worker.report(worker.totals(rows.values()), [])
        self.assertIn("**1 figures of 1 companies**", text)
        self.assertNotIn("Right:", text, "no score yet is not a score of nought")


if __name__ == "__main__":
    unittest.main()
