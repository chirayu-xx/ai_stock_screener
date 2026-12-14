// What changed in the viewer's own stocks, one row per stock, the most telling first: the
// Home's lead. Every signal is a fact a worker already stored (a stage the screener
// assigned, a filing, a deal, a session's volume); none is a rating or the model's verdict,
// and an unreported input simply raises no signal. Display evidence: nothing scores it.

import { addDays } from "./home.mjs";
import { quarterLabel } from "./notifications.mjs";

/** A Stage 2 entry this recent (calendar days) is news. */
export const STAGE2_RECENT_DAYS = 10;
/** An RS rating up this much over the month. */
export const RS_JUMP = 10;
/** A foreign stake up this many percentage points on the quarter. */
export const FII_MIN_POINTS = 1;
/** The latest session's volume against the mean of the sessions before it. */
export const VOLUME_MULTIPLE = 2;
export const VOLUME_LOOKBACK = 50;
/** Results and calls this close are worth a line. */
export const DUE_DAYS = 3;

// How much a kind outranks another when ordering stocks. Ties go to the stock with more signals.
const WEIGHT = { stage2: 6, results: 5, rs: 4, fii: 4, deal: 3, volume: 3, transcript: 2, due: 2 };

/**
 * The latest volume as a multiple of the mean of up to `VOLUME_LOOKBACK` sessions before it;
 * null without at least ten earlier sessions or a positive mean.
 *
 * @param {number[] | undefined} volumes oldest first
 */
export function volumeMultiple(volumes) {
  if (!volumes || volumes.length < 11) return null;
  const last = volumes.at(-1);
  const before = volumes.slice(-1 - VOLUME_LOOKBACK, -1).filter(Number.isFinite);
  const mean = before.reduce((sum, value) => sum + value, 0) / before.length;
  if (!Number.isFinite(last) || !(mean > 0)) return null;
  return Math.round((last / mean) * 10) / 10;
}

/**
 * @param {{
 *   today: string,
 *   snapshot?: { symbol: string, company?: string | null, stage?: string | null, stage2_entry_date?: string | null, rs_rating?: number | null, rs_rating_change_1m?: number | null }[],
 *   volumes?: Record<string, number[]>,
 *   shareholding?: { symbol: string, company?: string | null, period: string, fii: number | null }[],
 *   deals?: { symbol: string, net: number, last: string | null }[],
 *   events?: { symbol: string, company?: string | null, kind: string, event_key: string, detected_at: string, detail?: any }[],
 *   seenAt?: string | null,
 *   upcoming?: { symbol: string, company?: string | null, kind: string, event_date: string }[],
 * }} input
 * @returns {{ symbol: string, company: string | null, fresh: boolean, signals: { kind: string, value?: number, change?: number, date?: string, period?: string, call?: boolean }[] }[]}
 */
export function homeSignals({ today, snapshot = [], volumes = {}, shareholding = [], deals = [], events = [], seenAt = null, upcoming = [] }) {
  const rows = new Map();
  const add = (symbol, company, signal, fresh = false) => {
    const row = rows.get(symbol) ?? { symbol, company: null, fresh: false, signals: [] };
    row.company ??= company ?? null;
    row.fresh ||= fresh;
    row.signals.push(signal);
    rows.set(symbol, row);
  };

  const recent = addDays(today, -STAGE2_RECENT_DAYS);
  for (const row of snapshot) {
    if (row.stage === "Stage 2" && row.stage2_entry_date && row.stage2_entry_date >= recent) {
      add(row.symbol, row.company, { kind: "stage2", date: row.stage2_entry_date });
    }
    if (row.rs_rating != null && row.rs_rating_change_1m != null && row.rs_rating_change_1m >= RS_JUMP) {
      add(row.symbol, row.company, { kind: "rs", value: row.rs_rating, change: row.rs_rating_change_1m });
    }
  }
  for (const [symbol, series] of Object.entries(volumes)) {
    const multiple = volumeMultiple(series);
    if (multiple != null && multiple >= VOLUME_MULTIPLE) add(symbol, null, { kind: "volume", value: multiple });
  }
  for (const move of shareholding) {
    if (move.fii != null && move.fii >= FII_MIN_POINTS) add(move.symbol, move.company, { kind: "fii", value: move.fii, period: move.period });
  }
  for (const deal of deals) {
    if (deal.net > 0) add(deal.symbol, null, { kind: "deal", value: deal.net, date: deal.last ?? undefined });
  }
  const seen = seenAt ? Date.parse(seenAt) : 0;
  const shown = new Set();
  for (const event of events) {
    if (event.kind !== "results" && event.kind !== "transcript") continue;
    const key = `${event.symbol}:${event.kind}`;
    if (shown.has(key)) continue; // one chip per kind; events arrive newest first
    shown.add(key);
    const period = event.detail?.period ?? event.detail?.quarter ?? event.event_key;
    add(event.symbol, event.company, { kind: event.kind, period }, Date.parse(event.detected_at) > seen);
  }
  const due = addDays(today, DUE_DAYS);
  for (const event of upcoming) {
    if (event.event_date >= today && event.event_date <= due) {
      add(event.symbol, event.company, { kind: "due", date: event.event_date, call: event.kind === "call" });
    }
  }

  const top = (row) => Math.max(...row.signals.map((signal) => WEIGHT[signal.kind] ?? 1));
  for (const row of rows.values()) row.signals.sort((a, b) => (WEIGHT[b.kind] ?? 1) - (WEIGHT[a.kind] ?? 1));
  return [...rows.values()].sort(
    (a, b) => Number(b.fresh) - Number(a.fresh) || top(b) - top(a) || b.signals.length - a.signals.length || a.symbol.localeCompare(b.symbol),
  );
}

/**
 * A signal as its chip reads. Dates and money are the caller's formatters, so the chip
 * matches the rest of the page.
 *
 * @param {{ kind: string, value?: number, change?: number, date?: string, period?: string, call?: boolean }} signal
 * @param {{ date: (value: string) => string, money: (value: number) => string }} format
 */
export function signalLabel(signal, { date, money }) {
  switch (signal.kind) {
    case "stage2": return `Entered Stage 2 · ${date(signal.date)}`;
    case "rs": return `RS ${Math.round(signal.value)} · +${Math.round(signal.change)} in 1M`;
    case "fii": return `FII +${signal.value.toFixed(1)} pts`;
    case "deal": return `Big trade net buy ${money(signal.value)}`;
    case "volume": return `Volume ${signal.value.toFixed(1)}× avg`;
    case "results": return ["Results", quarterLabel(signal.period)].filter(Boolean).join(" · ");
    case "transcript": return ["Transcript", quarterLabel(signal.period)].filter(Boolean).join(" · ");
    case "due": return `${signal.call ? "Call" : "Results due"} ${date(signal.date)}`;
    default: return signal.kind;
  }
}

/** A 1D move this large (percent) is a heat tile at its strongest colour. */
export const HEAT_CAP = 4;
/** Columns of a small heat grid: 6 divides evenly into rows of 1, 2 and 3 tiles. */
export const SMALL_GRID_COLUMNS = 6;
/** Up to this many tiles are laid out by `heatSpans`; more flow into as many columns as fit. */
export const SMALL_GRID_MAX = 5;

/**
 * Each tile's column span in a `SMALL_GRID_COLUMNS` grid, so 1-5 tiles fill the card in even
 * rows (1, 2, 3 across; 4 as 2+2; 5 as 3+2) rather than a lopsided run of narrow tiles. Null for
 * more, where the grid auto-fills.
 *
 * @param {number} count
 * @returns {number[] | null}
 */
export function heatSpans(count) {
  if (count < 1 || count > SMALL_GRID_MAX) return null;
  const rows = count <= 3 ? [count] : [Math.ceil(count / 2), Math.floor(count / 2)];
  return rows.flatMap((size) => Array(size).fill(SMALL_GRID_COLUMNS / size));
}
