import assert from "node:assert/strict";
import { test } from "node:test";

import { serveCandles } from "./candle-gate.mjs";

const NOW = Date.now() / 1000;
const VIEWER = { sub: "u1", email: "a@b.in", plan: "allowlist", amr: [{ method: "otp", timestamp: NOW - 3600 }] };
const verify = async (token) => (token === "good" ? VIEWER : null);
const request = (query, token = "good") =>
  new Request(`https://cupel.test/api/candles?${query}`, token ? { headers: { authorization: `Bearer ${token}` } } : {});

/** A fetch stand-in that records the URLs it was asked for. */
function upstream(status = 200, body = '{"chart":{"result":[]}}') {
  const calls = [];
  const fetcher = async (url) => {
    calls.push(url);
    return new Response(body, { status });
  };
  return { calls, fetcher };
}

/** caches.default over a Map. */
function edgeCache() {
  const store = new Map();
  return {
    store,
    match: async (key) => store.get(key.url)?.clone(),
    put: async (key, value) => void store.set(key.url, value),
  };
}

test("serveCandles refuses a bad symbol, market or interval before any fetch", async () => {
  const { calls, fetcher } = upstream();
  for (const query of ["market=NSE&symbol=cupid&interval=D", "market=NSE&symbol=../x&interval=D", "market=BSE&symbol=CUPID&interval=D", "market=NSE&symbol=CUPID&interval=2m", "market=NSE&interval=D"]) {
    const response = await serveCandles(request(query), verify, undefined, undefined, fetcher);
    assert.equal(response.status, 400, query);
  }
  assert.equal(calls.length, 0);
});

test("serveCandles refuses a viewer without a valid token", async () => {
  const { calls, fetcher } = upstream();
  for (const token of [null, "bad"]) {
    const response = await serveCandles(request("market=NSE&symbol=CUPID&interval=D", token), verify, undefined, undefined, fetcher);
    assert.equal(response.status, 401);
  }
  assert.equal(calls.length, 0);
});

test("serveCandles passes Yahoo's body through for the asked ticker", async () => {
  const { calls, fetcher } = upstream(200, '{"chart":{"result":[{"timestamp":[1]}]}}');
  const response = await serveCandles(request("market=NSE&symbol=CUPID&interval=5m"), verify, undefined, undefined, fetcher);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("cache-control"), "private, max-age=60");
  assert.deepEqual(await response.json(), { chart: { result: [{ timestamp: [1] }] } });
  assert.deepEqual(calls, ["https://query1.finance.yahoo.com/v8/finance/chart/CUPID.NS?interval=5m&range=5d&includePrePost=false"]);
});

test("serveCandles answers a second viewer from the edge cache", async () => {
  const { calls, fetcher } = upstream(200, '{"ok":1}');
  const cache = edgeCache();
  const waited = [];
  const ctx = { waitUntil: (promise) => waited.push(promise) };
  const first = await serveCandles(request("market=NSE&symbol=CUPID&interval=D"), verify, cache, ctx, fetcher);
  assert.deepEqual(await first.json(), { ok: 1 });
  await Promise.all(waited);
  const second = await serveCandles(request("market=NSE&symbol=CUPID&interval=D"), verify, cache, ctx, fetcher);
  assert.deepEqual(await second.json(), { ok: 1 });
  assert.equal(calls.length, 1);
});

test("serveCandles reports Yahoo's refusal as a bad gateway, uncached", async () => {
  const { fetcher } = upstream(429, "Too Many Requests");
  const cache = edgeCache();
  const response = await serveCandles(request("market=NSE&symbol=CUPID&interval=D"), verify, cache, undefined, fetcher);
  assert.equal(response.status, 502);
  assert.equal(cache.store.size, 0);
  const unreachable = await serveCandles(request("market=NSE&symbol=CUPID&interval=D"), verify, cache, undefined, async () => {
    throw new Error("network");
  });
  assert.equal(unreachable.status, 502);
});
