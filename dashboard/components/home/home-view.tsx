"use client";

import { useEffect } from "react";

import { useShellViewer } from "@/components/browser-shell";
import { AnnouncementsCard } from "@/components/home/announcements-card";
import { BreadthCard } from "@/components/home/breadth-card";
import { BriefStrip } from "@/components/home/home-brief";
import { HomeCard, HomeCardSkeleton, LoadError } from "@/components/home/home-card";
import { LastDayIposCard } from "@/components/home/last-day-ipos-card";
import { MoversCard } from "@/components/home/movers-card";
import { PulseCard } from "@/components/home/pulse-card";
import { WatchedProvider } from "@/components/home/quick-watch";
import { ResultsSeasonCard } from "@/components/home/results-season-card";
import { StartWatchingCard } from "@/components/home/start-watching-card";
import { WatchCard } from "@/components/home/watch-card";
import { useMarket } from "@/components/market-provider";
import { loadHome, loadHomeMarket, loadHomeNews, loadHomeObjects, type HomeData, type HomeMarket, type HomeNews, type HomeObjects } from "@/lib/home-data";
import { failedCards, fewWatched, homeWasRead, isScreenerQuery, marketToday, screenerRedirect } from "@/lib/home.mjs";
import { marketPath } from "@/lib/markets";
import { pageKey } from "@/lib/page-cache.mjs";
import { createClient } from "@/lib/supabase/client";
import { useLiveBreadth } from "@/lib/use-live-breadth";
import { usePageData } from "@/lib/use-page-data";

const ROW = "grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]";
const MARKET_BREADTH = { scope: "market", name: "" } as const;
const COLUMN = "flex min-w-0 flex-col gap-4";

/** The page's shape while nothing is kept: the day's figures, then the watchlist beside the indices. */
function HomeSkeleton() {
  return (
    <div className="flex flex-col gap-4 px-4 py-5 sm:px-6" aria-busy="true">
      <HomeCardSkeleton rows={1} className="min-h-0" />
      <div className={ROW}>
        <HomeCardSkeleton rows={6} />
        <HomeCardSkeleton rows={4} />
      </div>
    </div>
  );
}

/**
 * Home (docs/static_pages_plan.md): the day in a strip of figures, the viewer's stocks -- those with
 * news first, the rest as tiles -- beside the headline indices and breadth, then announcements,
 * movers and results. Cards with nothing to say render nothing. The data is read in the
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
  // The news D1 holds, last: the page is whole without it.
  const news = usePageData<HomeNews>(viewer ? pageKey(viewer.id, market.code, "home-news") : null, () => loadHomeNews(createClient(), market.code, marketToday(market)));
  const live = movers?.live ?? null;
  const monthly = movers?.monthly ?? {};
  // The watched symbols come from Home's own read (kept or fresh), so this pass adds no table read.
  const watched = data?.watched.join(",") ?? null;
  const objects = usePageData<HomeObjects>(viewer && watched !== null ? pageKey(viewer.id, market.code, `home-objects:${watched}`) : null, () =>
    loadHomeObjects(market.code, watched ? watched.split(",") : [], marketToday(market)),
  );
  const volumes = objects?.volumes ?? {};
  // Read once for the strip and the Breadth card.
  const breadth = useLiveBreadth(market.code, MARKET_BREADTH);

  useEffect(() => {
    const query = Object.fromEntries(new URLSearchParams(window.location.search));
    if (isScreenerQuery(query)) window.location.replace(screenerRedirect(marketPath(market.slug), query));
  }, [market.slug]);

  if (!data) return <HomeSkeleton />;
  const failed = failedCards([...(data.failed ?? []), ...(news?.failed ?? [])]);
  const watching = data.watched.length > 0;
  // A short watchlist leaves room under it, which the movers take.
  const moversUp = fewWatched(data.watched);
  const moversCard = <MoversCard market={market} live={live} monthly={monthly} read={movers !== null} />;
  const results = <ResultsSeasonCard market={market} season={data.season} lined={data.linedUp} failed={failed} />;

  return (
    <WatchedProvider symbols={data.watched}>
      <div className="flex flex-col gap-4 px-4 py-5 sm:px-6">
        <h1 className="sr-only">Home</h1>
        <BriefStrip data={data} news={news} volumes={volumes} live={breadth} />
        <LastDayIposCard market={market} rows={objects?.lastDay ?? []} />
        <div className={ROW}>
          <div className={COLUMN}>
            {watching ? (
              <WatchCard data={data} news={news} volumes={volumes} failed={failed.signals} className={moversUp ? undefined : "flex-1"} />
            ) : failed.watchlist ? (
              <HomeCard title="Watchlist">
                <LoadError what="Your watchlist" />
              </HomeCard>
            ) : (
              <StartWatchingCard market={market} live={live} />
            )}
            {moversUp ? moversCard : null}
          </div>
          <div className={COLUMN}>
            <PulseCard indices={data.pulse} failed={failed.indices} />
            <BreadthCard now={data.breadth} live={breadth} failed={failed.breadth} className="flex-1" />
          </div>
        </div>
        {/* The announcements are NSE's; elsewhere the movers and results share the row. */}
        {market.code === "NSE" ? (
          <div className={ROW}>
            <AnnouncementsCard market={market} rows={objects?.announcements} watched={data.watched} />
            <div className={COLUMN}>
              {moversUp ? null : moversCard}
              {results}
            </div>
          </div>
        ) : moversUp ? (
          results
        ) : (
          <div className={ROW}>
            {moversCard}
            {results}
          </div>
        )}
      </div>
    </WatchedProvider>
  );
}
