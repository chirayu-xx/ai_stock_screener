import assert from "node:assert/strict";
import { test } from "node:test";

import { INDEX_INTERVALS, candleRequest, indexBars, indexWithQuote, lacksSession, periodBars, ratingPoints, ratingSeries, relativeStrength, sectorLevels, signedPercent, candlePulses, withMissingSessions, withQuote, yahooBars, yahooTicker } from "./candles.mjs";

const IST = "Asia/Kolkata";
const at = (iso) => Date.parse(iso);

/** A Yahoo chart response from rows of [iso, open, high, low, close, volume]. */
function chart(rows) {
  return {
    chart: {
      result: [
        {
          timestamp: rows.map(([iso]) => at(iso) / 1000),
          indicators: {
            quote: [
              {
                open: rows.map((r) => r[1]),
                high: rows.map((r) => r[2]),
                low: rows.map((r) => r[3]),
                close: rows.map((r) => r[4]),
                volume: rows.map((r) => r[5]),
              },
            ],
          },
        },
      ],
    },
  };
}

test("yahooTicker names an NSE symbol as the screener does", () => {
  assert.equal(yahooTicker("NSE", "CUPID"), "CUPID.NS");
  assert.equal(yahooTicker("NSE", "M&M"), "M&M.NS");
  assert.equal(yahooTicker("NSE", "500325.BO"), "500325.BO");
  assert.equal(yahooTicker("US", "BRK-B"), "BRK-B");
});

test("candleRequest asks Yahoo for the interval's own range", () => {
  const daily = candleRequest("NSE", "M&M", "D");
  assert.equal(daily.url, "https://query1.finance.yahoo.com/v8/finance/chart/M%26M.NS?interval=1d&range=5y&includePrePost=false");
  assert.equal(daily.ttl, 300);
  assert.match(candleRequest("NSE", "CUPID", "5m").url, /CUPID\.NS\?interval=5m&range=5d/);
  // range=max would turn weekly bars monthly.
  assert.match(candleRequest("US", "AAPL", "W").url, /interval=1wk&range=20y/);
});

test("candleRequest refuses an unknown market or interval", () => {
  assert.equal(candleRequest("BSE", "CUPID", "D"), null);
  assert.equal(candleRequest("NSE", "CUPID", "2m"), null);
  assert.equal(candleRequest(null, "CUPID", null), null);
});

test("yahooBars drops a bar with a missing price and keeps time order", () => {
  const bars = yahooBars(
    chart([
      ["2026-12-02T03:45:00Z", 433.7, 436, 430, 431.15, 12141656],
      ["2026-12-03T03:45:00Z", null, null, null, null, null],
      ["2026-12-04T03:45:00Z", 428.75, 440.5, 427.4, 439.9, null],
    ]),
    "D",
  );
  assert.deepEqual(bars, [
    { timestamp: at("2026-12-02T03:45:00Z"), open: 433.7, high: 436, low: 430, close: 431.15, volume: 12141656 },
    { timestamp: at("2026-12-04T03:45:00Z"), open: 428.75, high: 440.5, low: 427.4, close: 439.9, volume: 0 },
  ]);
});

test("yahooBars folds the day's own bar Yahoo appends to a weekly series", () => {
  const bars = yahooBars(
    chart([
      ["2026-11-22T18:30:00Z", 365.65, 392, 360, 389.5, 41988666],
      ["2026-11-29T18:30:00Z", 391.55, 441, 390, 439.9, 89498350],
      ["2026-12-04T10:00:03Z", 428.75, 442, 427.4, 440.4, 12300916],
    ]),
    "W",
  );
  assert.equal(bars.length, 2);
  assert.deepEqual(bars[1], { timestamp: at("2026-11-29T18:30:00Z"), open: 391.55, high: 442, low: 390, close: 440.4, volume: 89498350 });
});

test("yahooBars keeps a traded last bar a whole interval on", () => {
  const bars = yahooBars(
    chart([
      ["2026-12-04T09:50:00Z", 440, 441, 439.5, 440.45, 5000],
      ["2026-12-04T09:55:00Z", 440.45, 440.6, 440.1, 440.2, 4000],
    ]),
    "5m",
  );
  assert.equal(bars.length, 2);
});

test("yahooBars folds the closing print into the last intraday bar", () => {
  const bars = yahooBars(
    chart([
      ["2026-12-04T09:50:00Z", 440, 441, 439.5, 440.45, 5000],
      ["2026-12-04T09:55:00Z", 440.45, 440.6, 440.1, 440.2, 4000],
      ["2026-12-04T10:00:00Z", 440.4, 440.4, 440.4, 440.4, 0],
    ]),
    "5m",
  );
  assert.equal(bars.length, 2);
  assert.deepEqual(bars[1], { timestamp: at("2026-12-04T09:55:00Z"), open: 440.45, high: 440.6, low: 440.1, close: 440.4, volume: 4000 });
});

test("yahooBars reads a malformed response as no bars", () => {
  assert.deepEqual(yahooBars(null, "D"), []);
  assert.deepEqual(yahooBars({ chart: { result: null, error: { code: "Not Found" } } }, "D"), []);
});

test("signedPercent signs a gain and rounds to a tenth", () => {
  assert.equal(signedPercent(31.62), "+31.6%");
  assert.equal(signedPercent(-4), "-4.0%");
  assert.equal(signedPercent(0.01), "0.0%");
  assert.equal(signedPercent(-0.01), "0.0%");
});

test("sectorLevels reads a published level and refuses a broken one", () => {
  // 2026-12-01 and 12-02 (days since 1970, delta-encoded), levels 100.00 and 101.50 in hundredths.
  const level = { sessions: "[20788,1]", series: '{"c":[10000,150]}' };
  assert.deepEqual(sectorLevels(level), [
    { date: "2026-12-01", close: 100 },
    { date: "2026-12-02", close: 101.5 },
  ]);
  assert.deepEqual(sectorLevels(null), []);
  assert.deepEqual(sectorLevels({ sessions: "[1,1]", series: '{"c":[1]}' }), []);
});

test("relativeStrength sets each bar against the sector's close for its own period", () => {
  const zone = "Asia/Kolkata";
  // Daily bars open at 09:15 IST.
  const daily = [
    { timestamp: at("2026-11-30T03:45:00Z"), close: 10 },
    { timestamp: at("2026-12-01T03:45:00Z"), close: 10 },
    { timestamp: at("2026-12-02T03:45:00Z"), close: 22 },
    { timestamp: at("2026-12-03T03:45:00Z"), close: 30 },
  ];
  const levels = [
    { date: "2026-12-01", close: 100 },
    { date: "2026-12-02", close: 110 },
  ];
  const round = (values) => values.map((v) => (v === null ? null : Math.round(v * 1e6) / 1e6));
  // 30 Nov is before the level; 3 Dec carries 2 Dec's close.
  assert.deepEqual(round(relativeStrength(daily, levels, zone)), [null, 0, 100, 172.727273]);

  // A weekly bar opens Monday but closes Friday: it takes the week's last level, not Monday's.
  const weekly = [
    { timestamp: at("2026-11-23T03:45:00Z"), close: 10 },
    { timestamp: at("2026-11-30T03:45:00Z"), close: 12 },
  ];
  const week = [
    { date: "2026-11-23", close: 100 },
    { date: "2026-11-27", close: 125 },
    { date: "2026-12-04", close: 100 },
  ];
  assert.deepEqual(round(relativeStrength(weekly, week, zone)), [0, 50]);
  assert.deepEqual(relativeStrength(daily, [], zone), [null, null, null, null]);

  // Based at the first bar on screen: 0 there, the bars before it read against it too.
  assert.deepEqual(round(relativeStrength(daily, levels, zone, daily[2].timestamp)), [null, -50, 0, 36.363636]);
  // A base before the level begins falls to the first bar it covers.
  assert.deepEqual(round(relativeStrength(daily, levels, zone, daily[0].timestamp)), [null, 0, 100, 172.727273]);
});

test("ratingPoints keeps rated sessions in date order", () => {
  const rows = [
    { observed_on: "2026-12-02", rs_rating: "87.5" },
    { observed_on: "2026-12-01", rs_rating: 80 },
    { observed_on: "2026-12-03", rs_rating: null },
    { observed_on: "2026-12-04", rs_rating: "n/a" },
  ];
  assert.deepEqual(ratingPoints(rows), [
    { date: "2026-12-01", value: 80 },
    { date: "2026-12-02", value: 87.5 },
  ]);
  assert.deepEqual(ratingPoints(null), []);
});

test("ratingSeries reads each bar's own session, and a week its last rating", () => {
  const daily = [
    { timestamp: at("2026-11-30T03:45:00Z") },
    { timestamp: at("2026-12-01T03:45:00Z") },
    { timestamp: at("2026-12-02T03:45:00Z") },
    { timestamp: at("2026-12-03T03:45:00Z") },
  ];
  const ratings = [
    { date: "2026-12-01", value: 70 },
    { date: "2026-12-02", value: 75 },
  ];
  // Before the first rating: null. A session not rated carries the last rating.
  assert.deepEqual(ratingSeries(daily, ratings, IST), [null, 70, 75, 75]);

  const weekly = [{ timestamp: at("2026-11-23T03:45:00Z") }, { timestamp: at("2026-11-30T03:45:00Z") }];
  const days = [
    { date: "2026-11-23", value: 50 },
    { date: "2026-11-27", value: 60 },
    { date: "2026-12-04", value: 90 },
  ];
  assert.deepEqual(ratingSeries(weekly, days, IST), [60, 90]);
  assert.deepEqual(ratingSeries(daily, [], IST), [null, null, null, null]);
});

const bar = (iso, close = 100) => ({ timestamp: at(iso), open: 99, high: 101, low: 98, close, volume: 500 });
const quote = (iso, price, session, volume = null) => ({ price, traded_at: iso, session, volume });

test("withQuote moves the last intraday bar within its interval", () => {
  const last = bar("2026-12-04T05:00:00Z");
  assert.deepEqual(withQuote(last, quote("2026-12-04T05:03:30Z", 103, "2026-12-04"), "5m", IST), {
    ...last,
    close: 103,
    high: 103,
  });
});

test("withQuote opens a new intraday bar on the grid", () => {
  const last = bar("2026-12-04T05:00:00Z");
  assert.deepEqual(withQuote(last, quote("2026-12-04T05:17:10Z", 97, "2026-12-04"), "5m", IST), {
    timestamp: at("2026-12-04T05:15:00Z"),
    open: 97,
    high: 97,
    low: 97,
    close: 97,
    volume: 0,
  });
  // The next session's first 15-minute bar is 09:15 IST, on yesterday's grid.
  const lastOfDay = bar("2026-12-03T09:45:00Z");
  assert.equal(withQuote(lastOfDay, quote("2026-12-04T03:50:00Z", 97, "2026-12-04"), "15m", IST).timestamp, at("2026-12-04T03:45:00Z"));
});

test("withQuote moves today's daily bar and sets the day's volume", () => {
  const last = bar("2026-12-04T03:45:00Z");
  assert.deepEqual(withQuote(last, quote("2026-12-04T08:00:00Z", 104, "2026-12-04", 9000), "D", IST), {
    ...last,
    close: 104,
    high: 104,
    volume: 9000,
  });
});

test("withQuote opens the next session's daily bar across a weekend", () => {
  const friday = bar("2026-12-04T03:45:00Z");
  const monday = withQuote(friday, quote("2026-12-07T04:00:00Z", 95, "2026-12-07", 700), "D", IST);
  assert.deepEqual(monday, { timestamp: at("2026-12-07T03:45:00Z"), open: 95, high: 95, low: 95, close: 95, volume: 700 });
});

test("withQuote opens a new session's daily bar on the day's range, from the previous close", () => {
  const friday = bar("2026-12-03T18:30:00Z", 100);
  const live = { ...quote("2026-12-07T09:09:00Z", 104, "2026-12-07"), previous_close: 100, day_high: 105, day_low: 99.5 };
  assert.deepEqual(withQuote(friday, live, "D", IST), { timestamp: at("2026-12-06T18:30:00Z"), open: 100, high: 105, low: 99.5, close: 104, volume: 0 });
  // An intraday bar never takes the day's range.
  assert.equal(withQuote(bar("2026-12-07T05:00:00Z"), live, "5m", IST).high, 104);
});

test("indexWithQuote adds today to an index's daily bars and opens a new week on Monday", () => {
  // NSE's index bars, stamped at IST midnight; the last is Friday's close.
  const day = (date, close) => ({ timestamp: Date.parse(`${date}T00:00:00+05:30`), open: close, high: close + 1, low: close - 1, close, volume: 0 });
  const days = [day("2026-12-01", 98), day("2026-12-04", 100)];
  const live = { ...quote("2026-12-07T09:09:00Z", 104, "2026-12-07"), previous_close: 100, day_high: 105, day_low: 99 };
  const monday = Date.parse("2026-12-07T00:00:00+05:30");
  assert.deepEqual(indexWithQuote(days, live, "D", IST), { timestamp: monday, open: 100, high: 105, low: 99, close: 104, volume: 0 });
  assert.equal(indexWithQuote(days, live, "W", IST).timestamp, monday);
  // The month's bar keeps its first open and takes today's close.
  assert.deepEqual(indexWithQuote(days, live, "M", IST), { ...days[0], high: 105, low: 97, close: 104 });
  assert.equal(indexWithQuote(days, quote("2026-12-03T09:00:00Z", 104, "2026-12-03"), "D", IST), null);
});

test("withQuote ignores an older quote or no price", () => {
  const last = bar("2026-12-04T03:45:00Z");
  assert.equal(withQuote(last, quote("2026-12-03T09:00:00Z", 104, "2026-12-03"), "D", IST), null);
  assert.equal(withQuote(last, quote("2026-12-04T09:00:00Z", 0, "2026-12-04"), "D", IST), null);
  assert.equal(withQuote(undefined, quote("2026-12-04T09:00:00Z", 104, "2026-12-04"), "D", IST), null);
  assert.equal(withQuote(last, null, "D", IST), null);
});

test("withQuote only moves the last weekly bar", () => {
  const week = bar("2026-11-29T18:30:00Z");
  assert.equal(withQuote(week, quote("2026-12-04T08:00:00Z", 105, "2026-12-04", 9000), "W", IST).timestamp, week.timestamp);
});

test("candlePulses only while the quote that moved the last bar is live", () => {
  const moved = at("2026-12-04T05:00:00Z");
  const now = Date.parse("2026-12-04T05:10:00Z");
  const fresh = { fetched_at: "2026-12-04T05:05:00Z" };
  assert.equal(candlePulses(moved, moved, fresh, now), true);
  // Older than 20 minutes: the quotes stopped, so the beat stops.
  assert.equal(candlePulses(moved, moved, { fetched_at: "2026-12-04T04:45:00Z" }, now), false);
  // No quote has moved a bar, or the last bar is another (a reload, another interval).
  assert.equal(candlePulses(null, moved, fresh, now), false);
  assert.equal(candlePulses(moved, at("2026-12-04T05:05:00Z"), fresh, now), false);
  assert.equal(candlePulses(moved, moved, null, now), false);
});

test("indexBars reads an NSE index object as daily bars dated to their session", () => {
  const bars = indexBars(
    { d: ["2026-12-03", "2026-12-04"], o: [6004.55, 6034.05], h: [6058.85, 6106.45], l: [5960.3, 5990.2], c: [6045, 6099.5], v: [44116596, 0] },
    "Asia/Kolkata",
  );
  assert.equal(bars.length, 2);
  assert.equal(new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(bars[1].timestamp), "2026-12-04");
  assert.deepEqual(bars[1], { timestamp: Date.parse("2026-12-04T00:00:00+05:30"), open: 6034.05, high: 6106.45, low: 5990.2, close: 6099.5, volume: 0 });
});

test("indexBars refuses a malformed object and drops a bar with a missing price", () => {
  assert.deepEqual(indexBars(null, "Asia/Kolkata"), []);
  assert.deepEqual(indexBars({ d: ["2026-12-04"], o: [1], h: [1], l: [1] }, "Asia/Kolkata"), []);
  assert.deepEqual(indexBars({ d: ["2026-12-04"], o: [1], h: [1], l: [1], c: [1] }, "America/New_York"), []);
  const bars = indexBars({ d: ["2026-12-03", "2026-12-04"], o: [1, null], h: [2, 2], l: [1, 1], c: [2, 2] }, "Asia/Kolkata");
  assert.equal(bars.length, 1);
});

test("periodBars folds daily bars into Monday-to-Friday weeks and calendar months", () => {
  const days = ["2026-11-27", "2026-11-30", "2026-12-01", "2026-12-04", "2026-12-07"];
  const daily = indexBars({ d: days, o: [10, 20, 21, 22, 30], h: [11, 25, 26, 23, 31], l: [9, 19, 18, 21, 29], c: [10.5, 21, 22, 23, 30.5], v: [1, 2, 3, 4, 5] }, "Asia/Kolkata");
  const weeks = periodBars(daily, "W", "Asia/Kolkata");
  assert.deepEqual(weeks.map((bar) => [bar.open, bar.high, bar.low, bar.close, bar.volume]), [[10, 11, 9, 10.5, 1], [20, 26, 18, 23, 9], [30, 31, 29, 30.5, 5]]);
  assert.equal(weeks[1].timestamp, daily[1].timestamp);
  const months = periodBars(daily, "M", "Asia/Kolkata");
  assert.deepEqual(months.map((bar) => [bar.open, bar.close, bar.volume]), [[10, 21, 3], [21, 30.5, 12]]);
  assert.equal(periodBars(daily, "D", "Asia/Kolkata"), daily);
});

test("an index offers the intervals NSE publishes", () => {
  assert.deepEqual(INDEX_INTERVALS, ["D", "W", "M"]);
});

// In session Yahoo served many NSE names without yesterday's daily bar (8-9 Dec 2026).
const gapDays = [bar("2026-12-07T03:45:00Z", 240), bar("2026-12-09T03:45:00Z", 274)];
const live = { ...quote("2026-12-09T06:00:00Z", 274, "2026-12-09"), previous_close: 250 };

// On 10 Dec 2026 the chart drew MANAKSTEEL from Friday 4 Dec straight to Tuesday 8 Dec.
const sessionsTo10Dec = ["01", "02", "03", "04", "07", "08", "09", "10"].map((d) => bar(`2026-12-${d}T03:45:00Z`));
const without7Dec = sessionsTo10Dec.filter((b) => b.timestamp !== at("2026-12-07T03:45:00Z"));
const live10Dec = { ...quote("2026-12-10T07:00:00Z", 163.1, "2026-12-10"), previous_close: 159.9 };
const hour = (iso, open, high, low, close, volume) => ({ timestamp: at(iso), open, high, low, close, volume });

test("lacksSession: a weekday of the last fortnight has no daily bar", () => {
  assert.equal(lacksSession(gapDays, live, IST), true);
  assert.equal(lacksSession(gapDays, { ...live, previous_close: null }, IST), true);
  const whole = [gapDays[0], bar("2026-12-08T03:45:00Z", 250), gapDays[1]];
  assert.equal(lacksSession(whole, live, IST), false);
  assert.equal(lacksSession(gapDays, null, IST), false);
  // Three sessions back, with yesterday's bar present.
  assert.equal(lacksSession(without7Dec, live10Dec, IST), true);
  assert.equal(lacksSession(sessionsTo10Dec, live10Dec, IST), false);
  // Weekdays before a young listing's first bar are not missing.
  assert.equal(lacksSession(sessionsTo10Dec.slice(-3), live10Dec, IST), false);
});

test("withMissingSessions fills a session three back in place, at its own last close", () => {
  const hours = [
    hour("2026-12-07T03:45:00Z", 142.75, 144.79, 140.17, 143.9, 18644),
    hour("2026-12-07T04:45:00Z", 141.08, 146.51, 141.08, 146.51, 41373),
    hour("2026-12-08T03:45:00Z", 146.52, 152.5, 146.52, 151.05, 0), // already a daily bar
    hour("2026-12-10T03:45:00Z", 160.2, 164, 158.01, 159.3, 0), // today's: the live bar's
  ];
  const filled = withMissingSessions(without7Dec, hours, live10Dec, IST);
  assert.deepEqual(filled.map((b) => b.timestamp), sessionsTo10Dec.map((b) => b.timestamp));
  assert.deepEqual(filled[4], { timestamp: at("2026-12-07T03:45:00Z"), open: 142.75, high: 146.51, low: 140.17, close: 146.51, volume: 60017 });
  assert.equal(filled[6], without7Dec[5]);
});

test("withMissingSessions folds the missing session from its hours, closing at the previous close", () => {
  const hours = [
    hour("2026-12-07T09:45:00Z", 240, 241, 239, 240, 10), // already a daily bar
    hour("2026-12-08T03:45:00Z", 241, 246, 238, 245, 100),
    hour("2026-12-08T04:45:00Z", 245, 252, 244, 251, 200),
    hour("2026-12-09T03:45:00Z", 260, 284, 259, 274, 900), // today's: the live bar's
  ];
  const filled = withMissingSessions(gapDays, hours, live, IST);
  assert.deepEqual(filled.map((b) => new Date(b.timestamp).toISOString().slice(0, 10)), ["2026-12-07", "2026-12-08", "2026-12-09"]);
  assert.deepEqual(filled[1], { timestamp: at("2026-12-08T03:45:00Z"), open: 241, high: 252, low: 238, close: 250, volume: 300 });
  assert.equal(withMissingSessions(gapDays, hours.slice(0, 1), live, IST), gapDays);
});
