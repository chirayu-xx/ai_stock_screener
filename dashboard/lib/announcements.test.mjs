import assert from "node:assert/strict";
import test from "node:test";

import {
  ANNOUNCEMENT_CATEGORIES,
  ANNOUNCEMENT_GROUPS,
  ANNOUNCEMENT_IMPACTS,
  DEFAULT_ANNOUNCEMENT_DAYS,
  announcementScreenerQuery,
  eventLabel,
  filingLink,
  homeAnnouncementState,
  onceEach,
  homeSections,
  impactTone,
  announcementDays,
  announcedSymbols,
  announcementTabs,
  categoryLabel,
  homeAnnouncements,
  homeKind,
  itemsFor,
  objectOutcome,
  readOutcome,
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

test("tabs are the groups in fixed order with counts, All first, empty groups left out", () => {
  const { tabs, items } = announcementTabs([
    row("legal", "2026-11-01T10:00:00Z"),
    row("orders", "2026-10-01T10:00:00Z"),
    row("capacity", "2026-12-01T10:00:00Z"),
  ]);
  assert.deepEqual(tabs.map((t) => [t.id, t.count]), [["all", 3], ["business", 2], ["risk", 1]]);
  assert.deepEqual(items.map((i) => i.date), ["2026-12-01T10:00:00Z", "2026-11-01T10:00:00Z", "2026-10-01T10:00:00Z"]);
});

test("nothing stored means no tabs", () => {
  assert.deepEqual(announcementTabs([]).tabs, []);
  assert.deepEqual(announcementTabs(null).tabs, []);
});

test("a filing links its PDF; an XBRL file links NSE's filings page for the company instead", () => {
  assert.equal(filingLink("HAL", "https://nsearchives.nseindia.com/corporate/HAL_1.pdf"), "https://nsearchives.nseindia.com/corporate/HAL_1.pdf");
  const page = "https://www.nseindia.com/companies-listing/corporate-filings-announcements?symbol=M%26M";
  assert.equal(filingLink("m&m", "https://nsearchives.nseindia.com/corporate/xbrl/REG30_1.XML"), page);
  assert.equal(filingLink("M&M", "https://nsearchives.nseindia.com/corporate/xbrl/a.xml?v=2"), page);
  assert.equal(filingLink(null, "https://x/a.xml"), null, "no symbol, no page to send it to");
  assert.equal(filingLink("HAL", "javascript:alert(1)"), null);
  assert.equal(filingLink("HAL", null), null);
  const { items } = announcementTabs([row("results", "2026-12-01T10:00:00Z", { url: "https://x/a.xml" })], "HAL");
  assert.equal(items[0].url, "https://www.nseindia.com/companies-listing/corporate-filings-announcements?symbol=HAL");
});

test("an unknown category reads as Other, the summary is the title, a non-http link is dropped", () => {
  const { tabs, items } = announcementTabs([
    row("brand_new", "2026-12-01T10:00:00Z", { summary: "", url: "javascript:alert(1)" }),
  ]);
  assert.deepEqual(tabs.map((t) => t.id), ["all", "other"]);
  assert.equal(items[0].title, "Updates");
  assert.equal(items[0].url, null);
  assert.equal(items[0].category, "Other");
  assert.equal(items[0].event, "Other");
});

test("a tab shows its own group's rows; All, or a tab gone after a refresh, shows every row", () => {
  const { items } = announcementTabs([row("orders", "2026-12-01T10:00:00Z"), row("pledge", "2026-11-01T10:00:00Z")]);
  assert.deepEqual(itemsFor(items, "capital").map((i) => i.category), ["Pledge"]);
  assert.equal(itemsFor(items, "all").length, 2);
  assert.equal(itemsFor(items, "people").length, 2);
});

test("every stored category is in exactly one group", () => {
  const grouped = ANNOUNCEMENT_GROUPS.flatMap((group) => group.categories);
  assert.deepEqual([...grouped].sort(), ANNOUNCEMENT_CATEGORIES.map((c) => c.id).sort());
});

test("a row names its event, or its category when the classifier named none", () => {
  assert.equal(eventLabel({ event: "order_win", category: "orders" }), "Order win");
  assert.equal(eventLabel({ event: "auditor_resigned", category: "governance" }), "Auditor resigned");
  assert.equal(eventLabel({ event: null, category: "results" }), "Results");
  assert.equal(eventLabel({ event: "toString", category: "calls" }), "Calls & meets");
  assert.equal(eventLabel({ event: "not_yet_known", category: "nope" }), "Other");
});

test("the impact filters are named by the events they cover, never as a verdict", () => {
  for (const impact of ANNOUNCEMENT_IMPACTS) {
    assert.doesNotMatch(`${impact.label} ${impact.short}`, /positive|negative|good|bad/i);
  }
});

test("routine notices are never a tab", () => {
  assert.ok(!ANNOUNCEMENT_CATEGORIES.some((c) => c.id === "routine"));
});

test("the impact filter keeps the symbols announced in the window; no impact is no filter", () => {
  const now = new Date("2026-12-12T10:37:00Z");
  const rows = [
    { symbol: "AAA", announced_at: "2026-12-11T05:00:00Z", direction: 1 },
    { symbol: "AAA", announced_at: "2026-12-10T05:00:00Z", direction: 1 },
    { symbol: "BBB", announced_at: "2026-12-12T05:00:00Z", direction: -1 },
    { symbol: "CCC", announced_at: "2026-11-01T05:00:00Z", direction: 1 },
  ];
  assert.equal(announcedSymbols(rows, [], 7, now), null);
  assert.equal(announcedSymbols(rows, undefined, 7, now), null);
  assert.deepEqual(announcedSymbols(rows, ["pos"], 7, now), ["AAA"]);
  assert.deepEqual(announcedSymbols(rows, ["pos", "neg"], 90, now), ["AAA", "BBB", "CCC"]);
  // A window not offered falls back to the default (7 days).
  assert.deepEqual(announcedSymbols(rows, ["pos"], 45, now), ["AAA"]);
  // Nothing published yet: the filter matches nothing, it does not lift.
  assert.deepEqual(announcedSymbols([], ["neg"], 7, now), []);
  assert.equal(announcementDays("90"), 90);
  assert.equal(announcementDays(null), DEFAULT_ANNOUNCEMENT_DAYS);
});

test("no rows, and a D1 table not laid yet, are the empty state; a failed read is the error", () => {
  assert.deepEqual(readOutcome({ data: [], error: null }), { status: "ready", rows: [] });
  assert.deepEqual(readOutcome({ data: [{ seq_id: "a" }], error: null }), { status: "ready", rows: [{ seq_id: "a" }] });
  assert.deepEqual(readOutcome({ data: null, error: { message: "D1_ERROR: no such table: company_announcements: SQLITE_ERROR" } }), { status: "ready", rows: [] });
  assert.deepEqual(readOutcome({ data: null, error: { message: "/api/d1 503" } }), { status: "error" });
  assert.deepEqual(readOutcome({ data: null, error: { message: "Failed to fetch" } }), { status: "error" });
});

test("an object not written yet is missing, not a failure", () => {
  assert.equal(objectOutcome(200), "ok");
  assert.equal(objectOutcome(404), "missing");
  assert.equal(objectOutcome(401), "error");
  assert.equal(objectOutcome(503), "error");
  assert.equal(objectOutcome(0), "error");
});

test("an item names its event and its colour, and search matches summary, subject, event or category", () => {
  const { items } = announcementTabs([
    { seq_id: "a", announced_at: "2026-12-10T05:00:00Z", category: "orders", direction: 1, event: "order_win", subject: "Bagging of order", summary: "Order from NHAI worth Rs 120 crore", url: "https://x/a.pdf" },
    { seq_id: "b", announced_at: "2026-12-09T05:00:00Z", category: "governance", direction: -1, event: "auditor_resigned", subject: "Resignation", summary: "Statutory auditor quits", url: null },
    { seq_id: "c", announced_at: "2026-12-08T05:00:00Z", category: "results", direction: 0, subject: "Outcome", summary: "", url: null },
  ]);
  assert.deepEqual(items.map((item) => item.event), ["Order win", "Auditor resigned", "Results"]);
  assert.deepEqual(items.map((item) => item.tone), ["positive", "negative", null]);
  assert.deepEqual(searchAnnouncements(items, "resigned").map((item) => item.key), ["b"]);
  assert.deepEqual(searchAnnouncements(items, "nhai crore").map((item) => item.key), ["a"]);
  assert.deepEqual(searchAnnouncements(items, "GOVERNANCE").map((item) => item.key), ["b"]);
  assert.deepEqual(searchAnnouncements(items, "outcome").map((item) => item.key), ["c"]);
  assert.equal(searchAnnouncements(items, "  ").length, 3);
  assert.equal(categoryLabel("nope"), "Other");
});

test("the Home card shows one impact of the last week, watched stocks first, newest first", () => {
  const rows = [
    { symbol: "AAA", announced_at: "2026-12-11T05:00:00Z", direction: 1 },
    { symbol: "BBB", announced_at: "2026-12-10T05:00:00Z", direction: 1 },
    { symbol: "CCC", announced_at: "2026-12-12T05:00:00Z", direction: -1 },
    { symbol: "DDD", announced_at: "2026-12-12T04:00:00Z", direction: 1 },
  ];
  const now = new Date("2026-12-12T10:00:00Z");
  const all = [...rows, { symbol: "OLD", announced_at: "2026-11-20T05:00:00Z", direction: 1 }];
  assert.deepEqual(homeAnnouncements(all, "pos", [], { now }).map((row) => row.symbol), ["DDD", "AAA", "BBB"]);
  assert.deepEqual(homeAnnouncements(all, "pos", ["BBB"], { now }).map((row) => row.symbol), ["BBB", "DDD", "AAA"]);
  assert.deepEqual(homeAnnouncements(all, "neg", [], { now }).map((row) => row.symbol), ["CCC"]);
  assert.equal(homeAnnouncements(all, "pos", [], { now, shown: 1 }).length, 1);
  assert.deepEqual(homeAnnouncements(all, "both", [], { now }).map((row) => row.symbol).sort(), ["AAA", "BBB", "CCC", "DDD"]);
});

test("the Home card opens on both kinds, or the viewer's last choice", () => {
  assert.equal(homeKind(null), "both");
  assert.equal(homeKind("neg"), "neg");
  assert.equal(homeKind("gone"), "both");
});

test("the Home card labels where the watchlist ends; no watchlist, no labels", () => {
  const rows = [{ symbol: "BBB" }, { symbol: "DDD" }, { symbol: "AAA" }];
  assert.deepEqual(homeSections(rows, ["BBB"]).map((s) => [s.label, s.rows.map((r) => r.symbol)]), [
    ["Watchlist", ["BBB"]],
    ["Market", ["DDD", "AAA"]],
  ]);
  assert.deepEqual(homeSections(rows, ["ZZZ"]).map((s) => s.label), ["Market"]);
  assert.deepEqual(homeSections(rows, []).map((s) => s.label), [null]);
  assert.deepEqual(homeSections([], ["BBB"]), []);
});

test("Home tells a failed read from a quiet week", () => {
  assert.equal(homeAnnouncementState(undefined), "loading");
  assert.equal(homeAnnouncementState(null), "error");
  assert.equal(homeAnnouncementState([]), "ready");
});

test("the Home card's All link opens the screener on the same impact and week", () => {
  assert.equal(announcementScreenerQuery("neg"), "ann=neg&annDays=7");
  assert.equal(announcementScreenerQuery("both"), "ann=pos&ann=neg&annDays=7");
});

test("an event is green when it reads as good news, red as bad, plain otherwise", () => {
  assert.equal(impactTone(1), "positive");
  assert.equal(impactTone("-1"), "negative");
  assert.equal(impactTone(0), null);
  assert.equal(impactTone(null), null);
});

test("the filing's own line is the title when stored, else the exchange's summary", () => {
  const { items } = announcementTabs([
    row("orders", "2026-12-12T10:00:00Z", { seq_id: "a", detail: "₹2.58 cr · Leopard connectors for Titan Tubulars Nigeria" }),
    row("orders", "2026-12-11T10:00:00Z", { seq_id: "b", detail: "" }),
  ]);
  assert.equal(items[0].title, "₹2.58 cr · Leopard connectors for Titan Tubulars Nigeria");
  assert.equal(items[1].title, "orders on 2026-12-11T10:00:00Z");
});

test("a filing NSE received twice is one row, the one with a figure; the same cases as Python's OnceEachTests", () => {
  const r = (url, at, extra = {}) => ({ symbol: "UNIDT", seq_id: url, url, announced_at: at, event: "order_win", ...extra });
  const rows = [
    r("a", "2026-12-12T17:05:00+05:30"),
    r("b", "2026-12-12T17:06:00+05:30", { value_cr: 2.58 }),
    r("c", "2026-12-12T18:00:00+05:30", { value_cr: 40 }),
    r("d", "2026-12-07T10:00:00+05:30"),
    r("e", "2026-12-07T10:01:00+05:30"),
    r("f", "2026-12-12T17:05:00+05:30", { event: null }),
    r("g", "2026-12-12T17:07:00+05:30", { event: "cfo_resigned" }),
    r("h", "2026-12-12T17:05:00+05:30", { symbol: "BHEL" }),
  ];
  assert.deepEqual(onceEach(rows).map((row) => row.url).sort(), ["b", "c", "d", "f", "g", "h"]);
  assert.equal(onceEach([r("a", "2026-12-12T23:30:00+05:30"), r("b", "2026-12-12T18:30:00+00:00")]).length, 2);
  const patel = [r("a", "2026-12-11T09:26:00+05:30", { value_cr: 4534 }), r("b", "2026-12-11T17:52:00+05:30", { value_cr: 4534.08 })];
  assert.deepEqual(onceEach(patel).map((row) => row.url), ["a"], "within 1%: one filing");
  assert.equal(onceEach([r("a", "2026-12-11T09:26:00+05:30", { value_cr: 100 }), r("b", "2026-12-11T17:52:00+05:30", { value_cr: 102 })]).length, 2);
  const { items } = announcementTabs([{ ...r("x", "2026-12-12T17:05:00+05:30"), category: "orders" }, { ...r("y", "2026-12-12T17:06:00+05:30"), category: "orders" }], "UNIDT");
  assert.equal(items.length, 1, "the stock tab shows it once");
});

test("a form opens the one PDF filed with it, or keeps its own link; the same cases as Python's", () => {
  const at = "2026-12-12T17:06:00+05:30";
  const r = (url, extra = {}) => ({ symbol: "UNIDT", seq_id: url, url, announced_at: at, event: "order_win", category: "orders", ...extra });
  const [form, pdf] = ["https://x/xbrl/f.xml", "https://x/f.pdf"];
  const [kept, ...rest] = onceEach([r(pdf), r(form, { value_cr: 2.58 })]);
  assert.deepEqual([kept.url, kept.seq_id, rest.length], [pdf, form, 0]);
  const meet = { event: null, category: "calls" };
  assert.deepEqual(onceEach([r(pdf, meet), r(form, meet)]).map((row) => row.url), [pdf, pdf]);
  for (const others of [
    [r("https://x/a.pdf", { value_cr: 207 })],
    [r("https://x/a.pdf", { value_cr: 5 }), r("https://x/b.pdf", { value_cr: 9 })],
    [r("https://x/a.pdf", { announced_at: "2026-12-11T17:06:00+05:30" })],
  ]) {
    assert.ok(onceEach([r(form, { value_cr: 23 }), ...others]).some((row) => row.url === form));
  }
  const other = { event: null, category: "other" };
  assert.ok(onceEach([r("https://x/a.pdf", other), r(form, other)]).some((row) => row.url === form));
});

test("a debt-segment copy of an equity filing is shown once, as Python's once_each", () => {
  const r = (url, at) => ({ symbol: "CANBK", seq_id: url, url, announced_at: at, event: null });
  const debt = r("https://nsearchives.nseindia.in/content/debt/WDM/CANBK_16122026125323_crisilratings.pdf", "2026-12-16T12:53:31+05:30");
  const equity = r("https://nsearchives.nseindia.in/corporate/CANBK_16122026125526_crisilratings.pdf", "2026-12-16T12:55:44+05:30");
  const other = r("https://nsearchives.nseindia.in/content/debt/WDM/CANBK_16122026130000_interestpayment.pdf", "2026-12-16T13:00:00+05:30");
  assert.deepEqual(onceEach([debt, equity, other]).map((row) => row.url), [equity.url, other.url]);
});
