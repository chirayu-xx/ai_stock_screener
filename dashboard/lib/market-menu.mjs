// The header's Market menu: which pages sit together, and the figure and shortcuts beside
// each (components/nav-menu.tsx draws them, lib/market-menu-reads.ts reads the inputs).
// Every shortcut is a real destination, never a figure alone. Pure, so node --test can check it.

import { EVENTS } from "./announcements.mjs";
import { flowSessions, netOver } from "./fii-dii.mjs";
import { indexSlug } from "./indices.mjs";
import { industryPath, levelRows, visibleIndustries, withLiveDay } from "./industries.mjs";
import { liveFor } from "./sectors.mjs";

/** The menu's columns, as paths of lib/market-pages.ts; a test holds the two lists equal. */
export const MENU_GROUPS = [
  { label: "Moving now", pages: ["/market", "/announcements"] },
  { label: "Parts of the market", pages: ["/indices", "/sectors", "/industries"] },
  { label: "Strength", pages: ["/breadth", "/flows"] },
];

/** Shortcuts under each page, so a menu still loading holds its height. */
export const SHORTCUTS = { "/market": 3, "/announcements": 3, "/indices": 3, "/sectors": 3, "/industries": 7, "/breadth": 3, "/flows": 3 };

// Live in every quote run (screener/markets.py live_indices), the first of each market its headline.
const MOVER_INDICES = {
  NSE: ["Nifty 50", "Nifty Midcap 150", "Nifty Smallcap 250"],
  US: ["S&P 500", "S&P MidCap 400", "S&P SmallCap 600"],
};
const INDEX_SHORTCUTS = {
  NSE: ["Nifty Bank", "Nifty Next 50", "Nifty 500"],
  US: ["Nasdaq-100", "S&P MidCap 400", "S&P SmallCap 600"],
};
const MENU_EVENTS = ["order_win", "capacity_added", "penalty"];
/** The Announcements page's own opening window (its 7D). */
const EVENT_DAYS = 7;
/** The Flows page's running total. */
const FLOW_RUN = 20;

/**
 * One run of a figure: words (with a tone, or none), a percent change, or a net flow in crore.
 * @typedef {{text: string, tone?: "positive" | "negative"} | {change: number | null} | {flow: number | null}} Part
 * @typedef {{label: string, path: string, figure: Part[], split?: boolean}} Shortcut
 * @typedef {{figure: Part[] | null, date?: string | null, links: Shortcut[]}} Entry
 */

/** A page whose read failed or has nothing: named, with no figure. @type {Entry} */
const EMPTY = { figure: null, links: [] };

const finite = (value) => typeof value === "number" && Number.isFinite(value);
/** The session a figure is from, when it is older than the prices beside it; else null. */
const older = (session, latest) => (session && latest && session < latest ? session : null);
const byName = (live, names) => names.flatMap((name) => live.indices.find((index) => index.name === name) ?? []);

/** The index an address opens Movers on (`/market?index=nifty-midcap-150`), or null. */
export function askedIndex(slug, indices) {
  return (slug && indices.find((index) => indexSlug(index.name) === slug)?.name) || null;
}

/** The event an address opens Announcements on (`?event=order_win`), as the page's filter names it, or "". */
export function askedEvent(search) {
  const event = new URLSearchParams(search ?? "").get("event") ?? "";
  return Object.hasOwn(EVENTS, event) ? EVENTS[event] : "";
}

/** @returns {Entry} */
export function moversEntry(market, live) {
  const head = live?.indices[0];
  if (!head) return EMPTY;
  return {
    figure: [
      { text: `${head.advances} up`, tone: "positive" },
      { text: `${head.declines} down`, tone: "negative" },
    ],
    links: byName(live, MOVER_INDICES[market]).map((index) => ({
      label: index.name,
      path: `/market?index=${indexSlug(index.name)}`,
      figure: [{ change: index.change_pct }],
    })),
  };
}

/** @returns {Entry} */
export function indicesEntry(market, live) {
  const head = live?.indices[0];
  if (!head) return EMPTY;
  return {
    figure: [{ text: head.name }, { change: head.change_pct }],
    links: byName(live, INDEX_SHORTCUTS[market]).map((index) => ({
      label: index.name,
      path: `/indices/${indexSlug(index.name)}`,
      figure: [{ change: index.change_pct }],
    })),
  };
}

/** Sectors up on the day and the three strongest: live where a session has traded since the close. @returns {Entry} */
export function sectorsEntry(sectors, live, latest) {
  const rows = (sectors ?? []).map((row) => {
    const now = liveFor(row.last_session, live?.find((entry) => entry.slug === row.slug));
    return { ...row, d1: finite(now?.d1) ? now.d1 : row.d1, session: finite(now?.d1) ? now.session : row.last_session };
  });
  return groupEntry(rows, rows[0]?.session, latest, (row) => `/sectors/${row.slug}`, 3, 0);
}

/** Industries up on the day, the four strongest and three weakest, by the page's own opening list and 1D. @returns {Entry} */
export function industriesEntry(directory, live, latest) {
  const day = withLiveDay(directory?.industries ?? [], directory?.last_session, live);
  const rows = visibleIndustries(levelRows(day.rows, "detailed"));
  return groupEntry(rows, day.session ?? directory?.last_session, latest, (row) => industryPath(row.slug), 4, 3);
}

function groupEntry(rows, session, latest, path, best, worst) {
  const moved = rows.filter((row) => finite(row.d1)).sort((a, b) => b.d1 - a.d1);
  if (!moved.length) return EMPTY;
  const shortcut = (row) => ({ label: row.name, path: path(row), figure: [{ change: row.d1 }] });
  const weakest = worst && moved.length >= best + worst ? moved.slice(-worst) : [];
  return {
    figure: [{ text: `${moved.filter((row) => row.d1 > 0).length} of ${moved.length} up` }],
    date: older(session, latest),
    links: [...moved.slice(0, best).map(shortcut), ...weakest.map((row, i) => ({ ...shortcut(row), ...(i === 0 ? { split: true } : {}) }))],
  };
}

/**
 * @param {{session: string, counts: Record<string, number>} | null} breadth counts in a breadth row's keys, live or at the close
 * @returns {Entry}
 */
export function breadthEntry(breadth, latest) {
  const { counts } = breadth ?? {};
  const share = (key) => (counts?.[`${key}d`] > 0 && finite(counts[key]) ? `${((counts[key] / counts[`${key}d`]) * 100).toFixed(0)}%` : "—");
  if (!counts || share("e50") === "—") return EMPTY;
  const count = (key) => (counts.hld > 0 && finite(counts[key]) ? `${counts[key]}` : "—");
  return {
    figure: [{ text: `${share("e50")} above 50-day` }],
    date: older(breadth.session, latest),
    links: [
      { label: "Above 200-day", path: "/breadth?list=e200", figure: [{ text: share("e200") }] },
      { label: "52-week highs", path: "/breadth?list=hi", figure: [{ text: count("hi") }] },
      { label: "52-week lows", path: "/breadth?list=lo", figure: [{ text: count("lo") }] },
    ],
  };
}

/** @returns {Entry} */
export function flowsEntry(rows, latest) {
  const sessions = flowSessions(rows);
  const last = sessions.at(-1);
  if (!last) return EMPTY;
  const run = Math.min(FLOW_RUN, sessions.length);
  const total = (category) => [{ flow: netOver(sessions, category, FLOW_RUN).net }];
  return {
    figure: [{ text: "FII" }, { flow: last.FII?.net ?? null }],
    date: older(last.session, latest),
    links: [
      { label: "DII", path: "/flows", figure: [{ flow: last.DII?.net ?? null }] },
      { label: `FII, ${run} sessions`, path: "/flows", figure: total("FII") },
      { label: `DII, ${run} sessions`, path: "/flows", figure: total("DII") },
    ],
  };
}

/** The week's good and bad news, counted as the page counts it on opening. @returns {Entry} */
export function announcementsEntry(rows, now = new Date()) {
  if (!rows) return EMPTY;
  const since = now.getTime() - EVENT_DAYS * 864e5;
  const recent = rows.filter((row) => row.symbol && Date.parse(row.announced_at) >= since);
  return {
    figure: [{ text: `${recent.length} in ${EVENT_DAYS} days` }],
    links: MENU_EVENTS.map((event) => ({
      label: EVENTS[event],
      path: `/announcements?event=${event}`,
      figure: [{ text: `${recent.filter((row) => row.event === event).length}` }],
    })),
  };
}

/** A page with no source in this market. @type {Entry} */
export const INDIA_ONLY = { figure: [{ text: "India only" }], links: [] };
