"use client";

import { useEffect, useSyncExternalStore } from "react";

import { useMarket, useShowRatings } from "@/components/market-provider";
import { readObject } from "@/lib/browser-objects";
import type { MarketCode } from "@/lib/markets";
import { strictObject, strictRows } from "@/lib/strict-blend.mjs";

export type StrictRow = {
  symbol: string;
  /** An admin's row only, as every estimate. */
  rank?: number;
  percentile: number;
  marks: Record<string, number | null>;
  /** Our estimates, an admin's row only. */
  peg?: number | null;
  profit_growth?: number | null;
};
export type StrictBlend = { runDate: string; weights: Record<string, number>; rows: Map<string, StrictRow> };

// One read a visit: the button, the grid and the stock page all draw from it.
let read: Promise<StrictBlend | null> | null = null;
let held: StrictBlend | null = null;
const listeners = new Set<() => void>();

/** The stricter Blend as this viewer may read it; null in a market without one, and before its first run. */
export function readStrictBlend(market: MarketCode, admin: boolean): Promise<StrictBlend | null> {
  const name = strictObject(market, admin);
  if (!name) return Promise.resolve(null);
  read ??= readObject<{ run_date: string; weights: Record<string, number>; rows: StrictRow[] }>(market, name).then(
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
  const admin = useShowRatings();
  useEffect(() => void readStrictBlend(market, admin), [market, admin]);
  const blend = useSyncExternalStore(subscribe, () => held, () => null);
  return strictObject(market, admin) ? blend : null;
}
