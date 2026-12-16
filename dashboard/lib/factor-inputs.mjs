/**
 * What each factor block is scored on: screener/factors.py's feature tuples, in its order,
 * with a short label and how the record stores the value. factor-inputs.test.mjs reads
 * factors.py and fails when the two drift apart.
 *
 * kind: `ratio` a fraction shown as a percent, `signed` the same with a sign and colour,
 * `pct` already in percent, `pct_signed` the same signed, `times` a multiple, `number` plain.
 */

// screener/factors.py FINANCIAL_MODELS: these are scored on QUALITY_FINANCIAL.
export const FINANCIAL_MODELS = new Set([
  "Bank Equity Quality Model",
  "NBFC Equity Quality Model",
  "Capital Markets Earnings Quality Model",
  "Insurance Equity Quality Model",
  "Financial Services Data-Limited Model",
]);

const PROFIT_SWINGS = { key: "Earnings_Stability", label: "Profit swings", kind: "ratio" };

export const FACTOR_INPUTS = {
  quality: [
    { key: "ROIC", label: "ROIC", kind: "ratio" },
    { key: "Gross_Profit_To_Assets", label: "Gross profit / assets", kind: "ratio" },
    { key: "OCF_To_Assets", label: "Operating cash / assets", kind: "ratio" },
    { key: "FCF_To_Assets", label: "Free cash / assets", kind: "ratio" },
    { key: "Accruals_To_Assets", label: "Accruals / assets", kind: "ratio" },
    { key: "Interest_Coverage", label: "Interest cover", kind: "times" },
    { key: "Net_Debt_To_EBITDA", label: "Net debt / EBITDA", kind: "times" },
    { key: "Operating_Margin_Stability", label: "Margin swings", kind: "ratio" },
    PROFIT_SWINGS,
    { key: "Asset_Growth_1Y", label: "Asset growth", kind: "ratio" },
    { key: "Share_Dilution_3Y", label: "Dilution, 3Y", kind: "ratio" },
  ],
  quality_financial: [
    { key: "ROE_Statement", label: "ROE", kind: "ratio" },
    { key: "ROA_Statement", label: "ROA", kind: "ratio" },
    { key: "Equity_To_Assets", label: "Equity / assets", kind: "ratio" },
    PROFIT_SWINGS,
    { key: "Profit_Margin", label: "Net margin", kind: "ratio" },
  ],
  growth: [
    { key: "Revenue_CAGR_3Y", label: "Revenue, 3Y a year", kind: "signed" },
    { key: "EPS_CAGR_3Y", label: "EPS, 3Y a year", kind: "signed" },
    { key: "Revenue_Acceleration", label: "Revenue speed-up", kind: "signed" },
    { key: "EPS_Acceleration", label: "EPS speed-up", kind: "signed" },
    { key: "Margin_Direction", label: "Margin change", kind: "signed" },
    { key: "Cash_Conversion", label: "Cash / profit", kind: "times" },
    { key: "Earnings_Growth", label: "Profit, latest quarter", kind: "signed" },
    { key: "Revenue_Growth", label: "Revenue, latest quarter", kind: "signed" },
  ],
  value: [
    { key: "Earnings_Yield", label: "Earnings yield", kind: "ratio" },
    { key: "FCF_Yield", label: "FCF yield", kind: "ratio" },
    { key: "EBIT_To_EV", label: "EBIT / EV", kind: "ratio" },
    { key: "Book_Yield", label: "Book yield", kind: "ratio" },
    { key: "DCF_Valuation_Score", label: "Fair-value score", kind: "number" },
  ],
  momentum: [
    { key: "RiskAdj_Momentum_12_1", label: "12M trend, risk-adj.", kind: "number" },
    { key: "RiskAdj_Momentum_6_1", label: "6M trend, risk-adj.", kind: "number" },
    { key: "RS_Sector_6M_Pct", label: "vs sector, 6M", kind: "pct_signed" },
    { key: "RS_Market_6M_Pct", label: "vs market, 6M", kind: "pct_signed" },
    { key: "Trend_Quality_R2", label: "Trend smoothness", kind: "number" },
  ],
  risk: [
    { key: "Volatility_Ann_Pct", label: "Volatility", kind: "pct" },
    { key: "Max_Drawdown_1Y_Pct", label: "Worst fall, 1Y", kind: "pct" },
    { key: "Trading_Frequency_60D", label: "Days traded", kind: "ratio" },
    { key: "Downside_Deviation_Pct", label: "Downside swings", kind: "pct" },
    { key: "Gap_Risk_Pct", label: "Gap risk", kind: "pct" },
    { key: "Return_Concentration_1Y", label: "Return from top days", kind: "ratio" },
  ],
};

function num(value) {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

/**
 * One block's inputs with this stock's values from its run record (the snapshot payload):
 * [{ key, label, kind, value }], value null where the record has none. A financial company's
 * quality inputs are the financial template, as the model scores it.
 * @param {string} block quality | growth | value | momentum | risk
 * @param {Record<string, unknown> | null | undefined} payload
 */
export function factorInputs(block, payload) {
  const record = payload ?? {};
  const financial = block === "quality" && FINANCIAL_MODELS.has(String(record.Fundamental_Model ?? ""));
  const inputs = FACTOR_INPUTS[financial ? "quality_financial" : block] ?? [];
  return inputs.map((input) => ({ ...input, value: num(record[input.key]) }));
}
