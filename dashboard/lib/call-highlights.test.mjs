import assert from "node:assert/strict";
import test from "node:test";

import { CALLS_TAB, callIsRead, callMoves, callsTabQuery, dayLabel, headline, linkedCall, openCall, readableCall, topicCounts, topicThread, toneCounts } from "./call-highlights.mjs";
import { objectKey } from "./object-gate.mjs";

const h = (tag, tone) => ({ quote: "q", caption: "c", tag, ...(tone ? { tone } : {}) });
const rows = [
  { call_date: "2026-07-28", result_at: "2026-07-22T12:30:00Z", highlights: [h("Risks"), h("Margins"), h("Risks")] },
  { call_date: "2026-05-18", result_at: null, highlights: [h("Demand")] },
];
const points = [
  { time: "2026-07-21", close: 100 },
  { time: "2026-07-22", close: 100 },
  { time: "2026-07-23", close: 98 },
  { time: "2026-07-28", close: 105 },
  { time: "2026-07-29", close: 110 },
  { time: "2026-08-14", close: 117 },
];
const round = (value) => (value === null ? null : Math.round(value * 10) / 10);

test("a company's highlights are one R2 object an NSE viewer may read", () => {
  assert.equal(objectKey("NSE", "call-highlights", "DRREDDY"), "live/NSE/call-highlights/DRREDDY.json");
  assert.equal(objectKey("NSE", "call-highlights", "M&M"), "live/NSE/call-highlights/M&M.json");
  assert.equal(objectKey("US", "call-highlights", "AAPL"), null, "the ledger reads NSE calls only");
  assert.equal(objectKey("NSE", "call-highlights"), null);
  assert.equal(objectKey("NSE", "call-highlights", "../x"), null);
});

test("the sheet opens on the call it was opened from", () => {
  assert.equal(openCall(rows, "2026-05-18"), 1);
  assert.equal(openCall(rows, "2026-05-18T00:00:00"), 1);
});

test("a Concalls row opens the stock page's Earnings calls tab on its own call", () => {
  assert.equal(callsTabQuery("2026-10-30T00:00:00"), `?tab=${CALLS_TAB}&call=2026-10-30`);
  assert.equal(linkedCall("?tab=calls&call=2026-10-30"), "2026-10-30");
  assert.equal(linkedCall("?tab=calls"), null, "the tab alone opens on the newest call");
  assert.equal(linkedCall("?call=30-10-2026"), null);
  assert.equal(openCall(rows, null), 0);
});

test("the Latest call sheet offers the call only when it has highlights", () => {
  assert.equal(readableCall(rows, "2026-07-28T00:00:00+05:30"), "2026-07-28");
  assert.equal(readableCall(rows, "2026-12-16"), null, "held, not read yet");
  assert.equal(readableCall([{ ...rows[0], highlights: [] }], "2026-07-28"), null);
  assert.equal(readableCall(rows, null), null);
  assert.equal(readableCall(null, "2026-07-28"), null, "nothing read, or still reading");
});

test("a Concalls row links to its call only once that call has been read", () => {
  // HNDFDS, 20 Dec 2026: the 16 Dec call's icon opened an empty tab.
  const read = [["HNDFDS", "2026-11-12"], ["SAMHI", "2026-12-16"]];
  assert.equal(callIsRead(read, "HNDFDS", "2026-11-12T00:00:00"), true);
  assert.equal(callIsRead(read, "HNDFDS", "2026-12-16"), false);
  assert.equal(callIsRead(null, "HNDFDS", "2026-11-12"), false, "the list is not in yet");
  assert.equal(objectKey("NSE", "call-highlights-index"), "live/NSE/call-highlights-index.json");
  assert.equal(objectKey("US", "call-highlights-index"), null);
});

test("an old link to a call not read opens the newest read call, not an empty one", () => {
  assert.equal(openCall(rows, "2026-12-16"), 0);
  assert.equal(openCall([], "2026-12-16"), 0);
});

test("moves are measured from the close before the result, its first session, and the call", () => {
  // Results at 18:00 IST on 22 Jul: from that day's close; the call at 28 Jul's close.
  const moves = callMoves(points, rows[0]);
  assert.deepEqual(
    { sinceResult: round(moves.sinceResult), resultDay: round(moves.resultDay), sinceCall: round(moves.sinceCall) },
    { sinceResult: 17, resultDay: -2, sinceCall: 11.4 },
  );
  assert.deepEqual(callMoves(points, rows[1]), { sinceResult: null, resultDay: null, sinceCall: null });
  assert.deepEqual(callMoves([], rows[0]), { sinceResult: null, resultDay: null, sinceCall: null });
});

test("the key figure is the move since the result, else since the call, and names which", () => {
  assert.deepEqual(headline(rows[0], { sinceResult: 17, sinceCall: 11 }), { value: 17, label: "since 22 Jul result" });
  assert.deepEqual(headline(rows[1], { sinceResult: null, sinceCall: 4 }), { value: 4, label: "since 18 May call" });
  assert.deepEqual(headline(rows[0], { sinceResult: null, sinceCall: 3 }), { value: 3, label: "since 28 Jul call" });
});

test("dates are India dates", () => {
  assert.equal(dayLabel("2026-07-22T19:00:00Z"), "23 Jul");
  assert.equal(dayLabel("2026-07-28"), "28 Jul");
  assert.equal(dayLabel("not a date"), "");
});

test("topics are counted most first, ties in the call's order", () => {
  assert.deepEqual(topicCounts([h("Margins"), h("Risks"), h("Risks"), h("Demand")]), [
    { tag: "Risks", count: 2 },
    { tag: "Margins", count: 1 },
    { tag: "Demand", count: 1 },
  ]);
});

test("a highlight with no tone is neither positive nor negative", () => {
  assert.deepEqual(toneCounts([h("Risks", "positive"), h("Risks", "negative"), h("Risks", "negative"), h("Risks")]), {
    positive: 1,
    negative: 2,
  });
  assert.deepEqual(toneCounts([h("Risks")]), { positive: 0, negative: 0 });
});

test("one topic across calls keeps each call that mentions it, newest first", () => {
  assert.deepEqual(topicThread(rows, "Risks").map((row) => [row.call_date, row.highlights.length]), [["2026-07-28", 2]]);
  assert.deepEqual(topicThread(rows, null).map((row) => row.highlights.length), [3, 1]);
  assert.deepEqual(topicThread(rows, "Pricing"), []);
});
