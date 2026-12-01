import "server-only";

import { getCloudflareContext } from "@opennextjs/cloudflare";

import { batcher, D1_BINDINGS, runPlan, SOURCES } from "@/lib/db/d1-sources.mjs";
import { TableQuery } from "@/lib/db/table-query.mjs";
import { readsOffSupabase } from "@/lib/db/table-backend.mjs";
import { readLiveObject } from "@/lib/live-objects";

/**
 * Where the market data tables are read from: Supabase, Cloudflare D1, or an
 * R2 live object (docs/d1_migration_plan.md). Login, billing, watchlists and
 * notification_reads stay on Supabase whatever the setting.
 *
 * `TABLE_BACKEND` (a Worker variable) picks, per table: unset or "supabase"
 * reads everything from Supabase, as before; "d1" reads every table listed
 * below from Cloudflare; a comma list ("market_events,concall_feed") moves
 * only those, so tables flip one by one as their backfill is verified, and
 * flip back without a deploy. A table its worker writes to D1 alone
 * (`D1_ONLY`, lib/db/table-backend.mjs) is read from D1 whatever the setting.
 *
 * `withMarketTables` is the one seam: it replaces a Supabase client's `from`,
 * so every reader keeps its code and its return shape, and a moved table is
 * answered by `TableQuery` instead.
 */

function setting(): string {
  try {
    const value = (getCloudflareContext().env as Record<string, unknown>).TABLE_BACKEND;
    if (typeof value === "string") return value.trim();
  } catch {
    // Off Cloudflare (next dev, tests): the process environment.
  }
  return (process.env.TABLE_BACKEND ?? "").trim();
}

/** Whether `table` (the base table, or "live_quotes" for the live objects) is read off Supabase. */
export function readsFromCloudflare(table: string): boolean {
  return readsOffSupabase(setting(), table);
}

function routed(name: string): Source | null {
  const source = (SOURCES as Record<string, Source>)[name];
  return source && readsFromCloudflare(source.table) ? source : null;
}

/** The D1 binding's slice used here (the worker types are not a dependency). */
type D1Database = Parameters<typeof batcher>[0] extends (database: string) => infer D ? D : never;

const query = batcher((database) => {
  const name = (D1_BINDINGS as Record<string, string>)[database];
  const db = (getCloudflareContext().env as Record<string, unknown>)[name] as D1Database | undefined;
  if (!db) throw new Error(`no D1 binding ${name}`);
  return db;
});

/**
 * Who is reading: `null` when nobody with access is signed in (RLS's empty
 * answer), else whether ratings may be read. The service role reads as a
 * non-admin: shared caches carry no rating (lib/home-cache.ts).
 */
export type Reading = () => Promise<{ admin: boolean } | null>;

type Source = { table: string };
/** The parts of a TableQuery plan read here (lib/db/table-query.mjs builds it). */
type Plan = { count: boolean };

function executor(source: Source, reading: Reading) {
  return async (plan: Plan) => {
    const reader = await reading();
    if (!reader) return { rows: [], count: plan.count ? 0 : null };
    return runPlan(source, plan, reader.admin, { query, objectRows: readLiveObject });
  };
}

/** `client`, its `from` answering moved tables from D1 or R2 as `reading` allows. */
export function withMarketTables<T extends { from: (relation: string) => unknown }>(client: T, reading: Reading): T {
  const supabaseFrom = client.from.bind(client);
  client.from = ((relation: string) => {
    const source = routed(relation);
    return source ? new TableQuery(executor(source, reading)) : supabaseFrom(relation);
  }) as T["from"];
  return client;
}
