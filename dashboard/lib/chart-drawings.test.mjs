import assert from "node:assert/strict";
import { test } from "node:test";

import { DRAWING_TOOLS, MAX_DRAWINGS, drawingsKey, keptDrawings, readDrawings } from "./chart-drawings.mjs";

test("drawingsKey keeps a symbol's drawings to its market", () => {
  assert.equal(drawingsKey("NSE", "TCS"), "cupel:drawings:NSE:TCS");
  assert.notEqual(drawingsKey("NSE", "TCS"), drawingsKey("US", "TCS"));
});

test("keptDrawings keeps a known tool's whole points and drops the chart's extra fields", () => {
  const overlays = [
    { id: "o1", name: "segment", points: [{ timestamp: 1, value: 10, dataIndex: 4 }, { timestamp: 2, value: 12 }], styles: {} },
    { id: "o2", name: "horizontalStraightLine", points: [{ timestamp: 3, value: null }, { value: 9 }] },
    { id: "o3", name: "someoneElsesOverlay", points: [{ timestamp: 1, value: 1 }] },
    { id: "o4", name: "priceLine", points: [{ timestamp: 5, value: 11 }] },
  ];
  assert.deepEqual(keptDrawings(overlays), [
    { name: "segment", points: [{ timestamp: 1, value: 10 }, { timestamp: 2, value: 12 }] },
    { name: "priceLine", points: [{ timestamp: 5, value: 11 }] },
  ]);
});

test("keptDrawings keeps the newest drawings up to the cap", () => {
  const many = Array.from({ length: MAX_DRAWINGS + 5 }, (_, i) => ({ name: "priceLine", points: [{ timestamp: i, value: i }] }));
  const kept = keptDrawings(many);
  assert.equal(kept.length, MAX_DRAWINGS);
  assert.equal(kept[0].points[0].timestamp, 5);
});

test("readDrawings reads what was stored and nothing from text that is not ours", () => {
  const stored = JSON.stringify([{ name: "fibonacciLine", points: [{ timestamp: 1, value: 2 }, { timestamp: 3, value: 4 }] }]);
  assert.deepEqual(readDrawings(stored), [{ name: "fibonacciLine", points: [{ timestamp: 1, value: 2 }, { timestamp: 3, value: 4 }] }]);
  assert.deepEqual(readDrawings(null), []);
  assert.deepEqual(readDrawings("{not json"), []);
  assert.deepEqual(readDrawings('{"name":"segment"}'), []);
});

test("keptDrawings keeps a text tool's words, cut to length, and nothing else it carries", () => {
  const kept = keptDrawings([
    { name: "cupelText", points: [{ timestamp: 1, value: 2 }], extendData: "Breakout" },
    { name: "segment", points: [{ timestamp: 1, value: 2 }], extendData: { colour: "red" } },
    { name: "simpleAnnotation", points: [{ timestamp: 1, value: 2 }], extendData: "x".repeat(600) },
  ]);
  assert.deepEqual(kept[0], { name: "cupelText", points: [{ timestamp: 1, value: 2 }], extendData: "Breakout" });
  assert.deepEqual(kept[1], { name: "segment", points: [{ timestamp: 1, value: 2 }] });
  assert.equal(kept[2].extendData.length, 500);
});

test("every drawing tool is registered: the library's by klinecharts, ours by chart-overlays.ts", async () => {
  // Checked against the sources so a renamed overlay fails here, not in a viewer's chart.
  const fs = await import("node:fs");
  const read = (path) => fs.readFileSync(new URL(path, import.meta.url), "utf8");
  const registered = /var extensions = \[([^\]]+)\]/.exec(read("../node_modules/klinecharts/dist/index.esm.js"))?.[1].split(",").map((name) => name.trim());
  const ours = read("../components/stock/chart-overlays.ts");
  const names = DRAWING_TOOLS.map((tool) => tool.name);
  assert.equal(new Set(names).size, names.length);
  for (const name of names) {
    if (name.startsWith("cupel")) assert.ok(ours.includes(`"${name}"`), name);
    else assert.ok(registered?.includes(name), name);
  }
});

test("keptDrawings leaves out the overlay being removed (onRemoved fires before the chart drops it)", () => {
  const line = (id) => ({ id, name: DRAWING_TOOLS[0].name, points: [{ timestamp: 1, value: 2 }] });
  assert.equal(keptDrawings([line("a"), line("b")], "a").length, 1);
  // Remove all: the last overlay's own save must leave nothing.
  assert.deepEqual(keptDrawings([line("c")], "c"), []);
});
