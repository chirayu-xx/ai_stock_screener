import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { oauthRedirectTo } from "./google-sign-in.mjs";
import { isKnownPath, isPrivatePath } from "./site-routes.mjs";
import { STOCK_NAMES_URL, findStocks, stockNames, stockOfNext, stockSignUpHref } from "./stock-names.mjs";

test("the names are the largest company first, without the legal suffix", () => {
  const facts = { fields: ["symbol", "company", "industry", "market_cap"], rows: [["SMALL", "Small Ltd.", null, null], ["BEL", "Bharat Electronics Limited", "Defence", 9], ["NONAME", null, null, 1]] };
  assert.deepEqual(stockNames(facts), [["BEL", "Bharat Electronics"], ["NONAME", "NONAME"], ["SMALL", "Small"]]);
});

test("the published list finds what people type", () => {
  const names = JSON.parse(readFileSync(new URL("../public/stock-names.json", import.meta.url), "utf8"));
  const first = (term) => findStocks(names, term)[0]?.s;
  assert.deepEqual(["bel", "bharat electronics", "reliance", "hdfc bank", "m&m", "bajaj auto"].map(first), ["BEL", "BEL", "RELIANCE", "HDFCBANK", "M&M", "BAJAJ-AUTO"]);
  assert.ok(findStocks(names, "tata").length === 5);
  assert.deepEqual(findStocks(names, "  "), []);
  assert.deepEqual(findStocks(names, "zzzzqq"), []);
});

test("a stock found leads to sign-up and then to that stock, whatever its ticker holds", () => {
  for (const symbol of ["BEL", "M&M", "BAJAJ-AUTO", "NSE.BO"]) {
    const url = new URL(stockSignUpHref(symbol), "https://cupel.in");
    const next = url.searchParams.get("next");
    assert.equal(url.searchParams.get("trial"), "1");
    assert.equal(next, `/ind/stocks/${encodeURIComponent(symbol)}`);
    assert.equal(stockOfNext(next), symbol.replace(".BO", ""));
    assert.equal(new URL(oauthRedirectTo("https://cupel.in", next)).searchParams.get("next"), next);
  }
});

test("only a stock's page names a stock, and only an exchange symbol is ever shown", () => {
  assert.equal(stockOfNext("/us/stocks/aapl?tab=calls"), "AAPL");
  for (const next of [null, undefined, "", "/ind", "/ind/screener", "/screener", "https://x.example/ind/stocks/BEL", "/ind/stocks/", "/ind/stocks/%E0%A4%A", "/ind/stocks/Call%20this%20number", "/ind/stocks/%3Cb%3E"]) {
    assert.equal(stockOfNext(next), null, String(next));
  }
});

test("a signed-out visitor may load the name list", () => {
  assert.ok(isKnownPath(STOCK_NAMES_URL) && !isPrivatePath(STOCK_NAMES_URL));
});
