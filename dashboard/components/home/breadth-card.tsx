"use client";

import { BreadthBody } from "@/components/home/breadth-body";
import { HomeCard, LoadError } from "@/components/home/home-card";
import { useMarket } from "@/components/market-provider";
import type { BreadthNow } from "@/lib/home-data";
import { marketPath } from "@/lib/markets";
import type { LiveBreadth } from "@/lib/use-live-breadth";

/** How much of the market is trending up: a headline pair from the Market page's breadth. */
export function BreadthCard({ now, live, failed, className }: { now: BreadthNow | null; live: LiveBreadth | null; failed: boolean; className?: string }) {
  const market = useMarket();
  if (!now && !failed) return null;
  return (
    <HomeCard title="Breadth" more={{ href: marketPath(market.slug, "/breadth"), label: "All breadth charts" }} className={className}>
      {now ? <BreadthBody now={now} live={live} /> : <LoadError what="Breadth" />}
    </HomeCard>
  );
}
