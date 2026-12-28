import { HomeCard, LoadError } from "@/components/home/home-card";
import { MoversBody } from "@/components/home/movers-body";
import type { MonthlyMovers } from "@/lib/home-data";
import type { LiveMarket } from "@/lib/live-market";
import type { Market } from "@/lib/markets";

/**
 * Top movers by index: today's from the live quotes, the month's from the
 * run. `read` is false until the read lands, when the card waits; landed with neither, it failed.
 */
export function MoversCard({ market, live, monthly, read }: { market: Market; live: LiveMarket | null; monthly: MonthlyMovers; read: boolean }) {
  if (!live && !Object.keys(monthly).length) {
    return read ? <HomeCard title="Top movers"><LoadError what="Top movers" /></HomeCard> : null;
  }
  return (
    <HomeCard title="Top movers">
      <MoversBody market={market} initial={live} monthly={monthly} />
    </HomeCard>
  );
}
