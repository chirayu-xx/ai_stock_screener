"""OpenRouter batches: the request lines, reading results, and the commitments trial's rounds."""

import json
import tempfile
import unittest
from pathlib import Path

from sentiment.llm_batch import BatchFailed, BatchPending, batch_line, parsed_rows, read_rows, submit
from sentiment.llm_provider import Provider
from sentiment.outlook import ExtractionError
from tools.commitments_trial import read_in_batches

OPENROUTER = Provider("openrouter", "https://openrouter.ai/api/v1/chat/completions", "key", "z-ai/glm-5.3-flash")


class Reply:
    def __init__(self, status, body=None):
        self.status_code, self._body, self.text = status, body or {}, json.dumps(body or {})

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def completion(reply):
    return {"status_code": 200, "body": {"choices": [{"message": {"content": json.dumps(reply)}}],
                                          "usage": {"prompt_tokens": 10, "completion_tokens": 5}}}


class LineTests(unittest.TestCase):
    def test_a_line_drops_the_model_and_the_routing_batch_refuses(self):
        line = batch_line("7", {"model": "m", "provider": {"sort": "price"}, "messages": [], "temperature": 0})
        self.assertEqual(line, {"custom_id": "7", "body": {"messages": [], "temperature": 0}})


class SubmitTests(unittest.TestCase):
    def test_a_pinned_provider_goes_before_the_requests_and_never_falls_back(self):
        sent = []

        class Session:
            def post(self, url, json=None, **kwargs):
                sent.append(json)
                return Reply(202, {"id": "b1"})
        submit(Session(), OPENROUTER, [batch_line(1, {})], only="sail-research")
        submit(Session(), OPENROUTER, [batch_line(1, {})])
        self.assertEqual(list(sent[0]), ["endpoint", "model", "provider", "requests"])
        self.assertEqual(sent[0]["provider"], {"only": ["sail-research"], "allow_fallbacks": False})
        self.assertNotIn("provider", sent[1])


class ReadTests(unittest.TestCase):
    def test_a_running_batch_is_pending(self):
        class Session:
            def get(self, url, **kwargs):
                return Reply(409)
        with self.assertRaises(BatchPending):
            read_rows(Session(), OPENROUTER, "b1")

    def test_pages_are_followed_to_the_end(self):
        pages = [{"data": [{"custom_id": "1"}], "has_more": True, "next_cursor": "c"},
                 {"data": [{"custom_id": "2"}], "has_more": False, "next_cursor": None}]

        class Session:
            def get(self, url, params=None, **kwargs):
                return Reply(200, pages[1] if params.get("cursor") == "c" else pages[0])
        self.assertEqual([row["custom_id"] for row in read_rows(Session(), OPENROUTER, "b1")], ["1", "2"])

    def test_an_empty_failed_batch_says_why(self):
        class Session:
            def get(self, url, **kwargs):
                if url.endswith("/results"):
                    return Reply(200, {"data": [], "has_more": False})
                return Reply(200, {"status": "expired", "error": None})
        with self.assertRaisesRegex(BatchFailed, "expired"):
            read_rows(Session(), OPENROUTER, "b1")

    def test_rows_parse_or_carry_their_error(self):
        rows = [{"custom_id": "1", "response": completion({"a": 1}), "error": None},
                {"custom_id": "2", "response": None, "error": {"message": "overloaded"}}]
        parsed = parsed_rows(rows)
        self.assertEqual(parsed["1"][0], {"a": 1})
        self.assertIsInstance(parsed["2"], ExtractionError)


class RoundTests(unittest.TestCase):
    def test_each_round_is_one_batch_and_carries_the_ledger_so_far(self):
        quote = "We will build the Pune plant by FY27."
        reading = {"commitments": [{"ledger_id": None, "type": "capacity", "title": "Pune plant", "metric": None,
                                    "value_low": None, "value_high": None, "unit": None, "due": "FY27",
                                    "spend_cr": None, "stated_status": "stated", "quote": quote}],
                   "highlights": []}
        calls = {"ABC": [{"id": 1, "call_date": "2026-05-01", "text": quote},
                         {"id": 2, "call_date": "2026-08-01", "text": quote}],
                 "XYZ": [{"id": 3, "call_date": "2026-05-02", "text": quote}]}
        submitted = []

        class Session:
            def post(self, url, json=None, **kwargs):
                submitted.append(json)
                return Reply(202, {"id": f"b{len(submitted)}"})

            def get(self, url, **kwargs):
                lines = submitted[-1]["requests"]
                rows = [{"custom_id": line["custom_id"], "response": completion(reading), "error": None}
                        for line in lines]
                return Reply(200, {"data": rows, "has_more": False})

        with tempfile.TemporaryDirectory() as out:
            read_in_batches(Session(), OPENROUTER, Path(out), calls, sleep=lambda _: None)
            self.assertEqual([[line["custom_id"] for line in batch["requests"]] for batch in submitted],
                             [["1", "3"], ["2"]])
            self.assertEqual(submitted[0]["model"], "z-ai/glm-5.3-flash")
            second_prompt = submitted[1]["requests"][0]["body"]["messages"][-1]["content"]
            self.assertIn("ABC-1: Pune plant", second_prompt)
            self.assertEqual(list((Path(out) / "batch").glob("*.json")), [])  # read, so no batch left pending
            # Everything kept: a rerun sends nothing.
            read_in_batches(Session(), OPENROUTER, Path(out), calls, sleep=lambda _: None)
            self.assertEqual(len(submitted), 2)


if __name__ == "__main__":
    unittest.main()
