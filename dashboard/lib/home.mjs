import { localDay } from "./market-calendar.mjs";

/**
 * The query keys the screener reads (`parseFilters`, lib/filters.ts). Only a
 * link carrying one of these is an old screener link; `/ind?utm_source=x`
 * stays on Home.
 */
export const SCREENER_QUERY_KEYS = new Set([
  "q", "rating", "sector", "minScore", "maxScore", "actionable", "buyEligible",
  "excludeCapped", "transcript", "redFlags", "minQuality", "minMomentum",
  "eligibility", "aboveMa200", "stage", "listing", "minRs", "minCapCr",
  "sort", "dir", "page", "cols", "density",
]);

/** Whether a query string means an old screener link (filters, sort, page). */
export function isScreenerQuery(query) {
  return Object.keys(query).some((key) => SCREENER_QUERY_KEYS.has(key));
}

/** `/ind?rating=BUY` -> the same query on the screener's own path. */
export function screenerRedirect(path, query) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    for (const one of Array.isArray(value) ? value : [value]) {
      if (one !== undefined) params.append(key, one);
    }
  }
  const text = params.toString();
  return `${path}/screener${text ? `?${text}` : ""}`;
}

/**
 * The largest magnitude among values, so bars in one card share a scale. A
 * card of nothing but zeros scales to 1 rather than dividing by zero.
 *
 * @param {(number | null | undefined)[]} values
 */
export function barScale(values) {
  const peak = Math.max(0, ...values.filter(Number.isFinite).map(Math.abs));
  return peak || 1;
}

/** Bar length as a share of the scale, 0-100, never past it. */
export function barShare(value, scale) {
  return Number.isFinite(value) ? Math.min(100, (Math.abs(value) / scale) * 100) : 0;
}

/**
 * Today on the market's own clock, "YYYY-MM-DD": what "this week" is measured from.
 * @param {{ timezone: string }} market
 */
export function marketToday(market) {
  return localDay(Date.now(), market.timezone);
}

/**
 * `day` plus `days`, as "YYYY-MM-DD" (dates are calendar days, so UTC arithmetic is exact).
 * @param {string} day
 * @param {number} days
 */
export function addDays(day, days) {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

/**
 * Whether a fresh Home read may replace the one drawn: only when some market-wide card read
 * (an offline or refused pass reads none, and must not wipe the kept page).
 * @param {{ pulse: unknown[], breadth: unknown }} home
 */
export function homeWasRead(home) {
  return home.pulse.length > 0 || Boolean(home.breadth);
}

/**
 * A price move's direction as it is printed, to two decimals: null for none, unknown or one that
 * prints as 0.00%, which has no colour.
 * @param {number | null | undefined} value
 * @returns {"positive" | "negative" | null}
 */
export function moveTone(value) {
  if (value == null || !Number.isFinite(value) || Number(value.toFixed(2)) === 0) return null;
  return value > 0 ? "positive" : "negative";
}

/**
 * How the watched stocks moved: how many are up and down as printed, and the symbols with the
 * largest move first, those without a quote last.
 * @param {string[]} symbols
 * @param {(symbol: string) => number | null | undefined} changeOf
 */
export function watchMoves(symbols, changeOf) {
  const unique = [...new Set(symbols)];
  const size = (/** @type {string} */ symbol) => { const change = changeOf(symbol); return change == null ? -1 : Math.abs(change); };
  return {
    up: unique.filter((symbol) => moveTone(changeOf(symbol)) === "positive").length,
    down: unique.filter((symbol) => moveTone(changeOf(symbol)) === "negative").length,
    largest: unique.sort((a, b) => size(b) - size(a)),
  };
}

/** Up to this many watched stocks do not fill the Watchlist card's column on Home. */
const FEW_WATCHED = 5;

/** @param {string[]} symbols */
export function fewWatched(symbols) {
  return new Set(symbols).size <= FEW_WATCHED;
}

/** Heat tiles on Home: past this a long watchlist ran 25 rows down the page. The rest are on Watchlists. */
export const TILES_SHOWN = 24;

/** What the tiles hold: every other stock, or the largest moves among more than are shown. */
export function tilesLabel(/** @type {number} */ count) {
  return count > TILES_SHOWN ? "Largest moves" : "The rest";
}

/**
 * The news list's heading: how many of how many are listed when some are not, and the day the stage
 * and RS signals are of ("New signals · 6 of 29 · 24 Dec").
 * @param {{ shown: number, total: number, asOf: string | null }} list `asOf` as it is printed
 */
export function signalsHeading({ shown, total, asOf }) {
  return ["New signals", total > shown ? `${shown} of ${total}` : null, asOf].filter(Boolean).join(" · ");
}

/** The reads (lib/home-data.ts loadHome) each Home card is drawn from. */
const CARD_READS = {
  watchlist: ["watched"],
  signals: ["run", "shareholding", "deals", "coming-up", "signals"],
  indices: ["pulse"],
  breadth: ["breadth"],
  reported: ["season"],
  due: ["lined-up"],
};

/**
 * Which cards are short of a read that failed, so they say so instead of showing nothing, or
 * "watch your first stock" to a viewer whose list did not load. A Home kept before this has none.
 * @param {string[] | undefined} failed
 * @returns {Record<keyof typeof CARD_READS, boolean>}
 */
export function failedCards(failed) {
  const short = (/** @type {string[]} */ reads) => reads.some((read) => failed?.includes(read) ?? false);
  return /** @type {any} */ (Object.fromEntries(Object.entries(CARD_READS).map(([card, reads]) => [card, short(reads)])));
}
