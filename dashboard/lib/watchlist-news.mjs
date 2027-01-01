/**
 * What a watchlist says about its stocks: the price alerts they reached, what was filed, and
 * which reads a page still needs. Pure, so `node --test` runs it.
 *
 * @typedef {{ at: string, side: "above" | "below", level: number }} AlertHit
 * @typedef {{ note: string | null, above: number | null, below: number | null, hit: AlertHit | null }} Mark
 */

import { eventLabel, filingLink, impactTone, onceEach } from "./announcements.mjs";
import { addDays } from "./home.mjs";
import { describeEvent } from "./notifications.mjs";
import { eventsFromRows } from "./upcoming.mjs";
import { marketDay } from "./watchlist-index.mjs";

/** News older than this is history: the stock page has it. */
export const NEWS_DAYS = 60;
/** An alert that was reached stays in the bell this long. */
const HIT_DAYS = 30;
const DAY_MS = 86_400_000;

const number = (value) => (value === null || value === undefined ? null : Number(value));

/**
 * What the viewer wrote on a stock, from its `watchlist_items` row, or null when nothing. The
 * alert columns are absent until storage/watchlist_alerts_schema.sql is applied.
 *
 * @returns {Mark | null}
 */
export function markOf(item) {
  const hit = item.alert_hit_at ? { at: item.alert_hit_at, side: item.alert_hit_side, level: Number(item.alert_hit_level) } : null;
  const mark = { note: item.note || null, above: number(item.alert_above), below: number(item.alert_below), hit };
  return mark.note || mark.above || mark.below || hit ? mark : null;
}

/**
 * Why an alert cannot be set, or null: a level the price is already past would fire at the next
 * quote and say nothing.
 *
 * @param {"above" | "below"} side
 * @param {number | null} level
 * @param {number | null} price
 */
export function alertProblem(side, level, price) {
  if (level === null) return null;
  if (!Number.isFinite(level) || level <= 0) return "Enter a price above zero";
  if (price === null) return null;
  if (side === "above" && level <= price) return "Already above this price";
  if (side === "below" && level >= price) return "Already below this price";
  return null;
}

/**
 * The alerts reached lately as the bell's events, newest first. One stock and level on two lists
 * is one event.
 *
 * @param {{ marks: Record<string, Mark> }[]} lists
 * @param {{ currencySymbol: string, locale: string }} market
 */
export function alertEvents(lists, market, now = Date.now()) {
  const events = new Map();
  for (const list of lists) {
    for (const [symbol, { hit }] of Object.entries(list.marks)) {
      if (!hit || now - Date.parse(hit.at) > HIT_DAYS * DAY_MS) continue;
      const level = `${market.currencySymbol}${hit.level.toLocaleString(market.locale)}`;
      events.set(`${symbol}|${hit.side}|${hit.level}`, { symbol, company: null, kind: "price", event_key: hit.at, occurred_at: hit.at, detected_at: hit.at, detail: { side: hit.side, level } });
    }
  }
  return [...events.values()]
    .sort((a, b) => b.occurred_at.localeCompare(a.occurred_at))
    // Below zero: an id of `market_events` is never.
    .map((event, at) => ({ id: -1 - at, ...event }));
}

/** Whether a stock broke into Stage 3 or 4 on or after the day it was added: a break before it was known. */
export function brokeSince(row, addedOn) {
  return Boolean(row?.breakdown_date && row.breakdown_date >= addedOn);
}

/**
 * A list's news, newest first: filings with an impact, results and call transcripts, stage breaks
 * and alerts reached.
 *
 * @param {{
 *   symbols: string[], today: string, timeZone: string,
 *   announcements: any[], events: any[],
 *   rows: Record<string, any>, addedOn: Record<string, string>,
 * }} input
 * @returns {{ key: string, symbol: string, day: string, tone: string | null, label: string, text: string | null, href: string | null }[]}
 */
export function listNews({ symbols, today, timeZone, announcements, events, rows, addedOn }) {
  const since = addDays(today, -NEWS_DAYS);
  const mine = new Set(symbols);
  const filed = onceEach(announcements.filter((row) => mine.has(row.symbol))).map((row) => ({
    key: `a:${row.symbol}:${row.announced_at}:${row.event ?? row.category}`,
    symbol: row.symbol,
    day: marketDay(row.announced_at, timeZone),
    tone: impactTone(row.direction),
    label: eventLabel(row),
    text: row.title,
    href: filingLink(row.symbol, row.url),
  }));
  const told = events
    .filter((event) => mine.has(event.symbol))
    .map((event) => {
      const { title, summary } = describeEvent(event);
      return { key: `e:${event.id}`, symbol: event.symbol, day: marketDay(event.occurred_at, timeZone), tone: event.kind === "price" ? "caution" : null, label: title, text: summary, href: null };
    });
  const stages = symbols
    .filter((symbol) => brokeSince(rows[symbol], addedOn[symbol]))
    .map((symbol) => ({
      key: `s:${symbol}`,
      symbol,
      day: rows[symbol].breakdown_date,
      tone: "caution",
      label: `Entered ${rows[symbol].stage}`,
      text: rows[symbol].breakdown_from ? `From ${rows[symbol].breakdown_from}` : null,
      href: null,
    }));
  return [...filed, ...told, ...stages].filter((item) => item.day >= since).sort((a, b) => b.day.localeCompare(a.day));
}

/** The list's coming results and calls, soonest first, from the `upcoming` object's rows. */
export function listUpcoming(upcoming, symbols, today) {
  const mine = new Set(symbols);
  const rows = upcoming.filter((row) => mine.has(row.symbol));
  return [["results", "Results due"], ["call", "Earnings call"]]
    .flatMap(([kind, label]) =>
      eventsFromRows(rows, kind, today).map((event) => ({ key: `u:${kind}:${event.symbol}`, symbol: event.symbol, day: event.event_date, tone: null, label, text: null, href: null })),
    )
    .sort((a, b) => a.day.localeCompare(b.day));
}

/**
 * The symbols a page must still read: those it holds no value for under this stamp (a run, a time
 * slot). A value kept from another stamp does not count; a stock known to have none (null) does.
 *
 * @param {{ stamp: string, values: Record<string, unknown> } | null | undefined} held
 * @param {string} stamp
 * @param {string[]} symbols
 */
export function missingFrom(held, stamp, symbols) {
  return held?.stamp === stamp ? symbols.filter((symbol) => !(symbol in held.values)) : symbols;
}

/**
 * The symbols to read at once: every list's, so switching lists asks for nothing, unless that is
 * more than one query takes; then the shown list's alone.
 */
export function readScope(lists, selected, most) {
  const all = [...new Set(lists.flatMap((list) => list.symbols))].sort();
  return all.length <= most ? all : selected;
}
