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

const NOW = Date.UTC(2026, 11, 30);
const plan = (key, scope, period, value, unit = "count") => ({ driver: key, label: key, unit, scope, period, low: value, high: value, figure: "f", source: 0, page: null, quote: "q" });

test("plans are one a driver, three at most: what it builds before a ratio, the company's before a part's, the soonest first", () => {
  const planned = [plan("Margin", "", "Q4 FY27", 20, "%"), plan("Planned rooms", "goa hotel", "FY28", 90), plan("Stores", "East", "FY27", 40), plan("Stores", "", "FY28", 700), plan("Price", "", "Q4 FY27", 9, "INR/kg"), plan("Capacity", "", null, 1e6, "tonnes/annum")];
  const card = businessCard({ sources: [], drivers: [], planned }, null, NOW);
  assert.deepEqual(card.planned.map((one) => [one.name, one.part, one.period]), [["Stores", null, "FY28"], ["Rooms", "Goa hotel", "FY28"], ["Capacity", null, null]]);
  assert.deepEqual([card.title, card.opens, card.figures.length], ["Drivers", "drivers", 0]);
});

test("a driver and its planned twin are one subject", () => {
  const planned = [plan("Capacity", "", null, 80), plan("Planned capacity", "UAE", null, 3), plan("Rooms planned", "", "FY28", 380), plan("Rooms", "", null, 5500)];
  assert.deepEqual(businessCard({ sources: [], drivers: [], planned }, null, NOW).planned.map((one) => [one.name, one.text]), [["Rooms", "380"], ["Capacity", "80"]]);
});

test("plans take the place of the fourth figure", () => {
  const drivers = "abcde".split("").map((key) => driver(key, [point("Q2 FY27", 5)]));
  assert.equal(businessCard({ sources: [], drivers, planned: [plan("Stores", "", "FY28", 700)] }, null, NOW).figures.length, 3);
  assert.equal(businessCard({ sources: [], drivers, planned: [plan("Stores", "", "FY26", 700)] }, null, NOW).figures.length, 4);
});
