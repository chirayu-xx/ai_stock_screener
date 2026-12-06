"use client";

import Link from "next/link";

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { marketPath, type MarketSlug } from "@/lib/markets";

type Section = { group: string; indices: { slug: string; name: string }[] };

/**
 * The NSE indices a stock is listed in, one control per NSE group (`byNseGroup`), each
 * opening its indices as links: a large cap is in ~30, which as chips pushed the price
 * tiles below the fold.
 */
export function IndexMemberships({ market, sections }: { market: MarketSlug; sections: Section[] }) {
  return (
    <ul aria-label="NSE indices" className="mt-2 flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
      {sections.map((section) => (
        <li key={section.group}>
          <Popover>
            <PopoverTrigger
              aria-label={`${section.group} indices: ${section.indices.length}`}
              className="touch-target inline-flex h-7 items-center gap-1.5 rounded-md bg-(--control) px-2.5 transition-colors hover:bg-(--control-hover) hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring data-popup-open:text-foreground"
            >
              {section.group}
              <span className="tabular font-mono text-[11px] text-foreground/70">{section.indices.length}</span>
            </PopoverTrigger>
            <PopoverContent align="start" className="w-[min(22rem,calc(100vw-2rem))] gap-0 p-1.5">
              <ul aria-label={`${section.group} indices`}>
                {section.indices.map((index) => (
                  <li key={index.slug}>
                    <Link
                      prefetch={false}
                      href={marketPath(market, `/indices/${index.slug}`)}
                      className="block rounded-md px-2.5 py-1.5 text-xs transition-colors hover:bg-(--control) focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    >
                      {index.name}
                    </Link>
                  </li>
                ))}
              </ul>
            </PopoverContent>
          </Popover>
        </li>
      ))}
    </ul>
  );
}
