import assert from "node:assert/strict";
import { test } from "node:test";

import { OBJECT_TTL, objectKey } from "./object-gate.mjs";
import {
  LINE_RANGES,
  byChange,
  dayChange,
  dayLines,
  decodeLines,
  drawnLine,
  lineGeometry,
  nearestPoint,
  rangeLine,
  sessionDomain,
  shortName,
  thinned,
  tileChanges,
  tileLine,
  withLongPoints,
  withQuotePoint,
} from "./index-lines.mjs";

const at = (day) => Date.parse(day);
const line = (...rows) => rows.map(([day, v]) => ({ t: at(day), v }));

test("closes decode from hundredths, a session with none left out", () => {
  // The same shape as tests/test_index_bars.py LineTests.
  const [nifty, auto] = decodeLines({
    indices: [
      { name: "Nifty 50", slug: "nifty-50", group: "Derivatives", headline: 0 },
      { name: "Nifty Auto", slug: "nifty-auto", group: "Sectoral", headline: null },
    ],
    d: ["2026-12-01", "2026-12-02", "2026-12-03"],
    c: { "nifty-50": [10000, null, 55], "nifty-auto": [null, 700, null] },
  });
  assert.deepEqual(nifty.points, line(["2026-12-01", 100], ["2026-12-03", 100.55]));
  assert.deepEqual(auto.points, line(["2026-12-02", 7]));
  assert.deepEqual(decodeLines(null), []);
});

test("a range's change runs from its first close, and a young index has none", () => {
  const points = line(["2025-12-22", 100], ["2026-11-23", 120], ["2026-12-15", 125], ["2026-12-22", 150]);
  assert.equal(rangeLine(points, "1Y").change, 50);
  assert.equal(rangeLine(points, "1M").change, 25);
  assert.ok(Math.abs(rangeLine(points, "1W").change - 20) < 1e-9);
  assert.equal(rangeLine(points, "Max").change, 50);
  const young = rangeLine(points.slice(1), "1Y");
  assert.equal(young.change, null);
  assert.equal(young.points.length, 3);
  assert.deepEqual(rangeLine([], "1Y"), { points: [], change: null });
});

test("a live level ends the line only from a later session, and gives the day's change", () => {
  const points = line(["2026-12-21", 100], ["2026-12-22", 110]);
  const later = { price: 121, session: "2026-12-23", change_pct: 10 };
  assert.equal(withQuotePoint(points, later).at(-1).v, 121);
  assert.equal(withQuotePoint(points, { ...later, session: "2026-12-22" }), points);
  assert.equal(dayChange(withQuotePoint(points, later), later), 10);
  assert.ok(Math.abs(dayChange(points, null) - 10) < 1e-9);
  // The evening's close replaces the last quote's level, so its change goes too.
  assert.ok(Math.abs(dayChange(points, { price: points.at(-1).v - 1, session: new Date(points.at(-1).t).toISOString().slice(0, 10), change_pct: 9 }) - 10) < 1e-9);
  // A quote older than the last close says nothing about it.
  assert.ok(Math.abs(dayChange(points, { ...later, session: "2026-12-21", change_pct: -3 }) - 10) < 1e-9);
});

test("today's line is the vendor's where there is one, a level a run otherwise", () => {
  const read = dayLines(
    { session: "2026-12-23", rows: [{ name: "Nifty 50", points: [[1, 10], [2, 11]] }] },
    { session: "2026-12-23", t: [1, 2, 3], c: { "nifty-50": [1, 1, 1], "nifty-auto": [5, null, 6] } },
  );
  const points = line(["2026-12-22", 1]);
  assert.deepEqual(read({ name: "Nifty 50", slug: "nifty-50", points }), [{ t: 1000, v: 10 }, { t: 2000, v: 11 }]);
  assert.deepEqual(read({ name: "Nifty Auto", slug: "nifty-auto", points }), [{ t: 1000, v: 5 }, { t: 3000, v: 6 }]);
  assert.equal(read({ name: "Nifty IT", slug: "nifty-it", points }), null);
  // The close has moved on: yesterday's line is not today's.
  assert.equal(read({ name: "Nifty Auto", slug: "nifty-auto", points: line(["2026-12-24", 1]) }), null);
  assert.equal(dayLines(null, null)({ name: "x", slug: "x", points }), null);
});

test("a chart with no line today draws the month, and nothing while today is being read", () => {
  const points = line(["2026-11-23", 1], ["2026-12-22", 2]);
  const today = [{ t: 1, v: 5 }, { t: 2, v: 6 }];
  assert.deepEqual(drawnLine(points, "1D", today), { points: today, drawn: "1D" });
  assert.deepEqual(drawnLine(points, "1D", null), { points, drawn: "1M" });
  assert.deepEqual(drawnLine(points, "1D", undefined), { points: [], drawn: "1D" });
  assert.equal(drawnLine(points, "1Y", null).drawn, "1Y");
});

test("Home's week and month run to the live session, as the Indices page's do", () => {
  // 23 Dec 2026: counted from the last close instead, Home's week began on the 15th, a day too early.
  const closes = line(["2026-11-23", 200], ["2026-12-15", 100], ["2026-12-16", 125], ["2026-12-22", 140]);
  const quote = { price: 150, session: "2026-12-23", change_pct: 7 };
  const tile = tileChanges(closes, quote);
  const live = withQuotePoint(closes, quote);
  assert.deepEqual(tile, { level: 150, day: 7, week: rangeLine(live, "1W").change, month: rangeLine(live, "1M").change, monthLine: rangeLine(live, "1M").points });
  assert.equal(Math.sign(tile.monthLine.at(-1).v - tile.monthLine[0].v), Math.sign(tile.month), "the line falls when the month is down");
  assert.ok(Math.abs(tile.week - 20) < 1e-9);
  assert.equal(tile.month, -25);
  // With no quote, the last close and its own week.
  assert.equal(tileChanges(closes, null).level, 140);
  assert.ok(Math.abs(tileChanges(closes, null).week - 40) < 1e-9);
});

test("a headline chart runs from the previous close today, over the month before today has a line", () => {
  const market = { sessionOpen: "09:15", sessionClose: "15:30" };
  const tile = { level: 110, day: 10, week: null, month: null, monthLine: line(["2026-12-01", 90], ["2026-12-22", 100]) };
  const drawn = tileLine(tile, [[1000, 104], [1300, 110]], market);
  assert.ok(Math.abs(drawn.base - 100) < 1e-9);
  assert.deepEqual([drawn.drawn, drawn.points[0], drawn.domain], ["1D", { t: 1_000_000, v: 104 }, [1_000_000, 1_000_000 + 375 * 60_000]]);
  assert.deepEqual(tileLine(tile, null, market), { points: tile.monthLine, base: 90, drawn: "1M" });
  assert.equal(tileLine(tile, [[1000, 104]], market).drawn, "1M", "one bar is no line");
});

test("weekly closes come before the daily ones, never beside them", () => {
  const daily = line(["2026-01-05", 3], ["2026-01-06", 4]);
  assert.deepEqual(withLongPoints(daily, line(["2025-12-26", 2], ["2026-01-06", 9])).map((p) => p.v), [2, 3, 4]);
  assert.equal(withLongPoints(daily, undefined), daily);
});

test("the highest change is first and a missing one last", () => {
  const rows = [{ change: null }, { change: -1 }, { change: 2 }];
  assert.deepEqual(byChange(rows).map((row) => row.change), [2, -1, null]);
});

test("a line fills its box, the base inside it", () => {
  const points = [{ t: 0, v: 10 }, { t: 10, v: 20 }];
  const geometry = lineGeometry(points, { base: 5 });
  assert.equal(geometry.low, 5);
  assert.equal(geometry.baseY, 96);
  assert.deepEqual(geometry.last, [100, 4]);
  assert.equal(nearestPoint(points, geometry, 0.9).v, 20);
  assert.equal(lineGeometry(points, { base: null, domain: [0, 20] }).last[0], 50);
  assert.equal(lineGeometry(points.slice(1), { base: null }), null);
});

test("a day's line at noon fills part of the session, and never runs past its box", () => {
  const start = Date.parse("2026-12-23T03:45:00Z");
  assert.deepEqual(sessionDomain([{ t: start, v: 1 }], "09:15", "15:30"), [start, start + 375 * 60_000]);
  const late = start + 400 * 60_000;
  assert.deepEqual(sessionDomain([{ t: start, v: 1 }, { t: late, v: 1 }], "09:15", "15:30"), [start, late]);
});

test("a name in a list of Nifty indices drops the word they share, unless a number follows", () => {
  assert.equal(shortName("Nifty Auto"), "Auto");
  assert.equal(shortName("NIFTY Midcap 100"), "Midcap 100");
  assert.equal(shortName("Nifty 50"), "Nifty 50");
  assert.equal(shortName("Nifty500 Quality 50"), "Nifty500 Quality 50");
  assert.equal(shortName("S&P 500"), "S&P 500");
});

test("a thinned line keeps its last point and leaves a short one alone", () => {
  const points = Array.from({ length: 10 }, (_, t) => ({ t, v: t }));
  assert.deepEqual(thinned(points, 4).map((point) => point.t), [0, 3, 6, 9]);
  assert.equal(thinned(points, 10), points);
});

test("the page's objects are on the gate's list, and 1D leads the ranges", () => {
  assert.equal(objectKey("US", "index-lines"), "index-bars/US/lines.json.gz");
  assert.equal(objectKey("NSE", "index-lines-long"), "index-bars/NSE/lines-long.json.gz");
  assert.equal(objectKey("NSE", "index-days"), "live/NSE/index-days.json");
  assert.equal(objectKey("US", "index-days"), null);
  assert.equal(LINE_RANGES[0], "1D");
  // Held longer, the page would keep the last quote after Home has the official close.
  assert.equal(OBJECT_TTL["index-lines"], undefined);
});
