import type { SupabaseClient } from "@supabase/supabase-js";

import { readObject } from "@/lib/browser-objects";
import { feedSymbols, industryOptions, intersectSymbols, parseEventFilters } from "@/lib/event-filters.mjs";
import { monthsBefore } from "@/lib/financials.mjs";
import { memberIndices } from "@/lib/indices.mjs";
import type { Market } from "@/lib/markets";
import { readInParts } from "@/lib/read-parts.mjs";
import { readFacts, readLists, readQuarter, type Query } from "@/lib/results-data";
import { storedFilings } from "@/lib/results-page.mjs";
import { chosenSpan, quarterEnds, quarterMedians } from "@/lib/results.mjs";

type Members = Parameters<typeof memberIndices>[0];
type Directory = { indices: Parameters<typeof memberIndices>[1] };
type Lists = Awaited<ReturnType<typeof readLists>>;

export type AnalysisData = Awaited<ReturnType<typeof loadAnalysis>>;

/**
 * The Results analysis tab, read in the browser from the objects the Results page reads: the figures
 * of the quarters shown and their year-ago ones (lib/results-data.ts). Throws when a quarter cannot be
 * read: a median over the rest would be another number. `part` gets the page before the viewer's lists.
 */
export async function loadAnalysis(
  db: SupabaseClient,
  market: Market,
  query: Query,
  today: string,
  part: (value: ReturnType<typeof analysisOf>) => void = () => undefined,
) {
  const code = market.code;
  const quarters = quarterEnds(today, chosenSpan(query.n));
  const periods = [...new Set(quarters.flatMap((end) => [end, monthsBefore(end, 12)]))];
  const slug = Array.isArray(query.index) ? query.index[0] : query.index;
  const reads = {
    lines: Promise.all(periods.map((end) => readQuarter(code, "results-lines", end))).then((rows) => storedFilings(rows.flat())),
    facts: readFacts(code),
    indices: Promise.all([
      readObject<{ rows: Members }>(code, "index-members"),
      code === "NSE" ? readObject<Directory>(code, "index-bar-directory") : null,
    ]).then(([members, nse]) => memberIndices(members?.rows ?? [], nse?.indices)),
    // Only an NSE index the market does not track needs it.
    memberships: slug && code === "NSE" ? readObject<Record<string, string[]>>(code, "index-symbols") : Promise.resolve(null),
    lists: readLists(db, code),
  };
  // A link to a watchlist's quarters needs the list before the first draw.
  const first = ["lines", "facts", "indices", "memberships", ...(query.list === undefined ? [] : ["lists"])];
  const page = (parts: Parts) => analysisOf(market, query, slug, quarters, parts);
  type Parts = Parameters<typeof analysisOf>[4];
  return page((await readInParts(reads, first, (parts: Parts) => part(page(parts)))) as Parts);
}

function analysisOf(
  market: Market,
  query: Query,
  slug: string | undefined,
  quarters: string[],
  { lines, facts, indices, memberships, lists = [] }: {
    lines: ReturnType<typeof storedFilings>;
    facts: Awaited<ReturnType<typeof readFacts>>;
    indices: ReturnType<typeof memberIndices>;
    memberships: Record<string, string[]> | null;
    lists?: Lists;
  },
) {
  const filters = parseEventFilters(query, { market: market.code, listIds: lists.map((list) => list.id), defaultScope: "all", facets: [] });
  const symbols = feedSymbols(filters, lists, facts?.rows ?? null, market.code);
  const index = indices.find((item) => item.slug === slug);
  const members =
    index && (index.symbols ?? Object.keys(memberships ?? {}).filter((symbol) => memberships![symbol].includes(index.slug)));
  const scope = intersectSymbols(symbols ? new Set(symbols) : null, members ?? null);
  return {
    span: quarters.length,
    rows: quarterMedians(lines, quarters, scope, market.code === "US"),
    index: index?.slug ?? "",
    indices: indices.map((item) => ({ value: item.slug, label: item.name })),
    bar: {
      filters,
      industries: industryOptions(facts?.rows ?? null),
      watchlists: lists.map((list) => ({ value: list.id, label: list.name, count: list.symbols.length })),
      factsAvailable: facts !== null,
    },
  };
}
