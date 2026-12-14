/**
 * The screener's first-visit tour: a few steps, each anchored to a toolbar control by its
 * `data-tour` attribute. Shown once per browser; Skip and Done both mark it seen, and the
 * toolbar's tour button replays it.
 */

import { BLEND_LABEL } from "./cupel-blend.mjs";

export const TOUR_KEY = "cupel:screener-tour";
const SEEN = "v1";

const STEPS = [
  {
    id: "blend",
    title: BLEND_LABEL,
    body: "Our own mix of the six measures, the latest earnings call weighted most. One tap ranks every stock by it.",
    factorOnly: true,
  },
  { id: "score", title: "Your score", body: "Set how much each measure matters to you. The list sorts by your mix." },
  { id: "filters", title: "Filters", body: "Narrow the list by sector, size, valuation or any measure." },
  { id: "views", title: "Views", body: "Ready-made screens, and any screen you save to come back to." },
];

/** The steps this screener can show: the Blend needs the factor model, as its preset does. */
export function tourSteps({ factorModel }) {
  return STEPS.filter((step) => factorModel || !step.factorOnly);
}

/** Whether the tour opens by itself: never seen in this browser (or seen in an older version). */
export function tourDue(stored) {
  return stored !== SEEN;
}

/** The value stored once the tour is skipped or finished. */
export function tourSeen() {
  return SEEN;
}
