import type { SupabaseClient } from "@supabase/supabase-js";

import { readObject } from "@/lib/browser-objects";
import { STANCE_FILTERS, callsShown, searchTerm } from "@/lib/concalls.mjs";
import { eventFilterParams, feedSymbols, industryOptions, isDefaultView, parseEventFilters } from "@/lib/event-filters.mjs";
import type { Market } from "@/lib/markets";
import { readInParts } from "@/lib/read-parts.mjs";
import { readFacts, readLists, readUpcomingObject, upcomingEvents, type Query } from "@/lib/results-data";

/**
 * Everything the Concalls page shows, read in the browser (docs/static_pages_plan.md). The calls are
 * `concall_feed`'s rows as the worker that writes that table publishes them
 * (storage/dashboard_repository.py `_put_concalls_objects`): the newest alone for the plain page, all
 * of the window once a filter or a search is on. Only the viewer's lists are read from a table.
 */

export type ConcallHighlight = {
  text: string;
  tone: "positive" | "negative";
  /** The sentence of the call the highlight was read from. */
  quote: string;
};

export type Concall = {
  symbol: string;
  company: string | null;
  /** The quarter end the call explains. */
  quarter: string;
  /** `earnings` or `investor`; absent until the table has the column, which means earnings. */
  kind?: "earnings" | "investor";
  /** The day the call was held. */
  call_date: string;
  /** `recording` until the company files its transcript, then `transcript`. */
  source: "recording" | "transcript";
  /** bullish | optimistic | neutral | cautious | bearish; null when not read. */
  management_stance?: string | null;
  /** The sentence of the call the stance was read from. */
  management_stance_quote?: string | null;
  outlook_score: number | null;
  highlights: ConcallHighlight[];
};

/** A call with its outlook in the fields a screener run publishes it by (the stock page). */
export type ConcallWithOutlook = Concall & { outlook_detail: Record<string, unknown> | null };

export const FEED_LIMIT = 150;
export const FACETS = [{ param: "stance", label: "Mgmt Sentiment", options: STANCE_FILTERS }];

type Parts = {
  calls: Concall[];
  facts: Awaited<ReturnType<typeof readFacts>>;
  upcoming: Awaited<ReturnType<typeof readUpcomingObject>>;
  lists?: Awaited<ReturnType<typeof readLists>>;
};
export type ConcallsData = ReturnType<typeof concallsOf>;

/** The page for this URL query; throws when the calls cannot be read, so a kept page stays drawn. `part` gets it before the viewer's lists. */
export async function loadConcalls(
  db: SupabaseClient,
  market: Market,
  query: Query,
  today: string,
  part: (value: ConcallsData) => void = () => undefined,
): Promise<ConcallsData> {
  const code = market.code;
  const narrowed = Boolean(searchTerm(query.q)) || eventFilterParams({ market: code, facets: FACETS }).some((param) => query[param] !== undefined);
  const reads = {
    calls: readObject<{ rows: Concall[] }>(code, narrowed ? "concalls-all" : "concalls").then((object) => {
      if (!object) throw new Error("concalls could not be read");
      return object.rows;
    }),
    facts: readFacts(code),
    // The US has result dates but no earnings-call notices.
    upcoming: code === "NSE" ? readUpcomingObject(code) : Promise.resolve(null),
    lists: readLists(db, code),
  };
  // A link to a watchlist's calls needs the list before the first draw.
  const first = ["calls", "facts", "upcoming", ...(query.list === undefined ? [] : ["lists"])];
  const page = (parts: Parts) => concallsOf(market, query, today, parts);
  return page((await readInParts(reads, first, (parts: Parts) => part(page(parts)))) as Parts);
}

function concallsOf(market: Market, query: Query, today: string, { calls, facts, upcoming, lists = [] }: Parts) {
  const context = { market: market.code, listIds: lists.map((list) => list.id), defaultScope: "all" as const, facets: FACETS, floor: false };
  const filters = parseEventFilters(query, context);
  const search = searchTerm(query.q);
  const isDefault = isDefaultView(filters, context);
  const symbols = feedSymbols(filters, lists, facts?.rows ?? null, market.code);
  const factOf = new Map((facts?.rows ?? []).map((fact) => [fact.symbol, fact]));
  const shown: Concall[] = callsShown(calls, { symbols, search, stances: filters.facets.stance }, FEED_LIMIT);
  const events = upcomingEvents(upcoming, "call", today, (symbol) => factOf.get(symbol)?.company ?? null);
  const named = new Set([...shown.map((call) => call.symbol), ...(events ?? []).map((event) => event.symbol)]);
  return {
    calls: shown,
    search,
    isDefault,
    scoped: filters.lists.length > 0,
    upcoming: events,
    lists,
    today,
    logos: Object.fromEntries([...named].map((symbol) => [symbol, factOf.get(symbol)?.logo_domain ?? null])) as Record<string, string | null>,
    bar: {
      filters,
      industries: industryOptions(facts?.rows ?? null),
      watchlists: lists.map((list) => ({ value: list.id, label: list.name, count: list.symbols.length })),
      factsAvailable: facts !== null,
    },
  };
}
