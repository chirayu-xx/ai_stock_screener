import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";

/*
 * A table is drawn by a shared component: ScreenerTable for stocks, DataTable for anything
 * else. These still write their own <table>, from before that rule (owner, 23 Dec 2026); move
 * one when you next change it. The list may only shrink.
 */
const OWN_TABLE = new Set([
  "app/(app)/[market]/(tools)/ipos/[symbol]/page.tsx",
  "app/(app)/[market]/(tools)/ipos/page.tsx",
  "app/(app)/[market]/(tools)/results/analysis/page.tsx",
  "app/(app)/[market]/health/page.tsx",
  "app/page.tsx",
  "components/indices/index-ranking.tsx",
  "components/landing/hero-grid.tsx",
  "components/landing/market-glance.tsx",
  "components/market/fii-dii-flows.tsx",
  "components/market/fpi-sector-flows.tsx",
  "components/market/market-flows.tsx",
  "components/results/result-card.tsx",
  "components/returns/portfolio.tsx",
  "components/screener/not-rated-rows.tsx",
  "components/stock/financials.tsx",
  "components/stock/half-year-results.tsx",
  "components/stock/rank-history-chart.tsx",
  "components/stock/sector-peers-panel.tsx",
  "components/stock/shareholding.tsx",
  "components/stock/stock-view.tsx",
]);
const SHARED = new Set(["components/screener/screener-table.tsx", "components/ui/table.tsx"]);

test("a new table uses DataTable or ScreenerTable, never its own <table>", () => {
  const root = new URL("../", import.meta.url);
  const own = ["app", "components"].flatMap((folder) =>
    readdirSync(new URL(folder, root), { recursive: true })
      .map((name) => `${folder}/${name}`)
      .filter((path) => path.endsWith(".tsx") && !SHARED.has(path) && /<table[\s>]/.test(readFileSync(new URL(path, root), "utf8"))),
  );
  assert.deepEqual(own.filter((path) => !OWN_TABLE.has(path)), [], "draw it with components/data-table.tsx or screener-table.tsx");
  assert.deepEqual([...OWN_TABLE].filter((path) => !own.includes(path)), [], "moved to a shared table: take it off this list");
});
