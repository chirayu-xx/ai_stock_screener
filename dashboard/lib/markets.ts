/**
 * The markets this dashboard serves.
 *
 * Mirrors `screener/markets.py`, which is the source of truth for everything
 * the pipeline does with a market. What lives here is only what the browser
 * needs: the URL segment, the label, and how to render money.
 *
 * Two identifiers, deliberately:
 *
 *  - `slug` is the URL segment, lowercase, because `/ind` reads better than
 *    `/IND` and a path is not the place to be shouting. India's is `ind`, not
 *    `nse`: the market holds the companies listed on BSE alone as well, and
 *    `/nse/...` redirects to it (next.config.ts) so older links still open.
 *  - `code` is what the database stores, uppercase, matching the `market`
 *    column's check constraint.
 *
 * Conflating them would mean a case-folding call at every query site, and one
 * of them would eventually be forgotten.
 */

export const MARKET_SLUGS = ["ind", "us"] as const;

export type MarketSlug = (typeof MARKET_SLUGS)[number];
export type MarketCode = "NSE" | "US";

export type Market = {
  slug: MarketSlug;
  code: MarketCode;
  /** Short label for the market switch and badges. */
  label: string;
  /** Longer name, for tooltips and screen readers. */
  name: string;
  currencySymbol: string;
  locale: string;
  /**
   * Which magnitude convention scales a large figure. Indian sources read
   * crore and lakh; a reader comparing a US market cap against any US source
   * expects billions and millions. Using one for both misreads by orders of
   * magnitude, which is the same reason `format.ts` never used a bare
   * `toLocaleString`.
   */
  scale: "indian" | "western";
  /**
   * Decimals for a price in a dense list -- the grid, the movers panels.
   * Rupee prices are typically in the hundreds or thousands, where paise are
   * noise at a glance. Dollar prices cluster in the tens, where dropping the
   * cents hides real movement: $34.47 and $34.02 would both read as $34. Full
   * detail views always show two.
   */
  listPriceDigits: number;
  /**
   * The index relative strength is measured against. Mirrors
   * `benchmark_symbol` in `screener/markets.py`.
   */
  benchmark: string;
  /**
   * The exchange's clock, for the time of a live quote. Mirrors `timezone`
   * in `screener/markets.py`.
   */
  timezone: string;
  /** How that clock is labelled beside a time: "11:45 IST". */
  timezoneLabel: string;
  /**
   * The regular session in that clock, "HH:MM". Mirrors `session_open` and
   * `session_close` in `screener/markets.py`; a live quote that has stopped
   * outside these hours is a closed market, inside them a delayed one.
   */
  sessionOpen: string;
  sessionClose: string;
  /**
   * Whether the Market page lists today's movers by index. Mirrors a
   * non-empty `live_indices` in `screener/markets.py`; where it is false the
   * page reserves no space for them.
   */
  liveIndices: boolean;
  /**
   * Whether the exchange-only evidence is collected: impact cost, the
   * red-flag feed and call recordings. The US workflow switches the first two
   * off (`NSE_LIQUIDITY_ENABLED`, `RED_FLAG_ENRICHMENT_ENABLED`) and has no
   * recording source, so a US row's fields for them are empty
   * by construction, not unreported -- a page says so once rather than
   * printing a panel of dashes.
   */
  nseEvidence: boolean;
};

export const MARKETS: Record<MarketSlug, Market> = {
  ind: {
    slug: "ind",
    code: "NSE",
    // NSE's list plus the companies listed on BSE alone. The code stays "NSE":
    // it keys every stored row and the pipeline's MARKET.
    label: "India",
    name: "India · NSE & BSE",
    currencySymbol: "₹",
    locale: "en-IN",
    scale: "indian",
    listPriceDigits: 0,
    benchmark: "Nifty 500",
    timezone: "Asia/Kolkata",
    timezoneLabel: "IST",
    sessionOpen: "09:15",
    sessionClose: "15:30",
    liveIndices: true,
    nseEvidence: true,
  },
  us: {
    slug: "us",
    code: "US",
    label: "US",
    name: "United States · NYSE & Nasdaq",
    currencySymbol: "$",
    locale: "en-US",
    scale: "western",
    listPriceDigits: 2,
    benchmark: "S&P 500",
    timezone: "America/New_York",
    timezoneLabel: "ET",
    sessionOpen: "09:30",
    sessionClose: "16:00",
    liveIndices: true,
    nseEvidence: false,
  },
};

export const DEFAULT_MARKET_SLUG: MarketSlug = "ind";
export const DEFAULT_MARKET = MARKETS[DEFAULT_MARKET_SLUG];

export const MARKET_LIST: readonly Market[] = MARKET_SLUGS.map(
  (slug) => MARKETS[slug],
);

export function isMarketSlug(value: unknown): value is MarketSlug {
  return (
    typeof value === "string" &&
    (MARKET_SLUGS as readonly string[]).includes(value.toLowerCase())
  );
}

/**
 * Resolve a `[market]` route parameter, or null when it names no market.
 *
 * Returning null rather than defaulting is deliberate: the layout turns it
 * into a 404. Quietly serving NSE data under `/nyse` would be worse than a
 * missing page, because nothing on screen would say which market it is.
 */
export function marketFromSlug(value: unknown): Market | null {
  if (!isMarketSlug(value)) return null;
  return MARKETS[value.toLowerCase() as MarketSlug];
}

/** Build an in-market path: `marketPath("us", "/movers")` -> `/us/movers`. */
/** The market a code names. */
export function marketOf(code: MarketCode): Market {
  return MARKET_LIST.find((market) => market.code === code)!;
}

export function marketPath(slug: MarketSlug, path = ""): string {
  const suffix = path === "/" ? "" : path;
  return `/${slug}${suffix}`;
}

/**
 * Swap the market segment of the current path, keeping the destination.
 *
 * Switching market on the Movers page should stay on Movers rather than
 * bouncing to the grid. A stock detail page is the exception -- the same
 * ticker is a different company across markets, and `/us/stocks/RELIANCE` is
 * not a page -- so those fall back to that market's screener.
 */
export function switchMarketPath(pathname: string, next: MarketSlug): string {
  const segments = pathname.split("/").filter(Boolean);
  if (!segments.length || !isMarketSlug(segments[0])) return marketPath(next);

  const rest = segments.slice(1);
  if (rest[0] === "stocks") return marketPath(next);
  return marketPath(next, rest.length ? `/${rest.join("/")}` : "");
}
