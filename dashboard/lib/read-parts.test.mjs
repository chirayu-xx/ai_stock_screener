import assert from "node:assert/strict";
import test from "node:test";

import { readAhead, readInParts } from "./read-parts.mjs";

/** A promise with its controls outside, so a test decides the order reads land in. */
function later() {
  const read = {};
  read.promise = new Promise((resolve, reject) => Object.assign(read, { resolve, reject }));
  return read;
}
const settled = () => new Promise((resolve) => setImmediate(resolve));

test("a page draws once its first reads are in, then as each other one lands", async () => {
  const [row, chart, calls] = [later(), later(), later()];
  const drawn = [];
  const whole = readInParts({ row: row.promise, chart: chart.promise, calls: calls.promise }, ["row"], (part) => drawn.push(part));
  chart.resolve("chart");
  await settled();
  assert.deepEqual(drawn, [], "nothing is drawn before the row, whatever else is in");
  row.resolve("row");
  await settled();
  assert.deepEqual(drawn, [{ row: "row", chart: "chart" }], "calls is absent, not null: still being read");
  calls.resolve(null);
  assert.deepEqual(await whole, { row: "row", chart: "chart", calls: null });
  assert.deepEqual(drawn.at(-1), { row: "row", chart: "chart", calls: null });
});

test("a failed first read draws nothing and fails the whole", async () => {
  const drawn = [];
  const reads = { row: Promise.reject(new Error("row")), chart: Promise.resolve("chart") };
  await assert.rejects(readInParts(reads, ["row"], (part) => drawn.push(part)), /row/);
  await settled();
  assert.deepEqual(drawn, []);
});

test("a read begun for the likely run is used when it was the run, and made again when not", async () => {
  const asked = [];
  const read = async (date) => (asked.push(date), `row of ${date}`);
  const run = later();
  const right = readAhead(Promise.resolve("2026-12-18"), run.promise, read);
  await settled();
  assert.deepEqual(asked, ["2026-12-18"], "begun before the run is known");
  run.resolve("2026-12-18");
  assert.equal(await right, "row of 2026-12-18");
  assert.deepEqual(asked, ["2026-12-18"]);

  assert.equal(await readAhead(Promise.resolve("2026-12-17"), Promise.resolve("2026-12-18"), read), "row of 2026-12-18");
  assert.equal(await readAhead(Promise.resolve(undefined), Promise.resolve("2026-12-18"), read), "row of 2026-12-18");
  assert.equal(await readAhead(Promise.resolve("2026-12-18"), Promise.resolve(null), read), null);
});

test("a wrong guess that fails does not fail the read", async () => {
  const read = async (date) => {
    if (date === "pruned") throw new Error("gone");
    return date;
  };
  assert.equal(await readAhead(Promise.resolve("pruned"), Promise.resolve("2026-12-18"), read), "2026-12-18");
});
