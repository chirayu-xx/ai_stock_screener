import assert from "node:assert/strict";
import test from "node:test";

import { ANNOUNCEMENT_CATEGORIES, announcementTabs, itemsFor } from "./announcements.mjs";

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
