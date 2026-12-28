import assert from "node:assert/strict";
import test from "node:test";

import { readFileSync } from "node:fs";

import { TICKER_SIDE, addDays, failedCards, homeWasRead, moveTone, isScreenerQuery, screenerRedirect, tickerRows } from "./home.mjs";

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

test("the ticker carries today's gainers then losers of the first index", () => {
  const mover = (symbol, change_pct) => ({ symbol, change_pct });
  const gainers = Array.from({ length: 10 }, (_, i) => mover(`G${i}`, 5 - i * 0.1));
  const live = { session: "2026-11-26", indices: [{ name: "Nifty 50", gainers, losers: [mover("L0", -2)] }, { name: "Nifty 500", gainers: [], losers: [] }] };
  const { index, rows } = tickerRows(live, "2026-11-26");
  assert.equal(index, "Nifty 50");
  assert.equal(rows.length, TICKER_SIDE + 1);
  assert.deepEqual([rows[0].symbol, rows.at(-1).symbol], ["G0", "L0"]);
});

test("out of session the ticker keeps the last session's movers, flagged closed", () => {
  const live = { session: "2026-11-25", indices: [{ name: "Nifty 50", gainers: [{ symbol: "A" }], losers: [] }] };
  const ticker = tickerRows(live, "2026-11-26");
  assert.deepEqual(ticker.rows.map((row) => row.symbol), ["A"]);
  assert.equal(ticker.closed, true);
  assert.equal(ticker.session, "2026-11-25");
  assert.equal(tickerRows({ ...live, session: "2026-11-26" }, "2026-11-26").closed, false);
  assert.deepEqual(tickerRows(null, "2026-11-26").rows, []);
  assert.deepEqual(tickerRows({ ...live, session: null }, "2026-11-26").rows, []);
  assert.deepEqual(tickerRows({ session: "2026-11-26", indices: [] }, "2026-11-26").rows, []);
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
