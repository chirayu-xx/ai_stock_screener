import { HomeCard } from "@/components/home/home-card";
import { MoversBody } from "@/components/home/movers-body";
import type { MonthlyMovers } from "@/lib/home-data";
import type { LiveMarket } from "@/lib/live-market";
import type { Market } from "@/lib/markets";

/**
 * Top movers by index: today's from the live quotes, the month's from the
 * run. Nothing for a market with no live indices and no stored month.
 */
export function MoversCard({ market, live, monthly }: { market: Market; live: LiveMarket | null; monthly: MonthlyMovers }) {
  if (!live && !Object.keys(monthly).length) return null;
  return (
    <HomeCard title="Top movers">
      <MoversBody market={market} initial={live} monthly={monthly} />
    </HomeCard>
  );
}
