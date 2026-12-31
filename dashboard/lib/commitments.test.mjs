import assert from "node:assert/strict";
import test from "node:test";

import {
  axis,
  bar,
  dueEnd,
  dueText,
  figure,
  filedSoFar,
  filterCounts,
  filterRows,
  fiscalQuarter,
  history,
  nextCheck,
  proof,
  sections,
  slip,
  slipText,
  standing,
  standingTone,
  timelineRows,
  trail,
  yardstick,
} from "./commitments.mjs";
import { objectKey } from "./object-gate.mjs";

const day = (iso) => Date.parse(`${iso}T00:00:00Z`);
const iso = (at) => (at === null ? null : new Date(at).toISOString().slice(0, 10));
const CALLS = ["2026-05-15", "2026-08-05", "2026-11-05"];
const NOW = day("2026-12-20");

const check = (call_date, status, due = null, low = null, high = low, unit = low === null ? null : "%") => ({
  call_date, status, stated_status: { new: "stated", mentioned: "stated" }[status] ?? status, due, value_low: low, value_high: high, unit, title_as_said: "t", quote: "q",
});
const promise = (checks, extra = {}) => {
  const last = checks[checks.length - 1];
  return {
    id: "X-1", type: "target", title: "Noida plant opens", metric: null, status: last.status, checks,
    value_low: last.value_low, value_high: last.value_high, unit: last.unit,
    first_call: checks[0].call_date, last_call: last.call_date, first_due: checks[0].due,
    due: checks.findLast((c) => c.due)?.due ?? null, ...extra,
  };
};

test("a company's ledger is one R2 object an NSE viewer may read", () => {
  assert.equal(objectKey("NSE", "commitments", "M&M"), "live/NSE/commitments/M&M.json");
  assert.equal(objectKey("US", "commitments", "AAPL"), null);
  assert.equal(objectKey("NSE", "commitments", "../x"), null);
});

test("a due date is the last day of the period it names, as the worker reads it", () => {
  // sentiment/commitments.py due_end: the same texts, the same days.
  for (const [text, end] of [
    ["Q2 FY27", "2026-09-30"], ["Q4 FY27", "2027-03-31"], ["H1 FY27", "2026-09-30"], ["H2 FY27", "2027-03-31"],
    ["FY28", "2028-03-31"], ["FY2028", "2028-03-31"], ["2030", "2030-03-31"],
    ["December 2026", "2026-12-31"], ["July-August 2026", "2026-08-31"], ["Feb 2028", "2028-02-29"],
    ["CY2027", "2027-12-31"], ["CY28", "2028-12-31"], ["Q1 CY2027", "2027-03-31"], ["H1 CY27", "2027-06-30"],
    ["2027", "2027-03-31"], ["2026", "2026-12-31"], ["Q2 2027", null], ["2029-2031", null],
    ["FY29-30", null], ["medium term", null], ["9M FY27", null], [null, null],
  ]) assert.equal(iso(dueEnd(text, "2026-11-06")), end, String(text));
});

test("the financial year starts in April", () => {
  assert.deepEqual(fiscalQuarter(day("2026-12-20")), { year: 2027, quarter: 3 });
  assert.deepEqual(fiscalQuarter(day("2027-01-01")), { year: 2027, quarter: 4 });
  assert.deepEqual(fiscalQuarter(day("2026-04-01")), { year: 2027, quarter: 1 });
});

test("the next call answers for the quarter after the latest one read, or the last one over", () => {
  assert.equal(iso(nextCheck(CALLS, NOW)), "2026-12-31");
  // January: the quarter is over, its call not yet held.
  assert.equal(iso(nextCheck(CALLS, day("2027-01-10"))), "2026-12-31");
  assert.equal(iso(nextCheck(["2026-05-15"], NOW)), "2026-09-30", "a company whose calls are still to be read");
});

test("figures carry their unit", () => {
  assert.equal(figure(1500, 1600, "Rs crore"), "₹1,500–1,600 Cr");
  assert.equal(figure(24, null, "%"), "24%+");
  assert.equal(figure(3, 3, "x"), "3×");
  assert.equal(figure(20, 25, "US$ million"), "US$ 20–25 million");
  assert.equal(figure(null, 5, "MW"), "up to 5 MW");
  assert.equal(figure(null, null, "%"), null);
});

test("each standing, the first that applies", () => {
  const at = (...checks) => standing(promise(checks), CALLS);
  assert.equal(at(check(CALLS[0], "new", "Q2 FY27"), check(CALLS[1], "done", "Q2 FY27")), "kept");
  assert.equal(at(check(CALLS[0], "new"), check(CALLS[1], "dropped")), "dropped");
  assert.equal(at(check(CALLS[0], "new", "Q2 FY27"), check(CALLS[2], "on_track", "Q2 FY27")), "late");
  assert.equal(at(check(CALLS[0], "new", "Q2 FY27")), "unanswered");
  assert.equal(at(check(CALLS[0], "new", "FY28")), "quiet");
  assert.equal(at(check(CALLS[2], "new", "FY28")), "new");
  assert.equal(at(check(CALLS[0], "new", "FY27", 60), check(CALLS[2], "mentioned", "FY27", 80)), "raised");
  assert.equal(at(check(CALLS[0], "new", "FY27", 60), check(CALLS[2], "on_track", "FY27", 50)), "cut");
  assert.equal(at(check(CALLS[0], "new", "Q3 FY27"), check(CALLS[2], "delayed", "Q4 FY27")), "later");
  assert.equal(at(check(CALLS[0], "new", "FY28"), check(CALLS[2], "ahead", "FY27")), "sooner");
  assert.equal(at(check(CALLS[0], "new", "FY28"), check(CALLS[2], "on_track", "FY28")), "track");
  assert.equal(at(check(CALLS[0], "new", "FY28"), check(CALLS[2], "mentioned", "FY28")), "same");
});

test("a plant due this month is not past due, whatever an earlier reading stored", () => {
  const at = (...checks) => standing(promise(checks), CALLS);
  assert.equal(at(check(CALLS[1], "new", "December 2026"), check(CALLS[2], "on_track", "December 2026")), "track");
  const misread = { ...check(CALLS[2], "ahead", "December 2026"), stated_status: "on_track" };
  assert.equal(at(check(CALLS[1], "new", "Q3 FY27"), misread), "track");
});

test("a figure given once its period is over is the result, and a date before the promise is no date", () => {
  const guided = promise([check(CALLS[0], "new", "Q1 FY27", 650), check(CALLS[1], "mentioned", "Q1 FY27", 625)]);
  assert.equal(standing(guided, CALLS), "reported");
  const told = timelineRows([guided], CALLS, null);
  const scale = axis(told, CALLS, NOW);
  assert.equal(bar(told[0], CALLS, scale, NOW).to, scale.at(day(CALLS[1])), "its bar reaches the call that gave the result");
  const [row] = timelineRows([promise([check(CALLS[2], "new", "Q1 FY27")])], CALLS, null);
  assert.deepEqual([row.standing, row.due], ["new", null]);
});

test("a figure for another year, in another unit or wildly apart is not a revision", () => {
  const second = (...args) => standing(promise([check(CALLS[0], "new", "FY27", 30), check(CALLS[2], "mentioned", ...args)]), CALLS);
  assert.equal(second("FY28", 60), "later", "its date moved, not its figure");
  assert.equal(second("FY27", 60, 60, "bps"), "same");
  assert.equal(second("FY27", 3000), "same");
  assert.equal(second("FY27", 30, null), "same", "30% and then 30% or more");
  assert.equal(second("FY27", 25, 30), "same", "30%, then 25-30%: the same figure said more loosely");
  assert.equal(second("FY27", 35, 40), "raised");
});

test("a project's figure is not raised or cut: the next call may give one phase of it", () => {
  const plant = promise(
    [check(CALLS[1], "new", "FY27", 168, 168, "MW"), check(CALLS[2], "on_track", "FY27", 44, 44, "MW")],
    { type: "capacity" },
  );
  assert.equal(standing(plant, CALLS), "track");
  assert.deepEqual(trail(plant), []);
});

test("raised is green for revenue and grey for capex", () => {
  const of = (title) => standingTone(promise([check(CALLS[0], "new")], { title }), "raised");
  assert.equal(of("FY27 revenue growth"), "positive");
  assert.equal(of("FY27 capex for capacity"), "neutral");
  assert.equal(of("Net debt below Rs 500 crore"), "neutral");
});

test("the figure's trail keeps only the moves, and starts again when it is another figure", () => {
  const entry = promise([
    check(CALLS[0], "new", "FY28", 30), check(CALLS[1], "ahead", "FY27", 60), check(CALLS[2], "mentioned", "FY27", 80),
  ]);
  assert.deepEqual(trail(entry), ["60%", "80%"]);
  assert.deepEqual(trail(promise([check(CALLS[0], "new", "FY27", 30), check(CALLS[1], "mentioned", "FY27", 30)])), []);
});

test("a moved date is counted in quarters from the first one given", () => {
  const entry = promise([check(CALLS[0], "new", "Q2 FY27"), check(CALLS[1], "delayed", "Q3 FY27"), check(CALLS[2], "on_track", "Q3 FY27")]);
  assert.equal(slip(entry), 1);
  assert.equal(slipText(1), "1 quarter later");
  assert.equal(slipText(-2), "2 quarters sooner");
  assert.equal(slipText(0), null);
  assert.equal(dueText(entry), "Q2 → Q3 FY27");
  assert.equal(dueText(promise([check(CALLS[0], "new", "FY28"), check(CALLS[1], "delayed", "FY29")])), "FY28 → FY29");
  assert.equal(dueText(promise([check(CALLS[0], "new", "H2 FY28"), check(CALLS[1], "on_track", "FY28")])), "FY28");
  assert.equal(dueText(promise([check(CALLS[0], "new")])), "No date");
});

const annual = (title, low, unit = "%", due = "FY27") => promise([check(CALLS[0], "new", due, low, low, unit)], { title });

test("only a company-wide figure for one year is held against the filings", () => {
  assert.equal(yardstick(annual("FY27 EBITDA margin of 24% with exports", 24)), null, "a word not on the list is not guessed");
  assert.equal(yardstick(annual("FY27 EBITDA margin of at least 24%", 24)), "margin");
  assert.equal(yardstick(annual("FY27 consolidated revenue growth of high teens", 15)), "growth");
  assert.equal(yardstick(annual("Revenue of Rs 5,000 crore in FY27", 5000, "Rs crore")), "revenue");
  assert.equal(yardstick(annual("Telecom revenue of Rs 6,700 crore in FY27", 6700, "Rs crore")), null);
  assert.equal(yardstick(annual("Revenue of Rs 56,000 crore in FY27 (excluding Vivo)", 56000, "Rs crore")), null);
  assert.equal(yardstick(annual("FY28 revenue growth of 25% over FY27", 25, "%", "FY28")), null);
  assert.equal(yardstick(annual("Revenue growth of 20%", 20, "%", "Q2 FY27")), null);
  assert.equal(yardstick(annual("EBITDA growth of 20% in FY27", 20)), null);
});

const income = {
  periods: ["2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"],
  rows: {
    revenue: [100e7, 100e7, 100e7, 100e7, 120e7, 130e7],
    operating_profit: [20e7, 20e7, 20e7, 20e7, 32e7, 33e7],
    other_income: [0, 0, 0, 0, 2e7, 3e7],
  },
};

test("the filed quarters so far are set beside the promise", () => {
  assert.deepEqual(filedSoFar(annual("Revenue growth of 20% in FY27", 20), income), { period: "H1 FY27", quarters: 2, amount: 25 });
  assert.deepEqual(filedSoFar(annual("EBITDA margin of 24% in FY27", 24), income), { period: "H1 FY27", quarters: 2, amount: 24 });
  assert.deepEqual(filedSoFar(annual("Revenue of Rs 500 crore in FY27", 500, "Rs crore"), income), { period: "H1 FY27", quarters: 2, amount: 250 });
});

test("a promise beside its filed figure: short, in line, above", () => {
  const of = (low, high, unit, amount) => proof({
    entry: { ...annual("x", low, unit), value_high: high }, filed: { period: "H1 FY27", quarters: 2, amount },
  });
  const read = ({ words, tone, value }) => [words, tone, value];
  assert.deepEqual(read(of(24, 24, "%", 23.9)), ["0.1 points short", "caution", "23.9%"]);
  assert.deepEqual(read(of(15, 20, "%", 18)), ["In line", "positive", "18%"]);
  assert.deepEqual(read(of(15, 20, "%", 25.4)), ["5.4 points above", "positive", "25.4%"]);
  assert.deepEqual(read(of(24, null, "%", 24)), ["In line", "positive", "24%"]);
  // Revenue adds up: half the year filed and 45% of it earned is not a miss.
  assert.deepEqual(read(of(1000, 1100, "Rs crore", 450)), ["45% of it, 2 of 4 quarters filed", "neutral", "₹450 Cr"]);
  assert.deepEqual(read(of(1000, 1100, "Rs crore", 1010)), ["Reached", "positive", "₹1,010 Cr"]);
  const drawn = of(10, 20, "%", -5);
  assert.equal(drawn.reach, 0, "a fall starts the gauge below zero");
  assert.ok(drawn.from < drawn.to && drawn.to < 1);
  assert.equal(proof({ entry: annual("x", 1), filed: null }), null);
});

test("no filed figure where the filings cannot say", () => {
  assert.equal(filedSoFar(annual("Revenue growth of 20% in FY28", 20, "%", "FY28"), income), null, "no quarter of it filed");
  const gap = { ...income, rows: { ...income.rows, revenue: [100e7, 100e7, 100e7, 100e7, null, 130e7] } };
  assert.equal(filedSoFar(annual("Revenue growth of 20% in FY27", 20), gap), null, "its first quarter is missing");
  const bank = { ...income, rows: { ...income.rows, net_interest_income: [1, 1, 1, 1, 1, 1] } };
  assert.equal(filedSoFar(annual("Revenue growth of 20% in FY27", 20), bank), null);
  const unsaid = { ...income, rows: { ...income.rows, other_income: [] } };
  assert.equal(filedSoFar(annual("EBITDA margin of 24% in FY27", 24), unsaid), null, "other income not reported");
  assert.equal(filedSoFar(annual("Revenue growth of 20% in FY27", 20), null), null);
});

const LEDGER = [
  promise([check(CALLS[0], "new", "Q2 FY27"), check(CALLS[1], "delayed", "Q3 FY27"), check(CALLS[2], "on_track", "Q3 FY27")], { id: "next" }),
  promise([check(CALLS[2], "new", "FY27")], { id: "year" }),
  promise([check(CALLS[2], "new", "FY28")], { id: "following" }),
  promise([check(CALLS[2], "new", "FY40")], { id: "later" }),
  promise([check(CALLS[0], "new", "Q1 FY27")], { id: "unanswered" }),
  promise([check(CALLS[2], "new")], { id: "undated" }),
  promise([check(CALLS[0], "new", "Q2 FY27"), check(CALLS[1], "done", "Q2 FY27")], { id: "settled" }),
];

test("the board is ordered by when a promise must be proved", () => {
  const rows = timelineRows(LEDGER, CALLS, null);
  const board = sections(rows, CALLS, NOW);
  assert.deepEqual(board.map((s) => s.key), ["next", "year", "following", "later", "unanswered", "undated", "settled"]);
  assert.deepEqual(board.map((s) => s.rows.map((r) => r.entry.id)), board.map((s) => [s.key]));
  assert.deepEqual(board.slice(1, 4).map((s) => s.title), ["Rest of FY27", "FY28", "FY29 and later"]);
  // After the year's last quarter is the next to be reported, nothing is left of the year.
  assert.deepEqual(sections(rows, [...CALLS, "2027-01-28"], day("2027-02-10"))[0].key, "next");
});

test("the filters count what they hold, and a date moved earlier in the story still counts as slipped", () => {
  const rows = timelineRows(LEDGER, CALLS, null);
  const counts = Object.fromEntries(filterCounts(rows).map((f) => [f.key, f.count]));
  assert.deepEqual(counts, { kept: 1, slipped: 1, unanswered: 1, new: 4 });
  assert.deepEqual(filterRows(rows, "slipped").map((r) => r.entry.id), ["next"]);
  const said = promise([check(CALLS[0], "new", "FY28"), check(CALLS[1], "delayed", "FY28"), check(CALLS[2], "on_track", "FY28")]);
  assert.equal(filterRows(timelineRows([said], CALLS, null), "slipped").length, 1, "management said it was late, and gave no new date");
  assert.equal(filterRows(rows, null).length, LEDGER.length);
});

test("the axis gives this year its quarters and each later year one column", () => {
  const scale = axis(timelineRows(LEDGER, CALLS, null), CALLS, NOW);
  assert.deepEqual(scale.columns.map((c) => `${c.label} ${c.group}`.trim()),
    ["Q1 FY27", "Q2 FY27", "Q3 FY27", "Q4 FY27", "FY28", "FY29", "FY30", "FY31+"]);
  assert.equal(scale.at(day("2020-01-01")), 0);
  assert.equal(scale.at(day("2060-01-01")), 1);
  assert.ok(scale.at(day("2026-06-30")) < scale.at(NOW) && scale.at(NOW) < scale.at(day("2028-03-31")));
  // A ledger that looks no further than this year still shows the next.
  assert.equal(axis([], CALLS, NOW).columns.length, 5);
});

test("a bar runs to the date first given, then to where it was moved or is still owed", () => {
  const rows = timelineRows(LEDGER, CALLS, null);
  const scale = axis(rows, CALLS, NOW);
  const of = (id) => bar(rows.find((r) => r.entry.id === id), CALLS, scale, NOW);
  assert.equal(of("next").to, scale.at(day("2026-09-30")));
  assert.equal(of("next").late, scale.at(day("2026-12-31")));
  assert.equal(of("unanswered").late, scale.at(NOW), "owed until today");
  assert.equal(of("year").late, null);
  assert.equal(of("undated").open, true);
  assert.equal(of("settled").to, scale.at(day(CALLS[1])), "a settled promise ends at the call that settled it");
  assert.deepEqual(of("unanswered").marks.map((m) => m.said), [true, false, false]);
});

test("a promise's history lists the calls that left it out, and stops where it was settled", () => {
  const silent = promise([check(CALLS[0], "new", "FY28"), check(CALLS[2], "on_track", "FY28")]);
  assert.deepEqual(history(silent, CALLS).map((h) => [h.call, h.check !== null]), [[CALLS[2], true], [CALLS[1], false], [CALLS[0], true]]);
  assert.equal(history(LEDGER[6], CALLS).length, 2);
});
