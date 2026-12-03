/**
 * Bulk and block deals read as nets: each trade once, then named buys less named
 * sells, beside the value that changed hands.
 *
 * NSE names both sides of a block deal, so across every client a stock's net is
 * near zero whenever both sides were named; `traded` (the larger of the two
 * sides) keeps the size of such a cross in view. NSE also lists a block deal that
 * crosses 0.5% of the shares in its bulk list: a trade in both lists (same day,
 * client, side, quantity and price) counts once, while two identical trades in
 * one list stay two (a block sold in equal tranches). workers/fpi_flows.py
 * `unique_deals` is the same rule for the Flows page.
 */

/** Under this many rupees (₹0.01 Cr, the smallest amount the app prints) a net is even. */
export const EVEN_RUPEES = 1e5;

const value = (deal) => Number(deal.quantity) * Number(deal.price);
const isBuy = (deal) => /^b/i.test(String(deal.side));

/** `items` grouped by `keyOf`, groups in first-seen order. */
function groupBy(items, keyOf) {
  const groups = new Map();
  for (const item of items) {
    const key = keyOf(item);
    const group = groups.get(key);
    if (group) group.push(item);
    else groups.set(key, [item]);
  }
  return groups;
}

function tradeKey(deal) {
  const client = String(deal.client_name ?? "").split(/\s+/).filter(Boolean).join(" ");
  return [deal.deal_date, deal.symbol ?? "", client, String(deal.side).toUpperCase(), Number(deal.quantity), Number(deal.price)].join("|");
}

/**
 * Each trade once, in the order first seen. Of a trade both lists carry, the
 * block copy is kept.
 *
 * @template {{deal_date: string, client_name: string, side: string, quantity: number, price: number, kind?: string, symbol?: string}} D
 * @param {D[]} deals
 * @returns {D[]}
 */
export function uniqueDeals(deals) {
  return [...groupBy(deals, tradeKey).values()].flatMap((copies) => {
    const kinds = [...groupBy(copies, (deal) => deal.kind ?? "").entries()];
    return kinds.reduce((kept, entry) =>
      entry[1].length > kept[1].length || (entry[1].length === kept[1].length && entry[0] === "block") ? entry : kept,
    )[1];
  });
}

/**
 * Named buys less named sells, the value that changed hands, the trade count
 * and the newest date, over `deals` (rupees).
 *
 * @param {{deal_date: string, client_name: string, side: string, quantity: number, price: number, kind?: string}[]} deals
 */
export function dealNet(deals) {
  let bought = 0;
  let sold = 0;
  let last = null;
  const trades = uniqueDeals(deals);
  for (const deal of trades) {
    if (isBuy(deal)) bought += value(deal);
    else sold += value(deal);
    if (!last || deal.deal_date > last) last = deal.deal_date;
  }
  return { net: bought - sold, traded: Math.max(bought, sold), trades: trades.length, last };
}

/** "buy", "sell" or "even" for a net in rupees. */
export function netSide(net) {
  return Math.abs(net) < EVEN_RUPEES ? "even" : net > 0 ? "buy" : "sell";
}

/**
 * One row per stock: its net, value traded, trades and newest date; the largest
 * net first, then the stocks that net to even, largest traded first.
 *
 * @param {{symbol: string, deal_date: string, client_name: string, side: string, quantity: number, price: number, kind?: string}[]} deals
 */
export function netByStock(deals) {
  return [...groupBy(deals, (deal) => deal.symbol).entries()]
    .map(([symbol, rows]) => ({ symbol, ...dealNet(rows) }))
    .sort((a, b) => {
      const evenA = netSide(a.net) === "even";
      const evenB = netSide(b.net) === "even";
      if (evenA !== evenB) return evenA ? 1 : -1;
      return Math.abs(b.net) - Math.abs(a.net) || b.traded - a.traded;
    });
}

/**
 * One group per session, newest first: the day's net and value traded, and its
 * trades (each once) in the order given.
 *
 * @template {{deal_date: string, client_name: string, side: string, quantity: number, price: number, kind?: string}} D
 * @param {D[]} deals
 * @returns {{ date: string, net: number, traded: number, trades: number, deals: D[] }[]}
 */
export function netByDate(deals) {
  return [...groupBy(uniqueDeals(deals), (deal) => deal.deal_date).entries()]
    .sort(([a], [b]) => b.localeCompare(a))
    .map(([date, rows]) => ({ date, ...dealNet(rows), deals: rows }));
}
