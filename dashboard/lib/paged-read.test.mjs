import assert from "node:assert/strict";
import test from "node:test";

import { readPages } from "./paged-read.mjs";

/** A table of `total` rows read through ranges, recording each range asked for and how many were in flight. */
function table(total, failAt = -1) {
  const asked = [];
  let inFlight = 0;
  let most = 0;
  const readPage = async (from, to) => {
    asked.push([from, to]);
    inFlight += 1;
    most = Math.max(most, inFlight);
    await new Promise((done) => setTimeout(done, 1));
    inFlight -= 1;
    if (from === failAt) return { data: null, error: { message: "refused" } };
    const rows = [];
    for (let at = from; at <= Math.min(to, total - 1); at += 1) rows.push(at);
    return { data: rows, error: null };
  };
  return { readPage, asked, most: () => most };
}

test("a batch of pages goes out together and the short page ends the read", async () => {
  const read = table(2500);
  const rows = await readPages(read.readPage, 1000, 3);
  assert.equal(rows.length, 2500);
  assert.deepEqual(rows.slice(998, 1002), [998, 999, 1000, 1001], "rows stay in page order");
  assert.deepEqual(read.asked, [[0, 999], [1000, 1999], [2000, 2999]]);
  assert.equal(read.most(), 3, "all three pages in flight at once");
});

test("a longer read goes on to the next batch, and an exact fill ends on the empty page", async () => {
  const read = table(3000);
  const rows = await readPages(read.readPage, 1000, 3);
  assert.equal(rows.length, 3000);
  assert.equal(read.asked.length, 6, "the full third page asks for one more batch");
});

test("rows past a short page are not kept, and a failed page throws", async () => {
  assert.equal((await readPages(table(500).readPage, 1000, 3)).length, 500);
  await assert.rejects(readPages(table(2500, 1000).readPage, 1000, 3), /refused/);
});
