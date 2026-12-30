import { readdirSync, readFileSync } from "node:fs";
import assert from "node:assert/strict";
import test from "node:test";
import { changeText, growthCard } from "./growth-card.mjs";

const CALLS = ["2026-08-05", "2026-11-05"];
const NOW = Date.UTC(2026, 11, 30);
const check = (call_date, due, more = {}) => ({ call_date, status: "mentioned", stated_status: "stated", title_as_said: null, value_low: null, value_high: null, unit: null, due, quote: "q", ...more });
const plan = (id, dues, more = {}, last = {}) => ({
  id, type: "capacity", title: `Plan ${id} in its own words`, metric: null, value_low: null, value_high: null, unit: null, due: dues.at(-1), first_due: dues[0],
  first_call: CALLS[CALLS.length - dues.length], last_call: CALLS[1], status: "mentioned", checks: dues.map((due, n) => check(CALLS[CALLS.length - dues.length + n], due, n === dues.length - 1 ? last : {})), ...more,
});

test("leads with what the last call changed, worst first, two kinds at most", () => {
  const card = growthCard([plan("new", ["Q4 FY28"]), plan("late", ["Q3 FY27", "Q4 FY27"], { name: "Vivo plant" }), plan("done", ["Q3 FY27", "Q3 FY27"], {}, { status: "done" })], CALLS, NOW);
  assert.deepEqual(card.headline.map((one) => one.text), ["1 pushed later", "1 done"]);
  assert.deepEqual(card.lines.map((line) => [line.name, changeText(line)]), [["Vivo plant", "Q3 → Q4 FY27"], ["Plan done in its own words", "Done"], ["Plan new in its own words", "New"]]);
});

test("a year told to the quarter is no move", () => {
  const card = growthCard([plan("a", ["FY28", "Q1 FY28"])], CALLS, NOW);
  assert.deepEqual(card.headline, [{ text: "No change", tone: "neutral" }]);
  assert.equal(card.next.due, "Q1 FY28");
});

test("the plan due next is the soonest, never one already due or done", () => {
  const rows = [plan("past", ["Q1 FY27", "Q1 FY27"]), plan("far", ["FY29", "FY29"]), plan("near", ["Q4 FY27", "Q4 FY27"]), plan("done", ["Q3 FY27", "Q3 FY27"], {}, { status: "done" }), plan("undated", [null, null])];
  assert.equal(growthCard(rows, CALLS, NOW).next.name, "Plan near in its own words");
});

test("of more changes than fit, the soonest due are shown, one with no date last", () => {
  const card = growthCard([plan("undated", [null]), plan("d", ["FY30"]), plan("c", ["Q2 FY28"]), plan("a", ["Q4 FY27"]), plan("b", ["Q1 FY28"])], CALLS, NOW);
  assert.deepEqual([card.headline[0].text, ...card.lines.map((line) => line.id)], ["5 new", "a", "b", "c"]);
});

test("a habit needs three dated plans, and is set against the usual", () => {
  const kept = (id) => plan(id, ["Q4 FY27", "Q4 FY27"]), late = (id) => plan(id, ["Q4 FY27", "Q1 FY28"]);
  assert.equal(growthCard([kept("a"), late("b")], CALLS, NOW).moved, null);
  assert.deepEqual(growthCard([kept("a"), late("b"), late("c")], CALLS, NOW).moved, { of: 3, late: 2, tone: "caution" });
  assert.equal(growthCard([kept("a"), kept("b"), kept("c"), late("d")], CALLS, NOW).moved.tone, "neutral");
  assert.equal(growthCard([kept("a"), kept("b"), kept("c")], CALLS, NOW).moved.tone, "positive");
});

test("no growth plan, no card; a plan not judged yet still counts", () => {
  assert.equal(growthCard([plan("it", ["Q4 FY27", "Q4 FY27"], { growth: false }), plan("g", ["FY27"], { type: "guidance" })], CALLS, NOW), null);
  assert.equal(growthCard(undefined, CALLS, NOW), null);
  assert.ok(growthCard([plan("a", ["Q4 FY27", "Q4 FY27"])], CALLS, NOW));
});

test("a card on the stock page opens a tab through the page, never by a link: the page reads its address once", () => {
  const folder = new URL("../components/stock/", import.meta.url);
  const linked = readdirSync(folder).filter((file) => /href=\{?["'`]\?tab=/.test(readFileSync(new URL(file, folder), "utf8")));
  assert.deepEqual(linked, []);
});

test("a card with a button in its corner has no info toggle, which is drawn in the same corner", () => {
  const folder = new URL("../components/stock/", import.meta.url);
  const both = readdirSync(folder).filter((file) => readFileSync(new URL(file, folder), "utf8").split("<Panel").slice(1)
    .some((panel) => /^\s[^]*?\binfo=/.test(panel.split(/<(?:button|Button|PanelSheet|Link)\b/)[0]) && /<(?:button|Button)\b[^]*?absolute top-4 right-4/.test(panel)));
  assert.deepEqual(both, []);
});
