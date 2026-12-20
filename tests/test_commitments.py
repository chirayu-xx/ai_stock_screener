"""Commitments ledger: the rules decided in code, not by the model."""

import unittest
from datetime import date

from sentiment.commitments import (
    apply_call,
    check_status,
    due_end,
    extract_messages,
    ledger_matches,
    match_messages,
    parse_matches,
    verify_extraction,
)


def item(title, due=None, stated="stated", value=None, quote="we will commission the plant soon"):
    return {
        "type": "capacity", "title": title, "metric": None, "value_low": value, "value_high": value,
        "unit": None, "due": due, "spend_cr": None, "stated_status": stated, "quote": quote,
    }


class DueTests(unittest.TestCase):
    def test_periods_order_by_their_last_day(self):
        self.assertEqual(due_end("Q3 FY27"), date(2026, 12, 31))
        self.assertEqual(due_end("Q4 FY27"), date(2027, 3, 31))
        self.assertEqual(due_end("H1 FY28"), date(2027, 9, 30))
        self.assertEqual(due_end("FY28"), date(2028, 3, 31))
        self.assertEqual(due_end("by 2030"), date(2030, 3, 31))

    def test_a_bare_year_is_the_fiscal_year_it_ends(self):
        self.assertEqual(check_status("stated", "FY30", "2030", is_new=False), "mentioned")

    def test_calendar_dates_end_when_they_say(self):
        # "December 2026" was read as March 2026: a plant due this month showed as past due (20 Dec 2026).
        for text, end in (
            ("December 2026", date(2026, 12, 31)), ("July-August 2026", date(2026, 8, 31)), ("Feb 2028", date(2028, 2, 29)),
            ("CY2027", date(2027, 12, 31)), ("CY28", date(2028, 12, 31)), ("Q1 CY2027", date(2027, 3, 31)),
            ("H1 CY27", date(2027, 6, 30)), ("2027", date(2027, 3, 31)), ("2026", date(2026, 12, 31)),
        ):
            self.assertEqual(due_end(text, "2026-11-06"), end, text)
        for text in ("Q2 2027", "2029-2031", "FY29-30"):
            self.assertIsNone(due_end(text, "2026-11-06"), text)

    def test_a_calendar_date_restated_is_not_a_moved_one(self):
        self.assertEqual(
            check_status("stated", "Q3 FY27", "December 2026", is_new=False, said="2026-11-06"), "mentioned")

    def test_no_period_is_none(self):
        for text in (None, "", "soon", "next year"):
            self.assertIsNone(due_end(text))


class StatusTests(unittest.TestCase):
    def test_what_management_says_wins(self):
        self.assertEqual(check_status("done", "FY27", "FY28", is_new=False), "done")
        self.assertEqual(check_status("dropped", None, None, is_new=True), "dropped")

    def test_a_moved_date_decides_a_plain_restatement(self):
        self.assertEqual(check_status("stated", "Q3 FY27", "Q1 FY28", is_new=False), "delayed")
        self.assertEqual(check_status("on_track", "FY28", "FY27", is_new=False), "ahead")
        self.assertEqual(check_status("on_track", "FY27", "FY28", is_new=False), "delayed")

    def test_on_track_needs_managements_word_a_repetition_is_only_mentioned(self):
        self.assertEqual(check_status("on_track", "FY28", "FY28", is_new=False), "on_track")
        self.assertEqual(check_status("stated", "FY28", "FY28", is_new=False), "mentioned")
        self.assertEqual(check_status("stated", "FY28", None, is_new=False), "mentioned")

    def test_first_heard_is_new(self):
        self.assertEqual(check_status("on_track", None, "FY28", is_new=True), "new")


class LedgerTests(unittest.TestCase):
    def test_a_match_updates_the_entry_and_keeps_its_history(self):
        ledger = apply_call([], {"call_date": "2026-05-20"}, [item("Pune plant", "Q3 FY27")], {}, "ABC")
        ledger = apply_call(
            ledger, {"call_date": "2026-08-20"}, [item("The Pune facility", "Q1 FY28")], {1: "ABC-1"}, "ABC"
        )
        self.assertEqual(len(ledger), 1)
        entry = ledger[0]
        self.assertEqual(entry["status"], "delayed")
        self.assertEqual((entry["first_due"], entry["due"]), ("Q3 FY27", "Q1 FY28"))
        self.assertEqual([c["status"] for c in entry["checks"]], ["new", "delayed"])

    def test_two_calls_without_a_word_is_silent_only_for_a_dated_commitment(self):
        ledger = apply_call(
            [], {"call_date": "2026-05-20"},
            [item("Pune plant", "FY28"), item("Explore exports"), item("ROCE of 30%", value=30)], {}, "ABC",
        )
        for day in ("2026-08-20", "2026-11-20"):
            ledger = apply_call(ledger, {"call_date": day}, [], {}, "ABC")
        self.assertEqual([e["status"] for e in ledger], ["silent", "new", "new"])

    def test_one_sentence_offered_for_several_items_is_only_a_mention(self):
        ledger = apply_call(
            [], {"call_date": "2026-05-20"}, [item("Dredging revenue FY27", "FY27"), item("Dredging FY28", "FY28")], {}, "ABC"
        )
        general = "the third and fourth quarter shall see a phenomenal jump in revenue"
        ledger = apply_call(
            ledger, {"call_date": "2026-08-20"},
            [item("Dredging revenue FY27", "FY27", "on_track", quote=general), item("Dredging FY28", "FY28", "on_track", quote=general)],
            {1: "ABC-1", 2: "ABC-2"}, "ABC",
        )
        self.assertEqual([e["status"] for e in ledger], ["mentioned", "mentioned"])

    def test_done_on_first_hearing_is_a_result_and_is_not_kept(self):
        ledger = apply_call([], {"call_date": "2026-05-20"}, [item("Added 4.2 million homes", stated="done")], {}, "ABC")
        self.assertEqual(ledger, [])

    def test_a_closed_entry_does_not_go_silent(self):
        ledger = apply_call([], {"call_date": "2026-05-20"}, [item("Pune plant", "FY27")], {}, "ABC")
        ledger = apply_call(ledger, {"call_date": "2026-06-20"}, [item("Pune plant", "FY27", "done")], {1: "ABC-1"}, "ABC")
        for day in ("2026-08-20", "2026-11-20"):
            ledger = apply_call(ledger, {"call_date": day}, [], {}, "ABC")
        self.assertEqual(ledger[0]["status"], "done")


class MatchTests(unittest.TestCase):
    ledger = [{"id": "ABC-1", "title": "Pune plant", "type": "capacity", "due": "FY28"}]

    def test_unknown_ids_and_missing_items_are_unmatched(self):
        reply = {"matches": [{"item": 1, "ledger_id": "ABC-1"}, {"item": 2, "ledger_id": "XYZ-9"}, {"item": 9, "ledger_id": "ABC-1"}]}
        self.assertEqual(parse_matches(reply, self.ledger, 3), {1: "ABC-1", 2: None, 3: None})

    def test_a_reading_given_the_ledger_is_checked_like_a_match(self):
        commitments = [dict(item("Pune facility"), ledger_id="ABC-1"), dict(item("New line"), ledger_id="ABC-7")]
        self.assertEqual(ledger_matches(commitments, self.ledger), {1: "ABC-1", 2: None})
        text = extract_messages("Abc Ltd", "ABC", "2026-08-20", "transcript", self.ledger)[1]["content"]
        self.assertIn("Ledger from earlier calls:\nABC-1: Pune plant", text)
        self.assertNotIn("Ledger", extract_messages("Abc Ltd", "ABC", "2026-08-20", "transcript")[1]["content"])

    def test_the_request_carries_no_transcript(self):
        text = match_messages(self.ledger, [item("Pune facility")])[1]["content"]
        self.assertIn("ABC-1: Pune plant", text)
        self.assertIn("1. Pune facility", text)


class HighlightToneTests(unittest.TestCase):
    def test_every_highlight_is_asked_for_a_tone(self):
        from sentiment.commitments import EXTRACT_PROMPT, EXTRACT_SCHEMA, TONES

        highlight = EXTRACT_SCHEMA["properties"]["highlights"]["items"]
        self.assertIn("tone", highlight["required"])
        self.assertEqual(highlight["properties"]["tone"]["enum"], list(TONES))
        self.assertIn('- tone: "positive"', EXTRACT_PROMPT)


class VerifyTests(unittest.TestCase):
    def test_an_item_whose_quote_is_not_in_the_call_is_dropped(self):
        transcript = "Management: We will commission the plant soon, in the third quarter."
        extraction = {
            "commitments": [item("Pune plant"), item("Made up", quote="we will build ten new plants")],
            "highlights": [{"quote": "commission the plant soon in the", "caption": "x", "tag": "Capacity"}],
        }
        kept, dropped = verify_extraction(extraction, transcript)
        self.assertEqual([c["title"] for c in kept["commitments"]], ["Pune plant"])
        self.assertEqual((len(kept["highlights"]), dropped), (1, 1))


if __name__ == "__main__":
    unittest.main()
