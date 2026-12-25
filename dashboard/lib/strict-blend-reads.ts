"use client";

import { useEffect, useSyncExternalStore } from "react";

import { useShellViewer } from "@/components/browser-shell";
import { useMarket } from "@/components/market-provider";
import { readObject } from "@/lib/browser-objects";
import type { MarketCode } from "@/lib/markets";
import { STRICT_OBJECT, readsStrictBlend, strictRows } from "@/lib/strict-blend.mjs";

export type StrictRow = {
  symbol: string;
  rank: number;
  percentile: number;
  score: number;
  marks: Record<string, number | null>;
};
export type StrictBlend = { runDate: string; weights: Record<string, number>; rows: Map<string, StrictRow> };

// One read a visit: the button, the grid and the stock page all draw from it.
let read: Promise<StrictBlend | null> | null = null;
let held: StrictBlend | null = null;
const listeners = new Set<() => void>();

/** The stricter Blend, for a viewer who reads it; null for everyone else, and before its first run. */
export function readStrictBlend(market: MarketCode, admin: boolean): Promise<StrictBlend | null> {
  if (!readsStrictBlend(market, admin)) return Promise.resolve(null);
  read ??= readObject<{ run_date: string; weights: Record<string, number>; rows: StrictRow[] }>(market, STRICT_OBJECT).then(
    (object) => {
      if (object) held = { runDate: object.run_date, weights: object.weights, rows: strictRows(object) as Map<string, StrictRow> };
      else read = null; // asked again by the next read
      for (const listener of listeners) listener();
      return held;
    },
  );
  return read;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The same, for a component: null until it is read, and drawn whoever read it. */
export function useStrictBlend(): StrictBlend | null {
  const market = useMarket().code;
  const admin = useShellViewer()?.role === "admin";
  useEffect(() => void readStrictBlend(market, admin), [market, admin]);
  const blend = useSyncExternalStore(subscribe, () => held, () => null);
  return readsStrictBlend(market, admin) ? blend : null;
}
