import assert from "node:assert/strict";
import { test } from "node:test";

import { MAX_SHOWN, PAGE_SIZE, factsFromObject, moreQuery, queryRecord, shownCount } from "./results-page.mjs";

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
