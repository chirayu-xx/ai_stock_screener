/**
 * Where each moved market table lives off Supabase, and how a query plan is answered
 * there: shared by the server's seam (lib/db/market-repository.ts) and the static
 * pages' gate (lib/d1-gate.mjs, answered by worker.mjs before Next loads), so a read
 * gives the same rows and hides the same fields whichever path asked.
 */

import { RESULT_FEED, SNAPSHOT_COLUMNS } from "./d1-views.mjs";
import { compile, evaluate, readRow, splitExtra, UnsupportedQuery } from "./table-query.mjs";
import { isAdminOnlyField, isRatingField, withoutRatings } from "../ratings.mjs";

export const D1_BINDINGS = { core: "D1_CORE", evidence: "D1_EVIDENCE", history: "D1_HISTORY" };

const d1 = (database, table, extra = {}) => ({ kind: "d1", database, table, from: `"${table}"`, ...extra });

/** The name a reader asks Supabase for -> where it lives off Supabase. */
export const SOURCES = {
  concall_feed: d1("core", "concall_feed"),
  valuation_basis: d1("core", "valuation_basis"),
  quarterly_filings: d1("core", "quarterly_filings"),
  quarterly_result_feed: d1("core", "quarterly_filings", { from: RESULT_FEED }),
  financial_statements: d1("core", "financial_statements"),
  upcoming_events: d1("core", "upcoming_events"),
  market_events: d1("core", "market_events"),
  new_listings: d1("core", "new_listings"),
  universe_index: d1("core", "universe_index"),
  market_breadth: d1("core", "market_breadth"),
  // The *_visible views null ratings for a non-admin; D1 has no views, so `gated` does it here.
  screener_runs_visible: d1("core", "screener_runs", { gated: true }),
  // 91 real columns and one JSON "extra" for the rest (storage/d1/screener_snapshot.sql).
  screener_snapshot: d1("core", "screener_snapshot", { real: SNAPSHOT_COLUMNS }),
  screener_snapshot_visible: d1("core", "screener_snapshot", { gated: true, real: SNAPSHOT_COLUMNS }),
  bulk_block_deals: d1("evidence", "bulk_block_deals"),
  shareholding_patterns: d1("evidence", "shareholding_patterns"),
  company_documents: d1("evidence", "company_documents"),
  // D1 alone (storage/d1/company_announcements.sql): one company's rows, by its index.
  company_announcements: d1("evidence", "company_announcements"),
  // D1 alone (storage/d1/filing_details.sql): one company's segment tables, by its key.
  filing_details: d1("evidence", "filing_details"),
  screener_history_visible: d1("history", "screener_history", { gated: true }),
  index_members: { kind: "object", table: "index_members", object: "index-members" },
  market_calendar: { kind: "object", table: "market_calendar", object: "calendar" },
};

/** Boolean columns, which D1 holds as 0/1 (from the Supabase schema files). */
export const BOOLEANS = new Set(["has_data", "is_consolidated", "baseline", "has_consolidated", "has_standalone", "git_dirty", "factor_model_applied",
  "buy_eligible", "rating_capped", "dcf_blend_eligible", "transcript_scoring_eligible", "shadow_red_flag_would_change",
  "portfolio_actionable", "stage2_entry_censored", "advance_age_censored", "is_sme"]);

/**
 * A binding's nearest copy: a session that may start on any replica (D1 read replication, on since
 * 28 Dec 2026). The primary is in Asia and a request from India is served in Europe, so each read was
 * 0.6-3 s. A copy can trail the primary by moments, which every read here allows. One session per
 * binding, so the reads of one tick still go as one batch. Without replicas it is the primary.
 *
 * @template T
 * @param {(database: string) => T} bindingFor
 * @returns {(database: string) => T}
 */
export function nearest(bindingFor) {
  const sessions = new Map();
  return (database) => {
    const db = /** @type {any} */ (bindingFor(database));
    if (!sessions.has(db)) sessions.set(db, typeof db.withSession === "function" ? db.withSession("first-unconstrained") : db);
    return sessions.get(db);
  };
}

/**
 * `query(database, sql, args)` over D1 bindings, where statements asked for in the same tick
 * go to D1 as one batch: a page's Promise.all of reads is one query against the Free plan's
 * 50 a request. A failed batch is retried statement by statement, so one bad read fails alone.
 *
 * @param {(database: string) => { prepare(sql: string): { bind(...args: unknown[]): object }, batch(s: object[]): Promise<{ results: object[] }[]> }} bindingFor
 */
export function batcher(bindingFor) {
  const queued = new Map();
  const flush = (db, items) =>
    db.batch(items.map((item) => item.statement)).then(
      (results) => items.forEach((item, at) => item.resolve(results[at]?.results ?? [])),
      () => {
        for (const item of items) db.batch([item.statement]).then((results) => item.resolve(results[0]?.results ?? []), item.reject);
      },
    );
  return (database, sql, args) =>
    new Promise((resolve, reject) => {
      const db = bindingFor(database);
      let items = queued.get(db);
      if (!items) {
        items = [];
        queued.set(db, items);
        queueMicrotask(() => {
          const due = queued.get(db) ?? [];
          queued.delete(db);
          flush(db, due);
        });
      }
      items.push({ statement: db.prepare(sql).bind(...args), resolve, reject });
    });
}

/**
 * One plan answered from its source: SQL on D1, or the plan applied in memory to an R2 live
 * object's rows (read for one market). A gated table's rating fields are NULL for a
 * non-admin -- selected, filtered or sorted on -- as the *_visible views null them.
 *
 * @param {object} source an entry of SOURCES
 * @param {any} plan a TableQuery plan
 * @param {boolean} admin
 * @param {{ query: ReturnType<typeof batcher>, objectRows: (market: string, object: string) => Promise<object[] | null> }} io
 */
export async function runPlan(source, plan, admin, { query, objectRows }) {
  if (source.kind === "object") {
    const market = plan.filters.find((node) => node.op === "eq" && node.column === "market");
    if (!market) throw new UnsupportedQuery(`${source.table}: a live object is read for one market`);
    return evaluate(plan, (await objectRows(String(market.value), source.object)) ?? []);
  }
  const redacts = source.gated && !admin;
  const hide = redacts ? (column) => column === "*" || isRatingField(column) : () => false;
  const split = source.real ? splitExtra(plan, source.real, redacts ? isAdminOnlyField : undefined) : null;
  const { data, count } = compile(split?.plan ?? plan, source.from, hide, split?.extraKeys);
  const [rows, counted] = await Promise.all([
    data ? query(source.database, data.sql, data.args) : Promise.resolve([]),
    count ? query(source.database, count.sql, count.args) : Promise.resolve(null),
  ]);
  return {
    rows: rows.map((row) => readRow(row, BOOLEANS, split?.picks, redacts ? withoutRatings : null)),
    count: counted ? Number(counted[0]?.n ?? 0) : null,
  };
}
