"use client";

import { useMarket } from "@/components/market-provider";
import { netByStock } from "@/lib/deals.mjs";
import { formatDate, formatMoneyCompact } from "@/lib/format";
import type { HomeData } from "@/lib/home-data";
import { homeSignals, signalLabel } from "@/lib/home-signals.mjs";
import { shareholdingMoves } from "@/lib/home-watch.mjs";
import { marketToday } from "@/lib/home.mjs";

export type HomeSignal = ReturnType<typeof homeSignals>[number];

/** The watched stocks with news, the most telling first (lib/home-signals.mjs), and how a signal reads. */
export function useHomeSignals(data: HomeData, volumes: Record<string, number[]>) {
  const market = useMarket();
  const format = { date: formatDate, money: (value: number) => formatMoneyCompact(value, market) };
  return {
    rows: homeSignals({
      today: marketToday(market),
      snapshot: data.signals ?? [],
      volumes,
      shareholding: shareholdingMoves(data.shareholding),
      deals: netByStock(data.deals.deals),
      events: data.bell.events,
      seenAt: data.bell.seenAt,
      upcoming: data.upcoming,
    }),
    label: (signal: HomeSignal["signals"][number]) => signalLabel(signal, format),
  };
}
