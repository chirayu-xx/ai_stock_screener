/**
 * The landing page's stock search and the sign-up screen a stock link opens for a stranger.
 * The names are public/stock-names.json, India only: [symbol, company], largest company first.
 */
import { listing } from "./listing.mjs";
import { rank } from "./search.mjs";

export const STOCK_NAMES_URL = "/stock-names.json";

/** @typedef {{ s: string, c: string, r: number }} StockName */

/** The market's facts object ({fields, rows}) as the list the landing page loads. */
export function stockNames({ fields, rows }) {
  const [symbol, company, cap] = ["symbol", "company", "market_cap"].map((name) => fields.indexOf(name));
  return [...rows]
    .sort((a, b) => (b[cap] ?? 0) - (a[cap] ?? 0))
    .map((row) => [row[symbol], String(row[company] ?? row[symbol]).replace(/\s+(Limited|Ltd\.?)$/i, "")]);
}

/** Up to five stocks a search term finds, by the app's own search rule, the larger company first.
 * @param {[string, string][]} names
 * @param {string} term
 * @returns {StockName[]}
 */
export function findStocks(names, term) {
  return rank(names.map(([s, c], r) => ({ s, c, r })), term, 5);
}

/** Where a stranger goes to see a stock: sign-up, then that stock's page. */
export function stockSignUpHref(symbol) {
  return `/login?${new URLSearchParams({ trial: "1", next: `/ind/stocks/${encodeURIComponent(symbol)}` })}`;
}

/**
 * The ticker a sign-in's `next` leads to, or null when it is not a stock's page. Read from the
 * URL, so only an exchange symbol passes: nobody can put their own words on the sign-up screen.
 * @param {string | null | undefined} next
 */
export function stockOfNext(next) {
  const found = /^\/(?:ind|us|nse)\/stocks\/([^/?#]+)/.exec(next ?? "");
  if (!found) return null;
  try {
    const symbol = decodeURIComponent(found[1]).toUpperCase();
    return /^[A-Z0-9][A-Z0-9&._-]{0,19}$/.test(symbol) ? listing(symbol).ticker : null;
  } catch {
    return null;
  }
}
