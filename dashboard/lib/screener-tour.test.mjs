import assert from "node:assert/strict";
import test from "node:test";

import { tourDue, tourSeen, tourSteps } from "./screener-tour.mjs";

test("the Blend leads the tour on the factor model and is left out without it", () => {
  assert.deepEqual(tourSteps({ factorModel: true }).map((step) => step.id), ["blend", "score", "filters", "views"]);
  assert.deepEqual(tourSteps({ factorModel: false }).map((step) => step.id), ["score", "filters", "views"]);
});

test("the tour opens until it is skipped or finished once", () => {
  assert.equal(tourDue(null), true);
  assert.equal(tourDue("old"), true);
  assert.equal(tourDue(tourSeen()), false);
});

test("every step is short and says nothing a non-admin may not see", () => {
  for (const step of tourSteps({ factorModel: true })) {
    assert.ok(step.body.length <= 120, step.id);
    assert.doesNotMatch(`${step.title} ${step.body}`, /\b(buy|sell|rating|recommend)/i, step.id);
  }
});
