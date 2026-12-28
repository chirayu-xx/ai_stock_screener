import assert from "node:assert/strict";
import test from "node:test";

import {
  breadthBand,
  industryPath,
  quadrantCounts,
  quadrantLabel,
  requestedIndustry,
  rotationDomain,
  industryFromDirectory,
  sortIndustries,
  stageMix,
  stockIndustry,
  levelRows,
  visibleIndustries,
  withLiveDay,
} from "./industries.mjs";

const ROWS = [
  { slug: "pharmaceuticals", name: "Pharmaceuticals", sector: "Healthcare", count: 142, rs: 90, m1: 9.3, rotation: { quadrant: "leading", rs_ratio: 105.9 } },
  { slug: "cement-cement-products", name: "Cement & Cement Products", sector: "Construction Materials", count: 40, rs: 40, m1: -2.1, rotation: { quadrant: "lagging", rs_ratio: 96 } },
  { slug: "dairy-products", name: "Dairy Products", sector: "Fast Moving Consumer Goods", count: 12, rs: null, m1: 1.0, rotation: { quadrant: "improving", rs_ratio: 98.5 } },
  { slug: "shipping", name: "Shipping", sector: "Services", count: 2, rs: 70, m1: 4.0, rotation: null },
];

test("a stock's industry links to its page only when the pages group by it", () => {
  const nse = { SBCL: "Other Electrical Equipment" };
  assert.deepEqual(stockIndustry(nse, "SBCL", "Electrical Equipment & Parts"), {
    name: "Other Electrical Equipment",
    slug: "other-electrical-equipment",
  });
  // Not classified by NSE: Yahoo's words, and no NSE page groups by them.
  assert.deepEqual(stockIndustry(nse, "ODDCO.BO", "Conglomerates"), { name: "Conglomerates", slug: null });
  // No map (the US, or the map not published): the snapshot's industry is the page's.
  assert.deepEqual(stockIndustry({}, "AAPL", "Consumer Electronics"), { name: "Consumer Electronics", slug: "consumer-electronics" });
  assert.deepEqual(stockIndustry(null, "AAPL", "Oil & Gas E&P"), { name: "Oil & Gas E&P", slug: "oil-gas-ep" }); // workers/sectors.sector_slug gives the same
  assert.equal(stockIndustry(nse, "AAPL", null), null);
});

test("a stock in a sub-industry names that, not the wider industry", () => {
  const nse = { BHARATFORG: "Auto Components & Equipments", RAJRATAN: "Auto Components & Equipments" };
  const subs = { BHARATFORG: "Forgings & Castings" };
  assert.deepEqual(stockIndustry(nse, "BHARATFORG", "Auto Parts", subs), {
    name: "Forgings & Castings",
    slug: "auto-components-equipments--forgings-castings",
  });
  // In no group: the wider industry, as before; and before the map has `subs` at all.
  assert.equal(stockIndustry(nse, "RAJRATAN", "Auto Parts", subs).name, "Auto Components & Equipments");
  assert.equal(stockIndustry(nse, "BHARATFORG", "Auto Parts", undefined).name, "Auto Components & Equipments");
});

test("an industry's page is the Industries page with its slug, and only a slug is taken back", () => {
  assert.equal(industryPath("cement-cement-products"), "/industries?industry=cement-cement-products");
  assert.equal(requestedIndustry(new URLSearchParams("industry=shipping")), "shipping");
  assert.equal(requestedIndustry(new URLSearchParams("industry=../directory")), null);
  assert.equal(requestedIndustry(new URLSearchParams("industry=Shipping")), null);
  assert.equal(requestedIndustry(new URLSearchParams("")), null);
  assert.equal(requestedIndustry(null), null);
});

test("small industries hide until asked for; signal and search narrow the rest", () => {
  assert.deepEqual(visibleIndustries(ROWS).map((row) => row.slug), ["pharmaceuticals", "cement-cement-products", "dairy-products"]);
  assert.equal(visibleIndustries(ROWS, { all: true }).length, 4);
  assert.deepEqual(visibleIndustries(ROWS, { signal: "lagging" }).map((row) => row.slug), ["cement-cement-products"]);
  assert.deepEqual(visibleIndustries(ROWS, { query: " consumer " }).map((row) => row.slug), ["dairy-products"]);
  assert.deepEqual(visibleIndustries(ROWS, { query: "CEMENT" }).map((row) => row.slug), ["cement-cement-products"]);
});

test("quadrant counts are the signal filter's figures", () => {
  assert.deepEqual(quadrantCounts(ROWS), { leading: 1, weakening: 0, lagging: 1, improving: 1 });
});

test("sorting puts the largest first and a missing figure last", () => {
  assert.deepEqual(sortIndustries(ROWS, "rs").map((row) => row.slug), ["pharmaceuticals", "shipping", "cement-cement-products", "dairy-products"]);
  assert.equal(sortIndustries(ROWS, "name")[0].name, "Cement & Cement Products");
  // Signal: leading, then improving, weakening, lagging; no signal last.
  assert.deepEqual(sortIndustries(ROWS, "rotation").map((row) => row.slug), ["pharmaceuticals", "dairy-products", "cement-cement-products", "shipping"]);
  // The other way round, and what has no figure is still last.
  assert.deepEqual(sortIndustries(ROWS, "rs", "asc").map((row) => row.slug), ["cement-cement-products", "shipping", "pharmaceuticals", "dairy-products"]);
  assert.equal(sortIndustries(ROWS, "name", "desc")[0].name, "Shipping");
  assert.equal(ROWS[0].slug, "pharmaceuticals", "the input is not reordered");
});

test("an industry is drawn from the table's row until its own object lands", () => {
  const directory = {
    run_date: "2026-12-22",
    last_session: "2026-12-22",
    industries: [
      { slug: "pharma", name: "Pharma", parent: null, m: ["SUN", "COHANCE"] },
      { slug: "pharma--cdmo", name: "CDMO", parent: "pharma", m: ["COHANCE"] },
      { slug: "old", name: "Old", parent: null },
    ],
  };
  const pharma = industryFromDirectory(directory, "pharma");
  assert.deepEqual(pharma.members.map((member) => member.s), ["SUN", "COHANCE"]);
  assert.deepEqual(pharma.subs.map((sub) => sub.slug), ["pharma--cdmo"]);
  assert.equal(pharma.level, undefined, "the charts are the object's alone");
  assert.equal(industryFromDirectory(directory, "pharma--cdmo").parent_name, "Pharma");
  assert.equal(industryFromDirectory(directory, "old"), null, "published before rows named their stocks");
  assert.equal(industryFromDirectory(directory, "nope"), null);
  assert.equal(industryFromDirectory(null, "pharma"), null);
});

test("a breadth share is tinted only outside 40-60%, twice as strong from 75% or under 25%", () => {
  assert.deepEqual(breadthBand(80), { tone: "positive", strength: 2 });
  assert.deepEqual(breadthBand(60), { tone: "positive", strength: 1 });
  assert.equal(breadthBand(50), null);
  assert.deepEqual(breadthBand(40), { tone: "negative", strength: 1 });
  assert.deepEqual(breadthBand(0), { tone: "negative", strength: 2 });
  assert.equal(breadthBand(null), null);
});

test("each quadrant has a word and a tone; improving stays neutral", () => {
  assert.deepEqual(quadrantLabel("leading"), { label: "Leading", tone: "positive" });
  assert.deepEqual(quadrantLabel("weakening"), { label: "Weakening", tone: "caution" });
  assert.deepEqual(quadrantLabel("improving"), { label: "Improving", tone: null });
  assert.equal(quadrantLabel(undefined), null);
});

test("the rotation chart is square around 100 and never narrower than ±2", () => {
  assert.deepEqual(rotationDomain([{ rs_ratio: 100.5, rs_momentum: 99.8 }]), [97.5, 102.5]);
  assert.deepEqual(rotationDomain([{ rs_ratio: 106, rs_momentum: 97 }]), [93, 107]);
  assert.deepEqual(rotationDomain([]), [97.5, 102.5]);
});

test("the stage mix is in stage order with each share of the staged members", () => {
  const mix = stageMix({ "Stage 4": 2, "Stage 2": 1, "S2 Candidate": 1, "Stage 3": 0 });
  assert.deepEqual(mix.map((row) => row.stage), ["S2 Candidate", "Stage 2", "Stage 4"]);
  assert.equal(mix[2].share, 0.5);
  assert.deepEqual(stageMix(null), []);
});

test("the detailed level puts each split industry's sub-industries in its place", () => {
  const rows = [
    { slug: "pharmaceuticals", name: "Pharmaceuticals", parent: null, count: 9 },
    { slug: "pharmaceuticals--formulations", name: "Formulations", parent: "pharmaceuticals", count: 5 },
    { slug: "pharmaceuticals--api", name: "API", parent: "pharmaceuticals", count: 4 },
    { slug: "steel", name: "Steel", parent: null, count: 3 },
  ];
  assert.deepEqual(levelRows(rows, "nse").map((row) => row.slug), ["pharmaceuticals", "steel"]);
  const detailed = levelRows(rows, "detailed");
  assert.deepEqual(detailed.map((row) => row.slug), ["pharmaceuticals--formulations", "pharmaceuticals--api", "steel"]);
  assert.equal(detailed[0].parentName, "Pharmaceuticals");
  assert.equal(detailed[2].parentName, undefined);
  assert.deepEqual(visibleIndustries(detailed, { query: "pharma" }).map((row) => row.slug), [
    "pharmaceuticals--formulations",
    "pharmaceuticals--api",
  ]);
});

test("a sub-industry's slug passes the query and the object gate", () => {
  assert.equal(requestedIndustry(new URLSearchParams("industry=pharmaceuticals--formulations")), "pharmaceuticals--formulations");
});

test("a later session's live change is the 1D; one with no reading has none; the close stands otherwise", () => {
  const rows = [{ slug: "gas", d1: 8.4 }, { slug: "coal", d1: 1 }];
  const live = [{ slug: "gas", session: "2026-12-28", d1: -0.5 }];
  assert.deepEqual(withLiveDay(rows, "2026-12-24", live), { session: "2026-12-28", rows: [{ slug: "gas", d1: -0.5 }, { slug: "coal", d1: null }] });
  for (const none of [null, [], [{ ...live[0], session: "2026-12-24" }]]) assert.deepEqual(withLiveDay(rows, "2026-12-24", none), { session: null, rows });
});
