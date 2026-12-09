import type { SupabaseClient } from "@supabase/supabase-js";

import type { ResultCardData } from "@/components/results/result-card";
import { feedSymbols, industryOptions, isDefaultView, isGrowthRule, parseEventFilters } from "@/lib/event-filters.mjs";
import { monthsBefore } from "@/lib/financials.mjs";
import type { Market, MarketCode } from "@/lib/markets";
import { presentationFor } from "@/lib/presentations.mjs";
import {
  readDeclaredSymbols,
  readLatestResultQuarter,
  readQuarterFilings,
  readQuarterLines,
  readResultFeed,
  type QuarterFiling,
  type ResultFeedEntry,
} from "@/lib/result-reads";
import { readObject } from "@/lib/browser-objects";
import { GROWTH_SCAN, US_QUARTERS, factsFromObject, shownCount } from "@/lib/results-page.mjs";
import { chosenQuarter, groupByAnnouncedDay, passesGrowth, quarterEnds, quarterLabel, quarterWindow, resultCard } from "@/lib/results.mjs";
import { searchTerm } from "@/lib/concalls.mjs";
import { PUSH_DOWN_MAX } from "@/lib/symbol-scope.mjs";
import { eventsFromRows, notDeclared } from "@/lib/upcoming.mjs";
import { readUpcoming, UpcomingTableMissing, type UpcomingEvent } from "@/lib/upcoming-reads";

/**
 * Everything the Results page shows, read in the browser as the viewer (docs/static_pages_plan.md),
 * by the rules the server page used: the run's company facts scope the feed (lib/event-filters.mjs),
 * the feed pages one quarter, then the cards' filings, decks and names. No rating field is read.
 */

type Db = SupabaseClient;
type Query = Record<string, string | string[] | undefined>;

/** PostgREST returns at most 1,000 rows per request; the facts go in smaller windows, all at once, to come back sooner. */
const FACTS_WINDOW = 500;

type Fact = {
  symbol: string;
  company: string | null;
  industry: string | null;
  market_cap: number | null;
  turnover: number | null;
  pe_ratio: number | null;
  logo_domain: string | null;
};
type List = { id: string; name: string; symbols: string[] };
type FactsObject = Parameters<typeof factsFromObject>[0];
export type ResultsCard = ResultCardData & { announced_at: string | null };

export type ResultsData = {
  quarter: string;
  newest: string;
  quarters: { value: string; label: string }[];
  groups: { date: string; entries: ResultsCard[] }[];
  /** Cards shown (after a card with no basis is dropped) and the feed's total, null when unknown. */
  shown: number;
  entries: number;
  total: number | null;
  scanCapped: boolean;
  search: string;
  filtered: boolean;
  scoped: boolean;
  isDefault: boolean;
  bar: {
    filters: ReturnType<typeof parseEventFilters>;
    industries: ReturnType<typeof industryOptions>;
    watchlists: { value: string; label: string; count: number }[];
    factsAvailable: boolean;
  };
  /** Companies yet to report (the Upcoming sheet); null hides its button. */
  upcoming: UpcomingEvent[] | null;
  lined: UpcomingEvent[];
  declared: number | null;
  /** The lined-up companies' logos. */
  logos: Record<string, string | null>;
  lists: List[];
  today: string;
};

async function readRun(db: Db, market: MarketCode) {
  const { data } = await db
    .from("screener_runs_visible")
    .select("run_date, price_bar_as_of, row_count")
    .eq("market", market)
    .gt("row_count", 0)
    .order("run_date", { ascending: false })
    .limit(1)
    .maybeSingle();
  return (data as { run_date: string; price_bar_as_of: string | null; row_count: number } | null) ?? null;
}

/** The run's facts, its windows in parallel; null when any window fails (a partial list would hide companies). */
async function readFacts(db: Db, market: MarketCode, run: { run_date: string; row_count: number }): Promise<Fact[] | null> {
  const offsets = Array.from({ length: Math.max(1, Math.ceil(run.row_count / FACTS_WINDOW)) }, (_, at) => at * FACTS_WINDOW);
  const pages = await Promise.all(
    offsets.map((from) =>
      db
        .from("screener_snapshot_visible")
        .select("symbol, company, industry, market_cap, median_turnover_20d_inr, pe_ratio, logo_domain")
        .eq("market", market)
        .eq("run_date", run.run_date)
        .order("symbol", { ascending: true })
        .range(from, from + FACTS_WINDOW - 1),
    ),
  );
  if (pages.some((page) => page.error)) return null;
  return pages.flatMap((page) =>
    ((page.data ?? []) as Record<string, unknown>[]).map((row) => ({
      symbol: row.symbol as string,
      company: (row.company as string | null) ?? null,
      industry: row.industry as string | null,
      market_cap: row.market_cap as number | null,
      turnover: row.median_turnover_20d_inr as number | null,
      pe_ratio: row.pe_ratio as number | null,
      logo_domain: row.logo_domain as string | null,
    })),
  );
}

/** The viewer's lists in this market with anything on them (RLS keeps them the viewer's). */
async function readLists(db: Db, market: MarketCode): Promise<List[]> {
  const { data, error } = await db
    .from("watchlists")
    .select("id, name, watchlist_items(symbol)")
    .eq("market", market)
    .order("created_at", { ascending: true });
  if (error) throw new Error(error.message);
  return ((data ?? []) as { id: string; name: string; watchlist_items: { symbol: string }[] | null }[])
    .map((row) => ({ id: row.id, name: row.name, symbols: (row.watchlist_items ?? []).map((item) => item.symbol).sort() }))
    .filter((list) => list.symbols.length);
}

async function readPresentations(db: Db, market: MarketCode, symbols: string[], since: string) {
  const out = new Map<string, { announced_at: string; url: string }[]>();
  if (market !== "NSE" || !symbols.length) return out;
  const { data } = await db
    .from("company_documents")
    .select("symbol, announced_at, url")
    .eq("market", market)
    .eq("kind", "presentation")
    .in("symbol", symbols)
    .gte("announced_at", since)
    .order("announced_at", { ascending: false })
    .limit(1000);
  for (const row of (data ?? []) as { symbol: string; announced_at: string; url: string }[]) {
    out.set(row.symbol, [...(out.get(row.symbol) ?? []), { announced_at: row.announced_at, url: row.url }]);
  }
  return out;
}

function bySymbol(filings: QuarterFiling[]) {
  const out = new Map<string, QuarterFiling[]>();
  for (const filing of filings) out.set(filing.symbol, [...(out.get(filing.symbol) ?? []), filing]);
  return out;
}

const quiet = <T,>(read: Promise<T>, fallback: T, name: string) =>
  read.catch((error: unknown) => {
    if (!(error instanceof UpcomingTableMissing)) console.error(`results ${name} failed`, error instanceof Error ? error.message : error);
    return fallback;
  });

/** The page for this URL query; throws when the feed itself cannot be read, so a kept page stays drawn. */
export async function loadResults(db: Db, market: Market, query: Query, today: string): Promise<ResultsData> {
  const code = market.code;
  const us = code === "US";
  const offered = us ? quarterEnds(today, US_QUARTERS) : quarterEnds(today);

  // One round of reads that need nothing from each other. The facts come from the run's object when it
  // is the run's own (one read beside the run's); else from the snapshot, which waits on the run.
  const runP = quiet(readRun(db, code), null, "run");
  const factsP = Promise.all([runP, readObject<FactsObject>(code, "facts")]).then(([run, object]) => {
    if (!run) return null;
    const kept = object?.run_date === run.run_date ? factsFromObject(object) : null;
    return kept ?? quiet(readFacts(db, code, run), null, "facts");
  });
  // The lined-up tile's reads are off the feed's path: the declared list is the slowest read (pages of the view).
  const upcomingP = quiet(readUpcoming(db, code, "results", today), null, "upcoming");
  // The quarter that ended most recently: its filers are the ones the upcoming dates belong to.
  const declaredP = quiet(readDeclaredSymbols(db, code, offered[0]), null, "declared");
  const [latest, run, facts, lists] = await Promise.all([
    readLatestResultQuarter(db, code, offered),
    runP,
    factsP,
    quiet(readLists(db, code), [] as List[], "watchlists"),
  ]);

  const context = { market: code, listIds: lists.map((list) => list.id), defaultScope: "all" as const, facets: [], growth: true };
  const filters = parseEventFilters(query, context);
  const symbols: string[] | null = feedSymbols(filters, lists, facts, code);
  const isDefault = isDefaultView(filters, context);
  const factOf = new Map((facts ?? []).map((fact) => [fact.symbol, fact]));

  // In the first days after a quarter ends nobody has filed: show last season, not an empty page.
  const newest = latest ?? offered[0];
  const ended = offered.filter((end) => end <= newest);
  const quarter = chosenQuarter(query.quarter, ended) ?? newest;
  const quarters = ended.map((end) => ({ value: end, label: quarterLabel(end, { fiscal: !us }) }));

  const search = searchTerm(query.q);
  const shown = shownCount(query.shown);
  // A US result's time is when it first appeared here: US lists by quarter end, with no day headings.
  const byAnnouncement = !us;
  const periods = [quarter, monthsBefore(quarter, 3), monthsBefore(quarter, 12)];
  const growthRules = filters.rules.filter(isGrowthRule);
  // A filing stored before its company's name was kept matches a search by the run's name.
  const named = search
    ? (facts ?? [])
        .filter((fact) => fact.company?.toLowerCase().includes(search.toLowerCase()))
        .map((fact) => fact.symbol)
        .slice(0, PUSH_DOWN_MAX)
    : [];

  let entries: ResultFeedEntry[];
  let total: number | null;
  let scanCapped = false;
  if (growthRules.length) {
    // Growth is worked out from the filings, so a growth filter reads the whole quarter and keeps what passes.
    const [scanned, lines] = await Promise.all([
      readResultFeed(db, code, { quarter, symbols, search, limit: GROWTH_SCAN, byPeriodEnd: !byAnnouncement }, named),
      readQuarterLines(db, code, periods, symbols && symbols.length <= PUSH_DOWN_MAX ? symbols : null),
    ]);
    scanCapped = scanned.entries.length >= GROWTH_SCAN;
    const linesOf = bySymbol(lines);
    const passing = scanned.entries.filter((entry) =>
      passesGrowth(resultCard(entry, linesOf.get(entry.symbol) ?? [], entry.period_end), growthRules),
    );
    entries = passing.slice(0, shown);
    total = passing.length;
  } else {
    ({ entries, total } = await readResultFeed(
      db,
      code,
      // A search names a company: the default size floor must not hide it.
      { quarter, symbols: search && isDefault ? null : symbols, search, limit: shown, byPeriodEnd: !byAnnouncement },
      named,
    ));
  }

  const cardSymbols = entries.map((entry) => entry.symbol);
  const earliest = entries.map((entry) => entry.announced_at).filter((at): at is string => !!at).sort()[0];
  const [filings, presentations] = await Promise.all([
    readQuarterFilings(db, code, cardSymbols, periods),
    earliest
      ? quiet(readPresentations(db, code, cardSymbols, new Date(Date.parse(earliest) - 864e5).toISOString()), new Map(), "presentations")
      : new Map<string, { announced_at: string; url: string }[]>(),
  ]);
  const filingsOf = bySymbol(filings);

  const cards = entries
    .map((entry) => {
      const fact = factOf.get(entry.symbol);
      return {
        ...resultCard(entry, filingsOf.get(entry.symbol) ?? [], entry.period_end),
        company: entry.company ?? fact?.company ?? null,
        marketCap: fact?.market_cap ?? null,
        pe: fact?.pe_ratio ?? null,
        barDate: run?.price_bar_as_of ?? null,
        logoDomain: fact?.logo_domain ?? null,
        presentationUrl: presentationFor(presentations.get(entry.symbol), entry.announced_at),
      };
    })
    .filter((card) => card.bases.length > 0);
  const groups = (byAnnouncement ? groupByAnnouncedDay(cards, market.timezone) : [{ date: "", entries: cards }]) as ResultsData["groups"];

  const scope = symbols ? new Set(symbols) : null;
  const inScope = (symbol: string) => !scope || scope.has(symbol);
  const [upcomingRows, declaredSymbols] = await Promise.all([upcomingP, declaredP]);
  const dated = upcomingRows
    ? (eventsFromRows(
        upcomingRows.map((row) => ({ ...row, company: factOf.get(row.symbol)?.company ?? null })),
        "results",
        today,
      ) as UpcomingEvent[])
    : null;
  const remaining = dated
    ? (notDeclared(dated, declaredSymbols, us ? quarterWindow(offered[0]).through : null) as UpcomingEvent[])
    : null;
  // A US sheet with nothing in it is no button at all; NSE keeps its own.
  const upcoming = us && !remaining?.length ? null : remaining;
  const lined = upcoming?.filter((row) => inScope(row.symbol)) ?? [];

  return {
    quarter,
    newest,
    quarters,
    groups,
    shown,
    entries: entries.length,
    total,
    scanCapped,
    search,
    filtered: Boolean(search) || !isDefault,
    scoped: filters.lists.length > 0,
    isDefault,
    bar: {
      filters,
      industries: industryOptions(facts),
      watchlists: lists.map((list) => ({ value: list.id, label: list.name, count: list.symbols.length })),
      factsAvailable: facts !== null,
    },
    upcoming,
    lined,
    declared: declaredSymbols ? [...declaredSymbols].filter(inScope).length : null,
    logos: Object.fromEntries(lined.map((row) => [row.symbol, factOf.get(row.symbol)?.logo_domain ?? null])),
    lists,
    today,
  };
}
