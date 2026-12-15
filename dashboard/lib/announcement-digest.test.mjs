import assert from "node:assert/strict";
import test from "node:test";

import { DIGEST_KINDS, DIGEST_SORTS, digest, digestEvents, digestKindFrom, digestWindows, eventChip, factsBySymbol, windowDates } from "./announcement-digest.mjs";

const now = new Date("2026-12-12T10:00:00Z");
const rows = [
  { symbol: "HAL", seq_id: "h1", announced_at: "2026-12-10T10:00:00Z", category: "orders", direction: 1, event: "order_win", title: "LCA contract", url: "https://x/h1.pdf" },
  { symbol: "HAL", seq_id: "h2", announced_at: "2026-12-11T10:00:00Z", category: "orders", direction: 1, event: "order_win", title: "Helicopter order", url: "javascript:alert(1)" },
  { symbol: "HAL", seq_id: "h3", announced_at: "2026-12-09T10:00:00Z", category: "capacity", direction: 1, event: "capacity_added", title: "Second line" },
  { symbol: "ZEEL", seq_id: "z1", announced_at: "2026-12-12T09:00:00Z", category: "governance", direction: -1, event: "auditor_resigned", title: "Auditor quits" },
  { symbol: "LT", seq_id: "l1", announced_at: "2026-12-12T08:00:00Z", category: "orders", direction: 1, event: "order_win", title: "Middle East order" },
  { symbol: "OLD", seq_id: "o1", announced_at: "2026-10-01T08:00:00Z", category: "orders", direction: 1, event: "order_win", title: "old" },
  { symbol: "NEU", seq_id: "n1", announced_at: "2026-12-12T08:00:00Z", category: "results", direction: 0, title: "neutral" },
];

test("one row per company, latest first by default or most filings; neutral and old rows left out", () => {
  assert.equal(DIGEST_SORTS[0].value, "latest", "the sort control opens on latest");
  assert.deepEqual(digest(rows, { now }).map((row) => row.symbol), ["ZEEL", "LT", "HAL"]);
  const list = digest(rows, { now, sort: "count" });
  assert.deepEqual(list.map((row) => [row.symbol, row.count]), [["HAL", 3], ["ZEEL", 1], ["LT", 1]]);
  assert.deepEqual(list[0].filings.map((filing) => filing.key), ["h2", "h1", "h3"]);
  assert.deepEqual(list[0].events.map((event) => [event.label, event.count, event.tone]), [["Order win", 2, "positive"], ["Capacity added", 1, "positive"]]);
  assert.equal(list[0].filings[0].url, null, "a link that is not http(s) is dropped");
  assert.equal(digest(rows, { now, days: 90 }).length, 4);
});

test("kind, event, watchlist and search narrow the rows", () => {
  assert.deepEqual(digest(rows, { now, kind: "neg" }).map((row) => row.symbol), ["ZEEL"]);
  const orders = digest(rows, { now, event: "Order win", sort: "count" });
  assert.deepEqual(orders.map((row) => [row.symbol, row.count]), [["HAL", 2], ["LT", 1]], "only that event's filings count");
  assert.deepEqual(digest(rows, { now, event: "Capacity added" }).map((row) => row.symbol), ["HAL"]);
  assert.deepEqual(digest(rows, { now, kind: "neg", event: "Order win" }), []);
  assert.deepEqual(digest(rows, { now, watched: ["LT"] }).map((row) => row.symbol), ["LT"]);
  assert.deepEqual(digest(rows, { now, query: "larsen", factsOf: { LT: { company: "Larsen & Toubro", industry: "Engineering" } } }).map((row) => row.symbol), ["LT"]);
  assert.deepEqual(digest(rows, { now, query: "auditor resigned" }).map((row) => row.symbol), ["ZEEL"]);
});

test("the event filter offers each kind's events in the window, most filed first", () => {
  assert.deepEqual(digestEvents(rows, { now }), [
    { tone: "positive", label: "Wins & upgrades", events: [{ label: "Order win", count: 3 }, { label: "Capacity added", count: 1 }] },
    { tone: "negative", label: "Defaults & exits", events: [{ label: "Auditor resigned", count: 1 }] },
  ]);
  assert.deepEqual(digestEvents(rows, { now, days: 1 }).map((kind) => kind.events.map((e) => e.label)), [["Order win"], ["Auditor resigned"]]);
  assert.deepEqual(digestEvents([], { now }), []);
});

test("a sector or index filter keeps nothing until its map is read", () => {
  assert.deepEqual(digest(rows, { now, sector: "defence" }), []);
  assert.deepEqual(digest(rows, { now, sector: "defence", sectorOf: { HAL: "defence", LT: "capital-goods" } }).map((row) => row.symbol), ["HAL"]);
  assert.deepEqual(digest(rows, { now, index: "nifty-50", indicesOf: { LT: ["nifty-50"], HAL: ["nifty-100"] } }).map((row) => row.symbol), ["LT"]);
});

test("company name, industry and logo come from the facts object's arrays", () => {
  assert.deepEqual(factsBySymbol({ fields: ["symbol", "company", "industry", "logo_domain"], rows: [["LT", "Larsen & Toubro", "Engineering", "larsentoubro.com"], ["X", null, null, null]] }), {
    LT: { company: "Larsen & Toubro", industry: "Engineering", logo: "larsentoubro.com" },
    X: { company: null, industry: null, logo: null },
  });
  assert.deepEqual(factsBySymbol(null), {});
  const [lt] = digest([{ symbol: "LT", seq_id: "a", announced_at: "2026-12-12T08:00:00Z", category: "orders", direction: 1 }], {
    now, factsOf: { LT: { company: "Larsen & Toubro", logo: "larsentoubro.com" } },
  });
  assert.deepEqual([lt.company, lt.logo], ["Larsen & Toubro", "larsentoubro.com"]);
});

test("a chip counts an event filed more than once; kinds are named by their events", () => {
  assert.equal(eventChip({ label: "Order win", count: 2 }), "Order win ×2");
  assert.equal(eventChip({ label: "Buyback", count: 1 }), "Buyback");
  assert.deepEqual(DIGEST_KINDS.map((kind) => kind.label), ["Wins & upgrades", "Defaults & exits", "Both", "All"]);
});

test("All keeps every filing, neutral ones uncoloured, and offers their events too", () => {
  const all = digest(rows, { now, kind: "all" });
  assert.deepEqual(all.map((row) => row.symbol), ["ZEEL", "LT", "NEU", "HAL"]);
  const neu = all.find((row) => row.symbol === "NEU");
  assert.deepEqual(neu.events.map((event) => [event.label, event.tone]), [["Results", null]]);
  assert.deepEqual(digest(rows, { now, kind: "all", event: "Results" }).map((row) => row.symbol), ["NEU"]);
  assert.equal(digestEvents(rows, { now }).length, 2, "Both offers no filing it cannot show");
  assert.deepEqual(digestEvents(rows, { now, kind: "all" }).at(-1), { tone: "neutral", label: "Other filings", events: [{ label: "Results", count: 1 }] });
});

test("All stops at 30 days: a longer window falls back to 30D, the others keep theirs", () => {
  assert.deepEqual(digestWindows("all", 90).windows.map((w) => w.value), [1, 7, 30]);
  assert.equal(digestWindows("all", 90).days, 30);
  assert.equal(digestWindows("all", 7).days, 7);
  assert.equal(digestWindows("both", 90).days, 90);
  assert.equal(digestWindows("pos", 90).windows.length, 4);
});

test("All reads the India dates its window covers, newest first: 1D is today and yesterday", () => {
  assert.deepEqual(windowDates(1, now), ["2026-12-12", "2026-12-11"]);
  assert.deepEqual(windowDates(1, new Date("2026-12-11T20:00:00Z")), ["2026-12-12", "2026-12-11"], "01:30 IST is already the 12th");
  const month = windowDates(30, now);
  assert.equal(month.length, 31);
  assert.equal(month.at(-1), "2026-11-12");
});

test("a day object's row, with no id, is keyed by its link", () => {
  const [row] = digest([{ symbol: "AAA", announced_at: "2026-12-12T08:00:00Z", category: "results", direction: 0, url: "https://x/a.pdf" }], { now, kind: "all" });
  assert.equal(row.filings[0].key, "https://x/a.pdf");
});

test("an XBRL filing opens NSE's filings page for the company, not the raw XML", () => {
  const [row] = digest([{ ...rows[0], url: "https://nsearchives.nseindia.com/corporate/xbrl/REG30_1.xml" }], { now });
  assert.equal(row.filings[0].url, "https://www.nseindia.com/companies-listing/corporate-filings-announcements?symbol=HAL");
});

test("the move is measured from the last close before the filing could move the price", async () => {
  const { moveSince } = await import("./announcement-digest.mjs");
  const points = [
    { time: "2026-12-09", close: 100 },
    { time: "2026-12-10", close: 110 },
    { time: "2026-12-11", close: 121 },
  ];
  // 10:00 IST on the 10th, in the session: from the 9th's close.
  assert.equal(Math.round(moveSince(points, "2026-12-10T04:30:00Z") * 100) / 100, 21);
  // 18:00 IST on the 10th, after the close: from the 10th's close.
  assert.equal(Math.round(moveSince(points, "2026-12-10T12:30:00Z") * 100) / 100, 10);
  // Filed after the latest close: nothing to measure yet.
  assert.equal(moveSince(points, "2026-12-11T12:30:00Z"), null);
  assert.equal(moveSince([], "2026-12-10T04:30:00Z"), null);
  assert.equal(moveSince(points, "2026-12-01T04:30:00Z"), null, "no close before the filing");
});

test("the Home card's link opens the page on its kind; anything else opens on Both", () => {
  assert.equal(digestKindFrom("?kind=neg"), "neg");
  assert.equal(digestKindFrom("?kind=pos&x=1"), "pos");
  assert.equal(digestKindFrom("?kind=all"), "all");
  assert.equal(digestKindFrom("?kind=great"), "both", "a kind the page does not offer");
  assert.equal(digestKindFrom(""), "both");
  assert.equal(digestKindFrom(undefined), "both");
});
