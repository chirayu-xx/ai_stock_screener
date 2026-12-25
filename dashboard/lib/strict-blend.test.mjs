import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { BLEND_WEIGHTS } from "./cupel-blend.mjs";
import { objectKey, serveObject } from "./object-gate.mjs";
import { STRICT_MEASURES, isBlend, strictMix, strictObject, strictRows, strictScores, strictText } from "./strict-blend.mjs";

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
