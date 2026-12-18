// The Market tab's Announcements page: one row per company, with the events it filed in
// the window. Read from live/NSE/announcements.json (workers/announcements.py), so only
// the announcements that read as good or bad news are here. Pure, so node --test can check it.

import { ANNOUNCEMENT_IMPACTS, eventLabel, filingLink, impactTone } from "./announcements.mjs";

/** The kinds the page offers: the Home card's two, both, and every announcement ("all"). */
export const DIGEST_KINDS = [
  ...ANNOUNCEMENT_IMPACTS.map(({ value, short }) => ({ value, label: short })),
  { value: "both", label: "Both" },
  { value: "all", label: "All" },
];

/**
 * The kind a link opens the page on (`?kind=neg`, from the Home card); "both" when it names none.
 * @param {string | null | undefined} search the page's query string
 * @returns {string}
 */
export function digestKindFrom(search) {
  const kind = new URLSearchParams(search ?? "").get("kind") ?? "";
  return DIGEST_KINDS.some((option) => option.value === kind) ? kind : "both";
}

/** "All" reads the day objects, which keep 30 days (workers.announcements.DAY_OBJECT_DAYS). */
export const ALL_KIND_DAYS = 30;

/** How far back the page looks; the object keeps 90 days. */
export const DIGEST_WINDOWS = [
  { value: 1, label: "1D" },
  { value: 7, label: "7D" },
  { value: 30, label: "30D" },
  { value: 90, label: "90D" },
];

/** The indices the page filters by (index-members/NSE/symbols.json slugs). */
export const DIGEST_INDICES = [
  { value: "nifty-50", label: "Nifty 50" },
  { value: "nifty-100", label: "Nifty 100" },
  { value: "nifty-200", label: "Nifty 200" },
  { value: "nifty-500", label: "Nifty 500" },
  { value: "nifty-midcap-150", label: "Nifty Midcap 150" },
  { value: "nifty-smallcap-250", label: "Nifty Smallcap 250" },
  { value: "nifty-microcap-250", label: "Nifty Microcap 250" },
];

/**
 * The windows a kind can use, and the window a kind change keeps: "All" stops at 30 days.
 * @param {string} kind
 * @param {number} days
 */
export function digestWindows(kind, days) {
  const windows = kind === "all" ? DIGEST_WINDOWS.filter((w) => w.value <= ALL_KIND_DAYS) : DIGEST_WINDOWS;
  return { windows, days: windows.some((w) => w.value === days) ? days : windows.at(-1).value };
}

export const DIGEST_SORTS = [
  { value: "latest", label: "Latest" },
  { value: "count", label: "Most filings" },
];

/**
 * The events the page can filter by: every event filed in the window, under its
 * kind's heading, most filed first. Counted over the window alone, so an event stays
 * offered while the other filters change.
 * @param {Row[]} rows
 * @param {{days?: number, kind?: string, now?: Date}} options
 * @returns {{tone: "positive" | "negative" | "neutral", label: string, events: {label: string, count: number}[]}[]}
 */
export function digestEvents(rows, { days = 7, kind = "both", now = new Date() } = {}) {
  const since = now.getTime() - days * 864e5;
  const counts = { positive: new Map(), negative: new Map(), neutral: new Map() };
  for (const row of rows ?? []) {
    const tone = impactTone(row.direction) ?? "neutral";
    if (!row.symbol || Date.parse(row.announced_at) < since) continue;
    const label = eventLabel(row);
    counts[tone].set(label, (counts[tone].get(label) ?? 0) + 1);
  }
  const kinds = [
    ...ANNOUNCEMENT_IMPACTS.map(({ direction, short }) => ({ tone: direction > 0 ? "positive" : "negative", label: short })),
    // Filings with no impact are only in the "All" kind's rows.
    ...(kind === "all" ? [{ tone: "neutral", label: "Other filings" }] : []),
  ];
  return kinds
    .map(({ tone, label }) => {
      const events = [...counts[tone]].map(([event, count]) => ({ label: event, count }));
      return { tone, label, events: events.sort((a, b) => b.count - a.count || a.label.localeCompare(b.label)) };
    })
    .filter((kind) => kind.events.length);
}

/**
 * @typedef {{symbol: string, seq_id?: string, announced_at: string, category: string, direction: number, event?: string | null, title?: string, url?: string | null}} Row
 * @typedef {{
 *   kind?: string, days?: number, event?: string, query?: string, sort?: string,
 *   watched?: string[] | null, sectorOf?: Record<string, string> | null, sector?: string,
 *   indicesOf?: Record<string, string[]> | null, index?: string,
 *   factsOf?: Record<string, {company: string | null, industry?: string | null, logo?: string | null}>, now?: Date,
 * }} Options
 * @typedef {{key: string, date: string, event: string, tone: "positive" | "negative" | null, title: string, url: string | null}} Filing
 * @typedef {{
 *   symbol: string, company: string | null, logo: string | null, filings: Filing[], count: number, latest: string,
 *   events: {label: string, tone: "positive" | "negative" | null, count: number}[],
 * }} Company
 */

/**
 * The companies to show, each with its filings in the window (newest first), its
 * events counted, and its count. A sector or index filter with its map not read
 * yet keeps nothing rather than everything, so the table never shows a list the
 * filter has not been applied to.
 * @param {Row[]} rows
 * @param {Options} options
 * @returns {Company[]}
 */
export function digest(rows, options = {}) {
  const { kind = "both", days = 7, event: only = "", query = "", sort = "latest", now = new Date() } = options;
  const since = now.getTime() - days * 864e5;
  const watching = options.watched ? new Set(options.watched) : null;
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const factsOf = options.factsOf ?? {};
  const companies = new Map();
  for (const row of rows ?? []) {
    const tone = impactTone(row.direction);
    if ((!tone && kind !== "all") || !row.symbol || Date.parse(row.announced_at) < since) continue;
    if (kind !== "both" && kind !== "all" && tone !== (kind === "pos" ? "positive" : "negative")) continue;
    if (watching && !watching.has(row.symbol)) continue;
    if (options.sector && options.sectorOf?.[row.symbol] !== options.sector) continue;
    if (options.index && !options.indicesOf?.[row.symbol]?.includes(options.index)) continue;
    const event = eventLabel(row);
    if (only && event !== only) continue;
    const { company = null, logo = null } = factsOf[row.symbol] ?? {};
    if (words.length) {
      const text = `${row.symbol} ${company ?? ""} ${event} ${row.title ?? ""}`.toLowerCase();
      if (!words.every((word) => text.includes(word))) continue;
    }
    const filing = {
      // A day object leaves out an id that is the link (workers.announcements.day_row).
      key: row.seq_id ?? row.url,
      date: row.announced_at,
      event,
      tone,
      title: row.title ?? "",
      url: filingLink(row.symbol, row.url),
    };
    const entry = companies.get(row.symbol) ?? { symbol: row.symbol, company, logo, filings: [] };
    entry.filings.push(filing);
    companies.set(row.symbol, entry);
  }
  const list = [...companies.values()].map((entry) => {
    entry.filings.sort((a, b) => b.date.localeCompare(a.date));
    const events = new Map();
    for (const filing of entry.filings) {
      const held = events.get(filing.event) ?? { label: filing.event, tone: filing.tone, count: 0 };
      held.count += 1;
      events.set(filing.event, held);
    }
    return { ...entry, count: entry.filings.length, latest: entry.filings[0].date, events: [...events.values()] };
  });
  const byLatest = (a, b) => b.latest.localeCompare(a.latest) || a.symbol.localeCompare(b.symbol);
  return list.sort(sort === "latest" ? byLatest : (a, b) => b.count - a.count || byLatest(a, b));
}

/**
 * The facts object (facts/{market}/latest.json: fields plus rows of arrays) as symbol
 * to its company name, industry and logo domain.
 * @param {{fields?: string[], rows?: unknown[][]} | null | undefined} facts
 * @returns {Record<string, {company: string | null, industry: string | null, logo: string | null}>}
 */
export function factsBySymbol(facts) {
  const at = (name) => facts?.fields?.indexOf(name) ?? -1;
  const [symbol, company, industry, logo] = [at("symbol"), at("company"), at("industry"), at("logo_domain")];
  if (symbol < 0) return {};
  return Object.fromEntries(
    (facts?.rows ?? []).map((row) => [row[symbol], { company: row[company] ?? null, industry: row[industry] ?? null, logo: row[logo] ?? null }]),
  );
}

/**
 * The chip text for one event: its name, and how many times when more than once.
 * @param {{label: string, count: number}} event
 */
export function eventChip(event) {
  return event.count > 1 ? `${event.label} ×${event.count}` : event.label;
}

// NSE's session ends at 15:30 IST; a filing after it is news for the next session.
const CLOSE_MINUTES_IST = 15 * 60 + 30;
const IST_MS = 330 * 60e3;

/**
 * The India dates whose day objects cover the last `days` × 24 h, newest first: today back to
 * the date the window starts on, so 1D is today and yesterday.
 * @param {number} days
 * @param {Date} [now]
 */
export function windowDates(days, now = new Date()) {
  return Array.from({ length: days + 1 }, (_, back) => new Date(now.getTime() + IST_MS - back * 864e5).toISOString().slice(0, 10));
}

/**
 * The stock's move from the last close before a filing could move it to its latest
 * close: a filing after the session's close is measured from that day's close, one
 * during or before the session from the previous session's. Null with no close on
 * either side.
 * @param {{time: string, close: number}[]} points ascending daily closes
 * @param {string} filedAt the first filing's time (ISO)
 */
export function moveSince(points, filedAt) {
  const at = baseIndex(points, filedAt);
  const base = points?.[at];
  const last = points?.at(-1);
  if (at < 0 || base === last || !(base.close > 0)) return null;
  return (last.close / base.close - 1) * 100;
}

/**
 * The index of the last close before a filing could move the price (as `moveSince`
 * measures from), or -1 when there is none.
 * @param {{time: string, close: number}[]} points ascending daily closes
 * @param {string} filedAt ISO time
 */
export function baseIndex(points, filedAt) {
  const ist = new Date(Date.parse(filedAt) + IST_MS);
  if (!points?.length || Number.isNaN(ist.getTime())) return -1;
  const day = ist.toISOString().slice(0, 10);
  const afterClose = ist.getUTCHours() * 60 + ist.getUTCMinutes() >= CLOSE_MINUTES_IST;
  return points.findLastIndex((point) => (afterClose ? point.time <= day : point.time < day));
}
