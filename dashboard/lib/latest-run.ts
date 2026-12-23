"use client";

import type { MarketCode } from "@/lib/markets";
import { readLatestRun } from "@/lib/screener-reads";
import { createClient } from "@/lib/supabase/client";
import type { ScreenerRun } from "@/lib/types";

// The run a page's reads are keyed on, read once for all of them and again after RUN_MEMO_MS (as getLatestRun).
const RUN_MEMO_MS = 120_000;
const runReads = new Map<MarketCode, { at: number; run: Promise<ScreenerRun | null> }>();

export function latestRun(market: MarketCode): Promise<ScreenerRun | null> {
  const kept = runReads.get(market);
  if (kept && Date.now() - kept.at < RUN_MEMO_MS) return kept.run;
  const run = readLatestRun(createClient(), market);
  runReads.set(market, { at: Date.now(), run });
  return run;
}
