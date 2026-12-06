import { registerOverlay, type Chart, type Coordinate, type OverlayFigure, type OverlayTemplate, type Point } from "klinecharts";

import {
  FIB_FAN,
  FIB_TIME_ZONES,
  anchoredVwap,
  barIndexAt,
  fibExtensionLevels,
  positionLabels,
  rangeLabel,
} from "@/lib/chart-tools.mjs";

/*
 * The drawing tools klinecharts does not ship (lib/chart-drawings.mjs TOOL_GROUPS names
 * them). Each turns the points a viewer placed into figures; the arithmetic lives in
 * lib/chart-tools.mjs. `totalStep` is one more than the points a tool takes.
 */

type Figures = OverlayFigure[];
const UP = "rgba(0, 150, 136, 0.18)";
const DOWN = "rgba(229, 57, 53, 0.18)";
const SHADE = "rgba(99, 102, 241, 0.12)";
const DASHED = { style: "dashed", dashedValue: [4, 3] };

const line = (coordinates: Coordinate[], styles?: object): OverlayFigure => ({ type: "line", attrs: { coordinates }, styles });
const text = (x: number, y: number, words: string, align: CanvasTextAlign = "left", baseline: CanvasTextBaseline = "bottom"): OverlayFigure => ({
  type: "text",
  ignoreEvent: true,
  attrs: { x, y, text: words, align, baseline },
});
const fill = (coordinates: Coordinate[], color: string): OverlayFigure => ({
  type: "polygon",
  ignoreEvent: true,
  attrs: { coordinates },
  styles: { style: "fill", color },
});
/**
 * A placed point with its bar index. A point restored from storage carries only its
 * time and price, so its index is the first bar at or after that time.
 */
function located(chart: Chart, point: Partial<Point> | undefined): Point | null {
  if (!Number.isFinite(point?.value) || !Number.isFinite(point?.timestamp)) return null;
  if (Number.isFinite(point?.dataIndex)) return point as Point;
  const timestamp = point?.timestamp as number;
  return { timestamp, value: point?.value as number, dataIndex: barIndexAt(chart.getDataList(), timestamp) };
}

/** The labels A, B, C... over each placed point. */
const lettered = (coordinates: Coordinate[], letters: string[]): Figures =>
  coordinates.flatMap((c, i) => (letters[i] ? [text(c.x, c.y - 6, letters[i], "center")] : []));

/** A line from `a` through `b`, carried to the chart's right or left edge. */
function extend(a: Coordinate, b: Coordinate, width: number): Coordinate {
  if (b.x === a.x) return b;
  const edge = b.x > a.x ? width : 0;
  return { x: edge, y: a.y + ((b.y - a.y) * (edge - a.x)) / (b.x - a.x) };
}

const axes = { needDefaultPointFigure: true, needDefaultXAxisFigure: true, needDefaultYAxisFigure: true };

const overlays: OverlayTemplate[] = [
  {
    name: "cupelCrossLine",
    totalStep: 2,
    ...axes,
    createPointFigures: ({ coordinates: [c], bounding }) =>
      c ? [line([{ x: 0, y: c.y }, { x: bounding.width, y: c.y }]), line([{ x: c.x, y: 0 }, { x: c.x, y: bounding.height }])] : [],
  },
  {
    name: "cupelInfoLine",
    totalStep: 3,
    ...axes,
    createPointFigures: ({ chart, coordinates, overlay }) => {
      const [a, b] = overlay.points.map((point) => located(chart, point));
      const figures: Figures = [line(coordinates)];
      if (coordinates[1] && a && b) figures.push(text(coordinates[1].x + 6, coordinates[1].y, rangeLabel(a, b)));
      return figures;
    },
  },
  {
    name: "cupelFibExtension",
    totalStep: 4,
    ...axes,
    createPointFigures: ({ coordinates, overlay, bounding, yAxis }) => {
      const figures: Figures = [line(coordinates, DASHED)];
      const [a, b, c] = overlay.points.map((point) => point.value);
      if (coordinates.length < 3 || !yAxis || a === undefined || b === undefined || c === undefined) return figures;
      for (const { ratio, value } of fibExtensionLevels(a, b, c)) {
        const y = yAxis.convertToPixel(value);
        figures.push(line([{ x: coordinates[2].x, y }, { x: bounding.width, y }]));
        figures.push(text(coordinates[2].x + 4, y - 2, `${ratio} (${value.toFixed(2)})`));
      }
      return figures;
    },
  },
  {
    name: "cupelFibTimeZone",
    totalStep: 3,
    ...axes,
    createPointFigures: ({ coordinates: [a, b], bounding }) => {
      if (!a) return [];
      if (!b || a.x === b.x) return [line([{ x: a.x, y: 0 }, { x: a.x, y: bounding.height }])];
      const step = b.x - a.x;
      return FIB_TIME_ZONES.flatMap((n) => {
        const x = a.x + step * n;
        return x < 0 || x > bounding.width ? [] : [line([{ x, y: 0 }, { x, y: bounding.height }]), text(x + 3, 14, String(n), "left", "top")];
      });
    },
  },
  {
    name: "cupelFibFan",
    totalStep: 3,
    ...axes,
    createPointFigures: ({ coordinates: [a, b], bounding }) => {
      if (!a || !b) return [];
      return FIB_FAN.flatMap((f) => {
        const end = extend(a, { x: b.x, y: a.y + (b.y - a.y) * f }, bounding.width);
        return [line([a, end]), text(end.x + (end.x > a.x ? -4 : 4), end.y, String(f), end.x > a.x ? "right" : "left")];
      });
    },
  },
  {
    name: "cupelXabcd",
    totalStep: 6,
    ...axes,
    createPointFigures: ({ coordinates: c }) => {
      const figures: Figures = [line(c)];
      if (c.length > 2) figures.push(line([c[0], c[2]], DASHED), fill([c[0], c[1], c[2]], SHADE));
      if (c.length > 3) figures.push(line([c[1], c[3]], DASHED));
      if (c.length > 4) figures.push(line([c[2], c[4]], DASHED), fill([c[2], c[3], c[4]], SHADE));
      return [...figures, ...lettered(c, ["X", "A", "B", "C", "D"])];
    },
  },
  {
    name: "cupelAbcd",
    totalStep: 5,
    ...axes,
    createPointFigures: ({ coordinates: c }) => {
      const figures: Figures = [line(c)];
      if (c.length > 2) figures.push(line([c[0], c[2]], DASHED));
      if (c.length > 3) figures.push(line([c[1], c[3]], DASHED));
      return [...figures, ...lettered(c, ["A", "B", "C", "D"])];
    },
  },
  {
    name: "cupelHeadShoulders",
    totalStep: 8,
    ...axes,
    createPointFigures: ({ coordinates: c, bounding }) => {
      const figures: Figures = [line(c)];
      // The neckline joins the two troughs either side of the head, carried both ways.
      if (c.length > 4) figures.push(line([extend(c[4], c[2], bounding.width), extend(c[2], c[4], bounding.width)], DASHED));
      if (c.length > 4) figures.push(fill([c[2], c[3], c[4]], SHADE));
      return [...figures, ...lettered(c, ["", "Left shoulder", "", "Head", "", "Right shoulder", ""])];
    },
  },
  {
    name: "cupelTrianglePattern",
    totalStep: 5,
    ...axes,
    createPointFigures: ({ coordinates: c }) => {
      const figures: Figures = [line(c)];
      if (c.length > 2) figures.push(line([c[0], c[2]], DASHED));
      if (c.length > 3) figures.push(line([c[1], c[3]], DASHED), fill([c[0], c[1], c[3], c[2]], SHADE));
      return [...figures, ...lettered(c, ["A", "B", "C", "D"])];
    },
  },
  ...(["cupelLongPosition", "cupelShortPosition"] as const).map(
    (name): OverlayTemplate => ({
      // Entry, then target, then stop: the target above the entry for a long, below for a short.
      name,
      totalStep: 4,
      needDefaultPointFigure: true,
      needDefaultYAxisFigure: true,
      createPointFigures: ({ coordinates: c, overlay }) => {
        const [entry, target, stop] = overlay.points.map((point) => point.value);
        if (c.length < 2) return [];
        const left = c[0].x;
        const right = Math.max(left + 90, ...c.map((p) => p.x));
        const box = (y1: number, y2: number, color: string) => fill([{ x: left, y: y1 }, { x: right, y: y1 }, { x: right, y: y2 }, { x: left, y: y2 }], color);
        const figures: Figures = [box(c[0].y, c[1].y, UP), line([{ x: left, y: c[0].y }, { x: right, y: c[0].y }])];
        if (c[2]) figures.push(box(c[0].y, c[2].y, DOWN));
        if (entry !== undefined && target !== undefined) {
          const labels = positionLabels(entry, target, stop ?? entry);
          figures.push(text(left + 4, c[1].y + (c[1].y < c[0].y ? 14 : -4), labels.target));
          if (c[2]) figures.push(text(left + 4, c[2].y + (c[2].y < c[0].y ? 14 : -4), labels.stop));
        }
        return figures;
      },
    }),
  ),
  {
    // From the anchor's bar to the last bar on screen.
    name: "cupelVwap",
    totalStep: 2,
    needDefaultPointFigure: true,
    needDefaultXAxisFigure: true,
    createPointFigures: ({ chart, overlay, xAxis, yAxis }) => {
      const from = located(chart, overlay.points[0])?.dataIndex;
      if (!xAxis || !yAxis || from === undefined) return [];
      const values = anchoredVwap(chart.getDataList().slice(0, chart.getVisibleRange().to), from);
      const coordinates: Coordinate[] = [];
      values.forEach((value, index) => {
        if (value !== null) coordinates.push({ x: xAxis.convertToPixel(index), y: yAxis.convertToPixel(value) });
      });
      const last = coordinates.at(-1);
      return last ? [line(coordinates), text(last.x + 4, last.y, "VWAP", "left", "middle")] : [];
    },
  },
  ...(
    [
      ["cupelPriceRange", { price: true, time: false }],
      ["cupelDateRange", { price: false, time: true }],
      ["cupelDatePriceRange", { price: true, time: true }],
    ] as const
  ).map(
    ([name, show]): OverlayTemplate => ({
      name,
      totalStep: 3,
      ...axes,
      createPointFigures: ({ chart, coordinates: [a, b], overlay }) => {
        if (!a || !b) return [];
        const [from, to] = overlay.points.map((point) => located(chart, point));
        const figures: Figures = [fill([a, { x: b.x, y: a.y }, b, { x: a.x, y: b.y }], b.y <= a.y ? UP : DOWN)];
        const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
        if (show.price) figures.push(line([{ x: mid.x, y: a.y }, { x: mid.x, y: b.y }]));
        if (show.time) figures.push(line([{ x: a.x, y: mid.y }, { x: b.x, y: mid.y }]));
        if (from && to) figures.push(text(mid.x, Math.min(a.y, b.y) - 6, rangeLabel(from, to, show), "center"));
        return figures;
      },
    }),
  ),
  {
    name: "cupelArrow",
    totalStep: 3,
    ...axes,
    createPointFigures: ({ coordinates: [a, b] }) => {
      if (!a || !b) return [];
      const angle = Math.atan2(b.y - a.y, b.x - a.x);
      const wing = (turn: number) => ({ x: b.x - 12 * Math.cos(angle + turn), y: b.y - 12 * Math.sin(angle + turn) });
      return [line([a, b]), line([wing(0.45), b, wing(-0.45)])];
    },
  },
  ...(["cupelArrowUp", "cupelArrowDown"] as const).map(
    (name): OverlayTemplate => ({
      // A mark under the bar pointing up, or over it pointing down.
      name,
      totalStep: 2,
      needDefaultPointFigure: true,
      createPointFigures: ({ coordinates: [c] }) => {
        if (!c) return [];
        const s = name === "cupelArrowUp" ? 1 : -1;
        const y = c.y + 4 * s;
        const at = (dx: number, dy: number) => ({ x: c.x + dx, y: y + dy * s });
        const shape = [at(0, 0), at(8, 10), at(3, 10), at(3, 22), at(-3, 22), at(-3, 10), at(-8, 10)];
        return [{ type: "polygon", attrs: { coordinates: shape }, styles: { style: "fill", color: s > 0 ? "#00897b" : "#e53935" } }];
      },
    }),
  ),
  {
    name: "cupelRect",
    totalStep: 3,
    ...axes,
    createPointFigures: ({ coordinates: [a, b] }) =>
      a && b ? [{ type: "polygon", attrs: { coordinates: [a, { x: b.x, y: a.y }, b, { x: a.x, y: b.y }] }, styles: { style: "stroke_fill", color: SHADE } }] : [],
  },
  {
    name: "cupelCircle",
    totalStep: 3,
    ...axes,
    createPointFigures: ({ coordinates: [a, b] }) =>
      a && b ? [{ type: "circle", attrs: { x: a.x, y: a.y, r: Math.hypot(b.x - a.x, b.y - a.y) }, styles: { style: "stroke_fill", color: SHADE } }] : [],
  },
  {
    name: "cupelTriangle",
    totalStep: 4,
    ...axes,
    createPointFigures: ({ coordinates: c }) => [{ type: "polygon", attrs: { coordinates: c }, styles: { style: "stroke_fill", color: SHADE } }],
  },
  {
    // The words are the overlay's extendData, asked for once it is placed.
    name: "cupelText",
    totalStep: 2,
    needDefaultPointFigure: true,
    createPointFigures: ({ coordinates: [c], overlay }) =>
      c
        ? [{ type: "text", attrs: { x: c.x, y: c.y, text: typeof overlay.extendData === "string" && overlay.extendData ? overlay.extendData : "Text", align: "left", baseline: "middle" } }]
        : [],
  },
];

let registered = false;

/** Registers our overlays once per page. */
export function registerChartOverlays() {
  if (registered) return;
  registered = true;
  for (const overlay of overlays) registerOverlay(overlay);
}
