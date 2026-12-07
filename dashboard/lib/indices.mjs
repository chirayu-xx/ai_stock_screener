/**
 * Index names in URLs and in search.
 *
 * An index is identified by its label -- "Nifty Smallcap 250", "S&P 500" --
 * which is what `index_members.index_name` and `market_breadth.name` both
 * store. A label has spaces and an ampersand, so the URL carries a slug of
 * it instead, and the page resolves the slug against the market's own list
 * rather than trying to invert it.
 *
 * Kept free of React so `node --test` can exercise it directly.
 */

import { MAX_RESULTS, rank } from "./search.mjs";

/**
 * Yahoo's ticker for each index Yahoo carries, keyed by the upper-cased name, which its
 * candles are read from (`/api/candles`). US: the tickers screener/markets.py quotes.
 * NSE: those whose closes equal NSE's own (checked 7 Dec 2026), for 5m/15m/1h only --
 * NSE's own bars (index-bars) stay its D/W/M. tests/test_markets.py keeps both in step
 * with the profiles.
 */
const INDEX_TICKERS = {
  US: {
    "S&P 500": "^GSPC",
    "NASDAQ COMPOSITE": "^IXIC",
    "DOW JONES INDUSTRIAL": "^DJI",
    "RUSSELL 2000": "^RUT",
    "S&P MIDCAP 400": "^SP400",
    "S&P SMALLCAP 600": "^SP600",
    "NASDAQ-100": "^NDX",
  },
  NSE: {
    "NIFTY 50": "^NSEI",
    "NIFTY NEXT 50": "^NSMIDCP",
    "NIFTY BANK": "^NSEBANK",
    "NIFTY 100": "^CNX100",
    "NIFTY 200": "^CNX200",
    "NIFTY 500": "^CRSLDX",
    "NIFTY MIDCAP 50": "^NSEMDCP50",
    "NIFTY MIDCAP 150": "NIFTYMIDCAP150.NS",
    "NIFTY SMALLCAP 250": "NIFTYSMLCAP250.NS",
    "NIFTY AUTO": "^CNXAUTO",
    "NIFTY FMCG": "^CNXFMCG",
    "NIFTY IT": "^CNXIT",
    "NIFTY METAL": "^CNXMETAL",
    "NIFTY PHARMA": "^CNXPHARMA",
    "NIFTY PSU BANK": "^CNXPSUBANK",
    "NIFTY REALTY": "^CNXREALTY",
    "NIFTY ENERGY": "^CNXENERGY",
    "NIFTY MNC": "^CNXMNC",
    "NIFTY PSE": "^CNXPSE",
    "NIFTY FINANCIAL SERVICES": "NIFTY_FIN_SERVICE.NS",
    "NIFTY INFRASTRUCTURE": "^CNXINFRA",
    "NIFTY INDIA CONSUMPTION": "^CNXCONSUM",
  },
};

/** An index's Yahoo ticker, or null where Yahoo is not asked for it. */
export function indexTicker(market, name) {
  const tickers = Object.hasOwn(INDEX_TICKERS, market) ? INDEX_TICKERS[market] : {};
  const key = String(name).toUpperCase().split(/\s+/).join(" ");
  return Object.hasOwn(tickers, key) ? tickers[key] : null;
}

/** Whether `symbol` is one of the market's index tickers above: `/api/candles` asks Yahoo for it as served. */
export function isIndexTicker(market, symbol) {
  return Object.hasOwn(INDEX_TICKERS, market) && Object.values(INDEX_TICKERS[market]).includes(symbol);
}

/** "Nifty Smallcap 250" -> "nifty-smallcap-250"; "S&P 500" -> "sp-500". */
export function indexSlug(name) {
  return name
    .toLowerCase()
    .replace(/&/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

/**
 * What readers type for an index that is nothing like its label. Search
 * terms only, never shown: a code printed beside the name would claim an
 * identifier the data never supplied.
 */
const ALIASES = {
  "Nifty 50": ["NIFTY"],
  "Nifty Bank": ["BANKNIFTY"],
  "S&P 500": ["SPX"],
  "Nasdaq-100": ["NDX", "Nasdaq 100"],
  "Dow Jones Industrial": ["DJIA"],
  "Russell 2000": ["RUT"],
};

/**
 * Indices matching `term`, best first, by the stock search's own tiers.
 *
 * Each index is ranked under its label and every alias, and keeps its best
 * showing. Within a tier the market's own order wins: Nifty 50 before Nifty
 * 500 for "nifty".
 *
 * @template {{name: string}} T
 * @param {T[]} indices in the market's display order
 * @param {string} term
 * @param {number} [limit] how many, MAX_RESULTS unless named
 * @returns {T[]}
 */
export function rankIndices(indices, term, limit) {
  const entries = indices.flatMap((index, position) =>
    [index.name, ...(ALIASES[index.name] ?? [])].map((s) => ({ s, c: index.name, r: position, index })),
  );
  const seen = new Set();
  const out = [];
  // Every alias of one index can match, so the entries are ranked whole and the limit taken after.
  for (const entry of rank(entries, term, Infinity)) {
    if (seen.has(entry.index.name)) continue;
    seen.add(entry.index.name);
    out.push(entry.index);
    if (out.length >= (limit ?? MAX_RESULTS)) break;
  }
  return out;
}

/**
 * The market's index directory with NSE's own indices added (`index-bars/NSE/directory.json`,
 * workers/index_bars.py): one already listed takes its NSE group and candles; the rest
 * follow, in NSE's group order, with no line history and the count of the constituents
 * the worker stored for them (`index-members/NSE/{slug}.json`), if any. `tracked` marks
 * the market's own lists (`index_members`, `market_breadth`). Names are matched
 * case-blind: NSE's API and archive disagree on case ("NIFTY Midcap 100").
 *
 * `level` is NSE's last close and its 1D/1M/1Y change in percent, from the same directory.
 *
 * @template {{ name: string, slug: string, members: number | null, chart: boolean }} T
 * @param {T[]} directory
 * @param {NseEntry[] | null | undefined} nse
 * @returns {(T & { group: string | null, candles: boolean, tracked: boolean, level: IndexClose | null })[]}
 */
export function withNseIndices(directory, nse) {
  const byName = new Map((nse ?? []).map((entry) => [entry.name.toLowerCase(), entry]));
  const listed = directory.map((index) => {
    const entry = byName.get(index.name.toLowerCase());
    byName.delete(index.name.toLowerCase());
    return { ...index, group: entry?.group ?? null, candles: Boolean(entry), tracked: true, level: closeOf(entry) };
  });
  const added = [...byName.values()].map((entry) => ({
    slug: indexSlug(entry.name),
    name: entry.name,
    members: entry.members ?? null,
    chart: false,
    group: entry.group,
    candles: true,
    tracked: false,
    level: closeOf(entry),
  }));
  return [...listed, ...added];
}

/**
 * @typedef {{ name: string, slug: string, group: string, members?: number | null, last_session?: string,
 *   close?: number | null, d1?: number | null, m1?: number | null, y1?: number | null }} NseEntry
 * @typedef {{ close: number, d1: number | null, m1: number | null, y1: number | null, session: string | null }} IndexClose
 */

/** @param {NseEntry | undefined} entry @returns {IndexClose | null} A directory written before the worker kept closes has none. */
function closeOf(entry) {
  if (entry?.close == null) return null;
  return { close: entry.close, d1: entry.d1 ?? null, m1: entry.m1 ?? null, y1: entry.y1 ?? null, session: entry.last_session ?? null };
}

/** What the Indices page's tables sort by: the name, A to Z, or a change, highest first. */
export const INDEX_SORTS = ["name", "d1", "m1", "y1"];

/**
 * `indices` sorted by `key`: names A to Z, or a change highest first with an index that
 * has no figure last (a missing change is not a zero). The order among equals is kept.
 *
 * @template {{ name: string, level: IndexClose | null }} T
 * @param {T[]} indices
 * @param {string} key one of INDEX_SORTS
 * @returns {T[]}
 */
export function sortIndices(indices, key) {
  if (key === "name") return [...indices].sort((a, b) => a.name.localeCompare(b.name, "en", { sensitivity: "base" }));
  return [...indices].sort((a, b) => {
    const x = a.level?.[key] ?? null;
    const y = b.level?.[key] ?? null;
    if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1;
    return y - x;
  });
}

/**
 * The NSE indices a stock is listed in (`index-members/NSE/symbols.json`, workers/index_bars.py),
 * as the directory names them, in its order: NSE's groups, derivatives first.
 *
 * @template {{ slug: string }} T
 * @param {Record<string, string[]> | null | undefined} symbols
 * @param {string} symbol
 * @param {T[]} directory
 * @returns {T[]}
 */
export function stockIndices(symbols, symbol, directory) {
  const slugs = new Set(symbols?.[symbol] ?? []);
  return slugs.size ? directory.filter((index) => slugs.has(index.slug)) : [];
}

/** NSE's groups in its own page order (workers/index_bars.py GROUPS), then indices it does not group. */
export const INDEX_GROUPS = ["Derivatives", "Broad market", "Sectoral", "Thematic", "Strategy"];

/** The Indices page's first tab: the market's tracked indices (constituents or a line history of ours). */
export const HEADLINE = "Headline";

/**
 * The directory as the Indices page shows it, one tab a section: the market's tracked
 * indices first (`HEADLINE`), then NSE's by group.
 *
 * @template {{ group: string | null, tracked: boolean }} T
 * @param {T[]} directory
 * @returns {{ group: string, indices: T[] }[]}
 */
export function groupIndices(directory) {
  const tracked = directory.filter((index) => index.tracked);
  const rest = directory.filter((index) => !index.tracked);
  return [
    { group: HEADLINE, indices: tracked },
    ...INDEX_GROUPS.map((group) => ({ group, indices: rest.filter((index) => index.group === group) })),
  ].filter((section) => section.indices.length);
}

/**
 * A stock's indices as its page lists them: by NSE's group in NSE's order, tracked or not,
 * then any NSE does not group under "Other".
 *
 * @template {{ group: string | null }} T
 * @param {T[]} indices
 * @returns {{ group: string, indices: T[] }[]}
 */
export function byNseGroup(indices) {
  const other = indices.filter((index) => !INDEX_GROUPS.includes(index.group ?? ""));
  return [
    ...INDEX_GROUPS.map((group) => ({ group, indices: indices.filter((index) => index.group === group) })),
    { group: "Other", indices: other },
  ].filter((section) => section.indices.length);
}

/*
 * NSE's own indices for each of NSE's 22 sectors (the scheme the NSE sector pages group
 * by, workers/nse_sectors.py), by name: the sector's index, then the narrower ones
 * inside it. A sector with no NSE index of its own (Capital Goods, Power, Services...)
 * has none; neither has any US sector.
 */
const SECTOR_INDICES = {
  "Automobile and Auto Components": ["Nifty Auto", "Nifty EV & New Age Automotive"],
  Chemicals: ["Nifty Chemicals"],
  "Construction Materials": ["Nifty Cement"],
  "Consumer Durables": ["Nifty Consumer Durables"],
  "Fast Moving Consumer Goods": ["Nifty FMCG"],
  "Financial Services": [
    "Nifty Financial Services",
    "Nifty Bank",
    "Nifty Private Bank",
    "Nifty PSU Bank",
    "Nifty Financial Services Ex-Bank",
    "Nifty Capital Markets",
  ],
  Healthcare: ["Nifty Healthcare Index", "Nifty Pharma"],
  "Information Technology": ["Nifty IT"],
  "Media, Entertainment & Publication": ["Nifty Media"],
  "Metals & Mining": ["Nifty Metal"],
  "Oil, Gas & Consumable Fuels": ["Nifty Oil & Gas"],
  Realty: ["Nifty Realty"],
};

/**
 * The NSE indices a sector page links to, as `{ name, slug }`: only those `published`
 * names (case-blind) -- the index candles' directory -- so a link never lands on a 404.
 *
 * @param {string} market
 * @param {string} sector
 * @param {readonly { name: string }[] | null | undefined} published
 */
export function sectorIndices(market, sector, published) {
  if (market !== "NSE" || !Object.hasOwn(SECTOR_INDICES, sector)) return [];
  const names = new Map((published ?? []).map((entry) => [entry.name.toLowerCase(), entry.name]));
  return SECTOR_INDICES[sector].flatMap((name) => {
    const found = names.get(name.toLowerCase());
    return found ? [{ name: found, slug: indexSlug(found) }] : [];
  });
}
