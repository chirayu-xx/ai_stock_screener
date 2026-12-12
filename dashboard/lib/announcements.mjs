// Announcements as stored by workers/announcements.py: the stock page's tab (by
// category, searchable), the screener's impact filter, the Home card and the bell.
// Pure, so node --test can check it.

/**
 * Tab order and names. The ids are screener.announcements.CATEGORIES less
 * "routine" (never stored); tests/test_announcements.py keeps the two equal.
 */
export const ANNOUNCEMENT_CATEGORIES = [
  { id: "orders", label: "Orders" },
  { id: "capacity", label: "Capacity" },
  { id: "approvals", label: "Approvals & launches" },
  { id: "deals", label: "M&A" },
  { id: "tie_ups", label: "Tie-ups" },
  { id: "fund_raise", label: "Fund raise" },
  { id: "payouts", label: "Dividend & buyback" },
  { id: "results", label: "Results" },
  { id: "calls", label: "Calls & meets" },
  { id: "rating", label: "Credit rating" },
  { id: "management", label: "Management" },
  { id: "pledge", label: "Pledge" },
  { id: "insider", label: "Insider & promoter" },
  { id: "legal", label: "Legal & regulatory" },
  { id: "disruption", label: "Disruption" },
  { id: "governance", label: "Governance" },
  { id: "other", label: "Other" },
];

const LABELS = new Map(ANNOUNCEMENT_CATEGORIES.map((category) => [category.id, category.label]));

/** A category's name; one the dashboard does not know reads as Other. */
export function categoryLabel(id) {
  return LABELS.get(id) ?? "Other";
}

/** The stored direction as the impact shown: 1 positive, -1 negative, else none. */
export const ANNOUNCEMENT_IMPACTS = [
  { value: "pos", label: "Positive", direction: 1 },
  { value: "neg", label: "Negative", direction: -1 },
];

/** @param {number | string | null | undefined} direction */
export function impactOf(direction) {
  return ANNOUNCEMENT_IMPACTS.find((impact) => impact.direction === Number(direction)) ?? null;
}

/** How far back the screener's filter looks; the table keeps 180 days. */
export const ANNOUNCEMENT_WINDOWS = [
  { value: 1, label: "1 day" },
  { value: 7, label: "7 days" },
  { value: 30, label: "30 days" },
  { value: 90, label: "90 days" },
];
export const DEFAULT_ANNOUNCEMENT_DAYS = 7;

/** A window from the URL, or the default for anything not offered. */
export function announcementDays(raw) {
  const days = Number(raw);
  return ANNOUNCEMENT_WINDOWS.some((window) => window.value === days) ? days : DEFAULT_ANNOUNCEMENT_DAYS;
}

/**
 * The symbols the screener filter keeps, from the R2 object's rows
 * (live/NSE/announcements.json), or null when no impact is chosen (no filter).
 * @param {{symbol: string, announced_at: string, direction: number}[]} rows
 * @param {string[] | undefined} impacts "pos" and/or "neg"
 * @param {number | undefined} days
 * @param {Date} [now]
 * @returns {string[] | null}
 */
export function announcedSymbols(rows, impacts, days, now = new Date()) {
  const directions = ANNOUNCEMENT_IMPACTS.filter((impact) => impacts?.includes(impact.value)).map((impact) => impact.direction);
  if (!directions.length) return null;
  const since = now.getTime() - announcementDays(days) * 864e5;
  const kept = rows.filter((row) => directions.includes(Number(row.direction)) && Date.parse(row.announced_at) >= since);
  return [...new Set(kept.map((row) => row.symbol))].sort();
}

// D1's answer before storage/d1/company_announcements.sql is laid: nothing stored yet.
const NOT_LAID = /no such table/i;

/**
 * What the stock page's tab shows for its read: the rows (none is the empty
 * state, and so is a table not laid yet), or a read that failed.
 * @param {{ data: unknown[] | null, error: { message?: string } | null } | null | undefined} result
 * @returns {{ status: "ready", rows: any[] } | { status: "error" }}
 */
export function readOutcome(result) {
  if (result?.error) return NOT_LAID.test(result.error.message ?? "") ? { status: "ready", rows: [] } : { status: "error" };
  return { status: "ready", rows: result?.data ?? [] };
}

/**
 * An /api/objects answer: the object, one not written yet (404: nothing to show),
 * or a failed read (network, 401, 5xx).
 * @param {number} status the HTTP status, 0 for a request that never got one
 * @returns {"ok" | "missing" | "error"}
 */
export function objectOutcome(status) {
  if (status >= 200 && status < 300) return "ok";
  return status === 404 ? "missing" : "error";
}

/**
 * rows: {seq_id, announced_at, category, subject, summary, url?}. Returns the
 * tabs that have something, "all" first, each with its count, and the rows
 * newest first. A category the dashboard does not know goes under Other; a url
 * that is not http(s) is dropped, since it is rendered as a link.
 * @param {{seq_id: string, announced_at: string, category: string, direction?: number, subject?: string, summary?: string, url?: string | null}[] | null | undefined} rows
 * @returns {{tabs: {id: string, label: string, count: number}[], items: {key: string, date: string, category: string, label: string, impact: string | null, title: string, subject: string, url: string | null}[]}}
 */
export function announcementTabs(rows) {
  const items = (rows ?? [])
    .filter((row) => row?.announced_at && row.seq_id)
    .map((row) => {
      const category = LABELS.has(row.category) ? row.category : "other";
      return {
        key: row.seq_id,
        date: row.announced_at,
        category,
        label: LABELS.get(category),
        impact: impactOf(row.direction)?.value ?? null,
        // The exchange's summary says what happened; the subject alone is often "Updates".
        title: (row.summary || row.subject || "").trim(),
        subject: (row.subject ?? "").trim(),
        url: /^https?:\/\//i.test(row.url ?? "") ? row.url : null,
      };
    })
    .sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0));
  const counts = new Map();
  for (const item of items) counts.set(item.category, (counts.get(item.category) ?? 0) + 1);
  const tabs = ANNOUNCEMENT_CATEGORIES.filter((category) => counts.has(category.id)).map((category) => ({
    ...category,
    count: counts.get(category.id),
  }));
  return { tabs: items.length ? [{ id: "all", label: "All", count: items.length }, ...tabs] : [], items };
}

/**
 * The rows one tab shows; "all" or a tab that no longer exists shows everything.
 * @template {{category: string}} T
 * @param {T[]} items
 * @param {string} tab
 * @returns {T[]}
 */
export function itemsFor(items, tab) {
  const only = items.filter((item) => item.category === tab);
  return only.length ? only : items;
}

/**
 * The rows a search keeps: every word must appear in the summary, the subject or
 * the category's name, any case. An empty search keeps everything.
 * @template {{title: string, subject: string, label: string}} T
 * @param {T[]} items
 * @param {string} query
 * @returns {T[]}
 */
export function searchAnnouncements(items, query) {
  const words = String(query ?? "").toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return items;
  return items.filter((item) => {
    const text = `${item.title} ${item.subject} ${item.label}`.toLowerCase();
    return words.every((word) => text.includes(word));
  });
}

/** Days of announcements the Home card reads, and rows it shows per impact. */
export const HOME_ANNOUNCEMENT_DAYS = 7;
export const HOME_ANNOUNCEMENTS_SHOWN = 8;

/**
 * The Home card's rows for one impact, of the last `HOME_ANNOUNCEMENT_DAYS`: newest
 * first, watched stocks before the rest of the market when the viewer has a
 * watchlist, at most `shown`.
 * @template {{symbol: string, announced_at: string, direction: number}} T
 * @param {T[]} rows
 * @param {string} impact "pos" or "neg"
 * @param {string[]} [watched]
 * @param {{ shown?: number, now?: Date }} [options]
 * @returns {T[]}
 */
export function homeAnnouncements(rows, impact, watched = [], { shown = HOME_ANNOUNCEMENTS_SHOWN, now = new Date() } = {}) {
  const watching = new Set(watched);
  const since = now.getTime() - HOME_ANNOUNCEMENT_DAYS * 864e5;
  return rows
    .filter((row) => impactOf(row.direction)?.value === impact && Date.parse(row.announced_at) >= since)
    .sort((a, b) =>
      Number(watching.has(b.symbol)) - Number(watching.has(a.symbol)) ||
      String(b.announced_at).localeCompare(String(a.announced_at)))
    .slice(0, shown);
}
