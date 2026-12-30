"use client";

import { useEffect, useState } from "react";

import type { DriversView, Segments } from "@/components/stock/business-views";
import { readObject } from "@/lib/browser-objects";
import { segmentsView } from "@/lib/business.mjs";
import type { Market, MarketCode } from "@/lib/markets";
import { createClient } from "@/lib/supabase/client";

export type BusinessFile = Parameters<typeof DriversView>[0]["file"];
type Business = { file: BusinessFile | null; segments: Segments | null };

// The last company read: the Overview's card and the Financials tab ask for the same one.
let last: { key: string; read: Promise<Business> } | null = null;

async function read(market: MarketCode, symbol: string): Promise<Business> {
  const [file, { data }] = await Promise.all([
    readObject<BusinessFile>(market, "business", symbol),
    createClient()
      .from("filing_details")
      .select("period_end, is_consolidated, period_days, segments")
      .eq("market", "NSE")
      .eq("symbol", symbol.toUpperCase())
      .order("period_end", { ascending: false })
      .limit(2),
  ]);
  return { file, segments: data?.length ? (segmentsView(data) as Segments | null) : null };
}

/** NSE only: the company's operating figures (R2) and its newest segment table (D1 filing_details), read after paint. */
export function useBusiness({ code }: Market, symbol: string): Business {
  const [business, setBusiness] = useState<Business>({ file: null, segments: null });
  useEffect(() => {
    if (code !== "NSE") return;
    let live = true;
    const key = `${code}:${symbol}`;
    if (last?.key !== key) last = { key, read: read(code, symbol) };
    last.read.then(
      (found) => live && setBusiness(found),
      () => {
        if (last?.key === key) last = null;
      },
    );
    return () => {
      live = false;
    };
  }, [code, symbol]);
  return business;
}
