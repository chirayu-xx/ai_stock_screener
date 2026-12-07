import assert from "node:assert/strict";
import test from "node:test";

import { HEADLINE, byNseGroup, groupIndices, indexSlug, indexTicker, isIndexTicker, rankIndices, sectorIndices, sortIndices, stockIndices, withNseIndices } from "./indices.mjs";
import { MAX_RESULTS } from "./search.mjs";

const NSE = [
  "Nifty 50",
  "Nifty Next 50",
  "Nifty Bank",
  "Nifty Midcap 150",
  "Nifty Smallcap 250",
  "Nifty Microcap 250",
  "Nifty 500",
].map((name) => ({ name }));

const names = (term, list = NSE) => rankIndices(list, term).map((index) => index.name);

test("a slug is the label in lower case, with no punctuation", () => {
  assert.equal(indexSlug("Nifty Smallcap 250"), "nifty-smallcap-250");
  assert.equal(indexSlug("Nifty 50"), "nifty-50");
  assert.equal(indexSlug("S&P 500"), "sp-500");
  assert.equal(indexSlug("Dow Jones Industrial"), "dow-jones-industrial");
});

test("a slug is the one workers/index_bars.py names an index's object by", () => {
  // The same vectors are in tests/test_index_bars.py.
  assert.equal(indexSlug("Nifty Oil & Gas"), "nifty-oil-gas");
  assert.equal(indexSlug("Nifty500 Multicap 50:25:25"), "nifty500-multicap-50-25-25");
  assert.equal(indexSlug("NIFTY Midcap 100"), "nifty-midcap-100");
  assert.equal(indexSlug("Nifty India Select 5 Corporate Groups (MAATR)"), "nifty-india-select-5-corporate-groups-maatr");
});

test("every NSE slug is distinct", () => {
  const slugs = NSE.map((index) => indexSlug(index.name));
  assert.equal(new Set(slugs).size, slugs.length);
});

test("a prefix lists the market's indices in its own order", () => {
  assert.deepEqual(names("nif"), NSE.map((index) => index.name));
});

test("a word inside the label finds the index", () => {
  assert.deepEqual(names("smallcap"), ["Nifty Smallcap 250"]);
  assert.deepEqual(names("bank"), ["Nifty Bank"]);
});

test("a trading code finds the index it names, first", () => {
  assert.equal(names("banknifty")[0], "Nifty Bank");
  assert.equal(names("spx", [{ name: "Nasdaq Composite" }, { name: "S&P 500" }])[0], "S&P 500");
});

test("an index is listed once, however many of its terms match", () => {
  const found = names("nifty");
  assert.equal(found.length, new Set(found).size);
  assert.equal(found[0], "Nifty 50");
});

test("no term, no results", () => {
  assert.deepEqual(names(""), []);
  assert.deepEqual(names("   "), []);
});

test("NSE's indices join the directory: a listed one gains its group, the rest follow", () => {
  const directory = [
    { slug: "nifty-50", name: "Nifty 50", members: 50, chart: true },
    { slug: "nifty-midcap-100", name: "Nifty Midcap 100", members: null, chart: true },
  ];
  const nse = [
    { name: "Nifty 50", slug: "nifty-50", group: "Derivatives" },
    { name: "NIFTY Midcap 100", slug: "nifty-midcap-100", group: "Broad market" },
    { name: "Nifty Capital Markets", slug: "nifty-capital-markets", group: "Thematic", members: 20 },
    { name: "Nifty50 USD", slug: "nifty50-usd", group: "Strategy" },
  ];
  const merged = withNseIndices(directory, nse);
  assert.deepEqual(
    merged.map((index) => [index.name, index.group, index.candles, index.members, index.tracked]),
    [
      ["Nifty 50", "Derivatives", true, 50, true],
      ["Nifty Midcap 100", "Broad market", true, null, true],
      // NSE's own index: the count of the list the worker stored for it, none where it stored none.
      ["Nifty Capital Markets", "Thematic", true, 20, false],
      ["Nifty50 USD", "Strategy", true, null, false],
    ],
  );
  assert.equal(merged[2].slug, "nifty-capital-markets");
  assert.deepEqual(withNseIndices(directory, null).map((index) => index.candles), [false, false]);
});

test("an NSE index carries its close and changes; a directory without them gives none", () => {
  const [index] = withNseIndices([], [
    { name: "Nifty Auto", slug: "nifty-auto", group: "Sectoral", last_session: "2026-12-04", close: 27000.5, d1: -0.4, m1: 2.1, y1: null },
  ]);
  assert.deepEqual(index.level, { close: 27000.5, d1: -0.4, m1: 2.1, y1: null, session: "2026-12-04" });
  assert.equal(withNseIndices([], [{ name: "Nifty Auto", slug: "nifty-auto", group: "Sectoral" }])[0].level, null);
});

test("a change sort puts the highest first and an index with no figure last", () => {
  const list = [
    { name: "B", level: { d1: 1 } },
    { name: "a", level: null },
    { name: "C", level: { d1: -2 } },
    { name: "D", level: { d1: 3 } },
  ];
  assert.deepEqual(sortIndices(list, "d1").map((index) => index.name), ["D", "B", "C", "a"]);
  assert.deepEqual(sortIndices(list, "name").map((index) => index.name), ["a", "B", "C", "D"]);
  assert.deepEqual(list.map((index) => index.name), ["B", "a", "C", "D"], "the list itself is left as it was");
});

test("a stock's indices are the directory's own, in its order", () => {
  const directory = [{ slug: "nifty-50" }, { slug: "nifty-capital-markets" }, { slug: "nifty-500" }];
  const symbols = { BSE: ["nifty-500", "nifty-capital-markets"] };
  assert.deepEqual(stockIndices(symbols, "BSE", directory).map((index) => index.slug), ["nifty-capital-markets", "nifty-500"]);
  assert.deepEqual(stockIndices(symbols, "TCS", directory), []);
  assert.deepEqual(stockIndices(null, "BSE", directory), []);
});

test("a page filter can ask for every match, not the search box's few", () => {
  const many = Array.from({ length: MAX_RESULTS + 4 }, (_, i) => ({ name: `Nifty Thing ${i}` }));
  assert.equal(rankIndices(many, "thing").length, MAX_RESULTS);
  assert.equal(rankIndices(many, "thing", many.length).length, many.length);
});

test("the Indices page lists tracked indices first, as its Headline tab, then NSE's by group, constituents or not", () => {
  const sections = groupIndices([
    { name: "Nifty Capital Markets", group: "Thematic", members: 20, chart: false, tracked: false },
    { name: "Nifty 50", group: "Derivatives", members: 50, chart: true, tracked: true },
    { name: "Nifty IT", group: "Sectoral", members: 10, chart: false, tracked: false },
    { name: "Nifty Auto", group: "Sectoral", members: null, chart: false, tracked: false },
  ]);
  assert.deepEqual(
    sections.map((section) => [section.group, section.indices.map((index) => index.name)]),
    [
      [HEADLINE, ["Nifty 50"]],
      ["Sectoral", ["Nifty IT", "Nifty Auto"]],
      ["Thematic", ["Nifty Capital Markets"]],
    ],
  );
});

test("a sector page links the NSE indices of its sector that are published", () => {
  const published = ["Nifty Financial Services", "Nifty Bank", "Nifty Capital Markets", "Nifty IT"].map((name) => ({ name }));
  assert.deepEqual(sectorIndices("NSE", "Financial Services", published), [
    { name: "Nifty Financial Services", slug: "nifty-financial-services" },
    { name: "Nifty Bank", slug: "nifty-bank" },
    { name: "Nifty Capital Markets", slug: "nifty-capital-markets" },
  ]);
  assert.deepEqual(sectorIndices("NSE", "Capital Goods", published), []);
  assert.deepEqual(sectorIndices("US", "Information Technology", published), []);
  assert.deepEqual(sectorIndices("NSE", "Information Technology", null), []);
  assert.deepEqual(sectorIndices("NSE", "constructor", published), []);
});

test("a stock's indices group by NSE's group in NSE's order, ungrouped ones last under Other", () => {
  const sections = byNseGroup([
    { slug: "nifty-capital-markets", group: "Thematic" },
    { slug: "nifty-50", group: "Derivatives", tracked: true },
    { slug: "ours", group: null },
    { slug: "nifty-alpha-50", group: "Strategy" },
    { slug: "nifty-500", group: "Broad market" },
  ]);
  assert.deepEqual(
    sections.map((section) => [section.group, section.indices.map((index) => index.slug)]),
    [
      ["Derivatives", ["nifty-50"]],
      ["Broad market", ["nifty-500"]],
      ["Thematic", ["nifty-capital-markets"]],
      ["Strategy", ["nifty-alpha-50"]],
      ["Other", ["ours"]],
    ],
  );
  assert.deepEqual(byNseGroup([]), []);
});

test("an index's Yahoo ticker is found by its name in any case; one Yahoo lacks has none", () => {
  assert.equal(indexTicker("US", "S&P 500"), "^GSPC");
  assert.equal(indexTicker("US", "Nasdaq-100"), "^NDX");
  assert.equal(indexTicker("NSE", "Nifty IT"), "^CNXIT");
  assert.equal(indexTicker("NSE", "NIFTY  Financial Services"), "NIFTY_FIN_SERVICE.NS");
  assert.equal(indexTicker("NSE", "Nifty India Defence"), null);
  assert.equal(indexTicker("US", "constructor"), null);
  assert.equal(indexTicker("BSE", "Sensex"), null);
  assert.equal(isIndexTicker("US", "^DJI"), true);
  assert.equal(isIndexTicker("NSE", "NIFTYMIDCAP150.NS"), true);
  assert.equal(isIndexTicker("US", "^FOO"), false);
  assert.equal(isIndexTicker("NSE", "^GSPC"), false);
});
