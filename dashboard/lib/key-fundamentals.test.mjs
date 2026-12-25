import { test } from "node:test";
import assert from "node:assert/strict";
import { cfoToEbitda, profitCagr, growth, keyFundamentals, metricHealth, peg, roce, wedgePath, yearGrowth } from "./key-fundamentals.mjs";

const periods = ["2023-03-31", "2024-03-31", "2025-03-31"];
const annual = {
  income: { periods, rows: { pbt: [80, 90, 100], interest: [10, 10, 20], depreciation: [5, 5, 30], eps: [8, 10, 12] } },
  balance: { periods, rows: { shareholders_equity: [400, 500, 600], borrowings: [100, 100, 200] } },
  cashflow: { periods, rows: { cfo: [70, 80, 96] } },
};
const close = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} != ${b}`);

test("growth is undefined on a base that is not positive", () => {
  close(growth(12, 10), 0.2);
  assert.equal(growth(12, 0), null);
  assert.equal(growth(12, -5), null);
  assert.equal(growth(null, 10), null);
});

test("CFO / EBITDA reads the latest cash flow year against that year's EBITDA", () => {
  close(cfoToEbitda(annual), 96 / 150);
  // No depreciation line: the reported EBITDA stands in.
  const reported = { ...annual, income: { periods, rows: { pbt: [1, 1, 1], interest: [1, 1, 1], operating_profit: [100, 110, 120] } } };
  close(cfoToEbitda(reported), 96 / 120);
});

test("health bands: green where healthy, red where not, neutral between", () => {
  assert.equal(metricHealth("peg", 1.2), "positive");
  assert.equal(metricHealth("peg", 1.8), null);
  assert.equal(metricHealth("peg", 2.4), "negative");
  assert.equal(metricHealth("roce", 0.25), "positive");
  assert.equal(metricHealth("roce", 0.15), null);
  assert.equal(metricHealth("roce", 0.08), "negative");
  assert.equal(metricHealth("cfo_ebitda", 0.8), "positive");
  assert.equal(metricHealth("cfo_ebitda", 0.6), null);
  assert.equal(metricHealth("cfo_ebitda", 0.42), "negative");
  assert.equal(metricHealth("ev_ebitda", 8.9), "positive");
  assert.equal(metricHealth("ev_ebitda", 27), "negative");
  assert.equal(metricHealth("ev_ebitda", -3), null);
  assert.equal(metricHealth("eps_growth", -0.1), "negative");
  // Missing is never coloured, and a figure with no band is neutral.
  assert.equal(metricHealth("peg", null), null);
  assert.equal(metricHealth("stage", 3), null);
});

test("ROCE averages opening and closing capital employed", () => {
  close(roce(annual), 120 / ((600 + 200 + 500 + 100) / 2));
});

test("ROCE uses the closing capital alone when there is no opening year", () => {
  const one = {
    income: { periods: ["2025-03-31"], rows: { pbt: [100], interest: [20] } },
    balance: { periods: ["2025-03-31"], rows: { shareholders_equity: [600], borrowings: [200] } },
  };
  close(roce(one), 120 / 800);
});

test("unreported borrowings leave ROCE missing, never zero debt", () => {
  const debtFree = { ...annual, balance: { periods, rows: { shareholders_equity: [400, 500, 600] } } };
  assert.equal(roce(debtFree), null);
});

test("a lender gets no EBIT-based figure", () => {
  const bank = { ...annual, income: { periods, rows: { ...annual.income.rows, net_interest_income: [5, 6, 7] } } };
  assert.equal(roce(bank), null);
  assert.equal(cfoToEbitda(bank), null);
  const metrics = keyFundamentals({ annual: bank, evEbitda: 9 });
  assert.equal(metrics.find((m) => m.key === "ev_ebitda").value, null);
});

test("year growth and EPS CAGR read the newest periods", () => {
  close(yearGrowth(annual.income, "eps"), 0.2);
  close(yearGrowth(annual.cashflow, "cfo"), 0.2);
  close(profitCagr(annual.income), Math.sqrt(12 / 8) - 1);
});

test("EPS growth from a loss is missing", () => {
  const loss = { periods, rows: { eps: [-2, -1, 3] } };
  assert.equal(yearGrowth(loss, "eps"), null);
  assert.equal(profitCagr(loss), null);
});

test("PEG is P/E over growth in percent, and only when both are positive", () => {
  close(peg(20, 0.2), 1);
  assert.equal(peg(20, -0.1), null);
  assert.equal(peg(-5, 0.2), null);
  assert.equal(peg(null, 0.2), null);
});

const figure = (args, key) => {
  const { label, value } = keyFundamentals(args).find((m) => m.key === key);
  return [label, typeof value === "number" ? Number(value.toFixed(3)) : value];
};

test("where no EPS is reported, growth and PEG are read from net profit and say so", () => {
  // Alembic Pharma, as most NSE companies: no EPS line at all.
  const filed = { income: { periods, rows: { net_profit: [400, 500, 600] } } };
  assert.deepEqual(figure({ annual: filed, peRatio: 20 }, "eps_growth"), ["Profit growth, FY25", 0.2]);
  assert.deepEqual(figure({ annual: filed, peRatio: 20 }, "peg"), ["PEG", Number((20 / ((Math.sqrt(1.5) - 1) * 100)).toFixed(3))]);
  assert.deepEqual(figure({ annual, peRatio: 20 }, "eps_growth"), ["EPS growth, FY25", 0.2]);
});

test("a loss or a falling profit is said, not dashed", () => {
  const made = (...net_profit) => ({ income: { periods, rows: { net_profit } } });
  assert.deepEqual(figure({ annual: made(5, 4, -1), peRatio: -9 }, "peg"), ["PEG", "Loss"]);
  assert.deepEqual(figure({ annual: made(-3, -2, -1), peRatio: -9 }, "eps_growth"), ["Profit growth, FY25", "Loss"]);
  assert.deepEqual(figure({ annual: made(-3, -2, 1), peRatio: 40 }, "eps_growth"), ["Profit growth, FY25", "Back in profit"]);
  assert.deepEqual(figure({ annual: made(9, 8, 7), peRatio: 12 }, "peg"), ["PEG", "Profit falling"]);
  assert.deepEqual(figure({ annual: made(-3, 2, 7), peRatio: 12 }, "peg"), ["PEG", "Past loss"]);
  assert.deepEqual(figure({ annual: made(null, null, 7), peRatio: 12 }, "peg"), ["PEG", null]);
});

test("the next years' figures are named as such, and stand in only where there are any", () => {
  const args = { annual, peRatio: 20 };
  assert.deepEqual(figure({ ...args, future: { peg: 0.83, profit_growth: 33.7 } }, "peg"), ["Future PEG", 0.83]);
  assert.deepEqual(figure({ ...args, future: { peg: 0.83, profit_growth: 33.7 } }, "eps_growth"), ["Future profit growth", 0.337]);
  // 99 marks profit that is not growing; a viewer's row has neither figure.
  assert.equal(figure({ ...args, future: { peg: 99 } }, "peg")[0], "PEG");
  assert.equal(figure({ ...args, future: { marks: {} } }, "peg")[0], "PEG");
});

test("a year not reported ends the span", () => {
  assert.equal(profitCagr({ periods, rows: { net_profit: [100, null, 300] } }), null);
});

test("the eight key fundamentals, in the strip's order", () => {
  const metrics = keyFundamentals({ annual, peRatio: 20, evEbitda: 9.5, rsRating: 37, stage: "Stage 1" });
  assert.deepEqual(metrics.map((m) => m.key), ["roce", "cfo_ebitda", "ev_ebitda", "peg", "rs", "stage", "eps_growth", "cfo_growth"]);
  assert.equal(metrics.find((m) => m.key === "stage").value, "Stage 1");
  assert.equal(metrics.find((m) => m.key === "rs").value, 37);
});

test("no statements leaves every statement figure missing", () => {
  const metrics = keyFundamentals({ annual: undefined, peRatio: 20 });
  for (const key of ["roce", "cfo_ebitda", "eps_growth", "cfo_growth", "peg"]) {
    assert.equal(metrics.find((m) => m.key === key).value, null, key);
  }
});

test("a slice's path starts at the inner radius and closes", () => {
  const path = wedgePath(0, 5, 0.5, 100, 20);
  assert.match(path, /^M /);
  assert.match(path, / Z$/);
  assert.ok(path.includes("A 60 60"), path);
});
