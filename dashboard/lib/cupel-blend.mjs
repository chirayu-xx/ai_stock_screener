/**
 * Cupel's Blend: the owner's own score mix (saved as "GOAT", 22 Nov 2026), a third on the latest
 * earnings call and the rest over the five factor blocks. A score mix only: it filters nothing.
 * The one place its weights live; the Views menu, the pinned toolbar button and the tour all read it.
 */

import { SCORE_FACTORS, mixShares, parseWeights } from "./custom-score.mjs";

export const BLEND_LABEL = "Cupel's Blend";
export const BLEND_QUERY = "sort=custom_score&w=q25.g25.m30.v15.r5.c50";

/** The blend's weights by measure key, read from its link. */
export const BLEND_WEIGHTS = parseWeights(new URLSearchParams(BLEND_QUERY).get("w")) ?? {};

/** Each measure's share of the blend, largest first: [{ key, label, share }]. */
export function blendMix() {
  const labels = new Map(SCORE_FACTORS.map((factor) => [factor.key, factor.label]));
  return mixShares(BLEND_WEIGHTS, SCORE_FACTORS)
    .map((entry) => ({ ...entry, label: labels.get(entry.key) ?? entry.key }))
    .sort((a, b) => b.share - a.share);
}

/** The mix in words: "earnings call 33%, momentum 20%, …". */
export function blendText() {
  return blendMix()
    .map((entry) => `${entry.label.toLowerCase()} ${entry.share}%`)
    .join(", ");
}
