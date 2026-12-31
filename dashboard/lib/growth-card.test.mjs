import { readdirSync, readFileSync } from "node:fs";
import assert from "node:assert/strict";
import test from "node:test";
import { changeText, growthCard, sizeText } from "./growth-card.mjs";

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

test("a plan is shown with its size, which is never a share, a length of time or a number its words already say", () => {
  const sized = (low, high, unit, more = {}) => sizeText({ ...plan("a", ["FY28"]), name: "Chetak capacity", value_low: low, value_high: high, unit, ...more });
  assert.equal(sized(80000, 80000, "units per month"), "80,000 units per month");
  assert.equal(sized(3.5, 4, "GW"), "3.5–4 GW");
  assert.equal(sized(25, 25, "US$ million", { metric: "annual supplies" }), "US$ 25 million annual supplies");
  for (const unit of ["%", "x", "months", null]) assert.equal(sized(70, 70, unit), null, unit);
  assert.equal(sized(2.3, 1.6, "MTPA"), null, "two parts of one plan are not a range");
  assert.equal(sized(null, null, "MTPA"), null);
  assert.equal(sized(9557, 9557, "MW", { name: null, title: "Capacity addition of 9,557 MW" }), null);
});

test("a new plan says when it is due, so two of one name are told apart; a moved date is told once, beside it", () => {
  const card = growthCard([plan("a", ["FY28"], { name: "Data centre" }), plan("b", ["FY30"], { name: "Data centre" }), plan("c", ["Q3 FY27", "Q4 FY27"], { name: "Plant" })], CALLS, NOW);
  assert.deepEqual(card.lines.map((line) => line.detail), [null, "FY28", "FY30"]);
});

test("money says what it is of, or is left out", () => {
  const money = (metric) => sizeText({ ...plan("a", ["FY28"]), name: "Dharwad plant", value_low: 150, value_high: 200, unit: "Rs crore", metric });
  assert.equal(money("peak annual revenue"), "₹150–200 Cr peak annual revenue");
  for (const metric of [null, "plant commissioning", "a measure told in far too many words for a card"]) assert.equal(money(metric), null);
});

test("a plan the model says was cut leads, with both figures; one it says nothing of is not called smaller", () => {
  const was = { value_low: 9557, value_high: 9557, unit: "MW" }, is = { value_low: 8000, value_high: 8000, unit: "MW" };
  const cut = plan("cut", ["FY27", "FY27"], { name: "Capacity addition", ...is, resized: "smaller" });
  Object.assign(cut.checks[0], was);
  Object.assign(cut.checks[1], is);
  const late = plan("late", ["Q3 FY27", "Q4 FY27"]);
  const card = growthCard([late, cut], CALLS, NOW);
  assert.deepEqual(card.headline[0], { text: "1 made smaller", tone: "caution" });
  assert.deepEqual([card.lines[0].detail, changeText(card.lines[0])], ["9,557 MW → 8,000 MW · FY27", "Smaller"]);
  assert.deepEqual(growthCard([{ ...cut, resized: undefined }], CALLS, NOW).headline[0].text, "No change");
  assert.equal(growthCard([{ ...cut, resized: "bigger" }], CALLS, NOW).lines[0].key, "raised");
  assert.equal(growthCard([{ ...cut, resized: "smaller", checks: [cut.checks[0], { ...cut.checks[1], status: "done" }] }], CALLS, NOW).lines[0].key, "kept", "what is finished was not cut");
});

test("a plant told by its cost is a plan once judged growth; a year's budget is not", () => {
  const spending = (more) => plan("saudi", ["Q2 FY27", "Q1 FY28"], { type: "capex", name: "Saudi plant", ...more }, { status: "delayed" });
  assert.equal(growthCard([spending({ growth: true })], CALLS, NOW).lines[0].name, "Saudi plant");
  for (const growth of [false, undefined]) assert.equal(growthCard([spending({ growth })], CALLS, NOW), null);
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
