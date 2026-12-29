"""The social posts: a story holds only what the exchange gave, a caption fits, and nothing is published late or twice."""

import json
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

import pymupdf

from tools import buffer_post
from tools.buffer_post import IST, Buffer, NotSent, caption_for, our_channels, send, still_true, x_length
from tools.build_reel import SENT, filing_page
from tools.reel_data import flows_story, grouped, ipo_story, issue_stories, stories, yearly_sales
from tools.reel_filing import (
    KINDS,
    SLOTS,
    NoneOpened,
    Size,
    amount_quote,
    due_month,
    filing_stories,
    filing_story,
    impact,
    kind_of,
    named_quote,
    order_figures,
    quote_lines,
    quoted_words,
    ranked,
    someone_elses,
    winner,
    words_of,
    worth_telling,
)
from tools.reel_reading import checked_impact, pointed_at, reader, sentences
from tools.reel_voice import Cue, cues, detail, fitted, grade, headline, spoken

RATING_TAG = KINDS["rating_upgrade"].tag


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

    def test_a_filing_is_picked_on_one_evening_only_weekends_too(self):
        rows = [order("AAA", "18T21:00:00", 300), order("BBB", "19T21:00:00", 300), order("CCC", "20T21:00:00", 300)]
        picked = {day: self.picked(rows, date(2026, 12, day)) for day in range(18, 23)}
        self.assertEqual(picked, {18: [], 19: ["AAA"], 20: ["BBB"], 21: ["CCC"], 22: []})

    def test_a_company_shown_rests_a_week(self):
        rows = [order("AAA", "15T10:00:00", 300), order("AAA", "17T10:00:00", 900), order("BBB", "17T10:00:00", 200), order("AAA", "22T10:00:00", 400)]
        self.assertEqual(self.picked(rows, date(2026, 12, 17)), ["BBB"])
        self.assertEqual(self.picked(rows, date(2026, 12, 22)), ["AAA"])

    def test_only_a_plain_win_not_an_amendment_or_an_order_placed(self):
        for words in ("Signed amendment to supply airfoils", "Placed order for panels", "Won order later cancelled", "Awarded project to Venwind"):
            row = order("AAA", "17T10:00:00", 300) | {"title": f"₹300 cr (3.0% of market cap) · {words}"}
            self.assertEqual(self.picked([row], date(2026, 12, 17)), [], words)

    def test_an_order_is_news_when_large_for_the_company_or_for_anyone(self):
        for value, cap_crore, told in ((271, 135_500, True), (99, 135_500, False), (30, 2_000, True), (24, 500, False), (1_425, 1_287, False), (403, 461, True)):
            self.assertIs(worth_telling(value, cap_crore * 1e7), told, (value, cap_crore))

    def test_an_order_filed_again_is_not_news(self):
        rows = [order("AAA", "02T10:00:00", 285), order("AAA", "17T10:00:00", 284.93)]
        self.assertEqual(self.picked(rows, date(2026, 12, 17)), [])


class QuoteTests(unittest.TestCase):
    def quote(self, text, value, form=""):
        found = amount_quote(text.split(), order_figures(value, form), KINDS["order_win"].never)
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

    def test_another_company_awarded_the_order_is_named(self):
        evey = "we inform you that, Evey Trans Private Limited (EVEY) has received Letter of Award from BMTC. EVEY shall procure these buses from Olectra"
        self.assertEqual(someone_elses(evey, "Olectra Greentech"), "Evey Trans Private Limited")
        for text, company in (("BEML Limited has received an order", "BEML"), ("the Company has received an order", "Olectra Greentech"),
                              ("Welspun Tubular LLC, the US subsidiary of Welspun Corp Limited, has secured an order", "Welspun Corp"),
                              ("Skipper Limited (Company) has secured new orders", "Skipper")):
            self.assertIsNone(someone_elses(text, company), text)

    def test_a_delivery_month_only_when_the_filing_names_one(self):
        filed = date(2026, 12, 24)
        self.assertEqual(due_month("deliveries scheduled up to June 2027. Up to June 2027", filed),
                         ("June 2027", ["Dec", "Jan", "Feb", "Mar", "Apr", "May", "Jun"]))
        self.assertEqual(due_month("with completion by October 2027", filed)[1], ["Dec", "Feb", "Apr", "Jun", "Aug", "Oct"])
        for text in ("24 months from signing", "until December 2032", "up to June 2027 and up to May 2027", "Yet to be decided"):
            self.assertIsNone(due_month(text, filed), text)


def filed(event, title, at="17T10:00:00", symbol="AAA", **extra):
    return order(symbol, at, 300) | {"event": event, "title": title, "value": None, **extra}


class KindTests(unittest.TestCase):
    def worth(self, row):
        return kind_of(row).worth(row)

    def quote(self, row, text):
        kind = kind_of(row)
        found = amount_quote(text.split(), kind.figures(row), kind.never)
        return found and found[1][-1]

    def test_a_rating_is_shown_only_with_both_ratings_and_the_move_in_the_filing(self):
        row = filed("rating_upgrade", "AA-/Stable → AA/Stable · CRISIL upgraded its long-term rating to AA")
        self.assertTrue(self.worth(row))
        self.assertEqual(self.quote(row, "The rating was upgraded from Crisil AA-/Stable to Crisil AA/Stable today"), "Crisil AA/Stable”")
        self.assertIsNone(self.quote(row, "The rating was reaffirmed at Crisil AA/Stable today"))
        self.assertEqual(words_of(row), "CRISIL upgraded its long-term rating")

    def test_a_minus_is_never_lost_from_a_rating(self):
        row = filed("rating_upgrade", "A+/Stable → AA-/Stable · CARE upgraded the rating")
        self.assertEqual(self.quote(row, "facilities upgraded to ‘CARE AA-’ from ‘CARE A+’. The rest stand"), "CARE AA-”")
        self.assertIsNone(self.quote(row, "facilities upgraded to ‘CARE AA’ from ‘CARE A+’. The rest stand"))

    def test_a_rating_of_someone_else_or_with_no_move_is_not_news(self):
        for title in ("Ba3 → Baa2 · Moody's rated Organon Baa2", "A/Positive · Upgraded to Crisil A", "AA/Stable → AA/Stable · CRISIL reaffirmed it"):
            self.assertFalse(self.worth(filed("rating_upgrade", title)), title)

    def test_a_worse_rating_is_told_apart(self):
        row = filed("rating_downgrade", "AA+/Stable → AA/Stable · CRISIL downgraded the rating")
        story = filing_story(row, {"filed": date(2026, 12, 17), "text": "", "url": "u", "page": 0, "quote": ["“q", "x”"]},
                             company="Acme", read_that_day=lambda day: 9)
        self.assertEqual((story["tone"], story["amount"], story["event"]), ("down", "AA+ → AA", "Rating downgrade"))
        self.assertIn("Acme: CRISIL downgraded the rating, from AA+/Stable to AA/Stable.", story["caption"])

    def test_a_subsidiarys_rating_is_not_shown_as_the_companys(self):
        row = filed("rating_upgrade", "A-/Stable → A/Stable · India Ratings upgraded Choice Finserv's credit rating")
        for text in ("we inform that the credit ratings assigned to our material subsidiary, Choice Finserv Private Limited, have been upgraded",
                     "Upgraded Credit Rating of the Wholly Owned Subsidiary of Juniper Green Energy Limited"):
            self.assertEqual(RATING_TAG(row, text), "Subsidiary's rating upgrade", text)
            self.assertIn("The rating is a subsidiary's.", KINDS["rating_upgrade"].sentence(row, text))
        for text in ("Ratings assigned. Analytical Approach Ind-Ra has taken a consolidated view of WESL and its 100% subsidiary to arrive at the ratings",
                     "Crisil Ratings has combined the business and financial risk profiles of EIL and its wholly owned subsidiaries",
                     "the long term credit rating assigned to the Company was upgraded"):
            self.assertEqual(RATING_TAG(row, text), "Rating upgrade", text)

    def test_a_buyback_approved_not_one_considered_deferred_or_closed(self):
        approved = "₹965 cr (2.7% of market cap) · Buyback at ₹400 a share (21.2% above CMP) · Approved buyback of equity shares"
        row = filed("buyback", approved, value=965)
        self.assertTrue(self.worth(row))
        self.assertNotIn("CMP", KINDS["buyback"].sentence(row, ""))
        self.assertEqual(KINDS["buyback"].sentence(row, ""), "the board has approved a buyback of ₹965 cr at ₹400 a share.")
        for title in ("Board to consider buyback of equity shares", "Board deferred buyback of equity shares", "₹736 cr (3.5% of market cap) · Closed buyback"):
            self.assertFalse(self.worth(filed("buyback", title, value=965)), title)

    def test_a_buyback_that_shall_not_be_withdrawn_stands(self):
        voids = KINDS["buyback"].voids
        for text in ("The buyback offer shall not be withdrawn once the public announcement is made", "the Company shall not withdraw the Buyback once this",
                     "the Company cannot withdraw the Buyback", "results: current tax 40, deferred tax 12. The Board approved the Buyback"):
            self.assertIsNone(voids.search(text), text)
        for text in ("the Board has decided to withdraw the proposed buyback", "the Board deferred the proposal for buy-back of shares", "withdrawal of Buyback offer",
                     "the Buyback offer has been withdrawn", "The buyback of equity shares was accordingly deferred"):
            self.assertTrue(voids.search(text), text)

    def test_the_most_a_company_will_pay_is_not_called_the_price(self):
        row = filed("buyback", "₹50 cr (5.0% of market cap) · Buyback at ₹200 a share (30.1% above CMP) · Approved buyback of equity shares", value=50)
        for text in ("at a price not exceeding , 200 (Rupees Two Hundred only) per Equity Share", "the Maximum Buyback Price of ₹ 200/- per share",):
            self.assertIn("a buyback of ₹50 cr at up to ₹200 a share.", KINDS["buyback"].sentence(row, text))
        for text in ("at a price of ₹200 per Equity Share", "at a price not exceeding ₹2,200 per share", "at a price not exceeding ₹200.50 per share"):
            self.assertIn("a buyback of ₹50 cr at ₹200 a share.", KINDS["buyback"].sentence(row, text))

    def test_capacity_of_some_size_with_its_figure_in_the_filing(self):
        row = filed("capacity_added", "Commissioned 170 MW Unit 3 of Neemuch Solar Park")
        self.assertTrue(self.worth(row))
        self.assertEqual(self.quote(row, "the company has commissioned the entire 170 MW capacity"), "170 MW”")
        for title in ("Commissioned 6.3 MW wind project", "Commenced production at Rewa plant", "Resumed work on 300 MW project"):
            self.assertFalse(self.worth(filed("capacity_added", title)), title)

    def test_capacity_with_no_unit_is_told_by_the_rupees_invested(self):
        def line(words, value=148.94):
            return filed("capacity_expansion", f"₹{value:,.0f} cr (0.2% of market cap) · {words}", value=value)

        row = line("Approved capacity expansion of reducer gears")  # Sona Comstar, 28 Dec 2026
        self.assertTrue(self.worth(row))
        self.assertEqual(self.quote(row, "The Board approved the expansion with an investment of Rs. 148.94 Crore from internal accruals"), "Rs. 148.94 Crore”")
        for text in ("The plant will add revenue of Rs. 148.94 Crore a year", "The Company reported a figure of Rs. 148.94 Crore",
                     "The Board approved an investment of Rs. 150.50 Crore"):
            self.assertIsNone(self.quote(row, text), text)
        kind = kind_of(row)
        self.assertEqual((kind.headline(row), kind.tag(row, ""), kind.sentence(row, "")),
                         ("₹149 cr", "Investment approved", "approved capacity expansion of reducer gears, an investment of ₹149 cr."))
        started = line("Commenced commercial production of 80 MTPD at Punjab facility", 1000)
        self.assertEqual((self.worth(started), kind_of(started).tag(started, "")), (True, "New capacity"))
        for words in ("Approved buyback of NCDs", "Plans beneficiation capex at Deogiri", "Commenced construction of plant at Pune", "Added 3,13,633 sq ft capacity in Hyderabad",
                      "Commissioned 10 MW solar power plant"):
            self.assertFalse(self.worth(line(words)), words)
        self.assertFalse(self.worth({**row, "value": None}))

    def test_an_investment_is_ranked_and_limited_as_an_order_is(self):
        def row(symbol, value):
            return order(symbol, "17T10:00:00", value, event="capacity_expansion", title=f"₹{value} cr (1% of market cap) · Approved capacity expansion of gears")

        rows = [row("AAA", 149), row("BBB", 99), row("CCC", 300)]
        self.assertEqual([r["symbol"] for r in ranked(rows, RankTests.CAPS, date(2026, 12, 17))], ["CCC", "AAA"])

    def test_a_drug_approval_that_names_the_drug(self):
        row = filed("approval_granted", "Received U.S. FDA approval for Vortioxetine Tablets")
        self.assertTrue(self.worth(row))
        self.assertEqual(self.quote(row, "has received final approval from the U.S. FDA for Vortioxetine Tablets, 5 mg"), "Vortioxetine Tablets”")
        self.assertIsNone(self.quote(row, "is launching Vortioxetine Tablets, 5 mg"))
        for agency in ("USFDA", "US FDA", "FDA"):
            self.assertTrue(self.worth(filed("approval_granted", f"Received {agency} approval for Riociguat Tablets")), agency)
        for title in ("Received EIR from USFDA for Moraiya plant", "US FDA completed pre-approval inspection", "Got approval for $5 billion MTN programme"):
            self.assertFalse(self.worth(filed("approval_granted", title)), title)


class NamedTests(unittest.TestCase):
    """Filings with no figure: launches and approvals (owner, 29 Dec 2026)."""

    COFORGE = ("please find enclosed press release of the Company announcing that “Coforge launches agentic state and product rollout to help insurers "
               "turn new markets into revenue faster.” We request you to take the above on record.")

    def test_what_counts_as_a_launch(self):
        for title in ("Launched agentic state and product rollout for insurers", "Unveiled LTN Compute with NVIDIA", "Mappls launched Mappls World, a 3D World AI app"):
            self.assertTrue(kind_of(row := filed("launch", title)).worth(row), title)
        for title in ("Launched 'Take Strides' brand campaign", "Launched new corporate website", "Launched FY2025-26 ESG Report", "Launched 4th public issue of NCDs",
                      "To launch luxury residential project in Hennur", "Approved financial results for quarter"):
            self.assertFalse(kind_of(row := filed("launch", title)).worth(row), title)

    def test_what_counts_as_an_approval(self):
        for title in ("Received 4 new MAs and 1 API CEP for Carboplatin injection", "Received COFEPRIS approval for its oncology API facility", "RBI granted AD-II licence to Mufin"):
            self.assertTrue(kind_of(row := filed("approval_granted", title)).worth(row), title)
        for title in ("IRDAI renewed corporate agent license", "NSE and BSE granted trading approval for 3,00,000 equity shares", "Subsidiary got RERA certificates for 3 projects"):
            self.assertFalse(kind_of(row := filed("approval_granted", title)).worth(row), title)

    def test_the_words_that_lead_the_post(self):
        for event, title, said in (
            ("launch", "Launched Coforge Lexicon for banking", ("Coforge Lexicon", "Launch")), ("launch", "Launched virtual IPTV service in Chandigarh", ("New launch", "Announced 17 Dec")),
            ("launch", "Launched Phase 1 of Prestige Falcon City", ("New launch", "Announced 17 Dec")),
            ("approval_granted", "Received 4 new MAs and 1 API CEP", ("New approvals", "Approval granted")), ("approval_granted", "Received BIS licence for frames", ("BIS licence", "Approval granted")),
        ):
            row = filed(event, title)
            self.assertEqual((kind_of(row).headline(row), kind_of(row).tag(row, "")), said, title)

    def test_the_filings_own_title_is_quoted_from_its_beginning(self):
        found = named_quote(self.COFORGE.split(), "Launched agentic state and product rollout for insurers")
        self.assertEqual(found[1], ["“Coforge launches agentic", "state and product", "rollout to help insurers", "turn new markets…”"])
        self.assertIsNone(named_quote(["The", "Company", "launches", "a", "new", "website", "for", "its", "investors", "today"], "Launched Armado tricycle in Angola"))
        self.assertIsNone(named_quote(["The", "company", "launched", "its", "engineering", "organization", "today."], "Launched Cereleon, an engineering organization", "Cereleon"))

    def test_a_final_approval_is_not_called_tentative_for_the_ones_a_company_counts(self):
        row = filed("approval_granted", "Received USFDA approval for Bosutinib Tablets")
        final = "has received final approval from the USFDA. Alembic has 249 approvals (232 final approvals and 17 tentative approvals)"
        self.assertEqual(kind_of(row).tag(row, final), "Approval granted")
        self.assertEqual(kind_of(row).tag(row, "has received tentative approval from the USFDA"), "Tentative approval")

    def test_launches_come_last_and_from_larger_companies(self):
        rows = [filed("launch", "Launched Acme One in India", symbol="AAA"), filed("approval_granted", "Received BIS licence for frames", symbol="BBB"), order("CCC", "17T10:00:00", 300)]
        self.assertEqual([r["symbol"] for r in ranked(rows, RankTests.CAPS, date(2026, 12, 17))], ["CCC", "BBB", "AAA"])
        many = {f"S{n}": 1e12 - n for n in range(1000)} | {"AAA": 1e11, "BBB": 1e11, "CCC": 1e11}
        self.assertEqual([r["symbol"] for r in ranked(rows, many, date(2026, 12, 17))], ["CCC", "BBB"])


class ImpactTests(unittest.TestCase):
    SIZE = Size(cap=1e11, sales=5e10)  # Rs 10,000 cr and Rs 5,000 cr

    def said(self, event, title, text="", size=SIZE, **extra):
        return impact(filed(event, title, **extra), text, size)

    def test_a_sum_beside_a_years_sales(self):
        def of(value, size=self.SIZE):
            return self.said("order_win", "₹1 cr · Won order for cables", size=size, value=value)

        self.assertEqual([of(v) for v in (2550, 120, 9000)],
                         ["The order is 51% of its yearly sales.", "The order is 2.4% of its yearly sales.", "The order is 1.8 times its yearly sales."])
        self.assertEqual(of(300, Size(cap=1e11)), "The order is 3% of its market value.")
        self.assertIsNone(of(300, Size()))
        self.assertEqual(self.said("capacity_expansion", "₹500 cr · Approved capacity expansion of gears", value=500), "The cost is 10% of its yearly sales.")

    def test_a_buyback_and_a_rating(self):
        self.assertEqual(self.said("buyback", "₹50 cr (5.0% of market cap) · Buyback at ₹200 a share · Approved buyback of equity shares", value=50), "Up to 5% of the company.")
        self.assertEqual(self.said("rating_upgrade", "AA-/Stable → AA/Stable · CRISIL upgraded it"), "Its loans can get cheaper.")

    def test_an_american_approval_by_the_market_its_letter_gives(self):
        title = "Received USFDA approval for Bosutinib Tablets"
        for text, said in (("had estimated annual sales of USD 58 million in the U.S.", "A $58 million US market."), ("market size of US$ 1,395 million", "A $1.4 billion US market."),
                           ("has received final approval from the USFDA", "It can now be sold in the US."), ("has received tentative approval", "US sales wait for patents.")):
            self.assertEqual(self.said("approval_granted", title, text), said)

    def test_what_a_licence_lets_the_company_do_from_sebis_own_question(self):
        text = "Impact/relevance of such approval/license to the listed entity The licence enables the Company to manufacture and sell propylene glycol. Period"
        self.assertEqual(self.said("approval_granted", "Received licence to manufacture Propylene Glycol", text), "It can now manufacture and sell propylene glycol.")

    def test_what_a_launch_is_for_in_the_companys_own_title(self):
        self.assertEqual(self.said("launch", "Launched agentic state and product rollout for insurers", NamedTests.COFORGE), "It aims to help insurers turn new markets into revenue faster.")
        self.assertEqual(self.said("launch", "Launched virtual IPTV service in Chandigarh", "‘Airtel launches virtual IPTV service, eliminating the need for a set-top box’ being issued"),
                         "It removes the need for a set-top box.")
        self.assertEqual(self.said("launch", "₹800 cr (18.3% of market cap) · Launched Purva Hallmark in Bengaluru", "with a GDV of ₹800 crore", value=800), "Homes worth ₹800 cr to sell.")

    def test_an_offering_is_a_thing_not_what_it_does(self):
        text = "LTM launches BlueVerse QuantumAssure, an offering that helps enterprises identify risks."
        self.assertEqual(self.said("launch", "Launched BlueVerse QuantumAssure", text), "The company sells ₹5,000 cr a year.")

    def test_praise_is_not_an_impact(self):
        text = "L&T unveils LTN Compute with NVIDIA, marking a significant step towards India’s AI future."
        self.assertEqual(self.said("launch", "Unveiled LTN Compute with NVIDIA", text), "The company sells ₹5,000 cr a year.")

    def test_a_years_sales_are_four_quarters_on_one_basis(self):
        def read(path):
            end = path[-15:-5]
            rows = [["AAA", end, 1, None, 1e9, None], ["BBB", end, 1, None, 1e9, 5e8], ["CCC", end, 0, None, 2e9, None], ["HALF", end, 0, 182, 9e9, None]]
            if end == "2026-06-30":
                rows.append(["DDD", end, 1, None, 1e9, None])
            if end == "2025-09-30":
                raise FileNotFoundError(path)
            return {"fields": ["symbol", "period_end", "is_consolidated", "period_days", "revenue", "net_interest_income"], "rows": rows}

        sales = yearly_sales(read, date(2026, 12, 29))
        self.assertEqual([sales(s) for s in ("AAA", "CCC", "BBB", "DDD", "HALF", "ZZZ")], [4e9, 8e9, None, None, None, None])


class ReadingTests(unittest.TestCase):
    """The model's words go in a post only when the filing bears them out."""

    TEXT = ("Sub: Acme gets 4 new approvals. The approvals are expected to translate to sales in the next one to two quarters. "
            "The licence enables the Company to sell aluminium frames in 12 states.")
    LINE = "Received 4 new approvals"

    def checked(self, impact, evidence):
        return checked_impact({"impact": impact, "evidence": evidence}, self.TEXT, self.LINE)

    def test_a_sentence_the_filing_bears_out(self):
        for said, evidence in (("The company expects sales from the approvals in one to two quarters.", "expected to translate to sales in the next one to two quarters"),
                               ("It can now sell aluminium frames in 12 states.", "The licence enables the Company to sell aluminium frames in 12 states")):
            self.assertEqual(self.checked(said, evidence), (said, ""))

    def test_what_a_licence_will_enable_is_already_so(self):
        text = "The approval will enable the Company to undertake permissible foreign exchange transactions."
        said = "The company can now undertake foreign exchange transactions."
        self.assertEqual(checked_impact({"impact": said, "evidence": text}, text, "RBI granted AD-II licence"), (said, ""))
        shown = "Investors can now view their bank deposits data in the Consolidated Statement"
        said = "It can now show bank deposits in investor statements."
        self.assertEqual(checked_impact({"impact": said, "evidence": shown}, shown, "Launched Extended eCAS for investors")[0], said)
        self.assertIsNone(checked_impact({"impact": "Investors can view bank deposits data.", "evidence": shown}, shown, "Launched eCAS")[0])

    def test_what_all_its_approvals_allow_is_not_what_the_new_ones_do(self):
        held = "26 Marketing Authorizations (MAs) granted to dossiers submitted, in regions of EU, the UK, APAC, Canada and LatAm"
        line = "Received 4 new MAs and 1 API CEP for Carboplatin injection"
        self.assertIn("a total of", checked_impact({"impact": "The company can now sell in EU, UK, Canada and LatAm.", "evidence": held}, held, line)[1])
        said = "It now has 26 marketing authorizations, in regions of EU, UK and Canada."
        self.assertEqual(checked_impact({"impact": said, "evidence": held}, held, line)[0], said)

    def test_what_is_refused_and_why(self):
        sales = "expected to translate to sales in the next one to two quarters"
        frames = "enables the Company to sell aluminium frames in 12 states"
        for said, evidence, why in (
            ("It can now sell aluminium frames in 15 states.", frames, "figures not in its evidence"),
            ("It can now sell aluminium frames in 12 states.", "it may sell frames everywhere", "its evidence is not in the filing"),
            ("It can now sell aluminium frames, a strong growth opportunity.", frames, "it says"),
            ("The share price could rise on aluminium frames.", frames, "not one short sentence"),
            ("The company gets sales in the next one to two quarters.", sales, "a hope told as a fact"),
            ("It can now export solar panels to European hospitals.", frames, "words its evidence does not have"),
            ("It received 4 new approvals.", "Acme gets 4 new approvals", ""), ("", "", "nothing said"),
        ):
            got, reason = self.checked(said, evidence)
            self.assertIsNone(got, said)
            self.assertIn(why, reason, said)

    def test_the_model_points_at_sentences_and_the_words_are_the_filings(self):
        told = sentences(self.TEXT)
        self.assertEqual(told[1], "The approvals are expected to translate to sales in the next one to two quarters.")
        self.assertEqual(pointed_at({"news": 1, "effect": "2", "impact": "x"}, told), {"impact": "x", "evidence": told[1], "quote": told[0]})
        for number in (0, 99, -1, None, "two", 1.5):
            self.assertEqual(pointed_at({"news": number}, told)["quote"], "", number)
        self.assertEqual([len(each.split()) for each in sentences("word " * 100)], [45, 45, 10])

    def test_the_part_of_a_long_sentence_that_has_the_news(self):
        sentence = "Pursuant to Regulation 30 of the listing rules we wish to inform you that the plant has received its BIS License for Aluminium Frames today"
        self.assertIn("License for Aluminium", " ".join(quote_lines(sentence, "Received BIS licence for Aluminium Frames")))
        self.assertEqual(quote_lines("The registered office of the company is in Mumbai", "Received BIS licence for Aluminium Frames"), [])

    def test_a_refusal_ends_the_asking_and_an_error_only_that_filing(self):
        from workers.announcement_details import AIRefused

        with mock.patch("workers.announcement_details._ask", side_effect=[OSError("down"), {"impact": "x"}, AIRefused("spent"), {"impact": "y"}]) as asked:
            ask = reader(None, ("account", "token"))
            self.assertEqual([ask("line", "text " * 80).get("impact") for _ in range(5)], [None, "x", None, None, None])
            self.assertEqual(asked.call_count, 3)
            self.assertEqual(reader(None, None)("line", "text " * 80), {})
            self.assertEqual(asked.call_count, 3)


class FilingStoryTests(unittest.TestCase):
    BODY = ("The total value of these orders", "is Rs. 300 crore only.")

    def story(self, body=BODY, sign="Yours faithfully,", at=300, rows=None, **options):
        with tempfile.TemporaryDirectory() as folder:
            pdf, image = Path(folder) / "f.pdf", Path(folder) / "p.png"
            with pymupdf.open() as document:
                page = document.new_page()
                for n, line in enumerate(body):
                    page.insert_text((40, 100 + 14 * n), line)
                page.insert_text((40, at), sign)
                page.insert_text((40, at + 30), "A Person")
                document.save(pdf)

            def fetch(url):
                if "bad" in url:
                    raise OSError("refused")
                return pdf

            rows = rows or [order("AAA", "17T10:00:00", 300)]
            stories = filing_stories(rows, {row["symbol"]: 1e11 for row in rows}, date(2026, 12, 17),
                                     name_of=lambda s: "Acme", fetch=fetch, read_that_day=lambda day: 433, **options)
            story = stories[0] if stories else None
            page = story and filing_page(pdf, story["source"]["page"], quoted_words(story["quote"]), image)
            self.stories = stories
            return story, page

    def test_a_story_and_its_page_cut_above_the_signature(self):
        story, page = self.story()
        self.assertEqual(story["quote"], ["“The total value of these", "orders is", "Rs. 300 crore”"])
        self.assertEqual((story["amount"], story["event"], story["impact"]), ("₹300 cr", "Order win", "The order is 3% of its market value."))
        self.assertNotIn("count", story)
        self.assertNotIn("traight from", json.dumps(story))
        self.assertIn("Acme: won order for cables, worth ₹300 cr.", story["caption"])
        self.assertLess(page["size"][1], 300)
        self.assertEqual(len(page["marks"]), 2)
        self.assertLessEqual(x_length(caption_for("twitter", story["caption"], story["tags"])), 280)

    def test_one_a_company_and_a_refused_document_costs_only_itself(self):
        self.story(rows=[order("AAA", "17T10:00:00", 300), order("BBB", "17T10:00:00", 300, url="https://x/bad.pdf"), order("CCC", "17T10:00:00", 300),
                         order("AAA", "17T11:00:00", 300.5)])
        self.assertEqual(sorted(story["symbol"] for story in self.stories), ["AAA", "CCC"])

    def test_a_run_refused_every_filing_says_so(self):
        bad = [order(symbol, "17T10:00:00", 300, url="https://x/bad.pdf") for symbol in ("AAA", "BBB")]
        with self.assertRaisesRegex(NoneOpened, "2 filings waiting and none could be opened: AAA, BBB"):
            self.story(rows=bad)
        self.assertIsNone(self.story(rows=bad, sent=lambda symbol: True)[0])  # nothing waiting is no failure
        read = order("CCC", "17T10:00:00", 999)  # opened, though its page does not give the figure
        self.assertIsNone(self.story(rows=[*bad, read])[0])

    def test_no_more_than_the_days_slots(self):
        self.story(rows=[order(f"S{n}", "17T10:00:00", 300) for n in range(9)])
        self.assertEqual(len(self.stories), len(SLOTS))

    def test_an_hourly_run_takes_the_best_not_sent_yet(self):
        rows = [order("AAA", "17T10:00:00", 300), order("BBB", "17T11:00:00", 300), order("CCC", "17T12:00:00", 300)]
        self.story(rows=rows, limit=1, sent=lambda symbol: symbol == "AAA")
        self.assertEqual([story["symbol"] for story in self.stories], ["BBB"])

    def test_the_caption_says_who_was_awarded_an_order_when_it_was_another_company(self):
        story = self.story(body=(*self.BODY, "Evey Trans Private Limited (EVEY) has received the award."))[0]
        self.assertIn("worth ₹300 cr. It was awarded to Evey Trans Private Limited.", story["caption"])
        self.assertEqual(story["event"], "Order win")
        self.assertNotIn("awarded to", self.story()[0]["caption"])

    def test_an_order_that_is_not_firm_is_passed_over(self):
        self.assertIsNone(self.story(body=(*self.BODY, "This is a non-binding mandate."))[0])

    def test_the_model_words_an_approval_no_rule_can(self):
        body = ("Grant of licence for the manufacturing of frames at Unit 5.", "The Company can sell its frames in 12 states from January 2027.")
        reply = {"impact": "It can sell its frames in 12 states from January 2027.", "evidence": body[1], "quote": body[0]}
        rows = [filed("approval_granted", "Received BIS licence for Aluminium Manufacturing Facility", symbol="AAA")]
        self.assertIsNone(self.story(body=body, rows=rows)[0])  # the rules find no words to quote
        story = self.story(body=body, rows=rows, ask=lambda line, text: reply)[0]
        self.assertEqual((story["impact"], story["quote"][0]), (reply["impact"], "“Grant of licence for the"))
        invented = self.story(body=body, rows=rows, ask=lambda line, text: {**reply, "impact": "It can sell its frames in 28 states from January 2027."}, sales=lambda symbol: 5e10)[0]
        self.assertEqual(invented["impact"], "The company sells ₹5,000 cr a year.")
        self.assertIsNone(self.story(body=body, rows=rows, ask=lambda line, text: {**reply, "quote": ""})[0])

    def test_an_order_is_never_put_to_the_model(self):
        self.assertIsNotNone(self.story(ask=lambda line, text: self.fail("asked"))[0])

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


class IssueStoriesTests(unittest.TestCase):
    """The hour's IPO card: Tuesday 29 December 2026, with an issue in its bidding."""

    OPEN = {**IpoStoryTests.ISSUE, "open_date": "2026-12-28", "subscription_total": 1.5, "subscription_as_of": "2026-12-29T13:45:00+05:30",
            "subscription": [{"category": "QIB", "times": 0.0}, {"category": "NII", "times": 118.52}, {"category": "bNII", "times": 9.0}]}

    AT_FIVE = {"subscription_as_of": "2026-12-29T16:55:00+05:30"}

    def cards(self, *issues, at="2026-12-29T14:05"):
        return issue_stories([{**self.OPEN, **issue} for issue in issues], datetime.fromisoformat(at).replace(tzinfo=IST))

    def test_the_cards_of_a_day_in_their_order(self):
        cards = self.cards({}, {"open_date": "2026-12-29", "close_date": "2026-12-31"}, {"open_date": "2026-12-22", "close_date": "2026-12-24", "listing_date": "2026-12-29", "listing_open": 151.5},
                           {"open_date": "2027-01-01", "close_date": "2027-01-05"})
        self.assertEqual(list(cards), ["issues-2026-12-29-listed", "issues-2026-12-29-opens", "issues-2026-12-29-closes", "issues-2027-01-01-ahead"])
        self.assertEqual([card["headline"] for card in cards.values()],
                         ["Oswal Cables lists 42.9% above its issue price.", "1 mainboard IPO opens today.", "1 mainboard IPO closes tomorrow.",
                          "1 mainboard IPO opens on Friday."])

    def test_the_bids_by_investor_with_a_figure_not_given_left_out(self):
        card = self.cards(self.AT_FIVE, at="2026-12-29T17:05")["issues-2026-12-29-bids"]
        self.assertEqual(card["issues"], [{"name": "Oswal Cables", "cells": [["Total", "1.50x"], ["QIB", "0.00x"], ["NII", "118.52x"]]}])
        self.assertEqual(card["caption"], "IPO subscription so far: 29 December, 4:55 PM.\n\nOswal Cables: 1.50x\n\nSource: NSE. Not investment advice.")

    def test_no_bids_before_five_nor_old_ones_nor_yesterdays(self):
        for issue, at in (({"subscription_as_of": "2026-12-29T16:00:00+05:30"}, "2026-12-29T16:05"), ({}, "2026-12-29T17:05"),
                          ({"subscription_as_of": "2026-12-28T17:00:00+05:30"}, "2026-12-29T17:05"), ({**self.AT_FIVE, "subscription_total": None}, "2026-12-29T17:05")):
            self.assertFalse([name for name in self.cards(issue, at=at) if "bids" in name], (issue, at))

    LISTED = {"listing_date": "2026-12-29", "close_date": "2026-12-24", "issue_price": 106.0, "listing_open": 151.5, "listing_close": 149.0, "gmp": 40}

    def test_a_listing_gives_its_premium_over_the_issue_price_and_nothing_later(self):
        card = self.cards(self.LISTED)["issues-2026-12-29-listed"]
        self.assertEqual(card["issues"][0]["cells"],
                         [["Listing premium", "+42.9%", "up"], ["Listed at", "₹151.50"], ["Issue price", "₹106"], ["Subscribed", "1.50x"]])
        self.assertIn("Oswal Cables: ₹151.50 (+42.9%)", card["caption"])
        self.assertNotRegex(json.dumps(card), "149|40")  # neither the close nor the grey market
        self.assertEqual(self.cards(self.LISTED, at="2026-12-29T16:05"), {})

    def test_a_listing_below_or_at_its_issue_price_says_so(self):
        for opened, said, cell in ((95.0, "Oswal Cables lists 10.4% below its issue price.", ["Listing discount", "−10.4%", "down"]),
                                       (106.0, "Oswal Cables lists at its issue price.", ["Listing premium", "0.0%", "flat"])):
            card = self.cards({**self.LISTED, "listing_open": opened})["issues-2026-12-29-listed"]
            self.assertEqual((card["headline"], card["issues"][0]["cells"][0]), (said, cell))

    def test_the_listings_wait_for_every_opening_price_until_noon(self):
        late = {**self.LISTED, "company": "Late One Limited", "listing_open": None}
        self.assertEqual(self.cards(late), {})  # no price, no card
        self.assertEqual(self.cards(self.LISTED, late, at="2026-12-29T11:05"), {})
        self.assertEqual([i["name"] for i in self.cards(self.LISTED, late, at="2026-12-29T12:05")["issues-2026-12-29-listed"]["issues"]], ["Oswal Cables"])
        card = self.cards({**late, "listing_open": 95.0}, self.LISTED, at="2026-12-29T11:05")["issues-2026-12-29-listed"]
        self.assertEqual((card["headline"], [i["name"] for i in card["issues"]]), ("2 companies listed on NSE today.", ["Oswal Cables", "Late One"]))

    def test_mainboard_alone_and_every_caption_fits_x(self):
        self.assertEqual(self.cards({"board": "SME"}), {})
        many = self.cards(*({"company": f"A Company With A Long Name {n} Limited", "open_date": "2026-12-29"} for n in range(7)))
        for card in many.values():
            self.assertLessEqual(x_length(caption_for("twitter", card["caption"], card["tags"])), 280)
            self.assertEqual(len(card["issues"]), 4)

    def test_a_run_takes_the_first_card_not_sent_yet(self):
        def pick(sent):
            return list(stories("issues", date(2026, 12, 29), lambda path: {"rows": [self.OPEN]}, sent.__contains__,
                                now=datetime(2026, 12, 29, 14, 5, tzinfo=IST)))

        self.assertEqual(pick([]), ["issues-2026-12-29-closes"])
        self.assertEqual(pick(["issues-2026-12-29-closes"]), [])

    def test_the_bids_go_out_once_a_day_through_the_last_day(self):
        def pick(kind, day, clock, sent=()):
            issue = {**self.OPEN, "subscription_as_of": f"2026-12-{day}T{clock - 1}:55:00+05:30"}
            return list(stories(kind, date(2026, 12, day), lambda path: {"rows": [issue]}, sent.__contains__, now=datetime(2026, 12, day, clock, 5, tzinfo=IST)))

        for day in (28, 29, 30):  # opens on the 28th, closes on the 30th
            name = f"issues-2026-12-{day}-bids"
            self.assertEqual([pick("bids", day, clock) for clock in (12, 16, 17)], [[], [], [name]])
            self.assertEqual(pick("bids", day, 18, [name]), [])
        self.assertEqual(pick("bids", 31, 17), [])
        self.assertEqual(pick("issues", 29, 17), ["issues-2026-12-29-closes"])  # the hour's other card is never the bids
        self.assertEqual(pick("issues", 28, 17), [])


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


class VoiceTests(unittest.TestCase):
    STORY = {"kind": "filing", "company": "Acme Industries", "amount": "₹2,534 cr", "event": "Order win",
             "what": "Won order for 700 buses from the city.", "count": "1 of 419 filings that day."}

    def test_figures_units_ratings_and_initials_are_said_in_words(self):
        for written, said in (
            ("₹2,534 cr", "2534 crore rupees"), ("₹2,000–2,500 cr", "2000 to 2500 crore rupees"), ("₹425 a share", "425 rupees a share"),
            ("170 MW of new capacity", "170 megawatts of new capacity"), ("170 MW Unit 3", "170 megawatt Unit 3"), ("30 mtpa", "30 million tonnes a year"),
            ("U.S. FDA approval", "U S F D A approval"), ("BEML and GAIL", "B E M L and Gail"), ("L&T", "L and T"), ("8X8", "8 by 8"), ("Basel-III bonds", "Basel 3 bonds"),
        ):
            self.assertEqual(spoken(written), said)
        self.assertEqual([grade(r) for r in ("AAA", "AA-", "A+", "BBB", "BB+")], ["triple A", "double A minus", "A plus", "triple B", "double B plus"])

    def test_the_headline_says_what_happened_and_to_whom(self):
        for change, said in (
            ({}, "Acme Industries has won an order worth ₹2,534 cr."),
            ({"event": "Order won by a subsidiary"}, "A subsidiary of Acme Industries has won an order worth ₹2,534 cr."),
            ({"event": "Buyback approved"}, "Acme Industries has approved a buyback of ₹2,534 cr."),
            ({"event": "Rating downgrade", "amount": "AA → AA-"}, "Acme Industries' credit rating has been downgraded."),
            ({"event": "Subsidiary's rating upgrade", "amount": "A- → A"}, "The credit rating of a subsidiary of Acme Industries has been upgraded."),
            ({"event": "Outlook raised", "amount": "Negative → Stable"}, "Acme Industries' rating outlook has been raised."),
            ({"event": "Tentative approval", "amount": "USFDA approval"}, "Acme Industries has received tentative approval from the USFDA."),
            ({"event": "Investment approved", "amount": "₹149 cr"}, "Acme Industries has approved an investment of ₹149 cr in new capacity."),
            ({"event": "New capacity", "amount": "₹1,000 cr"}, "Acme Industries has added new capacity, at a cost of ₹1,000 cr."),
            ({"event": "Capacity approved", "amount": "30 mtpa"}, "Acme Industries has approved 30 mtpa of new capacity."),
        ):
            self.assertEqual(headline({**self.STORY, **change})[0], said)

    def test_a_filing_says_what_it_is_and_then_what_it_means(self):
        said = [cue.texts for cue in cues({**self.STORY, "impact": "The order is 51% of its yearly sales."})]
        self.assertEqual((said[1][0], said[2]), ("It's for 700 buses from the city.", ("The order is 51% of its yearly sales.",)))
        due = cues({**self.STORY, "impact": "Up to 5% of the company.", "due": "Deliveries run to June 2027."})[2].texts
        self.assertEqual(due, ("That's up to 5% of the company. Deliveries run to June 2027.", "That's up to 5% of the company.", "Deliveries run to June 2027."))
        launch = {**self.STORY, "type": "launch", "event": "Launch", "amount": "Acme One"}
        self.assertEqual(headline(launch)[0], "Acme Industries has launched Acme One.")
        self.assertEqual(headline({**launch, "event": "Announced 17 Dec"})[0], "Acme Industries has a new launch.")
        self.assertEqual(headline({**self.STORY, "event": "Approval granted", "amount": "COFEPRIS approval"})[0], "Acme Industries has received COFEPRIS approval.")
        self.assertEqual(headline({**self.STORY, "event": "Approval granted", "amount": "New approvals"})[0], "Acme Industries has received new approvals.")
        self.assertEqual(spoken("A $1.4 billion US market"), "A 1.4 billion dollar U S market")

    def test_the_detail_is_a_sentence(self):
        for what, said in (
            ("Won order for 700 buses from the city.", ("It's for 700 buses from the city.", "It's for 700 buses.")),
            ("Won order from ONGC for gas services.", ("It's from ONGC for gas services.", "It's from ONGC.")),
            ("Won order from Virginia, USA, for transformers.", ("It's from Virginia, USA, for transformers.", "It's from Virginia, USA.")),
            ("Won supply order from US hyperscaler.", ("It won a supply order from US hyperscaler.",)),
            ("Won AI contract with Quantum.", ("It won an AI contract with Quantum.",)),
            ("Received U.S. FDA approval for Vortioxetine Tablets.", ("It's for Vortioxetine Tablets.",)),
            ("Buyback at ₹425 a share.", ("The price is ₹425 a share.",)),
            ("CRISIL upgraded Bank of India's bonds.", ("CRISIL upgraded Bank of India's bonds.",)),
        ):
            self.assertEqual(detail({"what": what}), said)

    def test_a_line_gives_way_to_a_shorter_one_and_never_runs_over(self):
        lines = [Cue(0, 4, ("x" * 50, "x" * 30)), Cue(3, 6, ("y" * 90,)), Cue(5, 9, ("z" * 20,))]
        said = fitted(lines, lambda text, speed: len(text) / 10 / speed)
        self.assertEqual([(start, text[0], len(text), speed) for start, text, speed in said], [(0, "x", 30, 1.0), (5, "z", 20, 1.0)])

    def test_every_kind_has_its_lines(self):
        self.assertEqual(len(cues(self.STORY)), 4)
        ipo = {"kind": "ipo", "headline": "2 mainboard IPOs close today.", "ipos": [{"name": "Oswal Cables", "band": "₹100–106"}, {"name": "New One"}]}
        self.assertEqual([cue.texts[0] for cue in cues(ipo)[:3]], ["2 mainboard IPOs close today.", "Oswal Cables, at up to 106 rupees a share.", "New One."])
        ipo["ipos"] *= 2
        self.assertEqual(cues(ipo)[1].texts, ("Oswal Cables.",))


class PublishTests(unittest.TestCase):
    X = {"id": "x", "name": "cupel_research", "service": "twitter", "type": "profile"}
    INSTAGRAM = {"id": "i", "name": "cupel_research", "service": "instagram", "type": "business"}
    STORY = {"kind": "flows", "day": "2026-12-24", "caption": "c", "tags": ["NSE"]}
    NOW = datetime(2026, 12, 24, 20, 40, tzinfo=IST)

    class Fake:
        """Buffer, holding ``held`` posts; a post it takes ends as ``ends``."""

        def __init__(self, held=(), ends="sent", refuse=(), personal=False):
            self.held, self.ends, self.refuse, self.personal, self.posts = list(held), ends, refuse, personal, {}
            self.requests = 0

        def query(self, query, variables=None):
            self.requests += 1
            if "organizations" in query:
                return {"account": {"organizations": [{"id": "o"}]}}
            post = variables["input"]
            if post["channelId"] in self.refuse:
                return {"createPost": {"message": "no"}}
            self.posts[post["channelId"]] = post
            self.held.append({"channelId": post["channelId"], "id": f"new-{post['channelId']}", "text": post["text"],
                              "status": "draft" if post["saveToDraft"] else self.ends})
            return {"createPost": {"post": {"id": f"new-{post['channelId']}"}}}

        def look(self, organization, since):
            self.requests += 1
            instagram = {**PublishTests.INSTAGRAM, "type": "profile"} if self.personal else PublishTests.INSTAGRAM
            return [PublishTests.X, instagram], list(self.held)

        def upload(self, file, organization):
            return file.name

    def send(self, buffer, story=None, *, publish=True, now=NOW, video=None):
        return send(buffer, story or self.STORY, Path("card.png"), video, publish=publish, now=now, pause=0)

    def test_published_at_once_with_the_reel_on_instagram_alone(self):
        buffer = self.Fake()
        self.assertEqual(self.send(buffer, video=Path("reel.mp4")), {"twitter": "published", "instagram": "published"})
        self.assertEqual({(p["mode"], p["saveToDraft"]) for p in buffer.posts.values()}, {("shareNow", False)})
        self.assertEqual(buffer.posts["x"]["assets"], [{"image": {"id": "card.png"}}])
        self.assertEqual(buffer.posts["i"]["assets"][0]["video"]["id"], "reel.mp4")
        self.assertEqual(buffer.posts["i"]["metadata"]["instagram"]["type"], "reel")
        self.assertIs(buffer.posts["i"]["metadata"]["instagram"]["isAiGenerated"], True)

    def test_switched_off_everything_is_a_draft(self):
        buffer = self.Fake()
        self.assertEqual(self.send(buffer, publish=False), {"twitter": "draft", "instagram": "draft"})
        self.assertTrue(all(p["saveToDraft"] is True and p["mode"] == "addToQueue" for p in buffer.posts.values()))
        self.assertEqual(buffer.posts["i"]["metadata"]["instagram"]["type"], "post")

    def test_another_days_story_is_never_published(self):
        buffer = self.Fake()
        self.assertEqual(set(self.send(buffer, now=self.NOW + timedelta(days=1)).values()), {"draft"})
        self.assertTrue(all(p["saveToDraft"] is True for p in buffer.posts.values()))

    def test_an_ipos_last_day_is_published_only_while_it_is_of_use(self):
        story = {**self.STORY, "kind": "ipo"}
        self.assertTrue(still_true(story, self.NOW.replace(hour=9)))
        self.assertTrue(still_true(story, self.NOW.replace(hour=15, minute=59)))
        self.assertFalse(still_true(story, self.NOW.replace(hour=16, minute=0)))

    def test_a_filing_waits_for_its_time_and_goes_at_once_when_that_has_passed(self):
        story = {**self.STORY, "kind": "filing", "publish_at": "2026-12-25T07:45:00+05:30"}
        buffer = self.Fake(ends="scheduled")
        self.assertEqual(set(self.send(buffer, story).values()), {"waiting for 25 Dec 07:45"})
        self.assertEqual({(p["mode"], p["dueAt"], p["saveToDraft"]) for p in buffer.posts.values()}, {("customScheduled", "2026-12-25T02:15:00.000Z", False)})
        self.assertEqual(set(self.send(buffer, story).values()), {"already there"})
        late = self.Fake()
        self.assertEqual(set(self.send(late, {**story, "publish_at": "2026-12-24T20:30:00+05:30"}).values()), {"published"})
        self.assertEqual({p["mode"] for p in late.posts.values()}, {"shareNow"})
        self.assertEqual(set(self.send(self.Fake(), story, now=self.NOW + timedelta(days=2)).values()), {"draft"})

    def test_a_post_already_there_is_not_sent_again(self):
        buffer = self.Fake()
        self.send(buffer)
        buffer.posts.clear()
        self.assertEqual(set(self.send(buffer).values()), {"already there"})
        self.assertEqual(buffer.posts, {})

    def test_a_draft_or_a_failed_post_does_not_stop_a_post(self):
        text = caption_for("twitter", "c", ["NSE"])
        for status in ("draft", "error"):
            buffer = self.Fake(held=[{"channelId": "x", "id": "old", "text": text, "status": status}])
            self.assertEqual(self.send(buffer)["twitter"], "published", status)

    def test_a_personal_instagram_account_gets_a_reminder_draft(self):
        buffer = self.Fake(personal=True)
        self.assertEqual(self.send(buffer), {"twitter": "published", "instagram": "draft"})
        self.assertEqual((buffer.posts["i"]["schedulingType"], buffer.posts["i"]["saveToDraft"]), ("notification", True))

    def test_one_channels_failure_is_told_and_does_not_stop_the_other(self):
        buffer = self.Fake(refuse=("x",))
        with self.assertRaisesRegex(NotSent, "^twitter: Buffer refused it: no$") as caught:
            self.send(buffer)
        self.assertIn("i", buffer.posts)
        self.assertEqual(caught.exception.done, {"instagram": "published"})

    def test_a_post_the_network_did_not_take_is_an_error(self):
        for ends in ("error", "sending"):
            with self.assertRaisesRegex(RuntimeError, f"its status is {ends}"):
                self.send(self.Fake(ends=ends))

    def test_a_failed_post_may_be_sent_again_but_not_one_still_on_its_way(self):
        for ends, done in (("error", {}), ("sending", {"twitter": "published", "instagram": "published"})):
            with self.assertRaises(NotSent) as caught:
                self.send(self.Fake(ends=ends))
            self.assertEqual(caught.exception.done, done)

    def test_a_story_costs_five_requests_of_buffers_sixty_five_a_day(self):
        now, later = self.Fake(), self.Fake(ends="scheduled")
        self.send(now)
        self.send(later, {**self.STORY, "kind": "filing", "publish_at": "2026-12-25T07:45:00+05:30"})
        self.assertEqual((now.requests, later.requests), (5, 4))

    def test_a_story_sent_is_marked_for_the_next_run_and_one_that_failed_everywhere_is_not(self):
        class Store:
            def __init__(self):
                self.held = {}

            def put(self, path, body, content_type):
                self.held[path] = json.loads(body)

        story = {**self.STORY, "day": datetime.now(IST).date().isoformat()}
        for refuse, marked in (((), {"twitter": "published", "instagram": "published"}), (("x",), {"instagram": "published"}), (("x", "i"), None)):
            store = Store()
            with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"BUFFER_API_KEY": "k", "REELS_AUTOPOST": "true"}), \
                    mock.patch.object(buffer_post, "REELS", Path(folder)), mock.patch.object(buffer_post, "Buffer", lambda key, r=refuse: self.Fake(refuse=r)), \
                    mock.patch.object(buffer_post, "r2_from_env", lambda s=store: s), mock.patch.object(buffer_post.clock, "sleep"), \
                    mock.patch("sys.argv", ["buffer_post", "issues-1", "--image", "card.png"]):
                (Path(folder) / "data").mkdir()
                (Path(folder) / "data" / "issues-1.json").write_text(json.dumps(story), encoding="utf-8")
                if refuse:
                    with self.assertRaises(NotSent):
                        buffer_post.main()
                else:
                    self.assertEqual(buffer_post.main(), 0)
            self.assertEqual(store.held, {SENT.format("issues-1"): marked} if marked else {})

    def test_recent_posts_are_told_by_date_here_not_by_buffer(self):
        asked = []

        class Answering(Buffer):
            def query(self, query, variables=None):
                asked.append(variables["posts"])
                return {"channels": [], "posts": {"edges": [{"node": {"id": i, "text": "t", "status": "sent", "createdAt": at}} for i, at in (
                    ("new", "2026-12-24T15:00:00.000Z"), ("old", "2026-12-22T15:00:00.000Z"))]}}

        _, posts = Answering("key").look("o", self.NOW - timedelta(hours=36))
        self.assertEqual([post["id"] for post in posts], ["new"])
        self.assertNotIn("startDate", json.dumps(asked))

    def test_only_our_own_x_and_instagram_are_used(self):
        others = [{**self.X, "name": "someone_else"}, {**self.X, "service": "linkedin"}]
        self.assertEqual(our_channels([self.X, self.INSTAGRAM, *others]), [self.X, self.INSTAGRAM])


if __name__ == "__main__":
    unittest.main()
