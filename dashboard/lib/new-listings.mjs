/**
 * Why a recent listing has no rating yet, in plain words.
 *
 * The statuses come from workers/new_listings.py, which applies the screener's
 * own admission rules. The copy states the rule and the stock's position
 * against it, so "not rated" never reads as "the screener missed this".
 *
 * Sessions are the price source's count, not days since the listing date --
 * a company re-dated onto the NSE mainboard can have far less vendor history
 * than its listing date suggests, and the vendor's count is what the 60-session
 * rule sees. The copy says "sessions of price history" for that reason.
 */

/** Short chip label. */
export const STATUS_LABEL = {
  insufficient_history: "Building history",
  below_liquidity_floor: "Below liquidity floor",
  no_price_data: "Awaiting prices",
  pending_run: "Next run",
};

/**
 * One-sentence explanation. `formatTurnover` renders a rupee amount in the
 * market's convention (the caller owns formatting so this stays pure).
 */
export function statusDetail(row, formatTurnover) {
  const need = row.sessions_required;
  const have = row.sessions ?? 0;
  switch (row.status) {
    case "insufficient_history": {
      const left = Math.max(0, need - have);
      return (
        `${have} of the ${need} sessions of price history the model needs. ` +
        `It is rated automatically after about ${left} more trading ${left === 1 ? "day" : "days"}.`
      );
    }
    case "below_liquidity_floor":
      return (
        `Has enough history, but 20-day turnover of ${formatTurnover(row.median_turnover_20d)} a day ` +
        `is under the ${formatTurnover(row.turnover_floor)} floor the screener requires to rate a stock.`
      );
    case "no_price_data":
      return "The price source has no trading history for this symbol yet.";
    case "pending_run":
      return "Meets the history and turnover minimums; it should be rated in an upcoming run.";
    default:
      return "Not rated in the latest run.";
  }
}

/** Progress toward the session minimum, 0-1, for the history bar. */
export function historyProgress(row) {
  if (!row.sessions_required) return 0;
  return Math.max(0, Math.min(1, (row.sessions ?? 0) / row.sessions_required));
}

// Settings that shape the view without narrowing which companies it holds.
const NOT_A_FILTER = new Set(["q", "sort", "dir", "page", "hiddenColumns", "density"]);

/**
 * Whether the grid appends its Not rated rows. They have no score, rating,
 * rank or sector to meet a filter on, so any narrowing other than the name
 * search drops them; an unfiltered or name-searched grid keeps them.
 *
 * @param {Record<string, unknown>} filters parsed screener filters
 */
export function showsNotRated(filters) {
  return Object.entries(filters).every(([key, value]) => {
    if (NOT_A_FILTER.has(key)) return true;
    // `ranges` is an object keyed by the ranges set: none set is `{}`, as parseFilters returns it.
    return value === undefined || value === null || value === false ||
      (Array.isArray(value) && value.length === 0) ||
      (typeof value === "object" && !Array.isArray(value) && Object.keys(value).length === 0);
  });
}

/**
 * Which lists follow the screener's grid: only after its last page, and only while no filter
 * narrows it (an unrated row has nothing a score or sector filter could match). The recent
 * listings not yet rated are NSE's alone (workers/new_listings.py).
 *
 * @param {string} market a market code
 * @param {number} total the grid's row count under the filters
 * @param {number} pageSize rows a page
 * @param {Record<string, unknown> & { page?: number }} filters parsed screener filters
 */
export function trailingLists(market, total, pageSize, filters) {
  const shown = (filters.page ?? 1) >= Math.ceil(total / pageSize) && showsNotRated(filters);
  return { notRated: shown && market === "NSE", unrated: shown };
}
