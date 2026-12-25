"use client";

import type { MarketCode } from "@/lib/markets";
import { formatWeights } from "@/lib/custom-score.mjs";
import { keep, keptForRun, pageKey, readKept } from "@/lib/page-cache.mjs";
import { readRunScores } from "@/lib/screener-reads";
import { readStrictBlend } from "@/lib/strict-blend-reads";
import { isBlend } from "@/lib/strict-blend.mjs";
import { createClient } from "@/lib/supabase/client";

// A custom score is worked out over the whole run (~5,000 rows read in chunks), so a page or sort
// change under the same weights reuses it, and so does the stock page after the screener (or the
// next stock): one read per run and mix per visit, kept on the device for the hour the server kept it
// (runScores in lib/queries.ts), so a reload does not read the run again.
const KEPT_FOR_MS = 60 * 60 * 1000;
const scoreReads = new Map<string, Promise<Map<string, number | null> | null>>();

/**
 * Every rated stock's score under `weights` for the run, by symbol; null when the read failed.
 * Cupel's Blend itself is, for an admin, the stricter one's place in the ranking (lib/strict-blend.mjs).
 */
export function runScores(
  run: { run_date: string; row_count?: number | null },
  market: MarketCode,
  weights: Record<string, number>,
  admin: boolean,
): Promise<Map<string, number | null> | null> {
  if (isBlend(weights)) {
    return readStrictBlend(market, admin).then((strict) =>
      strict ? new Map([...strict.rows].map(([symbol, row]) => [symbol, row.percentile])) : mixScores(run, market, weights),
    );
  }
  return mixScores(run, market, weights);
}

function mixScores(
  run: { run_date: string; row_count?: number | null },
  market: MarketCode,
  weights: Record<string, number>,
): Promise<Map<string, number | null> | null> {
  const key = `${market}:${run.run_date}:${formatWeights(weights)}`;
  let read = scoreReads.get(key);
  if (!read) {
    read = keptOrRead(run, market, weights).then(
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

type Kept = { runDate: string; at: number; scores: Record<string, number | null> };

/** The scores kept on the device when they are this run's and recent, else read and kept. */
async function keptOrRead(run: { run_date: string; row_count?: number | null }, market: MarketCode, weights: Record<string, number>) {
  const key = pageKey("run-scores", market, formatWeights(weights));
  const kept = (await readKept(key)) as Kept | undefined;
  if (kept && keptForRun(kept, run.run_date, KEPT_FOR_MS)) return kept.scores;
  const scores = await readRunScores(createClient(), "screener_snapshot_visible", market, run.run_date, weights, run.row_count ?? undefined);
  void keep(key, { runDate: run.run_date, at: Date.now(), scores } satisfies Kept);
  return scores;
}
