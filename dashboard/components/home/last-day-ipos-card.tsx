"use client";

import { useState } from "react";

import { HomeCard } from "@/components/home/home-card";
import { IpoRow } from "@/components/ipos/ipo-row";
import type { Ipo } from "@/lib/ipos";
import { CLOSING_TIME, lastDayIssues } from "@/lib/ipos.mjs";
import { marketToday } from "@/lib/home.mjs";
import { marketPath, type Market } from "@/lib/markets";

/** NSE issues on their last day of bidding, each opening its page; gone at the close. */
export function LastDayIposCard({ market, rows }: { market: Market; rows: Ipo[] | undefined }) {
  const [now] = useState(Date.now);
  const open = lastDayIssues(rows ?? [], now) as Ipo[];
  if (!open.length) return null;
  return (
    <HomeCard title="Last day to bid" note={`Closes ${CLOSING_TIME}`} more={{ href: marketPath(market.slug, "/ipos"), label: "All IPOs" }}>
      <div className="-mx-5 -mb-5 divide-y border-t sm:-mx-6 sm:-mb-6">
        {open.map((row) => (
          <IpoRow key={row.symbol} row={row} market={market} today={marketToday(market)} />
        ))}
      </div>
    </HomeCard>
  );
}
