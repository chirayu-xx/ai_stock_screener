/**
 * The arithmetic behind the Home page's watchlist signals and sparklines. Pure, so it is
 * tested with node --test; the reads are in `home-data.ts`.
 */

import { monthsBefore } from "./financials.mjs";

/** A shareholding move smaller than this many percentage points is rounding, not news. */
export const MIN_MOVE_POINTS = 0.1;
/**
 * Each symbol's latest shareholding filing against the quarter before it, as
 * changes in percentage points; only symbols where a group moved by
 * `MIN_MOVE_POINTS`, biggest mover first. A missing prior quarter or group is
 * left out, never read as zero.
 */
export function shareholdingMoves(rows) {
  const bySymbol = new Map();
  for (const row of rows) bySymbol.set(row.symbol, [...(bySymbol.get(row.symbol) ?? []), row]);
  const moves = [];
  for (const [symbol, filings] of bySymbol) {
    const latest = filings.reduce((a, b) => (b.period_end > a.period_end ? b : a));
    const before = filings.find((row) => row.period_end === monthsBefore(latest.period_end, 3));
    if (!before) continue;
    const change = (key) =>
      latest[key] == null || before[key] == null ? null : Math.round((latest[key] - before[key]) * 100) / 100;
    const changes = { promoter: change("promoter"), fii: change("fii"), dii: change("dii") };
    const size = Math.max(0, ...Object.values(changes).map((value) => Math.abs(value ?? 0)));
    if (size >= MIN_MOVE_POINTS) moves.push({ symbol, company: latest.company ?? null, period: latest.period_end, size, ...changes });
  }
  return moves.sort((a, b) => b.size - a.size || a.symbol.localeCompare(b.symbol));
}

/** An SVG polyline `points` string fitting `values` into width x height; "" for fewer than two. */
export function trendPoints(values, width, height) {
  if (values.length < 2) return "";
  const low = Math.min(...values);
  const span = Math.max(...values) - low || 1;
  return values
    .map((value, index) => `${((index / (values.length - 1)) * width).toFixed(1)},${(height - ((value - low) / span) * height).toFixed(1)}`)
    .join(" ");
}
