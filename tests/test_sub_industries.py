import json
import re
import unittest

from screener.brsr import filings, product_lines
from workers import sub_industries as w
from workers.sectors import sector_slug

# Section A item 17 as the SEBI utility writes it (SBCL's filing, 11 Aug 2026, trimmed),
# with the next section's first fact after it.
XML = """<xbrli:xbrl>
<in-capmkt:DescriptionOfMainActivity contextRef="D_BusinessActivities1">Manufacture</in-capmkt:DescriptionOfMainActivity>
<in-capmkt:ProductOrServiceSoldByTheEntity contextRef="D_ProductServiceSold1">Manufacture of Thermostatic Bimetal/ Trimetal Strips/Parts</in-capmkt:ProductOrServiceSoldByTheEntity>
<in-capmkt:NICCodeOfProductOrServiceSoldByTheEntity contextRef="D_ProductServiceSold1">24204</in-capmkt:NICCodeOfProductOrServiceSoldByTheEntity>
<in-capmkt:PercentageOfTotalTurnoverForProductOrServiceSold contextRef="D_ProductServiceSold1" unitRef="pure" decimals="INF">0.4993</in-capmkt:PercentageOfTotalTurnoverForProductOrServiceSold>
<in-capmkt:ProductOrServiceSoldByTheEntity contextRef="D_ProductServiceSold2">EB welded shunt &amp;
  Strips</in-capmkt:ProductOrServiceSoldByTheEntity>
<in-capmkt:NICCodeOfProductOrServiceSoldByTheEntity contextRef="D_ProductServiceSold2">NIC 24201</in-capmkt:NICCodeOfProductOrServiceSoldByTheEntity>
<in-capmkt:PercentageOfTotalTurnoverForProductOrServiceSold contextRef="D_ProductServiceSold2" unitRef="pure" decimals="INF">0.5004</in-capmkt:PercentageOfTotalTurnoverForProductOrServiceSold>
<in-capmkt:ProductOrServiceSoldByTheEntity contextRef="D_ProductServiceSold3"></in-capmkt:ProductOrServiceSoldByTheEntity>
<in-capmkt:NumberOfLocations contextRef="D_NationalMember">3</in-capmkt:NumberOfLocations>
</xbrli:xbrl>"""


def lines(*names):
    return [{"name": name, "nic": "2100", "share": 50.0} for name in names]


class BrsrTests(unittest.TestCase):
    def test_product_lines(self):
        self.assertEqual(product_lines(XML), [
            {"name": "EB welded shunt & Strips", "nic": "24201", "share": 50.0},
            {"name": "Manufacture of Thermostatic Bimetal/ Trimetal Strips/Parts", "nic": "24204", "share": 49.9},
        ])

    def test_shares_filed_as_percentages_stay(self):
        xml = XML.replace(">0.4993<", ">60<").replace(">0.5004<", ">40<")
        self.assertEqual([line["share"] for line in product_lines(xml)], [60.0, 40.0])

    def test_filings_keep_the_latest_year(self):
        index = {"data": [
            {"symbol": "A", "xbrlFile": "https://x/a-2025.xml", "fyTo": 2025, "submissionDate": "1"},
            {"symbol": "A", "xbrlFile": "https://x/a-2026.xml", "fyTo": 2026, "submissionDate": "2"},
            {"symbol": "B", "xbrlFile": "-", "fyTo": 2026},
        ]}
        self.assertEqual(filings(index), {"A": {"xbrl": "https://x/a-2026.xml", "fy": 2026, "filed": "2"}})


class ListTests(unittest.TestCase):
    def test_parse_draft_enforces_the_rules(self):
        symbols = {f"S{n}" for n in range(12)}
        reply = {"sub_industries": [
            {"name": "  Formulations ", "symbols": ["S0", "S1", "S2", "S3", "S0", "X"]},
            {"name": "API", "symbols": ["S4", "S5", "S6", "S1"]},  # S1 already placed
            {"name": "Tiny", "symbols": ["S7", "S8"]},  # under MIN_GROUP: folded into the largest
            {"name": "", "symbols": ["S9"]},
        ]}
        self.assertEqual(w.parse_draft(reply, symbols), {
            "Formulations": ["S0", "S1", "S2", "S3", "S7", "S8"],
            "API": ["S4", "S5", "S6"],
        })

    def test_parse_draft_with_no_group_big_enough(self):
        self.assertEqual(w.parse_draft({"sub_industries": [{"name": "A", "symbols": ["S0"]}]}, {"S0", "S1"}), {})

    def test_max_groups(self):
        self.assertEqual([w.max_groups(n) for n in (1, 6, 14, 200)], [1, 2, 4, w.MAX_GROUPS])

    def test_draft_skips_small_and_held_industries(self):
        products = {s: {"xbrl": s, "products": lines("Tablets")} for s in ("A1", "A2", "B1", "B2", "B3", "B4", "B5", "B6", "C1")}
        products["C2"] = {"xbrl": "C2", "products": []}  # filed no product: not drafted
        classified = {s: {"basic": s[0]} for s in products}
        asked = []

        def ask(messages, schema, name, max_tokens):
            asked.append(messages[1]["content"].splitlines()[0])
            return {"sub_industries": [{"name": "One", "symbols": ["B1", "B2", "B3"]},
                                       {"name": "Two", "symbols": ["B4", "B5", "B6"]}]}

        saved = []
        out = w.draft(products, classified, ask, held={"industries": {"C": {"C": ["C1"]}}}, save=saved.append)
        self.assertEqual(asked, ["Basic industry: B"])
        self.assertEqual(out["industries"], {
            "A": {"A": ["A1", "A2"]},
            "B": {"One": ["B1", "B2", "B3"], "Two": ["B4", "B5", "B6"]},
            "C": {"C": ["C1"]},
        })
        self.assertEqual(saved[-1]["industries"], out["industries"])

    def test_company_line(self):
        products = [{"name": "API", "nic": "21001", "share": 62.5}, {"name": "Trading", "nic": None, "share": None}]
        self.assertEqual(w.company_line("DIVISLAB", products), "DIVISLAB: API (NIC 21001, 62.5%); Trading")
        self.assertEqual(w.evidence(products), "API (NIC 21001, 62.5%)")


class Rows:
    def __init__(self, rows=None):
        self.rows, self.written = dict(rows or {}), None

    def live_rows(self, name):
        return self.rows

    def put_live_rows(self, name, rows):
        self.written = rows
        return True


class TagTests(unittest.TestCase):
    sub_list = {"version": "v2", "industries": {
        "Pharma": {"API": ["P1"], "Formulations": ["P2"]},
        "Steel": {"Steel": ["S1"]},
    }}

    def setUp(self):
        self.products = {s: {"xbrl": f"{s}.xml", "products": lines(f"{s} product")}
                         for s in ("P1", "P2", "P3", "P4", "S1", "S2", "N1")}
        self.classified = {"P1": {"basic": "Pharma"}, "P2": {"basic": "Pharma"}, "P3": {"basic": "Pharma"},
                           "P4": {"basic": "Pharma"}, "S1": {"basic": "Steel"}, "S2": {"basic": "Steel"},
                           "N1": {"basic": "Not drafted"}}

    def test_due_tags(self):
        held = {"P4": {"xbrl": "P4.xml", "version": "v2", "basic": "Pharma"},  # current
                "S2": {"xbrl": "old.xml", "version": "v2", "basic": "Steel"}}  # revised filing
        due = w.due_tags(self.products, self.classified, self.sub_list, held)
        self.assertEqual([(s, b) for s, b, _ in due], [("P3", "Pharma"), ("S2", "Steel")])

    def test_a_company_no_name_describes_is_never_tagged(self):
        sub_list = {**self.sub_list, "unplaced": ["P3"]}
        due = w.due_tags(self.products, self.classified, sub_list, {})
        self.assertNotIn("P3", [symbol for symbol, _, _ in due])
        self.assertNotIn("P3", w.sub_industries(sub_list, {"P3": {"basic": "Pharma", "sub": "API"}}))

    def test_tag_asks_only_where_there_is_a_choice(self):
        asked = []

        def ask(messages, schema, name, max_tokens):
            asked.append(schema["properties"]["sub_industry"]["enum"])
            return {"sub_industry": "API"}

        repo = Rows()
        counts = w.tag(repo, self.products, self.classified, self.sub_list, ask, limit=10)
        self.assertEqual(asked, [["API", "Formulations"], ["API", "Formulations"]])
        self.assertEqual(counts, {"due": 3, "tagged": 3, "failed": 0})
        self.assertEqual(repo.written["S2"]["sub"], "Steel")
        self.assertEqual(repo.written["P3"]["evidence"], "P3 product (NIC 2100, 50%)")

    def test_a_name_off_the_list_is_not_stored(self):
        repo = Rows()
        counts = w.tag(repo, self.products, self.classified, self.sub_list,
                       lambda *a: {"sub_industry": "Vaccines"}, limit=10)
        self.assertEqual(counts["failed"], 2)
        self.assertEqual(set(repo.written), {"S2"})

    def test_sub_industries_drop_a_tag_whose_name_left_the_list(self):
        tags = {"P3": {"basic": "Pharma", "sub": "API"}, "P4": {"basic": "Pharma", "sub": "Vaccines"},
                "P1": {"basic": "Pharma", "sub": "Formulations"}}  # the list's own assignment wins
        self.assertEqual(w.sub_industries(self.sub_list, tags), {
            "P1": ("Pharma", "API"), "P2": ("Pharma", "Formulations"), "S1": ("Steel", "Steel"),
            "P3": ("Pharma", "API"),
        })


class CheckedInListTests(unittest.TestCase):
    """The checked-in list, as reviewed by hand against each company's filed products (23 Dec 2026)."""

    sub_list = w.load_list()
    # A classification code's wording, or who buys and where, does not say what a company makes (Sansera, 24 Dec 2026).
    SAYS_NOTHING = re.compile(
        r"(?i)n\.e\.c|manufacture of other (articles|pumps)|parts and accessories for motor vehicles \d+%$|not applicable$|operational segment$"
        r"|^other credit granting|^other financial services?( and)? activit|(in)?organic chemical compounds|^chemical sector"
        r"|^manufactur\w* of electronic components|^automotive components and spares"
        r"|^(oem|gm|india|japan|passenger vehicles?|2 ?-?wheelers?|corporate clients|segment ?-? ?[ab]\b) *\S* *\d+%")
    SOURCES = {"BRSR filing", "Results filing", "Annual report", "Investor presentation or call", "Public source", "Company name"}

    def test_a_company_is_in_one_place(self):
        placed = [s for names in self.sub_list["industries"].values() for members in names.values() for s in members]
        self.assertEqual(sorted(placed + self.sub_list["unplaced"]), sorted({*placed, *self.sub_list["unplaced"]}))

    def test_a_group_holds_more_than_one_company_and_a_split_has_two_groups_worth_comparing(self):
        for basic, names in self.sub_list["industries"].items():
            if len(names) > 1:
                self.assertGreater(min(map(len, names.values())), 1, basic)
                self.assertGreater(sum(len(members) >= w.MIN_GROUP for members in names.values()), 0, basic)

    def test_every_company_in_a_split_industry_says_what_put_it_there(self):
        """A company placed from memory was wrong too often (Azad, Aeroflex; 24 Dec 2026): no recorded statement, no group."""
        evidence = json.loads(w.LIST_PATH.with_name("sub_industry_evidence.json").read_text())
        placed = {symbol for names in self.sub_list["industries"].values() if len(names) > 1
                  for members in names.values() for symbol in members}
        self.assertEqual(sorted(placed), sorted(evidence))
        for symbol, (source, says, *_) in evidence.items():
            self.assertIn(source, self.SOURCES, symbol)
            self.assertTrue(says.strip(), symbol)
            self.assertIsNone(self.SAYS_NOTHING.search(says.split(";")[0]), f"{symbol}: {says}")

    def test_a_vague_statement_is_not_evidence(self):
        for says in ("Manufacturing of parts and accessories for motor vehicles 90%", "Manufacture of Other Articles n.e.c. 100%",
                     "Passenger Vehicles 40%; Two Wheelers 31%", "Not Applicable"):
            self.assertIsNotNone(self.SAYS_NOTHING.search(says.split(";")[0]), says)
        self.assertIsNone(self.SAYS_NOTHING.search("Radiator core and Radiator Assembly 94%"))

    def test_an_auto_parts_group_says_auto(self):
        """The stock page shows this name alone: "Forgings & Castings" did not read as an auto company."""
        self.assertEqual([name for name in self.sub_list["industries"]["Auto Components & Equipments"] if not name.startswith("Auto ")], [])

    def test_a_group_page_has_its_own_address(self):
        for basic, names in self.sub_list["industries"].items():
            self.assertEqual(len({sector_slug(name) for name in names}), len(names), basic)

    def test_the_drafts_mistakes_stay_fixed(self):
        """Each was in a group its own filing contradicts."""
        placed = {symbol: name for symbol, (_, name) in w.listed_tags(self.sub_list).items()}
        for symbol, name in {
            "COHANCE": "Contract Development & Manufacturing", "AKUMS": "Contract Development & Manufacturing",
            "MANKIND": "Formulations & Branded Generics", "CONCORDBIO": "API & Intermediates",
            "INDHOTEL": "Luxury & Upper-Upscale Hotels", "MUFIN": "Vehicle Finance", "AGI": "Containers & Tubes",
            "KINGFA": "Films, Packaging & Compounds", "PATELENG": "Heavy Civil & Marine", "HGINFRA": "Roads & Highways",
            "GOKEX": "Apparel Manufacturing & Exports", "JYOTICNC": "CNC & Machine Tools", "INTELLECT": "Software Products & Platforms",
            "SANSERA": "Auto Forgings & Machined Parts", "BHARATFORG": "Auto Forgings & Machined Parts", "RICOAUTO": "Auto Castings",
            "AEROFLEX": "Flexible Hoses & Flow Solutions", "SAMBHV": "Steel Pipes & Tubes", "SWSOLAR": "Solar & Wind EPC",
            "MANINFRA": "Residential & Commercial Development", "INDSWFTLAB": "Formulations & Branded Generics",
        }.items():
            self.assertEqual(placed.get(symbol), name, symbol)
        for symbol in ("GRAVITA", "AZAD", "TIINDIA", "KABRAEXTRU"):
            self.assertIn(symbol, self.sub_list["unplaced"])


class ProductsTests(unittest.TestCase):
    def test_due_filings(self):
        listed = {"A": {"xbrl": "a2"}, "B": {"xbrl": "b1"}, "C": {"xbrl": "c1"}}
        held = {"A": {"xbrl": "a1"}, "B": {"xbrl": "b1"}}
        self.assertEqual([s for s, _ in w.due_filings(listed, held)], ["A", "C"])
        self.assertEqual([s for s, _ in w.due_filings(listed, held, {"A"})], ["C", "A"])


if __name__ == "__main__":
    unittest.main()
