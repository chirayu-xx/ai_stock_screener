import { test } from "node:test";
import assert from "node:assert/strict";

import { choicesFor } from "./screener-choices.mjs";

const liquidity = (market) => choicesFor(market).find((choice) => choice.key === "liq");
const values = (market) => liquidity(market).options.map((option) => option.value);

test("each market offers one of every choice", () => {
  for (const market of ["NSE", "US"]) {
    assert.deepEqual(choicesFor(market).map((choice) => choice.key), ["board", "liq", "dcf", "guide"], market);
  }
});

test("each market's liquidity grades are the values its run writes", () => {
  // screener/liquidity.py: NSE's impact-cost groups, and turnover grades where the exchange has none.
  // US, Dec 2026: the US was offered NSE's groups, which no US row carries, so the filter emptied the grid.
  assert.deepEqual(values("NSE"), ["Group I - liquid", "Group II - less liquid", "Group III - illiquid", "Proxy only"]);
  assert.deepEqual(values("US"), ["Turnover - liquid", "Turnover - less liquid", "Turnover - illiquid"]);
  assert.deepEqual(liquidity("US").options.map((option) => option.label), ["Liquid", "Less liquid", "Illiquid"]);
});
