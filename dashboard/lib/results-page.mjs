/**
 * The Results page's own rules, read in the browser (components/results/results-view.tsx).
 */

/** Cards per step of "Show more", and the most one page will hold. */
export const PAGE_SIZE = 30;
export const MAX_SHOWN = 300;
/** Results a growth filter reads before it filters: more than a quarter's NSE filings. */
export const GROWTH_SCAN = 4000;
/** The US keeps five quarters of each company (storage side), so the picker offers five. */
export const US_QUARTERS = 5;

/**
 * How many cards `?shown=` asks for: a whole number of pages, at least one, at most `MAX_SHOWN`.
 * @param {string | string[] | undefined} value
 * @returns {number}
 */
export function shownCount(value) {
  const parsed = Number.parseInt(Array.isArray(value) ? (value[0] ?? "") : (value ?? ""), 10);
  if (!Number.isFinite(parsed) || parsed <= PAGE_SIZE) return PAGE_SIZE;
  return Math.min(MAX_SHOWN, Math.ceil(parsed / PAGE_SIZE) * PAGE_SIZE);
}

/**
 * A URL's query as the server's `searchParams` gave it: a repeated key is a list.
 * @param {URLSearchParams} params
 * @returns {Record<string, string | string[]>}
 */
export function queryRecord(params) {
  /** @type {Record<string, string | string[]>} */
  const out = {};
  for (const [key, value] of params) {
    const held = out[key];
    out[key] = held === undefined ? value : Array.isArray(held) ? [...held, value] : [held, value];
  }
  return out;
}

/**
 * The query of the "Show more" link: the same query, one page more.
 * @param {URLSearchParams} params
 * @param {number} shown
 * @returns {string}
 */
export function moreQuery(params, shown) {
  const next = new URLSearchParams(params);
  next.set("shown", String(shown + PAGE_SIZE));
  return next.toString();
}
