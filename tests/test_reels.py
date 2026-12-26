"""The reels: a quote must be in its filing, a caption must fit X, and Buffer only ever gets drafts."""

import json
import tempfile
import unittest
from pathlib import Path

import pymupdf

from tools.buffer_draft import draft_input, our_channels, save_drafts
from tools.build_reel import REELS, filing_page, quoted_words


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


class DataTests(unittest.TestCase):
    def test_every_caption_fits_x(self):
        files = sorted((REELS / "data").glob("*.json"))
        self.assertTrue(files)
        for path in files:
            self.assertLessEqual(len(json.loads(path.read_text(encoding="utf-8"))["caption"]), 280, path.name)


class BufferDraftTests(unittest.TestCase):
    X = {"id": "x", "name": "cupel_research", "service": "twitter", "type": "profile"}
    INSTAGRAM = {"id": "i", "name": "cupel_research", "service": "instagram", "type": "business"}

    def test_every_post_is_a_draft(self):
        for channel in (self.X, self.INSTAGRAM, {**self.INSTAGRAM, "type": "profile"}):
            self.assertIs(draft_input(channel, "c", "a")["saveToDraft"], True)

    def test_instagram_gets_a_reel_and_a_personal_account_a_reminder(self):
        post = draft_input(self.INSTAGRAM, "c", "a")
        self.assertEqual((post["metadata"]["instagram"]["type"], post["schedulingType"]), ("reel", "automatic"))
        self.assertEqual(draft_input({**self.INSTAGRAM, "type": "profile"}, "c", "a")["schedulingType"], "notification")
        self.assertEqual(draft_input(self.X, "c", "a")["schedulingType"], "automatic")

    def test_only_our_own_x_and_instagram_are_used(self):
        others = [{**self.X, "name": "someone_else"}, {**self.X, "service": "linkedin"}]
        self.assertEqual(our_channels([self.X, self.INSTAGRAM, *others]), [self.X, self.INSTAGRAM])

    def test_a_refused_draft_is_an_error(self):
        class Refusing:
            def query(self, query, variables=None):
                if "organizations" in query:
                    return {"account": {"organizations": [{"id": "o"}]}}
                if "channels(" in query:
                    return {"channels": [BufferDraftTests.X]}
                return {"createPost": {"message": "no"}}

            def upload(self, video, organization):
                return "a"

        with self.assertRaisesRegex(RuntimeError, "refused the twitter draft: no"):
            save_drafts(Refusing(), Path("v.mp4"), "c")


if __name__ == "__main__":
    unittest.main()
