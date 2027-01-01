/*
 * The price server: one Durable Object a market, beside the price files, holding what it has read
 * in memory (lib/list-prices.mjs). It stores nothing. A Worker of its own (wrangler.prices.jsonc),
 * reached only through the site's LIST_PRICES binding: Cloudflare gives no preview URL to a Worker
 * that holds such a class, and the site's branches are previewed at theirs.
 */
import { DurableObject } from "cloudflare:workers";

import { priceShelf } from "./lib/list-prices.mjs";

export class ListPrices extends DurableObject {
  // One object a market (lib/list-prices.mjs closesReader), so one shelf.
  closes(market, symbols, from) {
    this.read ??= priceShelf(this.env.MARKET_DATA, market);
    return this.read(symbols, from);
  }
}

const worker = { fetch: () => new Response(null, { status: 404 }) };
export default worker;
