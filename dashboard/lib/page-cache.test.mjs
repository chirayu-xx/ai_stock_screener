import assert from "node:assert/strict";
import test from "node:test";

import { CACHE_VERSION, clearPageCache, entryFor, keep, memoryValue, pageKey, readKept, usable } from "./page-cache.mjs";

test("keys carry the viewer and market, so accounts never share a kept page", () => {
  assert.notEqual(pageKey("u1", "NSE", "flows"), pageKey("u2", "NSE", "flows"));
  assert.notEqual(pageKey("u1", "NSE", "flows"), pageKey("u1", "US", "flows"));
});

test("a kept value of another version is never drawn", () => {
  assert.deepEqual(usable(entryFor({ a: 1 })), { a: 1 });
  assert.equal(usable({ version: CACHE_VERSION + 1, value: { a: 1 } }), undefined);
  assert.equal(usable(undefined), undefined);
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
