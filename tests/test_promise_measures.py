"""Sorting the promises whose words the plain rules do not know."""

import json
import unittest
from datetime import date
from threading import Event
from unittest import mock

from screener import company_parts, planned_figures
from sentiment import promise_measures
from sentiment.llm_provider import Provider
from sentiment.outlook import ExtractionError
from sentiment.promise_measures import Asked, agreed, key_of, request_measures
from storage.dashboard_repository import DashboardRepository
from tests.test_cupel_blend import entry
from workers import promise_measures as worker
from workers.commitments import FreePoolBusy

TODAY = date(2026, 12, 23)
BOTH = entry("15-18% growth in revenue and EBITDA", 15, high=18, metric="revenue and EBITDA growth", id="A-1")
CDMO = entry("CDMO/CMO sales growth of 40-50% in FY27", 40, high=50, metric="CDMO/CMO sales growth", id="A-2")


def reply(*rows):
    return {"promises": [{"id": number, "covers": covers, "gives": [
        {"measure": measure, "low": low, "high": high} for measure, low, high in gives]}
        for number, (covers, gives) in enumerate(rows, 1)]}


def answer(rows, *promises, parts=("API", "CDMO/CMO")):
    with mock.patch.object(promise_measures, "_post", return_value=(rows, {})) as post, \
            mock.patch.object(promise_measures, "request_body", side_effect=lambda provider, messages, **_: messages):
        given = request_measures(None, None, [Asked("Aarti", parts, promises)])
    return given, post.call_args.args[2][1]["content"]


class QuestionTests(unittest.TestCase):
    def test_a_promise_is_read_for_the_company_or_one_of_its_parts(self):
        given, asked = answer(reply(("company", [("sales_growth", 15, 18), ("ebitda_growth", 15, 18)]),
                                    ("P2", [("sales_growth", 40, 50)])), BOTH, CDMO)
        self.assertIn("Aarti. Parts: P1 API; P2 CDMO/CMO", asked)
        self.assertEqual(given[key_of(BOTH)], {("", "sales_growth"): (15, 18), ("", "ebitda_growth"): (15, 18)})
        self.assertEqual(given[key_of(CDMO)], {("CDMO/CMO", "sales_growth"): (40, 50)})

    def test_what_is_only_some_of_a_part_or_a_figure_not_given_counts_for_nothing(self):
        given, _ = answer(reply(("other", [("sales_growth", 15, 18)]), ("P9", [("sales_growth", 40, 50)])), BOTH, CDMO)
        self.assertEqual(list(given.values()), [{}, {}])
        given, _ = answer(reply(("company", [("sales_growth", 16.5, 16.5)])), BOTH)
        self.assertEqual(given[key_of(BOTH)], {})

    def test_a_gain_in_percent_may_be_given_in_basis_points(self):
        gain = entry("EBITDA margin improvement of 1% to 2% in FY27", 1, high=2, metric="EBITDA margin improvement")
        given, _ = answer(reply(("company", [("ebitda_margin_gain", 100, 200)])), gain)
        self.assertEqual(given[key_of(gain)], {("", "ebitda_margin_gain"): (100, 200)})

    def test_a_reply_that_stopped_early_is_no_answer(self):
        with self.assertRaises(ExtractionError):
            answer(reply(("company", [])), BOTH, CDMO)

    def test_only_what_both_models_say_counts(self):
        one = {"k": {("", "sales_growth"): (15.0, 18.0), ("", "ebitda_growth"): (15.0, 18.0)}, "left": {}}
        two = {"k": {("", "sales_growth"): (15.0, 15.0), ("", "ebitda_growth"): (18.0, 18.0)}}
        self.assertEqual(agreed([one, two]), {"k": [["", "sales_growth", 15.0, 15.0]]})


def quarter(end, *, ok=True, consolidated=1, **sales):
    return {"period_end": end, "is_consolidated": consolidated, "segments": {
        "reconciled": ok, "rows": [{"name": name, "revenue": value} for name, value in sales.items()]}}


def share(scope, value, **more):
    return {"metric": "share of revenue", "unit": "%", "kind": "actual", "held": None, "period": "Q2 FY27", "scope": scope,
            "value_low": value, **more}


class SplitTests(unittest.TestCase):
    def test_filed_segments_over_four_quarters_that_name_the_same(self):
        year = [quarter(end, a=10, b=30) for end in ("2025-12-31", "2026-03-31", "2026-06-30")]
        self.assertEqual(company_parts.filed_split([*year, quarter("2026-09-30", a=50, b=30)]), {"a": 0.4, "b": 0.6})
        self.assertEqual(company_parts.filed_split([*year, quarter("2026-09-30", c=50, b=50)]), {"c": 0.5, "b": 0.5})

    def test_a_table_that_does_not_add_up_or_has_one_segment_splits_nothing(self):
        self.assertEqual(company_parts.filed_split([quarter("2026-09-30", ok=False, a=1, b=1)]), {})
        self.assertEqual(company_parts.filed_split([quarter("2026-09-30", a=1, b=0)]), {})

    def test_a_stated_split_is_whole_or_not_used(self):
        whole = [share("xanthine", 50), share("API", 30), share("CDMO", 13), share("other sales", 6)]
        found = company_parts.stated_split([{"filed_on": "2026-11-04", "facts": whole}])
        self.assertAlmostEqual(found["CDMO"], 13 / 99)
        two_cuts = [*whole, share("exports", 59)]
        self.assertEqual(company_parts.stated_split([{"filed_on": "2026-11-04", "facts": two_cuts}]), {})
        self.assertEqual(company_parts.stated_split([{"filed_on": "2026-11-04", "facts": whole[:2]}]), {})

    def test_segment_tables_are_read_as_stored(self):
        repo = DashboardRepository("https://example.test", "key", market="NSE")
        rows = [{"symbol": "A", "segments": json.dumps({"rows": [{"name": "x", "revenue": 1}]})},
                {"symbol": "B", "segments": json.dumps({"basis": "single"})}, {"symbol": "C", "segments": None}]
        repo._paged_for_symbols = lambda table, params, symbols: rows
        self.assertEqual(list(repo.segment_tables(["A", "B", "C"], "2025-09-20")), ["A"])


class Store:
    """What the worker reads and writes, in memory."""

    def __init__(self, ledgers, sectors=()):
        self.ledgers, self.sectors, self.rows, self.written, self.planned = ledgers, dict(sectors), {}, 0, {}

    def latest_snapshot_fields(self, fields):
        return "2026-12-23", [{"symbol": symbol, "company": symbol} for symbol in self.ledgers]

    def nse_sectors_object(self):
        return {"rows": [{"symbol": symbol, "sector": sector} for symbol, sector in self.sectors.items()]}

    def commitment_timelines(self, symbols):
        return [{"symbol": symbol, "ledger": ledger} for symbol, ledger in self.ledgers.items()]

    def segment_tables(self, symbols, since):
        return {}

    def fact_readings(self, symbol):
        return []

    def live_rows(self, name):
        return json.loads(json.dumps(self.planned if name == planned_figures.OBJECT else self.rows))

    def put_live_rows(self, name, rows):
        self.rows, self.written = rows, self.written + 1


class Models:
    """Two models; ``busy`` maps one to how many times its pool refuses first. ``asked`` is what the first was asked."""

    free = tuple(Provider("openrouter", "url", "key", model) for model in ("one", "two"))

    def __init__(self, **busy):
        self.busy, self.by_model = busy, {"one": [], "two": []}

    @property
    def asked(self):
        return self.by_model["one"]

    def one_free(self, provider, group):
        if self.busy.get(provider.model, 0) > 0:
            self.busy[provider.model] -= 1
            raise FreePoolBusy("busy")
        promises = [promise for one in group for promise in one.promises]
        self.by_model[provider.model] += [promise["id"] for promise in promises]
        return {key_of(promise): {("", "sales_growth"): (15.0, 18.0)} for promise in promises}


class WorkerTests(unittest.TestCase):
    def test_a_promise_is_asked_about_once(self):
        store, models = Store({"A": [BOTH, entry("Revenue growth of 20% in FY27", 20)]}), Models()
        self.assertEqual(worker.run(store, models, TODAY, limit=5)["sorted"], 1)
        self.assertEqual(store.rows["A"]["read"], {key_of(BOTH): [["", "sales_growth", 15.0, 18.0]]})
        self.assertEqual(store.rows["A"]["half"], {})
        self.assertEqual(worker.run(store, models, TODAY, limit=5)["answers"], 0)
        self.assertEqual((models.by_model, store.written), ({"one": ["A-1"], "two": ["A-1"]}, 2))

    def test_a_busy_pool_is_asked_again_within_the_run(self):
        waits = []
        store, models = Store({"A": [BOTH]}), Models(one=3)
        self.assertEqual(worker.run(store, models, TODAY, limit=5, sleep=waits.append)["waiting"], 0)
        self.assertEqual(len(waits), 3)

    def test_one_models_answers_wait_for_the_others(self):
        """The first run (26 Dec 2026) stopped at one pool's first refusal and sorted none of 3,222 promises."""
        store, clock, late, answered = Store({"A": [BOTH]}), [0.0], Models(one=10**6), Event()
        late.by_model["two"] = mock.Mock(wraps=[], __iadd__=lambda held, asked: answered.set() or held)

        def sleep(wait):
            answered.wait(10)  # the clock moves on only once the other model has been asked
            clock[0] += wait

        with mock.patch.object(worker.time, "monotonic", lambda: clock[0]):
            counts = worker.run(store, late, TODAY, limit=5, minutes=5, sleep=sleep)
        self.assertEqual((counts["answers"], counts["waiting"]), (1, 1))
        self.assertEqual((store.rows["A"]["read"], list(store.rows["A"]["half"])), ({}, ["two"]))
        models = Models()
        self.assertEqual(worker.run(store, models, TODAY, limit=5)["waiting"], 0)
        self.assertEqual(models.by_model, {"one": ["A-1"], "two": []}, "the other is not asked twice")
        self.assertEqual(store.rows["A"]["read"], {key_of(BOTH): [["", "sales_growth", 15.0, 18.0]]})

    def test_a_financial_is_not_asked_about(self):
        models = Models()
        worker.run(Store({"A": [BOTH]}, {"A": "Financial Services"}), models, TODAY, limit=5)
        self.assertEqual(models.asked, [])

    def test_the_days_free_requests_are_kept_for_others(self):
        models = Models()
        worker.run(Store({"A": [BOTH]}), models, TODAY, limit=5, free_left=26)
        self.assertEqual(models.asked, [])

    def test_a_planned_figure_is_sorted_though_its_name_is_plain(self):
        """Allied Blenders: "if it was not there, my EBITDA margin would have been 15%" is named as plainly as a target."""
        store, models = Store({"A": []}), Models()
        store.planned = {"A": {"symbol": "A", "figures": [
            entry("revenue growth of 20-20 %", 20, id="A-f1", planned=True, part=None),
            entry("CDMO revenue growth of 40-40 %", 40, id="A-f2", planned=True, part="CDMO")]}}
        worker.run(store, models, TODAY, limit=5)
        self.assertEqual(models.asked, ["A-f1"], "no split of its sales: a part's figure could not be used")
        self.assertEqual(worker.run(store, models, TODAY, limit=5)["waiting"], 0)
        self.assertEqual(models.asked, ["A-f1"])

    def test_a_new_split_asks_a_company_again(self):
        store, models = Store({"A": [BOTH, CDMO]}), Models()
        worker.run(store, models, TODAY, limit=5)
        del store.rows["A"]["read"][key_of(CDMO)]
        store.segment_tables = lambda symbols, since: {"A": [quarter("2026-09-30", API=1, CDMO=1)]}
        worker.run(store, models, TODAY, limit=5)
        self.assertEqual(models.asked, ["A-1", "A-2", "A-1", "A-2"])

    def test_companies_are_put_together_up_to_a_request(self):
        many = [(name, Asked(name, (), (BOTH,) * count)) for name, count in (("a", 30), ("b", 20), ("c", 20), ("d", 90))]
        self.assertEqual([[symbol for symbol, _ in group] for group in worker.batches(many)], [["a"], ["b", "c"], ["d"]])


if __name__ == "__main__":
    unittest.main()
