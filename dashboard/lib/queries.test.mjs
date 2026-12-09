import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const source = readFileSync(new URL("./queries.ts", import.meta.url), "utf8");
const reads = readFileSync(new URL("./screener-reads.ts", import.meta.url), "utf8");

/**
 * Offset of an exported query, whichever form it is declared in.
 *
 * Some of these are plain `export async function`, others are wrapped for
 * per-request memoisation as `export const x = cache(async ...)`. Matching both
 * keeps this test about the query's behaviour rather than its declaration
 * style, so adding or removing a wrapper does not silently stop checking it.
 */
function exportOffset(name, text = source) {
  const match = new RegExp(
    `export\\s+(?:async\\s+function\\s+${name}\\b|const\\s+${name}\\s*=)`,
  ).exec(text);
  return match ? match.index : -1;
}

function functionSource(name, nextName, text = source) {
  const start = exportOffset(name, text);
  const end = exportOffset(nextName, text);
  assert.notEqual(start, -1, `${name} must exist`);
  assert.notEqual(end, -1, `${nextName} must exist`);
  assert.ok(end > start, `${nextName} must follow ${name}`);
  return text.slice(start, end);
}

test("run selectors exclude incomplete publisher reservations", () => {
  // getLatestRun reads through readLatestRun, which the static screener runs in the browser.
  assert.match(functionSource("getLatestRun", "getRecentRuns"), /readLatestRun\(supabase, market\)/);
  const latest = functionSource("readLatestRun", "readSnapshotPage", reads);
  const recent = functionSource("getRecentRuns", "getSnapshotPage");

  assert.match(latest, /\.gt\("row_count",\s*0\)/);
  assert.match(recent, /\.gt\("row_count",\s*0\)/);
});

test("universe-wide reads page past the PostgREST row cap", () => {
  // getSectors and getSearchIndex both read the whole universe. Whether they
  // walk chunks sequentially or fan them out, every chunk must be bounded by
  // FETCH_CHUNK or the read silently truncates at PostgREST's default limit.
  const sectors = functionSource("readSectors", "readIndustries", reads);
  const searchIndex = functionSource("getSearchIndex", "runUsesFactorModel");

  for (const [name, body] of [
    ["readSectors", sectors],
    ["getSearchIndex", searchIndex],
  ]) {
    assert.match(
      body,
      /\.range\(\s*offset,\s*offset \+ FETCH_CHUNK - 1\s*\)/,
      `${name} must request bounded chunks`,
    );
  }
});

test("the remembered run is keyed by viewer, never shared between them", () => {
  // getLatestRun keeps a manifest across requests. Each entry must belong to
  // the session whose RLS-checked read produced it; a market-only key would
  // serve one viewer's read to another.
  const latest = functionSource("getLatestRun", "getRecentRuns");
  assert.match(latest, /auth\.getClaims\(\)/);
  assert.match(latest, /const key = viewer \? `\$\{viewer\}:\$\{market\}` : null/);
  assert.match(latest, /if \(key && run\)/);
});
