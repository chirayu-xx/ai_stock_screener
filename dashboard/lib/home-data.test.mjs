import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const source = readFileSync(new URL("./home-data.ts", import.meta.url), "utf8");

/** Each top-level function of a prettier-formatted module, by name: from its line to the next top-level line. */
function functions(text) {
  const out = new Map();
  for (const chunk of text.split(/\n(?=\S)/)) {
    const name = /^(?:export )?(?:async )?function (\w+)/.exec(chunk)?.[1];
    if (name) out.set(name, chunk);
  }
  return out;
}

/** The module's functions that reach `names`, directly or through one another. */
function reaching(bodies, names) {
  const found = new Set(names);
  for (let grew = true; grew; ) {
    grew = false;
    for (const [name, body] of bodies) {
      if (!found.has(name) && [...found].some((reader) => new RegExp(`\\b${reader}\\b`).test(body))) {
        found.add(name);
        grew = true;
      }
    }
  }
  return found;
}

test("Home draws without waiting on a read per stock or a large object", () => {
  // The small stored files are the fast path now (kept at the edge, 28 Dec 2026: a few ms, against
  // 1.3-7 s for the breadth table's ten years). What still must not hold the page are the watched
  // stocks' price series, one object each, and the 90 days of announcements.
  const slow = reaching(functions(source), ["readRecentVolumes", "readRecentAnnouncements"]);
  assert.ok(slow.has("loadHomeObjects"));
  assert.ok(!slow.has("loadHome"), "loadHome waits on a read per stock: read it in loadHomeObjects");
  // Nor does the news D1 holds, whose reads run to seconds.
  const news = reaching(functions(source), ["readBellState", "readRecentShareholding"]);
  assert.deepEqual([news.has("loadHomeNews"), news.has("loadHome")], [true, false]);
  assert.match(source, /readObject<\{ rows: MarketRow\[\] \}>\(market, "home-market"\)/);
  // Supabase egress is tight (owner, 10 Dec 2026): the second pass adds no table read.
  const viaTables = reaching(functions(source), ["db"]);
  assert.ok(!viaTables.has("loadHomeObjects"), "loadHomeObjects reads a table: take the watched symbols from loadHome");
});

test("the reader finds a function's references and not its neighbours'", () => {
  const bodies = functions(
    ["async function a() {", "  return readObject(1);", "}", "", "/** b, not a */", "export async function b() {", "  return a();", "}", "function c() {}"].join("\n"),
  );
  assert.deepEqual([...reaching(bodies, ["readObject"])].sort(), ["a", "b", "readObject"]);
});
