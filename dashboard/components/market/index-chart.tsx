"use client";

import { useMemo } from "react";

import { useMarketDay } from "@/components/market-provider";
import { BreadthChart, type ChartPoint } from "@/components/market/breadth-chart";
import { quoteFreshness } from "@/lib/live-quotes.mjs";
import type { Market } from "@/lib/markets";
import type { LiveQuote } from "@/lib/use-live-quotes";

/**
 * One headline index, with today's live level as its last point when the
 * quote is from a later session than the published closes.
 */
export function IndexChart({
  name,
  points,
  quote,
  market,
  now,
  from,
  to,
}: {
  name: string;
  points: ChartPoint[];
  quote: LiveQuote | null;
  market: Market;
  now: number;
  from: string;
  to: string;
}) {
  const marketDay = useMarketDay();
  // The quote object is replaced only when a new read lands, so scrubbing
  // keeps handing the chart the same array.
  const withLive = useMemo(() => {
    const last = points.at(-1);
    if (!quote || (last && quote.session <= last.time)) return points;
    return [...points, { time: quote.session, value: quote.price }];
  }, [points, quote]);
  const drawn = withLive !== points && quote !== null;
  const freshness = drawn ? quoteFreshness(quote.fetched_at, quote.traded_at, market, now, marketDay) : null;
  const live =
    drawn && freshness
      ? { pulsing: freshness.state === "live", label: freshness.label, tick: quote.tick }
      : undefined;
  return (
    <BreadthChart
      title={name}
      points={withLive}
      from={from}
      to={to}
      unit="level"
      locale={market.locale}
      tone={
        withLive.length > 1 && withLive[withLive.length - 1].value < withLive[0].value
          ? "negative"
          : "positive"
      }
      live={live}
    />
  );
}
