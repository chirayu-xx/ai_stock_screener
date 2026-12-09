/*
 * The candle chart's drawing tools (components/stock/candle-chart.tsx) and the drawings a
 * viewer leaves on a stock, kept in this browser's localStorage per market and symbol.
 * A point is a time and a price, so a line drawn on the daily chart lands on the same
 * bars at 5m or W.
 */

/**
 * The drawing tools in the rail's groups, in aayq's order. `name` is the overlay: the
 * library's own, or ours (`cupel*`, components/stock/chart-overlays.ts). `text` tools
 * ask for their words once placed.
 */
export const TOOL_GROUPS = [
  {
    id: "lines",
    label: "Lines and channels",
    tools: [
      { name: "segment", label: "Trend line" },
      { name: "rayLine", label: "Ray" },
      { name: "cupelInfoLine", label: "Info line" },
      { name: "straightLine", label: "Extended line" },
      { name: "horizontalStraightLine", label: "Horizontal line" },
      { name: "horizontalRayLine", label: "Horizontal ray" },
      { name: "verticalStraightLine", label: "Vertical line" },
      { name: "cupelCrossLine", label: "Cross line" },
      { name: "parallelStraightLine", label: "Parallel channel" },
      { name: "priceChannelLine", label: "Price channel" },
    ],
  },
  {
    id: "fibonacci",
    label: "Fibonacci",
    tools: [
      { name: "fibonacciLine", label: "Fib retracement" },
      { name: "cupelFibExtension", label: "Trend-based fib extension" },
      { name: "cupelFibTimeZone", label: "Fib time zone" },
      { name: "cupelFibFan", label: "Fib speed resistance fan" },
    ],
  },
  {
    id: "patterns",
    label: "Patterns",
    tools: [
      { name: "cupelXabcd", label: "XABCD pattern" },
      { name: "cupelHeadShoulders", label: "Head and shoulders" },
      { name: "cupelAbcd", label: "ABCD pattern" },
      { name: "cupelTrianglePattern", label: "Triangle pattern" },
    ],
  },
  {
    id: "forecasting",
    label: "Forecasting and measurers",
    tools: [
      { name: "cupelLongPosition", label: "Long position" },
      { name: "cupelShortPosition", label: "Short position" },
      { name: "cupelVwap", label: "Anchored VWAP" },
      { name: "cupelPriceRange", label: "Price range" },
      { name: "cupelDateRange", label: "Date range" },
      { name: "cupelDatePriceRange", label: "Date and price range" },
    ],
  },
  {
    id: "shapes",
    label: "Brushes, arrows and shapes",
    tools: [
      { name: "brush", label: "Brush" },
      { name: "cupelArrow", label: "Arrow" },
      { name: "cupelArrowUp", label: "Arrow mark up" },
      { name: "cupelArrowDown", label: "Arrow mark down" },
      { name: "cupelRect", label: "Rectangle" },
      { name: "cupelCircle", label: "Circle" },
      { name: "cupelTriangle", label: "Triangle" },
    ],
  },
  {
    id: "text",
    label: "Text and notes",
    tools: [
      { name: "cupelText", label: "Text", text: true },
      { name: "simpleAnnotation", label: "Note", text: true },
      { name: "priceLine", label: "Price label" },
    ],
  },
];

/** Every tool, flat. */
export const DRAWING_TOOLS = TOOL_GROUPS.flatMap((group) => group.tools);

const TOOL_NAMES = new Set(DRAWING_TOOLS.map((tool) => tool.name));

// localStorage holds a few megabytes per site; a brush stroke is a few hundred points.
export const MAX_DRAWINGS = 100;
const MAX_TEXT = 500;

/**
 * @param {string} market
 * @param {string} symbol
 */
export function drawingsKey(market, symbol) {
  return `cupel:drawings:${market}:${symbol}`;
}

const finite = (value) => typeof value === "number" && Number.isFinite(value);

/**
 * The drawings worth keeping, as `{ name, points: [{ timestamp, value }], extendData? }`:
 * a known tool with at least one whole point and a text tool's words, the newest
 * `MAX_DRAWINGS`. `removed` is left out: the chart calls `onRemoved` before it takes the
 * overlay out of its list, so a save from there would write the deleted drawing back.
 *
 * @param {unknown} overlays the chart's overlays, or what was stored
 * @param {string | null} [removed] the id of the overlay being removed
 * @returns {{ name: string, points: { timestamp: number, value: number }[], extendData?: string }[]}
 */
export function keptDrawings(overlays, removed = null) {
  if (!Array.isArray(overlays)) return [];
  const kept = [];
  for (const overlay of overlays) {
    if (!overlay || overlay.id === removed || !TOOL_NAMES.has(overlay.name) || !Array.isArray(overlay.points)) continue;
    const points = overlay.points
      .filter((point) => finite(point?.timestamp) && finite(point?.value))
      .map(({ timestamp, value }) => ({ timestamp, value }));
    if (!points.length) continue;
    // A text tool's words; nothing else a drawing carries is kept.
    const text = typeof overlay.extendData === "string" ? overlay.extendData.slice(0, MAX_TEXT) : null;
    kept.push(text ? { name: overlay.name, points, extendData: text } : { name: overlay.name, points });
  }
  return kept.slice(-MAX_DRAWINGS);
}

/**
 * The drawings stored under a key, or none when the text is absent or not ours.
 *
 * @param {string | null} text
 */
export function readDrawings(text) {
  if (!text) return [];
  try {
    return keptDrawings(JSON.parse(text));
  } catch {
    return [];
  }
}
