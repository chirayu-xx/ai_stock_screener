/**
 * The Indices page's charts: every index's closes in one object per market
 * (`index-lines`, workers/index_bars.py put_lines) and today's line of each
 * (`index-days` and `intraday`, workers/live_quotes.py). Pure, so `node --test` runs it.
 *
 * @typedef {{ t: number, v: number }} LinePoint  t: epoch ms
 * @typedef {{ name: string, slug: string, group: string | null, headline: number | null, points: LinePoint[] }} IndexLine
 * @typedef {{ indices: { name: string, slug: string, group: string | null, headline: number | null }[], d: string[], c: Record<string, (number | null)[]> }} LinesObject
 */

import { pctChange } from "./home-market.mjs";
import { dayBase, minutes } from "./intraday.mjs";
import { RANGES, rangeStart } from "./market-breadth.mjs";

const DAY_MS = 86_400_000;

/** The page's ranges: today, then the Breadth page's. */
export const LINE_RANGES = ["1D", ...RANGES.map((range) => range.label)];

/** Ranges past the year `index-lines` holds, drawn once `index-lines-long` is in. */
export const LONG_RANGES = ["3Y", "5Y", "Max"];

/** @param {LinesObject | null | undefined} body @returns {IndexLine[]} */
export function decodeLines(body) {
  if (!body?.indices || !body.d || !body.c) return [];
  const times = body.d.map((day) => Date.parse(day));
  return body.indices.map((index) => {
    const points = [];
    let level = 0;
    (body.c[index.slug] ?? []).forEach((step, at) => {
      if (step === null) return;
      level += step;
      points.push({ t: times[at], v: level / 100 });
    });
    return { ...index, points };
  });
}

/** The weekly closes before a year of daily ones, then the daily ones. */
export function withLongPoints(daily, weekly) {
  if (!weekly?.length || !daily.length) return daily;
  return [...weekly.filter((point) => point.t < daily[0].t), ...daily];
}

/**
 * The closes with the live level on the end, when its session is after the last close.
 *
 * @param {LinePoint[]} points
 * @param {{ price: number, session: string } | null | undefined} quote
 */
export function withQuotePoint(points, quote) {
  const t = quote ? Date.parse(quote.session) : NaN;
  const last = points.at(-1);
  return quote && last && t > last.t ? [...points, { t, v: quote.price }] : points;
}

/**
 * What a chart draws: the range picked, or the past month where today has no line, as Home's
 * tiles do (`drawn` says which, so the chart is labelled). Nothing while today's is still being read.
 *
 * @param {LinePoint[]} points closes, then any live level
 * @param {string} range one of LINE_RANGES
 * @param {LinePoint[] | null | undefined} today undefined while it is being read
 * @returns {{ points: LinePoint[], drawn: string }}
 */
export function drawnLine(points, range, today) {
  if (range !== "1D") return { points: rangeLine(points, range).points, drawn: range };
  if (today || today === undefined) return { points: today ?? [], drawn: range };
  return { points: rangeLine(points, "1M").points, drawn: "1M" };
}

/**
 * One index's line over a range of days and its change across it. The change runs from the
 * first close on or after the range's start, as the index page's own chart counts it, and is
 * null when the index is younger than the range: a missing change is not a zero.
 *
 * @param {LinePoint[]} points closes, then any live level
 * @param {string} range one of LINE_RANGES but "1D"
 * @returns {{ points: LinePoint[], change: number | null }}
 */
export function rangeLine(points, range) {
  const last = points.at(-1);
  const entry = RANGES.find((item) => item.label === range);
  if (!last || !entry) return { points: [], change: null };
  const start = rangeStart(new Date(last.t).toISOString().slice(0, 10), entry.months ?? null, entry.days ?? null);
  const from = start ? Date.parse(start) : points[0].t;
  const shown = points.filter((point) => point.t >= from);
  // Ten days covers the longest holiday run and the week a weekly close can lag.
  const young = shown[0].t - from > 10 * DAY_MS;
  return { points: shown, change: young || shown.length < 2 ? null : pctChange(shown[0].v, last.v) };
}

/**
 * The last session's change: the quote's while the last level is the quote's, else close on close.
 * Once the evening's official close is in, the last quote is a few minutes older than it: its change
 * beside that close was wrong (Nifty Smallcap 250, 28 Dec 2026: -0.37% by 17,822.85, which is -0.29%).
 *
 * @param {LinePoint[]} points
 * @param {{ session: string, change_pct: number | null } | null | undefined} quote
 * @returns {number | null}
 */
export function dayChange(points, quote) {
  const last = points.at(-1);
  const session = quote && last ? Date.parse(quote.session) : NaN;
  if (quote && quote.change_pct !== null && (session > last?.t || (session === last?.t && quote.price === last.v))) return quote.change_pct;
  return points.length > 1 ? pctChange(points.at(-2).v, last.v) : null;
}

/**
 * Today's line of each index: the vendor's five-minute one (`intraday`, by name) where there is
 * one, else a level a quote run (`index-days`, by slug). Null for an index with neither, and
 * for an object older than the last close.
 *
 * @param {{ session?: string, rows?: { name: string, points: [number, number][] }[] } | null} intraday
 * @param {{ session?: string, t?: number[], c?: Record<string, (number | null)[]> } | null} days
 * @returns {(index: { name: string, slug: string, points: LinePoint[] }) => LinePoint[] | null}
 */
export function dayLines(intraday, days) {
  const named = new Map((intraday?.rows ?? []).map((row) => [row.name, row.points]));
  const current = (object, index) => object?.session && Date.parse(object.session) >= (index.points.at(-1)?.t ?? 0);
  return (index) => {
    const vendor = current(intraday, index) ? named.get(index.name) : null;
    if (vendor?.length > 1) return vendor.map(([t, v]) => ({ t: t * 1000, v }));
    const levels = current(days, index) ? days.c?.[index.slug] : null;
    const points = (levels ?? []).flatMap((v, at) => (v === null ? [] : [{ t: days.t[at] * 1000, v }]));
    return points.length > 1 ? points : null;
  };
}

/**
 * The whole session a day's line is drawn across, so one at noon fills half its box.
 *
 * @param {LinePoint[]} points
 * @param {string} open "09:15"
 * @param {string} close
 * @returns {[number, number]}
 */
export function sessionDomain(points, open, close) {
  const start = points[0]?.t ?? 0;
  return [start, Math.max(start + minutes(open, close) * 60_000, points.at(-1)?.t ?? 0)];
}

/** An index's name in a list of NSE's: "Nifty Auto" is "Auto", "Nifty 50" and "Nifty500 Quality 50" stay whole. */
export function shortName(name) {
  return name.replace(/^nifty (?=[a-z])/i, "");
}

/**
 * A headline index on Home's tiles: its level and its day, week and month changes, by the rules
 * the Indices page counts its own with, so the two pages never print two figures for one index.
 * `monthLine` is the line `month` is measured over, so the two never disagree.
 *
 * @param {LinePoint[]} closes at least a month of them
 * @param {{ price: number, session: string, change_pct: number | null } | null | undefined} quote
 */
export function tileChanges(closes, quote) {
  const points = withQuotePoint(closes, quote);
  const { points: monthLine, change: month } = rangeLine(points, "1M");
  return { level: points.at(-1).v, day: dayChange(points, quote), week: rangeLine(points, "1W").change, month, monthLine };
}

/** Highest change first, an index with none last; equals keep their order. */
export function byChange(rows) {
  return [...rows].sort((a, b) => {
    if (a.change === null || b.change === null) return a.change === b.change ? 0 : a.change === null ? 1 : -1;
    return b.change - a.change;
  });
}

/**
 * What a headline index's chart draws (IndexSpark): today's line from the previous close, across the
 * whole session, or the past month's before today has one.
 *
 * @param {ReturnType<typeof tileChanges>} tile
 * @param {[number, number][] | null | undefined} today the session's [epoch seconds, level]
 * @param {{ sessionOpen: string, sessionClose: string }} market
 * @returns {{ points: LinePoint[], base: number | null, drawn: string, domain?: [number, number] }}
 */
export function tileLine({ level, day, monthLine }, today, market) {
  if (!today || today.length < 2) return { points: monthLine, base: monthLine[0]?.v ?? null, drawn: "1M" };
  const points = today.map(([t, v]) => ({ t: t * 1000, v }));
  return { points, base: dayBase(level, day), drawn: "1D", domain: sessionDomain(points, market.sessionOpen, market.sessionClose) };
}

/**
 * A line in a 100 x 100 box: x by time across `domain`, y between the line's extremes and
 * `base`, the level its change is measured from.
 *
 * @param {LinePoint[]} points
 * @param {{ base: number | null, domain?: [number, number] }} box
 */
export function lineGeometry(points, { base, domain }) {
  if (points.length < 2) return null;
  const [x0, x1] = domain ?? [points[0].t, points.at(-1).t];
  const levels = points.map((point) => point.v);
  const low = Math.min(...levels, base ?? Infinity);
  const high = Math.max(...levels, base ?? -Infinity);
  const x = (t) => ((t - x0) / (x1 - x0 || 1)) * 100;
  const y = (v) => 4 + (1 - (v - low) / (high - low || 1)) * 92;
  const line = points.map((point) => `${x(point.t).toFixed(2)},${y(point.v).toFixed(2)}`).join(" ");
  return { line, x, y, low, high, x0, x1, last: [x(points.at(-1).t), y(points.at(-1).v)], baseY: base === null ? null : y(base) };
}

/**
 * At most about `most` points, evenly taken and always the last: a small box draws 250 as noise.
 *
 * @param {LinePoint[]} points
 * @param {number} most
 * @returns {LinePoint[]}
 */
export function thinned(points, most) {
  const step = Math.ceil(points.length / most);
  return step < 2 ? points : points.filter((_, at) => (points.length - 1 - at) % step === 0);
}

/** The point nearest to `ratio` (0-1) across the geometry's width. */
export function nearestPoint(points, { x0, x1 }, ratio) {
  const at = x0 + Math.min(1, Math.max(0, ratio)) * (x1 - x0);
  return points.reduce((best, point) => (Math.abs(point.t - at) < Math.abs(best.t - at) ? point : best), points[0]);
}
