import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { test } from "node:test";

import { boundedPlan, MAX_ROWS, serveD1, tablesCookie, tablesSetting } from "./d1-gate.mjs";
import { nearest } from "./db/d1-sources.mjs";
import { withBrowserTables } from "./db/browser-tables.mjs";

const DDL = `
CREATE TABLE market_events (id INTEGER PRIMARY KEY, market TEXT, kind TEXT, symbol TEXT, event_key TEXT, occurred_at TEXT, baseline INTEGER);
CREATE TABLE screener_runs (market TEXT, run_date TEXT, row_count INTEGER, rating_counts TEXT, model_version TEXT);`;

/** A D1 binding over node:sqlite, with the batch() the gate uses; `batches` counts round trips. */
function d1() {
  const db = new DatabaseSync(":memory:");
  db.exec(DDL);
  db.exec(`INSERT INTO market_events VALUES (1,'NSE','results','TCS','Q2','2026-11-30T10:00:00',0),
    (2,'NSE','results','INFY','Q2','2026-12-01T10:00:00',0), (3,'US','results','TCS','Q3','2026-12-01T11:00:00',1);
    INSERT INTO screener_runs VALUES ('NSE','2026-12-01',500,'{"BUY":3}','m5');`);
  const binding = {
    batches: 0,
    prepare: (sql) => ({ bind: (...args) => ({ sql, args }) }),
    batch: async (statements) => {
      binding.batches += 1;
      return statements.map(({ sql, args }) => ({ results: db.prepare(sql).all(...args) }));
    },
  };
  return binding;
}

const NOW = Math.floor(Date.now() / 1000);
// "none" is a lapsed plan: its access ended an hour ago.
const viewer = (plan = "trial") => ({
  sub: "u1", email: "a@b.c", plan, access_until: plan === "none" ? NOW - 3600 : NOW + 86_400,
  amr: [{ method: "otp", timestamp: NOW - 60 }],
});

function harness({ setting = "d1", claims = viewer("trial") } = {}) {
  const core = d1();
  const env = { D1_CORE: core, D1_EVIDENCE: core, D1_HISTORY: core };
  const verify = async (token) => (token === "good" ? claims : null);
  const send = (path, init) => serveD1(new Request(`https://x${path}`, init), env, verify, setting);
  const supabase = { from: (relation) => ({ supabase: relation }) };
  const client = withBrowserTables(supabase, { setting: () => setting, token: async () => "good", fetch: send });
  return { client, core, send };
}

test("a moved table is read through the gate with the query builder's own answer", async () => {
  const { client } = harness();
  const { data, error } = await client.from("market_events").select("symbol, kind").eq("market", "NSE").order("occurred_at", { ascending: false });
  assert.equal(error, null);
  assert.deepEqual(data, [{ symbol: "INFY", kind: "results" }, { symbol: "TCS", kind: "results" }]);
});

test("a page's reads in one tick are one request and one D1 batch", async () => {
  const { client, core } = harness();
  const [a, b] = await Promise.all([
    client.from("market_events").select("id").eq("market", "NSE"),
    client.from("market_events").select("id", { count: "exact", head: true }).eq("market", "US"),
  ]);
  assert.equal(a.data.length, 2);
  assert.equal(b.count, 1);
  assert.equal(core.batches, 1);
});

test("a table the setting does not move, or one never moved, stays on Supabase", async () => {
  assert.deepEqual(harness({ setting: "" }).client.from("market_events"), { supabase: "market_events" });
  assert.deepEqual(harness().client.from("watchlists"), { supabase: "watchlists" });
  // concall_feed is written to D1 alone, so it is read there whatever the setting.
  assert.notDeepEqual(harness({ setting: "" }).client.from("concall_feed"), { supabase: "concall_feed" });
});

test("a gated table hides ratings from a non-admin, not from an admin", async () => {
  const read = (claims) =>
    harness({ claims }).client.from("screener_runs_visible").select("run_date, rating_counts, model_version").eq("market", "NSE").maybeSingle();
  const viewerRow = (await read(viewer("trial"))).data;
  assert.equal(viewerRow.rating_counts, null);
  assert.equal(viewerRow.model_version, "m5");
  const adminRow = (await read(viewer("admin"))).data;
  assert.deepEqual(adminRow.rating_counts, { BUY: 3 });
});

test("the gate refuses a token without access, a relation off the list, and a read it is not asked for", async () => {
  const { send } = harness({ claims: viewer("none") });
  const body = JSON.stringify({ reads: [{ relation: "market_events", plan: boundedPlan({ columns: "id", filters: [], orders: [] }) }] });
  assert.equal((await send("/api/d1", { method: "POST", headers: { authorization: "Bearer good" }, body })).status, 401);
  assert.equal((await send("/api/d1", { method: "POST", headers: { authorization: "Bearer bad" }, body })).status, 401);

  const open = harness().send;
  const odd = JSON.stringify({ reads: [{ relation: "subscriptions", plan: { columns: "*", filters: [], orders: [] } }, { relation: "market_events", plan: "x" }] });
  const reply = await (await open("/api/d1", { method: "POST", headers: { authorization: "Bearer good" }, body: odd })).json();
  assert.deepEqual(reply.results, [{ error: "supabase" }, { error: "bad plan" }]);
  assert.equal((await open("/api/d1", { method: "GET", headers: { authorization: "Bearer good" } })).status, 405);
});

test("a column name that is not a plain name is refused, never put in the SQL", async () => {
  const { send } = harness();
  const plan = { columns: "id", filters: [{ op: "eq", column: 'id" OR 1=1 --', value: 1 }], orders: [] };
  const reply = await (await send("/api/d1", { method: "POST", headers: { authorization: "Bearer good" }, body: JSON.stringify({ reads: [{ relation: "market_events", plan }] }) })).json();
  assert.match(reply.results[0].error, /not a plain column name/);
});

test("a read's rows are bounded", () => {
  assert.equal(boundedPlan({ columns: "*", filters: [], orders: [], limit: null }).limit, MAX_ROWS);
  assert.equal(boundedPlan({ columns: "*", filters: [], orders: [], limit: 1e9 }).limit, MAX_ROWS);
  assert.equal(boundedPlan({ columns: "*", filters: [], orders: [], limit: 50, offset: -4 }).offset, 0);
});

test("the tables cookie is written only when the browser's copy differs, and read back", () => {
  assert.equal(tablesCookie("d1", "a=1; cupel-tables=d1"), null);
  assert.match(tablesCookie("market_events,concall_feed", "cupel-tables=d1"), /^cupel-tables=market_events%2Cconcall_feed; Path=\//);
  assert.equal(tablesSetting("x=1; cupel-tables=market_events%2Cconcall_feed"), "market_events,concall_feed");
  assert.equal(tablesSetting("x=1"), "");
});

test("the same read is asked of D1 once, and an admin never gets a viewer's copy", async () => {
  const core = d1();
  const env = { D1_CORE: core, D1_EVIDENCE: core, D1_HISTORY: core };
  const kept = new Map();
  const cache = { match: async (key) => kept.get(key.url)?.clone(), put: async (key, value) => void kept.set(key.url, value) };
  const ctx = { waitUntil: () => undefined };
  const clientOf = (token) => withBrowserTables({ from: () => null }, {
    setting: () => "d1",
    token: async () => token,
    fetch: (path, init) => serveD1(new Request(`https://x${path}`, init), env, async (sent) => ({ trial: viewer("trial"), admin: viewer("admin") })[sent] ?? null, "d1", cache, ctx),
  });
  const read = (token) => clientOf(token).from("screener_runs_visible").select("run_date, rating_counts").eq("market", "NSE").maybeSingle();
  assert.equal((await read("trial")).data.rating_counts, null);
  assert.equal((await read("trial")).data.run_date, "2026-12-01");
  assert.equal(core.batches, 1);
  assert.deepEqual((await read("admin")).data.rating_counts, { BUY: 3 });
  assert.equal(core.batches, 2);
  // The token is checked before the cache is asked.
  assert.ok((await read("stranger")).error);
});

test("a failed read is not kept", async () => {
  const core = d1();
  const puts = [];
  const cache = { match: async () => undefined, put: async (key) => void puts.push(key.url) };
  const body = JSON.stringify({ reads: [{ relation: "market_events", plan: { columns: "nothing", filters: [], orders: [] } }] });
  const request = new Request("https://x/api/d1", { method: "POST", headers: { authorization: "Bearer good" }, body });
  const { results } = await (await serveD1(request, { D1_CORE: core }, async () => viewer(), "d1", cache, { waitUntil: () => undefined })).json();
  assert.ok(results[0].error);
  assert.deepEqual(puts, []);
});

test("a read may be answered by the nearest copy, one session a database, so a tick stays one batch", () => {
  const asked = [];
  const session = { prepare() {}, batch() {} };
  const core = { withSession: (from) => (asked.push(from), session) };
  const plain = {};
  const db = nearest((name) => (name === "core" ? core : plain));
  assert.equal(db("core"), session);
  assert.equal(db("core"), session);
  assert.deepEqual(asked, ["first-unconstrained"]);
  assert.equal(db("evidence"), plain, "a binding without sessions is read as it is");
});
