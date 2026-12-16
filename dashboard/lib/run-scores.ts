"use client";

import type { MarketCode } from "@/lib/markets";
import { formatWeights } from "@/lib/custom-score.mjs";
import { readRunScores } from "@/lib/screener-reads";
import { createClient } from "@/lib/supabase/client";

// A custom score is worked out over the whole run (~5,000 rows read in chunks), so a page or sort
// change under the same weights reuses it, and so does the stock page after the screener (or the
// next stock): one read per run and mix per visit. The server kept it an hour (runScores in lib/queries.ts).
const scoreReads = new Map<string, Promise<Map<string, number | null> | null>>();

/** Every rated stock's score under `weights` for the run, by symbol; null when the read failed. */
export function runScores(
  run: { run_date: string; row_count?: number | null },
  market: MarketCode,
  weights: Record<string, number>,
): Promise<Map<string, number | null> | null> {
  const key = `${market}:${run.run_date}:${formatWeights(weights)}`;
  let read = scoreReads.get(key);
  if (!read) {
    read = readRunScores(createClient(), "screener_snapshot_visible", market, run.run_date, weights, run.row_count ?? undefined).then(
      (scores) => new Map(Object.entries(scores)),
      (error) => {
        console.error("readRunScores failed", error instanceof Error ? error.message : error);
        scoreReads.delete(key); // a failed read is asked again on the next change
        return null;
      },
    );
    scoreReads.set(key, read);
  }
  return read;
}
