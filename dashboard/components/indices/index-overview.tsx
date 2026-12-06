"use client";

import { useMemo, useState, type ComponentProps } from "react";

import { CompareLines, CompareList, useCompare, type CompareMember } from "@/components/indices/compare-chart";
import { IndexChart } from "@/components/market/index-chart";
import { ScrubContext, type ChartPoint } from "@/components/market/breadth-chart";
import { SegmentedControl } from "@/components/segmented-control";
import { TickFlash } from "@/components/tick-flash";
import { formatDate, formatPercent } from "@/lib/format";
import { isLive, liveOverlay, quoteTime } from "@/lib/live-quotes.mjs";
import { RANGES, decodeRow, indexPoints, rangeStart, sliceFrom } from "@/lib/market-breadth.mjs";
import type { Market } from "@/lib/markets";
import type { BreadthRow } from "@/lib/queries";
import { sectorLevelQuote } from "@/lib/sectors.mjs";
import { useLiveQuotes, useNow } from "@/lib/use-live-quotes";
import type { LiveSector } from "@/lib/use-live-sectors";
import type { IndexInfo } from "@/lib/types";
import { cn } from "@/lib/utils";

const DEFAULT_RANGE = "1Y";

/**
 * An index's level over time: the Market page's chart for it, larger, with a
 * range of its own and today's live level as the last point.
 *
 * Only for an index with a published level history; one without (Nifty Bank,
 * Nifty Next 50) shows its live level in the heading instead (IndexLevel).
 *
 * Given `members`, a list beside the chart lays any of them over the index;
 * with one picked the chart turns into a compare chart (CompareLines). A
 * sector's own index has no quote: `liveChange` (its live 1D, or null)
 * moves the last level instead.
 */
export function IndexOverview({
  market,
  name,
  row,
  members,
  liveChange,
}: {
  market: Market;
  name: string;
  row: Pick<BreadthRow, "sessions" | "series">;
  members?: CompareMember[];
  liveChange?: LiveSector | null;
}) {
  const [range, setRange] = useState(DEFAULT_RANGE);
  const [scrub, setScrub] = useState<string | null>(null);
  const now = useNow();

  const points = useMemo(() => indexPoints(decodeRow(row)) as ChartPoint[], [row]);
  const last = points.at(-1)?.time;
  const quoted = liveChange === undefined;
  const lookup = useLiveQuotes(quoted ? market.code : null, quoted ? [name] : [], "index");
  const compare = useCompare(market);
  // Memoised so scrubbing keeps handing the chart the same quote object.
  const sectorQuote = useMemo(
    () => (quoted ? null : sectorLevelQuote(name, points.at(-1), liveChange ?? null)),
    [quoted, name, points, liveChange],
  );
  const quote = quoted ? liveOverlay(lookup(name), last) : sectorQuote;

  const { from, to } = useMemo(() => {
    const end = [last, quote?.session].filter(Boolean).sort().at(-1) ?? "";
    const entry = RANGES.find((item) => item.label === range);
    return {
      from: rangeStart(end, entry?.months ?? null, entry?.days ?? null) ?? points[0]?.time ?? "",
      to: end,
    };
  }, [last, quote?.session, range, points]);
  const shown = useMemo(() => sliceFrom(points, from) as ChartPoint[], [points, from]);

  const overlays = useMemo(
    () =>
      compare.picked.flatMap((entry) => {
        const loaded = compare.loaded[entry.symbol];
        return loaded ? [{ symbol: entry.symbol, slot: entry.slot, points: loaded }] : [];
      }),
    [compare.picked, compare.loaded],
  );

  const chart = overlays.length ? (
    <CompareLines name={name} index={points} members={overlays} from={from} />
  ) : (
    <IndexChart name={name} points={shown} quote={quote} market={market} now={now} from={from} to={to} linked={false} />
  );

  return (
    <ScrubContext.Provider value={{ time: scrub, setTime: setScrub }}>
      <div className={cn(members?.length && "grid gap-4 lg:grid-cols-[minmax(0,1fr)_18rem]")}>
        <div className="min-w-0 space-y-3">
          <div className="max-w-full overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            <SegmentedControl
              label="Time range"
              value={range}
              onChange={setRange}
              options={RANGES.map((entry) => ({ value: entry.label, label: entry.label }))}
            />
          </div>
          {chart}
        </div>
        {members?.length ? (
          <CompareList
            market={market}
            members={members}
            picked={compare.picked}
            loaded={compare.loaded}
            onToggle={compare.toggle}
            onClear={compare.clear}
          />
        ) : null}
      </div>
    </ScrubContext.Provider>
  );
}

/**
 * Today's level and change: in the heading of an index with no chart to
 * carry them, and `compact` on the Indices page's cards. Nothing until a
 * quote has loaded, and nothing for an index the vendor serves no level for.
 */
export function IndexLevel({
  market,
  name,
  batch,
  compact = false,
  close = null,
}: {
  market: Market;
  name: string;
  /**
   * Every index on the page. Each card asks for all of them, so the first
   * request carries the lot and the store folds the rest into it, rather
   * than a request per card.
   */
  batch?: readonly string[];
  compact?: boolean;
  /** NSE's last close (`IndexInfo.level`), shown while no quote is to be had: most of NSE's indices. */
  close?: IndexInfo["level"];
}) {
  const quote = useLiveQuotes(market.code, batch ?? [name], "index")(name);
  const now = useNow();
  if (!quote && close) return <Level market={market} price={close.close} change={close.d1} label={close.session ? `NSE close · ${formatDate(close.session)}` : "NSE close"} compact={compact} />;
  if (!quote) return null;
  const live = isLive(quote.fetched_at, now);
  return (
    <Level
      market={market}
      price={quote.price}
      change={quote.change_pct}
      tick={quote.tick}
      label={`${live ? "Live" : "As of"} ${quoteTime(quote.traded_at, market.timezone, market.locale, now)} ${market.timezoneLabel}`}
      compact={compact}
    />
  );
}

/** A level, its 1D change and where it is from, as IndexLevel shows a quote or NSE's close. */
function Level({
  market,
  price,
  change,
  label,
  tick,
  compact,
}: {
  market: Market;
  price: number;
  change: number | null;
  label: string;
  tick?: ComponentProps<typeof TickFlash>["tick"];
  compact: boolean;
}) {
  const level = price.toLocaleString(market.locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return (
    <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
      <span
        className={cn(
          "numeral font-semibold leading-tight tracking-[-0.02em]",
          compact ? "text-lg" : "text-[1.625rem]",
        )}
      >
        <TickFlash tick={tick}>{level}</TickFlash>
      </span>
      <span
        className={cn(
          "tabular font-mono text-sm",
          change === null ? "text-muted-foreground" : change >= 0 ? "text-positive" : "text-negative",
        )}
      >
        {formatPercent(change, 2, true)}
      </span>
      <span suppressHydrationWarning className="text-xs text-muted-foreground">
        {label}
      </span>
    </div>
  );
}
