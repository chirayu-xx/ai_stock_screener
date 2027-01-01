"""The Growth plans card's names: what is asked, what of an answer is kept, who is asked, and that it never costs over a dollar."""

import unittest
from unittest import mock

import requests

from sentiment.outlook import ExtractionError
from sentiment.plan_names import Plans, answers, ask_cloudflare, borne_out, kept, names_what_is_built
from workers import plan_names as worker

TITLE = "Tirupati washing machine capacity addition of 0.3 million units and front-loader launch"


def entry(id_, title=TITLE, **more):
    return {"id": id_, "type": "capacity", "status": "on_track", "title": title, "value_high": 0.3, "unit": "million units", "due": "Q3 FY27", "last_call": "2026-11-05", **more}


class NameTests(unittest.TestCase):
    ASKED = Plans((("A", "Appliances", TITLE, "0.3 million units", "Q3 FY27"), ("B", "", "GenAI rollout", "", "")))

    def test_a_name_says_only_what_its_plan_does(self):
        for name in ("Washing machines, Tirupati", "Tirupati washing machine"):
            self.assertTrue(borne_out(name, TITLE), name)
        for name in ("Refrigerators, Tirupati", "Washing machines 5 lakh", "", "Tirupati washing machine capacity addition"):
            self.assertFalse(borne_out(name, TITLE), name)

    def test_a_plan_is_shown_with_its_company_and_what_the_ledger_has(self):
        self.assertEqual(self.ASKED.text().splitlines(), ["Company A (Appliances):", f"1. {TITLE} | 0.3 million units | due Q3 FY27",
                                                          "Company B (industry not known):", "2. GenAI rollout | no size | due not said"])

    def test_a_bad_name_is_dropped_its_judgement_kept(self):
        said = answers({"plans": [{"id": 1, "name": "Dishwashers", "growth": True}, {"id": 2, "name": "GenAI rollout", "growth": False}, {"id": 7}]}, self.ASKED)
        self.assertEqual(said, {0: {"name": None, "growth": True}, 1: {"name": "GenAI rollout", "growth": False}})
        with self.assertRaises(ExtractionError):
            answers({"plans": [{"id": 1, "name": "x", "growth": True}]}, self.ASKED)

    def test_an_ending_the_plan_does_not_say_is_cut_off(self):
        for said, name in (("Washing machine launch, India", "Washing machine launch"), ("Washing machine capacity, Tirupati, India", "Washing machine capacity, Tirupati"),
                           ("Washing machine, Tirupati, India", "Washing machine, Tirupati"), ("Dishwashers, Tirupati", None), ("Washing, India", None)):
            self.assertEqual(kept(said, TITLE), name, said)

    def test_the_companys_own_name_is_taken_off(self):
        asked = Plans((("PVRINOX", "Cinemas", "Open ~100 new screens in FY27", "", ""),))
        for said, name in (("PVRINOX open screens", "Open screens"), ("pvrinox's open screens", "Open screens"), ("PVRINOX screens", None), ("PVRINOX new screens", "New screens")):
            self.assertEqual(answers({"plans": [{"id": 1, "name": said, "growth": True}]}, asked)[0]["name"], name)

    def test_a_project_called_by_the_companys_name_keeps_it(self):
        asked = Plans((("PRESTIGE", "Realty", "Prestige Place Hyderabad mixed-use launch", "", ""),))
        self.assertEqual(answers({"plans": [{"id": 1, "name": "Prestige Place, Hyderabad", "growth": True}]}, asked)[0]["name"], "Prestige Place, Hyderabad")

    def test_cloudflare_is_read_with_words_around_its_json_and_its_cost_told(self):
        session = mock.Mock()
        session.post.return_value.json.return_value = {"result": {"response": 'Here: {"plans": [{"id": 1, "name": "Tirupati launch", "growth": true}, {"id": 2, "name": "GenAI rollout", "growth": false}]}',
                                                                           "usage": {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000}}}
        said, cost = ask_cloudflare(session, "acct", "tok", self.ASKED)
        self.assertEqual(said[0]["name"], "Tirupati launch")
        self.assertAlmostEqual(cost, 0.2933 + 2.2529)


class ModelsTests(unittest.TestCase):
    GIVEN = {0: {"name": "Tirupati launch", "growth": True}}
    ASKED = Plans((("A", "", TITLE, "", ""),))

    def free(self, said=GIVEN):
        return mock.Mock(asked=0, answer=mock.Mock(return_value=said and ("free", said)))

    def test_cloudflare_is_asked_first_and_the_free_models_left_alone(self):
        free = self.free()
        models = worker.Models(mock.Mock(return_value=(self.GIVEN, 0.003)), 1.0, free, 100)
        self.assertEqual(models.answer(self.ASKED), self.GIVEN)
        self.assertAlmostEqual(models.spent, 0.003)
        free.answer.assert_not_called()

    def test_a_refusal_costs_nothing_and_the_free_models_answer(self):
        cloudflare, free = mock.Mock(side_effect=requests.HTTPError("429")), self.free()
        models = worker.Models(cloudflare, 1.0, free, 100)
        with self.assertLogs(worker.logger):
            self.assertEqual([models.answer(self.ASKED), models.answer(self.ASKED)], [self.GIVEN] * 2)
        cloudflare.assert_called_once()
        self.assertAlmostEqual(models.spent, 0.0)

    def test_an_answer_that_cannot_be_read_counts_as_the_dearest(self):
        models = worker.Models(mock.Mock(side_effect=ExtractionError("half an answer")), 1.0, self.free(), 100)
        with self.assertLogs(worker.logger):
            self.assertEqual(models.answer(self.ASKED), self.GIVEN)
        self.assertAlmostEqual(models.spent, worker.A_REQUEST_AT_MOST)

    def test_the_budget_is_never_passed_even_if_every_request_is_the_dearest(self):
        cloudflare, free = mock.Mock(return_value=(self.GIVEN, worker.A_REQUEST_AT_MOST)), self.free()
        models = worker.Models(cloudflare, 0.03, free, 100)
        for _ in range(5):
            models.answer(self.ASKED)
        self.assertEqual((cloudflare.call_count, free.answer.call_count), (2, 3))
        self.assertLessEqual(models.spent, 0.03)

    def test_the_free_days_last_requests_are_left_for_other_jobs(self):
        self.assertIsNone(worker.Models(None, 0.0, self.free(), 0).answer(self.ASKED))


class WorkerTests(unittest.TestCase):
    GIVEN = ModelsTests.GIVEN[0]

    def test_a_plan_is_asked_once_and_again_when_its_words_change(self):
        held = {}
        ledgers = {"A": [entry("A-1"), entry("A-2", status="done", last_call="2026-08-04"), entry("A-3", type="guidance")]}
        self.assertEqual([one["id"] for _, one in worker.waiting(ledgers, held)], ["A-1"])
        self.assertEqual(worker.run(ledgers, held, {}, mock.Mock(answer=mock.Mock(return_value={0: self.GIVEN}))), {"A"})
        self.assertEqual(worker.waiting(ledgers, held), [])
        self.assertEqual(worker.with_names(ledgers["A"], held["A"])[0]["name"], "Tirupati launch")
        changed = [entry("A-1", title="Tirupati washing machine plant of 0.5 million units")]
        self.assertEqual(len(worker.waiting({"A": changed}, held)), 1)
        self.assertNotIn("name", worker.with_names(changed, held["A"])[0], "a name is of the words it was given for")

    def test_a_plan_the_last_call_said_was_done_is_named_for_the_card_shows_it(self):
        ledger = [entry("A-1", status="done"), entry("A-2", status="dropped"), entry("A-3", status="done", last_call="2026-08-04")]
        self.assertEqual([one["id"] for _, one in worker.waiting({"A": ledger}, {})], ["A-1", "A-2"])

    def test_a_plant_told_by_its_cost_is_judged_too(self):
        ledger = [entry("A-1", type="capex", title="Saudi plant, Rs 15 crore"), entry("A-2", type="target")]
        self.assertEqual([one["id"] for _, one in worker.waiting({"A": ledger}, {})], ["A-1"])

    def test_a_budget_the_model_calls_growth_is_not_shown_as_a_plan(self):
        said = {"capex": {"Saudi plant": True, "Odisha plywood plant": True, "FY27 capex": False, "Automation investment": False, "Annual Spending": False, None: False},
                "capacity": {"Plant capex": True, None: True}}
        for kind, names in said.items():
            for name, shown in names.items():
                plan = entry("A-1", type=kind)
                row = {"plans": {"A-1": {"title": TITLE, "name": name, "growth": True}}}
                self.assertIs(worker.with_names([plan], row)[0]["growth"], shown, (kind, name))
        self.assertFalse(names_what_is_built(""))

    def test_nobody_to_ask_changes_nothing_and_stops_the_run(self):
        held = {"A": {"symbol": "A", "plans": {"A-0": {"title": "Old", **self.GIVEN}}}}
        models = mock.Mock(answer=mock.Mock(return_value=None))
        ledgers = {f"S{n:04}": [entry("1")] for n in range(worker.A_REQUEST * worker.SIDE_BY_SIDE * 3)} | {"A": [entry("A-1")]}
        self.assertEqual((worker.run(ledgers, held, {}, models), list(held["A"]["plans"])), (set(), ["A-0"]))
        self.assertEqual(models.answer.call_count, worker.SIDE_BY_SIDE)

    def test_a_run_asks_no_more_than_it_may(self):
        ledgers = {f"S{n:04}": [entry("1")] for n in range(worker.A_REQUEST * 5)}
        models = mock.Mock(answer=mock.Mock(return_value=dict.fromkeys(range(worker.A_REQUEST), self.GIVEN)))
        self.assertEqual(len(worker.run(ledgers, {}, {}, models, most=2)), worker.A_REQUEST * 2)


class SpentTests(unittest.TestCase):
    """What naming has cost is kept beside the names, set down before a run asks."""

    def finish(self, before, kept=True):
        repository = mock.Mock()
        repository.live_rows.side_effect = lambda name: {} if name == worker.OBJECT else {worker.OBJECT: {"symbol": worker.OBJECT, "usd": before}}
        repository.nse_sectors_object.return_value = None
        repository.commitment_call_ids.return_value = {"A": []}
        repository.commitment_ledgers.return_value = {"A": [entry("A-1")]}
        repository.put_live_rows.return_value = kept
        with mock.patch("storage.dashboard_repository.DashboardRepository.from_environment", return_value=repository), \
                mock.patch("sentiment.llm_provider.resolve_provider", return_value=mock.Mock()), mock.patch.object(worker, "replace"), \
                mock.patch("workers.announcement_details.credentials", return_value=("acct", "tok")), \
                mock.patch("workers.commitments.free_requests_left", return_value=0), mock.patch("workers.commitments.feed_days", return_value={}), \
                mock.patch("workers.commitments.publish_ledgers"), mock.patch("workers.company_facts.Placers", return_value=mock.Mock(asked=0)), \
                mock.patch.object(worker, "ask_cloudflare", return_value=(ModelsTests.GIVEN, 0.003)) as asked:
            worker.main(["--requests", "2"])
        return asked.call_count, [call.args[1][worker.OBJECT]["usd"] for call in repository.put_live_rows.call_args_list if call.args[0] == worker.SPENT]

    def test_the_most_a_run_can_cost_is_set_down_first_then_what_it_did(self):
        self.assertEqual(self.finish(0.5), (1, [0.524, 0.503]))

    def test_a_dollar_spent_or_a_count_that_cannot_be_kept_asks_nothing_paid(self):
        self.assertEqual(self.finish(worker.MOST_SPENT), (0, []))
        self.assertEqual(self.finish(0.5, kept=False)[0], 0)


if __name__ == "__main__":
    unittest.main()
