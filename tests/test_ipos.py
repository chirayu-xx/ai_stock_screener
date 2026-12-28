"""NSE IPOs on recorded NSE and tracker payloads (18 Nov 2026), stored in D1 (run on SQLite)."""

import json
import sqlite3
import unittest
from datetime import date
from pathlib import Path

from storage.d1_backend import D1Session
from storage.dashboard_repository import DashboardRepository
from workers import ipos

FIXTURES = Path(__file__).parent / "fixtures" / "ipos"
DDL = (Path(__file__).parent.parent / "storage" / "d1" / "ipo_issues.sql").read_text()
TODAY = date(2026, 11, 18)


def fixture(name):
    return json.loads((FIXTURES / name).read_text())


GMP_PAGE = (FIXTURES / "investorgain_gmp_18112026.html").read_text()
ISSUE_PAGE = (FIXTURES / "investorgain_issue_CRYSTALCP_19112026.html").read_text()
PAYLOADS = {
    "ipo-current-issue": fixture("current_18112026.json"),
    "all-upcoming-issues?category=ipo": fixture("upcoming_18112026.json"),
    "public-past-issues": fixture("past_18112026.json"),
    "ipo-active-category?symbol=CRYSTALCP": fixture("category_CRYSTALCP_18112026.json"),
    "ipo-active-category?symbol=VPFL": fixture("category_VPFL_18112026.json"),
    "ipo-detail?symbol=CRYSTALCP&series=EQ": fixture("detail_CRYSTALCP_18112026.json"),
    "ipo-detail?symbol=WATRANA&series=SME": fixture("detail_WATRANA_18112026.json"),
}


def fetch_from(payloads):
    def fetch(path):
        if path not in payloads:
            raise RuntimeError(f"403 {path}")
        return payloads[path]
    return fetch


class Store:
    """An R2 stand-in."""

    def __init__(self):
        self.objects = {}

    def put(self, path, body, content_type):
        self.objects[path] = json.loads(body)


def d1_repo(market="NSE"):
    db = sqlite3.connect(":memory:")
    db.executescript(DDL)

    def execute(table, sql, args):
        before = db.total_changes
        cursor = db.execute(sql, args)
        columns = [c[0] for c in cursor.description or ()]
        rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
        db.commit()
        return rows, db.total_changes - before

    repo = DashboardRepository("https://example.supabase.co", "key", market=market)
    repo.session = D1Session(execute)
    repo._r2 = Store()
    return repo, db


def rhp_lines(name):
    return [(page, [tuple(span) for span in spans]) for page, spans in fixture(name)]


def chapter_pdf(*headings):
    """A one-page RHP: the chapter's title, its opening, then each heading in bold over a plain paragraph."""
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    y = 60
    for text, font in [("SECTION II - RISK FACTORS", "tibo"),
                       ("An investment in the Equity Shares involves a high degree of risk.", "tiro")] + [
            line for n, heading in enumerate(headings, 1)
            for line in ((f"{n}. {heading}", "tibo"), ("We discuss it here.", "tiro"))]:
        page.insert_text((50, y), text, fontsize=10, fontname=font)
        y += 20
    return doc.tobytes()


def no_rhp(url):
    raise RuntimeError("404")


def run(repo, payloads=PAYLOADS, today=TODAY, page=GMP_PAGE, bars=None, rhp_pdf=no_rhp, opening_prices=lambda *_: {}):
    return ipos.run(repo, today=today, fetch=fetch_from(payloads),
                    bars=bars or (lambda day: {"VPFL": (89.3, 84.8)}), gmp_page=lambda: page, opening_prices=opening_prices,
                    issue_page=lambda path: ISSUE_PAGE if "crystal-crop" in path else "<html></html>",
                    rhp_pdf=rhp_pdf)


class ParseTests(unittest.TestCase):
    def test_issues_come_from_all_three_feeds_within_the_window(self):
        rows = ipos.parse_issues(PAYLOADS["ipo-current-issue"], PAYLOADS["all-upcoming-issues?category=ipo"],
                                 PAYLOADS["public-past-issues"], TODAY)
        self.assertEqual(rows["CRYSTALCP"], {
            "symbol": "CRYSTALCP", "company": "Crystal Crop Protection Limited", "board": "Mainboard",
            "open_date": "2026-11-18", "close_date": "2026-11-20", "price_low": 259.0, "price_high": 272.0,
            "book_shares": 12170076.0})
        self.assertEqual(rows["WATRANA"]["board"], "SME")
        self.assertEqual((rows["VPFL"]["listing_date"], rows["VPFL"]["issue_price"]), ("2026-11-09", 94.0))
        self.assertNotIn("THEJO", rows)  # listed in 2012
        self.assertFalse({row["board"] for row in rows.values()} - {"Mainboard", "SME"})  # no debt, REIT
        self.assertEqual(rows["BCSSL"]["company"], "Bombay Coated and Special Steels Limited")  # mainboard: "company"

    def test_an_issue_price_outside_its_own_band_is_not_its_own(self):
        # NSE's past feed, 8 Dec 2026: FOODLINK carried MAHACOAL's 136, AIRPRO (fixed Rs.99) SHREESIDHI's 142.
        def past(symbol, price, band):
            return {"company": symbol, "ipoStartDate": "26-NOV-2026", "ipoEndDate": "28-NOV-2026", "issuePrice": price,
                    "listingDate": "03-DEC-2026", "priceRange": band, "securityType": "Equity", "symbol": symbol}
        rows = ipos.parse_issues([], [], [past("FOODLINK", "   136", "Rs.181 to Rs.191"), past("AIRPRO", "142", "Rs.99"),
                                          past("MATANGI", "   172", "Rs.163 to Rs.172"), past("NEWCO", "-", "Rs.50 to Rs.55")],
                                 date(2026, 12, 8))
        self.assertEqual({s: rows[s]["issue_price"] for s in rows},
                         {"FOODLINK": 191.0, "AIRPRO": 99.0, "MATANGI": 172.0, "NEWCO": None})

    def test_a_later_issue_by_a_listed_company_is_not_an_ipo(self):
        # NSE's past feed, 19 Nov 2026: Ola Electric's partly-paid shares carry its 2024 IPO dates.
        later = {"company": "Ola Electric Mobility Limited", "ipoStartDate": "02-AUG-2024", "ipoEndDate": "06-AUG-2024",
                 "issuePrice": "11", "listingDate": "06-NOV-2026", "priceRange": "Rs.72 to Rs.76",
                 "securityType": "Equity", "symbol": "OLAPP"}
        stored = {**ipos.parse_issues([], [], [later], TODAY)["OLAPP"], "market": "NSE"}
        self.assertFalse(ipos._keep(stored, TODAY, 365))  # nor kept when an earlier run stored it

    def test_the_book_is_read_by_top_level_category(self):
        book = ipos.parse_book(PAYLOADS["ipo-active-category?symbol=CRYSTALCP"])
        self.assertEqual(book["subscription_total"], 1.4)
        self.assertEqual(book["subscription_as_of"], "2026-11-18T17:00:00+05:30")
        times = {c["category"]: c["times"] for c in book["subscription"]}
        self.assertEqual(times, {"QIB": 2.07, "NII": 0.75, "bNII": 0.62, "sNII": 1.03, "Retail": 1.28, "Employee": 2.91})

    def test_a_book_with_nothing_offered_is_unusable_not_zero(self):
        self.assertEqual(ipos.parse_book(PAYLOADS["ipo-active-category?symbol=VPFL"]), {})

    def test_detail_gives_lot_registrar_and_offer_document(self):
        detail = ipos.parse_detail(PAYLOADS["ipo-detail?symbol=CRYSTALCP&series=EQ"])
        self.assertEqual((detail["lot_size"], detail["face_value"]), (55, 10.0))
        self.assertEqual(detail["registrar"], "MUFG Intime India Private Limited")
        self.assertEqual(detail["rhp_url"], "https://nsearchives.nseindia.com/content/ipo/RHP_CRYSTALCP.zip")
        self.assertEqual(ipos.parse_detail(PAYLOADS["ipo-detail?symbol=WATRANA&series=SME"])["lot_size"], 600)

    def test_gmp_rows_are_read_from_the_flight_payload(self):
        rows = {row["name"]: row for row in ipos.parse_gmp(GMP_PAGE)}
        self.assertEqual(rows["Mahanadi Coalfields"], {
            "name": "Mahanadi Coalfields", "open_date": "2026-11-19", "gmp": 3.1, "gmp_pct": 2.28,
            "gmp_peak": 9.25, "gmp_as_of": "2026-11-18T19:37:00+05:30",
            "page": "/gmp/mahanadi-coalfields-ipo/2401/", "issue_size": 89811200000.0})
        self.assertEqual(rows["Crystal Crop Protection"]["issue_size"], 4554900000.0)
        self.assertEqual(ipos._issue_size("&#8377;45.6 Lakh"), 4560000.0)
        self.assertIsNone(ipos._issue_size("[.]"))
        self.assertIsNone(rows["Antala Industries"]["gmp"])  # "--": nothing quoted
        self.assertEqual(ipos.parse_gmp("<html>changed layout</html>"), [])

    def test_restated_financials_are_read_from_the_issue_page(self):
        fin = ipos.parse_financials(ISSUE_PAGE)
        self.assertEqual((fin["basis"], fin["unit"]), ("Restated Consolidated", "crore"))
        self.assertEqual(fin["periods"], ["2026-06-30", "2026-03-31", "2025-03-31", "2024-03-31"])
        rows = {row["label"]: row["values"] for row in fin["rows"]}
        self.assertEqual(rows["Total Income"], [1209.21, 3180.98, 2731.94, 2271.71])
        self.assertEqual(rows["Net Worth"][0], None)  # blank for the stub period: not reported, not zero
        self.assertNotIn("Amount in ₹ Crore", rows)
        self.assertIsNone(ipos.parse_financials("<html>no table</html>"))

    def test_competitive_strengths_are_read_from_the_issue_page(self):
        titled = ipos.parse_strengths((FIXTURES / "investorgain_issue_SIDDHIVINAYAK_20112026.html").read_text())
        self.assertEqual(len(titled), 8)
        self.assertEqual(titled[0], {
            "title": "Integrated Sugarcane Processing Infrastructure",
            "text": "An integrated manufacturing model that enables the production of multiple "
                    "sugarcane-based products and value-added derivatives."})
        plain = ipos.parse_strengths((FIXTURES / "investorgain_issue_FOODLINK_20112026.html").read_text())
        self.assertEqual([item["title"] for item in plain], [None] * 5)
        self.assertEqual(plain[-1]["text"], "Experienced promoter and professional management team with domain knowledge.")
        self.assertNotIn("Not a strength.", [item["text"] for item in plain])  # the next list is not read
        self.assertEqual(ipos.parse_strengths(ISSUE_PAGE), [])  # read, and it prints none
        self.assertIsNone(ipos.parse_strengths(None))  # not read

    def test_risk_factors_are_the_numbered_bold_headings_of_the_chapter(self):
        sme = ipos.risk_headings(rhp_lines("rhp_lines_WATRANA_19112026.json"))
        # Its numbers are plain, alone on their line; tables of "1.25" sit between; SECTION III ends it.
        self.assertEqual(len(sme), 5)
        self.assertTrue(sme[0]["title"].startswith("Our Company has availed secured borrowings"))
        self.assertIsNone(sme[0]["text"])  # one sentence
        self.assertEqual(sme[3]["text"], "Any non-compliance with applicable GST laws or other regulatory requirements "
                                         "may adversely affect our business, financial condition and results of operations.")
        mainboard = ipos.risk_headings(rhp_lines("rhp_lines_CRYSTALCP_19112026.json"))
        self.assertEqual(len(mainboard), 6)
        # "₹755.31 million" and "3.47%" are not a sentence's end; a heading's plain "." still reads as bold.
        self.assertTrue(mainboard[0]["title"].endswith("3.47% of the net worth of our Company as of June 30, 2026."))
        self.assertEqual(mainboard[4]["title"],
                         "We typically do not enter into long-term agreements with majority of our customers and distributors.")

    def test_risk_factors_are_read_from_the_pdf(self):
        pdf = chapter_pdf("We depend on one customer. Its loss would hurt us.", "Our plant is in one place.")
        self.assertEqual(ipos.parse_risk_factors(pdf), [
            {"title": "We depend on one customer.", "text": "Its loss would hurt us."},
            {"title": "Our plant is in one place.", "text": None},
        ])
        self.assertEqual(ipos.risk_headings([]), [])  # read, and no chapter found
        self.assertIsNone(ipos.parse_risk_factors(None))  # not read

    def test_website_is_read_from_the_rhp_cover(self):
        import pymupdf

        doc = pymupdf.open()
        doc.new_page().insert_text((50, 60), "Telephone: +91 22 1234; Website: www.Encube-Ethicals.co.in; E-mail: cs@x.com",
                                   fontsize=8)
        self.assertEqual(ipos.parse_website(doc.tobytes()), "encube-ethicals.co.in")
        self.assertEqual(ipos.parse_website(chapter_pdf("We depend on one customer.")), "")  # read, none named
        self.assertIsNone(ipos.parse_website(None))  # not read

    def test_an_unlisted_issue_read_before_its_website_is_read_again_for_it(self):
        repo, db = d1_repo()
        asked = []
        run(repo, rhp_pdf=lambda url: asked.append(url) or chapter_pdf("We depend on one customer."))
        db.execute("update ipo_issues set website = null")
        asked.clear()
        run(repo, rhp_pdf=lambda url: asked.append(url) or chapter_pdf("We depend on one customer."))
        listed = {symbol for (symbol,) in db.execute("select symbol from ipo_issues where listing_date is not null")}
        self.assertTrue(asked)
        self.assertFalse([url for url in asked if any(symbol in url for symbol in listed)])
        self.assertEqual({value for (value,) in db.execute(
            "select website from ipo_issues where rhp_url is not null and listing_date is null")}, {""})

    def test_gmp_matches_by_name_and_open_date(self):
        tracker = {ipos._name_key(row["name"]): row for row in ipos.parse_gmp(GMP_PAGE)}
        issue = {"company": "Mahanadi Coalfields Limited", "open_date": "2026-11-19"}
        self.assertEqual(ipos.gmp_fields(issue, tracker)["gmp"], 3.1)
        self.assertEqual(ipos.gmp_fields({**issue, "open_date": "2026-12-01"}, tracker), {})


class OpeningPriceTests(unittest.TestCase):
    def test_only_the_listing_days_own_quote_and_only_once_it_has_traded(self):
        def quote(listed="28-Dec-2026 00:00:00", asked="28-Dec-2026 11:16:52", opened=807.4):  # Anjali Labtech, 28 Dec 2026
            return {"metaData": {"open": opened, "previousClose": 539}, "secInfo": {"listingDate": listed}, "lastUpdateTime": asked}

        day = date(2026, 12, 28)
        self.assertEqual(ipos.opening_price(quote(), day), 807.4)
        for other in (quote(opened=0), quote(opened=None), quote(listed="24-Dec-2026 00:00:00"), quote(asked="24-Dec-2026 16:00:00"), {}):
            self.assertIsNone(ipos.opening_price(other, day))


class RunTests(unittest.TestCase):
    def test_a_run_stores_the_issues_and_writes_the_object(self):
        repo, db = d1_repo()
        self.assertEqual(run(repo)["issues"], db.execute("select count(*) from ipo_issues").fetchone()[0])
        rows = {row["symbol"]: row for row in repo._r2.objects["live/NSE/ipos.json"]["rows"]}
        crystal = rows["CRYSTALCP"]
        self.assertEqual((crystal["subscription_total"], crystal["lot_size"], crystal["gmp"]), (1.4, 55, 19.0))
        self.assertEqual(crystal["subscription"][0], {"category": "QIB", "offered": 3406814.0, "bid": 7042035.0, "times": 2.07})
        self.assertEqual((rows["MAHACOAL"]["gmp"], rows["WATRANA"]["gmp_peak"]), (3.1, 37.0))
        self.assertEqual((rows["VPFL"]["listing_open"], rows["VPFL"]["listing_close"]), (89.3, 84.8))
        self.assertIsNone(rows["VPFL"]["gmp"])  # a listed issue takes no grey-market figure
        self.assertFalse(set(ipos.INTERNAL) & set(crystal))
        self.assertEqual(crystal["financials"]["rows"][2]["label"], "Profit After Tax")
        self.assertIsNone(rows["MAHACOAL"]["financials"])  # its page printed no table

    def test_the_opening_price_is_stored_on_the_day_itself_and_the_bhavcopy_has_the_last_word(self):
        repo, _ = d1_repo()
        asked = []

        def opening(issues, day):
            asked.append((issues, day))
            return {"VPFL": 90.0}

        def prices():
            row = next(row for row in repo._r2.objects["live/NSE/ipos.json"]["rows"] if row["symbol"] == "VPFL")
            return row["listing_open"], row.get("listing_close")

        for _ in range(2):  # the second run has the price and does not ask again
            run(repo, today=date(2026, 11, 9), opening_prices=opening)
            self.assertEqual(prices(), (90.0, None))
        self.assertEqual([("VPFL" in dict(issues), day) for issues, day in asked[:1]], [(True, date(2026, 11, 9))])
        self.assertFalse(any("VPFL" in dict(issues) for issues, _ in asked[1:]))
        run(repo, today=date(2026, 11, 10))
        self.assertEqual(prices(), (89.3, 84.8))

    def test_strengths_are_stored_and_an_issue_page_is_read_once(self):
        repo, _ = d1_repo()
        titled = (FIXTURES / "investorgain_issue_SIDDHIVINAYAK_20112026.html").read_text()
        pages = {"crystal-crop": ISSUE_PAGE, "watrana": titled}
        asked = []

        def issue_page(path):
            asked.append(path)
            return next((page for key, page in pages.items() if key in path), "<html></html>")

        def once():
            ipos.run(repo, today=TODAY, fetch=fetch_from(PAYLOADS), opening_prices=lambda *_: {}, bars=lambda day: {"VPFL": (89.3, 84.8)},
                     gmp_page=lambda: GMP_PAGE, issue_page=issue_page, rhp_pdf=no_rhp)

        once()
        rows = {row["symbol"]: row for row in repo._r2.objects["live/NSE/ipos.json"]["rows"]}
        self.assertEqual(len(rows["WATRANA"]["strengths"]), 8)
        self.assertEqual(rows["CRYSTALCP"]["strengths"], [])  # its page prints none
        asked.clear()
        once()
        # Crystal's figures and strengths are both read; Watrana's page still lacks figures, so is asked again.
        self.assertEqual([path for path in asked if "crystal-crop" in path or "watrana" in path],
                         ["/gmp/watrana-rentals-ipo/1818/"])

    def test_risk_factors_are_read_once_and_kept_out_of_the_list_object(self):
        repo, db = d1_repo()
        pdf = chapter_pdf("We depend on one customer.")
        asked = []

        def rhp_pdf(url):
            asked.append(url)
            if "WATRANA" in url:
                raise RuntimeError("404")
            return pdf

        run(repo, rhp_pdf=rhp_pdf)
        self.assertEqual(len(asked), 2)  # the two issues whose detail names an RHP
        stored = dict(db.execute("select symbol, risk_factors from ipo_issues where risk_factors is not null").fetchall())
        self.assertEqual(json.loads(stored["CRYSTALCP"]), [{"title": "We depend on one customer.", "text": None}])
        self.assertNotIn("WATRANA", stored)  # refused: asked again next run
        self.assertEqual(repo._r2.objects["live/NSE/ipo-risks/CRYSTALCP.json"]["rows"][0]["title"],
                         "We depend on one customer.")
        self.assertFalse(any("risk_factors" in row for row in repo._r2.objects["live/NSE/ipos.json"]["rows"]))
        asked.clear()
        run(repo, rhp_pdf=rhp_pdf)
        self.assertEqual(asked, ["https://nsearchives.nseindia.com/content/ipo/RHP_WATRANA.zip"])
        asked.clear()
        ipos.run(repo, today=TODAY, fetch=fetch_from(PAYLOADS), opening_prices=lambda *_: {}, gmp_page=lambda: None, rhp_pdf=rhp_pdf,
                 bars=lambda day: {}, rhp_budget=0)
        self.assertEqual(asked, [])

    def test_a_second_run_changes_nothing_and_keeps_what_it_read(self):
        repo, db = d1_repo()
        run(repo)
        # The exchange refuses everything, its bhavcopy too; the tracker shows nothing.
        def refused(day):
            raise RuntimeError("403")
        self.assertEqual(run(repo, payloads={}, page=None, bars=refused)["changed"], 0)
        crystal = repo._r2.objects["live/NSE/ipos.json"]["rows"]
        self.assertEqual({row["symbol"]: row["subscription_total"] for row in crystal}["CRYSTALCP"], 1.4)

    def test_a_settled_book_and_a_read_listing_day_are_not_asked_again(self):
        repo, _ = d1_repo()
        run(repo, today=date(2026, 11, 22))
        asked = []
        ipos.run(repo, today=date(2026, 11, 23), opening_prices=lambda *_: {}, fetch=lambda path: asked.append(path) or PAYLOADS.get(path, []),
                 bars=lambda day: asked.append(day) or {}, gmp_page=lambda: None, rhp_pdf=no_rhp)
        self.assertNotIn("ipo-active-category?symbol=CRYSTALCP", asked)
        self.assertNotIn(date(2026, 11, 9), asked)

    def test_other_markets_store_nothing(self):
        repo, _ = d1_repo("US")
        self.assertEqual(ipos.run(repo, fetch=fetch_from({}), gmp_page=lambda: None), {})
        self.assertEqual(repo._r2.objects, {})


if __name__ == "__main__":
    unittest.main()
