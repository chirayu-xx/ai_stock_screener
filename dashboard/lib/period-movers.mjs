/**
 * The Movers page's periods. The day is the five-minute quotes (live_market);
 * the rest are each index's movers at the close, published by the breadth job
 * (workers/period_movers.py, `live/{MARKET}/period-movers.json`).
 */
export const MOVER_PERIODS = [
  { value: "d1", label: "1D" },
  { value: "w1", label: "1W" },
  { value: "m1", label: "1M" },
  { value: "y1", label: "1Y" },
  { value: "ytd", label: "YTD" },
];

const finite = (value) => typeof value === "number" && Number.isFinite(value);

/** A published mover in the live movers' shape: no tick, and no rating (the object carries none). */
function mover(row) {
  if (typeof row?.symbol !== "string" || !finite(row.price) || !finite(row.change_pct)) return null;
  return {
    symbol: row.symbol,
    company: typeof row.company === "string" ? row.company : null,
    price: row.price,
    change_pct: row.change_pct,
    rated: row.rated === true,
    rating: null,
  };
}

/**
 * One period's indices from the object, in the live movers' shape (no level and
 * no advance count: those are the session's), with the session they close on.
 * Null for the day, an unknown period, or an object without indices.
 *
 * @param {unknown} body
 * @param {string} period
 */
export function periodMovers(body, period) {
  const rows = /** @type {any} */ (body)?.rows;
  if (period === "d1" || !MOVER_PERIODS.some((p) => p.value === period) || !Array.isArray(rows)) return null;
  const indices = rows
    .filter((row) => typeof row?.name === "string")
    .map((row) => {
      const lists = row.periods?.[period];
      const side = (list) => (Array.isArray(list) ? list.map(mover).filter(Boolean) : []);
      return {
        name: row.name,
        members: finite(row.members) ? row.members : 0,
        level: null,
        change_pct: null,
        advances: 0,
        declines: 0,
        unchanged: 0,
        gainers: side(lists?.gainers),
        losers: side(lists?.losers),
      };
    });
  if (!indices.length) return null;
  const session = /** @type {any} */ (body).session;
  return { session: typeof session === "string" ? session : null, indices };
}

/**
 * The session's movers the quote worker stores each run (`live-market`, workers/live_quotes.py:
 * live_market()'s answer, its indices as `rows`, no rating) in live_market()'s shape, or null
 * when there is no object or it holds no index.
 *
 * @param {unknown} body
 */
export function storedLiveMarket(body) {
  const object = /** @type {any} */ (body);
  if (!Array.isArray(object?.rows) || !object.rows.length || typeof object.session !== "string") return null;
  return { session: object.session, fetched_at: object.fetched_at ?? null, traded_at: object.traded_at ?? null, indices: object.rows };
}
