/**
 * The Flows page's FPI figures, from the R2 object workers/fpi_flows.py writes
 * (`live/NSE/fpi-flows.json`): `rows`, one per NSDL fortnight
 * `{ period_start, period_end, sectors: [{ sector, net, held }], total: { net, held } }`,
 * rupees crore; and `deals`, `{ bought, sold }` of foreign clients' net deals per
 * stock over the 30 days from `deals_since`. Kept free of React so `node --test`
 * can exercise it. Display only: nothing scores on it.
 */

import { heatFill as heat } from "./heat.mjs";
import { indexSlug } from "./indices.mjs";

/** Fortnights in the history grid (six months), and in the one-year total. */
export const HISTORY = 12;
export const YEAR = 24;

const ISO = /^\d{4}-\d{2}-\d{2}$/;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const num = (value) => (typeof value === "number" && Number.isFinite(value) ? value : null);
const sum = (values) => {
  const present = values.filter((value) => value !== null);
  return present.length ? present.reduce((a, b) => a + b, 0) : null;
};

/** "1–15 Nov 2026" for a fortnight's first and last day. */
export function fortnightLabel(start, end) {
  if (!ISO.test(start ?? "") || !ISO.test(end ?? "")) return "—";
  const [year, month, last] = end.split("-").map(Number);
  return `${Number(start.slice(8))}–${last} ${MONTHS[month - 1]} ${year}`;
}

/** A fortnight's month, for the grid's axis: "Nov". */
export function fortnightMonth(end) {
  return ISO.test(end ?? "") ? MONTHS[Number(end.slice(5, 7)) - 1] : "";
}

/**
 * The sector table: the latest fortnight's net and holdings per sector, its
 * last HISTORY fortnights' nets (null where a report lacked the sector) and the
 * sum over the last YEAR fortnights, largest net buying first; the same for all
 * sectors together. A sector holding nothing and bought nothing in the latest
 * report (NSDL's "Sovereign" row) is left out. null when there are no fortnights.
 */
export function sectorFlows(rows, { history = HISTORY, year = YEAR } = {}) {
  const periods = (Array.isArray(rows) ? rows : [])
    .filter((row) => ISO.test(row?.period_end ?? "") && Array.isArray(row?.sectors))
    .map((row) => ({ ...row, bySector: new Map(row.sectors.map((s) => [s?.sector, s])) }))
    .sort((a, b) => (a.period_end < b.period_end ? -1 : 1));
  const latest = periods.at(-1);
  if (!latest) return null;
  const shown = periods.slice(-history);
  const lastYear = periods.slice(-year);
  const netOf = (period, name) => num(period.bySector.get(name)?.net);

  const sectors = latest.sectors
    .filter((s) => typeof s?.sector === "string" && (num(s.held) || num(s.net)))
    .map((s) => ({
      sector: s.sector,
      net: num(s.net),
      held: num(s.held),
      history: shown.map((period) => netOf(period, s.sector)),
      year: sum(lastYear.map((period) => netOf(period, s.sector))),
    }))
    .sort((a, b) => (b.net ?? -Infinity) - (a.net ?? -Infinity));

  return {
    latest: { start: latest.period_start, end: latest.period_end },
    periods: shown.map((period) => ({ start: period.period_start, end: period.period_end })),
    yearSpan: lastYear.length,
    sectors,
    total: {
      sector: "All sectors",
      net: num(latest.total?.net),
      held: num(latest.total?.held),
      history: shown.map((period) => num(period.total?.net)),
      year: sum(lastYear.map((period) => num(period.total?.net))),
    },
  };
}

/**
 * The latest fortnight's most bought and most sold sector, for the Breadth
 * page's summary: `{ start, end, bought, sold }`, each `{ sector, net }` or null
 * when no sector was net bought (or sold). null when there are no fortnights.
 */
export function sectorExtremes(rows) {
  const table = sectorFlows(rows, { history: 1, year: 1 });
  if (!table) return null;
  const pick = (entry) => (entry ? { sector: entry.sector, net: entry.net } : null);
  const nets = table.sectors.filter((s) => s.net !== null);
  return {
    ...table.latest,
    bought: pick(nets.find((s) => s.net > 0)),
    sold: pick(nets.findLast((s) => s.net < 0)),
  };
}

/**
 * The scale the grid's cells are coloured against: the 90th percentile of the
 * sector cells' absolute nets, so one outsized fortnight (a stake sale, a
 * large IPO) saturates on its own instead of washing out every other cell.
 */
export function gridScale(table) {
  const values = (table?.sectors ?? [])
    .flatMap((s) => s.history)
    .filter((v) => v !== null && v !== undefined)
    .map(Math.abs)
    .sort((a, b) => a - b);
  return Math.max(1, values[Math.floor(0.9 * (values.length - 1))] ?? 1);
}

/** A grid cell's fill: every heatmap's rule (lib/heat.mjs); a missing figure gets no fill. */
export function heatFill(net, scale) {
  if (net === null || net === undefined || !Number.isFinite(net)) return "transparent";
  return heat(net, Math.max(1, scale));
}

/**
 * The heatmap cell a key moves focus to, or null for a key that does not move
 * it: arrows step one cell, Home and End go to the ends of the row, and the
 * edges hold. The grid is one tab stop; this is how a keyboard crosses it.
 */
export function gridMove({ row, col }, key, rows, cols) {
  const moves = {
    ArrowLeft: [row, col - 1],
    ArrowRight: [row, col + 1],
    ArrowUp: [row - 1, col],
    ArrowDown: [row + 1, col],
    Home: [row, 0],
    End: [row, cols - 1],
  };
  const next = moves[key];
  if (!next) return null;
  return { row: Math.min(Math.max(next[0], 0), rows - 1), col: Math.min(Math.max(next[1], 0), cols - 1) };
}

/**
 * The Sectors page for an NSDL sector, or null when there is none. NSDL names
 * sectors as NSE classifies them, and the pages are grouped by NSE's sector
 * (workers/nse_sectors.py), so a sector's page is its own slug; `pages` is the
 * slugs the directory lists, so a sector without one (Others, Sovereign, or
 * every sector while the pages are still Yahoo's) is plain text.
 */
export function sectorPageSlug(sector, pages) {
  const slug = typeof sector === "string" ? indexSlug(sector) : "";
  return slug && pages?.includes(slug) ? slug : null;
}

/** The windows foreign deals are netted over (workers/fpi_flows.py `deal_windows`), in display order. */
export const DEAL_WINDOWS = ["day", "week", "month"];

/**
 * The object's foreign deals per stock, one entry per window:
 * `{ since, until, bought, sold }`, each side kept to rows with a symbol and a net.
 * Null when the object carries no windows (written before they existed).
 *
 * @returns {Record<"day" | "week" | "month", { since: string | null, until: string | null, bought: any[], sold: any[] }> | null}
 */
export function foreignDeals(body) {
  const windows = body?.deal_windows;
  if (!windows || typeof windows !== "object") return null;
  const side = (rows) =>
    (Array.isArray(rows) ? rows : []).filter((d) => typeof d?.symbol === "string" && num(d?.net) !== null);
  const date = (value) => (ISO.test(value ?? "") ? value : null);
  return Object.fromEntries(
    DEAL_WINDOWS.map((name) => {
      const window = windows[name];
      return [name, { since: date(window?.since), until: date(window?.until), bought: side(window?.bought), sold: side(window?.sold) }];
    }),
  );
}
