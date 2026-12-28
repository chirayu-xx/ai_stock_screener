/**
 * Every heatmap's fill: Home's watchlist (components/home/watch-chips.tsx), the sector and member maps (components/sectors/treemap.tsx),
 * FPI flows by sector (lib/fpi-flows.mjs) and the landing page's sample.
 *
 * Gains are green and losses red, stronger the larger the move: the strength is the
 * square root of the move's share of the scale, so a modest move still shows, and
 * any move starts at FLOOR so a small one is told from none. Zero is the neutral
 * tile. The hues are --heat-up and --heat-down over --heat-zero (app/globals.css),
 * the hues of the text colours --positive and --negative, deeper so a tile reads as colour,
 * not grey, and holds a label at full strength.
 */

/** The mix, in percent, of the smallest move. */
export const FLOOR = 22;
/**
 * From this mix a tile's label is drawn in --heat-ink-strong (white on the light theme): where dark and
 * white ink read equally well on both hues, 4.4:1, the most the two can give there.
 */
export const STRONG = 88;

/** How much of the hue a move of `value` gets at `scale`, 0 to 100. */
export function heatMix(value, scale) {
  if (!value) return 0;
  return Math.round(FLOOR + Math.sqrt(Math.min(1, Math.abs(value) / scale)) * (100 - FLOOR));
}

/** The tile's fill for a move of `value` (a number) at `scale`. */
export function heatFill(value, scale) {
  const hue = value >= 0 ? "var(--heat-up)" : "var(--heat-down)";
  return `color-mix(in oklab, ${hue} ${heatMix(value, scale)}%, var(--heat-zero))`;
}

/** The ink for a label on that tile. */
export function heatInk(value, scale) {
  return heatMix(value, scale) >= STRONG ? "var(--heat-ink-strong)" : "var(--foreground)";
}
