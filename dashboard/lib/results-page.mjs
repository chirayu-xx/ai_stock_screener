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

/**
 * The run's company facts from `facts/{MARKET}/latest.json` (storage/dashboard_repository.py
 * put_company_facts): rows are arrays in `fields` order. Null for an object of another shape.
 * @param {{ run_date?: string, fields?: string[], rows?: unknown[][] } | null} object
 * @returns {{ symbol: string, company: string | null, industry: string | null, market_cap: number | null, turnover: number | null, pe_ratio: number | null, logo_domain: string | null }[] | null}
 */
export function factsFromObject(object) {
  const fields = object?.fields;
  if (!Array.isArray(fields) || !Array.isArray(object?.rows) || !fields.includes("symbol")) return null;
  const at = (name) => fields.indexOf(name);
  const value = (row, name) => (at(name) < 0 ? null : (row[at(name)] ?? null));
  return object.rows.map((row) => ({
    symbol: /** @type {string} */ (value(row, "symbol")),
    company: value(row, "company"),
    industry: value(row, "industry"),
    market_cap: value(row, "market_cap"),
    turnover: value(row, "median_turnover_20d_inr"),
    pe_ratio: value(row, "pe_ratio"),
    logo_domain: value(row, "logo_domain"),
  }));
}
