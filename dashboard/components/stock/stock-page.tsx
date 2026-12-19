"use client";

import { useEffect, useState } from "react";
import { usePathname, useSearchParams } from "next/navigation";

import MarketNotFound from "@/app/(app)/[market]/not-found";
import { useShellViewer } from "@/components/browser-shell";
import { useMarket } from "@/components/market-provider";
import { NewListingView } from "@/components/stock/new-listing-view";
import { StockSkeleton } from "@/components/stock/stock-skeleton";
import { StockView } from "@/components/stock/stock-view";
import { retitled } from "@/lib/notifications.mjs";
import { pageKey } from "@/lib/page-cache.mjs";
import { stockSymbol } from "@/lib/static-pages.mjs";
import { loadStock, type StockReads } from "@/lib/stock-reads";
import { createClient } from "@/lib/supabase/client";
import { usePageData } from "@/lib/use-page-data";

/** What a read found: the company, or that the market has no such company. */
type Found = StockReads | "missing";

/**
 * A stock's page (app/(static)/[market]/stock), for whichever symbol the URL names: drawn from
 * the copy kept from the last visit, then from the browser's reads (lib/stock-reads.ts).
 */
export function StockPage() {
  const market = useMarket();
  const viewer = useShellViewer();
  const symbol = stockSymbol(usePathname());
  const tab = useSearchParams().get("tab") ?? "overview";
  const admin = viewer?.role === "admin";
  const key = viewer && symbol ? pageKey(viewer.id, market.code, `stock:${symbol}`) : null;
  const [failed, setFailed] = useState<string | null>(null);
  const data = usePageData<Found>(key, () =>
    loadStock(createClient(), market, symbol!, admin).then(
      (found) => found ?? "missing",
      () => (setFailed(key), null),
    ),
  );

  // The shell's own title is "Stock"; Next may write its head after this runs, so the title is held.
  useEffect(() => {
    if (!symbol) return;
    const title = `${symbol} · ${market.label} · Cupel`;
    const hold = () => {
      const next = retitled(document.title, title);
      if (next !== document.title) document.title = next;
    };
    hold();
    const watch = new MutationObserver(hold);
    watch.observe(document.head, { childList: true, subtree: true, characterData: true });
    return () => watch.disconnect();
  }, [symbol, market.label]);

  if (!symbol || data === "missing") return <MarketNotFound />;
  if (!data) {
    if (failed === key) {
      return (
        <div className="px-4 py-5 sm:px-6">
          <div className="panel mx-auto mt-6 max-w-lg px-5 py-12 text-center">
            <h1 className="text-title font-semibold">{symbol} could not be loaded</h1>
            <p className="mt-2 text-sm text-muted-foreground">Check your connection and reload the page.</p>
          </div>
        </div>
      );
    }
    return <StockSkeleton />;
  }
  if (!data.row) {
    return (
      <NewListingView
        listing={data.listing!}
        market={market}
        financials={data.financials}
        shareholding={data.shareholding}
        watchlists={data.watchlists}
        watchlistMembership={data.watchlistMembership}
        priceSeries={data.priceSeries}
        sessions={data.sessions ?? []}
        priceTail={data.priceTail}
        asOf={data.run.price_bar_as_of}
        tab={tab}
      />
    );
  }
  return <StockView market={market} tab={tab} admin={admin} data={{ ...data, row: data.row }} />;
}
