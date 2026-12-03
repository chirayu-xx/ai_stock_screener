import assert from "node:assert/strict";
import { test } from "node:test";

import { FLOOR, STRONG, heatFill, heatInk, heatMix } from "./heat.mjs";

test("zero is the neutral tile and any move starts at the floor", () => {
  assert.equal(heatMix(0, 1), 0);
  assert.equal(heatMix(0.0001, 1), FLOOR + 1);
  assert.match(heatFill(0, 1), /var\(--heat-up\) 0%, var\(--heat-zero\)/);
});

test("the mix grows by the square root of the move's share and stops at the scale", () => {
  assert.equal(heatMix(0.25, 1), Math.round(FLOOR + 0.5 * (100 - FLOOR)));
  assert.equal(heatMix(1, 1), 100);
  assert.equal(heatMix(-7, 1), 100);
  assert.match(heatFill(-1, 1), /var\(--heat-down\) 100%/);
  assert.match(heatFill(0.43, 1), /var\(--heat-up\) 73%/);
});

test("a strong tile takes the strong ink", () => {
  assert.equal(heatInk(1, 1), "var(--heat-ink-strong)");
  assert.equal(heatInk(0.1, 1), "var(--foreground)");
  assert.ok(heatMix(0.8, 1) >= STRONG);
});
