import assert from "node:assert/strict";
import { test } from "node:test";

import { MAX_SHOWN, PAGE_SIZE, factsFromObject, inScope, moreQuery, queryRecord, rowsFromObject, shownCount, storedFilings } from "./results-page.mjs";
import { resultCard } from "./results.mjs";

test("shownCount rounds up to whole pages within bounds", () => {
  assert.equal(shownCount(undefined), PAGE_SIZE);
  assert.equal(shownCount("abc"), PAGE_SIZE);
  assert.equal(shownCount("-5"), PAGE_SIZE);
  assert.equal(shownCount("31"), 2 * PAGE_SIZE);
  assert.equal(shownCount(["60", "90"]), 60);
  assert.equal(shownCount("100000"), MAX_SHOWN);
});

test("queryRecord keeps a repeated key as a list", () => {
  assert.deepEqual(queryRecord(new URLSearchParams("q=tcs&f=a&f=b")), { q: "tcs", f: ["a", "b"] });
  assert.deepEqual(queryRecord(new URLSearchParams("")), {});
});

test("moreQuery keeps the filters and asks for one page more", () => {
  const next = new URLSearchParams(moreQuery(new URLSearchParams("f=a&f=b&shown=30"), 30));
  assert.deepEqual(next.getAll("f"), ["a", "b"]);
  assert.equal(next.get("shown"), String(30 + PAGE_SIZE));
});

test("factsFromObject reads rows by the object's own field order", () => {
  const facts = factsFromObject({
    run_date: "2026-11-14",
    fields: ["symbol", "pe_ratio", "company", "median_turnover_20d_inr", "market_cap"],
    rows: [["TCS", 25.5, "Tata Consultancy", 1e9, 1.2e13]],
  });
  assert.deepEqual(facts, [
    { symbol: "TCS", company: "Tata Consultancy", industry: null, market_cap: 1.2e13, turnover: 1e9, pe_ratio: 25.5, logo_domain: null },
  ]);
});

test("factsFromObject refuses an object of another shape", () => {
  assert.equal(factsFromObject(null), null);
  assert.equal(factsFromObject({ rows: [] }), null);
  assert.equal(factsFromObject({ fields: ["company"], rows: [] }), null);
});

test("rowsFromObject tells an empty quarter from a failed read", () => {
  assert.deepEqual(rowsFromObject({ fields: ["symbol", "eps"], rows: [["TCS", 1.5], ["INFY"]] }), [{ symbol: "TCS", eps: 1.5 }, { symbol: "INFY", eps: null }]);
  assert.deepEqual(rowsFromObject({ fields: ["symbol"], rows: [] }), []);
  assert.equal(rowsFromObject(null), null);
  assert.equal(rowsFromObject({ rows: [{ symbol: "TCS" }] }), null);
});

test("storedFilings gives a card its figures, growth and document", () => {
  const line = (period_end, revenue, extra = {}) => ({ symbol: "TCS", period_end, is_consolidated: 1, period_days: null, revenue, net_profit: 10, ...extra });
  const feed = [{ symbol: "TCS", period_end: "2026-09-30", filings: [[1, "2026-10-10T10:00:00+00:00", "tcs.html"]] }];
  const filings = storedFilings([line("2026-09-30", 120), line("2026-06-30", 100), line("2025-09-30", 80)], feed);
  const [basis] = resultCard({ symbol: "TCS" }, filings, "2026-09-30").bases;
  assert.equal(basis.documentUrl, "tcs.html");
  assert.equal(basis.filedAt, "2026-10-10T10:00:00+00:00");
  assert.deepEqual([basis.rows[0].qoq, basis.rows[0].yoy], [20, 50]);

  const half = storedFilings([line("2026-09-30", 60, { period_days: 182 })], feed);
  assert.equal(resultCard({ symbol: "TCS" }, half, "2026-09-30").bases[0].months, 6);
});

test("inScope keeps the feed's order and searches the run's name too", () => {
  const rows = [{ symbol: "TCS", company: null }, { symbol: "INFY", company: "Infosys" }, { symbol: "WIPRO", company: "Wipro" }];
  const names = { TCS: "Tata Consultancy" };
  const symbols = (scope) => inScope(rows, { nameOf: (symbol) => names[symbol], ...scope }).map((row) => row.symbol);
  assert.deepEqual(symbols({}), ["TCS", "INFY", "WIPRO"]);
  assert.deepEqual(symbols({ symbols: ["WIPRO", "TCS"] }), ["TCS", "WIPRO"]);
  assert.deepEqual(symbols({ symbols: [] }), []);
  assert.deepEqual(symbols({ search: "tata" }), ["TCS"]);
  assert.deepEqual(symbols({ search: "FY" }), ["INFY"]);
});
