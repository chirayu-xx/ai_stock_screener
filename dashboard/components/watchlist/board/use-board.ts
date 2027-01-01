"use client";

import { useMemo, useState } from "react";

import { useMarket, useRunDate } from "@/components/market-provider";
import { MAX_COMPARE } from "@/components/indices/compare-chart";
import { useShellViewer } from "@/components/browser-shell";
import { useBySymbol } from "@/components/watchlist/board/use-by-symbol";
import { useWatchlists } from "@/components/watchlist/use-watchlists";
import { readRecentAnnouncements, type RecentAnnouncement } from "@/lib/announcement-reads";
import { queryEvents, type MarketEvent } from "@/lib/bell-reads";
import { readListCloses, readObject } from "@/lib/browser-objects";
import { addDays, marketToday } from "@/lib/home.mjs";
import { decodeLines, type LinesObject } from "@/lib/index-lines.mjs";
import { liveOverlay } from "@/lib/live-quotes.mjs";
import type { MarketCode } from "@/lib/markets";
import { rangeStart } from "@/lib/market-breadth.mjs";
import { pageKey } from "@/lib/page-cache.mjs";
import { withTail } from "@/lib/price-series.mjs";
import { rebase } from "@/lib/sectors.mjs";
import { createClient } from "@/lib/supabase/client";
import { WATCHLIST_MAX_SYMBOLS, type SnapshotRow, type Watchlist } from "@/lib/types";
import type { UpcomingRow } from "@/lib/upcoming-reads";
import { useLiveQuotes } from "@/lib/use-live-quotes";
import { usePageData } from "@/lib/use-page-data";
import { changeOver, countedFrom, listIndex, marketDay, returnSince } from "@/lib/watchlist-index.mjs";
import { alertEvents, listNews, listUpcoming, readScope } from "@/lib/watchlist-news.mjs";

const ROW_COLUMNS = "symbol, company, logo_domain, is_sme, current_price, pct_change_1d, stage, rs_rating, breakdown_date, breakdown_from" as const;
type BoardRow = Pick<
  SnapshotRow,
  "symbol" | "company" | "logo_domain" | "is_sme" | "current_price" | "pct_change_1d" | "stage" | "rs_rating" | "breakdown_date" | "breakdown_from"
>;
type Close = { time: string; close: number };
type Level = { time: string; value: number };
type SymbolNews = { announcements: RecentAnnouncement[]; events: MarketEvent[]; upcoming: UpcomingRow[] };
export type Tone = "positive" | "negative" | "caution" | null;
export type NewsItem = ReturnType<typeof listNews>[number];
export type Overlay = { name: string; kind: "index" | "stock"; slot: number };

export const SPANS = ["Added", "1M", "3M", "6M", "1Y"] as const;
export type Span = (typeof SPANS)[number];
const MONTHS: Record<Span, number | null> = { Added: null, "1M": 1, "3M": 3, "6M": 6, "1Y": 12 };
/** Closes kept a stock: the longest span, and back to the day it was added. */
const CLOSE_DAYS = 400;
/** News is asked for again after this long. */
const NEWS_SLOT_MS = 600_000;
const NEWS_LIMIT = 200;

/** The run's row of each stock, by its primary key: what the table shows beside the prices, and the stage breaks. */
async function readRows(market: MarketCode, runDate: string, symbols: string[]): Promise<Record<string, BoardRow | null>> {
  const { data, error } = await createClient()
    .from("screener_snapshot_visible")
    .select(ROW_COLUMNS)
    .eq("market", market)
    .eq("run_date", runDate)
    .in("symbol", symbols);
  if (error) throw new Error(error.message);
  const rows = new Map((data as BoardRow[]).map((row) => [row.symbol, row]));
  return Object.fromEntries(symbols.map((symbol) => [symbol, rows.get(symbol) ?? null]));
}

/**
 * Each stock's closes: its stored series, every stock's in one request, and the sessions since them
 * from the run history, asked for only when there are any. A stock whose series could not be read
 * is left out, so it is asked for again; an empty one has none.
 */
async function readCloses(market: MarketCode, runDate: string, symbols: string[], addedAt: Record<string, string>): Promise<Record<string, Close[]>> {
  const earliest = [addDays(runDate, -CLOSE_DAYS), ...symbols.flatMap((symbol) => addedAt[symbol]?.slice(0, 10) ?? [])].sort()[0];
  const [{ sessions, closes }, tails] = await Promise.all([
    // A stock added after a run of holidays counts from the last close before it.
    readListCloses(market, symbols, addDays(earliest, -10)),
    // The calendar says where the series end, so their tail is read beside them, not after.
    readObject<{ sessions?: string }>(market, "price-calendar").then((calendar) => {
      if (!calendar?.sessions) throw new Error("no price calendar");
      return readTails(market, (JSON.parse(calendar.sessions) as string[]).at(-1)!, runDate, symbols);
    }),
  ]);
  return Object.fromEntries(
    Object.entries(closes).map(([symbol, line]) => {
      const stored = (line ?? []).flatMap((close, at): Close[] => (close === null ? [] : [{ time: sessions[at], close }]));
      return [symbol, withTail(stored, tails.get(symbol) ?? []) as Close[]];
    }),
  );
}

async function readTails(market: MarketCode, end: string, runDate: string, symbols: string[]): Promise<Map<string, Close[]>> {
  const tails = new Map<string, Close[]>();
  if (end >= runDate) return tails;
  const { data, error } = await createClient()
    .from("screener_history_visible")
    .select("symbol, observed_on, current_price")
    .eq("market", market)
    .in("symbol", symbols)
    .gt("observed_on", end);
  if (error) throw new Error(error.message);
  for (const row of data as { symbol: string; observed_on: string; current_price: number | null }[]) {
    if (Number(row.current_price) > 0) tails.set(row.symbol, [...(tails.get(row.symbol) ?? []), { time: row.observed_on, close: Number(row.current_price) }]);
  }
  return tails;
}

/** What was filed and is due for each stock: two R2 objects every page shares, and one read of the results and calls. */
async function readNews(market: MarketCode, symbols: string[]): Promise<Record<string, SymbolNews>> {
  const [announcements, events, upcoming] = await Promise.all([
    readRecentAnnouncements(market),
    queryEvents(createClient(), market, { symbols, kinds: ["results", "transcript"], limit: NEWS_LIMIT }),
    readObject<{ rows: UpcomingRow[] }>(market, "upcoming"),
  ]);
  if (events.error) console.error("watchlist events failed", events.error);
  const news: Record<string, SymbolNews> = Object.fromEntries(symbols.map((symbol) => [symbol, { announcements: [], events: [], upcoming: [] }]));
  for (const row of announcements) news[row.symbol]?.announcements.push(row);
  for (const row of events.rows) news[row.symbol]?.events.push(row);
  for (const row of upcoming?.rows ?? []) news[row.symbol]?.upcoming.push(row);
  return news;
}

/** The overlays picked for this visit: the same on every list, a stock's only where the list holds it. */
function useOverlays(indices: { name: string; headline: number | null }[], symbols: string[]) {
  const [chosen, setChosen] = useState<Overlay[] | null>(null);
  const overlays = useMemo(() => {
    if (chosen) return chosen.filter((entry) => entry.kind === "index" || symbols.includes(entry.name));
    const headline = indices.filter((index) => index.headline !== null).sort((a, b) => a.headline! - b.headline!);
    // The market's main index and its broadest: a list is judged between the two.
    return [...new Set([headline[0], headline.at(-1)])].flatMap((index, slot) => (index ? [{ name: index.name, kind: "index" as const, slot }] : []));
  }, [chosen, indices, symbols]);

  const toggle = (name: string, kind: Overlay["kind"]) => {
    if (overlays.some((entry) => entry.name === name)) return setChosen(overlays.filter((entry) => entry.name !== name));
    if (overlays.length >= MAX_COMPARE) return;
    const used = new Set(overlays.map((entry) => entry.slot));
    setChosen([...overlays, { name, kind, slot: [0, 1, 2, 3, 4].find((slot) => !used.has(slot))! }]);
  };
  return { overlays, toggle };
}

/**
 * A list as the page draws it. Its reads, all from the browser: the run's rows and the closes once a
 * run, the news every ten minutes, each only for stocks not already held (`useBySymbol`); the
 * indices' closes, shared with the Indices page; the live quotes.
 */
export function useBoard(list: Watchlist) {
  const market = useMarket();
  const viewer = useShellViewer();
  const runDate = useRunDate();
  const { lists } = useWatchlists();
  const symbols = list.symbols;
  const scope = useMemo(() => readScope(lists ?? [list], symbols, WATCHLIST_MAX_SYMBOLS), [lists, list, symbols]);
  const [slot] = useState(() => String(Math.floor(Date.now() / NEWS_SLOT_MS)));

  const rows = useBySymbol<BoardRow>("watch-rows", runDate, scope, (missing) => readRows(market.code, runDate!, missing)).values;
  const closes = useBySymbol<Close[]>("watch-closes", runDate, symbols, (missing) => readCloses(market.code, runDate!, missing, list.addedAt));
  const news = useBySymbol<SymbolNews>("watch-news", slot, scope, (missing) => readNews(market.code, missing));
  const lines = usePageData<LinesObject>(viewer ? pageKey(viewer.id, market.code, "index-lines") : null, () => readObject<LinesObject>(market.code, "index-lines"));

  const indices = useMemo(
    () =>
      decodeLines(lines).map(({ name, group, headline, points }) => ({
        name,
        group,
        headline,
        points: points.map(({ t, v }): Level => ({ time: new Date(t).toISOString().slice(0, 10), value: v })),
      })),
    [lines],
  );
  const [span, setSpan] = useState<Span>("Added");
  const { overlays, toggle } = useOverlays(indices, symbols);

  const quoteOf = useLiveQuotes(market.code, symbols);
  const indexNames = useMemo(() => overlays.filter((entry) => entry.kind === "index").map((entry) => entry.name), [overlays]);
  const indexQuoteOf = useLiveQuotes(market.code, indexNames, "index");

  /** Every stock's closes with the live price on the end; null until each has been asked for. */
  const priced = useMemo(() => {
    const held = closes.values;
    if (!held || !symbols.every((symbol) => symbol in held || closes.unread.includes(symbol))) return null;
    return Object.fromEntries(
      symbols.map((symbol) => {
        const points = held[symbol] ?? [];
        const quote = liveOverlay(quoteOf(symbol), points.at(-1)?.time);
        // A quote with no change was withheld as a change of unit: its price is not this series'.
        return [symbol, quote && quote.change_pct !== null && points.length ? [...points, { time: quote.session, close: quote.price }] : points];
      }),
    );
  }, [closes.values, closes.unread, symbols, quoteOf]);

  const levels = useMemo(
    () =>
      new Map(
        indices.map((index) => {
          const quote = liveOverlay(indexQuoteOf(index.name), index.points.at(-1)?.time);
          return [index.name, quote ? [...index.points, { time: quote.session, value: quote.price }] : index.points];
        }),
      ),
    [indices, indexQuoteOf],
  );

  const benchmark = overlays.find((entry) => entry.kind === "index")?.name ?? null;
  const last = priced ? (Object.values(priced).flatMap((points) => points.at(-1)?.time ?? []).sort().at(-1) ?? null) : null;
  const from = MONTHS[span] && last ? rangeStart(last, MONTHS[span]) : null;

  const addedOn = useMemo(
    () => Object.fromEntries(symbols.map((symbol) => [symbol, marketDay(list.addedAt[symbol], market.timezone)])),
    [symbols, list.addedAt, market.timezone],
  );

  const index = useMemo(
    () => (priced ? listIndex(symbols.map((symbol) => ({ symbol, points: priced[symbol], addedOn: addedOn[symbol] })), from) : null),
    [priced, symbols, addedOn, from],
  );

  const items = useMemo(() => {
    const share = new Map(index?.contributions.map((entry) => [entry.symbol, entry.points]));
    const bench = benchmark ? (levels.get(benchmark) ?? []) : [];
    return symbols.map((symbol) => {
      const row = rows?.[symbol] ?? null;
      const points = priced?.[symbol] ?? [];
      const start = countedFrom(points, from ?? addedOn[symbol]);
      const since = start ? returnSince(points, start) : null;
      const benchmarkSince = start ? changeOver(bench, start) : null;
      const quote = liveOverlay(quoteOf(symbol), runDate);
      return {
        symbol,
        company: row?.company,
        logo: row?.logo_domain,
        row,
        mark: list.marks[symbol] ?? null,
        addedOn: addedOn[symbol],
        /** Its closes are still being read: an empty line is not yet a stock with none. */
        reading: priced === null,
        /** Its closes could not be read: not the same as having none. */
        unread: closes.unread.includes(symbol),
        price: quote?.price ?? row?.current_price ?? points.at(-1)?.close ?? null,
        day: quote ? quote.change_pct : (row?.pct_change_1d ?? null),
        since,
        ahead: since !== null && benchmarkSince !== null ? since - benchmarkSince : null,
        contribution: share.get(symbol) ?? null,
        line: start ? (rebase(points.map(({ time, close }) => ({ time, value: close })), start) as Level[]) : [],
        benchmarkLine: start ? (rebase(bench, start) as Level[]) : [],
      };
    });
  }, [symbols, rows, priced, index, levels, benchmark, from, addedOn, quoteOf, runDate, list.marks, closes.unread]);

  const today = marketToday(market);
  const told = useMemo(() => {
    const held = symbols.flatMap((symbol) => news.values?.[symbol] ?? []);
    return {
      feed: listNews({
        symbols,
        today,
        timeZone: market.timezone,
        announcements: held.flatMap((entry) => entry.announcements),
        events: [...held.flatMap((entry) => entry.events), ...alertEvents([list], market)],
        rows: rows ?? {},
        addedOn,
      }),
      upcoming: listUpcoming(held.flatMap((entry) => entry.upcoming), symbols, today),
    };
  }, [news.values, symbols, today, market, list, rows, addedOn]);

  const pointsOf = (entry: Overlay): Level[] =>
    entry.kind === "index" ? (levels.get(entry.name) ?? []) : (priced?.[entry.name] ?? []).map(({ time, close }) => ({ time, value: close }));

  return {
    market, list, items, span, setSpan, indices, overlays, toggle, benchmark, today, ...told,
    ready: priced !== null,
    failed: priced === null && closes.failed,
    newsReady: news.values !== null,
    newsFailed: news.values === null && news.failed,
    index: index?.points ?? [],
    contributions: index?.contributions ?? [],
    change: index && index.points.length > 1 ? index.points.at(-1)!.value - 100 : null,
    /** An index's change over the list's own span. */
    over: (name: string) => (index?.points.length ? changeOver(levels.get(name) ?? [], index.points[0].time) : null),
    pointsOf,
  };
}

export type Board = ReturnType<typeof useBoard>;
export type BoardItem = Board["items"][number];
