import assert from "node:assert/strict";
import { test } from "node:test";

import { dialPoint, leadingPoints, stageRibbon } from "./overview-cards.mjs";

const close = (actual, expected) => assert.ok(Math.abs(actual - expected) < 0.01, `${actual} vs ${expected}`);

test("a breakdown shows the advance it ended and the stage since", () => {
  const ribbon = stageRibbon(
    { stage: "Stage 4", stage_entry_date: "2026-12-05", stage2_entry_date: "2026-04-01", stage2_exit_date: "2026-07-01" },
    "2026-12-15",
  );
  assert.deepEqual(ribbon.map((s) => s.stage), ["Stage 2", "Stage 4"]);
  close(ribbon[1].end, 1);
  assert.ok(ribbon[0].start < ribbon[0].end && ribbon[0].end < ribbon[1].start);
});

test("an advance still running runs from its entry to now, once", () => {
  const ribbon = stageRibbon({ stage: "Stage 2", stage_entry_date: "2026-11-01", stage2_entry_date: "2026-06-01" }, "2026-12-15");
  assert.equal(ribbon.length, 1);
  assert.equal(ribbon[0].stage, "Stage 2");
  close(ribbon[0].start, 1 - 197 / 365);
});

test("dates before the window are clipped to its start; no stage or date draws nothing", () => {
  const ribbon = stageRibbon({ stage: "Stage 1", stage_entry_date: "2024-01-01" }, "2026-12-15");
  assert.deepEqual(ribbon, [{ stage: "Stage 1", start: 0, end: 1 }]);
  assert.deepEqual(stageRibbon({ stage: null }, "2026-12-15"), []);
  assert.deepEqual(stageRibbon({ stage: "Stage 3" }, null), []);
  assert.deepEqual(stageRibbon({ stage: "Stage 3" }, "2026-12-15"), []);
});

test("leading points are the largest moves either way, zeros left out", () => {
  const points = [{ reason: "a", points: 2 }, { reason: "b", points: -8 }, { reason: "c", points: 0 }, { reason: "d", points: 6 }, { reason: "e", points: -3 }];
  assert.deepEqual(leadingPoints(points).map((p) => p.reason), ["b", "d", "e"]);
  assert.deepEqual(leadingPoints(null), []);
});

test("the dial runs from 9 o'clock at 0 over the top to 3 o'clock at 100", () => {
  assert.deepEqual(dialPoint(0, 50), { x: -50, y: -0 });
  assert.deepEqual(dialPoint(50, 50), { x: 0, y: -50 });
  assert.deepEqual(dialPoint(100, 50), { x: 50, y: -0 });
  assert.deepEqual(dialPoint(140, 50), dialPoint(100, 50));
});
