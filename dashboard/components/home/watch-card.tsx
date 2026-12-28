"use client";

import { CARD_GROUP, HomeCard, LoadError } from "@/components/home/home-card";
import { SignalsList } from "@/components/home/signals-list";
import { useHomeSignals } from "@/components/home/use-home-signals";
import { WatchChips, WatchCount } from "@/components/home/watch-chips";
import { useMarket } from "@/components/market-provider";
import { formatDayMonth } from "@/lib/format";
import type { HomeData, HomeNews } from "@/lib/home-data";
import { signalsHeading, tilesLabel } from "@/lib/home.mjs";
import { marketPath } from "@/lib/markets";
import { cn } from "@/lib/utils";

/** Stocks with news listed above the tiles in the merged card. */
const NEWS_SHOWN = 6;

/**
 * The watched stocks: those with something new listed first, the rest as tiles, so a stock is in
 * the card once.
 */
export function WatchCard({ data, news, volumes, failed, className }: {
  data: HomeData;
  /** Null until it lands: the card draws without it. */
  news: HomeNews | null;
  volumes: Record<string, number[]>;
  /** One of the reads behind the signals failed, so the news may be short. */
  failed: boolean;
  className?: string;
}) {
  const market = useMarket();
  const { rows, label } = useHomeSignals(data, news, volumes);
  const told = rows.slice(0, NEWS_SHOWN);
  const names = new Set(told.map((row) => row.symbol));
  const rest = data.watched.filter((symbol) => !names.has(symbol));
  return (
    <HomeCard
      title="Watchlist"
      note={<WatchCount symbols={data.watched} />}
      more={{ href: marketPath(market.slug, "/watchlists"), label: "All watchlists" }}
      className={className}
    >
      {told.length ? (
        <h3 className={cn(CARD_GROUP, "tabular")}>
          {signalsHeading({ shown: told.length, total: rows.length, asOf: data.runDate ? formatDayMonth(data.runDate) : null })}
        </h3>
      ) : null}
      {told.length ? <SignalsList rows={told} label={label} /> : null}
      {failed ? <LoadError what="Some updates" className={told.length ? "mt-3" : "mb-3"} /> : null}
      {rest.length ? (
        <>
          {told.length ? <h3 className={cn(CARD_GROUP, "pb-2 pt-4")}>{tilesLabel(rest.length)}</h3> : null}
          <WatchChips symbols={rest} />
        </>
      ) : null}
    </HomeCard>
  );
}
