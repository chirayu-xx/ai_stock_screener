import { MARKET_LIST, type MarketCode } from "@/lib/markets";
import { createClient } from "@/lib/supabase/client";
import {
  SAVED_VIEWS_MAX,
  cleanViewName,
  cleanViewQuery,
  legacyImportRows,
} from "@/lib/saved-views.mjs";

/**
 * Saved views in the viewer's account (storage/saved_views_schema.sql).
 *
 * Read and written from the browser (the screener is a static page), so ownership
 * and access are RLS's: `user_id` defaults to auth.uid() and is never sent, and the
 * policy checks dashboard_has_access(). "Unavailable" (no session, or the table not
 * yet applied) sends the component back to browser storage, so nothing breaks
 * before the SQL is run.
 */

export type AccountView = { id: string; label: string; query: string };
type Failure = { ok: false; unavailable: boolean; error: string };
export type ViewsResult = { ok: true; views: AccountView[]; notMoved?: number } | Failure;

const TABLE_MISSING = new Set(["PGRST205", "42P01"]);
const MARKET_CODES = MARKET_LIST.map((market) => market.code);
const UNAVAILABLE: Failure = { ok: false, unavailable: true, error: "" };
const COLUMNS = "id, name, query, market";

type Row = { id: string; name: string; query: string; market: string };

function failure(error: { code?: string; message: string }, what: string): Failure {
  if (TABLE_MISSING.has(error.code ?? "")) return UNAVAILABLE;
  if (error.message.includes("saved_views_cap")) {
    return { ok: false, unavailable: false, error: `You can keep ${SAVED_VIEWS_MAX} views per market. Delete one first.` };
  }
  console.error(`${what} failed`, error.message);
  return { ok: false, unavailable: false, error: "Could not update your saved views." };
}

async function session(market: unknown) {
  if (!MARKET_CODES.includes(market as MarketCode)) return null;
  const supabase = createClient();
  const { data } = await supabase.auth.getSession();
  return data.session ? supabase : null;
}

const toView = (row: Row): AccountView => ({ id: row.id, label: row.name, query: row.query });

/**
 * The viewer's views in one market. `legacy` is the browser's old list: it is
 * moved into the account first, in one insert; the caller clears what it sent
 * on success. `notMoved` is how many the per-market cap kept out.
 */
export async function loadSavedViews(
  market: MarketCode,
  legacy: Array<{ label: string; query: string }> = [],
): Promise<ViewsResult> {
  const supabase = await session(market);
  if (!supabase) return UNAVAILABLE;

  const { data, error } = await supabase
    .from("saved_views")
    .select(COLUMNS)
    .order("created_at", { ascending: true });
  if (error) return failure(error, "loadSavedViews");
  let rows = (data ?? []) as Row[];
  let notMoved = 0;

  if (Array.isArray(legacy) && legacy.length) {
    const names: Record<string, string[]> = {};
    for (const row of rows) (names[row.market] ??= []).push(row.name);
    const { rows: fresh, notMoved: capped } = legacyImportRows(legacy, names, MARKET_CODES);
    notMoved = capped;
    if (fresh.length) {
      const { data: added, error: insertError } = await supabase
        .from("saved_views")
        .insert(fresh)
        .select(COLUMNS);
      if (insertError) return failure(insertError, "importSavedViews");
      rows = [...rows, ...((added ?? []) as Row[])];
    }
  }

  return { ok: true, views: rows.filter((row) => row.market === market).map(toView), notMoved };
}

/** Save under a name; the same name, in any case, is overwritten. */
export async function saveView(
  market: MarketCode,
  label: string,
  query: string,
): Promise<{ ok: true; view: AccountView } | Failure> {
  const name = cleanViewName(label);
  const clean = cleanViewQuery(query);
  if (!name || !clean) return { ok: false, unavailable: false, error: "Nothing to save." };
  const supabase = await session(market);
  if (!supabase) return UNAVAILABLE;

  const { data: existing, error: readError } = await supabase
    .from("saved_views")
    .select("id, name")
    .eq("market", market);
  if (readError) return failure(readError, "saveView");
  const same = ((existing ?? []) as Array<{ id: string; name: string }>).find(
    (row) => row.name.toLowerCase() === name.toLowerCase(),
  );

  const table = supabase.from("saved_views");
  const write = same
    ? table.update({ name, query: clean, updated_at: new Date().toISOString() }).eq("id", same.id)
    : table.insert({ market, name, query: clean });
  const { data, error } = await write.select(COLUMNS).single();
  if (error || !data) return failure(error ?? { message: "no row returned" }, "saveView");
  return { ok: true, view: toView(data as Row) };
}

export async function deleteView(market: MarketCode, id: string): Promise<ViewsResult> {
  const supabase = await session(market);
  if (!supabase) return UNAVAILABLE;
  const { error } = await supabase.from("saved_views").delete().eq("id", String(id));
  if (error) return failure(error, "deleteView");
  return { ok: true, views: [] };
}
