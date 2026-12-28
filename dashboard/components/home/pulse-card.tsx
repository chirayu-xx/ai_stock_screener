"use client";

import { HomeCard, LoadError } from "@/components/home/home-card";
import { IndexRows } from "@/components/home/index-rows";
import { useMarket, useMarketDay } from "@/components/market-provider";
import type { PulseIndex } from "@/lib/home-data";
import { inSession } from "@/lib/live-quotes.mjs";
import { marketPath } from "@/lib/markets";
import { useNow } from "@/lib/use-live-quotes";
import { cn } from "@/lib/utils";

/** Whether the market is open now. */
function MarketStatus() {
  const open = inSession(useNow(), useMarket(), useMarketDay());
  return (
    <span suppressHydrationWarning className="flex items-center gap-1.5">
      <span className={cn("size-2 rounded-full", open ? "bg-positive" : "border border-muted-foreground")} aria-hidden />
      {open ? "Market open" : "Market closed"}
    </span>
  );
}

/** The headline indices, each with the Indices page's chart. */
export function PulseCard({ indices, failed }: { indices: PulseIndex[]; failed: boolean }) {
  const market = useMarket();
  if (!indices.length && !failed) return null;
  return (
    <HomeCard title="Indices" note={<MarketStatus />} more={{ href: marketPath(market.slug, "/indices"), label: "All indices" }}>
      {failed ? <LoadError what="Indices" /> : <IndexRows indices={indices} />}
    </HomeCard>
  );
}
