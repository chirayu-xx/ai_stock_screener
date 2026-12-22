"""A stated figure: read into one unit, and held unless the document bears it out."""

import unittest
from unittest import mock

from sentiment.company_facts import (
    MAX_FACTS,
    PART_CHARACTERS,
    UNREAD,
    amount,
    halves,
    parts,
    read_part,
    slide_text,
    unique,
    verified_facts,
)
from sentiment.outlook import ExtractionError


def fact(figure, unit, quote, **more):
    return {"scope": "company", "metric": "revenue", "kind": "actual", "figure": figure, "unit": unit,
            "negative": False, "period": "Q2 FY27", "quote": quote, **more}


class AmountTests(unittest.TestCase):
    def test_one_figure_in_three_scales_is_one_number(self):
        # Zydus's EBITDA, as its call, its deck and its filing print it.
        for figure, unit in (("INR 18.9 billion", ""), ("18,900", "Rs. mn"), ("1,890", "Rs crore")):
            self.assertEqual(amount(figure, unit), (1.89e10, 1.89e10, "INR"))

    def test_a_scale_beside_the_number_wins_over_the_headings(self):
        self.assertEqual(amount("₹6,000 crores", "Rs mn"), (6e10, 6e10, "INR"))

    def test_thousand_crore_is_a_scale_and_5000_crore_a_number(self):
        self.assertEqual(amount("510.0", "₹ '000 Cr"), (5.1e12, 5.1e12, "INR"))
        self.assertEqual(amount("₹5,000 crore", "Rs crore"), (5e10, 5e10, "INR"))

    def test_crs_is_crores(self):
        self.assertEqual(amount("₹666 crs", "Rs crs"), (6.66e9, 6.66e9, "INR"))

    def test_mm_is_millions_after_a_currency_and_millimetres_elsewhere(self):
        for figure, unit, value, base in (("47,631", "INR mm", 4.7631e10, "INR"), ("₹ 1,234 mm", "", 1.234e9, "INR"),
                                          ("$12 mm", "", 1.2e7, "USD"), ("12", "mm", 12, "mm"), ("300", "mm per year", 300, "mm/annum")):
            with self.subTest(figure=figure, unit=unit):
                low, _, unit_ = amount(figure, unit)
                self.assertEqual((low, unit_.split("/")[0]), (value, base.split("/")[0]))

    def test_an_exchange_rate_is_in_the_currency_it_is_quoted_in(self):
        self.assertEqual(amount("95.8", "INR/USD"), (95.8, 95.8, "INR/usd"))

    def test_indian_grouping_and_lakh_crore(self):
        self.assertEqual(amount("2,58,06,235", "Rs"), (25806235, 25806235, "INR"))
        self.assertEqual(amount("1.9 lakh crore", "Rs"), (1.9e12, 1.9e12, "INR"))

    def test_ranges(self):
        self.assertEqual(amount("1.3-1.4 million", "units"), (1.3e6, 1.4e6, "units"))
        self.assertEqual(amount("between 10.5% to 11%", "%"), (10.5, 11, "%"))
        self.assertEqual(amount("INR 15,000 crore to INR 20,000 crore", ""), (1.5e11, 2e11, "INR"))

    def test_what_a_figure_is_per_is_kept_and_not_scaled(self):
        self.assertEqual(amount("1,052", "Rs/tonne"), (1052, 1052, "INR/tonnes"))
        self.assertEqual(amount("6.5", "Rs crore per MW"), (6.5e7, 6.5e7, "INR/mw"))
        self.assertEqual(amount("200", "Rs per million units"), (200, 200, "INR/million units"))

    def test_percent_bps_and_counts_are_not_scaled(self):
        self.assertEqual(amount("24%", "%"), (24, 24, "%"))
        self.assertEqual(amount("150 basis points", ""), (150, 150, "bps"))
        self.assertEqual(amount("five", "hospitals"), (5, 5, "hospitals"))
        self.assertEqual(amount("3.5", "mn tonnes"), (3.5e6, 3.5e6, "tonnes"))

    def test_tonnes_have_one_name(self):
        # UltraTech, JSW and JK Cement, Q2 FY27.
        for figure, unit in (("5mtpa", "million tonnes per annum"), ("5", "mtpa"), ("5", "MnTPA")):
            self.assertEqual(amount(figure, unit), (5e6, 5e6, "tonnes/annum"))
        self.assertEqual(amount("0.52", "MnT"), amount("5.2", "lakh tons"))
        self.assertEqual(amount("2,023", "kt"), (2.023e6, 2.023e6, "tonnes"))
        self.assertEqual(amount("974", "Rs./t")[2], amount("974", "Rs/tonne")[2])
        self.assertEqual(amount("120", "INR per ton")[2], amount("120", "Rs/tonne")[2])

    def test_a_dollar_figure_is_not_rupees(self):
        self.assertEqual(amount("$347 million", ""), (3.47e8, 3.47e8, "USD"))

    def test_a_fall_is_below_zero(self):
        self.assertEqual(amount("3-4%", "%", negative=True), (-4, -3, "%"))

    def test_a_phrase_is_not_a_number(self):
        for figure in ("high single digit", "double", "two-thirds to three-fourths", "18 of 24"):
            self.assertIsNone(amount(figure, "%"))


CALL = "Revenue was INR 1,890 crores. We have done approximately 9.7 billion. Margins were high double-digit teen."


class VerifyTests(unittest.TestCase):
    def held(self, figure, unit, quote, text=CALL, source="transcript"):
        return verified_facts([fact(figure, unit, quote)], text, source)[0]["held"]

    def test_a_figure_in_its_sentence_passes(self):
        self.assertIsNone(self.held("INR 1,890 crores", "Rs crore", "Revenue was INR 1,890 crores."))

    def test_a_figure_the_model_made_or_corrected_is_held(self):
        # Dixon, Q2 FY27: "high double-digit teen" read as 13-19%, "9.7 billion" phones as 9.7 million.
        self.assertEqual(self.held("13-19%", "%", "Margins were high double-digit teen."), "figure not in its quote")
        self.assertEqual(
            self.held("9.7 million", "units", "We have done approximately 9.7 billion."), "figure not in its quote")

    def test_part_of_a_longer_number_is_not_the_figure(self):
        self.assertEqual(self.held("890", "Rs crore", "Revenue was INR 1,890 crores."), "figure not in its quote")

    def test_a_number_run_into_its_unit_is_found(self):
        self.assertIsNone(self.held("24", "%", "Margin at 24% now", "Margin at 24% now. Rs6,000crores spent"))
        self.assertIsNone(self.held("6,000", "Rs crore", "now Rs 6,000 crores spent", "now Rs6,000crores spent"))

    def test_a_sentence_not_in_the_document_is_held(self):
        self.assertEqual(self.held("24%", "%", "Margin will be 24% next year"), "quote not in the document")

    def test_a_sentence_over_a_page_break_is_found(self):
        said = "volumes rose to 11.3 million tons as compared to 9.49 million tons"
        broken = "Volumes rose to 11.3 million JK Cement Limited October 27, 2026 {} tons as compared to 9.49 million tons."
        self.assertIsNone(self.held("11.3", "million tons", said, broken.format("Page 3 of 19")))
        self.assertEqual(
            self.held("11.3", "million tons", said, broken.format("may reach")), "quote not in the document")

    def test_a_table_row_names_its_figure(self):
        deck = "Particulars   Q2 FY27   Q1 FY27\nARPOB (Rs.)   48,277   47,950\nNet debt   5,614   4,601"
        self.assertIsNone(self.held("48,277", "Rs", "ARPOB (Rs.) ... 48,277 ... Q2 FY27", deck, "presentation"))
        self.assertIsNotNone(self.held("48,277", "Rs", "Net debt 48,277", deck, "presentation"))

    def test_a_chart_figure_away_from_its_label_is_held(self):
        # Trent's 41 is gross, Hindustan Unilever's 40% covers two boxes (Q2 FY27): the slide's text cannot say.
        trent = "Zudio\n11   41\nH1   H1\nFY27   FY27\n11   36\nGross Added   Net Added"
        self.assertEqual(
            self.held("41", "stores", "41 H1 FY27 Net Added", trent, "presentation"), "label not on the figure's row")
        hul = "Consumption   Premiumisation   Market Making\nMORE USAGE   MORE BENEFITS   MORE USERS\n40% delta   40% delta"
        self.assertIsNotNone(self.held("40%", "%", "Premiumisation MORE BENEFITS 40% delta", hul, "presentation"))

    def test_a_row_is_known_by_the_metrics_name_where_the_quote_gives_only_the_column(self):
        deck = "Particulars   FY26   H1 FY27\nOccupied Beds   2,450   2,903\nCensus Beds   3,845   4,508"
        said = [fact("2,903", "beds", "H1 FY27 2,903", metric=metric, period="H1 FY27") for metric in ("occupied beds", "census beds")]
        self.assertEqual([f["held"] for f in verified_facts(said, deck, "presentation")],
                         [None, "label not on the figure's row"])

    def test_a_row_sharing_only_letters_is_not_the_figures(self):
        # Bajaj Finance, Q2 FY27: the row below's figures were given to "Captive 2W & 3W Finance".
        deck = "Captive 2W & 3W Finance   503   7.12%\nOpen Market 2W & 3W Finance   173   1.17%"
        self.assertIsNotNone(self.held("1.17%", "%", "Captive 2W & 3W Finance ... 1.17%", deck, "presentation"))
        self.assertIsNone(self.held("7.12%", "%", "Captive 2W & 3W Finance ... 7.12%", deck, "presentation"))
        self.assertIsNone(self.held("3,686", "Rs crore", "T&D 3,686", "T&D:   3,686   4,080", "presentation"))

    def test_a_slide_figure_carries_its_page(self):
        deck = "Cover\fARPOB (Rs.)   48,277   47,950\fNet debt   5,614"
        facts = verified_facts([fact("5,614", "Rs crore", "Net debt 5,614")], deck, "presentation")
        self.assertEqual((facts[0]["held"], facts[0]["page"]), (None, 3))

    def test_the_companys_figure_is_not_taken_from_a_slide_of_rivals(self):
        # Park Hospital, Q2 FY27: Manipal's 68% on "Peer Benchmarking: Operational" was read as Park's.
        for title, held in (("Peer Benchmarking: Operational", "a slide of rivals"), ("PEER COMPARISON", "a slide of rivals"),
                            ("Occupancy", None), ("Our benchmark project", None)):
            with self.subTest(title):
                deck = f"Cover\f\n  {title}\nOccupancy   68%\nnote: ahead of peers"
                found = verified_facts([fact("68%", "%", "Occupancy 68%"), fact("68%", "%", "Occupancy 68%", scope="Delhi")], deck, "presentation")
                self.assertEqual([f["held"] for f in found], [held, None])  # a part of its own is named

    def test_a_slides_sentence_is_found_over_its_line_breaks(self):
        deck = "Star revenues grew by over 20% during\nthe quarter. The sales mix"
        self.assertIsNone(self.held("20%", "%", "revenues grew by over 20% during the quarter", deck, "presentation"))

    def test_a_date_is_not_a_figure(self):
        call = "we are confident of commissioning in the first half of FY28, within September 2027"
        for date in ("first half of FY28", "within September 2027"):
            self.assertEqual(self.held(date, "period", call, call), "a date")

    def test_a_figure_about_nobody_is_held(self):
        said = fact("INR 1,890 crores", "Rs crore", "Revenue was INR 1,890 crores.", scope="scope")
        self.assertEqual(verified_facts([said], CALL, "transcript")[0]["held"], "no scope")

    def test_a_number_of_nothing_is_held(self):
        self.assertEqual(self.held("1,890", "", "Revenue was INR 1,890 crores."), "no unit")


class SlideTests(unittest.TestCase):
    def slide(self, *words):
        page = mock.Mock()
        page.rect.width = 1500
        page.get_text.return_value = [(x, y, x + 10 * len(word), y + 20, word, 0, 0, 0) for x, y, word in words]
        return slide_text(page).splitlines()

    def test_a_figure_stays_under_its_label(self):
        # Marico, Q2 FY27: the PDF lists the right-hand column's label last, beside the left one's figure.
        lines = self.slide((900, 100, "Digital-First"), (900, 300, "1150"), (100, 300, "500+"), (100, 100, "Premium"))
        self.assertEqual([line.split() for line in lines], [["Premium", "Digital-First"], ["500+", "1150"]])
        self.assertEqual(lines[0].index("Digital-First"), lines[1].index("1150"))

    def test_a_tables_row_is_one_line(self):
        lines = self.slide((800, 104, "51.0%"), (100, 100, "Kotak"), (170, 100, "Investments"), (100, 130, "Insurance"))
        self.assertEqual([line.split() for line in lines], [["Kotak", "Investments", "51.0%"], ["Insurance"]])


class ColumnTests(unittest.TestCase):
    """A table's figure given the period of another column, and the half of a slide that was cut from its headings."""

    TABLE = ("Operational Performance\nTelangana\nParticulars  FY26  H1 FY27  Q2 FY26  Q1 FY27  Q2 FY27\n"
             "Bed Capacity#  1,882  2,669  1,882  2,669  2,669\nARPOB(Rs.)  69,450  76,327  65,396  77,009  75,731\n"
             "EBITDA margin  30.4%  28.2%  31.0%  29.5%  27.0%\nEBIT margin  29.5%  28.0%  30.4%  29.0%  26.0%\n")

    def held(self, figure, period, metric="ARPOB", unit="Rs", table=None, quote=None):
        row = fact(figure, unit, quote or f"{metric} {figure}", metric=metric, period=period)
        return verified_facts([row], table or self.TABLE, "presentation")[0]["held"]

    def test_a_sentence_that_names_its_period_is_not_judged_by_a_table_beside_it(self):
        said = "ARPOB for the group stood at 65,396 in Q2 FY27 against the plan"
        self.assertIsNone(self.held("65,396", "Q2 FY27", table=self.TABLE + said, quote=said))
        self.assertEqual(self.held("65,396", "Q1 FY27", table=self.TABLE + said, quote=said), "another column's period")

    def test_of_two_slides_the_one_with_the_period_is_the_figures(self):
        other = "Highlights of the Company\nParticulars  FY26  H1 FY27  Q2 FY26\nARPOB(Rs.)  75,731  76,327  65,396\n\f"
        row = fact("75,731", "Rs", "ARPOB 75,731", metric="ARPOB", period="Q2 FY27")
        found = verified_facts([row], other + self.TABLE, "presentation")[0]
        self.assertEqual((found["held"], found["page"]), (None, 2))

    def test_a_sentence_with_no_period_is_not_judged_by_the_table(self):
        said = "ARPOB reached its highest ever level of 65,396 on better case mix"
        self.assertIsNone(self.held("65,396", "Q2 FY27", table=self.TABLE + said, quote=said))
        self.assertEqual(self.held("65,396", "Q2 FY27", quote="ARPOB(Rs.) 69,450 76,327 65,396 77,009 75,731"), "another column's period")

    def test_a_hundred_percent_is_no_count_of_a_hundred(self):
        text = "Our goals\n100% operating hotels will have waste management\n"
        row = fact("100", "hotels", "100 operating hotels", metric="operating hotels")
        self.assertIsNotNone(verified_facts([row], text, "presentation")[0]["held"])
        self.assertIsNone(verified_facts([row], text.replace("100%", "100"), "presentation")[0]["held"])

    def test_a_half_year_by_any_name_is_a_column(self):
        table = "Summary\nParticulars  Q2 FY27  6M FY27  6M FY26\nGross margin %  34.6%  34.3%  38.9%\n"
        self.assertIsNone(self.held("34.3%", "6M FY27", "gross margin", "%", table, "Gross margin % 34.3%"))
        self.assertEqual(self.held("34.3%", "6M FY26", "gross margin", "%", table, "Gross margin % 34.3%"), "another column's period")

    def test_a_figure_stands_under_its_own_period(self):
        for figure, period in (("69,450", "FY26"), ("76,327", "H1 FY27"), ("65,396", "Q2 FY26"), ("75,731", "Q2 FY27")):
            self.assertIsNone(self.held(figure, period), period)
        for figure, period in (("69,450", "Q2 FY27"), ("76,327", "Q2 FY26"), ("65,396", "Q1 FY27")):
            self.assertEqual(self.held(figure, period), "another column's period", period)

    def test_a_line_is_known_by_its_quote_where_the_model_spelt_its_name_out(self):
        self.assertEqual(self.held("69,450", "Q2 FY27", "average revenue per occupied bed", quote="ARPOB(Rs.) 69,450"),
                         "another column's period")

    def test_a_number_in_several_columns_fits_any_of_them(self):
        for period in ("H1 FY27", "Q1 FY27", "Q2 FY27"):
            self.assertIsNone(self.held("2,669", period, "bed capacity", "beds", quote="Bed Capacity# 2,669"))
        self.assertIsNotNone(self.held("2,669", "FY26", "bed capacity", "beds", quote="Bed Capacity# 2,669"))

    def test_another_lines_row_does_not_judge_a_figure(self):
        self.assertIsNone(self.held("29.5%", "Q1 FY27", "EBITDA margin", "%"))

    def test_what_is_not_a_plain_table_is_not_judged(self):
        for table in ("Q2FY27  H1FY27\nARPOB rose to 48,277 in Q2FY27 from 42,016",  # a sentence
                      "Sept 2026  Sept 2025\nARPOB  48,277  42,016",                 # headings this does not read
                      "FY2026-27  FY2025-26\nARPOB  48,277  42,016",
                      "Q2 FY27  Q2 FY26\nARPOB  48,277  42,016  14.9%"):              # a column with no heading
            self.assertIsNone(self.held("48,277", "Q1 FY26", table=table), table)

    def test_a_growth_stands_under_a_heading_that_names_no_period(self):
        table = "Q2 FY27  YoY Growth  H1 FY27  YoY Growth\nProfit After Tax  550  31%  1,180  28%"
        self.assertIsNone(self.held("31%", "Q2 FY27", "profit after tax growth yoy", "%", table, "Profit After Tax 550 31%"))

    def test_a_comparison_with_a_period_is_not_that_periods_column(self):
        table = "Particulars  Q2 FY26  Q2 FY27  Var. vs FY26  H1 FY26  H1 FY27  Var. vs FY26\nTotal Revenue  2,124  2,566  21%  4,226  4,986  18%"
        self.assertIsNone(self.held("21%", "Q2 FY27", "total revenue growth yoy", "%", table, "Total Revenue 2,124 2,566 21%"))
        self.assertIsNone(self.held("4,986", "H1 FY27", "total revenue", "Rs crore", table, "Total Revenue 4,986"))
        self.assertEqual(self.held("4,986", "H1 FY26", "total revenue", "Rs crore", table, "Total Revenue 4,986"), "another column's period")

    def test_the_lower_half_of_a_slide_keeps_its_headings(self):
        slide = self.TABLE + "".join(f"Line {chr(97 + n)}  {n}01  {n}02  {n}03  {n}04  {n}05\n" for n in range(1, 25))
        upper, lower = halves(slide + "\f", "presentation")
        self.assertTrue(lower.startswith("Operational Performance\nTelangana\nParticulars  FY26  H1 FY27"))
        self.assertNotIn("69,450", lower)
        self.assertEqual({line for piece in (upper, lower) for line in piece.splitlines()}, set((slide + "\f").splitlines()))
        self.assertLess(len(lower), len(slide))

    def test_several_slides_are_halved_between_them(self):
        one, two = halves("first  1\n" * 50 + "\f" + "second  2\n" * 60 + "\f", "presentation")
        self.assertEqual(("second" in one, "first" in two), (False, False))

    def test_a_call_is_halved_without_headings(self):
        text = "".join(f"line {n}\n" for n in range(100))
        self.assertEqual("".join(halves(text, "transcript")), text)


class OwnerAndMoveTests(unittest.TestCase):
    def check(self, deck, *said):
        return verified_facts(list(said), deck, "presentation")

    def test_a_move_is_not_the_level(self):
        deck = "Q2 Gross margin up 10.5%, up 70 bps\nGross margin at 64.1%\nGross margin growth 10.5%"
        moved, level, growth = self.check(
            deck, fact("10.5%", "%", "Q2 Gross margin up 10.5%", metric="gross margin"),
            fact("64.1%", "%", "Gross margin at 64.1%", metric="gross margin"),
            fact("10.5%", "%", "Q2 Gross margin up 10.5%", metric="gross margin growth yoy"))
        self.assertEqual([one["held"] for one in (moved, level, growth)], ["a move, not a level", None, None])

    def test_a_made_up_name_is_no_part(self):
        deck = "ARPOB(Rs.)  85,320  51,640"
        for scope, held in (("hospital unit, column 7", "no scope"), ("Unit 2", None)):
            row = fact("85,320", "Rs", "ARPOB(Rs.) 85,320", metric="ARPOB") | {"scope": scope}
            self.assertEqual(self.check(deck, row)[0]["held"], held)

    def test_of_several_slides_the_one_that_names_the_part_is_the_figures(self):
        deck = "Hyderabad\nOccupancy 65%\fBangalore\nOccupancy 65%\fOccupancy 65%"
        for scope, page in (("Bangalore", 2), ("Hyderabad", 1), ("company", 1)):
            row = fact("65%", "%", "65% Occupancy", metric="occupancy") | {"scope": scope}
            self.assertEqual(self.check(deck, row)[0]["page"], page, scope)


class NeighbourTests(unittest.TestCase):
    def test_of_two_slides_a_figure_is_on_the_one_its_parts_other_figures_are_on(self):
        deck = "Hyderabad Chennai\nOccupancy 71% 65%\fHyderabad\nOccupancy 71%\nOperating Beds 944\nARPP 206,279"
        said = [fact("71%", "%", "71% Occupancy", metric="occupancy"), fact("944", "beds", "Operating Beds 944", metric="operating beds"),
                fact("206,279", "Rs", "ARPP 206,279", metric="ARPP")]
        found = verified_facts([one | {"scope": "Hyderabad"} for one in said], deck, "presentation")
        self.assertEqual([one["page"] for one in found], [2, 2, 2])


class PartTests(unittest.TestCase):
    def test_a_slide_is_never_split_between_parts(self):
        deck = "\f".join(f"slide {n}\n" + "figure " * 300 for n in range(8))
        pieces = parts(deck, "presentation")
        self.assertGreater(len(pieces), 1)
        self.assertEqual(sum(piece.count("slide ") for piece in pieces), 8)
        self.assertTrue(all(piece.startswith("slide ") for piece in pieces))

    def test_parts_hold_every_line_once_within_the_limit(self):
        text = "\n".join(f"line {n} of the call" for n in range(3000))
        pieces = parts(text, "transcript")
        self.assertGreater(len(pieces), 1)
        self.assertEqual("".join(pieces), text)
        self.assertLessEqual(max(len("".join(p.split())) for p in pieces), PART_CHARACTERS["transcript"])

    def test_a_part_too_full_for_one_reply_is_read_in_halves(self):
        # Kotak's deck, Q2 FY27: 7,000 characters of table overflowed the reply.
        part, asked = "".join(f"row {n} of figures\n" for n in range(400)), []

        def reply(*args, **_):
            asked.append(args[-1])
            if len(args[-1]) > 2000:
                raise ExtractionError("reply hit the output limit")
            return [{"n": len(asked)}], {"completion_tokens": 1}

        with mock.patch("sentiment.company_facts.request_facts", side_effect=reply):
            facts, usages = read_part(None, None, "KOTAKBANK", "presentation", "2026-10-24", "Q2 FY27", part)
        read = [piece for piece in asked if len(piece) <= 2000]
        self.assertEqual({line for piece in read for line in piece.splitlines()}, set(part.splitlines()))
        self.assertEqual((len(facts), len([use for use in usages if use])), (len(read), len(read)))

    def test_a_reply_that_lists_as_many_as_it_may_is_read_again_in_halves(self):
        def reply(*args, **_):
            return [{}] * (MAX_FACTS if len(args[-1]) > 3000 else 80), {"cost": 1}

        with mock.patch("sentiment.company_facts.request_facts", side_effect=reply):
            facts, usages = read_part(None, None, "KIMS", "presentation", "2026-11-04", "Q2 FY27", "a row\n" * 800)
        self.assertEqual((len(facts), len(usages)), (160, 3))

    def test_a_short_part_that_still_fails_is_an_error(self):
        with mock.patch("sentiment.company_facts.request_facts", side_effect=ExtractionError("cut")), \
                self.assertRaises(ExtractionError):
            read_part(None, None, "X", "presentation", "2026-10-24", "Q2 FY27", "a\n" * 100)

    def test_one_unreadable_section_is_recorded_and_the_rest_of_the_part_kept(self):
        # KIMS's deck, 19 Dec 2026: one section's reply never ended, and the whole deck was lost.
        part = "".join(f"row {n}\n" for n in range(600)) + "BAD section\n"

        def reply(*args, **_):
            if "BAD" in args[-1]:
                raise ExtractionError("cut", cost_usd=0.003)
            return [fact("10%", "%", "Revenue growth 10%")], {"cost": 0.001}

        with mock.patch("sentiment.company_facts.request_facts", side_effect=reply):
            facts, usages = read_part(None, None, "KIMS", "presentation", "2026-11-04", "Q2 FY27", part, last=True)
        held = [f["held"] for f in verified_facts(facts, "Revenue growth 10%", "presentation")]
        self.assertEqual(sorted(held, key=str), [None, UNREAD])
        self.assertIn("row 45", next(f["quote"] for f in facts if f.get("held")))  # where to look
        # The replies that could not be used were paid for too.
        failed = sum(use["cost"] == 0.003 for use in usages)
        self.assertGreater(failed, 1)
        self.assertEqual(len(usages), failed + len(facts) - 1)

    def test_a_figure_said_twice_is_kept_once_and_the_checked_one_wins(self):
        base = fact("24%", "%", "x") | {"value_low": 24, "value_high": 24, "base_unit": "%"}
        self.assertEqual([f["held"] for f in unique([base | {"held": "no"}, base | {"held": None}])], [None])

    def test_one_line_in_two_versions_of_the_accounts_is_two_facts(self):
        # KEC, Q2 FY27: EBITDA fell 45% standalone and 37% consolidated; a shared figure must not merge them.
        base = fact("45%", "%", "x") | {"value_low": 45, "value_high": 45, "base_unit": "%", "held": None}
        self.assertEqual(len(unique([base | {"basis": "standalone"}, base | {"basis": "consolidated"}])), 2)


if __name__ == "__main__":
    unittest.main()
