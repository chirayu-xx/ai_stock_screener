"use client";

import { useState, type ComponentProps } from "react";
import dynamic from "next/dynamic";

import { PriceChart } from "@/components/stock/price-chart";
import { SegmentedControl } from "@/components/segmented-control";
import type { CandleSector } from "@/components/stock/candle-chart";
import type { MarketCode } from "@/lib/markets";

const VIEWS = [
  { value: "line", label: "Line" },
  { value: "candles", label: "Candles" },
] as const;

type View = (typeof VIEWS)[number]["value"];

// klinecharts reads `window` when it loads, and only a viewer who opens the candles needs it.
const CandleChart = dynamic(() => import("@/components/stock/candle-chart").then((m) => m.CandleChart), {
  ssr: false,
  loading: () => <div style={{ height: 524 }} aria-hidden />,
});

/**
 * The stock page's chart: our own line (live point, averages, stage markers)
 * first, the candles (Yahoo's bars at six intervals, SMA 50/200, volume, RS
 * against the sector) one switch away, in every market.
 */
export function StockChart({
  market,
  symbol,
  sector,
  ...line
}: { market: MarketCode; symbol: string; sector: CandleSector | null } & ComponentProps<typeof PriceChart>) {
  const [view, setView] = useState<View>("line");
  return (
    <div className="space-y-3">
      <SegmentedControl label="Chart type" value={view} onChange={setView} options={[...VIEWS]} />
      {view === "candles" ? (
        <CandleChart market={market} symbol={symbol} sector={sector} />
      ) : (
        <PriceChart {...line} />
      )}
    </div>
  );
}
