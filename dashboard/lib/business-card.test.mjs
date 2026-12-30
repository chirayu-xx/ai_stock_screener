import assert from "node:assert/strict";
import test from "node:test";
import { businessCard } from "./business-card.mjs";

const point = (period, value) => ({ period, low: value, high: value, figure: String(value), source: 0, page: null, quote: "q" });
const driver = (key, points, more = {}) => ({ key, label: key, unit: "%", better: "up", parts: [{ scope: "", basis: null, points }], ...more });
const table = (...shares) => ({ period: "Q2 FY27", basis: "Consolidated", differs: false, rows: shares.map(([name, share]) => ({ name, share, revenue: share, profit: null, margin: null, capital: null })) });

test("figures with a year-ago one lead, in the industry's order, and say what they are compared with", () => {
  const card = businessCard({ sources: [], drivers: [driver("Order share", [point("Q2 FY27", 40)]), driver("Occupancy", [point("Q2 FY26", 50), point("Q2 FY27", 58)]), driver("Margin", [point("Q2 FY26", 30), point("Q2 FY27", 26)])] }, null);
  assert.deepEqual(card.figures.map((one) => [one.key, one.change?.tone ?? null]), [["Occupancy", "good"], ["Margin", "bad"], ["Order share", null]]);
  assert.equal(card.caption, "Occupancy · Q2 FY27 vs Q2 FY26");
  assert.deepEqual([card.title, card.opens], ["Drivers", "drivers"]);
});

test("a figure from an older period is not set beside this one's, and four are enough", () => {
  const card = businessCard({ sources: [], drivers: [driver("Old", [point("Q2 FY26", 9)]), ..."abcde".split("").map((key) => driver(key, [point("Q2 FY27", 5)]))] }, null);
  assert.deepEqual(card.figures.map((one) => one.key), ["a", "b", "c", "d"]);
  assert.equal(card.caption, "a · Q2 FY27");
});

test("a part's figures say whose they are", () => {
  const card = businessCard({ sources: [], drivers: [{ ...driver("Order book", []), parts: [{ scope: "Pipes", basis: null, points: [point("Q2 FY27", 5)] }] }] }, null);
  assert.equal(card.caption, "Order book, Pipes · Q2 FY27");
});

test("segments are the largest three and the rest as one, without a filing's unallocated line", () => {
  const card = businessCard(null, table(["Sugar", 6], ["Projects", 52], ["Machinery", 38], ["Ethanol", 2], ["Power", 1.6], ["Unallocated", 0.4]));
  assert.deepEqual(card.segments.map((one) => one.name), ["Projects", "Machinery", "Sugar", "2 others"]);
  assert.ok(Math.abs(card.segments[3].share - 3.6) < 1e-9);
  assert.deepEqual([card.title, card.opens, card.caption], ["Segments", "segments", null]);
});

test("one segment is no split, and a company that states neither has no card", () => {
  assert.equal(businessCard(null, table(["Solar", 99.8], ["Other", 0.2])), null);
  assert.equal(businessCard({ sources: [], drivers: [] }, null), null);
  assert.equal(businessCard(null, null), null);
});
