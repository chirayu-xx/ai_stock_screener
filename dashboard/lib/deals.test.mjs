import assert from "node:assert/strict";
import { test } from "node:test";

import { dealNet, netByDate, netByStock, netSide, uniqueDeals } from "./deals.mjs";

const deal = (kind, client, side, quantity, price = 417, deal_date = "2026-11-27", symbol = "IGIL") => ({
  kind, client_name: client, side, quantity, price, deal_date, symbol,
});

// IGIL, 27 Nov 2026, as NSE listed it: BCP's two sales in both lists, seven block buyers.
const IGIL = [
  deal("bulk", "BCP ASIA II TOPCO PTE . LTD .", "SELL", 3358015),
  deal("bulk", "BCP ASIA II TOPCO PTE. LTD.", "SELL", 3358016),
  deal("bulk", "OLD BRIDGE MUTUAL FUND", "BUY", 2400000),
  deal("block", "BCP ASIA II TOPCO PTE . LTD .", "SELL", 3358015),
  deal("block", "BCP ASIA II TOPCO PTE. LTD.", "SELL", 3358016),
  deal("block", "OLD BRIDGE MUTUAL FUND", "BUY", 2400000),
  deal("block", "ASHOKA INDIA EQUITY INVESTMENT TRUST PLC", "BUY", 599521),
  deal("block", "CITIGROUP GLOBAL MARKETS SINGAPORE PTE LIMITED", "BUY", 719425),
  deal("block", "MORGAN STANLEY ASIA SINGAPORE PTE", "BUY", 599521),
  deal("block", "STALLION ASSET PRIVATE LIMITED", "BUY", 1198522),
  deal("block", "SUSQUEHANNA PACIFIC PTY LTD", "BUY", 599521),
  deal("block", "WHITEOAK CAPITAL MUTUAL FUND", "BUY", 599521),
];

test("a trade in both lists counts once, keeping the block copy", () => {
  const kept = uniqueDeals(IGIL);
  assert.equal(kept.length, 9);
  assert.ok(kept.every((d) => d.kind === "block"));
});

test("equal tranches in one list stay two trades", () => {
  const tranche = deal("block", "SELLER", "SELL", 1000);
  assert.equal(uniqueDeals([tranche, { ...tranche }, { ...tranche, kind: "bulk" }]).length, 2);
});

test("a block cross with both sides named nets to even and keeps its size", () => {
  const { net, traded, trades, last } = dealNet(IGIL);
  assert.equal(netSide(net), "even");
  assert.equal(Math.round(traded / 1e7), 280);
  assert.equal(trades, 9);
  assert.equal(last, "2026-11-27");
});

test("netSide reads a net in rupees", () => {
  assert.equal(netSide(2e7), "buy");
  assert.equal(netSide(-2e7), "sell");
  assert.equal(netSide(99_999), "even");
});

test("stocks rank by the size of their net, evens last by value traded", () => {
  const rows = netByStock([
    ...IGIL,
    deal("bulk", "A FUND", "BUY", 100000, 500, "2026-11-30", "SHADOWFAX"),
    deal("bulk", "B FUND", "SELL", 300000, 500, "2026-11-28", "TCS"),
    deal("block", "C", "BUY", 1000, 100, "2026-11-28", "SMALL"),
    deal("block", "D", "SELL", 1000, 100, "2026-11-28", "SMALL"),
  ]);
  assert.deepEqual(rows.map((r) => r.symbol), ["TCS", "SHADOWFAX", "IGIL", "SMALL"]);
  assert.equal(netSide(rows[0].net), "sell");
  assert.equal(rows[1].last, "2026-11-30");
});

test("days group newest first, each with its net and its trades once", () => {
  const days = netByDate([deal("bulk", "A FUND", "BUY", 100000, 500, "2026-11-30"), ...IGIL]);
  assert.deepEqual(days.map((d) => d.date), ["2026-11-30", "2026-11-27"]);
  assert.equal(netSide(days[0].net), "buy");
  assert.equal(days[1].deals.length, 9);
  assert.equal(netSide(days[1].net), "even");
});
