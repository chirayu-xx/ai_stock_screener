"use client";

import { useMemo, useState } from "react";

import { useShellViewer } from "@/components/browser-shell";
import { useMarket, useMarketDay } from "@/components/market-provider";
import { readObject } from "@/lib/browser-objects";
import {
  LINE_RANGES,
  LONG_RANGES,
  dayChange,
  dayLines,
  drawnLine,
  decodeLines,
  rangeLine,
  sessionDomain,
  withLongPoints,
  withQuotePoint,
  type LinePoint,
  type LinesObject,
} from "@/lib/index-lines.mjs";
import { dayBase, type IntradayObject } from "@/lib/intraday.mjs";
import { inSession, liveOverlay } from "@/lib/live-quotes.mjs";
import { marketPath } from "@/lib/markets";
import { pageKey } from "@/lib/page-cache.mjs";
import { useIntraday } from "@/lib/use-intraday";
import { useLiveQuotes, useNow, type Tick } from "@/lib/use-live-quotes";
import { usePageData } from "@/lib/use-page-data";

type IndexDays = { session?: string; written_at?: string; t?: number[]; c?: Record<string, (number | null)[]> };

/** One index as the page draws it over the range picked. */
export type BoardIndex = {
  name: string;
  slug: string;
  href: string;
  group: string | null;
  headline: number | null;
  level: number;
  /** When the level is from: the session, YYYY-MM-DD. */
  session: string;
  tick: Tick | null;
  points: LinePoint[];
  /** The range `points` cover: the one picked, or "1M" where today has no line. */
  drawn: string;
  /** The time the box spans, when it is not the line's own: the whole session, for 1D. */
  domain?: [number, number];
  /** The level the change is measured from: the previous close for 1D, else the range's first close. */
  base: number | null;
  change: number | null;
  /** The change over any range, for a table's columns or a range button. */
  over: (range: string) => number | null;
};

/**
 * The Indices page's data: every index's closes (`index-lines`, one object a market), its live
 * level, and today's lines, over one range picked for the whole page. The weekly closes behind
 * the ranges past a year are read beside it, not after: in turn they landed past two seconds.
 */
export function useIndexBoard() {
  const market = useMarket();
  const viewer = useShellViewer();
  const marketDay = useMarketDay();
  const now = useNow();
  const [range, setRange] = useState(LINE_RANGES[0]);
  const [failed, setFailed] = useState(false);

  const lines = usePageData<LinesObject>(viewer ? pageKey(viewer.id, market.code, "index-lines") : null, async () => {
    const body = await readObject<LinesObject>(market.code, "index-lines");
    setFailed(!body);
    return body;
  });
  const weekly = usePageData<LinesObject>(viewer ? pageKey(viewer.id, market.code, "index-lines-long") : null, () =>
    readObject<LinesObject>(market.code, "index-lines-long"),
  );
  const intraday = useIntraday<IntradayObject>(market.code);
  const nseDays = useIntraday<IndexDays>(market.code, market.code === "NSE" ? "index-days" : null);
  const days = market.code === "NSE" ? nseDays : null;

  const indices = useMemo(() => {
    const older = new Map(decodeLines(weekly).map((index) => [index.slug, index.points]));
    return decodeLines(lines)
      .filter((index) => index.points.length)
      .map((index) => ({ ...index, points: withLongPoints(index.points, older.get(index.slug)) }));
  }, [lines, weekly]);
  const names = useMemo(() => indices.map((index) => index.name), [indices]);
  const quoteOf = useLiveQuotes(market.code, names, "index");

  const rows: BoardIndex[] = useMemo(() => {
    const today = dayLines(intraday ?? null, days ?? null);
    return indices.map((index) => {
      const quote = quoteOf(index.name);
      const lastDay = new Date(index.points.at(-1)!.t).toISOString().slice(0, 10);
      const live = liveOverlay(quote, lastDay);
      const points = withQuotePoint(index.points, live);
      const last = points.at(-1)!;
      const day = dayChange(points, quote);
      // Before the weekly closes are in, a longer range would be a year under another name.
      const span = (asked: string) => (LONG_RANGES.includes(asked) && !weekly ? rangeLine([], asked) : rangeLine(points, asked));
      const over = (asked: string) => (asked === "1D" ? day : span(asked).change);
      // The vendor's line alone is no answer yet: the rest of the market's comes in the other object.
      const own = today({ ...index, points });
      const reading = intraday === undefined || days === undefined;
      const line = LONG_RANGES.includes(range) && !weekly ? { points: [], drawn: range } : drawnLine(points, range, own ?? (reading ? undefined : null));
      const intradayLine = line.drawn === "1D";
      return {
        name: index.name,
        slug: index.slug,
        href: marketPath(market.slug, `/indices/${index.slug}`),
        group: index.group,
        headline: index.headline,
        level: last.v,
        session: new Date(last.t).toISOString().slice(0, 10),
        tick: live?.tick ?? null,
        points: line.points,
        drawn: line.drawn,
        domain: intradayLine && line.points.length ? sessionDomain(line.points, market.sessionOpen, market.sessionClose) : undefined,
        base: intradayLine ? dayBase(last.v, day) : (line.points[0]?.v ?? null),
        change: over(range),
        over,
      };
    });
  }, [indices, intraday, days, weekly, quoteOf, range, market]);

  return { market, rows, range, setRange, state: lines ? ("ready" as const) : failed ? ("failed" as const) : ("loading" as const), open: inSession(now, market, marketDay) };
}

export type IndexBoard = ReturnType<typeof useIndexBoard>;
