import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { BLEND_WEIGHTS } from "./cupel-blend.mjs";
import { objectKey, serveObject } from "./object-gate.mjs";
import { STRICT_MEASURES, blendFigures, isBlend, strictMix, strictObject, strictRows, strictScores, strictText } from "./strict-blend.mjs";

const source = readFileSync(new URL("../../screener/cupel_blend.py", import.meta.url), "utf8");
const WEIGHTS = Object.fromEntries(
  [...source.match(/^WEIGHTS = \{([\s\S]*?)^\}/m)[1].matchAll(/"(\w+)": (\d+)/g)].map(([, key, weight]) => [key, Number(weight)]),
);

test("every mark the ranking weighs is named here, and nothing else", () => {
  assert.deepEqual(STRICT_MEASURES.map(({ key }) => key).sort(), Object.keys(WEIGHTS).sort());
});

test("the mix is the marks' weights by group, summing to 100", () => {
  const mix = strictMix(WEIGHTS);
  assert.deepEqual(mix.map(({ label, share }) => [label, share]), [
    ["Momentum", 29], ["Earnings call", 25], ["Quality", 18], ["Value", 14], ["Growth", 13], ["Steadiness", 1],
  ]);
  assert.deepEqual(mix[0].parts, [
    { label: "Share price", share: 10 }, { label: "Sub-industry", share: 8 },
    { label: "200-day average", share: 7 }, { label: "Price stage", share: 4 },
  ]);
  assert.deepEqual(mix[1].parts, []);
});

test("every NSE viewer reads the ranking, an admin with the estimates; the US has none", () => {
  assert.deepEqual([strictObject("NSE", true), strictObject("NSE", false), strictObject("US", true), strictObject("US", false)],
    ["cupel-blend", "cupel-blend-viewers", null, null]);
  assert.ok(isBlend({ ...BLEND_WEIGHTS }));
  assert.ok(!isBlend({ ...BLEND_WEIGHTS, m: 35 }));
});

test("each factor shows what the Blend adds to it, and a viewer no estimate", () => {
  const facts = { industry_rs: 91, industry_rotation: "leading", average_gap: -3.24, stage: "S2 Candidate", incremental_roce: 35.9, so_far: 46.9, guided: 35 };
  const marks = { industry: 94.9, average: 5, stage: 75, capital: 84.8, pace: 89.7 };
  const texts = (block, row) => blendFigures(block, row).map(({ label, text, mark }) => [label, text, mark]);
  const viewer = { marks, ...facts };
  assert.deepEqual(texts("momentum", viewer), [
    ["Sub-industry strength", "91 · Leading", 95], ["vs 200-day average", "−3.2%", 5], ["Price stage", "Nearing Stage 2", 75]]);
  assert.deepEqual(texts("quality", viewer), [["Return on new capital", "35.9%", 85]]);
  assert.deepEqual(texts("growth", viewer), [["Sales this year / guided", "+46.9% / 35.0%", 90]]);
  assert.deepEqual(texts("value", viewer), []);
  const admin = { marks: { ...marks, peg: 83.3, return: 60, future_growth: 43 }, ...facts, peg: 0.83, return: 9.4, growth: 12.9 };
  assert.deepEqual(texts("value", admin), [["Future PEG", "0.83×", 83], ["DCF return", "9.4%", 60]]);
  assert.deepEqual(texts("growth", admin).at(-1), ["Future sales growth", "+12.9%", 43]);
  const peg = (profit_growth) => texts("value", { ...admin, peg: 99, profit_growth })[0][1];
  assert.deepEqual([peg(-4.2), peg(0), peg(undefined)], ["Profit falling", "Profit not growing", "Profit not growing"]);
  const margin = { margin_now: 16.8, margin_used: 22, margin_year: 29, margin_guided: true };
  assert.deepEqual(texts("value", { ...admin, ...margin }).at(-1), ["FY29 margin, guided", "16.8% → 22.0%", null]);
  assert.deepEqual(texts("value", { ...admin, ...margin, margin_used: 16.8, margin_guided: false }).at(-1), ["FY29 margin, as today", "16.8%", null]);
  assert.deepEqual(texts("quality", undefined), []);
  assert.deepEqual(texts("call", { marks: { call: 79.8 } }), [["Tone and outlook", "80 of 100", 80]]);
});

test("a viewer's row names no rank", () => {
  assert.equal(strictText({ symbol: "A", percentile: 99, marks: { call: 93, stage: 0 } }, WEIGHTS),
    "Helped by Latest call (93). Held back by Price stage (0).");
});

test("a row says what lifts it and what holds it back", () => {
  const row = { symbol: "TERASOFT", rank: 110, marks: { call: 93, peg: 100, average: 0, stage: 0, quality: 62, pace: null } };
  assert.equal(strictText(row, WEIGHTS),
    "Rank 110. Helped by Latest call (93), Future PEG (100) and Business quality (62). Held back by 200-day average (0) and Price stage (0).");
  assert.equal(strictText({ symbol: "A", rank: 9, marks: {} }, WEIGHTS), "Rank 9.");
  assert.equal(strictRows({ rows: [row] }).get("TERASOFT"), row);
  assert.equal(strictRows(null).size, 0);
});

test("the grid's score is the place in the ranking", () => {
  assert.deepEqual([...strictScores({ rows: [{ symbol: "A", percentile: 99.8, score: 75 }] })], [["A", 99.8]]);
});

test("every surface that scores a run asks for the stricter Blend, or the CSV and the screen disagree", () => {
  const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
  assert.match(read("./run-scores.ts"), /readStrictBlend\(market, admin\)/);
  assert.match(read("./queries.ts"), /strictBlendScores\(market, admin, weights\)\) \?\? runScores\(/);
});

test("the gate keeps the estimates for an admin and gives every viewer the ranking", async () => {
  const bucket = { get: async () => ({ body: new Response("{}").body }) };
  const ask = async (name, claims) => (await serveObject(
    new Request(`https://cupel.in/api/objects?market=NSE&name=${name}`, { headers: { authorization: "Bearer t" } }),
    bucket, async () => claims)).status;
  const viewer = { sub: "u", email: "a@b.c", aud: "authenticated", amr: [{ method: "otp", timestamp: Math.floor(Date.now() / 1000) }] };
  const [full, open] = [strictObject("NSE", true), strictObject("NSE", false)];
  assert.equal(objectKey("US", full), null);
  assert.equal(objectKey("US", open), null);
  assert.deepEqual([await ask(full, { ...viewer, plan: "admin" }), await ask(full, { ...viewer, plan: "allowlist" }), await ask(full, null)], [200, 403, 401]);
  assert.deepEqual([await ask(open, { ...viewer, plan: "allowlist" }), await ask(open, null)], [200, 401]);
});
