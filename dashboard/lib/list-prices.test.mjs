import assert from "node:assert/strict";
import { test } from "node:test";

import { MOST_SYMBOLS, closesReader, priceShelf, serveListPrices } from "./list-prices.mjs";

const gzipped = (value) => new Blob([JSON.stringify(value)]).stream().pipeThrough(new CompressionStream("gzip"));
const SESSIONS = ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"];
/** A series as workers/price_series.py writes it: positions and paise, as differences. */
const series = (at, closes) => {
  const steps = (values) => JSON.stringify(values.map((value, i) => (i ? value - values[i - 1] : value)));
  return { session_deltas: steps(at), closes: steps(closes.map((close) => Math.round(close * 100))), volumes: steps(at.map(() => 1)) };
};
const FILES = {
  "price-series/NSE/calendar.json.gz": { sessions: JSON.stringify(SESSIONS) },
  "price-series/NSE/symbols/TCS.json.gz": series([0, 1, 2, 3], [100, 101.5, 99, 102]),
  "price-series/NSE/symbols/THIN.json.gz": series([0, 2], [10, 11]),
  // Published against a newer calendar than the one held.
  "price-series/NSE/symbols/AHEAD.json.gz": series([3, 4], [5, 6]),
};
/** A bucket that counts its reads and fails a key as many times as asked. */
function bucketOf(fails = {}) {
  const reads = [];
  return {
    reads,
    get: async (key) => {
      reads.push(key.split("/").pop());
      if (fails[key.split("/").pop()]-- > 0) throw new Error("network");
      return FILES[key] ? { body: gzipped(FILES[key]) } : null;
    },
  };
}

test("closes line up with the sessions, a gap where a stock did not trade, from the day asked", async () => {
  const closes = priceShelf(bucketOf(), "NSE");
  assert.deepEqual(await closes(["TCS", "THIN", "AHEAD", "NONE"], "2026-12-15"), {
    sessions: ["2026-12-15", "2026-12-16", "2026-12-17"],
    closes: { TCS: [101.5, 99, 102], THIN: [null, 11, null], AHEAD: [null, null, 5], NONE: null },
    failed: [],
  });
  // A day that was not a session starts at the next; one past the last has none.
  assert.deepEqual((await closes(["TCS"], "2026-12-13")).sessions, SESSIONS);
  assert.deepEqual((await closes(["TCS"], "2027-01-01")).closes.TCS, []);
});

test("a file is read once, by whoever asks, and again after an hour", async () => {
  let now = 0;
  const bucket = bucketOf();
  const closes = priceShelf(bucket, "NSE", () => now);
  await Promise.all([closes(["TCS"], "2026-12-14"), closes(["TCS", "THIN"], "2026-12-14")]);
  assert.deepEqual([...bucket.reads].sort(), ["THIN.json.gz", "TCS.json.gz", "calendar.json.gz"].sort());
  now = 3_600_001;
  await closes(["TCS"], "2026-12-14");
  assert.equal(bucket.reads.length, 5);
});

test("a failed file is tried again, then named as failed and never kept as having no prices", async () => {
  const closes = priceShelf(bucketOf({ "TCS.json.gz": 1, "THIN.json.gz": 2 }), "NSE");
  const first = await closes(["TCS", "THIN"], "2026-12-16");
  assert.deepEqual(first.closes, { TCS: [99, 102] });
  assert.deepEqual(first.failed, ["THIN"]);
  assert.deepEqual((await closes(["THIN"], "2026-12-16")).closes, { THIN: [11, null] });
});

test("without a calendar nothing can be dated, so the answer fails", async () => {
  await assert.rejects(priceShelf(bucketOf({ "calendar.json.gz": 2 }), "NSE")(["TCS"], "2026-12-14"), /network/);
});

test("the site asks the market's server, in Asia, and reads the files itself when it fails", async () => {
  const asked = [];
  const servers = (answer) => ({
    idFromName: (name) => name,
    get: (id, options) => ({ closes: async (...args) => (asked.push([id, options, ...args]), answer()) }),
  });
  assert.equal(await closesReader(servers(() => "theirs"), null)("NSE", ["TCS"], "2026-12-16"), "theirs");
  assert.deepEqual(asked, [["NSE", { locationHint: "apac" }, "NSE", ["TCS"], "2026-12-16"]]);
  const down = servers(() => {
    throw new Error("down");
  });
  assert.deepEqual((await closesReader(down, bucketOf())("NSE", ["TCS"], "2026-12-16")).closes, { TCS: [99, 102] });
  assert.deepEqual((await closesReader(undefined, bucketOf())("NSE", ["TCS"], "2026-12-16")).closes, { TCS: [99, 102] });
});

test("only a viewer is answered, and only for a well-formed list", async () => {
  const claims = { sub: "u1", email: "a@b.in", plan: "allowlist", amr: [{ method: "otp", timestamp: Date.now() / 1000 - 3600 }] };
  const verify = async (token) => (token === "good" ? claims : null);
  const closes = async () => ({ sessions: [], closes: {}, failed: [] });
  const ask = (query, token = "good", read = closes) =>
    serveListPrices(new Request(`https://cupel.in/api/list-prices?${new URLSearchParams(query)}`, { headers: { authorization: `Bearer ${token}` } }), read, verify);
  const good = { market: "NSE", from: "2026-12-15", symbols: "TCS,M&M,500325.BO" };
  const answer = await ask(good);
  assert.equal(answer.status, 200);
  assert.equal(answer.headers.get("cache-control"), "private, max-age=300");
  assert.equal((await ask(good, "bad")).status, 401);
  for (const wrong of [{ market: "LSE" }, { from: "yesterday" }, { symbols: "" }, { symbols: "../secret" }, { symbols: Array.from({ length: MOST_SYMBOLS + 1 }, (_, i) => `S${i}`).join(",") }]) {
    assert.equal((await ask({ ...good, ...wrong })).status, 400, JSON.stringify(wrong).slice(0, 60));
  }
  // An answer short of a stock is not one to keep.
  assert.equal((await ask(good, "good", async () => ({ sessions: [], closes: {}, failed: ["TCS"] }))).headers.get("cache-control"), "no-store");
  assert.equal((await ask(good, "good", async () => Promise.reject(new Error("down")))).status, 503);
});
