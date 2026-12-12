import assert from "node:assert/strict";
import test from "node:test";

import { heatSpans, homeSignals, signalLabel, volumeMultiple } from "./home-signals.mjs";

const today = "2026-12-06";

test("volumeMultiple compares the last session with the mean before it", () => {
  assert.equal(volumeMultiple([...Array(20).fill(100), 300]), 3);
  assert.equal(volumeMultiple([100, 300]), null); // too few sessions
  assert.equal(volumeMultiple([...Array(20).fill(0), 300]), null); // no base
  assert.equal(volumeMultiple(undefined), null);
});

test("homeSignals raises each kind only past its threshold", () => {
  const rows = homeSignals({
    today,
    snapshot: [
      { symbol: "NEW2", stage: "Stage 2", stage2_entry_date: "2026-12-02", rs_rating: 70, rs_rating_change_1m: 4 },
      { symbol: "OLD2", stage: "Stage 2", stage2_entry_date: "2026-10-01", rs_rating: 90, rs_rating_change_1m: 12 },
      { symbol: "LEFT", stage: "Stage 3", stage2_entry_date: "2026-12-03", rs_rating: null, rs_rating_change_1m: null },
    ],
    volumes: { VOL: [...Array(20).fill(100), 250], QUIET: [...Array(20).fill(100), 120] },
    shareholding: [
      { symbol: "FII", period: "2026-09-30", fii: 2.5 },
      { symbol: "SMALL", period: "2026-09-30", fii: 0.4 },
      { symbol: "GAP", period: "2026-09-30", fii: null },
    ],
    deals: [{ symbol: "BUY", net: 1e9, last: "2026-12-03" }, { symbol: "SELL", net: -1e9, last: "2026-12-03" }],
  });
  const kinds = Object.fromEntries(rows.map((row) => [row.symbol, row.signals.map((s) => s.kind)]));
  assert.deepEqual(kinds, { NEW2: ["stage2"], OLD2: ["rs"], VOL: ["volume"], FII: ["fii"], BUY: ["deal"] });
});

test("homeSignals keeps one row per stock, fresh events first, then the strongest signal", () => {
  const rows = homeSignals({
    today,
    seenAt: "2026-12-05T00:00:00Z",
    snapshot: [{ symbol: "AAA", stage: "Stage 2", stage2_entry_date: "2026-12-04" }],
    volumes: { AAA: [...Array(20).fill(100), 400] },
    events: [
      { symbol: "BBB", kind: "transcript", event_key: "2026-09-30", detected_at: "2026-12-05T10:00:00Z" },
      { symbol: "CCC", kind: "results", event_key: "2026-09-30", detected_at: "2026-12-01T10:00:00Z" },
      { symbol: "CCC", kind: "results", event_key: "2026-06-30", detected_at: "2026-11-01T10:00:00Z" },
    ],
    upcoming: [
      { symbol: "DDD", kind: "call", event_date: "2026-12-08" },
      { symbol: "EEE", kind: "results", event_date: "2026-12-20" }, // too far
    ],
  });
  assert.deepEqual(rows.map((row) => row.symbol), ["BBB", "AAA", "CCC", "DDD"]);
  assert.deepEqual(rows[1].signals.map((s) => s.kind), ["stage2", "volume"]);
  assert.equal(rows[2].signals.length, 1); // the older results event is not a second chip
  assert.equal(rows[0].fresh, true);
  assert.equal(rows[3].signals[0].call, true);
});

test("signalLabel words each kind with the caller's formatters", () => {
  const format = { date: (value) => `d(${value})`, money: (value) => `m(${value})` };
  assert.equal(signalLabel({ kind: "stage2", date: "2026-12-02" }, format), "Entered Stage 2 · d(2026-12-02)");
  assert.equal(signalLabel({ kind: "rs", value: 81.4, change: 12.2 }, format), "RS 81 · +12 in 1M");
  assert.equal(signalLabel({ kind: "fii", value: 2.5 }, format), "FII +2.5 pts");
  assert.equal(signalLabel({ kind: "deal", value: 5 }, format), "Big trade net buy m(5)");
  assert.equal(signalLabel({ kind: "volume", value: 3 }, format), "Volume 3.0× avg");
  assert.equal(signalLabel({ kind: "due", date: "2026-12-08", call: true }, format), "Call d(2026-12-08)");
  assert.equal(signalLabel({ kind: "due", date: "2026-12-08" }, format), "Results due d(2026-12-08)");
  assert.match(signalLabel({ kind: "results", period: "2026-09-30" }, format), /^Results · /);
});

test("heatSpans fills a six-column grid in even rows for 1-5 tiles and auto-fills beyond", () => {
  assert.deepEqual(heatSpans(1), [6]);
  assert.deepEqual(heatSpans(2), [3, 3]);
  assert.deepEqual(heatSpans(3), [2, 2, 2]);
  assert.deepEqual(heatSpans(4), [3, 3, 3, 3]);
  assert.deepEqual(heatSpans(5), [2, 2, 2, 3, 3]);
  for (let count = 1; count <= 5; count++) {
    const spans = heatSpans(count);
    assert.equal(spans.length, count);
    assert.equal(spans.reduce((a, b) => a + b, 0) % 6, 0, `count ${count} leaves a ragged row`);
  }
  assert.equal(heatSpans(0), null);
  assert.equal(heatSpans(6), null);
  assert.equal(heatSpans(12), null);
});
