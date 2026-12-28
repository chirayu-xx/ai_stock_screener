/**
 * The Industries pages' rules (app/(static)/[market]/industries): which industries show,
 * how they sort, how a breadth share and a rotation quadrant are coloured, and where a
 * stock's industry links. The objects are workers/industries.py's
 * (`industries/{MARKET}/directory.json`, one `{slug}.json` per industry).
 */

import { indexSlug } from "./indices.mjs";
import { liveFor } from "./sectors.mjs";

/** The query parameter that opens one industry on the Industries page. */
export const INDUSTRY_PARAM = "industry";
/** Industries with fewer stocks are hidden until the viewer asks for them. */
export const MIN_STOCKS = 3;
const SLUG = /^[a-z0-9][a-z0-9-]{0,119}$/;

export const QUADRANTS = /** @type {const} */ (["leading", "weakening", "lagging", "improving"]);
const QUADRANT_LABEL = { leading: "Leading", weakening: "Weakening", lagging: "Lagging", improving: "Improving" };
// Leading and lagging are a direction; weakening is a warning; improving is below par, so it stays neutral.
const QUADRANT_TONE = { leading: "positive", weakening: "caution", lagging: "negative", improving: null };
// Sorting by signal reads leading first, then improving (turning up), weakening, lagging.
const QUADRANT_RANK = { leading: 0, improving: 1, weakening: 2, lagging: 3 };

/** The table's three views and the figures each shows, after Industry and Stocks. */
export const VIEWS = /** @type {const} */ ({
  overview: ["rotation", "rs", "e4w", "e20w", "e40w", "m1", "m3"],
  performance: ["d1", "w1", "m1", "m3", "m6", "y1", "ytd"],
  breadth: ["e4w", "e20w", "e40w", "s2", "dominant_stage"],
});

/** The Industries page's path for one industry, after the market slug. */
export function industryPath(slug) {
  return `/industries?${INDUSTRY_PARAM}=${encodeURIComponent(slug)}`;
}

/** The industry slug a query string asks for, or null for none or a value that is no slug. */
export function requestedIndustry(params) {
  const value = params?.get?.(INDUSTRY_PARAM) ?? null;
  return value && SLUG.test(value) ? value : null;
}

/**
 * A stock page's industry: `{name, slug}`, where `slug` names its Industries page or is null.
 *
 * Its sub-industry where it is in one (`subs`, workers/industries.member_subs), as that says what
 * the company does; that page links up to the wider industry (owner, 23 Dec 2026). Otherwise
 * `industries`, `sectors/{MARKET}/symbols.json`'s map (workers/sectors.member_industries):
 * NSE's basic industry, the level the industry pages group by, so its slug is a page. A name
 * NSE has not classified falls back to the snapshot's (Yahoo's) industry, which NSE's pages do
 * not group by: no link. With no map (the US) the snapshot's industry is the page's.
 *
 * @param {Record<string, string> | null | undefined} industries
 * @param {string} symbol
 * @param {string | null | undefined} fallback the snapshot's industry
 * @param {Record<string, string> | null | undefined} [subs]
 * @returns {{name: string, slug: string | null} | null}
 */
export function stockIndustry(industries, symbol, fallback, subs) {
  const mapped = industries && typeof industries === "object" ? industries : null;
  const name = mapped?.[symbol];
  const sub = subs?.[symbol];
  if (name && sub) return { name: sub, slug: `${indexSlug(name)}--${indexSlug(sub)}` };
  if (name) return { name, slug: indexSlug(name) };
  if (!fallback) return null;
  return { name: fallback, slug: mapped && Object.keys(mapped).length ? null : indexSlug(fallback) };
}

/**
 * The table's two levels. "detailed": every Cupel sub-industry (a row with a `parent`, given
 * its parent's name as `parentName`) and each NSE basic industry that has none; "nse": NSE's
 * basic industries alone (workers/industries.py writes both into one directory).
 */
export const LEVELS = /** @type {const} */ (["detailed", "nse"]);

/**
 * @template {{ slug: string, name: string, parent?: string | null }} R
 * @param {R[]} rows
 * @param {string} level
 * @returns {(R & { parentName?: string | null })[]}
 */
export function levelRows(rows, level) {
  const basics = rows.filter((row) => !row.parent);
  if (level === "nse") return basics;
  const names = new Map(basics.map((row) => [row.slug, row.name]));
  const split = new Set(rows.filter((row) => row.parent).map((row) => row.parent));
  return rows
    .filter((row) => row.parent || !split.has(row.slug))
    .map((row) => (row.parent ? { ...row, parentName: names.get(row.parent) ?? null } : row));
}

/**
 * `rows` with each one's change in the live session as its 1D, and that session: from the live
 * object (`live-industries`) while it is of a later session than the close the rows were built
 * from, else the rows as they are and null. A row with no live reading then has no 1D, rather
 * than an earlier day's beside today's.
 *
 * @template {{ slug: string, d1: number | null }} R
 * @param {R[]} rows
 * @param {string | null | undefined} lastSession
 * @param {Iterable<{ slug: string, session: string, d1: number | null }> | null | undefined} live
 * @returns {{ rows: R[], session: string | null }}
 */
export function withLiveDay(rows, lastSession, live) {
  const now = new Map([...(live ?? [])].filter((entry) => liveFor(lastSession, entry)).map((entry) => [entry.slug, entry]));
  const session = now.values().next().value?.session ?? null;
  return session ? { session, rows: rows.map((row) => ({ ...row, d1: now.get(row.slug)?.d1 ?? null })) } : { session, rows };
}

/**
 * What the table's directory already knows of one industry, in the shape of its own object:
 * drawn while that object is on its way. Its charts and stage mix are the object's alone.
 *
 * @template {{ slug: string, name: string, parent?: string | null, m?: string[] }} R
 * @param {{ run_date: string | null, last_session: string | null, industries: R[] } | null | undefined} directory
 * @param {string} slug
 */
export function industryFromDirectory(directory, slug) {
  const row = directory?.industries.find((entry) => entry.slug === slug);
  if (!row?.m) return null;
  const parent = directory.industries.find((entry) => entry.slug === row.parent);
  return {
    ...row,
    run_date: directory.run_date,
    last_session: directory.last_session,
    parent_name: parent?.name ?? null,
    subs: directory.industries.filter((entry) => entry.parent === slug),
    members: row.m.map((symbol) => ({ s: symbol, c: null, d1: null })),
  };
}

/**
 * The rows the table shows: groups of at least `MIN_STOCKS` unless `all`, in one quadrant
 * when `signal` names one, and matching `query` in the industry's, its sector's or its parent's name.
 *
 * @template {{name: string, sector?: string | null, count: number, parentName?: string | null, rotation?: {quadrant: string} | null}} R
 * @param {R[]} rows
 * @param {{all?: boolean, signal?: string | null, query?: string}} filters
 * @returns {R[]}
 */
export function visibleIndustries(rows, { all = false, signal = null, query = "" } = {}) {
  const needle = query.trim().toLowerCase();
  return rows.filter(
    (row) =>
      (all || row.count >= MIN_STOCKS) &&
      (!signal || row.rotation?.quadrant === signal) &&
      (!needle || [row.name, row.sector, row.parentName].some((text) => (text ?? "").toLowerCase().includes(needle))),
  );
}

/** How many of `rows` sit in each quadrant: the Signal filter's figures. */
export function quadrantCounts(rows) {
  const counts = Object.fromEntries(QUADRANTS.map((quadrant) => [quadrant, 0]));
  for (const row of rows) if (row.rotation?.quadrant in counts) counts[row.rotation.quadrant] += 1;
  return counts;
}

/**
 * `rows` sorted by `key`: "name" by its letters, "rotation" by quadrant (then by RS-ratio), "count"
 * and every other figure by size. Descending is largest, and leading, first; a missing figure sorts
 * last either way.
 *
 * @template {Record<string, any>} R
 * @param {R[]} rows
 * @param {string} key
 * @param {"asc" | "desc"} [dir]
 * @returns {R[]}
 */
export function sortIndustries(rows, key, dir = key === "name" ? "asc" : "desc") {
  const sign = dir === "asc" ? 1 : -1;
  const value = (row) => {
    if (key === "rotation") {
      const rotation = row.rotation;
      return rotation ? -(QUADRANT_RANK[rotation.quadrant] * 1000) + rotation.rs_ratio : null;
    }
    return typeof row[key] === "number" ? row[key] : null;
  };
  return [...rows].sort((a, b) => {
    if (key === "name") return sign * a.name.localeCompare(b.name);
    const x = value(a);
    const y = value(b);
    if (x === null || y === null) return x === null ? (y === null ? a.name.localeCompare(b.name) : 1) : -1;
    return sign * (x - y) || a.name.localeCompare(b.name);
  });
}

/**
 * A breadth share's band, as a cell tint: the share of members above a line or in Stage 2.
 * Healthy from 60%, unhealthy at 40% and under; strength 2 from 75% or under 25%.
 *
 * @param {number | null | undefined} share percent
 * @returns {{tone: "positive" | "negative", strength: 1 | 2} | null}
 */
export function breadthBand(share) {
  if (typeof share !== "number") return null;
  if (share >= 60) return { tone: "positive", strength: share >= 75 ? 2 : 1 };
  if (share <= 40) return { tone: "negative", strength: share < 25 ? 2 : 1 };
  return null;
}

/** A quadrant's label and tone ("positive", "negative", "caution" or null), or null for none. */
export function quadrantLabel(quadrant) {
  if (!(quadrant in QUADRANT_LABEL)) return null;
  return { label: QUADRANT_LABEL[quadrant], tone: QUADRANT_TONE[quadrant] };
}

/**
 * The RRG chart's square domain: centred on 100, wide enough for every point plus a margin,
 * never under ±2 so a quiet industry does not read as a wild one.
 *
 * @param {{rs_ratio: number, rs_momentum: number}[]} points
 * @returns {[number, number]}
 */
export function rotationDomain(points) {
  const reach = Math.max(2, ...points.flatMap((point) => [Math.abs(point.rs_ratio - 100), Math.abs(point.rs_momentum - 100)]));
  const half = Math.ceil(reach * 1.15 * 2) / 2;
  return [100 - half, 100 + half];
}

/** The stage mix as rows for a bar, in stage order, with each one's share of the staged members. */
export function stageMix(stages) {
  const order = ["Stage 1", "S2 Candidate", "Stage 2", "Stage 3", "Stage 4"];
  const entries = Object.entries(stages ?? {}).filter(([, count]) => count > 0);
  const total = entries.reduce((sum, [, count]) => sum + count, 0);
  const rank = (stage) => (order.includes(stage) ? order.indexOf(stage) : order.length);
  return entries
    .sort(([a], [b]) => rank(a) - rank(b) || a.localeCompare(b))
    .map(([stage, count]) => ({ stage, count, share: total ? count / total : 0 }));
}
