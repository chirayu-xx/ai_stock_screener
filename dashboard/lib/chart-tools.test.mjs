import assert from "node:assert/strict";
import { test } from "node:test";

import {
  DEFAULT_INDICATORS,
  anchoredVwap,
  barIndexAt,
  barsInRange,
  fibExtensionLevels,
  heikinAshi,
  positionLabels,
  positionStats,
  rangeLabel,
  readIndicators,
} from "./chart-tools.mjs";

const DAY = 86_400_000;

test("heikinAshi averages each bar and opens at the previous body's midpoint", () => {
  const bars = [
    { timestamp: 1, open: 10, high: 14, low: 8, close: 12, volume: 5 },
    { timestamp: 2, open: 12, high: 13, low: 9, close: 10, volume: 7 },
  ];
  const [first, second] = heikinAshi(bars);
  assert.deepEqual(first, { timestamp: 1, open: 11, high: 14, low: 8, close: 11, volume: 5 });
  assert.equal(second.open, 11);
  assert.equal(second.close, 11);
  assert.equal(second.high, 13);
  assert.equal(second.low, 9);
  assert.equal(second.volume, 7);
});

test("barsInRange counts the bars since that many months before the last", () => {
  const end = Date.UTC(2026, 11, 4);
  const bars = [end - 400 * DAY, end - 100 * DAY, end - 60 * DAY, end - DAY, end].map((timestamp) => ({ timestamp }));
  assert.equal(barsInRange(bars, 3), 3);
  assert.equal(barsInRange(bars, 12), 4);
  assert.equal(barsInRange(bars, null), 5);
  assert.equal(barsInRange([], 3), 0);
  assert.equal(barsInRange([{ timestamp: end }], 3), 1);
});

test("readIndicators keeps known names in catalogue order and falls back to the defaults", () => {
  assert.deepEqual(readIndicators('["RSI","MA","nope"]'), ["MA", "RSI"]);
  assert.deepEqual(readIndicators("[]"), []);
  assert.deepEqual(readIndicators(null), DEFAULT_INDICATORS);
  assert.deepEqual(readIndicators("{bad"), DEFAULT_INDICATORS);
  // Every default is in the catalogue, so none is dropped once it is stored.
  assert.deepEqual(readIndicators(JSON.stringify(DEFAULT_INDICATORS)), DEFAULT_INDICATORS);
});

test("rangeLabel reads the change, percent, bars and days between two points", () => {
  const from = { value: 100, dataIndex: 10, timestamp: 0 };
  const to = { value: 112.5, dataIndex: 28, timestamp: 25 * DAY };
  assert.equal(rangeLabel(from, to), "+12.50 (+12.50%) · 18 bars, 25d");
  assert.equal(rangeLabel(to, from, { time: false }), "−12.50 (−11.11%)");
  assert.equal(rangeLabel(from, { ...from, dataIndex: 11, timestamp: DAY }, { price: false }), "1 bar, 1d");
});

test("positionStats gives the target and stop as percents and the reward-to-risk", () => {
  assert.deepEqual(positionStats(100, 110, 95), { targetPct: 10, stopPct: -5, ratio: 2 });
  // A short: target below, stop above.
  assert.deepEqual(positionStats(100, 90, 104), { targetPct: -10, stopPct: 4, ratio: 2.5 });
  assert.equal(positionStats(100, 110, 100).ratio, null);
  assert.deepEqual(positionLabels(100, 110, 95), { target: "Target +10.00%", stop: "Stop −5.00% · R:R 2.00" });
});

test("fibExtensionLevels projects the first move from the third point", () => {
  const levels = fibExtensionLevels(100, 150, 120).map(({ ratio, value }) => [ratio, Math.round(value * 100) / 100]);
  assert.deepEqual(levels, [[0, 120], [0.618, 150.9], [1, 170], [1.618, 200.9], [2.618, 250.9]]);
});

test("anchoredVwap weighs typical prices by volume from the anchor on", () => {
  const bars = [
    { high: 12, low: 8, close: 10, volume: 100 },
    { high: 12, low: 8, close: 10, volume: 0 },
    { high: 22, low: 18, close: 20, volume: 300 },
  ];
  assert.deepEqual(anchoredVwap(bars, 1), [null, null, 20]);
  assert.deepEqual(anchoredVwap(bars, 0), [10, 10, 17.5]);
});

test("barIndexAt finds the first bar at or after a time", () => {
  const bars = [10, 20, 30].map((timestamp) => ({ timestamp }));
  assert.equal(barIndexAt(bars, 20), 1);
  assert.equal(barIndexAt(bars, 25), 2);
  assert.equal(barIndexAt(bars, 5), 0);
  assert.equal(barIndexAt(bars, 99), 3);
  assert.equal(barIndexAt([], 1), 0);
});
