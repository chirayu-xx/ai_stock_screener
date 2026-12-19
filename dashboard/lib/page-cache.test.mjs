import assert from "node:assert/strict";
import test from "node:test";

import { CACHE_VERSION, clearPageCache, entryFor, keep, keptForRun, memoryValue, pageKey, readKept, usable } from "./page-cache.mjs";

test("keys carry the viewer and market, so accounts never share a kept page", () => {
  assert.notEqual(pageKey("u1", "NSE", "flows"), pageKey("u2", "NSE", "flows"));
  assert.notEqual(pageKey("u1", "NSE", "flows"), pageKey("u1", "US", "flows"));
});

test("a kept value of another version is never drawn", () => {
  assert.deepEqual(usable(entryFor({ a: 1 })), { a: 1 });
  assert.equal(usable({ version: CACHE_VERSION + 1, value: { a: 1 } }), undefined);
  assert.equal(usable(undefined), undefined);
});

test("a run's kept figures stand for that run only, and for an hour", () => {
  const hour = 3_600_000;
  const kept = { runDate: "2026-12-18", at: 1_000 };
  assert.equal(keptForRun(kept, "2026-12-18", hour, 1_000 + hour - 1), true);
  assert.equal(keptForRun(kept, "2026-12-18", hour, 1_000 + hour), false);
  assert.equal(keptForRun(kept, "2026-12-21", hour, 1_001), false);
  assert.equal(keptForRun(undefined, "2026-12-18", hour), false);
});

test("without IndexedDB a kept value lives in memory, and sign-out forgets it", async () => {
  const key = pageKey("u1", "NSE", "flows");
  assert.equal(await readKept(key), undefined);
  await keep(key, [1, 2]);
  assert.deepEqual(memoryValue(key), [1, 2]);
  assert.deepEqual(await readKept(key), [1, 2]);
  await clearPageCache();
  assert.equal(memoryValue(key), undefined);
});
