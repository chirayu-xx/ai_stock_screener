import assert from "node:assert/strict";
import { test } from "node:test";

import { MOVER_PERIODS, periodMovers, storedLiveMarket } from "./period-movers.mjs";

const body = {
  session: "2026-12-02",
  rows: [
    {
      name: "Nifty 50",
      members: 50,
      periods: {
        m1: {
          gainers: [{ symbol: "MAXHEALTH", company: "Max Healthcare", price: 1110, change_pct: 12.4, rated: true }, { symbol: "BAD", price: null, change_pct: 3 }],
          losers: [{ symbol: "GRASIM", company: null, price: 3038, change_pct: -6.1, rated: false }],
        },
      },
    },
    { members: 3 },
  ],
};

test("the periods are the day and the four published at the close", () => {
  assert.deepEqual(MOVER_PERIODS.map((p) => p.label), ["1D", "1W", "1M", "1Y", "YTD"]);
});

test("a period's indices take the live movers' shape, usable rows only", () => {
  const month = periodMovers(body, "m1");
  assert.equal(month.session, "2026-12-02");
  assert.equal(month.indices.length, 1);
  const [index] = month.indices;
  assert.equal(index.level, null);
  assert.equal(index.members, 50);
  assert.deepEqual(index.gainers, [{ symbol: "MAXHEALTH", company: "Max Healthcare", price: 1110, change_pct: 12.4, rated: true, rating: null }]);
  assert.equal(index.losers[0].rated, false);
  assert.deepEqual(periodMovers(body, "ytd").indices[0].gainers, []);
});

test("the day, an unknown period or a missing object has no published movers", () => {
  assert.equal(periodMovers(body, "d1"), null);
  assert.equal(periodMovers(body, "q1"), null);
  assert.equal(periodMovers(null, "m1"), null);
  assert.equal(periodMovers({ rows: [] }, "m1"), null);
});

test("the stored live movers read as live_market()'s answer, or null without an index", () => {
  const indices = [{ name: "Nifty 50", gainers: [], losers: [] }];
  assert.deepEqual(storedLiveMarket({ session: "2026-12-18", fetched_at: "t", rows: indices }), {
    session: "2026-12-18",
    fetched_at: "t",
    traded_at: null,
    indices,
  });
  assert.equal(storedLiveMarket({ session: "2026-12-18", rows: [] }), null);
  assert.equal(storedLiveMarket({ rows: indices }), null);
  assert.equal(storedLiveMarket(null), null);
});
