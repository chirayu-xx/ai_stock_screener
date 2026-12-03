import unittest

from transcripts.collector import discover_nse_announcements, filing_payload, is_earnings_transcript


class TranscriptCollectorTests(unittest.TestCase):
    def test_accepts_earnings_call_transcript(self):
        self.assertTrue(is_earnings_transcript({"desc": "Conference Call Transcript", "attchmntText": "Q1 results"}))

    def test_rejects_agm_transcript(self):
        self.assertFalse(is_earnings_transcript({"desc": "AGM transcript", "attchmntText": ""}))

    def test_rejects_non_transcript(self):
        self.assertFalse(is_earnings_transcript({"desc": "Investor presentation", "attchmntText": ""}))

    def test_discovery_keeps_the_window_newest_first(self):
        asked = []

        def loader(start, end):
            asked.append((end - start).days)
            return [
                {"desc": "Earnings call transcript", "attchmntText": "", "an_dt": "02-Dec-2026 10:00:00"},
                {"desc": "Earnings call transcript", "attchmntText": "", "an_dt": "03-Dec-2026 10:00:00"},
                {"desc": "Outcome of Board Meeting", "attchmntText": "", "an_dt": "03-Dec-2026 11:00:00"},
            ]

        records = discover_nse_announcements(7, is_earnings_transcript, loader=loader)
        self.assertEqual([r["an_dt"] for r in records], ["03-Dec-2026 10:00:00", "02-Dec-2026 10:00:00"])
        self.assertEqual(asked, [7])

    def test_filing_payload_preserves_iso_announcement_datetime(self):
        payload = filing_payload({
            "seq_id": "123",
            "symbol": "EXPLEOSOL",
            "an_dt": "2026-05-20T17:30:00+05:30",
        })

        self.assertEqual(payload["announcement_date"], "2026-05-20T17:30:00+05:30")


if __name__ == "__main__":
    unittest.main()
