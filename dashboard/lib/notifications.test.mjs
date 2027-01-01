import assert from "node:assert/strict";
import test from "node:test";

import {
  BELL_EVENTS,
  badgeText,
  bellState,
  describeEvent,
  eventTime,
  excludedKinds,
  groupByDay,
  isUnread,
  quarterLabel,
  retitled,
  titleWithUnread,
} from "./notifications.mjs";

const event = (values) => ({
  id: 1,
  symbol: "AAA",
  kind: "results",
  event_key: "2026-09-30",
  occurred_at: "2026-10-08T16:37:30+00:00",
  detected_at: "2026-10-09T03:05:00+00:00",
  detail: { period: "2026-09-30", source: "filing" },
  ...values,
});

test("a quarter end is labelled from the string, not through a time zone", () => {
  assert.equal(quarterLabel("2026-09-30"), "Sep 2026");
  assert.equal(quarterLabel("2026-03-31T00:00:00+00:00"), "Mar 2026");
  assert.equal(quarterLabel(null), null);
  assert.equal(quarterLabel("Q2"), null);
});

test("a filed result points at the financials tab", () => {
  assert.deepEqual(describeEvent(event({})), {
    title: "Results filed",
    summary: "Quarter ended Sep 2026",
    tab: "financials",
  });
});

test("a result with no filing index is published, not filed", () => {
  const described = describeEvent(event({ detail: { period: "2026-09-30", source: "vendor" } }));
  assert.equal(described.title, "Results published");
});

test("a transcript names its quarter when it has one", () => {
  const withQuarter = describeEvent(
    event({ kind: "transcript", detail: { quarter: "2026-09-30", call_date: "2026-10-09" } }),
  );
  assert.equal(withQuarter.title, "Earnings call transcript");
  assert.equal(withQuarter.summary, "Sep 2026 quarter");
  assert.equal(describeEvent(event({ kind: "transcript", detail: {} })).summary, null);
});

test("an unknown kind still renders, by its name", () => {
  assert.equal(describeEvent(event({ kind: "board_meeting" })).title, "Board meeting");
});

test("unread is measured on when the event was recorded", () => {
  // Filed on the 8th, recorded on the 9th; the viewer looked in between.
  assert.equal(isUnread(event({}), "2026-10-08T20:00:00+00:00"), true);
  assert.equal(isUnread(event({}), "2026-10-09T04:00:00+00:00"), false);
  assert.equal(isUnread(event({}), null), true);
});

test("the two timestamp spellings Postgres returns compare correctly", () => {
  const micros = event({ detected_at: "2026-10-09T03:05:00.123456+00:00" });
  assert.equal(isUnread(micros, "2026-10-09T03:05:00Z"), true);
});

test("the badge stops at nine and is absent at zero", () => {
  assert.equal(badgeText(0), null);
  assert.equal(badgeText(3), "3");
  assert.equal(badgeText(9), "9");
  assert.equal(badgeText(42), "9+");
});

test("the time shown is the exchange's clock", () => {
  assert.equal(eventTime("2026-10-08T16:37:30+00:00", "Asia/Kolkata"), "22:07");
  assert.equal(eventTime("2026-10-08T16:37:30+00:00", "America/New_York"), "12:37");
  assert.equal(eventTime("nonsense", "Asia/Kolkata"), null);
});

test("events group by the exchange's calendar day, newest first", () => {
  const events = [
    event({ id: 1, occurred_at: "2026-10-12T05:00:00+00:00" }),
    // 19:30 UTC on the 11th is already the 12th in India.
    event({ id: 2, occurred_at: "2026-10-11T19:30:00+00:00" }),
    event({ id: 3, occurred_at: "2026-10-11T05:00:00+00:00" }),
    event({ id: 4, occurred_at: "2026-10-08T16:37:30+00:00" }),
  ];
  const groups = groupByDay(events, "Asia/Kolkata", new Date("2026-10-12T06:00:00+00:00"));
  assert.deepEqual(
    groups.map((group) => [group.label, group.events.map((e) => e.id)]),
    [
      ["Today", [1, 2]],
      ["Yesterday", [3]],
      ["8 Oct 2026", [4]],
    ],
  );
});

test("a call recorded twice reads as one event", async () => {
  const { dedupeEvents } = await import("./notifications.mjs");
  const call = (id) => ({ id, symbol: "SBIN", kind: "transcript", event_key: `k${id}`, detail: { quarter: "2026-09-30" } });
  const other = { id: 9, symbol: "SBIN", kind: "results", event_key: "r", detail: { period: "2026-09-30" } };
  assert.deepEqual(dedupeEvents([call(1), other, call(2)]).map((event) => event.id), [1, 9]);
});

test("a stock with two events is one group, in order of its newest", async () => {
  const { groupBySymbol } = await import("./notifications.mjs");
  const groups = groupBySymbol([
    { id: 1, symbol: "KMEW", kind: "transcript" },
    { id: 2, symbol: "SAILIFE", kind: "results" },
    { id: 3, symbol: "KMEW", kind: "results" },
  ]);
  assert.deepEqual(groups.map((g) => [g.symbol, g.events.map((e) => e.id)]), [["KMEW", [1, 3]], ["SAILIFE", [2]]]);
});

test("the bell is scoped to the viewer's watchlists when they have any, the market otherwise", async () => {
  const calls = [];
  const reads = (watched) => ({
    seenAt: async () => "2026-11-20T00:00:00Z",
    watched: async () => watched,
    events: async (query) => (calls.push(["events", query]), [{ id: 1, symbol: "TCS", kind: "results", event_key: "q" }]),
    unread: async (seenAt, symbols) => (calls.push(["unread", seenAt, symbols]), 3),
    alerts: async () => [],
  });

  const watching = await bellState(reads(["TCS", "INFY"]));
  assert.deepEqual(calls, [
    ["events", { symbols: ["TCS", "INFY"], limit: BELL_EVENTS }],
    ["unread", "2026-11-20T00:00:00Z", ["TCS", "INFY"]],
  ]);
  assert.equal(watching.watching, true);
  assert.equal(watching.unread, 3);
  assert.equal(watching.seenAt, "2026-11-20T00:00:00Z");

  calls.length = 0;
  const market = await bellState(reads([]));
  assert.deepEqual(calls[0], ["events", { symbols: null, limit: BELL_EVENTS }]);
  assert.equal(market.watching, false);
});

test("a price alert reached joins the bell in its place, unread until it is opened", async () => {
  const filed = (id, at) => ({ id, symbol: "TCS", kind: "results", event_key: `q${id}`, detail: { period: `2026-0${id}-30` }, occurred_at: at, detected_at: at });
  const hit = (at) => ({ id: -1, symbol: "INFY", kind: "price", event_key: at, detail: { side: "above", level: "₹1,700" }, occurred_at: at, detected_at: at });
  const bell = (at) => bellState({
    seenAt: async () => "2026-11-20T00:00:00Z",
    watched: async () => ["TCS", "INFY"],
    events: async () => [filed(9, "2026-11-22T10:00:00Z"), filed(6, "2026-08-22T10:00:00Z")],
    unread: async () => 1,
    alerts: async () => [hit(at)],
  });
  const fresh = await bell("2026-11-21T10:00:00+05:30");
  assert.deepEqual(fresh.events.map((e) => e.id), [9, -1, 6]);
  assert.equal(fresh.unread, 2);
  assert.equal((await bell("2026-11-19T10:00:00Z")).unread, 1);
  assert.deepEqual(describeEvent(hit("x")), { title: "Rose above ₹1,700", summary: "Your price alert", tab: null });
});

test("the tab title carries the unread count, replaced rather than stacked", () => {
  assert.equal(titleWithUnread("Screener · Cupel", 3), "(3) Screener · Cupel");
  assert.equal(titleWithUnread("(3) Screener · Cupel", 12), "(9+) Screener · Cupel");
  assert.equal(titleWithUnread("(9+) Screener · Cupel", 0), "Screener · Cupel");
  // A title that only starts with a bracket is not a count.
  assert.equal(titleWithUnread("(Q2) Results · Cupel", 0), "(Q2) Results · Cupel");
});

test("the bell's count and a page's own title settle instead of rewriting each other", () => {
  for (const [unread, settled] of [[0, "AAPL · US · Cupel"], [1, "(1) AAPL · US · Cupel"], [12, "(9+) AAPL · US · Cupel"]]) {
    const page = (title) => retitled(title, "AAPL · US · Cupel");
    const bell = (title) => titleWithUnread(title, unread);
    const once = bell(page("Stock · Cupel"));
    assert.equal(once, settled);
    // Neither writer changes a settled title, so neither observer fires again.
    assert.equal(page(once), once);
    assert.equal(bell(once), once);
  }
});

test("an announcement says what happened, coloured by its impact, and points at the Announcements tab", () => {
  assert.deepEqual(
    describeEvent(event({ kind: "announcement", detail: { impact: 1, category: "orders", event: "order_win", summary: "an order worth Rs. 120 crore" } })),
    { title: "Order win", summary: "an order worth Rs. 120 crore", tab: "announcements", tone: "positive" },
  );
  assert.equal(describeEvent(event({ kind: "announcement", detail: { impact: -1, category: "governance", event: "auditor_resigned" } })).title, "Auditor resigned");
  // An event recorded before events were named reads as its category.
  assert.equal(describeEvent(event({ kind: "announcement", detail: { impact: -1, category: "governance" } })).title, "Governance");
});

test("announcements reach only watched stocks unless asked for by name", () => {
  assert.deepEqual(excludedKinds(null), ["announcement"]);
  assert.deepEqual(excludedKinds(null, ["results"]), ["announcement"]);
  assert.deepEqual(excludedKinds(null, ["announcement"]), []);
  assert.deepEqual(excludedKinds(["AAA"]), []);
});
