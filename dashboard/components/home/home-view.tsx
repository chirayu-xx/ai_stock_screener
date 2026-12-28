"use client";

import { useEffect } from "react";

import { useShellViewer } from "@/components/browser-shell";
import { AnnouncementsCard } from "@/components/home/announcements-card";
import { BreadthCard } from "@/components/home/breadth-card";
import { HeatGrid } from "@/components/home/heat-grid";
import { HomeCard, HomeCardSkeleton, LoadError } from "@/components/home/home-card";
import { LastDayIposCard } from "@/components/home/last-day-ipos-card";
import { MarketTape } from "@/components/home/live-ticker";
import { MoversCard } from "@/components/home/movers-card";
import { PulseCard } from "@/components/home/pulse-card";
import { WatchedProvider } from "@/components/home/quick-watch";
import { ResultsSeasonCard } from "@/components/home/results-season-card";
import { SignalsCard } from "@/components/home/signals-card";
import { StartWatchingCard } from "@/components/home/start-watching-card";
import { useMarket } from "@/components/market-provider";
import { loadHome, loadHomeMarket, loadHomeObjects, type HomeData, type HomeMarket, type HomeObjects } from "@/lib/home-data";
import { heatSpans } from "@/lib/home-signals.mjs";
import { failedCards, homeWasRead, isScreenerQuery, marketToday, screenerRedirect } from "@/lib/home.mjs";
import { marketPath } from "@/lib/markets";
import { pageKey } from "@/lib/page-cache.mjs";
import { createClient } from "@/lib/supabase/client";
import { usePageData } from "@/lib/use-page-data";

/** The page's shape while nothing is kept: the tape, the map beside the indices, then a row of cards. */
function HomeSkeleton() {
  return (
    <div className="flex flex-col gap-4 px-4 py-5 sm:px-6" aria-busy="true">
      <HomeCardSkeleton rows={1} className="min-h-0" />
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
        <HomeCardSkeleton rows={6} />
        <HomeCardSkeleton rows={4} />
      </div>
    </div>
  );
}

/**
 * Home, as a map (docs/static_pages_plan.md): the day's movers as a tape, the viewer's stocks
 * as a heat grid beside the headline indices and breadth, then what changed in their stocks,
 * results and the movers. Cards with nothing to say render nothing. The data is read in the
 * browser (lib/home-data.ts) and kept, so a return visit draws the last Home at once and the
 * fresh one replaces it; the reads through the Worker (volumes, last-day issues) are kept
 * apart and fill in when they land, so the page never waits on them. The screener used to
 * live here; a link that still carries filters (`/ind?rating=BUY`) is sent to its new path
 * with them.
 */
export function HomeView() {
  const market = useMarket();
  const viewer = useShellViewer();
  const data = usePageData<HomeData>(viewer ? pageKey(viewer.id, market.code, "home") : null, async (part) => {
    const home = await loadHome(createClient(), market, marketToday(market));
    if (homeWasRead(home)) return home;
    // Nothing was read: a kept page stays; with none, its cards say so rather than a skeleton for good.
    part(home);
    return null;
  });
  // The movers, read beside Home's tables rather than after them.
  const movers = usePageData<HomeMarket>(viewer ? pageKey(viewer.id, market.code, "home-market") : null, async (part) => {
    const read = await loadHomeMarket(createClient(), market.code, viewer?.role === "admin");
    if (read.live || Object.keys(read.monthly).length) return read;
    part(read);
    return null;
  });
  const live = movers?.live ?? null;
  const monthly = movers?.monthly ?? {};
  // The watched symbols come from Home's own read (kept or fresh), so this pass adds no table read.
  const watched = data?.watched.join(",") ?? null;
  const objects = usePageData<HomeObjects>(viewer && watched !== null ? pageKey(viewer.id, market.code, `home-objects:${watched}`) : null, () =>
    loadHomeObjects(market.code, watched ? watched.split(",") : [], marketToday(market)),
  );
  const volumes = objects?.volumes ?? {};

  useEffect(() => {
    const query = Object.fromEntries(new URLSearchParams(window.location.search));
    if (isScreenerQuery(query)) window.location.replace(screenerRedirect(marketPath(market.slug), query));
  }, [market.slug]);

  if (!data) return <HomeSkeleton />;
  const failed = failedCards(data.failed);
  const watching = data.watched.length > 0;
  // A few tiles keep their height and today's movers take the rest of the column.
  const smallWatchlist = heatSpans(new Set(data.watched).size) != null;

  return (
    <WatchedProvider symbols={data.watched}>
      <div className="flex flex-col gap-4 px-4 py-5 sm:px-6">
        <h1 className="sr-only">Home</h1>
        <MarketTape live={live} />
        {/* Rows stretch to their tallest card; the heat tiles and the breadth chart take the slack. */}
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
          <div className="flex min-w-0 flex-col gap-4">
            {smallWatchlist ? (
              <>
                <HeatGrid data={data} volumes={volumes} />
                <MoversCard market={market} live={live} monthly={monthly} read={movers !== null} />
              </>
            ) : watching ? (
              <HeatGrid data={data} volumes={volumes} className="flex-1" />
            ) : (
              <>
                {failed.watchlist ? (
                  <HomeCard title="Watchlist">
                    <LoadError what="Your watchlist" />
                  </HomeCard>
                ) : (
                  <StartWatchingCard market={market} live={live} />
                )}
                <MoversCard market={market} live={live} monthly={monthly} read={movers !== null} />
              </>
            )}
          </div>
          <div className="flex min-w-0 flex-col gap-4">
            <PulseCard indices={data.pulse} failed={failed.indices} />
            <BreadthCard now={data.breadth} failed={failed.breadth} className="flex-1" />
          </div>
        </div>
        <LastDayIposCard market={market} rows={objects?.lastDay ?? []} />
        {watching ? (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <SignalsCard
              bell={data.bell}
              signals={data.signals ?? []}
              volumes={volumes}
              shareholding={data.shareholding}
              deals={data.deals.deals}
              upcoming={data.upcoming}
              failed={failed.signals}
            />
            <MoversCard market={market} live={live} monthly={monthly} read={movers !== null} />
          </div>
        ) : null}
        <AnnouncementsCard market={market} rows={objects?.announcements} watched={data.watched} />
        <ResultsSeasonCard market={market} season={data.season} lined={data.linedUp} failed={failed} />
      </div>
    </WatchedProvider>
  );
}
