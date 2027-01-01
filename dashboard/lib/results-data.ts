import type { SupabaseClient } from "@supabase/supabase-js";

import type { BasisTable, ResultCardData } from "@/components/results/result-card";
import { readObject } from "@/lib/browser-objects";
import { searchTerm } from "@/lib/concalls.mjs";
import { feedSymbols, industryOptions, isDefaultView, isGrowthRule, parseEventFilters } from "@/lib/event-filters.mjs";
import { monthsBefore } from "@/lib/financials.mjs";
import type { Market, MarketCode } from "@/lib/markets";
import { presentationFor } from "@/lib/presentations.mjs";
import { readInParts } from "@/lib/read-parts.mjs";
import { US_QUARTERS, factsFromObject, inScope, rowsFromObject, shownCount, storedFilings } from "@/lib/results-page.mjs";
import { chosenQuarter, groupByAnnouncedDay, passesGrowth, quarterEnds, quarterLabel, quarterWindow, resultCard } from "@/lib/results.mjs";
import { eventsFromRows, notDeclared } from "@/lib/upcoming.mjs";
import type { UpcomingEvent, UpcomingKind, UpcomingRow } from "@/lib/upcoming-reads";
import type { Watchlist } from "@/lib/types";
import { sharedWatchlists } from "@/lib/watchlist-reads";

/**
 * Everything the Results page shows, read in the browser (docs/static_pages_plan.md) from objects the
 * filings job publishes (workers/result_objects.py): the quarter's feed, its figures and those it is
 * compared with, the run's company facts, and the dates ahead. The whole quarter is here, so a filter,
 * a search or "Show more" asks for nothing new. Only the viewer's lists and the shown cards' decks
 * are read from a table, and the page draws before either. No rating field is read.
 */

type Db = SupabaseClient;
export type Query = Record<string, string | string[] | undefined>;

export type Fact = NonNullable<ReturnType<typeof factsFromObject>>[number];
export type Facts = { rows: Fact[]; barDate: string | null };
type List = { id: string; name: string; symbols: string[] };
type FeedRow = { symbol: string; period_end: string; announced_at: string | null; company: string | null };
type Deck = { announced_at: string; url: string };
export type ResultsCard = ResultCardData & { announced_at: string | null };

export type ResultsData = {
  quarter: string;
  newest: string;
  quarters: { value: string; label: string }[];
  groups: { date: string; entries: ResultsCard[] }[];
  /** Cards asked for, those found, and how many the filters match in all. */
  shown: number;
  entries: number;
  total: number;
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
  declared: number;
  /** The lined-up companies' logos. */
  logos: Record<string, string | null>;
  lists: List[];
  today: string;
};

/** The latest run's company facts, or null when they cannot be read. */
export async function readFacts(market: MarketCode): Promise<Facts | null> {
  const object = await readObject<Parameters<typeof factsFromObject>[0] & { price_bar_as_of?: string | null }>(market, "facts");
  const rows = factsFromObject(object);
  return rows && { rows, barDate: object?.price_bar_as_of ?? null };
}

/** The viewer's lists with anything on them (RLS keeps them the viewer's). */
export async function readLists(db: Db, market: MarketCode): Promise<List[]> {
  const lists = await sharedWatchlists(db, market).catch((): Watchlist[] => []);
  return lists.filter((list) => list.symbols.length).map(({ id, name, symbols }) => ({ id, name, symbols }));
}

/** The stocks with a coming event of `kind`, named by the run; null when they cannot be read. */
export async function readUpcomingObject(market: MarketCode): Promise<UpcomingRow[] | null> {
  return (await readObject<{ rows: UpcomingRow[] }>(market, "upcoming"))?.rows ?? null;
}

export function upcomingEvents(rows: UpcomingRow[] | null, kind: UpcomingKind, today: string, companyOf: (symbol: string) => string | null) {
  return rows ? (eventsFromRows(rows.map((row) => ({ ...row, company: companyOf(row.symbol) })), kind, today) as UpcomingEvent[]) : null;
}

/** A quarter's rows of `results` or `results-lines`; throws when it cannot be read, so a kept page stays drawn. */
export async function readQuarter(market: MarketCode, name: "results" | "results-lines", end: string) {
  const rows = rowsFromObject(await readObject<Parameters<typeof rowsFromObject>[0]>(market, name, end));
  if (!rows) throw new Error(`${name} ${end} could not be read`);
  return rows;
}

/** One quarter's feed and the filings its cards compare: its own, the quarter before's and the year-ago one's. */
async function readSeason(market: MarketCode, end: string) {
  const [feed, ...lines] = await Promise.all([
    readQuarter(market, "results", end),
    ...[end, monthsBefore(end, 3), monthsBefore(end, 12)].map((period) => readQuarter(market, "results-lines", period)),
  ]);
  return { quarter: end, feed: feed as FeedRow[], filings: storedFilings(lines.flat(), feed) };
}

type Season = Awaited<ReturnType<typeof readSeason>>;

/** The quarter asked for, else the newest anyone has filed for: in the first days after one ends that is the last season. */
async function readSeasons(market: MarketCode, offered: string[], asked: string | null) {
  const current = readSeason(market, offered[0]);
  if (asked && asked !== offered[0]) {
    const [first, season] = await Promise.all([current, readSeason(market, asked)]);
    return { season, first, newest: first.feed.length ? offered[0] : offered[1] };
  }
  const first = await current;
  if (first.feed.length) return { season: first, first, newest: offered[0] };
  return { season: await readSeason(market, offered[1]), first, newest: offered[1] };
}

async function readDecks(db: Db, market: MarketCode, entries: FeedRow[]) {
  const out = new Map<string, Deck[]>();
  const earliest = entries.map((entry) => entry.announced_at).filter((at): at is string => !!at).sort()[0];
  if (market !== "NSE" || !earliest) return out;
  const { data, error } = await db
    .from("company_documents")
    .select("symbol, announced_at, url")
    .eq("market", market)
    .eq("kind", "presentation")
    .in("symbol", entries.map((entry) => entry.symbol))
    .gte("announced_at", new Date(Date.parse(earliest) - 864e5).toISOString())
    .order("announced_at", { ascending: false })
    .limit(1000);
  if (error) console.error("results presentations failed", error.message); // the cards stand without their decks
  for (const { symbol, ...deck } of (data ?? []) as (Deck & { symbol: string })[]) {
    out.set(symbol, [...(out.get(symbol) ?? []), deck]);
  }
  return out;
}

type Scope = { season: Season; facts: Facts | null; lists?: List[] };

/** What the URL's filters and search leave of the quarter, newest first, a page of it. */
function chosenResults(market: MarketCode, query: Query, { season, facts, lists = [] }: Scope) {
  const context = { market, listIds: lists.map((list) => list.id), defaultScope: "all" as const, facets: [], growth: true };
  const filters = parseEventFilters(query, context);
  const isDefault = isDefaultView(filters, context);
  const symbols: string[] | null = feedSymbols(filters, lists, facts?.rows ?? null, market);
  const search = searchTerm(query.q);
  const names = new Map((facts?.rows ?? []).map((fact) => [fact.symbol, fact.company]));
  // A search names a company: the default size floor must not hide it.
  let matching = inScope(season.feed, { symbols: search && isDefault ? null : symbols, search, nameOf: (symbol) => names.get(symbol) });

  const filingsOf = new Map<string, Season["filings"]>();
  for (const filing of season.filings) {
    const held = filingsOf.get(filing.symbol);
    if (held) held.push(filing);
    else filingsOf.set(filing.symbol, [filing]);
  }
  const cardOf = (entry: FeedRow) =>
    resultCard(entry, filingsOf.get(entry.symbol) ?? [], entry.period_end) as FeedRow & { bases: BasisTable[] };
  const rules = filters.rules.filter(isGrowthRule);
  if (rules.length) matching = matching.filter((entry) => passesGrowth(cardOf(entry), rules));
  const shown = shownCount(query.shown);
  return { filters, isDefault, symbols, search, shown, total: matching.length, entries: matching.slice(0, shown), cardOf };
}

/**
 * The page for this URL query; throws when the quarter cannot be read, so a kept page stays drawn.
 * `part` gets the page before the viewer's lists and the decks are in.
 */
export async function loadResults(
  db: Db,
  market: Market,
  query: Query,
  today: string,
  part: (value: ResultsData) => void = () => undefined,
): Promise<ResultsData> {
  const code = market.code;
  const us = code === "US";
  const offered = us ? quarterEnds(today, US_QUARTERS) : quarterEnds(today);
  const seasons = readSeasons(code, offered, chosenQuarter(query.quarter, offered));
  const facts = readFacts(code);
  const lists = readLists(db, code);
  // A link to a watchlist's results needs the list before the first draw.
  const listed = query.list !== undefined;
  const decks = Promise.all([seasons, facts, listed ? lists : undefined]).then(([{ season }, known, own]) =>
    readDecks(db, code, chosenResults(code, query, { season, facts: known, lists: own }).entries),
  );
  type Parts = {
    seasons: Awaited<typeof seasons>;
    facts: Facts | null;
    upcoming: UpcomingRow[] | null;
    lists?: List[];
    decks?: Map<string, Deck[]>;
  };

  const page = ({ seasons: { season, first, newest }, facts, upcoming: dates, lists = [], decks }: Parts): ResultsData => {
    const { filters, isDefault, symbols, search, shown, total, entries, cardOf } = chosenResults(code, query, { season, facts, lists });
    const factOf = new Map((facts?.rows ?? []).map((fact) => [fact.symbol, fact]));
    const cards = entries
      .map((entry) => {
        const fact = factOf.get(entry.symbol);
        return {
          ...cardOf(entry),
          company: entry.company ?? fact?.company ?? null,
          marketCap: fact?.market_cap ?? null,
          pe: fact?.pe_ratio ?? null,
          barDate: facts?.barDate ?? null,
          logoDomain: fact?.logo_domain ?? null,
          presentationUrl: presentationFor(decks?.get(entry.symbol) ?? [], entry.announced_at),
        };
      })
      .filter((card) => card.bases.length > 0);

    const declared = new Set(first.feed.map((row) => row.symbol));
    const scope = symbols ? new Set(symbols) : null;
    const scoped = (symbol: string) => !scope || scope.has(symbol);
    const dated = upcomingEvents(dates, "results", today, (symbol) => factOf.get(symbol)?.company ?? null);
    const remaining = dated && (notDeclared(dated, declared, us ? quarterWindow(offered[0]).through : null) as UpcomingEvent[]);
    // A US sheet with nothing in it is no button at all; NSE keeps its own.
    const upcoming = us && !remaining?.length ? null : remaining;
    const lined = upcoming?.filter((row) => scoped(row.symbol)) ?? [];

    return {
      quarter: season.quarter,
      newest,
      quarters: offered.filter((end) => end <= newest).map((end) => ({ value: end, label: quarterLabel(end, { fiscal: !us }) })),
      // A US result's time is when it first appeared here: US lists by quarter end, with no day headings.
      groups: us ? [{ date: "", entries: cards }] : (groupByAnnouncedDay(cards, market.timezone) as ResultsData["groups"]),
      shown,
      entries: entries.length,
      total,
      search,
      filtered: Boolean(search) || !isDefault,
      scoped: filters.lists.length > 0,
      isDefault,
      bar: {
        filters,
        industries: industryOptions(facts?.rows ?? null),
        watchlists: lists.map((list) => ({ value: list.id, label: list.name, count: list.symbols.length })),
        factsAvailable: facts !== null,
      },
      upcoming,
      lined,
      declared: [...declared].filter(scoped).length,
      logos: Object.fromEntries(lined.map((row) => [row.symbol, factOf.get(row.symbol)?.logo_domain ?? null])),
      lists,
      today,
    };
  };

  const reads = { seasons, facts, upcoming: readUpcomingObject(code), lists, decks };
  const first = ["seasons", "facts", "upcoming", ...(listed ? ["lists"] : [])];
  return page((await readInParts(reads, first, (parts: Parts) => part(page(parts)))) as Parts);
}
