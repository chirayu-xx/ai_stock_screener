import assert from "node:assert/strict";
import test from "node:test";

import { BLEND_QUERY, BLEND_WEIGHTS, blendMix, blendText } from "./cupel-blend.mjs";
import { applyView, removeView, viewIsActive } from "./view-match.mjs";

test("the mix is the owner's weights as shares, largest first, summing to 100", () => {
  assert.deepEqual(
    blendMix().map((entry) => [entry.label, entry.share]),
    [["Earnings call", 33], ["Momentum", 20], ["Quality", 17], ["Growth", 17], ["Value", 10], ["Steadiness", 3]],
  );
  assert.equal(blendMix().reduce((sum, entry) => sum + entry.share, 0), 100);
});

test("the words name every share", () => {
  assert.equal(blendText(), "earnings call 33%, momentum 20%, quality 17%, growth 17%, value 10%, steadiness 3%");
});

test("the pinned button turns the blend on and off without touching other filters", () => {
  const on = applyView(new URLSearchParams("sector=Banks&page=3"), BLEND_QUERY);
  assert.ok(viewIsActive(on, BLEND_QUERY));
  assert.equal(on.get("sector"), "Banks");
  assert.equal(on.get("page"), null);
  const off = removeView(on, BLEND_QUERY);
  assert.ok(!viewIsActive(off, BLEND_QUERY));
  assert.equal(off.toString(), "sector=Banks");
});

test("the weights are the query's mix, as the stock page's rose asks scoreRun for them", () => {
  assert.deepEqual({ ...BLEND_WEIGHTS }, { q: 25, g: 25, m: 30, v: 15, r: 5, c: 50 });
});
