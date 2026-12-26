"""The social posts: a story holds only what the exchange gave, a caption fits, and Buffer only ever gets drafts."""

import tempfile
import unittest
from datetime import date
from pathlib import Path

import pymupdf

from tools.buffer_draft import caption_for, draft_input, our_channels, save_drafts, x_length
from tools.build_reel import filing_page
from tools.reel_data import flows_story, grouped, ipo_story
from tools.reel_filing import amount_quote, due_month, filing_story, order_figures, quoted_words, ranked, winner


def order(symbol, at, value, **extra):
    return {"symbol": symbol, "announced_at": f"2026-12-{at}+05:30", "event": "order_win", "category": "orders", "value": value,
            "title": f"₹{value:,.0f} cr (9.0% of market cap) · Won order for cables", "url": f"https://x/{symbol}{at[:2]}.pdf", **extra}


class RankTests(unittest.TestCase):
    CAPS = {"AAA": 1e11, "BBB": 1e11, "CCC": 1e11}  # Rs 10,000 cr each: 1% is Rs 100 cr

    def picked(self, rows, day):
        return [r["symbol"] for r in ranked(rows, self.CAPS, day)]

    def test_largest_against_the_company_since_the_last_evening_run(self):
        rows = [order("AAA", "17T10:00:00", 300), order("BBB", "16T21:00:00", 500), order("CCC", "17T21:00:00", 900),
                order("CCC", "17T11:00:00", 99), order("ZZZ", "17T11:00:00", 5000), order("AAA", "17T12:00:00", 800, event="penalty")]
        self.assertEqual(self.picked(rows, date(2026, 12, 17)), ["BBB", "AAA"])

    def test_monday_looks_back_to_friday_evening(self):
        self.assertEqual(self.picked([order("AAA", "19T10:00:00", 300)], date(2026, 12, 21)), ["AAA"])

    def test_a_company_shown_rests_a_week(self):
        rows = [order("AAA", "15T10:00:00", 300), order("AAA", "17T10:00:00", 900), order("BBB", "17T10:00:00", 200), order("AAA", "22T10:00:00", 400)]
        self.assertEqual(self.picked(rows, date(2026, 12, 17)), ["BBB"])
        self.assertEqual(self.picked(rows, date(2026, 12, 22)), ["AAA"])

    def test_an_order_filed_again_is_not_news(self):
        rows = [order("AAA", "02T10:00:00", 285), order("AAA", "17T10:00:00", 284.93)]
        self.assertEqual(self.picked(rows, date(2026, 12, 17)), [])


class QuoteTests(unittest.TestCase):
    def quote(self, text, value, form=""):
        found = amount_quote(text.split(), order_figures(value, form))
        return found and found[1]

    def test_the_words_up_to_the_amount(self):
        self.assertEqual(self.quote("Dear Sir, We won it. The total value of these orders is Rs. 1,481 crore (approx).", 1481),
                         ["“The total value of these", "orders is", "Rs. 1,481 crore”"])

    def test_a_sentence_before_a_headline_and_a_cut_one_is_marked(self):
        text = "ACME Bags Order Worth ₹2,200 Crore Today. The company has now secured a very prestigious order valued at approx. ₹2,200 crore"
        self.assertEqual(self.quote(text, 2200), ["“…a very prestigious order", "valued at approx.", "₹2,200 crore”"])

    def test_the_foreign_figure_the_form_gives(self):
        self.assertEqual(self.quote("Their value is ~USD 108 million in all", 1002.9, "BroadConsideration: Approximately USD 108 million"),
                         ["“Their value is", "~USD 108 million”"])
        self.assertIsNone(self.quote("Their value is ~USD 109 million in all", 1002.9, "BroadConsideration: Approximately USD 108 million"))

    def test_money_the_company_pays_is_not_an_order(self):
        self.assertIsNone(self.quote("awarded at an upfront premium of ₹1,500 crore for thirty years", 1500))

    def test_no_amount_no_quote(self):
        self.assertIsNone(self.quote("The company won an order of Rs. 90 crore", 1500))

    def test_who_won(self):
        self.assertEqual(winner("Tubular LLC, the US subsidiary of the Company, has secured an order"), "Order won by a subsidiary")
        self.assertEqual(winner("the Company, along with its Swedish subsidiary, LMG, has secured new orders"), "Order win")
        self.assertEqual(winner("the Company has received an order"), "Order win")

    def test_a_delivery_month_only_when_the_filing_names_one(self):
        filed = date(2026, 12, 24)
        self.assertEqual(due_month("deliveries scheduled up to June 2027. Up to June 2027", filed),
                         ("June 2027", ["Dec", "Jan", "Feb", "Mar", "Apr", "May", "Jun"]))
        self.assertEqual(due_month("with completion by October 2027", filed)[1], ["Dec", "Feb", "Apr", "Jun", "Aug", "Oct"])
        for text in ("24 months from signing", "until December 2032", "up to June 2027 and up to May 2027", "Yet to be decided"):
            self.assertIsNone(due_month(text, filed), text)


class FilingStoryTests(unittest.TestCase):
    BODY = ("The total value of these orders", "is Rs. 300 crore only.")

    def story(self, body=BODY, sign="Yours faithfully,", at=300):
        with tempfile.TemporaryDirectory() as folder:
            pdf, image = Path(folder) / "f.pdf", Path(folder) / "p.png"
            with pymupdf.open() as document:
                page = document.new_page()
                for n, line in enumerate(body):
                    page.insert_text((40, 100 + 14 * n), line)
                page.insert_text((40, at), sign)
                page.insert_text((40, at + 30), "A Person")
                document.save(pdf)
            story = filing_story([order("AAA", "17T10:00:00", 300)], {"AAA": 1e11}, date(2026, 12, 17),
                                 name_of=lambda s: "Acme", fetch=lambda url: pdf, read_that_day=lambda day: 433)
            page = story and filing_page(pdf, story["source"]["page"], quoted_words(story["quote"]), image)
            return story, page

    def test_a_story_and_its_page_cut_above_the_signature(self):
        story, page = self.story()
        self.assertEqual(story["quote"], ["“The total value of these", "orders is", "Rs. 300 crore”"])
        self.assertEqual((story["amount"], story["event"], story["count"]), ("₹300 cr", "Order win", "1 of 433 filings that day."))
        self.assertIn("Acme: won order for cables, worth ₹300 cr.", story["caption"])
        self.assertLess(page["size"][1], 300)
        self.assertEqual(len(page["marks"]), 2)
        self.assertLessEqual(x_length(caption_for("twitter", story["caption"], story["tags"])), 280)

    def test_an_order_that_is_not_firm_is_passed_over(self):
        self.assertIsNone(self.story(body=(*self.BODY, "This is a non-binding mandate."))[0])

    def test_words_under_a_signature_are_not_shown(self):
        self.assertIsNone(self.story(at=80)[0])

    def test_words_the_filing_does_not_carry_stop_the_build(self):
        with tempfile.TemporaryDirectory() as folder:
            pdf = Path(folder) / "f.pdf"
            with pymupdf.open() as document:
                document.new_page().insert_text((40, 100), "The value is USD 108 million.")
                document.save(pdf)
            with self.assertRaises(ValueError):
                filing_page(pdf, 0, "USD 109 million", Path(folder) / "p.png")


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
