/**
 * `POST /api/d1` with `{ reads: [{ relation, plan }] }`: the moved market tables a page reads
 * in the browser, answered by worker.mjs before the Next server loads (docs/static_pages_plan.md).
 * The browser builds the plan with the same query builder the server's seam uses
 * (lib/db/browser-tables.mjs); the plan is compiled here by the same code
 * (lib/db/d1-sources.mjs), so a read gives the rows the server would.
 *
 * D1 has no row-level security, so this is the gate: the token (a Bearer header, verified
 * against the project's key) must carry access, a gated table's rating fields are NULL for a
 * non-admin, and the model's verdict is stripped for everyone (SHOW_VERDICT, lib/ratings.mjs).
 * Only the relations in SOURCES that TABLE_BACKEND moves are answered; any other gets
 * `{ error: "supabase" }`, and the browser reads it from Supabase.
 */

import { readsOffSupabase } from "./db/table-backend.mjs";
import { batcher, D1_BINDINGS, nearest, runPlan, SOURCES } from "./db/d1-sources.mjs";
import { withoutVerdict } from "./ratings.mjs";
import { shellAccess } from "./shell-access.mjs";

export const D1_PATH = "/api/d1";
/** The Worker's TABLE_BACKEND, told to the browser so it asks Supabase or this gate without a round trip. */
export const TABLES_COOKIE = "cupel-tables";
// A request's reads are one page's: more is not a page.
export const MAX_READS = 24;
// Rows a read may return: a page reads a page of rows, and parsing more would spend the 10 ms.
export const MAX_ROWS = 2000;

const reply = (status, body) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", "cache-control": "no-store" } });

/**
 * Seconds a read's rows are kept at the edge. The workers write these tables every five minutes at
 * the most, every viewer asking for the same plan gets the same rows, and D1 bills each scan.
 */
export const READ_TTL = 60;

/** Where a read's rows are kept: by relation, plan and whether ratings are in them, never by viewer. */
async function cacheKey(request, read, plan, admin) {
  const bytes = new TextEncoder().encode(JSON.stringify([read.relation, plan, admin]));
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  return new Request(new URL(`/__d1/${[...digest].map((byte) => byte.toString(16).padStart(2, "0")).join("")}`, request.url));
}

/** The read's plan with its row count bounded, or null when it is not a plan. */
export function boundedPlan(plan) {
  if (!plan || typeof plan !== "object" || typeof plan.columns !== "string" || !Array.isArray(plan.filters) || !Array.isArray(plan.orders)) {
    return null;
  }
  const limit = plan.limit === null || plan.limit === undefined ? MAX_ROWS : Math.min(Number(plan.limit) || 0, MAX_ROWS);
  return { ...plan, limit, offset: Math.max(0, Number(plan.offset) || 0), count: Boolean(plan.count), head: Boolean(plan.head) };
}

/**
 * @param {Request} request
 * @param {Record<string, any>} env the Worker's bindings (D1_CORE, D1_EVIDENCE, D1_HISTORY, MARKET_DATA)
 * @param {(token: string) => Promise<Record<string, unknown> | null>} verify
 * @param {string} setting the trimmed TABLE_BACKEND
 * @param {{ match(key: Request): Promise<Response | undefined>, put(key: Request, value: Response): Promise<void> }} [cache] the edge cache (caches.default)
 * @param {{ waitUntil(promise: Promise<unknown>): void }} [ctx]
 */
export async function serveD1(request, env, verify, setting, cache, ctx) {
  if (request.method !== "POST") return reply(405, { error: "method" });
  const token = /^Bearer (\S+)$/.exec(request.headers.get("authorization") ?? "")?.[1];
  const access = shellAccess(token ? await verify(token).catch(() => null) : null, "/");
  if (access.kind !== "viewer") return reply(401, { error: "unauthorized" });
  const body = await request.json().catch(() => null);
  const reads = Array.isArray(body?.reads) ? body.reads : null;
  if (!reads || reads.length > MAX_READS) return reply(400, { error: "bad request" });

  const query = batcher(nearest((database) => {
    const db = env[D1_BINDINGS[database]];
    if (!db) throw new Error(`no D1 binding ${D1_BINDINGS[database]}`);
    return db;
  }));
  const objectRows = async (market, object) => {
    const file = await env.MARKET_DATA?.get(`live/${market}/${object}.json`);
    return file ? (JSON.parse(await file.text()).rows ?? []) : null;
  };
  const admin = access.viewer.role === "admin";
  const asked = await Promise.all(
    reads.map(async (read) => {
      const source = Object.hasOwn(SOURCES, read?.relation ?? "") ? SOURCES[read.relation] : null;
      if (!source || !readsOffSupabase(setting, source.table)) return { error: "supabase" };
      const plan = boundedPlan(read.plan);
      if (!plan) return { error: "bad plan" };
      const key = cache && (await cacheKey(request, read, plan, admin));
      const kept = key && (await cache.match(key).catch(() => undefined));
      return kept ? kept.json() : { source, plan, key };
    }),
  );
  // Every lookup is in before the first query, so the reads that missed still go to D1 as one batch.
  const results = await Promise.all(
    asked.map(async (read) => {
      if (!read.source) return read;
      try {
        const { rows, count } = await runPlan(read.source, read.plan, admin, { query, objectRows });
        const answer = { rows: rows.map(withoutVerdict), count };
        if (read.key) {
          const kept = new Response(JSON.stringify(answer), { headers: { "content-type": "application/json", "cache-control": `public, max-age=${READ_TTL}` } });
          ctx?.waitUntil(cache.put(read.key, kept).catch(() => undefined));
        }
        return answer;
      } catch (error) {
        return { error: error instanceof Error ? error.message : String(error) };
      }
    }),
  );
  return reply(200, { results });
}

/**
 * The Set-Cookie that tells the browser the Worker's TABLE_BACKEND, or null when the request
 * already carries it. Not HttpOnly: the browser's seam reads it. Not a secret: it names tables.
 */
export function tablesCookie(setting, cookieHeader) {
  const value = encodeURIComponent(setting);
  const sent = (cookieHeader ?? "").split(/;\s*/).find((part) => part.startsWith(`${TABLES_COOKIE}=`));
  if (sent === `${TABLES_COOKIE}=${value}`) return null;
  return `${TABLES_COOKIE}=${value}; Path=/; Max-Age=31536000; SameSite=Lax; Secure`;
}

/** The setting as the browser read it from the cookie ("" when absent). */
export function tablesSetting(cookieText) {
  const sent = (cookieText ?? "").split(/;\s*/).find((part) => part.startsWith(`${TABLES_COOKIE}=`));
  try {
    return sent ? decodeURIComponent(sent.slice(TABLES_COOKIE.length + 1)).trim() : "";
  } catch {
    return "";
  }
}
