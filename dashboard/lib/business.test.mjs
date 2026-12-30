import assert from "node:assert/strict";
import test from "node:test";

import { croreColumn, driversView, figureText, filedPeriod, financialsViews, hasDrivers, periodEnd, plansAhead, plansView, segmentsView, sourceOf, yearChange, yearEarlier } from "./business.mjs";

const at = (period, low, more = {}) => ({ period, low, high: low, figure: String(low), source: 0, page: 20, quote: `row ${low}`, ...more });
const driver = (key, unit, better, ...parts) => ({ key, label: key, unit, better, parts: parts.map(([scope, ...points]) => ({ scope, basis: null, points })) });
// KIMS's deck of 4 Nov 2026, page 20 and 22.
const KIMS = {
  drivers: [
    driver("Occupancy", "%", "up", ["", at("Q2 FY26", 55), at("H1 FY26", 54), at("FY26", 52.5), at("Q1 FY27", 50.2), at("Q2 FY27", 54.3), at("H1 FY27", 52.3)],
      ["Telangana", at("Q2 FY26", 61.1), at("Q2 FY27", 49.7)]),
    driver("ARPOB", "INR", "up", ["", at("Q2 FY26", 42016), at("Q2 FY27", 48277)]),
    driver("Average stay", "days", "none", ["", at("Q2 FY26", 3.58), at("Q2 FY27", 3.43)]),
    driver("Bed capacity", "beds", "up", ["", at("FY26", 6464)]),
  ],
  planned: [{ driver: "beds", label: "Bed capacity", unit: "beds", scope: "Chennai", ...at(null, 300, { page: 14 }) },
    { driver: "beds", label: "Bed capacity", unit: "beds", scope: "", ...at("FY28", 800) }],
  sources: [{ kind: "presentation", id: "https://nsearchives.nseindia.com/a.pdf", filed_on: "2026-11-04" }],
};

const segment = (name, revenue, result, assets, liabilities) => ({ name, revenue, result, assets, liabilities });
const filing = (table, more = {}) => ({ period_end: "2026-09-30", is_consolidated: true, period_days: 91, segments: table && JSON.stringify(table), ...more });
// ITC's consolidated filing for 30 Sep 2026, in rupees.
const ITC = { basis: "business", reconciled: true, rows: [segment("FMCG - Cigarettes", 16237e7, 4044e7, 14376e7, 9833e7), segment("FMCG - Others", 7218e7, 577e7, 17997e7, 3556e7)] };

test("a filed period is named by the fiscal year it ends in", () => {
  const named = [["2026-06-30", 90, "Q1 FY27"], ["2026-09-30", 91, "Q2 FY27"], ["2026-12-31", 91, "Q3 FY27"], ["2027-03-31", 89, "Q4 FY27"],
    ["2026-09-30", 182, "H1 FY27"], ["2027-03-31", 181, "H2 FY27"], ["2026-12-31", 274, "9M FY27"], ["2027-03-31", 364, "FY27"], ["2026-09-30", null, "Q2 FY27"]];
  for (const [end, days, name] of named) assert.equal(filedPeriod(end, days), name);
});

test("segments: share of revenue, margin and capital used, as filed", () => {
  const view = segmentsView([filing(ITC)]);
  assert.equal(`${view.period} ${view.basis} ${view.differs}`, "Q2 FY27 Consolidated false");
  const [cigarettes, others] = view.rows;
  assert.deepEqual([cigarettes.margin.toFixed(1), others.margin.toFixed(1), cigarettes.capital / 1e7, cigarettes.share.toFixed(1)], ["24.9", "8.0", 4543, "69.2"]);
});

test("segments: the newest filing, consolidated first, and none for a company of one segment", () => {
  const single = { basis: "single", name: "Automobiles" };
  const old = filing({ ...ITC, rows: [...ITC.rows, segment("Hotels", 1e9, 1e8, 1, 1)] }, { period_end: "2026-06-30" });
  assert.equal(segmentsView([old, filing(ITC, { is_consolidated: false }), filing(ITC)]).rows.length, 2);
  assert.equal(segmentsView([filing(ITC, { is_consolidated: false })]).basis, "Standalone");
  assert.equal(segmentsView([filing(ITC, { is_consolidated: false }), filing(single)]), null);
  for (const rows of [[], [filing(null)], [filing({ ...ITC, rows: ITC.rows.slice(0, 1) })], [filing({ ...ITC, rows: [segment("A", 0, 0), segment("B", 0, 0)] })]])
    assert.equal(segmentsView(rows), null);
});

test("segments: what was not filed or cannot be divided is missing, never a nought", () => {
  const rows = [...ITC.rows, segment("Discontinued", 0, 11e6, null, 5), segment("Nothing", 0, 0, 5, 5)];
  const shown = segmentsView([filing({ ...ITC, reconciled: false, rows })]);
  assert.equal(shown.differs, true);
  assert.equal(shown.rows.length, 3);
  assert.deepEqual([shown.rows[2].margin, shown.rows[2].capital, shown.rows[2].share], [null, null, 0]);
});

test("a crore column keeps one number of decimals", () => {
  assert.deepEqual(croreColumn([16237e7, 4.2e7, null, -102e6]), ["16,237", "4", "—", "-10"]);
  assert.deepEqual(croreColumn([4.251e7, 1e7]), ["4.25", "1.00"]);
});

test("a figure is worded in its driver's unit", () => {
  const cases = [["%", 54.3, "54.3%"], ["%", 0.66, "0.66%"], ["%", 24, "24.0%"], ["%", -2.1, "-2.1%"], ["INR", 48277, "₹48,277"], ["INR", 259, "₹259"],
    ["INR", 42364e7, "₹42,364 Cr"], ["INR", 8.5e7, "₹8.5 Cr"], ["INR", -45e7, "-₹45 Cr"], ["count", 13600, "13,600"], ["count", 36.4e7, "36.4 Cr"], ["beds", 5605, "5,605"],
    ["days", 3.43, "3.43 days"], ["x", 2.5, "2.5×"], ["tonnes", 7.27e6, "7.27 Mt"], ["tonnes", 78000, "78,000 t"], ["tonnes/annum", 35.7e6, "35.7 MTPA"],
    ["INR/tonnes", 5402, "₹5,402 a tonne"], ["watts", 14.2e9, "14.2 GW"], ["watts", 300e6, "300 MW"], ["sq ft", 16.1e6, "16.1 mn sq ft"], ["USD", 315e6, "$315 mn"]];
  for (const [unit, value, text] of cases) assert.equal(figureText(at("Q2 FY27", value), unit), text);
  assert.equal(figureText({ ...at(null, 10), high: 11 }, "%"), "10.0 to 11.0%");
  assert.equal(figureText({ ...at(null, 90e5), high: 2e7 }, "INR"), "₹90,00,000 to ₹2 Cr");
  assert.equal(figureText(null, "%"), "—");
  // Pharma's US sales are stated in either currency; a unit not known here is shown as printed.
  assert.equal(figureText(at(null, 315e6, { currency: "USD" }), "any money"), "$315 mn");
  assert.equal(figureText(at(null, 2500e7, { currency: "INR" }), "any money"), "₹2,500 Cr");
  assert.equal(figureText(at(null, 5, { figure: "5 widgets" }), "widgets"), "5 widgets");
});

test("the change over a year: points of a share, the difference of a ratio, a percentage of the rest", () => {
  const change = (unit, better, now, then, more = {}) => yearChange(at("Q2 FY27", now, more), at("Q2 FY26", then), { unit, better });
  assert.deepEqual(change("%", "up", 54.3, 55), { text: "-0.7 pt", tone: "bad" });
  assert.deepEqual(change("%", "down", 2.1, 3.3), { text: "-1.2 pt", tone: "good" });
  assert.deepEqual(change("INR", "up", 48277, 42016), { text: "+14.9%", tone: "good" });
  assert.deepEqual(change("INR", "down", 120, 100), { text: "+20.0%", tone: "bad" });
  // Muthoot Microfin's 32.7 lakh clients against 90,000 read off another chart.
  assert.equal(change("count", "up", 32.7e5, 90000), null);
  assert.deepEqual(change("days", "none", 3.43, 3.58), { text: "-0.15", tone: "none" });
  assert.deepEqual(change("beds", "up", 100, 100), { text: "0.0%", tone: "none" });
  assert.equal(change("INR", "up", 10, 0), null);
  assert.equal(change("INR", "up", 10, -5), null);
  assert.equal(change("INR", "up", 10, 5, { high: 12 }), null);
  assert.equal(change("any money", "up", 10, 5, { currency: "USD" }), null);
  assert.equal(yearChange(null, at("Q2 FY26", 1), { unit: "%", better: "up" }), null);
  assert.equal(yearEarlier("Q2 FY27"), "Q2 FY26");
  assert.equal(yearEarlier("FY00"), "FY99");
});

test("drivers open on the company's quarters, in order of time", () => {
  const view = driversView(KIMS, null, null);
  assert.deepEqual([view.part, view.kind, view.columns], ["", "quarter", ["Q2 FY26", "Q1 FY27", "Q2 FY27"]]);
  assert.deepEqual(view.rows.map((row) => [row.label, ...row.cells, row.change?.text]), [
    ["Occupancy", "55.0%", "50.2%", "54.3%", "-0.7 pt"], ["ARPOB", "₹42,016", "—", "₹48,277", "+14.9%"], ["Average stay", "3.58 days", "—", "3.43 days", "-0.15"]]);
  assert.deepEqual(view.kinds.map((kind) => kind.value), ["quarter", "half", "year"]);
  assert.deepEqual(view.parts, [{ value: "", label: "Company" }, { value: "Telangana", label: "Telangana" }]);
});

test("a part or a period not stated falls back to one that is", () => {
  assert.deepEqual(driversView(KIMS, null, "year").rows.map((row) => row.label), ["Occupancy", "Bed capacity"]);
  assert.equal(driversView(KIMS, "Telangana", "year").kind, "quarter");
  assert.equal(driversView(KIMS, "Goa", "quarter").part, "");
  const parts = { ...KIMS, drivers: [driver("Units", "count", "up", ["Cars", at("FY26", 5)], ["Tractors", at("FY26", 5)]), driver("Share", "%", "up", ["Tractors", at("FY26", 40)])] };
  assert.deepEqual([driversView(parts).part, driversView(parts).kind], ["Tractors", "year"]);
  assert.deepEqual(driversView({ ...KIMS, drivers: [] }).rows, []);
});

test("no more than five periods, the newest, and no change where the newest is not stated", () => {
  const quarters = ["Q1 FY25", "Q2 FY25", "Q3 FY25", "Q4 FY25", "Q1 FY26", "Q2 FY26"].map((period, n) => at(period, n + 1));
  const view = driversView({ ...KIMS, drivers: [driver("Stores", "count", "up", ["", ...quarters]), driver("Area", "sq ft", "up", ["", at("Q1 FY26", 5), at("Q1 FY25", 4)])] });
  assert.deepEqual(view.columns, ["Q2 FY25", "Q3 FY25", "Q4 FY25", "Q1 FY26", "Q2 FY26"]);
  assert.deepEqual(view.rows.map((row) => row.change?.text ?? null), ["+200.0%", null]);
  assert.equal(view.rows[1].point.period, "Q1 FY26");
});

test("a figure names its page and opens the deck there; a call gives the sentence", () => {
  assert.deepEqual(sourceOf(KIMS, at("Q2 FY27", 1)), { kind: "deck", page: 20, filedOn: "2026-11-04", href: "https://nsearchives.nseindia.com/a.pdf#page=20", quote: null });
  const call = { ...KIMS, sources: [{ kind: "transcript", id: 812, filed_on: "2026-11-05" }] };
  assert.deepEqual(sourceOf(call, at("Q2 FY27", 1, { page: null })), { kind: "call", page: null, filedOn: "2026-11-05", href: null, quote: "row 1" });
  assert.equal(sourceOf({ ...KIMS, sources: [{ ...KIMS.sources[0], id: "javascript:alert(1)" }] }, at("Q2 FY27", 1)).href, null);
  assert.equal(sourceOf({ ...KIMS, sources: [] }, at("Q2 FY27", 1)), null);
});

test("plans stand apart under their driver's name", () => {
  const [beds] = plansView(KIMS);
  assert.equal(beds.label, "Planned bed capacity");
  assert.deepEqual(beds.rows.map((row) => [row.name, row.period, row.text, row.source.page]), [["Chennai", null, "300", 14], ["Company", "FY28", "800", 20]]);
  assert.equal(plansView({ ...KIMS, planned: [{ ...KIMS.planned[0], label: "Planned beds" }] })[0].label, "Planned beds");
  assert.equal(plansView({ ...KIMS, planned: [{ ...KIMS.planned[0], label: "EBITDA margin", unit: "%" }] })[0].label, "Planned EBITDA margin");
  // As the fold writes them (KIMS, 21 Dec 2026): the driver's key, no label or unit.
  const bare = ({ label, unit, ...plan }) => plan;
  const [kept] = plansView({ ...KIMS, planned: KIMS.planned.map(bare) });
  assert.equal(kept.label, "Planned beds");
  assert.deepEqual(kept.rows.map((row) => row.text), ["300", "800"]);
  assert.equal(plansView({ drivers: [], sources: [], planned: [bare({ ...KIMS.planned[1], driver: "bed_capacity" })] })[0].label, "Planned bed capacity");
  const named = { key: "bed_capacity", label: "Bed capacity", unit: "beds", better: "up", parts: [] };
  const [found] = plansView({ drivers: [named], sources: KIMS.sources, planned: [bare({ ...KIMS.planned[1], driver: "bed_capacity", low: 1200, high: 1200 })] });
  assert.deepEqual([found.label, found.rows[0].text], ["Planned bed capacity", "1,200"]);
  assert.deepEqual([hasDrivers(null), hasDrivers({ drivers: [], planned: [] }), hasDrivers({ ...KIMS, drivers: [] }), hasDrivers(KIMS)], [false, false, true, true]);
});

test("a segment table read from D1 arrives parsed, and reads the same", () => {
  assert.deepEqual(segmentsView([filing(null, { segments: ITC })]), segmentsView([filing(ITC)]));
});

test("Drivers and Segments follow Quarterly results, and only where there is something to show", () => {
  const statements = ["quarterly", "profit_loss", "balance_sheet", "cash_flow"];
  const segments = segmentsView([filing(ITC)]);
  assert.deepEqual(financialsViews(statements, KIMS, segments), ["quarterly", "drivers", "segments", "profit_loss", "balance_sheet", "cash_flow"]);
  assert.deepEqual(financialsViews(statements, null, null), statements);
  assert.deepEqual(financialsViews(statements, { drivers: [], planned: [] }, segments), ["quarterly", "segments", "profit_loss", "balance_sheet", "cash_flow"]);
  // A company with annual statements only still gets its Drivers first.
  assert.deepEqual(financialsViews(["profit_loss"], KIMS, null), ["drivers", "profit_loss"]);
});

const PLAN = { driver: "capacity", label: "Capacity", unit: "tonnes/annum", source: 0, page: 1, quote: "q", figure: "f" };
const plan = (scope, period, low, more = {}) => ({ ...PLAN, scope, period, low, high: low, ...more });
const ahead = (...planned) => plansAhead({ drivers: [], sources: KIMS.sources, planned }, Date.UTC(2026, 11, 30)).map((one) => [one.scope, one.period, one.text]);

test("a period ends when its India fiscal quarter does", () => {
  const day = (period) => new Date(periodEnd(period)).toISOString().slice(0, 10);
  assert.deepEqual(["Q1 FY27", "H1 FY27", "9M FY27", "Q4 FY27", "FY27"].map(day), ["2026-06-30", "2026-09-30", "2026-12-31", "2027-03-31", "2027-03-31"]);
  assert.deepEqual([periodEnd(null), periodEnd("CY27")], [null, null]);
});

test("a plan whose period is over, or whose figure lost its scale, is not ahead; a target of nothing is", () => {
  assert.deepEqual(ahead(plan("Coils", null, 0.36), plan("Pipes", "H1 FY27", 14400), plan("Pipes", "Q3 FY27", 14400)), [["Pipes", "Q3 FY27", "14,400 TPA"]]);
  assert.deepEqual(ahead(plan("", "FY27", 0, { driver: "net_debt", unit: "INR" })), [["", "FY27", "₹0"]]);
});

test("a plan said twice is one, the telling with a date kept; another phase, another figure or the whole company is another plan", () => {
  assert.deepEqual(ahead(plan("seamless pipes", null, 14400), plan("stainless steel seamless pipe plant", "FY28", 14400)), [["stainless steel seamless pipe plant", "FY28", "14,400 TPA"]]);
  assert.equal(ahead(plan("Goa", "FY28", 100), plan("Goa Phase 2", "FY28", 100)).length, 2);
  assert.equal(ahead(plan("Goa", "FY28", 100), plan("Goa", "FY29", 100)).length, 2);
  assert.equal(ahead(plan("", "FY28", 100), plan("Goa", "FY28", 100)).length, 2);
  assert.equal(ahead(plan("Goa", "FY28", 100), plan("Goa", "FY28", 200)).length, 2);
});
