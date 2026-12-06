import assert from "node:assert/strict";
import test from "node:test";

import { shareholdingMoves, trendPoints } from "./home-watch.mjs";

const filing = (symbol, period_end, promoter, fii, dii) => ({ symbol, period_end, promoter, fii, dii });

test("shareholdingMoves compares with the previous quarter and ranks by size", () => {
  const moves = shareholdingMoves([
    filing("AAA", "2026-06-30", 50, 10, 5),
    filing("AAA", "2026-09-30", 50.02, 12.5, 5),
    filing("BBB", "2026-06-30", 40, 10, 5),
    filing("BBB", "2026-09-30", 38, 10, 5.5),
    filing("CCC", "2026-09-30", 30, 10, 5), // no prior quarter
    filing("DDD", "2026-06-30", 30, 10, 5),
    filing("DDD", "2026-09-30", 30.05, 10, 5), // rounding
  ]);
  assert.deepEqual(moves.map((m) => m.symbol), ["AAA", "BBB"]);
  assert.equal(moves[0].fii, 2.5);
  assert.equal(moves[1].promoter, -2);
});

test("shareholdingMoves leaves an unreported group null, not zero", () => {
  const [move] = shareholdingMoves([filing("AAA", "2026-06-30", 50, null, 5), filing("AAA", "2026-09-30", 49, 3, 5)]);
  assert.equal(move.fii, null);
  assert.equal(move.promoter, -1);
});

test("trendPoints spans the box and needs two values", () => {
  assert.equal(trendPoints([1], 10, 10), "");
  assert.equal(trendPoints([1, 3], 10, 10), "0.0,10.0 10.0,0.0");
});
