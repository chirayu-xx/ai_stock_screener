/**
 * The stock page's Earnings calls tab's rules: a company's call highlights (workers/commitments.py publish_highlights,
 * `live/NSE/call-highlights/{SYMBOL}.json`) and the stock's move since each call's result.
 */

import { baseIndex, moveSince } from "./announcement-digest.mjs";

/** @typedef {{quote: string, caption: string, tag: string, tone?: "positive" | "negative" | "neutral"}} Highlight */
/** @typedef {{call_date: string, result_at: string | null, highlights: Highlight[]}} CallRow */

const DAY = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", timeZone: "Asia/Kolkata" });

/** "28 Jul", in India time, from a date or an instant. */
export function dayLabel(iso) {
  const time = Date.parse(iso);
  return Number.isNaN(time) ? "" : DAY.format(time);
}

/**
 * The sheet's calls with the one it was opened from selected. A call not read yet is put in, in date
 * order, with no highlights and `unread`: the sheet's figures always belong to the call the viewer opened,
 * never to another call shown in its place.
 * @param {CallRow[]} rows newest first
 * @param {string | null} callDate null opens on the newest call
 * @returns {{rows: (CallRow & {unread?: boolean})[], at: number}}
 */
export function openCall(rows, callDate) {
  if (!callDate) return { rows, at: 0 };
  const day = callDate.slice(0, 10);
  const found = rows.findIndex((row) => row.call_date === day);
  if (found >= 0) return { rows, at: found };
  const all = [...rows, { call_date: day, result_at: null, highlights: [], unread: true }];
  all.sort((a, b) => b.call_date.localeCompare(a.call_date));
  return { rows: all, at: all.findIndex((row) => row.call_date === day) };
}

/**
 * The stock's moves around one call: since its result, on the result's first session, and since the
 * call itself (held after the close: most are). Each null when the closes cannot measure it.
 * @param {{time: string, close: number}[]} points ascending daily closes
 * @param {CallRow} call
 */
export function callMoves(points, call) {
  const sinceCall = moveSince(points, `${call.call_date}T12:30:00Z`);
  if (!call.result_at) return { sinceResult: null, resultDay: null, sinceCall };
  const at = baseIndex(points, call.result_at);
  const base = points?.[at];
  const next = points?.[at + 1];
  return {
    sinceResult: moveSince(points, call.result_at),
    resultDay: at >= 0 && next && base.close > 0 ? (next.close / base.close - 1) * 100 : null,
    sinceCall,
  };
}

/** The sheet's key figure: the move since the result, else since the call, with what it is measured from. */
export function headline(call, moves) {
  if (call.result_at && moves.sinceResult !== null) {
    return { value: moves.sinceResult, label: `since ${dayLabel(call.result_at)} result` };
  }
  return { value: moves.sinceCall, label: `since ${dayLabel(call.call_date)} call` };
}

/** Each topic and how many highlights carry it, most first; ties keep the call's own order. */
export function topicCounts(highlights) {
  const counts = new Map();
  for (const item of highlights) counts.set(item.tag, (counts.get(item.tag) ?? 0) + 1);
  return [...counts].map(([tag, count]) => ({ tag, count })).sort((a, b) => b.count - a.count);
}

/** How many highlights read positive and negative; a highlight with no tone counts as neither. */
export function toneCounts(highlights) {
  return {
    positive: highlights.filter((item) => item.tone === "positive").length,
    negative: highlights.filter((item) => item.tone === "negative").length,
  };
}

/** One topic's highlights (every topic when `tag` is null), call by call, newest first; a call with none is left out. */
export function topicThread(rows, tag) {
  return rows
    .map((row) => ({ ...row, highlights: row.highlights.filter((item) => tag === null || item.tag === tag) }))
    .filter((row) => row.highlights.length);
}

/** The stock page's tab key; a Concalls row links to it on its own call. */
export const CALLS_TAB = "calls";

/** The query that opens the stock page's Earnings calls tab on one call. */
export function callsTabQuery(callDate) {
  return `?tab=${CALLS_TAB}&call=${callDate.slice(0, 10)}`;
}

/**
 * The call the Overview's Latest call sheet opens in the Earnings calls tab, or null when it has
 * nowhere to go (no tab outside NSE, or a call with no date).
 */
export function readableCall(marketCode, callDate) {
  return marketCode === "NSE" && callDate ? callDate.slice(0, 10) : null;
}

/** The call a link asked the tab to open on (`?call=YYYY-MM-DD`), or null for the newest. */
export function linkedCall(search) {
  const day = new URLSearchParams(search).get("call") ?? "";
  return /^\d{4}-\d{2}-\d{2}$/.test(day) ? day : null;
}
