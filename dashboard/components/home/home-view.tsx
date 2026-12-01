"use client";

import { useEffect } from "react";

import { useShellViewer } from "@/components/browser-shell";
import { BreadthCard } from "@/components/home/breadth-card";
import { ComingUpCard } from "@/components/home/coming-up-card";
import { DealsCard } from "@/components/home/deals-card";
import { HomeCardSkeleton } from "@/components/home/home-card";
import { LinedUpCard } from "@/components/home/lined-up-card";
import { MoversCard } from "@/components/home/movers-card";
import { PulseCard } from "@/components/home/pulse-card";
import { WatchedProvider } from "@/components/home/quick-watch";
import { ResultsInCard } from "@/components/home/results-in-card";
import { ResultsSeasonCard } from "@/components/home/results-season-card";
import { ShareholdingCard } from "@/components/home/shareholding-card";
import { SinceCard } from "@/components/home/since-card";
import { StartWatchingCard } from "@/components/home/start-watching-card";
import { WatchlistTodayCard } from "@/components/home/watchlist-today-card";
import { useMarket } from "@/components/market-provider";
import { loadHome, type HomeData } from "@/lib/home-data";
import { HERO_CARDS, STRIP_CARDS, cardsFor, columnCards, homeWasRead, isScreenerQuery, marketToday, screenerRedirect } from "@/lib/home.mjs";
import { marketPath } from "@/lib/markets";
import { pageKey } from "@/lib/page-cache.mjs";
import { createClient } from "@/lib/supabase/client";
import { usePageData } from "@/lib/use-page-data";

/** The page's shape while nothing is kept: the market band, then a column of cards. */
function HomeSkeleton() {
  return (
    <div className="space-y-4 px-4 py-5 sm:px-6" aria-busy="true">
      <HomeCardSkeleton rows={3} className="min-h-64" />
      <div className="gap-4 lg:columns-2 xl:columns-3">
        {Array.from({ length: 3 }, (_, index) => (
          <div key={index} className="mb-4 break-inside-avoid">
            <HomeCardSkeleton />
          </div>
        ))}
      </div>
    </div>
  );
}

/**
 * Home: what changed for the viewer, then the market (docs/static_pages_plan.md). The data
 * is read in the browser in one pass (lib/home-data.ts) and kept, so a return visit draws
 * the last Home at once and the fresh one replaces it. The screener used to live here; a
 * link that still carries filters (`/ind?rating=BUY`) is sent to its new path with them.
 */
export function HomeView() {
  const market = useMarket();
  const viewer = useShellViewer();
  const data = usePageData<HomeData>(viewer ? pageKey(viewer.id, market.code, "home") : null, async () => {
    const home = await loadHome(createClient(), market, marketToday(market), viewer?.role === "admin");
    return homeWasRead(home) ? home : null;
  });

  useEffect(() => {
    const query = Object.fromEntries(new URLSearchParams(window.location.search));
    if (isScreenerQuery(query)) window.location.replace(screenerRedirect(marketPath(market.slug), query));
  }, [market.slug]);

  if (!data) return <HomeSkeleton />;
  const watching = data.watched.length > 0;
  const byId: Record<string, React.ReactNode> = {
    since: <SinceCard market={market} bell={data.bell} />,
    "results-in": <ResultsInCard market={market} entries={data.recent.entries} filings={data.recent.filings} />,
    shareholding: <ShareholdingCard rows={data.shareholding} />,
    deals: <DealsCard market={market} deals={data.deals.deals} newest={data.deals.newest} />,
    "coming-up": <ComingUpCard market={market} upcoming={data.upcoming} />,
    "watchlist-today": <WatchlistTodayCard watched={data.watched} closes={data.closes} />,
    pulse: <PulseCard indices={data.pulse} live={data.live} />,
    movers: <MoversCard market={market} live={data.live} monthly={data.monthly} />,
    breadth: <BreadthCard now={data.breadth} />,
    "results-season": <ResultsSeasonCard market={market} season={data.season} />,
    "lined-up": <LinedUpCard market={market} lined={data.linedUp} />,
  };
  const cards = cardsFor(market.code, watching);

  // The market band and the dated strip are full width; everything else flows in columns,
  // so a card is as tall as what it holds. Cards with nothing to say render nothing.
  return (
    <WatchedProvider symbols={data.watched}>
      <div className="space-y-4 px-4 py-5 sm:px-6">
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_18rem]">
          {cards.filter((id) => HERO_CARDS.includes(id)).map((id) => <div key={id} className="contents">{byId[id]}</div>)}
        </div>
        {cards.filter((id) => STRIP_CARDS.includes(id)).map((id) => <div key={id} className="contents">{byId[id]}</div>)}
        {watching ? null : <StartWatchingCard market={market} live={data.live} />}
        <div className="gap-4 lg:columns-2 xl:columns-3">
          {columnCards(cards).map((id) => (
            <div key={id} className="mb-4 break-inside-avoid empty:hidden">
              {byId[id]}
            </div>
          ))}
        </div>
      </div>
    </WatchedProvider>
  );
}
