import assert from "node:assert/strict";
import { test } from "node:test";

import { alertEvents, alertProblem, brokeSince, listNews, listUpcoming, markOf, missingFrom, readScope } from "./watchlist-news.mjs";

const INDIA = { currencySymbol: "₹", locale: "en-IN" };
const NOW = Date.parse("2027-01-04T12:00:00Z");

test("a stock's note and alerts, and nothing where it has none or the columns are not there yet", () => {
  assert.equal(markOf({ symbol: "TCS", note: null }), null);
  assert.equal(markOf({ symbol: "TCS", note: "", alert_above: null }), null);
  assert.deepEqual(markOf({ note: "Order book", alert_above: "4200.5", alert_below: null }), { note: "Order book", above: 4200.5, below: null, hit: null });
  assert.deepEqual(markOf({ alert_hit_at: "2027-01-04T05:00:00Z", alert_hit_side: "below", alert_hit_level: "90" }).hit, { at: "2027-01-04T05:00:00Z", side: "below", level: 90 });
});

test("an alert the price is already past is refused; clearing one never is", () => {
  assert.equal(alertProblem("above", 110, 100), null);
  assert.equal(alertProblem("below", 90, 100), null);
  assert.match(alertProblem("above", 100, 100), /Already above/);
  assert.match(alertProblem("below", 120, 100), /Already below/);
  assert.match(alertProblem("above", 0, 100), /above zero/);
  assert.match(alertProblem("above", Number.NaN, 100), /above zero/);
  assert.equal(alertProblem("above", null, 100), null);
  assert.equal(alertProblem("above", 5, null), null);
});

test("alerts reached are events once a stock and level, newest first, for thirty days", () => {
  const hit = (at, level = 1700, side = "above") => ({ note: null, above: null, below: null, hit: { at, side, level } });
  const events = alertEvents(
    [
      { marks: { INFY: hit("2027-01-04T05:00:00Z"), OLD: hit("2026-11-01T05:00:00Z"), TCS: { note: "x", above: 1, below: null, hit: null } } },
      { marks: { INFY: hit("2027-01-04T05:00:00Z"), SBIN: hit("2027-01-04T06:00:00Z", 90, "below") } },
    ],
    INDIA,
    NOW,
  );
  assert.deepEqual(events.map((event) => [event.id, event.symbol, event.detail]), [
    [-1, "SBIN", { side: "below", level: "₹90" }],
    [-2, "INFY", { side: "above", level: "₹1,700" }],
  ]);
});

test("a stage break counts from the day the stock was added", () => {
  assert.equal(brokeSince({ breakdown_date: "2026-12-17" }, "2026-10-13"), true);
  assert.equal(brokeSince({ breakdown_date: "2026-12-17" }, "2026-12-17"), true);
  assert.equal(brokeSince({ breakdown_date: "2026-09-17" }, "2026-10-13"), false);
  assert.equal(brokeSince({ breakdown_date: null }, "2026-10-13"), false);
  assert.equal(brokeSince(undefined, "2026-10-13"), false);
});

test("a list's news is its own stocks', newest first, sixty days back", () => {
  const filing = (symbol, at, direction = 1) => ({ symbol, announced_at: at, category: "orders", direction, event: "order_win", title: "Won an order", url: "https://x/y.pdf" });
  const news = listNews({
    symbols: ["KMEW", "MANORAMA"],
    today: "2027-01-01",
    timeZone: "Asia/Kolkata",
    announcements: [filing("KMEW", "2026-12-23T11:48:50+05:30"), filing("TCS", "2026-12-24T11:00:00+05:30"), filing("KMEW", "2026-09-01T11:00:00+05:30")],
    events: [
      { id: 7, symbol: "KMEW", kind: "results", event_key: "2026-09-30", occurred_at: "2026-11-12T20:00:00Z", detail: {} },
      { id: -1, symbol: "KMEW", kind: "price", event_key: "x", occurred_at: "2026-12-31T05:00:00Z", detail: { side: "above", level: "₹700" } },
    ],
    rows: { MANORAMA: { stage: "Stage 3", breakdown_date: "2026-12-17", breakdown_from: "S2 Candidate" } },
    addedOn: { KMEW: "2026-10-26", MANORAMA: "2026-10-13" },
  });
  assert.deepEqual(news.map((item) => [item.day, item.symbol, item.tone, item.label]), [
    ["2026-12-31", "KMEW", "caution", "Rose above ₹700"],
    ["2026-12-23", "KMEW", "positive", "Order win"],
    ["2026-12-17", "MANORAMA", "caution", "Entered Stage 3"],
    // 20:00 UTC is already the next day in India.
    ["2026-11-13", "KMEW", null, "Results filed"],
  ]);
});

test("coming dates are the list's own, soonest first", () => {
  const row = (symbol, next_result_date, next_call_date = null) => ({ symbol, next_result_date, next_call_at: null, next_call_date });
  assert.deepEqual(
    listUpcoming([row("A", "2027-01-20", "2027-01-21"), row("B", "2027-01-12"), row("C", "2027-01-10"), row("A2", "2026-12-01")], ["A", "B", "A2"], "2027-01-01").map((item) => [item.symbol, item.label, item.day]),
    [["B", "Results due", "2027-01-12"], ["A", "Results due", "2027-01-20"], ["A", "Earnings call", "2027-01-21"]],
  );
});

test("only stocks not held under the same stamp are read", () => {
  const held = { stamp: "2026-12-31", values: { A: {}, B: null } };
  assert.deepEqual(missingFrom(held, "2026-12-31", ["A", "B", "C"]), ["C"]);
  assert.deepEqual(missingFrom(held, "2026-12-31", ["A"]), []);
  assert.deepEqual(missingFrom(held, "2027-01-01", ["A", "C"]), ["A", "C"]);
  assert.deepEqual(missingFrom(undefined, "2027-01-01", ["A"]), ["A"]);
});

test("every list's stocks are read at once, unless they are more than one query takes", () => {
  const lists = [{ symbols: ["B", "A"] }, { symbols: ["C", "B"] }];
  assert.deepEqual(readScope(lists, ["B", "A"], 200), ["A", "B", "C"]);
  assert.deepEqual(readScope(lists, ["B", "A"], 2), ["B", "A"]);
});
