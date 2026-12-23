import assert from "node:assert/strict";
import test from "node:test";

import { objectKey, serveObject } from "./object-gate.mjs";
import { APP_HOME, landingRedirect, loginPath, sessionToken, shellAccess, tokenClaims } from "./shell-access.mjs";

const NOW = 1_800_000_000;
const claims = (extra = {}) => ({
  sub: "u1",
  email: " a@b.in ",
  amr: [{ method: "otp", timestamp: NOW - 3600 }],
  ...extra,
});

test("no session, or one with no email, goes to login keeping the destination", () => {
  assert.deepEqual(shellAccess(null, "/ind/flows", NOW), { kind: "redirect", to: "/login?next=%2Find%2Fflows" });
  assert.equal(shellAccess(claims({ email: "" }), "/ind/flows", NOW).kind, "redirect");
});

test("an over-age session is signed out and sent to login as expired", () => {
  const old = claims({ plan: "admin", amr: [{ method: "otp", timestamp: NOW - 30 * 86_400 }] });
  assert.deepEqual(shellAccess(old, "/ind/flows", NOW), {
    kind: "redirect",
    to: "/login?next=%2Find%2Fflows&error=session_expired",
    signOut: true,
  });
});

test("a lapsed plan goes to pricing; a token with no plan claim asks for a refresh", () => {
  assert.deepEqual(shellAccess(claims({ plan: "trial", access_until: NOW - 1 }), "/x", NOW), {
    kind: "redirect",
    to: "/pricing?lapsed=1",
  });
  assert.deepEqual(shellAccess(claims(), "/x", NOW), { kind: "legacy" });
});

test("an entitled viewer gets an id, a trimmed email and a role", () => {
  const admin = shellAccess(claims({ plan: "admin" }), "/x", NOW);
  assert.equal(admin.kind, "viewer");
  assert.equal(admin.viewer.email, "a@b.in");
  assert.equal(admin.viewer.role, "admin");
  const trial = shellAccess(claims({ plan: "trial", access_until: NOW + 86_400 }), "/x", NOW);
  assert.equal(trial.viewer.role, "viewer");
  assert.equal(trial.viewer.access.daysLeft, 1);
});

test("loginPath matches the proxy's query", () => {
  assert.equal(loginPath("/ind/flows?x=1"), "/login?next=%2Find%2Fflows%3Fx%3D1");
});

test("only the listed objects have keys", () => {
  assert.equal(objectKey("NSE", "fpi-flows"), "live/NSE/fpi-flows.json");
  assert.equal(objectKey("NSE", "sector-directory"), "sectors/NSE/directory.json");
  assert.equal(objectKey("US", "intraday"), "live/US/intraday.json");
  assert.equal(objectKey("NSE", "period-movers"), "live/NSE/period-movers.json");
  assert.equal(objectKey("NSE", "sector-symbols"), "sectors/NSE/symbols.json");
  assert.equal(objectKey("NSE", "index-symbols"), "index-members/NSE/symbols.json");
  assert.equal(objectKey("US", "index-symbols"), null);
  assert.equal(objectKey("NSE", "announcements-day", "2026-12-12"), "live/NSE/announcements-day/2026-12-12.json");
  assert.equal(objectKey("NSE", "announcements-day", "../feed"), null);
  assert.equal(objectKey("NSE", "announcements-day"), null);
  assert.equal(objectKey("US", "announcements-day", "2026-12-12"), null);
  assert.equal(objectKey("NSE", "announcements-all"), null, "the 30-day object is gone");
  assert.equal(objectKey("NSE", "ipos"), "live/NSE/ipos.json");
  assert.equal(objectKey("US", "facts"), "facts/US/latest.json");
  assert.equal(objectKey("NSE", "facts", "2026-11-14"), "facts/NSE/latest.json");
  assert.equal(objectKey("US", "ipos"), null);
  assert.equal(objectKey("US", "results", "2026-09-30"), "live/US/results/2026-09-30.json");
  assert.equal(objectKey("NSE", "results-lines", "2026-09-30"), "live/NSE/results-lines/2026-09-30.json");
  assert.equal(objectKey("NSE", "results", "../quotes"), null);
  assert.equal(objectKey("NSE", "results"), null);
  assert.equal(objectKey("NSE", "quotes"), null);
  assert.equal(objectKey("NSE", "constructor"), null);
  assert.equal(objectKey("LSE", "fpi-flows"), null);
  assert.equal(objectKey(null, null), null);
});

test("a price series is keyed by a plain exchange symbol, never a path", () => {
  assert.equal(objectKey("NSE", "price-series", "M&M"), "price-series/NSE/symbols/M&M.json.gz");
  assert.equal(objectKey("NSE", "index-bars", "nifty-capital-markets"), "index-bars/NSE/nifty-capital-markets.json.gz");
  assert.equal(objectKey("NSE", "index-bars", "../history"), null);
  assert.equal(objectKey("NSE", "index-bars", "NIFTY-50"), null);
  assert.equal(objectKey("US", "index-bars", "sp-500"), null);
  assert.equal(objectKey("NSE", "price-series", "nifty-50"), null);
  assert.equal(objectKey("US", "industry-directory"), "industries/US/directory.json");
  assert.equal(objectKey("NSE", "industry", "pharmaceuticals"), "industries/NSE/pharmaceuticals.json");
  assert.equal(objectKey("NSE", "industry", "../directory"), null);
  assert.equal(objectKey("NSE", "industry", "Pharma"), null);
  assert.equal(objectKey("NSE", "industry"), null);
  assert.equal(objectKey("NSE", "price-series", "500325.BO"), "price-series/NSE/symbols/500325.BO.json.gz");
  assert.equal(objectKey("NSE", "price-series", "../calendar"), null);
  assert.equal(objectKey("NSE", "price-series", "tcs/x"), null);
  assert.equal(objectKey("NSE", "price-series"), null);
  assert.equal(objectKey("US", "price-calendar"), "price-series/US/calendar.json.gz");
});

const bucket = { get: async (key) => (key === "live/NSE/fpi-flows.json" ? { body: '{"rows":[]}' } : null) };
const verify = async (token) => (token === "good" ? claims({ plan: "allowlist" }) : null);
const request = (query, token) =>
  new Request(`https://x.test/api/objects?${query}`, token ? { headers: { authorization: `Bearer ${token}` } } : {});

test("an object is passed through only to a verified viewer with access", async () => {
  const ok = await serveObject(request("market=NSE&name=fpi-flows", "good"), bucket, verify);
  assert.equal(ok.status, 200);
  assert.equal(await ok.text(), '{"rows":[]}');
  assert.match(ok.headers.get("cache-control"), /^private/);

  assert.equal((await serveObject(request("market=NSE&name=fpi-flows"), bucket, verify)).status, 401);
  assert.equal((await serveObject(request("market=NSE&name=fpi-flows", "forged"), bucket, verify)).status, 401);
  const throws = async () => { throw new Error("jwks down"); };
  assert.equal((await serveObject(request("market=NSE&name=fpi-flows", "good"), bucket, throws)).status, 401);
  const lapsed = async () => claims({ plan: "trial", access_until: 1 });
  assert.equal((await serveObject(request("market=NSE&name=fpi-flows", "good"), bucket, lapsed)).status, 401);
});

test("an unlisted name is refused before the token is read; a missing object is a 404", async () => {
  let asked = false;
  const spy = async () => ((asked = true), null);
  assert.equal((await serveObject(request("market=NSE&name=quotes", "good"), bucket, spy)).status, 400);
  assert.equal(asked, false);
  assert.equal((await serveObject(request("market=NSE&name=fii-dii-flows", "good"), bucket, verify)).status, 404);
});

test("a token's claims are read locally, and anything unreadable is null", () => {
  const encode = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");
  const payload = { sub: "u1", email: "ä@b.in", plan: "admin" };
  assert.deepEqual(tokenClaims(`${encode({ alg: "ES256" })}.${encode(payload)}.sig`), payload);
  assert.equal(shellAccess(tokenClaims(`h.${encode(claims({ plan: "admin" }))}.s`), "/ind", NOW).kind, "viewer");
  for (const bad of [null, undefined, "", "one-part", "h.%%%.s", `h.${encode("text")}.s`]) {
    assert.equal(tokenClaims(bad), null);
  }
});

const b64url = (text) => Buffer.from(text).toString("base64url");
const jwt = (payload) => `h.${b64url(JSON.stringify(payload))}.s`;
const sessionCookie = (payload, name = "sb-proj-auth-token") =>
  `${name}=base64-${b64url(JSON.stringify({ access_token: jwt(payload), refresh_token: "r" }))}`;

test("the session token is read from one cookie, its chunks in order, or the older URI-encoded JSON", () => {
  const whole = sessionCookie({ sub: "u1" });
  assert.deepEqual(tokenClaims(sessionToken(`theme=dark; ${whole}`)), { sub: "u1" });
  const value = whole.split("=")[1];
  const chunked = `sb-proj-auth-token.1=${value.slice(40)}; other=1; sb-proj-auth-token.0=${value.slice(0, 40)}`;
  assert.deepEqual(tokenClaims(sessionToken(chunked)), { sub: "u1" });
  const legacy = `sb-proj-auth-token=${encodeURIComponent(JSON.stringify({ access_token: jwt({ sub: "u2" }) }))}`;
  assert.deepEqual(tokenClaims(sessionToken(legacy)), { sub: "u2" });
});

test("no session cookie, a sign-in's code verifier alone, or a garbled one reads as no token", () => {
  assert.equal(sessionToken(""), null);
  assert.equal(sessionToken(undefined), null);
  assert.equal(sessionToken("sb-proj-auth-token-code-verifier=abc"), null);
  assert.equal(sessionToken("sb-proj-auth-token=base64-!!!"), null);
  assert.equal(sessionToken("sb-proj-auth-token=base64-" + b64url("{}")), null);
});

test("the landing page sends only a viewer with access into the app", () => {
  assert.equal(landingRedirect(sessionCookie(claims({ plan: "trial", access_until: NOW + 86_400 })), NOW), APP_HOME);
  assert.equal(landingRedirect(sessionCookie(claims({ plan: "admin" })), NOW), APP_HOME);
  assert.equal(APP_HOME, "/ind");
  // Signed out, lapsed, over-age, a token from before the access hook, a token with no email: the landing page.
  assert.equal(landingRedirect("theme=dark", NOW), null);
  assert.equal(landingRedirect(sessionCookie(claims({ plan: "trial", access_until: NOW - 1 })), NOW), null);
  assert.equal(landingRedirect(sessionCookie(claims({ plan: "none" })), NOW), null);
  const old = claims({ plan: "admin", amr: [{ method: "otp", timestamp: NOW - 30 * 86_400 }] });
  assert.equal(landingRedirect(sessionCookie(old), NOW), null);
  assert.equal(landingRedirect(sessionCookie(claims()), NOW), null);
  assert.equal(landingRedirect(sessionCookie(claims({ plan: "admin", email: "" })), NOW), null);
});

test("an object is read from R2 once and then from the edge cache, after the token check", async () => {
  const store = new Map();
  const cache = { match: async (key) => store.get(key.url)?.clone(), put: async (key, value) => void store.set(key.url, value) };
  let reads = 0;
  const r2 = { get: async () => ((reads += 1), { body: new Response('{"rows":[1]}').body }) };
  const pending = [];
  const ctx = { waitUntil: (promise) => pending.push(promise) };

  const first = await serveObject(request("market=NSE&name=live-market", "good"), r2, verify, cache, ctx);
  assert.equal(await first.text(), '{"rows":[1]}');
  await Promise.all(pending);
  assert.equal(first.headers.get("cache-control"), "private, max-age=60");
  assert.equal(store.get("https://x.test/__objects/live/NSE/market.json").headers.get("cache-control"), "public, max-age=60");

  const second = await serveObject(request("market=NSE&name=live-market", "good"), r2, verify, cache, ctx);
  assert.equal(await second.text(), '{"rows":[1]}');
  assert.equal(reads, 1);

  const refused = await serveObject(request("market=NSE&name=live-market", "forged"), r2, verify, { match: () => assert.fail("read the cache") }, ctx);
  assert.equal(refused.status, 401);

  await serveObject(request("market=NSE&name=fpi-flows", "good"), r2, verify, cache, ctx);
  await Promise.all(pending);
  assert.equal(store.get("https://x.test/__objects/live/NSE/fpi-flows.json").headers.get("cache-control"), "public, max-age=300");
});

test("an expired Tools object is served at once while a new copy is read behind it; a live one never is", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: 1_000_000 });
  const store = new Map();
  // As the edge does, a copy past its max-age is gone.
  const cache = {
    match: async (key) => (store.get(key.url)?.until > Date.now() ? store.get(key.url).value.clone() : undefined),
    put: async (key, value) => void store.set(key.url, { value, until: Date.now() + 1000 * Number(/max-age=(\d+)/.exec(value.headers.get("cache-control"))[1]) }),
  };
  let version = 1;
  const r2 = { get: async () => (version ? { body: new Response(`v${version}`).body } : Promise.reject(new Error("R2 down"))) };
  const pending = [];
  const read = async (name) => {
    const response = await serveObject(request(`market=NSE&name=${name}`, "good"), r2, verify, cache, { waitUntil: (promise) => pending.push(promise) });
    const text = await response.text();
    await Promise.all(pending);
    return `${text} ${response.headers.get("cache-control")}`;
  };
  assert.equal(await read("concalls"), "v1 private, max-age=300");
  await read("live-market");

  version = 2;
  t.mock.timers.setTime(1_000_000 + 1_800_000);
  assert.equal(await read("live-market"), "v2 private, max-age=60");
  assert.equal(await read("concalls"), "v1 private, max-age=0");
  assert.equal(await read("concalls"), "v2 private, max-age=300");

  // The bucket failing behind it leaves the copy; past the hour nothing is left to serve.
  version = 0;
  t.mock.timers.setTime(1_000_000 + 3_600_000);
  assert.equal(await read("concalls"), "v2 private, max-age=0");
  t.mock.timers.setTime(1_000_000 + 9_000_000);
  version = 3;
  assert.equal(await read("concalls"), "v3 private, max-age=300");
});

test("a company's payload is redacted for the viewer, never passed through", async () => {
  const stored = { Rating: "BUY", Final_Score: 71, Sector: "Energy" };
  const gz = async () => ({ body: new Response(JSON.stringify(stored)).body.pipeThrough(new CompressionStream("gzip")) });
  const keys = [];
  const r2 = { get: async (key) => (keys.push(key), gz()) };
  const admin = async (token) => (token === "admin" ? claims({ plan: "admin" }) : verify(token));
  const read = async (token) => (await serveObject(request("market=NSE&name=snapshot-payload&symbol=2026-12-17/RELIANCE", token), r2, admin)).json();

  assert.deepEqual(await read("good"), { Sector: "Energy" });
  assert.deepEqual(await read("admin"), { Rating: "BUY", Sector: "Energy" });
  assert.equal(keys[0], "snapshot-payload/NSE/2026-12-17/RELIANCE.json.gz");
  assert.equal(objectKey("NSE", "snapshot-payload", "../RELIANCE"), null);
  assert.equal(objectKey("NSE", "sector", "weights"), null);
});
