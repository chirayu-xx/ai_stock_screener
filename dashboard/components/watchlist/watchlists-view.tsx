"use client";

import { useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { BookmarkPlus, ListPlus, type LucideIcon } from "lucide-react";

import { useShellViewer } from "@/components/browser-shell";
import { useMarket } from "@/components/market-provider";
import { Pagination } from "@/components/screener/pagination";
import { ScreenerTable } from "@/components/screener/screener-table";
import { GridSkeleton } from "@/components/skeletons";
import { IndexFirst } from "@/components/watchlist/board/index-first";
import { BoardHeader } from "@/components/watchlist/board/parts";
import { useWatchlists, WatchlistsProvider } from "@/components/watchlist/use-watchlists";
import { WatchlistRowAction } from "@/components/watchlist/watchlist-row-action";
import { WatchlistSearch } from "@/components/watchlist/watchlist-search";
import { WatchlistSelector } from "@/components/watchlist/watchlist-selector";
import { WatchlistsSkeleton } from "@/components/watchlist/watchlists-skeleton";
import { parseFilters, queryRecord } from "@/lib/filters";
import { latestRun } from "@/lib/latest-run";
import { pageKey } from "@/lib/page-cache.mjs";
import { runScores } from "@/lib/run-scores";
import { PAGE_SIZE, readSnapshotPage } from "@/lib/screener-reads";
import { createClient } from "@/lib/supabase/client";
import type { SnapshotRow, Watchlist } from "@/lib/types";
import { usePageData } from "@/lib/use-page-data";
import { resolveWatchlist } from "@/lib/watchlist-reads";

function Notice({ title, body, icon: Icon }: { title: string; body: string; icon: LucideIcon }) {
  return (
    <div className="panel animate-rise py-16 text-center">
      <Icon className="mx-auto size-5 text-muted-foreground" aria-hidden />
      <p className="mt-3 text-sm font-medium">{title}</p>
      <p className="mx-auto mt-1 max-w-md text-sm text-muted-foreground">{body}</p>
    </div>
  );
}

/** The screener's own grid restricted to the list: every column, sort and live figure is the screener's. Read when it is opened. */
function WatchlistGrid({ list }: { list: Watchlist }) {
  const market = useMarket();
  const viewer = useShellViewer();
  const admin = viewer?.role === "admin";
  const search = useSearchParams().toString();
  const params = useMemo(() => new URLSearchParams(search), [search]);
  const filters = useMemo(() => parseFilters(queryRecord(params)), [params]);
  const read = usePageData<{ rows: SnapshotRow[]; total: number }>(
    viewer ? pageKey(viewer.id, market.code, `watchlist:${list.id}:${list.symbols.join(",")}?${search}`) : null,
    async () => {
      const run = await latestRun(market.code);
      if (!run) return { rows: [], total: 0 };
      return readSnapshotPage(createClient(), admin, market.code, run.run_date, filters, {
        symbols: list.symbols,
        scores: (weights) => runScores(run, market.code, weights, admin),
      });
    },
  );
  // The rows a sort leaves, drawn until the new ones land.
  const [last, setLast] = useState(read);
  if (read && read !== last) setLast(read);
  const shown = read ?? last;
  if (!shown) return <GridSkeleton />;

  const sort = filters.sort ?? "market_cap";
  return (
    <div className="space-y-3">
      <ScreenerTable
        admin={admin}
        rows={shown.rows}
        params={params}
        sort={sort}
        dir={filters.dir ?? (sort.endsWith("rank") ? "asc" : "desc")}
        hiddenColumns={filters.hiddenColumns}
        density={filters.density}
        rowAction={{ label: "Remove", render: (row) => <WatchlistRowAction watchlistId={list.id} symbol={row.symbol} /> }}
        emptyState={<Notice icon={BookmarkPlus} title="No rows for this list" body="The latest screener run has none of these stocks." />}
      />
      {shown.total > PAGE_SIZE ? <Pagination page={filters.page ?? 1} pageSize={PAGE_SIZE} total={shown.total} params={params} /> : null}
    </div>
  );
}

function Lists() {
  const { lists, failed } = useWatchlists();
  const params = useSearchParams();
  if (!lists) {
    if (!failed) return <WatchlistsSkeleton />;
    return (
      <div className="px-4 py-5 sm:px-6">
        <Notice icon={ListPlus} title="Your watchlists did not load" body="Reload the page to try again. Nothing on them has changed." />
      </div>
    );
  }

  const selected = resolveWatchlist(lists, params.get("list"));
  const selector = <WatchlistSelector lists={lists} selectedId={selected?.id ?? null} />;
  /*
   * Keyed on the list and its membership, so React remounts it whenever either
   * changes: the picker seeds its tick state from `present` once, at mount. Safe
   * because the list takes the picker's changes only as it closes.
   */
  const search = selected ? (
    <WatchlistSearch key={`${selected.id}:${selected.symbols.join(",")}`} watchlistId={selected.id} watchlistName={selected.name} present={selected.symbols} />
  ) : null;

  if (selected?.symbols.length) {
    return <IndexFirst list={selected} selector={selector} search={search} grid={<WatchlistGrid list={selected} />} />;
  }
  return (
    <div className="space-y-4 px-4 py-5 sm:px-6">
      <BoardHeader selector={selector} search={search} />
      {selected ? (
        <Notice icon={BookmarkPlus} title={`“${selected.name}” is empty`} body="Use “Add stocks…” above, or press ⌘K, and search by ticker or company name." />
      ) : (
        <Notice icon={ListPlus} title="No watchlists yet" body="Create one above, then add stocks with the search box, from a stock's own page, or by pressing ⌘K. Lists are private to your account." />
      )}
    </div>
  );
}

/** Watchlists: the chosen list (`?list=`) as an index of its own, read in the browser (the page is static). */
export function WatchlistsView() {
  return (
    <WatchlistsProvider>
      <Lists />
    </WatchlistsProvider>
  );
}
