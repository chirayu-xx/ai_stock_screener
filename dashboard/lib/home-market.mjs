/**
 * The maths behind the Home page's market cards. Pure, so `node --test` runs
 * it; the reads that feed it are in home-market.ts.
 */

import { pointAt, rangeStart } from "./market-breadth.mjs";
import { periodMovers } from "./period-movers.mjs";

/** Percent change from `from` to `to`; null when either is missing or `from` is not positive. */
export function pctChange(from, to) {
  if (!Number.isFinite(from) || !Number.isFinite(to) || from <= 0) return null;
  return (to / from - 1) * 100;
}

/**
 * The closes an index's changes are measured from: the last bar, the one
 * before it, and the bars a week and a month earlier (the last on or before
 * that date, so a holiday borrows the prior close). Null for a series too
 * short to have a last bar.
 *
 * @param {{time: string, value: number}[]} points oldest first
 */
export function pulseBases(points) {
  const last = points.at(-1);
  if (!last) return null;
  const at = (date) => pointAt(points, date)?.value ?? null;
  return {
    last,
    prev: points.length > 1 ? points.at(-2).value : null,
    week: at(rangeStart(last.time, null, 7)),
    month: at(rangeStart(last.time, 1, null)),
  };
}

/**
 * Largest rises and falls in net profit, year on year, among result cards
 * (`resultCard`). The rate is the one the card prints, on the basis it opens
 * on; a loss for a base or a missing line has no rate and is left out.
 */
export function profitMovers(cards, limit) {
  const rated = cards
    .map((card) => ({
      symbol: card.symbol,
      company: card.company ?? null,
      change: card.bases[0]?.rows.find((row) => row.key === "net_profit")?.yoy,
      // A rate needs a positive base, so a negative profit here is a company that fell into loss.
      loss: (card.bases[0]?.rows.find((row) => row.key === "net_profit")?.values?.[0] ?? 0) < 0,
    }))
    .filter((row) => Number.isFinite(row.change));
  const byChange = (a, b) => b.change - a.change;
  return {
    rises: rated.filter((row) => row.change > 0).sort(byChange).slice(0, limit),
    // A company that fell into loss has no real rate (its base may be tiny), so it ranks after the true falls.
    falls: rated
      .filter((row) => row.change < 0)
      .sort((a, b) => Number(a.loss) - Number(b.loss) || -byChange(a, b))
      .slice(0, limit),
  };
}

/**
 * One-month gainers and losers inside each index, from the close's period movers
 * (`period-movers`, workers/period_movers.py: 21 sessions, the run's own 1M lookback), so
 * Home reads one object rather than the index lists and then the run. Stocks with a page
 * in the run only.
 *
 * @param {unknown} body the period-movers object
 * @param {number} limit
 * @returns {Record<string, {gainers: object[], losers: object[]}>}
 */
export function monthlyMovers(body, limit) {
  const pick = (list) =>
    list
      .filter((row) => row.rated)
      .slice(0, limit)
      .map((row) => ({ symbol: row.symbol, company: row.company, pct_change_1m: row.change_pct }));
  return Object.fromEntries((periodMovers(body, "m1")?.indices ?? []).map((index) => [index.name, { gainers: pick(index.gainers), losers: pick(index.losers) }]));
}
