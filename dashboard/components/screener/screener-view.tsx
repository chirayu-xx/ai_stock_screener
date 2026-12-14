"use client";

import { useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { CircleHelp } from "lucide-react";

import { useShellViewer } from "@/components/browser-shell";
import { FreshnessBanner } from "@/components/freshness-banner";
import { useMarket } from "@/components/market-provider";
import { MarketDayNotice } from "@/components/market-day-notice";
import { PendingMarker } from "@/components/nav-pending";
import { ActiveFilters } from "@/components/screener/active-filters";
import { BlendButton } from "@/components/screener/blend-button";
import { ScreenerTour } from "@/components/screener/screener-tour";
import { TOUR_KEY, tourDue, tourSeen } from "@/lib/screener-tour.mjs";
import { ExportLink } from "@/components/screener/export-link";
import { FilterBar } from "@/components/screener/filter-bar";
import { NotRatedRows, UnratedRows } from "@/components/screener/not-rated-rows";
import { Pagination } from "@/components/screener/pagination";
import { SavedViews } from "@/components/screener/saved-views";
import { ScoreBuilder } from "@/components/screener/score-builder";
import { ScreenerTable } from "@/components/screener/screener-table";
import { StockSearch } from "@/components/screener/stock-search";
import { ViewOptions } from "@/components/screener/view-options";
import { TableSkeleton } from "@/components/skeletons";
import { SummaryTiles } from "@/components/summary-tiles";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { readRecentAnnouncements } from "@/lib/announcement-reads";
import { announcedSymbols } from "@/lib/announcements.mjs";
import { parseFilters } from "@/lib/filters";
import type { MarketCode } from "@/lib/markets";
import { formatWeights } from "@/lib/custom-score.mjs";
import { investmentRankExplanation } from "@/lib/model-display.mjs";
import { pageKey } from "@/lib/page-cache.mjs";
import { screenerIntro } from "@/lib/screener-intro.mjs";
import {
  PAGE_SIZE,
  loadScreenerChrome,
  loadScreenerGrid,
  readLatestRun,
  readRunScores,
  type ScreenerChrome,
  type ScreenerGrid,
} from "@/lib/screener-reads";
import { createClient } from "@/lib/supabase/client";
import type { ScreenerRun } from "@/lib/types";
import { usePageData } from "@/lib/use-page-data";

// The run both reads are keyed on, read once for both and again after RUN_MEMO_MS (as getLatestRun).
const RUN_MEMO_MS = 120_000;
const runReads = new Map<MarketCode, { at: number; run: Promise<ScreenerRun | null> }>();

function latestRun(market: MarketCode): Promise<ScreenerRun | null> {
  const kept = runReads.get(market);
  if (kept && Date.now() - kept.at < RUN_MEMO_MS) return kept.run;
  const run = readLatestRun(createClient(), market);
  runReads.set(market, { at: Date.now(), run });
  return run;
}

// A custom score is worked out over the whole run (~5,000 rows read in chunks), so a page or sort
// change under the same weights reuses it; the server kept it an hour (runScores in lib/queries.ts).
const scoreReads = new Map<string, Promise<Map<string, number | null> | null>>();

function runScores(run: ScreenerRun, market: MarketCode, weights: Record<string, number>) {
  const key = `${market}:${run.run_date}:${formatWeights(weights)}`;
  let read = scoreReads.get(key);
  if (!read) {
    read = readRunScores(createClient(), "screener_snapshot_visible", market, run.run_date, weights, run.row_count).then(
      (scores) => new Map(Object.entries(scores)),
      (error) => {
        console.error("readRunScores failed", error instanceof Error ? error.message : error);
        scoreReads.delete(key); // a failed read is asked again on the next change
        return null;
      },
    );
    scoreReads.set(key, read);
  }
  return read;
}

function GridSkeleton() {
  return (
    <div className="space-y-4" aria-busy="true">
      <span className="sr-only">Loading results…</span>
      <TableSkeleton rows={12} />
      <div className="flex items-center justify-between">
        <Skeleton className="h-4 w-40" />
        <Skeleton className="h-9 w-56 rounded-full" />
      </div>
    </div>
  );
}

function EmptyState() {
  return (
    <div className="panel animate-rise py-20 text-center">
      <p className="text-sm font-medium">No screener run has been published</p>
      <p className="mx-auto mt-2 max-w-md text-sm text-muted-foreground">
        Run{" "}
        <code className="font-mono text-xs">
          python -m workers.dashboard_publisher --csv &lt;export.csv&gt;
        </code>{" "}
        to load a run, or wait for the next scheduled screener at 16:30 IST.
      </p>
    </div>
  );
}

/**
 * The screener, read in the browser (docs/static_pages_plan.md): the chrome that depends only
 * on the run (sectors, industries, the model) and the grid under the URL's filters, each kept
 * so a return visit draws at once. A sort, filter or page change is a client navigation to the
 * same static page; the grid it leaves stays on screen, dimmed, until the new rows land.
 */
export function ScreenerView() {
  const market = useMarket();
  const viewer = useShellViewer();
  const admin = viewer?.role === "admin";
  const searchParams = useSearchParams();
  const search = searchParams.toString();
  const query = useMemo(() => {
    const raw: Record<string, string | string[]> = {};
    for (const key of new Set(searchParams.keys())) {
      const values = searchParams.getAll(key);
      raw[key] = values.length > 1 ? values : values[0];
    }
    return raw;
  }, [searchParams]);
  const filters = useMemo(() => parseFilters(query), [query]);

  const chrome = usePageData<ScreenerChrome>(viewer ? pageKey(viewer.id, market.code, "screener") : null, async () =>
    loadScreenerChrome(createClient(), market.code, admin, await latestRun(market.code)),
  );
  // shortcut: one kept grid per filter set, never pruned (~60 KB each); prune in lib/page-cache.mjs if a device's store grows.
  const grid = usePageData<ScreenerGrid>(viewer ? pageKey(viewer.id, market.code, `screener?${search}`) : null, async () => {
    const run = await latestRun(market.code);
    const announced = filters.announcement?.length
      ? announcedSymbols(await readRecentAnnouncements(market.code), filters.announcement, filters.announcementDays)
      : null;
    return loadScreenerGrid(
      createClient(),
      market.code,
      admin,
      run,
      filters,
      run ? (weights) => runScores(run, market.code, weights) : undefined,
      announced,
    );
  });
  // The grid a filter change leaves, drawn until the new one lands.
  const [lastGrid, setLastGrid] = useState<ScreenerGrid | null>(null);
  if (grid && grid !== lastGrid) setLastGrid(grid);
  const shown = grid ?? lastGrid;

  // The first-visit tour opens by itself once the toolbar and grid are drawn (never on the server: no viewer
  // there), until it is skipped or finished; `touring` is null until the viewer skips, finishes or replays it.
  const [touring, setTouring] = useState<boolean | null>(null);
  const ready = !!(chrome?.run && shown && viewer);
  const tourOpen = touring ?? (ready && tourDue(localStorage.getItem(TOUR_KEY)));
  const endTour = () => {
    localStorage.setItem(TOUR_KEY, tourSeen());
    setTouring(false);
  };

  if (chrome && !chrome.run) {
    return (
      <div className="px-4 py-6 sm:px-6">
        <EmptyState />
      </div>
    );
  }
  const run = chrome?.run ?? null;
  const factorModel = chrome?.factorModel ?? false;
  const sort = filters.sort ?? "market_cap";

  return (
    // data-screener scopes the pending dim in globals.css to this view.
    <div data-screener className="space-y-4 px-4 py-5 sm:px-6">
      <PendingMarker pending={!grid && !!lastGrid} />
      <MarketDayNotice />
      <FreshnessBanner run={run} />

      {/* The run's rating mix: admin-only, like the ratings (lib/ratings.mjs). */}
      {admin && run ? <SummaryTiles run={run} market={market} bseOnly={chrome?.bseOnly ?? 0} ranked={chrome?.ranked ?? 0} /> : null}

      <p className="max-w-prose text-xs leading-relaxed text-muted-foreground">{screenerIntro(market.code)}</p>

      {/*
        One chrome block at gap-2, not three siblings at the page's gap-4.
        Every row of chrome here is a row the grid does not get: the grid is
        bounded to the viewport so its header can stay pinned, which makes
        vertical space above it a direct trade against rows on screen.
      */}
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          {/* Its own row on a phone: beside the labelled score button it was squeezed to an icon. */}
          <div className="min-w-0 basis-full sm:flex-1 sm:basis-auto">
            <FilterBar
              sectors={chrome?.sectors ?? []}
              industries={chrome?.industries ?? []}
              factorModel={factorModel}
              exchanges={(chrome?.bseOnly ?? 0) > 0}
              sizeSuffix={market.code === "US" ? "M" : "Cr"}
            />
          </div>
          {factorModel ? <BlendButton /> : null}
          <SavedViews factorModel={factorModel} />
          <ScoreBuilder factorModel={factorModel} />
          <ViewOptions factorModel={factorModel} />
          <StockSearch />
          <ExportLink />
          <Button variant="outline" size="icon" onClick={() => setTouring(true)} aria-label="Screener tour" title="Screener tour">
            <CircleHelp className="size-3.5" aria-hidden />
          </Button>
        </div>

        <ActiveFilters />
      </div>

      {shown && viewer ? (
        <div className="space-y-4">
          <ScreenerTable
            rows={shown.rows}
            admin={admin}
            params={new URLSearchParams(search)}
            sort={sort}
            dir={filters.dir ?? (sort.endsWith("rank") ? "asc" : "desc")}
            // The same set already narrowed the projection, so the grid
            // renders exactly the columns it received data for.
            hiddenColumns={filters.hiddenColumns}
            density={filters.density}
          />
          <Pagination page={filters.page ?? 1} pageSize={PAGE_SIZE} total={shown.total} params={new URLSearchParams(search)} />
          <UnratedRows rows={shown.unrated.rows} total={shown.unrated.total} market={market} />
          <NotRatedRows rows={shown.notRated} market={market} />
        </div>
      ) : (
        <GridSkeleton />
      )}

      {/*
        Collapsed by default: reference prose, read once. `<details>` keeps it
        one click away and costs a single line under a viewport-bounded grid.
      */}
      <details className="group/ranks pt-1 text-xs text-muted-foreground">
        <summary className="w-fit cursor-pointer rounded font-medium marker:content-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
          {admin ? "Reading the ranks" : "Reading the numbers"}
          <span className="ml-1 font-normal opacity-70 group-open/ranks:hidden">
            {admin ? "— how Investment, Score, Recommendation and Actionable Rank differ" : "— what the measures compare"}
          </span>
        </summary>
        <p className="mt-1.5 leading-relaxed">
          {admin ? (
            <>
              {investmentRankExplanation(factorModel, run?.recommendation_policy_version ?? null)} Score Rank uses uncapped
              evidence, Recommendation Rank groups by published rating, and Actionable Rank is an execution-only view
              that never changes a score or rating.{" "}
            </>
          ) : (
            "Each measure compares a stock with every other stock in this market on the last run: 72 means ahead of 72% of them. Your score is your own mix of those measures. "
          )}
          Price, indicators, turnover, and aligned valuation ratios all use the same completed daily bar.
        </p>
      </details>
      {tourOpen && ready ? <ScreenerTour factorModel={factorModel} onDone={endTour} /> : null}
    </div>
  );
}
