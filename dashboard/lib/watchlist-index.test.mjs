import assert from "node:assert/strict";
import { test } from "node:test";

import { changeOver, countedFrom, listIndex, marketDay, returnSince } from "./watchlist-index.mjs";

const series = (...closes) => closes.map(([time, close]) => ({ time, close }));
const near = (actual, expected) => assert.ok(Math.abs(actual - expected) < 1e-9, `${actual} is not ${expected}`);

const UP = series(["2026-10-12", 90], ["2026-10-13", 100], ["2026-10-14", 110], ["2026-10-15", 120]);
const FLAT = series(["2026-10-12", 50], ["2026-10-13", 50], ["2026-10-14", 50], ["2026-10-15", 50]);

test("a list added in one day moves by the average of its stocks", () => {
  const { points, contributions } = listIndex([
    { symbol: "UP", points: UP, addedOn: "2026-10-13" },
    { symbol: "FLAT", points: FLAT, addedOn: "2026-10-13" },
  ]);
  assert.deepEqual(points.map((point) => point.time), ["2026-10-13", "2026-10-14", "2026-10-15"]);
  near(points.at(-1).value, 110);
  near(contributions.find((row) => row.symbol === "UP").points, 10);
  near(contributions.find((row) => row.symbol === "FLAT").points, 0);
});

test("a stock counts only from the day it was added, and contributions still add up", () => {
  const { points, contributions } = listIndex([
    { symbol: "FLAT", points: FLAT, addedOn: "2026-10-12" },
    { symbol: "UP", points: UP, addedOn: "2026-10-14" },
  ]);
  near(points[2].value, 100); // UP's rise before it joined is not the list's
  near(points.at(-1).value, 50 + 50 * (120 / 110));
  near(contributions.reduce((sum, row) => sum + row.points, 0), points.at(-1).value - 100);
});

test("a stock added on a weekend starts at Friday's close; one listed later at its first", () => {
  near(returnSince(series(["2026-10-16", 100], ["2026-10-19", 105]), "2026-10-18"), 5);
  near(returnSince(UP, "2026-01-01"), (120 / 90 - 1) * 100);
  assert.equal(countedFrom(UP, "2026-01-01"), "2026-10-12");
  assert.equal(countedFrom([], "2026-01-01"), null);
});

test("a session a stock did not trade leaves it at its last close", () => {
  const { points } = listIndex([
    { symbol: "UP", points: UP, addedOn: "2026-10-13" },
    { symbol: "THIN", points: series(["2026-10-13", 10], ["2026-10-15", 10]), addedOn: "2026-10-13" },
  ]);
  near(points[1].value, 105);
});

test("a stock with no prices is named, never counted as zero", () => {
  const { points, left } = listIndex([
    { symbol: "UP", points: UP, addedOn: "2026-10-13" },
    { symbol: "NONE", points: [], addedOn: "2026-10-13" },
  ]);
  near(points.at(-1).value, 120);
  assert.deepEqual(left, ["NONE"]);
  assert.deepEqual(listIndex([{ symbol: "NONE", points: [], addedOn: "2026-10-13" }]).points, []);
  assert.equal(returnSince([], "2026-10-13"), null);
});

test("a range counts every stock from the same day", () => {
  const { points } = listIndex([{ symbol: "UP", points: UP, addedOn: "2026-10-15" }], "2026-10-13");
  near(points.at(-1).value, 120);
});

test("an index is measured over the list's own span", () => {
  near(changeOver([{ time: "2026-10-10", value: 200 }, { time: "2026-10-15", value: 210 }], "2026-10-13"), 5);
  assert.equal(changeOver([{ time: "2026-10-14", value: 200 }], "2026-10-13"), null);
});

test("the day a stock was added is the market's, not UTC's", () => {
  assert.equal(marketDay("2026-10-12T20:00:00Z", "Asia/Kolkata"), "2026-10-13");
  assert.equal(marketDay("2026-10-13T02:00:00Z", "America/New_York"), "2026-10-12");
});
