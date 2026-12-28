import assert from "node:assert/strict";
import test from "node:test";

import { readFileSync } from "node:fs";

import { addDays, TILES_SHOWN, failedCards, fewWatched, tilesLabel, homeWasRead, moveTone, signalsHeading, watchMoves, isScreenerQuery, screenerRedirect } from "./home.mjs";

test("an old screener link keeps its filters on the new path", () => {
  assert.equal(isScreenerQuery({}), false);
  assert.equal(isScreenerQuery({ rating: "BUY" }), true);
  assert.equal(isScreenerQuery({ utm_source: "x" }), false);
  assert.equal(isScreenerQuery({ utm_source: "x", page: "2" }), true);
  assert.equal(screenerRedirect("/ind", { rating: "BUY", sector: ["A", "B"], q: undefined }), "/ind/screener?rating=BUY&sector=A&sector=B");
  assert.equal(screenerRedirect("/us", {}), "/us/screener");
});

test("bars share one scale per card and never pass it", async () => {
  const { barScale, barShare } = await import("./home.mjs");
  assert.equal(barScale([2, -8, null, 4]), 8);
  assert.equal(barScale([0, 0]), 1);
  assert.equal(barShare(-4, 8), 50);
  assert.equal(barShare(20, 8), 100);
  assert.equal(barShare(null, 8), 0);
});

test("a fresh Home read replaces the kept one only when a market card read", () => {
  assert.equal(homeWasRead({ pulse: [], breadth: null }), false);
  assert.equal(homeWasRead({ pulse: [{}], breadth: null }), true);
  assert.equal(homeWasRead({ pulse: [], breadth: { e50: 40 } }), true);
});

test("a failed read marks its card, and only its card", () => {
  const none = { watchlist: false, signals: false, indices: false, breadth: false, reported: false, due: false };
  assert.deepEqual(failedCards(undefined), none);
  assert.deepEqual(failedCards([]), none);
  assert.deepEqual(failedCards(["watched"]), { ...none, watchlist: true });
  assert.deepEqual(failedCards(["deals", "lined-up"]), { ...none, signals: true, due: true });
});

test("a move is coloured by what is printed", () => {
  assert.equal(moveTone(0.44), "positive");
  assert.equal(moveTone(-0.45), "negative");
  for (const none of [0, 0.004, -0.004, null, undefined, NaN]) assert.equal(moveTone(none), null);
});

test("watched stocks are counted by direction and ordered by the size of their move", () => {
  const change = { A: 0.5, B: -4.2, C: 0, D: null, E: 1.1 };
  assert.deepEqual(watchMoves(["A", "B", "C", "D", "E", "A"], (symbol) => change[symbol]), { up: 2, down: 1, largest: ["B", "E", "A", "C", "D"] });
  assert.deepEqual(watchMoves([], () => null), { up: 0, down: 0, largest: [] });
});

test("a short or empty watchlist leaves its column to the movers", () => {
  assert.equal(fewWatched([]), true);
  assert.equal(fewWatched(["A", "B", "C", "D", "E", "A"]), true);
  assert.equal(fewWatched(["A", "B", "C", "D", "E", "F"]), false);
});

test("tiles past the limit are named for what is shown", () => {
  assert.equal(tilesLabel(TILES_SHOWN), "The rest");
  assert.equal(tilesLabel(TILES_SHOWN + 1), "Largest moves");
});

test("the news list says its date, and how many it leaves out", () => {
  assert.equal(signalsHeading({ shown: 6, total: 29, asOf: "24 Dec" }), "New signals · 6 of 29 · 24 Dec");
  assert.equal(signalsHeading({ shown: 3, total: 3, asOf: "24 Dec" }), "New signals · 24 Dec");
  assert.equal(signalsHeading({ shown: 3, total: 3, asOf: null }), "New signals");
});

test("every read loadHome settles belongs to a card", () => {
  const source = readFileSync(new URL("./home-data.ts", import.meta.url), "utf8");
  const names = [...source.matchAll(/"([a-z-]+)",\s*failed,?\s*\)/g)].map((match) => match[1]);
  assert.equal(names.length, 10);
  for (const name of names) assert.ok(Object.values(failedCards([name])).includes(true), `${name} marks no card`);
});

test("a row's bookmark sits beside its link, never inside it", () => {
  // Inside, a tap on the bookmark also opened the stock page (28 Dec 2026).
  const source = readFileSync(new URL("../components/home/movers-body.tsx", import.meta.url), "utf8");
  assert.match(source, /action=\{<QuickWatch /);
  assert.equal(source.match(/<QuickWatch /g).length, 1);
});

test("addDays crosses month and year ends", () => {
  assert.equal(addDays("2026-12-30", 3), "2027-01-02");
  assert.equal(addDays("2026-03-01", -1), "2026-02-28");
});
