import { HomeCard } from "@/components/home/home-card";
import { WatchRow } from "@/components/home/watch-row";
import { WATCH_SHOWN } from "@/lib/home-data";

/** Storage reads are one object a stock, so the card shows the first dozen of a long list. */

/** Live 1D, 1W and 1M for the watched stocks, each with a month's trend line. */
export function WatchlistTodayCard({ watched, closes }: { watched: string[]; closes: Record<string, number[]> }) {
  const symbols = watched.slice(0, WATCH_SHOWN);
  if (!symbols.length) return null;

  return (
    <HomeCard title="Your watchlist today" note="live">
      <ul className="divide-y divide-border">
        {symbols.map((symbol) => (
          <WatchRow key={symbol} symbol={symbol} closes={(closes[symbol] ?? []).slice(-60)} />
        ))}
      </ul>
    </HomeCard>
  );
}
