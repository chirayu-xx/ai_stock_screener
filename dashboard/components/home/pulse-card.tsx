"use client";

import { HomeCard, LoadError } from "@/components/home/home-card";
import { MarketStatus, PulseTiles } from "@/components/home/pulse-table";
import { useMarket } from "@/components/market-provider";
import type { PulseIndex } from "@/lib/home-data";
import { marketPath } from "@/lib/markets";

/** The headline indices: level, today's line and 1D, 1W and 1M change. The movers tape is its own strip (MarketTape). */
export function PulseCard({ indices, failed }: { indices: PulseIndex[]; failed: boolean }) {
  const market = useMarket();
  if (!indices.length && !failed) return null;
  return (
    <HomeCard title="Indices" note={<MarketStatus />} more={{ href: marketPath(market.slug, "/indices"), label: "All indices" }}>
      {failed ? <LoadError what="Indices" /> : <PulseTiles indices={indices} />}
    </HomeCard>
  );
}
