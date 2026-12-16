import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { FACTOR_INPUTS, FINANCIAL_MODELS, factorInputs } from "./factor-inputs.mjs";

const FACTORS_PY = readFileSync(new URL("../../screener/factors.py", import.meta.url), "utf8");

/** The column names of one feature tuple in factors.py, in order. */
function pythonColumns(name) {
  const body = FACTORS_PY.match(new RegExp(`^${name} = \\(([\\s\\S]*?)^\\)`, "m"))?.[1];
  assert.ok(body, `${name} not found in screener/factors.py`);
  return [...body.matchAll(/^\s*\("([A-Za-z0-9_]+)",/gm)].map((m) => m[1]);
}

const keys = (block) => FACTOR_INPUTS[block].map((input) => input.key);

test("each block lists exactly the inputs screener/factors.py scores it on", () => {
  assert.deepEqual(keys("quality"), pythonColumns("QUALITY_GENERIC"));
  assert.deepEqual(keys("quality_financial"), pythonColumns("QUALITY_FINANCIAL"));
  assert.deepEqual(keys("growth"), [...pythonColumns("GROWTH_FEATURES"), ...pythonColumns("GROWTH_QUARTER_FEATURES")]);
  assert.deepEqual(keys("value"), pythonColumns("VALUE_FEATURES"));
  assert.deepEqual(keys("momentum"), pythonColumns("MOMENTUM_FEATURES"));
  assert.deepEqual(keys("risk"), pythonColumns("RISK_FEATURES"));
});

test("the financial models are factors.py's", () => {
  const body = FACTORS_PY.match(/^FINANCIAL_MODELS = \{([\s\S]*?)^\}/m)?.[1] ?? "";
  assert.deepEqual([...FINANCIAL_MODELS].sort(), [...body.matchAll(/"([^"]+)"/g)].map((m) => m[1]).sort());
});

test("values come from the record; an absent or blank one is null, not zero", () => {
  const rows = factorInputs("value", { Earnings_Yield: 0.0477, FCF_Yield: "", EBIT_To_EV: "0.075", Book_Yield: null });
  assert.deepEqual(rows.map((row) => row.value), [0.0477, null, 0.075, null, null]);
});

test("a bank's quality is read on the financial template", () => {
  const rows = factorInputs("quality", { Fundamental_Model: "Bank Equity Quality Model", ROE_Statement: 0.14 });
  assert.equal(rows[0].key, "ROE_Statement");
  assert.equal(rows[0].value, 0.14);
  assert.equal(factorInputs("quality", { Fundamental_Model: "Generic" })[0].key, "ROIC");
});

test("an unknown block has no inputs", () => {
  assert.deepEqual(factorInputs("nope", {}), []);
});
