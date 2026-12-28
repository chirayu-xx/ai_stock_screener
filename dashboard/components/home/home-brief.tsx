"use client";

import { PercentChange } from "@/components/percent-change";
import { useHomeSignals } from "@/components/home/use-home-signals";
import { useMarket } from "@/components/market-provider";
import type { HomeData, HomeNews } from "@/lib/home-data";
import { formatDate } from "@/lib/format";
import { marketToday, watchMoves } from "@/lib/home.mjs";
import { tileChanges } from "@/lib/index-lines.mjs";
import { liveOverlay } from "@/lib/live-quotes.mjs";
import { breadthPercent, type LiveBreadth } from "@/lib/use-live-breadth";
import { useLiveQuotes } from "@/lib/use-live-quotes";

/** The day in figures: the first index, the viewer's stocks, their news, results and breadth. Unknown ones are left out. */
function useBrief(data: HomeData, news: HomeNews | null, volumes: Record<string, number[]>, live: LiveBreadth | null) {
  const market = useMarket();
  const index = data.pulse[0];
  const indexQuote = useLiveQuotes(market.code, index ? [index.name] : [], "index");
  const quote = useLiveQuotes(market.code, data.watched);
  const { up, down } = watchMoves(data.watched, (symbol) => quote(symbol)?.change_pct);
  return {
    index: index
      ? { name: index.name, change: tileChanges(index.points, liveOverlay(indexQuote(index.name), new Date(index.points.at(-1)!.t).toISOString().slice(0, 10))).day }
      : null,
    watched: up + down ? { up, down } : null,
    signals: useHomeSignals(data, news, volumes).rows.length,
    results: data.season ? { count: data.season.count, day: data.season.day === marketToday(market) ? "today" : formatDate(data.season.day) } : null,
    above: breadthPercent(live, data.breadth?.e50 ?? null, "e50"),
  };
}

/** The day as a strip of figures, the first thing on the page. */
export function BriefStrip({ data, news, volumes, live }: { data: HomeData; news: HomeNews | null; volumes: Record<string, number[]>; live: LiveBreadth | null }) {
  const { index, watched, signals, results, above } = useBrief(data, news, volumes, live);
  const cells = [
    index ? { label: index.name, value: <PercentChange value={index.change} /> } : null,
    watched ? { label: "Your stocks", value: `${watched.up} up · ${watched.down} down` } : null,
    data.watched.length ? { label: "New signals", value: String(signals) } : null,
    above !== null ? { label: "Above 50-day", value: `${above.toFixed(0)}%` } : null,
    results ? { label: `Reported ${results.day}`, value: String(results.count) } : null,
  ].filter((cell) => cell !== null);
  return (
    <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-panel border bg-border lg:grid-flow-col lg:auto-cols-fr lg:grid-cols-none">
      {cells.map((cell) => (
        <div key={cell.label} className="bg-card px-5 py-3 max-lg:last:odd:col-span-full">
          <dt className="truncate text-[11px] font-medium uppercase tracking-wider text-muted-foreground">{cell.label}</dt>
          <dd className="tabular mt-0.5 whitespace-nowrap text-lead font-semibold sm:text-heading">{cell.value}</dd>
        </div>
      ))}
    </dl>
  );
}
