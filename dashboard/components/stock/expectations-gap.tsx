/**
 * What the market prices, next to what the model scored.
 *
 * Every input the factor model reads is backward-looking: a closed fiscal year,
 * a three-year CAGR, a filed balance sheet. The price is a claim about what
 * gets filed next. When the two disagree the score cannot say so, because the
 * disagreement lives entirely on the side it cannot see.
 *
 * This panel is the counter-argument the score cannot carry. On 2026-08-24
 * LUPIN read 99.45 at rank 14 while its forward PE (21.40) sat *above* its
 * trailing PE (18.13) -- consensus pricing a 15.3% earnings decline against the
 * trailing EPS the score was computed on.
 *
 * None of it is scored. `Forward_PE` is analyst consensus, present for 45% of
 * the universe and skewed 19x by market cap, so feeding it to the model would
 * re-sort the screen by analyst attention. Shown here it costs nothing and
 * says the one thing the ranking cannot.
 *
 * The panel renders only when at least one of the three signals exists. An
 * empty panel on a row with no forward coverage would read as reassurance, and
 * "no analyst covers this" is not the same as "no expected decline".
 */
export type ExpectationsData = {
  status: string;
  warning: string;
  forwardEps: number | null;
  changePct: number | null;
  trailingEps: number | null;
  impliedGrowthPct: number | null;
  assumedGrowthPct: number | null;
  growthGapPct: number | null;
  guidanceTransition: string;
  guidanceDowngraded: boolean;
};
