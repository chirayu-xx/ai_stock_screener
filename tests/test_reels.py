"""The social posts: a story holds only what the exchange gave, a caption fits, and Buffer only ever gets drafts."""

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

import pymupdf

from tools.buffer_draft import caption_for, draft_input, our_channels, save_drafts, x_length
from tools.build_reel import REELS, filing_page, quoted_words
from tools.reel_data import flows_story, grouped, ipo_story


class FilingPageTests(unittest.TestCase):
    def page(self, quote, cut="Yours faithfully"):
        with tempfile.TemporaryDirectory() as folder:
            pdf, image = Path(folder) / "f.pdf", Path(folder) / "p.png"
            with pymupdf.open() as document:
                page = document.new_page()
                page.insert_text((40, 100), "The value of these orders is USD 108 million.")
                page.insert_text((40, 300), "Yours faithfully,")
                page.insert_text((40, 330), "A Person")
                document.save(pdf)
            return filing_page(pdf, quote, cut, image)

    def test_the_quote_is_marked_and_the_signature_cut_off(self):
        page = self.page(quoted_words(["“The value of", "these orders", "is USD 108 million”"]))
        self.assertEqual(len(page["marks"]), 1)
        self.assertLess(page["size"][1], 300)

    def test_words_the_filing_does_not_carry_stop_the_build(self):
        for quote in ("USD 109 million", "A Person"):
            with self.assertRaises(ValueError):
                self.page(quote)

    def test_a_page_whose_signature_cannot_be_found_stops_the_build(self):
        with self.assertRaises(ValueError):
            self.page("USD 108 million", cut="Thanking you")


class IpoStoryTests(unittest.TestCase):
    DAY = date(2026, 12, 30)
    ISSUE = {"board": "Mainboard", "close_date": "2026-12-30", "company": "Oswal Cables Limited", "symbol": "OSWALCABLE",
             "price_low": 100.0, "price_high": 106.0, "lot_size": 141, "issue_size": 4_350_000_000.0}

    def test_the_mainboard_issues_closing_that_day_largest_first(self):
        story = ipo_story([
            self.ISSUE,
            {**self.ISSUE, "company": "Big (India) Limited", "issue_size": 9e9},
            {**self.ISSUE, "board": "SME"},
            {**self.ISSUE, "close_date": "2026-12-31"},
        ], self.DAY)
        self.assertEqual(story["headline"], "2 mainboard IPOs close today.")
        self.assertEqual([i["name"] for i in story["ipos"]], ["Big", "Oswal Cables"])
        self.assertEqual(story["ipos"][1], {"name": "Oswal Cables", "band": "₹100–106", "lot": "₹14,946", "shares": "141 shares", "size": "₹435 cr"})
        self.assertEqual(story["tags"], ["Big", "OswalCables", "IPO", "NSE"])

    def test_a_figure_not_given_is_left_out(self):
        story = ipo_story([{**self.ISSUE, "lot_size": None, "issue_size": None}], self.DAY)
        self.assertEqual(story["ipos"], [{"name": "Oswal Cables", "band": "₹100–106"}])
        self.assertEqual(story["headline"], "1 mainboard IPO closes today.")

    def test_a_crowded_day_shows_four_and_names_all(self):
        story = ipo_story([{**self.ISSUE, "company": f"Company {n} Limited"} for n in range(6)], self.DAY)
        self.assertEqual((len(story["ipos"]), story["headline"]), (4, "6 mainboard IPOs close today."))
        self.assertIn("Company 5", story["caption"])

    def test_no_issue_no_story(self):
        self.assertIsNone(ipo_story([self.ISSUE], date(2026, 12, 29)))

    def test_the_days_before_a_month_begins_keep_their_own_month(self):
        story = ipo_story([{**self.ISSUE, "close_date": "2027-01-01"}], date(2027, 1, 1))
        self.assertEqual(story["gone"], [{"day": "30", "month": "December"}, {"day": "31", "month": "December"}])


class FlowsStoryTests(unittest.TestCase):
    DAY = date(2026, 12, 24)
    ROWS = [{"session_date": day, "category": who, "net_value": net} for day, who, net in (
        ("2026-11-30", "FII", 9999.0), ("2026-12-23", "FII", 14.0), ("2026-12-24", "FII", -1855.15), ("2026-12-24", "DII", 2211.2))]

    def deals(self, until="2026-12-24"):
        return {"until": until, "bought": [], "sold": [
            {"symbol": "M&M", "company": "Mahindra & Mahindra Limited", "net": -186.25}, {"symbol": "TITAN", "company": None, "net": -52.0}]}

    def test_the_day_the_month_and_only_the_big_deals(self):
        story = flows_story(self.ROWS, self.deals(), self.DAY)
        self.assertEqual([(f["net"], f["month"]) for f in story["flows"]], [("−₹1,855 cr", "−₹1,841 cr"), ("+₹2,211 cr", "+₹2,211 cr")])
        self.assertEqual([d["name"] for d in story["deals"]], ["Mahindra & Mahindra"])
        self.assertEqual(story["tags"], ["FII", "DII", "NSE", "Nifty", "MM"])
        self.assertIn("FIIs net sold ₹1,855 cr and DIIs net bought ₹2,211 cr", story["caption"])

    def test_an_older_sessions_deals_are_left_out(self):
        self.assertEqual(flows_story(self.ROWS, self.deals("2026-12-23"), self.DAY)["deals"], [])

    def test_no_story_until_both_figures_are_in(self):
        self.assertIsNone(flows_story(self.ROWS, None, date(2026, 12, 23)))
        self.assertIsNone(flows_story(self.ROWS, None, date(2026, 12, 25)))

    def test_indian_grouping(self):
        self.assertEqual([grouped(n) for n in (7, 999, 1000, 123456, -12345678.4)], ["7", "999", "1,000", "1,23,456", "1,23,45,678"])


class CaptionTests(unittest.TestCase):
    TAGS = ["A1", "B2", "C3", "D4", "E5", "F6"]

    def test_instagram_takes_five_hashtags(self):
        self.assertTrue(caption_for("instagram", "Lead", self.TAGS).endswith("\n\n#A1 #B2 #C3 #D4 #E5"))

    def test_x_drops_hashtags_then_the_detail(self):
        self.assertEqual(caption_for("twitter", "Lead", self.TAGS), "Lead\n\n#A1 #B2 #C3 #D4 #E5 #F6")
        tight = caption_for("twitter", "Lead\n\n" + "x" * 255 + "\n\nSource", self.TAGS)
        self.assertTrue(tight.endswith("#A1 #B2") and "xxx" in tight)
        self.assertNotIn("xxx", caption_for("twitter", "Lead\n\n" + "x" * 270 + "\n\nSource", self.TAGS))
        with self.assertRaises(ValueError):
            caption_for("twitter", "x" * 281, self.TAGS)

    def test_a_rupee_sign_counts_twice_on_x(self):
        self.assertEqual(x_length("₹1–2"), 5)

    def test_every_kept_story_fits_x(self):
        for path in (REELS / "data").glob("filing-*.json"):
            story = json.loads(path.read_text(encoding="utf-8"))
            self.assertLessEqual(x_length(caption_for("twitter", story["caption"], story["tags"])), 280, path.name)


class BufferDraftTests(unittest.TestCase):
    X = {"id": "x", "name": "cupel_research", "service": "twitter", "type": "profile"}
    INSTAGRAM = {"id": "i", "name": "cupel_research", "service": "instagram", "type": "business"}
    STORY = {"caption": "c", "tags": ["NSE"]}

    class Fake:
        def __init__(self, refuse=False):
            self.refuse, self.posts = refuse, {}

        def query(self, query, variables=None):
            if "organizations" in query:
                return {"account": {"organizations": [{"id": "o"}]}}
            if "channels(" in query:
                return {"channels": [BufferDraftTests.X, BufferDraftTests.INSTAGRAM]}
            if self.refuse:
                return {"createPost": {"message": "no"}}
            self.posts[variables["input"]["channelId"]] = variables["input"]
            return {"createPost": {"post": {"id": "p"}}}

        def upload(self, file, organization):
            return file.name

    def test_the_reel_goes_to_instagram_alone_and_x_gets_the_card(self):
        buffer = self.Fake()
        self.assertEqual(save_drafts(buffer, self.STORY, Path("card.png"), Path("reel.mp4")), ["twitter", "instagram"])
        self.assertEqual(buffer.posts["x"]["assets"], [{"image": {"id": "card.png"}}])
        self.assertEqual(buffer.posts["i"]["assets"][0]["video"]["id"], "reel.mp4")
        self.assertEqual(buffer.posts["i"]["metadata"]["instagram"]["type"], "reel")
        self.assertTrue(all(post["saveToDraft"] is True for post in buffer.posts.values()))

    def test_a_story_with_no_reel_is_a_card_on_both(self):
        buffer = self.Fake()
        save_drafts(buffer, self.STORY, Path("card.png"))
        self.assertEqual({post["assets"][0]["image"]["id"] for post in buffer.posts.values()}, {"card.png"})
        self.assertEqual(buffer.posts["i"]["metadata"]["instagram"]["type"], "post")
        self.assertTrue(all(post["saveToDraft"] is True for post in buffer.posts.values()))

    def test_a_personal_instagram_account_gets_a_reminder(self):
        asset = {"image": {"id": "a"}}
        self.assertEqual(draft_input({**self.INSTAGRAM, "type": "profile"}, self.STORY, asset)["schedulingType"], "notification")
        for channel in (self.INSTAGRAM, self.X):
            self.assertEqual(draft_input(channel, self.STORY, asset)["schedulingType"], "automatic")

    def test_only_our_own_x_and_instagram_are_used(self):
        others = [{**self.X, "name": "someone_else"}, {**self.X, "service": "linkedin"}]
        self.assertEqual(our_channels([self.X, self.INSTAGRAM, *others]), [self.X, self.INSTAGRAM])

    def test_a_refused_draft_is_an_error(self):
        with self.assertRaisesRegex(RuntimeError, "refused the twitter draft: no"):
            save_drafts(self.Fake(refuse=True), self.STORY, Path("card.png"))


if __name__ == "__main__":
    unittest.main()
