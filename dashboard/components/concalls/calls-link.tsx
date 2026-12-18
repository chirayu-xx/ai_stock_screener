"use client";

import { MessageSquareQuote } from "lucide-react";
import Link from "next/link";

import { useMarket } from "@/components/market-provider";
import { callsTabQuery } from "@/lib/call-highlights.mjs";
import { marketPath } from "@/lib/markets";

/** A Concalls row's way to its call's highlights: the stock page's Earnings calls tab, on this call. */
export function CallsLink({ symbol, callDate }: { symbol: string; callDate: string }) {
  const market = useMarket();
  if (market.code !== "NSE") return null;
  return (
    <Link
      href={marketPath(market.slug, `/stocks/${encodeURIComponent(symbol)}`) + callsTabQuery(callDate)}
      aria-label={`Call highlights, ${symbol}`}
      title="Call highlights"
      className="touch-target grid size-9 shrink-0 place-items-center rounded-full bg-foreground/10 text-foreground ring-1 ring-border hover:bg-foreground/20"
    >
      <MessageSquareQuote className="size-4" aria-hidden />
    </Link>
  );
}
