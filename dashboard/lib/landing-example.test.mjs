import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { timelineRows } from "./commitments.mjs";
import { BLEND, BLEND_MEANS, CALLS, CALLS_READ, DRIVERS, FILINGS, FIRST_SEEN, FLOWS, HIGHLIGHTS, INDUSTRY, PLAIN_WORDS, PLANS, PROMISES, SIGNALS, SOURCES, callsRead, journey } from "./landing-example.mjs";
import { strictMix } from "./strict-blend.mjs";
import * as example from "./landing-example.mjs";

const rows = timelineRows(PROMISES, CALLS, null);

test("the promises stand where the app's own rules put them, good and bad", () => {
  assert.deepEqual(rows.map((row) => row.standing), ["later", "sooner", "track", "kept", "kept", "track"]);
});

test("every check is on a call that was held and carries management's words", () => {
  for (const promise of PROMISES) for (const check of promise.checks) assert.ok(CALLS.includes(check.call_date) && check.quote, promise.title);
  assert.equal(PLANS.call, CALLS.at(-1));
});

test("the drivers' changes are worked out from the filed figures", () => {
  assert.deepEqual(DRIVERS.figures.map((f) => [f.text, f.change.text]), [["7,459", "+22.0%"], ["5,605", "+22.9%"], ["54.3%", "-0.7 points"]]);
});

test("the call shows a risk as well as good news, and the industry its last weeks", () => {
  assert.ok(HIGHLIGHTS[0].quote && HIGHLIGHTS.some((item) => item.tone === "negative"));
  assert.ok(INDUSTRY.trail.length >= 8 && SIGNALS.length === 4);
});

test("sources are the exchange's own documents, and nothing of ours or invented is shown", () => {
  for (const url of Object.values(SOURCES)) assert.match(url, /^https:\/\/nsearchives\.nseindia\.com\/corporate\/\S+\.pdf$/);
  assert.doesNotMatch(JSON.stringify(Object.values(example)), /"rating"|"score"|"close"|invented/i);
  assert.doesNotMatch(readFileSync(new URL("../app/page.tsx", import.meta.url), "utf8"), /invented/i);
});

test("the first screen shows what was kept before what slipped, and something slipped", () => {
  const standing = FIRST_SEEN.map((id) => rows.find((row) => row.entry.id === id).standing);
  assert.deepEqual(standing, ["kept", "kept", "later"]);
});

test("the board's dates read as months, not financial quarters", () => {
  assert.deepEqual(["Q1 FY27", "Q2 FY27", "Q3 FY27", "Q4 FY27", "FY28", "H1 FY27"].map(PLAIN_WORDS.period), ["Jun 2026", "Sep 2026", "Dec 2026", "Mar 2027", "Mar 2028", "Sep 2026"]);
  assert.equal(PLAIN_WORDS.due("Q2 \u2192 Q3 FY27"), "Sep, now Dec 2026");
  assert.equal(PLAIN_WORDS.due("Q3 \u2192 Q4 FY27"), "Dec 2026, now Mar 2027");
  assert.equal(PLAIN_WORDS.due("FY28 \u2192 Q4 FY27"), "Mar 2028, now Mar 2027");
  assert.equal(PLAIN_WORDS.due("Q4 FY27"), "By Mar 2027");
  assert.equal(PLAIN_WORDS.due(""), "");
  assert.deepEqual(["Rest of FY27", "FY28", "Settled"].map(PLAIN_WORDS.section), ["By March 2027", "By March 2028", "Settled"]);
  assert.deepEqual(["FY27", "FY28"].map(PLAIN_WORDS.year), ["2026\u201327", "2027\u201328"]);
});

test("the page says no financial shorthand of its own", () => {
  const captions = [...HIGHLIGHTS.map((item) => item.caption), ...PROMISES.map((promise) => promise.title), ...PLANS.lines.map((line) => line.name), DRIVERS.caption];
  for (const text of captions) assert.doesNotMatch(text, /FY\d|\bQ[1-4]\b|EBITDA|empanel|capex/i, text);
});

test("the Blend shown is the Blend the evening job runs, group by group", () => {
  const source = readFileSync(new URL("../../screener/cupel_blend.py", import.meta.url), "utf8");
  const weights = Object.fromEntries([...source.slice(source.indexOf("WEIGHTS = {"), source.indexOf("}")).matchAll(/"(\w+)": (\d+)/g)].map(([, key, value]) => [key, Number(value)]));
  assert.deepEqual(BLEND, weights);
  const mix = strictMix(BLEND);
  assert.equal(mix.reduce((sum, group) => sum + group.share, 0), 100);
  assert.deepEqual(mix.map((group) => group.label).sort(), Object.keys(BLEND_MEANS).sort());
  assert.doesNotMatch(Object.values(BLEND_MEANS).join(" "), /forecast|future|PEG|DCF|expected/i);
});

test("an industry's journey is where it began and since when it has led", () => {
  const { from, since, to } = journey(INDUSTRY.trail);
  assert.deepEqual([from.quadrant, to.quadrant, since.d], ["lagging", "leading", "2026-12-11"]);
});

test("the flows show selling as well as buying, and every filing is the exchange's", () => {
  assert.ok(FLOWS.sectors.some(({ net }) => net < 0) && FLOWS.sectors.some(({ net }) => net > 0));
  assert.match(FLOWS.url, /^https:\/\/www\.fpi\.nsdl\.co\.in\//);
  for (const { url } of FILINGS) assert.match(url, /^https:\/\/nsearchives\.nseindia\.com\/corporate\/\S+\.pdf$/);
});

test("the calls read are counted from the live list, whatever its order", () => {
  assert.deepEqual(callsRead([["BEL", "2026-11-03"], ["KIMS", "2026-04-14"], ["KIMS", "2026-11-05"]]), { count: 3, latest: "2026-11-05" });
  assert.deepEqual(callsRead([["BEL", null], ["KIMS"], null, ["X", "soon"], ["BEL", "2026-11-03"]]).count, 1);
  // Nothing readable is no count, so the page keeps the last known one and never shows 0.
  for (const rows of [null, undefined, [], {}, [["BEL", ""]]]) assert.equal(callsRead(rows), null);
  assert.ok(CALLS_READ.count > 3000);
});
