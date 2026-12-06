"use client";

import { useState, type ReactNode } from "react";
import dynamic from "next/dynamic";

import { SegmentedControl } from "@/components/segmented-control";
import type { CandleIndex, CandleSector } from "@/components/stock/candle-chart";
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
 * A stock's or an index's chart: our own line (`children`: the stock page's price chart,
 * an index page's level and compare chart) first, the candles one switch away. With no
 * line to show, the candles alone. `symbol` is the stock's symbol or, with `index`, the
 * index's name.
 */
export function StockChart({
  market,
  symbol,
  sector = null,
  index = null,
  children,
}: {
  market: MarketCode;
  symbol: string;
  sector?: CandleSector | null;
  index?: CandleIndex | null;
  children?: ReactNode;
}) {
  const [view, setView] = useState<View>("line");
  const candles = <CandleChart market={market} symbol={symbol} sector={sector} index={index} />;
  if (!children) return candles;
  return (
    <div className="space-y-3">
      <SegmentedControl label="Chart type" value={view} onChange={setView} options={[...VIEWS]} />
      {view === "candles" ? candles : children}
    </div>
  );
}
