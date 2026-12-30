"""The commitments worker: which call is read next, rounds, failures, the free allowance, the paid fallback."""

import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import yaml

from sentiment.llm_provider import Provider
from sentiment.outlook import ExtractionError
from storage.d1_backend import DualSession
from storage.supabase_repository import SupabaseRepository
from tests.test_d1_transcripts import EVIDENCE, sqlite_session
from workers import commitments as worker

FREE = Provider("openrouter", "url", "key", "z-ai/glm-5.3:free")
SECOND = replace(FREE, model=worker.SECOND_FREE_MODEL)
PAID = Provider("openrouter", "url", "key", "z-ai/glm-5.3-flash")
QUOTE = "We will build the Pune plant by FY27."


def call(id_, symbol, day):
    return {"id": str(id_), "market": "NSE", "symbol": symbol, "call_date": day}


def reading():
    return {"commitments": [{"ledger_id": None, "type": "capacity", "title": "Pune plant", "metric": None,
                             "value_low": None, "value_high": None, "unit": None, "due": "FY27",
                             "spend_cr": None, "stated_status": "stated", "quote": QUOTE}],
            "highlights": []}


class Transcripts:
    market = "NSE"

    def __init__(self, calls, missing=()):
        self.calls, self.missing = calls, {str(m) for m in missing}

    def _request(self, method, path, params=None):
        if path == "transcript_documents":
            return [{"id": "filed"}]
        return [{**c, "document_id": "filed"} for c in self.calls]

    def restore_transcript_text(self, call):
        return None if call["id"] in self.missing else QUOTE


class Store:
    def __init__(self):
        self.readings, self.ledgers = {}, {}

    def commitment_call_ids(self):
        return {symbol: row["call_ids"] for symbol, row in self.ledgers.items()}

    def commitment_ledgers(self, symbols):
        return {s: json.loads(json.dumps(self.ledgers[s]["ledger"])) for s in symbols if s in self.ledgers}

    def store_commitment_reading(self, reading, ledger):
        self.readings[reading["transcript_id"]] = reading
        self.ledgers[ledger["symbol"]] = ledger


class Reader(worker.Reader):
    def __init__(self):
        super().__init__(None, FREE, PAID, 0.10)
        self.seen = []

    def read(self, call, ledger):
        self.seen.append((call["id"], [entry["id"] for entry in ledger]))
        return FREE, reading(), {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0}


class NextCallTests(unittest.TestCase):
    def test_each_company_s_oldest_unapplied_call_and_the_latest_of_them_first(self):
        calls = [call(3, "ABC", "2026-08-01"), call(1, "ABC", "2026-05-01"), call(2, "XYZ", "2026-05-02")]
        self.assertEqual([c["id"] for c in worker.next_calls(calls, {})], ["2", "1"])
        self.assertEqual([c["id"] for c in worker.next_calls(calls, {"ABC": ["1"]})], ["3", "2"])
        self.assertEqual([c["id"] for c in worker.next_calls(calls, {"ABC": ["1"]}, {"ABC"})], ["3"])

    def test_a_call_held_before_one_already_applied_is_skipped(self):
        calls = [call(1, "ABC", "2026-05-01"), call(2, "ABC", "2026-08-01")]
        self.assertEqual(worker.next_calls(calls, {"ABC": ["2"]}), [])


class FiledCallTests(unittest.TestCase):
    def test_transcript_ids_stay_text(self):
        # Transcript ids are UUIDs: the first run died turning one into an int (16 Dec 2026).
        uuid = "000a6ddd-6501-4bb4-81ef-22cfaeb25467"
        calls = worker.filed_calls(Transcripts([call(uuid, "ABC", "2026-05-01T10:00:00")]))
        self.assertEqual(calls, [{"id": uuid, "market": "NSE", "symbol": "ABC", "call_date": "2026-05-01"}])

    def test_d1_answers_the_list_without_supabase(self):
        d1, db = sqlite_session(EVIDENCE)
        for n, (market, method) in enumerate([("NSE", "pymupdf"), ("NSE", "speech:large-v3-turbo"), ("US", "api:x"),
                                              ("NSE", "pymupdf"), ("NSE", "pymupdf")]):
            db.execute("INSERT INTO transcript_documents (id, sha256, size_bytes, extraction_method) VALUES (?,?,1,?)",
                       (f"d{n}", str(n), method))
            db.execute("INSERT INTO transcripts (id, document_id, symbol, call_date, cleaned_text, token_count, text_hash,"
                       " market) VALUES (?,?,'ABC','2026-05-01T10:00:00','',0,'',?)", (f"t{n}", f"d{n}", market))
        supabase = mock.Mock()
        repository = SupabaseRepository("https://example.test", "service-role-key")
        repository.session = DualSession(supabase, d1, read_mirror=True)
        for page in (1, 2, 1000):
            with self.subTest(page=page):
                self.assertEqual([c["id"] for c in worker.filed_calls(repository, page)], ["t0", "t3", "t4"])
        supabase.request.assert_not_called()


class RunTests(unittest.TestCase):
    def test_rounds_read_calls_in_order_and_carry_the_ledger(self):
        transcripts = Transcripts([call(1, "ABC", "2026-05-01"), call(2, "ABC", "2026-08-01"),
                                   call(3, "XYZ", "2026-05-02")])
        store, reader = Store(), Reader()
        counts = worker.run(transcripts, store, reader, limit=10, workers=2)
        self.assertEqual((counts["read"], counts["rounds"], counts["waiting"]), (3, 2, 0))
        # The second ABC call was read given the ledger its first call built.
        self.assertIn(("2", ["ABC-1"]), reader.seen)
        self.assertEqual(store.ledgers["ABC"]["call_ids"], ["1", "2"])
        self.assertEqual(store.ledgers["ABC"]["call_dates"], ["2026-05-01", "2026-08-01"])
        self.assertEqual(store.readings["2"]["model_name"], "z-ai/glm-5.3:free")
        # A second run finds nothing to read.
        self.assertEqual(worker.run(transcripts, store, Reader(), limit=10)["read"], 0)

    def test_the_companies_read_are_handed_back_for_publishing(self):
        transcripts = Transcripts([call(1, "ABC", "2026-05-01"), call(2, "XYZ", "2026-05-02")], missing=[2])
        read = set()
        worker.run(transcripts, Store(), Reader(), limit=10, read_symbols=read)
        self.assertEqual(read, {"ABC"})

    def test_a_failure_leaves_that_company_for_the_next_run_and_the_rest_go_on(self):
        transcripts = Transcripts([call(1, "ABC", "2026-05-01"), call(2, "ABC", "2026-08-01"),
                                   call(3, "XYZ", "2026-05-02")], missing={1})
        store = Store()
        counts = worker.run(transcripts, store, Reader(), limit=10)
        self.assertEqual((counts["read"], counts["failed"], counts["waiting"]), (1, 1, 1))
        self.assertNotIn("ABC", store.ledgers)

    def test_a_run_stops_before_the_free_requests_run_out(self):
        transcripts = Transcripts([call(i, f"S{i}", "2026-05-01") for i in range(1, 6)])
        counts = worker.run(transcripts, Store(), Reader(), limit=10, free_left=lambda: worker.FREE_RESERVE + 2)
        self.assertEqual(counts["read"], 2)

    def test_a_run_whose_minutes_are_spent_starts_no_call_and_fails_none(self):
        transcripts = Transcripts([call(str(i), f"S{i}", "2026-05-01") for i in range(1, 4)])
        store = Store()
        counts = worker.run(transcripts, store, Reader(), limit=10, deadline=0.0)
        self.assertEqual((counts["read"], counts["failed"], counts["waiting"]), (0, 0, 3))
        self.assertEqual(store.readings, {})

    def test_calls_queued_when_time_runs_out_wait_for_the_next_run(self):
        transcripts = Transcripts([call(str(i), f"S{i}", "2026-05-01") for i in range(1, 4)])
        store = Store()
        clock = iter([0.0, 0.0] + [100.0] * 50)  # the loop's check, the first call's, then time is up
        with mock.patch.object(worker.time, "monotonic", lambda: next(clock)):
            counts = worker.run(transcripts, store, Reader(), limit=10, workers=1, deadline=50.0)
        self.assertEqual((counts["read"], counts["deferred"], counts["failed"], counts["waiting"]), (1, 2, 0, 2))

    def test_a_dry_run_writes_nothing(self):
        store = Store()
        worker.run(Transcripts([call(1, "ABC", "2026-05-01")]), store, Reader(), limit=5, dry_run=True)
        self.assertEqual(store.readings, {})


class Busy(Exception):
    """The 429 OpenRouter sends when the free model's shared pool is overloaded."""

    def __init__(self, limit_source="upstream_provider_shared_pool"):
        super().__init__("429 Too Many Requests")
        body = {"error": {"code": 429, "metadata": {"limit_source": limit_source, "provider_error_code": "overloaded"}}}
        self.response = mock.Mock(status_code=429, json=lambda: body)


class BusyPoolTests(unittest.TestCase):
    job = {"symbol": "ABC", "call_date": "2026-05-01", "text": QUOTE}

    def test_only_the_shared_pool_s_429_is_a_busy_pool(self):
        self.assertTrue(worker.pool_busy(Busy()))
        self.assertFalse(worker.pool_busy(RuntimeError("timeout")))
        plain = Busy(limit_source="free_model_daily_requests")
        plain.response.json = lambda: {"error": {"metadata": {"limit_source": "account"}}}
        self.assertFalse(worker.pool_busy(plain))

    def test_a_busy_pool_is_waited_out_and_never_bought_from_the_paid_model(self):
        waits = []
        reader = worker.Reader(None, FREE, PAID, 0.10, sleep=waits.append)
        with mock.patch.object(worker, "request_extract", side_effect=Busy()) as sent, \
                self.assertRaises(worker.FreePoolBusy):
            reader.read(self.job, [])
        self.assertEqual(sent.call_count, worker.BUSY_RETRIES + 1)
        self.assertTrue(all(call.args[1] is FREE for call in sent.call_args_list))
        self.assertEqual(len(waits), worker.BUSY_RETRIES)

    def test_told_to_pay_a_busy_call_is_read_by_the_paid_model_without_the_long_wait(self):
        waits = []
        reader = worker.Reader(None, FREE, PAID, 0.10, sleep=waits.append, pay_when_busy=True)
        with mock.patch.object(worker, "request_extract",
                               side_effect=[Busy(), ({"commitments": []}, {"cost": 0.002})]) as sent:
            provider, _, _ = reader.read(self.job, [])
        self.assertIs(provider, PAID)
        self.assertEqual((sent.call_count, waits), (2, []))
        self.assertAlmostEqual(reader.spent, 0.002)

    def test_a_busy_call_waits_for_the_next_run_once_the_budget_is_spent(self):
        # max_cost 0 is the switch back to the free model alone.
        reader = worker.Reader(None, FREE, PAID, 0.0, sleep=lambda _: None, pay_when_busy=True)
        with mock.patch.object(worker, "request_extract", side_effect=Busy()) as sent, \
                self.assertRaises(worker.FreePoolBusy):
            reader.read(self.job, [])
        self.assertTrue(all(call.args[1] is FREE for call in sent.call_args_list))

    def test_the_free_model_answering_after_a_wait_is_kept(self):
        reader = worker.Reader(None, FREE, PAID, 0.10, sleep=lambda _: None)
        with mock.patch.object(worker, "request_extract", side_effect=[Busy(), ({"commitments": []}, {})]):
            provider, _, _ = reader.read(self.job, [])
        self.assertIs(provider, FREE)

    def reader(self, replies, max_cost=0.10, **options):
        """A reader of both free models whose requests are answered by model: an exception is raised, else returned."""
        self.asked, self.waits = [], []

        def request(session, provider, *args):
            self.asked.append(provider.model)
            reply = replies[provider.model]
            if isinstance(reply, Exception):
                raise reply
            return reply

        return worker.Reader(None, FREE, PAID, max_cost, second=SECOND, request=request, sleep=self.waits.append,
                             pay_when_busy=True, **options)

    def test_the_free_models_are_asked_in_turn_before_the_paid_one(self):
        read, cut = ({"commitments": []}, {"cost": 0.002}), ExtractionError("cut off")
        every = [FREE.model, SECOND.model, PAID.model]
        for first, then, asked in ((read, read, every[:1]), (Busy(), read, every[:2]), (cut, read, every[:2]),
                                   (Busy(), Busy(), every), (Busy(), cut, every), (cut, Busy(), every)):
            with self.subTest(first=repr(first)[:20], then=repr(then)[:20]):
                reader = self.reader(dict(zip(every, (first, then, read))))
                provider, _, _ = reader.read(self.job, [])
                self.assertEqual((self.asked, provider.model, self.waits), (asked, asked[-1], []))
                self.assertEqual(reader.spent, 0.002 if provider is PAID else 0.0)

    def test_without_a_budget_nothing_is_paid_and_busy_means_every_pool_is(self):
        read, cut = ({"commitments": []}, {}), ExtractionError("cut off")
        for first, then, error in ((Busy(), Busy(), worker.FreePoolBusy), (Busy(), cut, ExtractionError),
                                   (cut, Busy(), ExtractionError)):
            reader = self.reader({FREE.model: first, SECOND.model: then, PAID.model: read}, max_cost=0.0)
            with self.assertRaises(error):
                reader.read(self.job, [])
            self.assertEqual(self.asked, [FREE.model, SECOND.model])

    def test_the_days_free_requests_are_one_count_for_both_models(self):
        spent = Busy()
        spent.response.json = lambda: {"error": {"message": "free-models-per-day", "metadata": {}}}
        reader = self.reader({FREE.model: spent, PAID.model: ({"commitments": []}, {})})
        reader.read(self.job, [])
        self.assertEqual(self.asked, [FREE.model, PAID.model])

    def test_each_busy_pool_is_left_alone_by_itself(self):
        reader = self.reader({FREE.model: Busy(), SECOND.model: ({"commitments": []}, {})}, busy_pause=900)
        for _ in range(3):
            reader.read(self.job, [])
        self.assertEqual(self.asked, [FREE.model] + [SECOND.model] * 3)

    def test_a_pause_starts_at_a_minute_doubles_while_refused_and_starts_again_after_an_answer(self):
        clock, read = [1000.0], ({"commitments": []}, {})
        replies = {FREE.model: Busy(), SECOND.model: Busy(), PAID.model: read}
        reader = self.reader(replies, max_cost=9.0, busy_pause=900)

        def pause():
            """Seconds until the second model is asked again, a call every ten seconds."""
            start = clock[0]
            while True:
                clock[0] += 10
                self.asked.clear()
                reader.read(self.job, [])
                if SECOND.model in self.asked:
                    return clock[0] - start

        with mock.patch.object(worker.time, "monotonic", lambda: clock[0]):
            reader.read(self.job, [])
            self.assertEqual([pause() for _ in range(6)], [60, 120, 240, 480, 900, 900])
            replies[SECOND.model] = read
            pause()  # it answers
            replies[SECOND.model] = Busy()
            pause()
            self.assertEqual(pause(), 60)

    def test_requests_refused_together_are_one_refusal(self):
        reader = self.reader({}, busy_pause=900)
        with mock.patch.object(worker.time, "monotonic", lambda: 1000.0):
            for _ in range(4):  # the four workers'
                reader._leave_alone(SECOND.model)
        self.assertEqual(reader.busy_until[SECOND.model], 1060.0)

    def test_one_refusal_does_not_send_the_rest_of_a_run_to_the_paid_model(self):
        # 19 Dec 2026: GLM busy throughout, intellect-4 refusing once, at its 15th call of 75.
        clock, read, calls = [1000.0], ({"commitments": []}, {"cost": 0.002}), [0]

        def request(session, provider, *args):
            clock[0] += 5
            if provider is FREE:
                raise Busy()
            if provider is SECOND:
                calls[0] += 1
                if calls[0] == 15:
                    raise Busy()
            return read

        reader = worker.Reader(None, FREE, PAID, 0.20, second=SECOND, request=request, pay_when_busy=True, busy_pause=900)
        with mock.patch.object(worker.time, "monotonic", lambda: clock[0]):
            models = [reader.read(self.job, [])[0].model for _ in range(75)]
        self.assertLess(models.count(PAID.model), 15)

    def test_both_free_models_are_free(self):
        self.assertTrue(worker.FREE_MODEL.endswith(":free") and worker.SECOND_FREE_MODEL.endswith(":free"))

    def test_a_round_the_pool_refuses_entirely_ends_the_run(self):
        class BusyReader(Reader):
            def read(self, call, ledger):
                raise worker.FreePoolBusy("busy")
        transcripts = Transcripts([call(i, f"S{i}", "2026-05-01") for i in range(1, 4)])
        counts = worker.run(transcripts, Store(), BusyReader(), limit=10)
        self.assertEqual((counts["read"], counts["failed"], counts["busy"], counts["rounds"]), (0, 0, 3, 1))


class OutcomeTests(unittest.TestCase):
    none = {"read": 0, "failed": 0, "busy": 0, "deferred": 0, "rounds": 1, "waiting": 9}

    def test_a_run_that_read_nothing_it_was_due_is_red(self):
        # 18 Dec 2026, 11:50 IST: 0 read, 20 busy, 55 out of time, and the run was green.
        self.assertTrue(worker.read_nothing(self.none | {"busy": 20, "deferred": 55}))
        self.assertTrue(worker.read_nothing(self.none | {"failed": 1}))
        self.assertFalse(worker.read_nothing(self.none))
        self.assertFalse(worker.read_nothing(self.none | {"read": 1, "busy": 20}))

    def test_the_run_s_page_shows_what_was_not_read(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "summary.md")
            with mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": path}):
                worker.write_summary(self.none | {"read": 10, "busy": 12, "deferred": 53, "waiting": 973}, 0.0012)
            with open(path, encoding="utf-8") as handle:
                self.assertIn("| 10 | 12 | 53 | 0 | $0.0012 | 973 |", handle.read())


class FallbackTests(unittest.TestCase):
    job = {"symbol": "ABC", "call_date": "2026-05-01", "text": QUOTE}

    def test_the_paid_model_reads_a_call_the_free_one_failed_on(self):
        reader = worker.Reader(None, FREE, PAID, 0.10)
        replies = [RuntimeError("429"), ({"commitments": []}, {"cost": 0.003})]

        def fake(session, provider, *args):
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        with mock.patch.object(worker, "request_extract", side_effect=fake):
            provider, _, _ = reader.read(self.job, [])
        self.assertEqual(provider.model, "z-ai/glm-5.3-flash")
        self.assertAlmostEqual(reader.spent, 0.003)

    def test_no_paid_reading_once_the_budget_is_spent(self):
        reader = worker.Reader(None, FREE, PAID, 0.10)
        reader.spent = 0.10
        with mock.patch.object(worker, "request_extract", side_effect=RuntimeError("429")) as sent, \
                self.assertRaises(RuntimeError):
            reader.read(self.job, [])
        self.assertEqual(sent.call_count, 1)

    def test_any_one_call_request_reads_free_first_and_pays_only_after_a_failure(self):
        # The outlook's --free-first: its request returns a row, billed in cost_usd.
        sent = []

        def outlook(session, provider, transcript, text):
            sent.append(provider.model)
            if provider is FREE:
                raise RuntimeError("500 upstream error")
            return {"transcript_id": transcript["id"], "cost_usd": 0.002}

        reader = worker.Reader(None, FREE, PAID, 0.10, request=outlook, cost=lambda row: row["cost_usd"])
        provider, row = reader.read_with("ABC 2026-05-01", {"id": "t1"}, "text")
        self.assertEqual((provider, row["transcript_id"], sent), (PAID, "t1", [FREE.model, PAID.model]))
        self.assertAlmostEqual(reader.spent, 0.002)


if __name__ == "__main__":
    unittest.main()


HIGHLIGHT = {"quote": QUOTE, "caption": "Pune plant by FY27", "tag": "Capacity"}


class Published:
    """The repository's reads for publishing, and the objects it was asked to write."""

    def __init__(self, readings, broadcasts):
        self.readings, self.broadcasts, self.objects = readings, broadcasts, {}

    def commitment_highlights(self, symbols):
        return [r for r in self.readings if r["symbol"] in symbols]

    def result_broadcasts(self, symbols):
        return [b for b in self.broadcasts if b["symbol"] in symbols]

    def put_call_highlights_object(self, symbol, rows):
        self.objects[symbol] = rows
        return True


class PublishTests(unittest.TestCase):
    def test_a_call_follows_the_latest_result_announced_by_its_india_date(self):
        broadcasts = ["2026-05-12T10:00:00+00:00", "2026-07-22T12:30:00+00:00"]
        self.assertEqual(worker.result_before("2026-07-28", broadcasts), "2026-07-22T12:30:00+00:00")
        # 22 Jul 19:00 UTC is 23 Jul in India: after a call held on the 22nd.
        self.assertEqual(worker.result_before("2026-07-22", ["2026-07-22T19:00:00+00:00"]), None)

    def test_a_result_older_than_the_window_is_a_previous_quarter_s(self):
        self.assertIsNone(worker.result_before("2026-07-15", ["2026-05-12T10:00:00+00:00"]))

    def test_one_object_per_company_newest_call_first_with_its_result(self):
        repo = Published(
            [{"symbol": "ABC", "call_date": "2026-05-18", "highlights": [HIGHLIGHT]},
             {"symbol": "ABC", "call_date": "2026-07-28", "highlights": [HIGHLIGHT, HIGHLIGHT]},
             {"symbol": "XYZ", "call_date": "2026-07-15", "highlights": []}],
            [{"symbol": "ABC", "broadcast_at": "2026-05-12T10:00:00+00:00"},
             {"symbol": "ABC", "broadcast_at": "2026-07-22T12:30:00+00:00"},
             {"symbol": "ABC", "broadcast_at": None}])
        self.assertEqual(worker.publish_highlights(repo, ["ABC", "XYZ", "NONE"]), 2)
        self.assertEqual(repo.objects["ABC"], [
            {"call_date": "2026-07-28", "result_at": "2026-07-22T12:30:00+00:00", "highlights": [HIGHLIGHT, HIGHLIGHT]},
            {"call_date": "2026-05-18", "result_at": "2026-05-12T10:00:00+00:00", "highlights": [HIGHLIGHT]},
        ])
        self.assertEqual(repo.objects["XYZ"], [{"call_date": "2026-07-15", "result_at": None, "highlights": []}])
        self.assertNotIn("NONE", repo.objects)

    def test_the_timeline_object_is_the_ledger_and_its_calls_oldest_first(self):
        entry = {"id": "ABC-1", "title": "Pune plant", "checks": []}

        class Ledgers:
            def __init__(self):
                self.objects = {}

            def commitment_timelines(self, symbols):
                return [{"symbol": s, "ledger": [entry], "call_dates": ["2026-07-28", "2026-05-18"]}
                        for s in symbols if s == "ABC"]

            def live_rows(self, name):
                return {}

            def put_commitments_object(self, symbol, ledger, call_dates):
                self.objects[symbol] = (ledger, call_dates)
                return True

        repo = Ledgers()
        self.assertEqual(worker.publish_ledgers(repo, ["ABC", "NONE"]), 1)
        self.assertEqual(repo.objects, {"ABC": ([entry], ["2026-05-18", "2026-07-28"])})

    def test_a_call_is_dated_the_day_it_was_held_not_filed(self):
        # HNDFDS: held 6 Nov, transcript filed 12 Nov; an investor call held and filed on 16 Dec.
        self.assertEqual(
            worker.held_days(["2026-12-16", "2026-11-12"], ["2026-11-06", "2026-12-16"]),
            {"2026-11-12": "2026-11-06", "2026-12-16": "2026-12-16"})
        self.assertEqual(worker.held_days(["2026-11-12"], ["2026-08-11"]), {"2026-11-12": "2026-11-12"},
                         "the feed lacks the call: another quarter's date is not its own")
        self.assertEqual(worker.held_days(["2026-11-10", "2026-11-12"], ["2026-11-06"]),
                         {"2026-11-10": "2026-11-06", "2026-11-12": "2026-11-12"}, "one held day is one call's")

    def test_a_publish_dates_every_object_alike_and_lists_the_calls_a_link_may_open(self):
        entry = {"id": "ABC-1", "first_call": "2026-11-12", "last_call": "2026-11-12",
                 "checks": [{"call_date": "2026-11-12", "quote": "q"}]}

        class Repo(Published):
            def commitment_timelines(self, symbols):
                return [{"symbol": "ABC", "ledger": [entry], "call_dates": ["2026-11-12"]}]

            def live_rows(self, name):
                return {}

            def put_commitments_object(self, symbol, ledger, call_dates):
                self.objects["ledger"] = (ledger, call_dates)
                return True

            def concall_call_dates(self):
                return {("ABC", "2026-09-30", "earnings"): "2026-11-06"}

            def calls_with_highlights(self):
                return [["ABC", "2026-11-12"]]

            def put_read_calls_object(self, rows):
                self.objects["index"] = rows
                return True

        repo = Repo([{"symbol": "ABC", "call_date": "2026-11-12", "highlights": [HIGHLIGHT]}], [])
        worker.publish(repo, ["ABC"])
        self.assertEqual(repo.objects["ABC"][0]["call_date"], "2026-11-06")
        ledger, dates = repo.objects["ledger"]
        self.assertEqual((dates, ledger[0]["first_call"], ledger[0]["checks"][0]["call_date"]),
                         (["2026-11-06"], "2026-11-06", "2026-11-06"))
        self.assertEqual(repo.objects["index"], [["ABC", "2026-11-06"]])
        self.assertEqual(entry["first_call"], "2026-11-12", "the stored ledger is left as it is")


class WorkflowTests(unittest.TestCase):
    def test_storing_transcripts_starts_the_reading_of_their_highlights(self):
        # HFCL, 21 Dec 2026: the hourly trigger alone started it, and when that stopped no call was read.
        folder = Path(__file__).resolve().parents[1] / ".github" / "workflows"
        jobs = yaml.safe_load((folder / "transcript-sentiment.yml").read_text())["jobs"]
        job = jobs["start-highlights"]
        self.assertEqual(job["needs"], "collect-and-analyze", "the feed's call dates are published first")
        self.assertEqual(job["permissions"], {"actions": "write"})
        command = job["steps"][0]["run"]
        self.assertIn("gh workflow run commitments.yml", command)
        # YAML reads the key `on` as true.
        inputs = yaml.safe_load((folder / "commitments.yml").read_text())[True]["workflow_dispatch"]["inputs"]
        sent = {part.split("=")[0] for part in command.split(" -f ")[1:]}
        self.assertLessEqual(sent, set(inputs))
