import assert from "node:assert/strict";
import test from "node:test";

import { BLEND_WEIGHTS } from "./cupel-blend.mjs";
import { weightedScore } from "./custom-score.mjs";
import { SAMPLE_MARKETS, STAGE_WORD, STAGES, rankSample } from "./landing.mjs";

const order = (market, weights) => rankSample(market, weights).map((row) => row.symbol);

test("the hero's sample ranks by the weights given, in both markets", () => {
  for (const market of Object.keys(SAMPLE_MARKETS)) {
    const blend = rankSample(market, BLEND_WEIGHTS);
    assert.equal(blend.length, SAMPLE_MARKETS[market].rows.length);
    assert.ok(blend.every((row, i) => !i || blend[i - 1].score >= row.score));
    for (const [key, column] of [["v", "value_score"], ["m", "momentum_score"], ["q", "quality_score"]]) {
      const top = rankSample(market, { [key]: 50 })[0];
      assert.equal(top[column], Math.max(...SAMPLE_MARKETS[market].rows.map((row) => row[column] ?? 0)));
      assert.notEqual(top.symbol, blend[0].symbol, "one measure alone leads with another stock than the blend");
    }
  }
});

test("moving any one of the hero's weights to either end changes the order", () => {
  for (const market of Object.keys(SAMPLE_MARKETS)) {
    for (const key of Object.keys(BLEND_WEIGHTS)) {
      const ends = [0, 50].map((value) => order(market, { ...BLEND_WEIGHTS, [key]: value }));
      assert.ok(ends.some((end) => end.join() !== order(market, BLEND_WEIGHTS).join()), `${market} ${key}`);
    }
  }
});

test("every one of the hero's weights can change which stock comes first in one market or the other", () => {
  for (const key of Object.keys(BLEND_WEIGHTS)) {
    const changes = Object.keys(SAMPLE_MARKETS).some((market) =>
      [0, 50].some((value) => order(market, { ...BLEND_WEIGHTS, [key]: value })[0] !== order(market, BLEND_WEIGHTS)[0]));
    assert.ok(changes, key);
  }
});

test("a measure a sample company never gave is not a zero, and no weights means no score", () => {
  const { score, ...row } = rankSample("ind", BLEND_WEIGHTS).find((r) => r.call_signal === null);
  assert.ok(score > weightedScore({ ...row, call_signal: 0 }, BLEND_WEIGHTS));
  const none = rankSample("ind", {});
  assert.equal(none.length, 6);
  assert.ok(none.every((row) => row.score === null));
});

test("an unknown market has no rows rather than throwing", () => {
  assert.deepEqual(rankSample("xx", BLEND_WEIGHTS), []);
});

test("every stage has a plain word", () => {
  assert.deepEqual(STAGES.map((st) => STAGE_WORD[st.stage]), STAGES.map((st) => st.name));
});

test("the stage picture is complete and no landing factor carries a weight", async () => {
  const { stageSeries, FACTORS, TONE } = await import("./landing.mjs");
  const s = stageSeries();
  assert.equal(s.price.length, 220);
  assert.equal(s.ma200.length, 220);
  assert.ok(s.ma200.every((v) => v !== null));
  assert.equal(s.bands.at(-1).to, 1);
  assert.ok(FACTORS.every((f) => Object.values(f).every((v) => typeof v !== "number")), "no landing factor carries a numeric weight");
  assert.deepEqual(FACTORS.map((f) => f.label), ["Quality", "Growth", "Momentum", "Value", "Steadiness"]);
  assert.ok(FACTORS.every((f) => f.caption && !/\d/.test(f.caption)));
  assert.ok(TONE.cuts.every(([cut], i, a) => !i || cut > a[i - 1][0]) && TONE.median > TONE.cuts[1][0]);
});

test("the evening is drawn to scale and no sampled row sits in a downtrend", async () => {
  const { eveningPosition, EVENING } = await import("./landing.mjs");
  assert.equal(eveningPosition("15:30"), 0);
  assert.equal(eveningPosition("22:00"), 1);
  assert.ok(EVENING.every(([t], i, a) => !i || eveningPosition(t) > eveningPosition(a[i - 1][0])));
  for (const market of Object.keys(SAMPLE_MARKETS)) assert.ok(SAMPLE_MARKETS[market].rows.every((r) => r.stage <= 2));
});

test("phone labels keep a minimum gap", async () => {
  const { labelShifts, eveningPosition, EVENING } = await import("./landing.mjs");
  const at = EVENING.map(([t]) => eveningPosition(t) * 30);
  const shifts = labelShifts(at, 1.75);
  const placed = at.map((v, i) => v + shifts[i]);
  assert.ok(placed.every((v, i) => !i || v - placed[i - 1] >= 1.75 - 1e-9));
  assert.equal(shifts[0], 0);
});

test("a tone score reads as the word whose cut it has reached", async () => {
  const { toneName, TONE } = await import("./landing.mjs");
  const words = [TONE.first, ...TONE.cuts.map(([, word]) => word)];
  TONE.cuts.forEach(([cut], i) => {
    assert.equal(toneName(Number(cut) - 0.1), words[i]);
    assert.equal(toneName(Number(cut)), words[i + 1]);
  });
  assert.deepEqual([toneName(TONE.median), toneName(TONE.sample)], ["Neutral", "Optimistic"]);
});

test("the market pictures are deterministic and keep to their scales", async () => {
  const { sampleBreadth, sampleFlows, SAMPLE_CALLS, toneName } = await import("./landing.mjs");
  const breadth = sampleBreadth();
  assert.deepEqual(sampleBreadth(), breadth);
  assert.ok(breadth.above200.every((v) => v >= 20 && v <= 80));
  assert.ok(breadth.up + breadth.down <= 100);
  assert.deepEqual(sampleFlows(), sampleFlows());
  assert.equal(sampleFlows().length, 20);
  assert.deepEqual(SAMPLE_CALLS.map((c) => c.market), ["ind", "us"]);
  // One call each way, so the picture shows a reading, not a verdict.
  assert.notEqual(toneName(SAMPLE_CALLS[0].score), toneName(SAMPLE_CALLS[1].score));
});

test("the sample filings filter by the Announcements page's rule and never come up empty", async () => {
  const { SAMPLE_FILING_SECTORS, sampleFilings } = await import("./landing.mjs");
  assert.equal(sampleFilings().length, 6);
  assert.ok(sampleFilings().every((f) => f.event !== "Other" && f.title && f.company));
  for (const [kind, tone] of [["pos", "positive"], ["neg", "negative"]]) {
    assert.ok(sampleFilings(kind).every((f) => f.tone === tone));
    for (const sector of SAMPLE_FILING_SECTORS) {
      const rows = sampleFilings(kind, sector);
      assert.ok(rows.length > 0 && rows.every((f) => f.sector === sector && f.tone === tone), `${kind} ${sector}`);
    }
  }
});

test("the sample sector flows are deterministic, six months long, and show buying and selling", async () => {
  const { sampleSectorFlows } = await import("./landing.mjs");
  const table = sampleSectorFlows();
  assert.deepEqual(sampleSectorFlows(), table);
  assert.equal(table.periods.length, 12);
  assert.ok(table.sectors.every((s) => s.history.length === 12 && s.history.some((v) => v > 0) && s.history.some((v) => v < 0)));
  assert.ok(table.sectors[0].net > 0 && table.sectors.at(-1).net < 0);
});

test("the background field ranks by the weights given, tallest first-ranked on the right", async () => {
  const { FIELD_FIRST, fieldBars } = await import("./landing.mjs");
  const blend = fieldBars("ranked");
  assert.deepEqual(fieldBars("ranked", BLEND_WEIGHTS), blend);
  const placed = [...blend].sort((a, b) => a.x - b.x);
  assert.equal(new Set(blend.map((b) => b.x)).size, blend.length);
  assert.ok(placed.every((b, i) => i === 0 || b.y >= placed[i - 1].y));
  assert.deepEqual(placed.filter((b) => b.tone === "first"), placed.slice(-FIELD_FIRST));
  // A company keeps its bar, so new weights move bars rather than redraw them.
  const growth = fieldBars("ranked", { growth: 50 });
  assert.ok(growth.filter((b, i) => b.x !== blend[i].x).length > blend.length / 2);
});

test("with every weight at zero the field stands level; every other shape keeps its bounds and is in order", async () => {
  const { fieldBars } = await import("./landing.mjs");
  assert.equal(new Set(fieldBars("ranked", { quality: 0 }).map((b) => b.y)).size, 1);
  for (const shape of ["filings", "measures", "breadth"]) {
    const bars = fieldBars(shape);
    assert.equal(new Set(bars.map((b) => b.x)).size, bars.length, shape);
    assert.ok(bars.every((b) => b.x >= 0 && b.x < 1 && b.y > 0 && b.y <= 1), shape);
    assert.ok(bars.some((b) => b.tone), shape);
  }
});
