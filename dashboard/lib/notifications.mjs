/**
 * What the notification bell and feed say about an event.
 *
 * Kept free of React and of the Supabase client so the wording, the unread
 * rule and the day grouping can be tested directly (see the .test.mjs beside
 * this). A kind this file does not know still renders -- by its name -- so a
 * worker can start writing a new kind before the dashboard learns its wording.
 */

import { eventLabel, impactTone } from "./announcements.mjs";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** The exchange's wall clock, for grouping events into its days. */
export const MARKET_TIME_ZONE = { NSE: "Asia/Kolkata", US: "America/New_York" };

export const EVENT_KINDS = [
  { value: "results", label: "Results" },
  { value: "transcript", label: "Transcripts" },
  { value: "announcement", label: "Announcements" },
];

/**
 * "Sep 2026" for a quarter-end date. Read from the string, not through Date:
 * `new Date("2026-09-30")` is midnight UTC, which is still the 29th in New
 * York and would label a September quarter correctly only by luck.
 */
export function quarterLabel(value) {
  const match = /^(\d{4})-(\d{2})-\d{2}/.exec(String(value ?? ""));
  if (!match) return null;
  const month = MONTHS[Number(match[2]) - 1];
  return month ? `${month} ${match[1]}` : null;
}

/**
 * Title, one line of detail, and the stock-page tab the event points at.
 *
 * A US result is "published", not "filed": there is no filing index for that
 * market, so what was observed is the vendor's statements gaining the quarter.
 */
export function describeEvent(event) {
  const detail = event?.detail ?? {};
  if (event?.kind === "results") {
    const quarter = quarterLabel(detail.period ?? event.event_key);
    return {
      title: detail.source === "vendor" ? "Results published" : "Results filed",
      summary: quarter ? `Quarter ended ${quarter}` : null,
      tab: "financials",
    };
  }
  if (event?.kind === "transcript") {
    const quarter = quarterLabel(detail.quarter);
    return {
      title: "Earnings call transcript",
      summary: quarter ? `${quarter} quarter` : null,
      tab: null,
    };
  }
  if (event?.kind === "announcement") {
    return {
      title: eventLabel(detail),
      summary: detail.summary || null,
      tab: "announcements",
      tone: impactTone(detail.impact),
    };
  }
  // A level the viewer set on a watched stock (lib/watchlist-news.mjs alertEvents).
  if (event?.kind === "price") {
    return { title: `${detail.side === "above" ? "Rose above" : "Fell below"} ${detail.level}`, summary: "Your price alert", tab: null };
  }
  const kind = String(event?.kind ?? "event").replace(/_/g, " ");
  return { title: kind.charAt(0).toUpperCase() + kind.slice(1), summary: null, tab: null };
}

/**
 * New since the viewer last opened the feed. Measured on when the event was
 * recorded, not when it happened: a filing found a day late is still new to
 * the reader. A viewer who has never opened the feed has read nothing.
 */
export function isUnread(event, seenAt) {
  if (!seenAt) return true;
  const detected = Date.parse(event?.detected_at ?? "");
  const seen = Date.parse(seenAt);
  if (Number.isNaN(detected) || Number.isNaN(seen)) return false;
  return detected > seen;
}

/** The badge holds one glyph's width: past nine it says so rather than growing. */
export function badgeText(count) {
  if (!Number.isFinite(count) || count <= 0) return null;
  return count > 9 ? "9+" : String(count);
}

const UNREAD_PREFIX = /^\(\d+\+?\) /;

/**
 * The browser tab's title with the unread count in front, "(3) Notifications · Cupel",
 * so a result reaches a reader who is in another tab. An earlier count is replaced,
 * never stacked; none leaves the bare title.
 */
export function titleWithUnread(title, count) {
  const bare = String(title ?? "").replace(UNREAD_PREFIX, "");
  const badge = badgeText(count);
  return badge ? `(${badge}) ${bare}` : bare;
}

/**
 * `title` behind the unread count `current` already carries. A page that holds its own title must
 * keep the bell's count: both watch the head, and dropping it has each rewrite the other for ever.
 */
export function retitled(current, title) {
  return (UNREAD_PREFIX.exec(String(current ?? ""))?.[0] ?? "") + title;
}

function parts(value, timeZone, options) {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return null;
  return new Intl.DateTimeFormat("en-GB", { timeZone, ...options }).formatToParts(parsed);
}

function part(list, type) {
  return list?.find((item) => item.type === type)?.value ?? "";
}

/** "22:07" on the exchange's clock. Deterministic, so safe to server-render. */
export function eventTime(value, timeZone) {
  const list = parts(value, timeZone, { hour: "2-digit", minute: "2-digit", hour12: false });
  return list ? `${part(list, "hour")}:${part(list, "minute")}` : null;
}

function dayKey(value, timeZone) {
  const list = parts(value, timeZone, { year: "numeric", month: "2-digit", day: "2-digit" });
  return list ? `${part(list, "year")}-${part(list, "month")}-${part(list, "day")}` : null;
}

/**
 * Events grouped by the exchange's calendar day, newest day first, in the
 * order given within a day. `today` is an instant; it only decides which
 * groups are labelled Today and Yesterday.
 *
 * @template {{ occurred_at: string }} T
 * @param {T[]} events
 * @param {string} timeZone
 * @param {Date} [today]
 * @returns {{ key: string, label: string, events: T[] }[]}
 */
export function groupByDay(events, timeZone, today = new Date()) {
  const todayKey = dayKey(today, timeZone);
  const yesterdayKey = dayKey(new Date(new Date(today).getTime() - 86_400_000), timeZone);
  const groups = new Map();
  for (const event of events) {
    const key = dayKey(event.occurred_at, timeZone);
    if (!key) continue;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(event);
  }
  return [...groups.entries()]
    .sort(([a], [b]) => (a < b ? 1 : -1))
    .map(([key, items]) => ({
      key,
      label:
        key === todayKey
          ? "Today"
          : key === yesterdayKey
            ? "Yesterday"
            : `${Number(key.slice(8))} ${MONTHS[Number(key.slice(5, 7)) - 1]} ${key.slice(0, 4)}`,
      events: items,
    }));
}

/**
 * One line per stock, kind and what it says: a call recorded twice (the
 * recording, then the filed transcript) reads as one event. Keeps the first,
 * which is the newest in a feed ordered newest first.
 *
 * @template {{ symbol: string, kind: string, detail?: object, event_key?: string }} E
 * @param {E[]} events
 * @returns {E[]}
 */
export function dedupeEvents(events) {
  const seen = new Set();
  return events.filter((event) => {
    const { title, summary } = describeEvent(event);
    const line = `${event.symbol}|${event.kind}|${title}|${summary}`;
    if (seen.has(line)) return false;
    seen.add(line);
    return true;
  });
}

/**
 * One entry per stock, newest event first: a company with a transcript and a
 * result is one row with two chips, not two rows. Order follows each stock's
 * newest event.
 *
 * @template {{ symbol: string, company?: string | null }} E
 * @param {E[]} events newest first
 * @returns {{ symbol: string, company: string | null, events: E[] }[]}
 */
export function groupBySymbol(events) {
  const groups = new Map();
  for (const event of events) {
    const group = groups.get(event.symbol) ?? { symbol: event.symbol, company: event.company ?? null, events: [] };
    group.events.push(event);
    groups.set(event.symbol, group);
  }
  return [...groups.values()];
}

/**
 * Kinds announced only for watched stocks: the whole market makes dozens of
 * positive and negative announcements a day, which would bury its results.
 */
export const WATCHED_ONLY_KINDS = ["announcement"];

/**
 * The kinds a read leaves out: in the whole market's scope (no symbols), the
 * watched-only kinds, unless the reader asked for one of them by name.
 * @param {string[] | null | undefined} symbols
 * @param {string[] | undefined} kinds
 * @returns {string[]}
 */
export function excludedKinds(symbols, kinds = []) {
  if (symbols) return [];
  return WATCHED_ONLY_KINDS.filter((kind) => !kinds.includes(kind));
}

/** Events of both kinds of read, the feed's and the viewer's alerts, in one order. */
export function newestFirst(events) {
  return [...events].sort((a, b) => Date.parse(b.occurred_at) - Date.parse(a.occurred_at));
}

/** Events in the header's bell. */
export const BELL_EVENTS = 8;

/**
 * What the header's bell shows: the newest events and the unread count, both in the
 * viewer's watchlists when they have any, the whole market otherwise. The reads are
 * the caller's (lib/notifications.ts on the server, lib/bell-reads.ts in the browser).
 *
 * @param {{ seenAt: () => Promise<string | null>, watched: () => Promise<string[]>,
 *   events: (query: { symbols: string[] | null, limit: number }) => Promise<any[]>,
 *   unread: (seenAt: string | null, symbols: string[] | null) => Promise<number>,
 *   alerts: () => Promise<any[]> }} reads `alerts` are the viewer's own, read with what they watch.
 */
export async function bellState(reads) {
  const [seenAt, watched, alerts] = await Promise.all([reads.seenAt(), reads.watched(), reads.alerts()]);
  const symbols = watched.length ? watched : null;
  const [events, unread] = await Promise.all([reads.events({ symbols, limit: BELL_EVENTS }), reads.unread(seenAt, symbols)]);
  return {
    events: newestFirst([...alerts, ...dedupeEvents(events)]).slice(0, BELL_EVENTS),
    unread: unread + alerts.filter((event) => isUnread(event, seenAt)).length,
    seenAt,
    watching: symbols !== null,
  };
}
