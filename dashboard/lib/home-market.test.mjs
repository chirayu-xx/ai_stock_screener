import assert from "node:assert/strict";
import test from "node:test";

import { monthlyMovers, pctChange, profitMovers, pulseBases } from "./home-market.mjs";

test("a change needs a positive base", () => {
  assert.ok(Math.abs(pctChange(100, 110) - 10) < 1e-9);
  assert.equal(pctChange(0, 5), null);
  assert.equal(pctChange(null, 5), null);
});

test("bases are the last bar, the one before, and a week and a month back", () => {
  const points = [
    { time: "2026-10-05", value: 80 },
    { time: "2026-10-08", value: 90 },
    { time: "2026-10-30", value: 100 },
    { time: "2026-11-02", value: 101 },
    { time: "2026-11-05", value: 102 },
    { time: "2026-11-06", value: 103 },
  ];
  const bases = pulseBases(points);
  assert.equal(bases.last.value, 103);
  assert.equal(bases.prev, 102);
  assert.equal(bases.week, 100); // 30 Oct, the last bar on or before 30 Oct
  assert.equal(bases.month, 80); // 6 Oct is a gap: the 5 Oct close stands
  assert.equal(pulseBases([]), null);
  assert.equal(pulseBases([{ time: "2026-11-06", value: 1 }]).month, null);
});

test("profit movers skip a loss for a base and rank by rate", () => {
  const card = (symbol, yoy) => ({ symbol, bases: [{ rows: [{ key: "net_profit", yoy }] }] });
  const { rises, falls } = profitMovers(
    [card("A", 40), card("B", -30), card("C", null), card("D", 90), card("E", -80), { symbol: "F", bases: [] }],
    2,
  );
  assert.deepEqual(rises.map((row) => row.symbol), ["D", "A"]);
  assert.deepEqual(falls.map((row) => row.symbol), ["E", "B"]);
});

test("monthly movers come from the period movers object, pages only", () => {
  const row = (symbol, change, rated = true) => ({ symbol, company: symbol, price: 10, change_pct: change, rated });
  const body = {
    session: "2026-12-17",
    rows: [{ name: "Nifty 50", members: 50, periods: { m1: { gainers: [row("X", 30, false), row("C", 12), row("A", 5)], losers: [row("B", -7)] } } }],
  };
  const index = monthlyMovers(body, 1)["Nifty 50"];
  assert.deepEqual(index.gainers, [{ symbol: "C", company: "C", pct_change_1m: 12 }]);
  assert.deepEqual(index.losers.map((r) => r.symbol), ["B"]);
  assert.deepEqual(monthlyMovers(null, 5), {});
});

test("a shared read is served from memory inside its window, and a rejected result is retried", async () => {
  const { sharedMemo } = await import("./shared-memo.mjs");
  const memo = sharedMemo(1000);
  let reads = 0;
  const load = (value) => async () => (reads++, value);

  assert.equal(await memo("a", load(1), () => true, 0), 1);
  assert.equal(await memo("a", load(2), () => true, 999), 1);
  assert.equal(reads, 1);
  assert.equal(await memo("a", load(3), () => true, 1000), 3);
  assert.equal(await memo("e", load(null), (value) => value !== null, 0), null);
  assert.equal(await memo("e", load(4), (value) => value !== null, 1), 4);
  assert.equal(reads, 4);
});

test("a profit that fell into loss is flagged, not given a rate to print", () => {
  const card = (symbol, yoy, now) => ({ symbol, bases: [{ rows: [{ key: "net_profit", yoy, values: [now, 1, 1] }] }] });
  const { falls } = profitMovers([card("L", -10497, -50), card("M", -20, 8)], 5);
  assert.deepEqual(falls.map((row) => [row.symbol, row.loss]), [["M", false], ["L", true]]);
});

test("a change that prints as zero has no sign", async () => {
  const { formatChange } = await import("./results.mjs");
  assert.equal(formatChange(-0.004, ""), "0.0");
  assert.equal(formatChange(0.2, ""), "+0.2");
  assert.equal(formatChange(-3.14, "%"), "-3.1%");
});

test("a mover carries no rank or score to the browser", async () => {
  const { liveMover } = await import("./live-quotes.mjs");
  const verdict = { investment_rank: 3, final_score: 71 };
  const body = { rows: [{ name: "Nifty 50", periods: { m1: { gainers: [{ symbol: "A", company: "A Ltd", price: 10, change_pct: 5, rated: true, ...verdict }] } } }] };
  const [row] = monthlyMovers(body, 5)["Nifty 50"].gainers;
  const live = liveMover({ symbol: "A", company: "A Ltd", price: "10", change_pct: "1", rated: true, rating: "BUY", ...verdict }, false);
  for (const out of [row, live]) {
    assert.equal("investment_rank" in out, false);
    assert.equal("final_score" in out, false);
  }
  assert.deepEqual([live.price, live.rated, live.rating], [10, true, null]);
  assert.equal(liveMover({ symbol: "B", investment_rank: 3 }, true).rated, false);
});
