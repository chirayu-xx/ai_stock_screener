import assert from "node:assert/strict";
import test from "node:test";

import { callSignals, rawScores, topByMix, NUDGE, nudgeStep, driversText, scoreDrivers, EQUAL_START, IMPORTANCE, POINT_FACTORS, RUN_COLUMNS, SCORE_FACTORS, aheadOf, blockFactor, concallRecency, formatWeights, importanceStep, importanceText, mixShares, parseWeights, rankScores, scoreRun, weightedScore } from "./custom-score.mjs";
import { isAdminOnlyField } from "./ratings.mjs";

test("weights round-trip through the URL form", () => {
  assert.deepEqual(parseWeights("q20.m30.c10"), { q: 20, m: 30, c: 10 });
  assert.equal(formatWeights({ m: 30, q: 20, c: 10, g: 0 }), "q20.m30.c10");
  assert.equal(parseWeights(""), null);
  assert.equal(parseWeights("q0.zz5.bad"), null, "nothing positive, nothing known");
  assert.deepEqual(parseWeights("q500"), { q: 100 }, "a weight is capped at 100");
  assert.equal(formatWeights(parseWeights("q25.c20.d10")), "q25.c20.d10");
});

test("older links: call tone and the call nudge open as the Earnings call measure, at the nearer step", () => {
  assert.deepEqual(parseWeights("q20.t35"), { q: 20, c: 35 }, "tone was already a measure");
  assert.deepEqual(parseWeights("q20.c25"), { q: 20, c: 20 }, "Light nudge -> Some");
  assert.deepEqual(parseWeights("q20.c100"), { q: 20, c: 50 }, "Strong (or more) -> Most");
  assert.deepEqual(parseWeights("t10.c50"), { c: 50 }, "both: the larger one");
  assert.equal(formatWeights(parseWeights("q25.t20.d10")), "q25.c20.d10");
});

test("the score is the weighted mean of the measures it has", () => {
  const row = { quality_score: 80, momentum_score: 60 };
  assert.equal(weightedScore(row, { q: 50, m: 50 }), 70);
});

test("a missing measure is shrunk toward 50, never read as zero", () => {
  const row = { quality_score: 90, momentum_score: null };
  // 90 on half the weight: 50 + (90 - 50) * 0.5.
  assert.equal(weightedScore(row, { q: 50, m: 50 }), 70);
  assert.equal(weightedScore({}, { q: 50 }), null);
});

test("ranking puts the highest first and unscored rows last", () => {
  const rows = [
    { symbol: "B", quality_score: 40 },
    { symbol: "A", quality_score: 90 },
    { symbol: "C" },
  ];
  const scores = scoreRun(rows, { q: 100 });
  assert.deepEqual(rankScores(scores, ["B", "A", "C"]).map((r) => r.symbol), ["A", "B", "C"]);
  assert.equal(scores.get("A"), 100, "the blend is ranked across the run");
  assert.equal(scores.get("B"), 0);
});

const RUN = "2026-12-01";
const daysBefore = (days) => new Date(Date.parse(RUN) - days * 86_400_000).toISOString().slice(0, 10);
const latest = (calls) => new Map(calls.filter((c) => c.outlook).map((c) => [c.symbol, c]));

test("points: valuation from 50; the Earnings call is a measure in the mix, not points", () => {
  const rows = [
    { symbol: "A", quality_score: 60, dcf_valuation_score: 70, dcf_blend_eligible: true },
    { symbol: "B", quality_score: 50, dcf_valuation_score: 90, dcf_blend_eligible: false },
  ];
  // A: percentile 100 + 0.10 * 20; B: ineligible, stays 0.
  const dcf = rawScores(rows, { q: 100, d: 10 });
  assert.equal(dcf.get("A"), 102);
  assert.equal(dcf.get("B"), 0);

  // 30 recent calls (LOW, MID, HIGH and 27 at the middle) and one too old: 85% outlook + 15% tone, ranked, faded by age.
  // Each row carries its latest earnings call's outlook, tone and date, as latestOutlooks gives them.
  const call = (symbol, tone, outlook, age) => ({ symbol, transcript_scoring_eligible: true, run_date: RUN, tone, outlook, callDate: daysBefore(age) });
  const filler = Array.from({ length: 27 }, (_, i) => call(`F${i}`, 50, 60, 0));
  const calls = [call("LOW", 50, 40, 0), call("MID", 50, 60, 0), call("HIGH", 50, 80, 90), ...filler, call("OLD", 90, 90, 200), { symbol: "NONE" }];
  const signals = callSignals(calls, latest(calls));
  assert.equal(signals.get("LOW"), 0);
  assert.equal(signals.get("MID"), 50, "tied with the 27 at the middle");
  assert.ok(Math.abs(signals.get("HIGH") - 75) < 1e-9, "first of three, at half weight after 90 days: 50 + 0.5 * 50");
  assert.equal(signals.has("OLD"), false, "past 180 days: no value");
  assert.equal(signals.has("NONE"), false);
  // Under 30 calls (a new market): each blend against a fixed 50, faded by age, as the screener does.
  const few = callSignals(calls.slice(0, 29), latest(calls));
  assert.equal(few.size, 29);
  assert.equal(few.get("LOW"), 41.5);
  assert.equal(few.get("MID"), 58.5);
  assert.ok(Math.abs(few.get("HIGH") - 62.75) < 1e-9, "75.5 at half weight after 90 days");
  // Only the Earnings call weighted, few calls: the companies with a call are scored and ranked.
  const onlyCalls = rawScores(calls.slice(0, 3), { c: 100 }, latest(calls));
  assert.deepEqual([...onlyCalls.values()], [0, 50, 100]);

  // In the mix: a stock with no call sits in the middle on that measure, never at zero.
  const rowsWithCalls = calls.map((c) => ({ ...c, quality_score: 50 }));
  const outlooks = latest(calls);
  const scores = scoreRun(rowsWithCalls, { q: 50, c: 50 }, outlooks);
  assert.ok(scores.get("HIGH") > scores.get("NONE") && scores.get("NONE") > scores.get("LOW"));
  assert.deepEqual(mixShares({ q: 20, c: 20 }, SCORE_FACTORS), [{ key: "q", share: 50 }, { key: "c", share: 50 }], "it joins the share bar");
});

test("the Earnings call reads the latest earnings call's tone and age, never the run's newer investor call", () => {
  // The run scored a December investor call (tone 90, a day old); the latest earnings call is 90 days old.
  const row = { symbol: "A", transcript_scoring_eligible: true, transcript_score: 90, transcript_age_days: 1, run_date: RUN };
  const signals = callSignals([row], new Map([["A", { outlook: 60, tone: 50, callDate: daysBefore(90) }]]));
  assert.ok(Math.abs(signals.get("A") - (50 + 0.5 * (58.5 - 50))) < 1e-9, "85% of 60 + 15% of 50, at half weight");
  // An earnings call held after the run counts in full.
  assert.equal(callSignals([row], new Map([["A", { outlook: 60, tone: 50, callDate: "2026-12-05" }]])).get("A"), 58.5);
  // No tone or no date: no value, as with no call.
  assert.equal(callSignals([row], new Map([["A", { outlook: 60, tone: null, callDate: daysBefore(5) }]])).has("A"), false);
  assert.equal(callSignals([row], new Map([["A", { outlook: 60, tone: 50, callDate: "" }]])).has("A"), false);
});

test("a call halves in weight every 90 days and is gone after 180", () => {
  assert.equal(concallRecency(0), 1);
  assert.ok(Math.abs(concallRecency(90) - 0.5) < 1e-12);
  assert.equal(concallRecency(181), 0);
  assert.equal(concallRecency(null), 0);
});

test("the builder starts equal and reads nothing admin-only", () => {
  assert.deepEqual(Object.values(EQUAL_START).filter((w) => w > 0), [20, 20, 20, 20, 20]);
  assert.ok(!RUN_COLUMNS.includes("call_signal"), "a derived measure is never selected");
  for (const column of [...RUN_COLUMNS, "custom_score"]) {
    assert.ok(!isAdminOnlyField(column), column);
  }
});

test("a market with no calls: call measures neither score nor move a stock", () => {
  // A US run: no tone, no outlook, nothing eligible.
  const rows = [10, 40, 70, 90].map((q, i) => ({ symbol: `S${i}`, quality_score: q, transcript_score: null }));
  const callsOnly = scoreRun(rows, { t: 100, c: 100 });
  assert.deepEqual([...callsOnly.values()], [null, null, null, null], "no evidence is no score, never 100");
  assert.deepEqual(scoreRun(rows, { q: 50, t: 50, c: 100 }), scoreRun(rows, { q: 50 }));
});

test("every measure carries a name, a one-line caption and a 'What is this?' text, and Risk reads as Steadiness", () => {
  for (const factor of [...SCORE_FACTORS, ...POINT_FACTORS]) {
    assert.ok(factor.label && factor.caption && factor.about, factor.key);
    assert.ok(factor.caption.length <= 70, `${factor.key} caption fits one line`);
    assert.ok(factor.about.split(/\s+/).length <= 60, `${factor.key} explainer under 60 words`);
    assert.doesNotMatch(`${factor.label} ${factor.caption} ${factor.about}`, /\b(buy|sell|hold|recommend|best)\b/i, factor.key);
  }
  assert.equal(SCORE_FACTORS.find((f) => f.key === "r").label, "Steadiness");
  assert.equal(blockFactor("risk").label, "Steadiness");
  assert.equal(blockFactor("nope"), null);
});

test("no advice words anywhere the builder speaks: steps, nudges, readouts and its own text", async () => {
  const advice = /\b(buy|sell|hold|recommend(ed|s)?|best|top picks?)\b/i;
  const spoken = [
    ...IMPORTANCE.map((step) => step.label),
    ...NUDGE.map((step) => step.label),
    aheadOf(72),
    importanceText("Momentum", 35, 30),
    driversText(scoreDrivers({ quality_score: 90, momentum_score: 40 }, { q: 50, m: 50 })),
  ];
  for (const text of spoken) assert.doesNotMatch(text, advice, text);
  const { readFileSync } = await import("node:fs");
  for (const file of ["../components/screener/score-builder.tsx", "../components/landing/factor-bar.tsx"]) {
    assert.doesNotMatch(readFileSync(new URL(file, import.meta.url), "utf8"), advice, file);
  }
});

test("importance reads in words; an older value reads as the nearer step", () => {
  assert.deepEqual(IMPORTANCE.map((step) => step.label), ["Ignore", "A little", "Some", "A lot", "Most"]);
  assert.equal(IMPORTANCE[importanceStep(EQUAL_START.q)].label, "Some");
  assert.equal(importanceStep(30), 3);
  assert.equal(importanceStep(15), 1, "a tie goes to the lower step");
  assert.equal(importanceStep(100), 4);
  assert.equal(importanceStep(undefined), 0);
});

test("shares are whole percents of the mix that add to 100", () => {
  const shares = mixShares({ q: 10, g: 10, m: 10, r: 0 }, SCORE_FACTORS);
  assert.deepEqual(shares.map((entry) => entry.key), ["q", "g", "m"]);
  assert.equal(shares.reduce((sum, entry) => sum + entry.share, 0), 100);
  assert.deepEqual(mixShares({ q: 50, m: 50, d: 100 }, SCORE_FACTORS), [{ key: "q", share: 50 }, { key: "m", share: 50 }], "points are not part of the mix");
  assert.deepEqual(mixShares({}, SCORE_FACTORS), []);
});

test("a screen reader hears the step and the share", () => {
  assert.equal(importanceText("Momentum", 35, 30), "Momentum: A lot, 30% of your mix");
  assert.equal(importanceText("Value", 0, 0), "Value: Ignore");
  assert.equal(aheadOf(71.6), "Ahead of 72% of stocks");
  assert.equal(aheadOf(null), null);
});

test("a row's drivers are its weighted measures by their part of the blend", () => {
  const row = { quality_score: 74, momentum_score: 82, growth_score: null, value_score: 10 };
  const drivers = scoreDrivers(row, { q: 20, m: 35, g: 20, v: 0 });
  assert.deepEqual(drivers.map((entry) => entry.key), ["m", "q"], "unweighted and missing measures are left out");
  assert.ok(Math.abs(drivers.reduce((sum, entry) => sum + entry.part, 0) - 1) < 1e-9);
  assert.equal(driversText(drivers), "Mostly Momentum (82) and Quality (74).");
  assert.equal(driversText(scoreDrivers({ quality_score: 60 }, { q: 20 })), "All Quality (60).");
  assert.equal(driversText([]), null);
});

test("a nudge reads Off, Light or Strong; an older multiple reads as the nearer one", () => {
  assert.deepEqual(NUDGE.map((step) => step.label), ["Off", "Light", "Strong"]);
  assert.equal(nudgeStep(0), 0);
  assert.equal(nudgeStep(45), 2);
  assert.equal(nudgeStep(100), 2);
  assert.equal(nudgeStep(10), 0);
});

test("the preview's top 5 is recomputed for every mix: a step moves scores, a different emphasis changes the names", () => {
  // Ten stocks: s0..s4 lead on quality, s5..s9 on momentum.
  const rows = Array.from({ length: 10 }, (_, i) => ({
    symbol: `s${i}`,
    company: `Co ${i}`,
    quality_score: i < 5 ? 90 - i : 40 - i,
    momentum_score: i < 5 ? 40 - i : 90 - i,
    growth_score: 50,
    value_score: 50,
    risk_score: 50,
  }));
  const names = (weights) => topByMix(rows, weights).map((row) => row.symbol);
  const equal = { ...EQUAL_START };
  const oneStep = { ...EQUAL_START, m: 35 };
  assert.equal(topByMix(rows, equal).length, 5);
  assert.notDeepEqual(
    topByMix(rows, equal).map((row) => [row.symbol, row.score]),
    topByMix(rows, oneStep).map((row) => [row.symbol, row.score]),
    "one step on Momentum changes the list",
  );
  assert.deepEqual(names({ q: 50 }), ["s0", "s1", "s2", "s3", "s4"]);
  assert.deepEqual(names({ m: 50 }), ["s5", "s6", "s7", "s8", "s9"]);
  assert.equal(topByMix(rows, equal)[0].company, "Co 0");
  assert.deepEqual(topByMix([], equal), []);
});

test("nudges move a stock along 0-100, never past it, and never tie the top", () => {
  // Twenty stocks; the five best on quality are also the cheapest, so a strong fair-value nudge piles them up past 100 raw.
  const rows = Array.from({ length: 20 }, (_, i) => ({
    symbol: `s${String(i).padStart(2, "0")}`,
    quality_score: 100 - i,
    dcf_valuation_score: i < 5 ? 100 : 50,
    dcf_blend_eligible: true,
  }));
  const raw = rawScores(rows, { q: 100, d: 50 });
  const scores = scoreRun(rows, { q: 100, d: 50 });
  assert.ok([...raw.values()].filter((v) => v > 100).length >= 2, "raw points do pass 100");
  const values = [...scores.values()];
  assert.equal(Math.max(...values), 100);
  assert.equal(Math.min(...values), 0);
  assert.equal(values.filter((v) => v === 100).length, 1, "one stock at the top, not a tie");
  const order = (map) => [...map.entries()].sort((a, b) => b[1] - a[1]).map(([symbol]) => symbol);
  assert.deepEqual(order(scores), order(raw), "the re-rank keeps the order the points gave");
  // No nudge: the blend's percentile, untouched.
  assert.deepEqual(scoreRun(rows, { q: 100 }), rawScores(rows, { q: 100 }));
});

test("Your score sorts lowest first when the header asks for it, unscored stocks still last", () => {
  const scores = new Map([["A", 90], ["B", 40], ["C", null], ["D", 40]]);
  assert.deepEqual(rankScores(scores, ["C", "A", "B", "D"], "asc").map((r) => r.symbol), ["B", "D", "A", "C"]);
  assert.deepEqual(rankScores(scores, ["C", "A", "B", "D"], "desc").map((r) => r.symbol), ["A", "B", "D", "C"]);
});
