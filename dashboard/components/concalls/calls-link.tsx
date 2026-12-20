"use client";

import { MessageSquareQuote } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { useMarket } from "@/components/market-provider";
import { readObject } from "@/lib/browser-objects";
import { callIsRead, callsTabQuery } from "@/lib/call-highlights.mjs";
import { marketPath } from "@/lib/markets";

// One read for every row on the page; kept only when it worked, so a failed one is asked again.
let reading: Promise<[string, string][] | null> | null = null;
function readCalls() {
  reading ??= readObject<{ rows: [string, string][] }>("NSE", "call-highlights-index").then((object) => {
    if (!object) reading = null;
    return object?.rows ?? null;
  });
  return reading;
}

/**
 * A Concalls row's way to its call's highlights: the stock page's Earnings calls tab, on this call.
 * Only for a call that has been read; its place is held either way, so the rows stay aligned.
 */
export function CallsLink({ symbol, callDate }: { symbol: string; callDate: string }) {
  const market = useMarket();
  const [read, setRead] = useState<[string, string][] | null>(null);
  const indian = market.code === "NSE";
  useEffect(() => {
    let live = true;
    if (indian) readCalls().then((rows) => live && setRead(rows));
    return () => {
      live = false;
    };
  }, [indian]);
  if (!indian) return null;
  if (!callIsRead(read, symbol, callDate)) return <span className="size-9 shrink-0" aria-hidden />;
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
