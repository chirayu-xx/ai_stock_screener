// The screener's pick-any filters, as data: one URL key each, on columns every viewer reads; the
// server matches any picked value. The panel, the active-filter chips and the query all read this
// list through `choicesFor`, so each market shows the values its own rows carry.

/**
 * @typedef {{ key: string, label: string, market?: string,
 *   options: readonly { value: string, label: string }[] }} Choice
 */

/** @type {readonly Choice[]} */
export const CHOICES = [
  {
    key: "board",
    label: "Board",
    options: [
      { value: "main", label: "Mainboard" },
      { value: "sme", label: "SME" },
    ],
  },
  {
    // NSE's own liquidity groups (impact cost, screener/liquidity.py).
    key: "liq",
    label: "Liquidity grade",
    market: "NSE",
    options: [
      { value: "Group I - liquid", label: "Liquid" },
      { value: "Group II - less liquid", label: "Less liquid" },
      { value: "Group III - illiquid", label: "Illiquid" },
      { value: "Proxy only", label: "Not graded" },
    ],
  },
  {
    // No exchange groups in the US: graded by 20-day median turnover (MarketProfile.turnover_grade_floors).
    key: "liq",
    label: "Liquidity grade",
    market: "US",
    options: [
      { value: "Turnover - liquid", label: "Liquid" },
      { value: "Turnover - less liquid", label: "Less liquid" },
      { value: "Turnover - illiquid", label: "Illiquid" },
    ],
  },
  {
    key: "dcf",
    label: "Reverse DCF",
    options: [
      { value: "Favorable", label: "Favourable" },
      { value: "Neutral", label: "Neutral" },
      { value: "Adverse", label: "Adverse" },
    ],
  },
  {
    key: "guide",
    label: "Concall guidance",
    options: [
      { value: "raised", label: "Raised" },
      { value: "maintained", label: "Maintained" },
      { value: "lowered", label: "Lowered" },
    ],
  },
];

/**
 * The choices a market offers.
 * @param {string} market "NSE" or "US"
 */
export const choicesFor = (market) => CHOICES.filter((choice) => !choice.market || choice.market === market);
