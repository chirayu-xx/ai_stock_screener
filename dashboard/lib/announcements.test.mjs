import assert from "node:assert/strict";
import test from "node:test";

import {
  ANNOUNCEMENT_CATEGORIES,
  DEFAULT_ANNOUNCEMENT_DAYS,
  announcementDays,
  announcementQuery,
  announcementTabs,
  categoryLabel,
  homeAnnouncements,
  itemsFor,
  searchAnnouncements,
} from "./announcements.mjs";

const row = (category, announced_at, extra = {}) => ({
  seq_id: `https://x/${category}/${announced_at}`,
  announced_at,
  category,
  subject: "Updates",
  summary: `${category} on ${announced_at}`,
  url: `https://x/${category}/${announced_at}.pdf`,
  ...extra,
});

test("tabs in the fixed order with counts, All first, empty categories left out", () => {
  const { tabs, items } = announcementTabs([
    row("legal", "2026-11-01T10:00:00Z"),
    row("orders", "2026-10-01T10:00:00Z"),
    row("orders", "2026-12-01T10:00:00Z"),
  ]);
  assert.deepEqual(tabs.map((t) => [t.id, t.count]), [["all", 3], ["orders", 2], ["legal", 1]]);
  assert.deepEqual(items.map((i) => i.date), ["2026-12-01T10:00:00Z", "2026-11-01T10:00:00Z", "2026-10-01T10:00:00Z"]);
});

test("nothing stored means no tabs", () => {
  assert.deepEqual(announcementTabs([]).tabs, []);
  assert.deepEqual(announcementTabs(null).tabs, []);
});

test("an unknown category reads as Other, the summary is the title, a non-http link is dropped", () => {
  const { tabs, items } = announcementTabs([
    row("brand_new", "2026-12-01T10:00:00Z", { summary: "", url: "javascript:alert(1)" }),
  ]);
  assert.deepEqual(tabs.map((t) => t.id), ["all", "other"]);
  assert.equal(items[0].title, "Updates");
  assert.equal(items[0].url, null);
  assert.equal(items[0].label, "Other");
});

test("a tab shows its own rows; All, or a tab gone after a refresh, shows every row", () => {
  const { items } = announcementTabs([row("orders", "2026-12-01T10:00:00Z"), row("pledge", "2026-11-01T10:00:00Z")]);
  assert.deepEqual(itemsFor(items, "pledge").map((i) => i.category), ["pledge"]);
  assert.equal(itemsFor(items, "all").length, 2);
  assert.equal(itemsFor(items, "governance").length, 2);
});

test("routine notices are never a tab", () => {
  assert.ok(!ANNOUNCEMENT_CATEGORIES.some((c) => c.id === "routine"));
});

test("the impact filter maps to directions and a window; no impact is no filter", () => {
  const now = new Date("2026-12-12T10:37:00Z");
  assert.equal(announcementQuery([], 7, now), null);
  assert.equal(announcementQuery(undefined, 7, now), null);
  assert.deepEqual(announcementQuery(["pos"], 30, now), { directions: [1], since: "2026-11-12T10:00:00.000Z" });
  assert.deepEqual(announcementQuery(["neg", "pos"], 1, now).directions, [1, -1]);
  // A window not offered falls back to the default.
  assert.equal(announcementQuery(["pos"], 45, now).since, "2026-12-05T10:00:00.000Z");
  assert.equal(announcementDays("90"), 90);
  assert.equal(announcementDays(null), DEFAULT_ANNOUNCEMENT_DAYS);
});

test("an item carries its impact, and search matches every word in summary, subject or category", () => {
  const { items } = announcementTabs([
    { seq_id: "a", announced_at: "2026-12-10T05:00:00Z", category: "orders", direction: 1, subject: "Bagging of order", summary: "Order from NHAI worth Rs 120 crore", url: "https://x/a.pdf" },
    { seq_id: "b", announced_at: "2026-12-09T05:00:00Z", category: "governance", direction: -1, subject: "Resignation", summary: "Auditor resigns", url: null },
    { seq_id: "c", announced_at: "2026-12-08T05:00:00Z", category: "results", direction: 0, subject: "Outcome", summary: "", url: null },
  ]);
  assert.deepEqual(items.map((item) => item.impact), ["pos", "neg", null]);
  assert.deepEqual(searchAnnouncements(items, "nhai crore").map((item) => item.key), ["a"]);
  assert.deepEqual(searchAnnouncements(items, "GOVERNANCE").map((item) => item.key), ["b"]);
  assert.deepEqual(searchAnnouncements(items, "outcome").map((item) => item.key), ["c"]);
  assert.equal(searchAnnouncements(items, "  ").length, 3);
  assert.equal(categoryLabel("nope"), "Other");
});

test("the Home card shows one impact, watched stocks first, newest first", () => {
  const rows = [
    { symbol: "AAA", announced_at: "2026-12-11T05:00:00Z", direction: 1 },
    { symbol: "BBB", announced_at: "2026-12-10T05:00:00Z", direction: 1 },
    { symbol: "CCC", announced_at: "2026-12-12T05:00:00Z", direction: -1 },
    { symbol: "DDD", announced_at: "2026-12-12T04:00:00Z", direction: 1 },
  ];
  assert.deepEqual(homeAnnouncements(rows, "pos").map((row) => row.symbol), ["DDD", "AAA", "BBB"]);
  assert.deepEqual(homeAnnouncements(rows, "pos", ["BBB"]).map((row) => row.symbol), ["BBB", "DDD", "AAA"]);
  assert.deepEqual(homeAnnouncements(rows, "neg").map((row) => row.symbol), ["CCC"]);
  assert.equal(homeAnnouncements(rows, "pos", [], 1).length, 1);
});
