"use client";

import { useMarket, useMarketDay } from "@/components/market-provider";
import type { PulseIndex } from "@/lib/home-data";
import { tileChanges, tileLine } from "@/lib/index-lines.mjs";
import { indexSlug } from "@/lib/indices.mjs";
import { intradayFor, marketDate, withLivePoint, type IntradayObject } from "@/lib/intraday.mjs";
import { inSession, liveOverlay } from "@/lib/live-quotes.mjs";
import { marketPath } from "@/lib/markets";
import { useIntraday } from "@/lib/use-intraday";
import { useLiveQuotes, useNow } from "@/lib/use-live-quotes";

/**
 * The headline indices as the Indices page's card draws one: the live level once it is from a later
 * session than the last close, its changes, and today's line (the month's before the session opens).
 */
export function useHomeIndices(indices: PulseIndex[]) {
  const market = useMarket();
  const marketDay = useMarketDay();
  const now = useNow();
  const lookup = useLiveQuotes(market.code, indices.map((index) => index.name), "index");
  const intraday = useIntraday<IntradayObject>(market.code);
  const today = marketDate(now, market.timezone);
  const rows = indices.map((index) => {
    const quote = liveOverlay(lookup(index.name), new Date(index.points.at(-1)!.t).toISOString().slice(0, 10));
    const tile = tileChanges(index.points, quote);
    const session = intradayFor(intraday, index.name, today);
    return {
      name: index.name,
      href: marketPath(market.slug, `/indices/${indexSlug(index.name)}`),
      level: tile.level,
      tick: quote?.tick ?? null,
      change: tile.day,
      week: tile.week,
      month: tile.month,
      ...tileLine(tile, session && withLivePoint(session.points, quote?.price, quote?.traded_at), market),
    };
  });
  return { market, rows, open: inSession(now, market, marketDay) };
}
