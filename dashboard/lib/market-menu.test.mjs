import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { LIST_METRICS } from "./market-breadth.mjs";
import {
  announcementsEntry,
  askedEvent,
  askedIndex,
  breadthEntry,
  flowsEntry,
  indicesEntry,
  industriesEntry,
  MENU_GROUPS,
  moversEntry,
  sectorsEntry,
  SHORTCUTS,
} from "./market-menu.mjs";

const index = (name, change_pct, advances = 1, declines = 2) => ({ name, change_pct, advances, declines });
const LIVE = {
  indices: [index("Nifty 50", -0.96, 8, 42), index("Nifty Next 50", -0.89), index("Nifty Bank", -0.02), index("Nifty Midcap 150", -0.9), index("Nifty Smallcap 250", -0.53), index("Nifty 500", null)],
};

test("the menu holds every Market page once, each with its shortcut count", () => {
  const source = readFileSync(new URL("./market-pages.ts", import.meta.url), "utf8");
  const pages = [...source.matchAll(/path: "([^"]+)"/g)].map((match) => match[1]);
  assert.deepEqual(MENU_GROUPS.flatMap((group) => group.pages).sort(), [...pages].sort());
  assert.deepEqual(Object.keys(SHORTCUTS).sort(), [...pages].sort());
});

test("Movers counts the headline index and links to each index's own movers", () => {
  const entry = moversEntry("NSE", LIVE);
  assert.deepEqual(entry.figure, [{ text: "8 up", tone: "positive" }, { text: "42 down", tone: "negative" }]);
  assert.deepEqual(entry.links.map((link) => link.path), ["/market?index=nifty-50", "/market?index=nifty-midcap-150", "/market?index=nifty-smallcap-250"]);
  assert.equal(askedIndex("nifty-midcap-150", LIVE.indices), "Nifty Midcap 150");
  assert.equal(askedIndex("nifty-it", LIVE.indices), null);
  assert.equal(askedIndex(undefined, LIVE.indices), null);
});

test("Indices keeps a missing change missing, and drops an index the run does not hold", () => {
  assert.deepEqual(indicesEntry("NSE", LIVE).links.at(-1), { label: "Nifty 500", path: "/indices/nifty-500", figure: [{ change: null }] });
  assert.equal(indicesEntry("US", { indices: [index("S&P 500", 0.7)] }).links.length, 0);
  assert.equal(indicesEntry("NSE", null).figure, null);
});

test("a sector's live change replaces its close only from a later session", () => {
  const sectors = [
    { slug: "it", name: "IT", last_session: "2026-12-23", d1: 1 },
    { slug: "power", name: "Power", last_session: "2026-12-23", d1: -1 },
  ];
  const later = sectorsEntry(sectors, [{ slug: "it", session: "2026-12-24", d1: -2 }, { slug: "power", session: "2026-12-24", d1: 3 }], "2026-12-24");
  assert.deepEqual(later.links.map((link) => link.label), ["Power", "IT"]);
  assert.deepEqual(later.figure, [{ text: "1 of 2 up" }]);
  assert.equal(later.date, null);
  const same = sectorsEntry(sectors, [{ slug: "it", session: "2026-12-23", d1: -2 }], "2026-12-24");
  assert.deepEqual(same.links.map((link) => link.label), ["IT", "Power"]);
  // The close's own date shows once the prices beside it are from a later day.
  assert.equal(same.date, "2026-12-23");
});

test("Industries lists the four strongest, then the three weakest after a split", () => {
  const industries = [5, 4, 3, 2, 1, 0, -1, -2, null].map((d1, i) => ({ slug: `i${i}`, name: `I${i}`, parent: null, count: 10, d1 }));
  const entry = industriesEntry({ last_session: "2026-12-24", industries: [...industries, { slug: "tiny", name: "Tiny", parent: null, count: 1, d1: 99 }] }, null, "2026-12-24");
  assert.deepEqual(entry.links.map((link) => link.label), ["I0", "I1", "I2", "I3", "I5", "I6", "I7"]);
  assert.deepEqual(entry.links.map((link) => Boolean(link.split)), [false, false, false, false, true, false, false]);
  assert.deepEqual(entry.figure, [{ text: "5 of 8 up" }]);
  // Too few to have both ends: the strongest alone, none listed twice.
  assert.equal(industriesEntry({ industries: industries.slice(0, 5) }).links.length, 4);
  // The close is Thursday's; Monday's prices are in the live object.
  const closed = { last_session: "2026-12-24", industries };
  assert.equal(industriesEntry(closed, null, "2026-12-28").date, "2026-12-24");
  const now = industriesEntry(closed, [{ slug: "i7", session: "2026-12-28", d1: 2 }, { slug: "i0", session: "2026-12-28", d1: -1 }], "2026-12-28");
  assert.deepEqual([now.figure, now.date, now.links.map((link) => link.label)], [[{ text: "1 of 2 up" }], null, ["I7", "I0"]]);
});

test("Breadth reads shares and counts, never a zero for one not measured", () => {
  const entry = breadthEntry({ session: "2026-12-24", counts: { e50: 26, e50d: 100, e200: 0, e200d: 0, hi: 0, lo: 7, hld: 90 } }, "2026-12-24");
  assert.deepEqual(entry.figure, [{ text: "26% above 50-day" }]);
  assert.deepEqual(entry.links.map((link) => link.figure[0].text), ["—", "0", "7"]);
  for (const link of entry.links) assert.ok(LIST_METRICS.includes(link.path.split("list=")[1]));
  assert.equal(breadthEntry(null).figure, null);
});

test("Flows shows the last session's nets and the page's running totals", () => {
  const row = (session_date, category, net_value) => ({ session_date, category, buy_value: 1, sell_value: 1, net_value });
  const entry = flowsEntry([row("2026-12-23", "FII", 10), row("2026-12-24", "FII", -30), row("2026-12-24", "DII", 5)], "2026-12-25");
  assert.deepEqual(entry.figure, [{ text: "FII" }, { flow: -30 }]);
  assert.equal(entry.date, "2026-12-24");
  assert.deepEqual(entry.links.map((link) => [link.label, link.figure[0].flow]), [["DII", 5], ["FII, 2 sessions", -20], ["DII, 2 sessions", 5]]);
  assert.equal(flowsEntry([]).figure, null);
});

test("Announcements counts the page's opening week, and its links open the event", () => {
  const now = new Date("2026-12-26T12:00:00Z");
  const row = (event, announced_at) => ({ symbol: "A", event, announced_at });
  const entry = announcementsEntry([row("order_win", "2026-12-26T10:00:00Z"), row("penalty", "2026-12-20T10:00:00Z"), row("order_win", "2026-12-01T10:00:00Z")], now);
  assert.deepEqual(entry.figure, [{ text: "2 in 7 days" }]);
  assert.deepEqual(entry.links.map((link) => link.figure[0].text), ["1", "0", "1"]);
  for (const link of entry.links) assert.equal(askedEvent(link.path.split("?")[1]), link.label);
  assert.equal(askedEvent("event=nonsense"), "");
  assert.equal(announcementsEntry(null).figure, null);
});
