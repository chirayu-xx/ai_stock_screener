import assert from "node:assert/strict";
import test from "node:test";

import { STATUS_LABEL, historyProgress, showsNotRated, statusDetail, trailingLists } from "./new-listings.mjs";

const rupees = (value) => (value == null ? "—" : `₹${value / 1e5} L`);

const base = { sessions_required: 60, turnover_floor: 50_00_000 };

test("short history says how many sessions remain", () => {
  const detail = statusDetail({ ...base, status: "insufficient_history", sessions: 12 }, rupees);
  assert.match(detail, /^12 of the 60 sessions/);
  assert.match(detail, /about 48 more trading days/);
});

test("singular day when one session remains", () => {
  assert.match(
    statusDetail({ ...base, status: "insufficient_history", sessions: 59 }, rupees),
    /about 1 more trading day\./,
  );
});

test("liquidity floor names both the stock's turnover and the floor", () => {
  const detail = statusDetail(
    { ...base, status: "below_liquidity_floor", sessions: 90, median_turnover_20d: 12_00_000 },
    rupees,
  );
  assert.match(detail, /₹12 L a day/);
  assert.match(detail, /₹50 L floor/);
});

test("every status has a label and a sentence", () => {
  for (const status of Object.keys(STATUS_LABEL)) {
    assert.ok(statusDetail({ ...base, status, sessions: 1 }, rupees).length > 10);
  }
});

test("history progress is clamped", () => {
  assert.equal(historyProgress({ ...base, sessions: 30 }), 0.5);
  assert.equal(historyProgress({ ...base, sessions: 90 }), 1);
  assert.equal(historyProgress({ ...base, sessions: null }), 0);
});

test("Not rated rows follow a name search but no other filter", () => {
  const plain = { q: "tcs", rating: [], sector: [], actionableOnly: false, sort: "final_score", dir: "desc", page: 3, hiddenColumns: ["pe"], density: "compact" };
  assert.equal(showsNotRated(plain), true);
  assert.equal(showsNotRated({ ...plain, rating: ["BUY"] }), false);
  assert.equal(showsNotRated({ ...plain, minScore: 60 }), false);
  assert.equal(showsNotRated({ ...plain, minScore: 0 }), false);
  assert.equal(showsNotRated({ ...plain, buyEligibleOnly: true }), false);
  assert.equal(showsNotRated({ ...plain, sector: ["Banks"] }), false);
});

test("the unrated lists follow only the grid's last page", () => {
  assert.deepEqual(trailingLists("NSE", 250, 100, { page: 2 }), { notRated: false, unrated: false });
  assert.deepEqual(trailingLists("NSE", 250, 100, { page: 3 }), { notRated: true, unrated: true });
  // No page in the URL is page 1; an empty grid's only page is its last.
  assert.deepEqual(trailingLists("NSE", 80, 100, {}), { notRated: true, unrated: true });
  assert.deepEqual(trailingLists("NSE", 0, 100, {}), { notRated: true, unrated: true });
});

test("recent listings not yet rated are NSE's alone", () => {
  assert.deepEqual(trailingLists("US", 80, 100, {}), { notRated: false, unrated: true });
});

test("a filter that narrows the grid drops both lists; a search or sort does not", () => {
  assert.deepEqual(trailingLists("NSE", 80, 100, { sector: ["Energy"] }), { notRated: false, unrated: false });
  assert.deepEqual(trailingLists("NSE", 80, 100, { q: "tata", sort: "symbol", sector: [] }), { notRated: true, unrated: true });
});

test("no range set is no filter: parseFilters always returns `ranges: {}`", () => {
  assert.equal(showsNotRated({ ranges: {}, sector: [], weights: undefined }), true);
  assert.equal(showsNotRated({ ranges: { pe: { max: 20 } } }), false);
});
