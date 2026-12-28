import { istDate } from "./admin-plans.mjs";

// Announcements as stored by workers/announcements.py: the stock page's tab (by
// category group, searchable), the screener's impact filter, the Home card and the bell.
// A row names what happened (its event), coloured by its impact (owner, 12 Dec 2026):
// green where the filing reads as good news, red as bad, plain ink otherwise. Pure, so
// node --test can check it.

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

/**
 * The stock tab's groups, in order; each category is in one. "Other" shows only
 * when something is in it.
 */
export const ANNOUNCEMENT_GROUPS = [
  { id: "business", label: "Business", categories: ["orders", "capacity", "approvals", "deals", "tie_ups"] },
  { id: "capital", label: "Capital", categories: ["fund_raise", "payouts", "rating", "pledge", "insider"] },
  { id: "results", label: "Results & calls", categories: ["results", "calls"] },
  { id: "people", label: "People & governance", categories: ["management", "governance"] },
  { id: "risk", label: "Risk", categories: ["legal", "disruption"] },
  { id: "other", label: "Other", categories: ["other"] },
];
const GROUP_OF = new Map(ANNOUNCEMENT_GROUPS.flatMap((group) => group.categories.map((category) => [category, group.id])));

/**
 * What happened, in words, by the event the classifier named
 * (screener.announcements.EVENTS; tests/test_announcements.py keeps the two equal).
 */
export const EVENTS = {
  order_win: "Order win",
  order_placed: "Order placed",
  capacity_added: "Capacity added",
  capacity_expansion: "Capacity expansion",
  operations_resumed: "Operations resumed",
  project_delayed: "Project delayed",
  approval_granted: "Approval granted",
  launch: "Launch",
  patent: "Patent granted",
  approval_withdrawn: "Licence withdrawn",
  operations_disrupted: "Operations disrupted",
  strike: "Strike or lockout",
  auditor_resigned: "Auditor resigned",
  payment_default: "Payment default",
  insolvency: "Insolvency process",
  fraud: "Fraud or forensic audit",
  results_delayed: "Results delayed",
  trading_suspended: "Trading suspended",
  governance_flag: "Governance issue",
  qip: "QIP",
  preferential_issue: "Preferential issue",
  rights_issue: "Rights issue",
  buyback: "Buyback",
  bonus: "Bonus issue",
  stock_split: "Stock split",
  dividend: "Dividend",
  open_offer: "Open offer",
  delisting_offer: "Delisting offer",
  rating_upgrade: "Rating upgrade",
  rating_downgrade: "Rating downgrade",
  outlook_raised: "Rating outlook raised",
  outlook_lowered: "Rating outlook lowered",
  pledge_invoked: "Pledge invoked",
  pledge_released: "Pledge released",
  shares_pledged: "Shares pledged",
  ruling_for_company: "Ruling for the company",
  clean_inspection: "Inspection cleared",
  action_lifted: "Regulatory action lifted",
  award: "Award won",
  regulator_warning: "Warning letter or import alert",
  penalty: "Penalty or tax demand",
  show_cause: "Show-cause notice",
  inspection_observations: "Inspection observations",
  tax_search: "Tax search",
  regulatory_restraint: "Regulatory restraint",
  ceo_resigned: "CEO resigned",
  md_resigned: "MD resigned",
  cfo_resigned: "CFO resigned",
  coo_resigned: "COO resigned",
  chair_resigned: "Chair resigned",
  director_resigned: "Director resigned",
};

/**
 * A row's name for what happened: its event, or its category where the
 * classifier named none (or the row predates events).
 * @param {{event?: string | null, category?: string | null} | null | undefined} row
 */
export function eventLabel(row) {
  return (row?.event && Object.hasOwn(EVENTS, row.event) ? EVENTS[row.event] : null) ?? categoryLabel(row?.category);
}

/**
 * The impact as a filter: 1 or -1 stored. Named by the events each covers, never
 * as a verdict; `short` is the Home card's toggle.
 */
export const ANNOUNCEMENT_IMPACTS = [
  { value: "pos", label: "Order wins, upgrades, approvals", short: "Wins & upgrades", direction: 1 },
  { value: "neg", label: "Defaults, resignations, downgrades", short: "Defaults & exits", direction: -1 },
];

/**
 * The colour an event is drawn in: "positive" (green), "negative" (red) or null (plain).
 * @param {number | string | null | undefined} direction
 * @returns {"positive" | "negative" | null}
 */
export function impactTone(direction) {
  const value = Number(direction);
  return value > 0 ? "positive" : value < 0 ? "negative" : null;
}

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
 * The link a filing opens. A third of NSE's announcements link the structured XBRL
 * file, which a browser shows as raw XML; one with no PDF of its own (`onceEach` finds it)
 * opens NSE's announcements page for the company instead. Null for a link that is not
 * http(s), since it is rendered as a link.
 * @param {string | null | undefined} symbol
 * @param {string | null | undefined} url
 * @returns {string | null}
 */
export function filingLink(symbol, url) {
  if (!/^https?:\/\//i.test(url ?? "")) return null;
  if (!/\.xml$/i.test(String(url).split(/[?#]/)[0])) return url;
  return symbol ? `https://www.nseindia.com/companies-listing/corporate-filings-announcements?symbol=${encodeURIComponent(symbol.toUpperCase())}` : null;
}

/**
 * rows: {seq_id, announced_at, category, event?, subject, summary, detail?, url?}. Returns the
 * groups that have something, "all" first, each with its count, and the rows
 * newest first. A category the dashboard does not know goes under Other; each link
 * is `filingLink`'s.
 * @param {{seq_id: string, announced_at: string, category: string, direction?: number, event?: string | null, subject?: string, summary?: string, detail?: string | null, url?: string | null}[] | null | undefined} rows
 * @param {string} [symbol]
 * @returns {{tabs: {id: string, label: string, count: number}[], items: {key: string, date: string, group: string, event: string, tone: "positive" | "negative" | null, category: string, title: string, subject: string, url: string | null}[]}}
 */
export function announcementTabs(rows, symbol) {
  const items = onceEach((rows ?? []).filter((row) => row?.announced_at && row.seq_id), symbol)
    .map((row) => {
      const category = LABELS.has(row.category) ? row.category : "other";
      return {
        key: row.seq_id,
        date: row.announced_at,
        group: GROUP_OF.get(category) ?? "other",
        event: eventLabel({ event: row.event, category }),
        tone: impactTone(row.direction),
        category: LABELS.get(category),
        // The filing's own fact (workers/announcement_details.py), else the exchange's summary: the subject alone is often "Updates".
        title: (row.detail || row.summary || row.subject || "").trim(),
        subject: (row.subject ?? "").trim(),
        url: filingLink(symbol, row.url),
      };
    })
    .sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0));
  const counts = new Map();
  for (const item of items) counts.set(item.group, (counts.get(item.group) ?? 0) + 1);
  const tabs = ANNOUNCEMENT_GROUPS.filter((group) => counts.has(group.id)).map((group) => ({
    id: group.id,
    label: group.label,
    count: counts.get(group.id),
  }));
  return { tabs: items.length ? [{ id: "all", label: "All", count: items.length }, ...tabs] : [], items };
}

/**
 * A filing NSE received twice, once: rows of one company, one event and one India date are one
 * filing unless both state a figure (`value_cr`) and the figures differ; the one kept is the one
 * with a figure, else the first filed. A row with no event is never merged. A structured (XML)
 * form's row opens the one PDF the company filed under the same event (or category) that date,
 * unless the two state different figures. The same rule as
 * `once_each` in workers/announcements.py, which applies it to the objects.
 * @template {{symbol?: string, event?: string | null, category?: string, announced_at: string, value_cr?: number | null, url?: string | null}} T
 * @param {T[]} rows
 * @param {string} [symbol] the stock page's symbol, for rows that do not carry one
 * @returns {T[]} in the order given
 */
export function onceEach(rows, symbol = "") {
  const value = (row) => (row.value_cr == null ? null : Math.round(Number(row.value_cr) * 100) / 100);
  // A debt-segment copy of an equity filing of the same day and file name goes (Python's _filing_name; CANBK's ratings).
  const debt = (row) => String(row.url).includes("/content/debt/");
  const name = (row) =>
    `${row.symbol ?? symbol}|${istDate(row.announced_at)}|${String(row.url ?? "").split("/").pop().replace(/^.*?_\d{14}_/, "").toLowerCase()}`;
  const equity = new Set(rows.filter((row) => !debt(row)).map(name));
  const eventDay = (row) => `${row.symbol ?? symbol}|${row.event || row.category}|${istDate(row.announced_at)}`;
  const filed = rows.filter((row) => !debt(row) || !equity.has(name(row)));
  // Within 1% is one filing's figure, rounded differently (Python's SAME_FIGURE).
  const sameFigure = (a, b) => a == null || b == null || Math.abs(a - b) <= 0.01 * Math.max(a, b);
  const pdfs = new Map();
  for (const row of filed) {
    if (/\.pdf$/i.test(row.url ?? "")) pdfs.set(eventDay(row), (pdfs.get(eventDay(row)) ?? new Map()).set(row.url, value(row)));
  }
  const withPdf = (row) => {
    const found = [...(pdfs.get(eventDay(row)) ?? [])];
    const isForm = /\.xml$/i.test(String(row.url ?? "").split("?")[0]) && row.category !== "other";
    return isForm && found.length === 1 && sameFigure(value(row), found[0][1]) ? { ...row, url: found[0][0] } : row;
  };
  const order = [...filed].sort(
    (a, b) => (value(a) == null) - (value(b) == null) || Date.parse(a.announced_at) - Date.parse(b.announced_at) || String(a.url).localeCompare(String(b.url)),
  );
  const seen = new Map();
  const kept = new Set();
  for (const row of order) {
    if (row.event) {
      const key = `${row.symbol ?? symbol}|${row.event}|${istDate(row.announced_at)}`;
      const values = seen.get(key) ?? [];
      if (values.some((v) => sameFigure(v, value(row)))) continue;
      seen.set(key, [...values, value(row)]);
    }
    kept.add(row);
  }
  return rows.filter((row) => kept.has(row)).map(withPdf);
}

/**
 * The rows one tab shows; "all" or a tab that no longer exists shows everything.
 * @template {{group: string}} T
 * @param {T[]} items
 * @param {string} tab
 * @returns {T[]}
 */
export function itemsFor(items, tab) {
  const only = items.filter((item) => item.group === tab);
  return only.length ? only : items;
}

/**
 * The rows a search keeps: every word must appear in the summary, the subject,
 * the event or the category's name, any case. An empty search keeps everything.
 * @template {{title: string, subject: string, event: string, category: string}} T
 * @param {T[]} items
 * @param {string} query
 * @returns {T[]}
 */
export function searchAnnouncements(items, query) {
  const words = String(query ?? "").toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return items;
  return items.filter((item) => {
    const text = `${item.title} ${item.subject} ${item.event} ${item.category}`.toLowerCase();
    return words.every((word) => text.includes(word));
  });
}

/** The Home card's kinds: the page's own, opening on both, so Home never leads with bad news alone. */
export const HOME_KINDS = [...ANNOUNCEMENT_IMPACTS.map(({ value, short }) => ({ value, label: short })), { value: "both", label: "Both" }];

/** The kind a stored choice names; "both" for none or one no longer offered. */
export function homeKind(/** @type {string | null | undefined} */ stored) {
  return HOME_KINDS.some((kind) => kind.value === stored) ? /** @type {string} */ (stored) : "both";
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
 * @param {string} impact "pos", "neg" or "both"
 * @param {string[]} [watched]
 * @param {{ shown?: number, now?: Date }} [options]
 * @returns {T[]}
 */
export function homeAnnouncements(rows, impact, watched = [], { shown = HOME_ANNOUNCEMENTS_SHOWN, now = new Date() } = {}) {
  const watching = new Set(watched);
  const since = now.getTime() - HOME_ANNOUNCEMENT_DAYS * 864e5;
  return rows
    .filter((row) => (impact === "both" ? impactOf(row.direction) : impactOf(row.direction)?.value === impact) && Date.parse(row.announced_at) >= since)
    .sort((a, b) =>
      Number(watching.has(b.symbol)) - Number(watching.has(a.symbol)) ||
      String(b.announced_at).localeCompare(String(a.announced_at)))
    .slice(0, shown);
}

/**
 * The Home card's rows split where the watchlist ends: "Watchlist" then "Market",
 * empty sections dropped. A viewer with no watchlist gets one unlabelled section.
 * @template {{symbol: string}} T
 * @param {T[]} rows homeAnnouncements' answer
 * @param {string[]} [watched]
 * @returns {{id: string, label: string | null, rows: T[]}[]}
 */
export function homeSections(rows, watched = []) {
  if (!watched.length) return rows.length ? [{ id: "market", label: null, rows }] : [];
  const watching = new Set(watched);
  return [
    { id: "watchlist", label: "Watchlist", rows: rows.filter((row) => watching.has(row.symbol)) },
    { id: "market", label: "Market", rows: rows.filter((row) => !watching.has(row.symbol)) },
  ].filter((section) => section.rows.length);
}

/**
 * The Home card's state: still reading (undefined), a read that failed (null),
 * or the rows, none of which is a quiet week.
 * @param {unknown[] | null | undefined} rows
 * @returns {"loading" | "error" | "ready"}
 */
export function homeAnnouncementState(rows) {
  if (rows === undefined) return "loading";
  return rows === null ? "error" : "ready";
}

/**
 * The screener's query for one impact over the Home card's week, for its "All" link.
 * @param {string} impact "pos", "neg" or "both"
 */
export function announcementScreenerQuery(impact) {
  const kinds = impact === "both" ? ["pos", "neg"] : [impact];
  return new URLSearchParams([...kinds.map((kind) => ["ann", kind]), ["annDays", String(HOME_ANNOUNCEMENT_DAYS)]]).toString();
}
