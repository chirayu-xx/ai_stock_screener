"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { ChevronDown, type LucideIcon } from "lucide-react";

import { flowFormat } from "@/components/market/flow-format";
import { navItemClass } from "@/components/nav-link";
import { PercentChange } from "@/components/percent-change";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDayMonth } from "@/lib/format";
import { MENU_GROUPS, SHORTCUTS } from "@/lib/market-menu.mjs";
import type { MarketMenu } from "@/lib/market-menu-reads";
import { MARKET_PAGES } from "@/lib/market-pages";
import { marketFromSlug, marketPath, type Market, type MarketSlug } from "@/lib/markets";
import { memoryValue, pageKey } from "@/lib/page-cache.mjs";
import { TOOLS } from "@/lib/tools";
import { usePageData } from "@/lib/use-page-data";
import { cn } from "@/lib/utils";

type Page = { path: string; label: string; icon: LucideIcon; adminOnly?: boolean };
type Entry = MarketMenu[string];

/** Which header tabs open a menu, named by key: icons cannot cross from the server's AppFrame. */
const TABS = { Market: MARKET_PAGES, Tools: TOOLS } as const;
export type NavMenuTab = keyof typeof TABS;

/** Opening the menu again within this keeps the figures it has. */
const FRESH_MS = 60_000;
const readAt = new Map<string, number>();

/**
 * A header tab that holds several pages: it opens a menu of them, on hover or press, and
 * names the open one beside itself ("Market / Movers"). It replaces the row of pages each
 * page used to draw, so any of them is one press away from anywhere.
 *
 * Market's menu carries each page's figure for the day and shortcuts into it, on one grid:
 * names start on one line and figures end on one (MarketMenuBody). A phone's tab bar opens
 * the pages alone, in a bottom sheet. Figures are read when the menu opens, never before.
 */
export function NavMenu({
  tab,
  slug,
  viewerId,
  admin,
  liveFromR2,
  phone = false,
  children,
}: {
  tab: NavMenuTab;
  slug: MarketSlug;
  /** null while the shell checks access: the pages are named, their figures wait. */
  viewerId: string | null;
  admin: boolean;
  liveFromR2: boolean;
  phone?: boolean;
  /** The tab's icon and label. */
  children: React.ReactNode;
}) {
  const market = marketFromSlug(slug)!;
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const pages = (TABS[tab] as readonly Page[]).filter((page) => admin || !page.adminOnly);
  const current = pages.find(({ path }) => {
    const href = marketPath(slug, path);
    return pathname === href || pathname.startsWith(`${href}/`);
  });
  const trigger = { className: navItemClass(Boolean(current)), "aria-current": current ? ("page" as const) : undefined };
  const props = { market, current: current?.path ?? null, onGo: () => setOpen(false) };
  const body =
    tab === "Market" ? (
      <MarketMenuBody {...props} viewerId={viewerId} liveFromR2={liveFromR2} phone={phone} />
    ) : (
      <nav aria-label={tab} className="p-2">
        {pages.map((page) => (
          <PageLink key={page.path} {...props} page={page} />
        ))}
      </nav>
    );

  if (phone) {
    return (
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetTrigger {...trigger}>{children}</SheetTrigger>
        <SheetContent side="bottom" showCloseButton={false} className="max-h-[85dvh] gap-0 overflow-y-auto overscroll-contain p-0 pb-[env(safe-area-inset-bottom)]">
          <SheetTitle className="sr-only">{tab}</SheetTitle>
          {body}
        </SheetContent>
      </Sheet>
    );
  }
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger openOnHover delay={120} closeDelay={220} {...trigger}>
        {children}
        {current ? (
          <span className="whitespace-nowrap">
            <span aria-hidden className="mr-2 text-border-strong">/</span>
            {current.label}
          </span>
        ) : null}
        <span aria-hidden>
          <ChevronDown className={cn("size-3.5 text-muted-foreground transition-transform duration-(--duration-base) ease-(--ease-standard)", open && "rotate-180")} />
        </span>
      </PopoverTrigger>
      <PopoverContent
        sideOffset={0}
        collisionPadding={16}
        aria-label={tab}
        className={cn("max-h-(--available-height) gap-0 overflow-y-auto overscroll-contain p-0 duration-(--duration-base) data-closed:zoom-out-100 data-open:zoom-in-100", tab === "Market" ? "w-[min(77.5rem,calc(100vw-2rem))]" : "w-56")}
      >
        {body}
      </PopoverContent>
    </Popover>
  );
}

type BodyProps = { market: Market; current: string | null; onGo: () => void };

function MarketMenuBody({ viewerId, liveFromR2, phone, ...props }: BodyProps & { viewerId: string | null; liveFromR2: boolean; phone: boolean }) {
  const { market } = props;
  const key = viewerId ? pageKey(viewerId, market.code, "market-menu") : null;
  const menu = usePageData<MarketMenu>(key, async (part) => {
    if (key && Date.now() - (readAt.get(key) ?? 0) < FRESH_MS) return (memoryValue(key) as MarketMenu | undefined) ?? null;
    const { loadMarketMenu } = await import("@/lib/market-menu-reads");
    const read = await loadMarketMenu(market.code, liveFromR2, part);
    if (key && read) readAt.set(key, Date.now());
    return read;
  });

  return (
    <nav aria-label="Market" className="grid md:grid-cols-2 xl:grid-cols-4">
      {MENU_GROUPS.map((group) => {
        const wide = group.pages.length > 2;
        return (
          <section
            key={group.label}
            aria-label={group.label}
            className={cn(
              "grid content-start gap-y-1 border-border px-2 pt-3.5 pb-2.5 not-first:max-md:border-t md:gap-y-2.5 md:py-3.5",
              // Three pages take two columns: the third runs down the second beside the other two.
              wide
                ? "md:grid-cols-2 md:gap-x-2 md:max-xl:order-last md:max-xl:col-span-2 md:max-xl:border-t xl:col-span-2 xl:border-l"
                : "not-first:md:border-l",
            )}
          >
            <h2 className={cn("px-2.5 text-xs text-muted-foreground", wide && "md:col-span-2")}>{group.label}</h2>
            {group.pages.map((path, i) => {
              const page = MARKET_PAGES.find((entry) => entry.path === path)!;
              return (
                <div key={path} className={cn("min-w-0", wide && i === 1 && "md:row-start-3", wide && i === 2 && "md:col-start-2 md:row-span-2 md:row-start-2")}>
                  <PageLink {...props} page={page} entry={menu?.[path]} figure />
                  {phone ? null : <Shortcuts {...props} path={path} entry={menu?.[path]} />}
                </div>
              );
            })}
          </section>
        );
      })}
    </nav>
  );
}

/** A page of the tab: icon, name and, in Market's menu, its figure. */
function PageLink({ market, current, onGo, page, entry, figure = false }: BodyProps & { page: Page; entry?: Entry; figure?: boolean }) {
  const { path, label, icon: Icon } = page;
  return (
    <Link
      prefetch={false}
      href={marketPath(market.slug, path)}
      onClick={onGo}
      aria-current={current === path ? "page" : undefined}
      className={cn(
        "grid min-h-13 grid-cols-[1.125rem_minmax(0,1fr)_auto] items-center gap-2.5 rounded-row px-2.5 text-lead font-semibold md:min-h-10",
        "hover:bg-(--control-hover) focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
        current === path && "lens",
      )}
    >
      <Icon className="size-4.5" aria-hidden />
      {label}
      {figure ? <Figure market={market} entry={entry} className="text-[0.8125rem] font-medium" /> : null}
    </Link>
  );
}

/** Links into a page, on its own lines: names under its name, figures under its figure. */
function Shortcuts({ market, onGo, path, entry }: BodyProps & { path: string; entry?: Entry }) {
  if (!entry) {
    return Array.from({ length: SHORTCUTS[path as keyof typeof SHORTCUTS] }, (_, i) => (
      <div key={i} className={cn("flex h-7 items-center justify-between pr-2.5 pl-9.5", i === 4 && "mt-5.5")}>
        <Skeleton className="h-3 w-24" />
        <Skeleton className="h-3 w-10" />
      </div>
    ));
  }
  return (
    <ul>
      {entry.links.map((link) => (
        <li key={link.label} className={cn(link.split && "relative mt-5.5 before:absolute before:inset-x-0 before:-top-3 before:mr-2.5 before:ml-9.5 before:h-px before:bg-border")}>
          <Link
            prefetch={false}
            href={marketPath(market.slug, link.path)}
            onClick={onGo}
            title={link.label}
            className={cn(
              "grid h-7 grid-cols-[minmax(0,1fr)_auto] items-center gap-3 rounded-row pr-2.5 pl-9.5 text-[0.8125rem] text-muted-foreground",
              "hover:bg-(--control-hover) hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
            )}
          >
            <span className="truncate">{link.label}</span>
            <Figure market={market} entry={{ figure: link.figure, links: [] }} />
          </Link>
        </li>
      ))}
    </ul>
  );
}

function Figure({ market, entry, className }: { market: Market; entry?: Entry; className?: string }) {
  if (!entry) return <Skeleton className="h-3 w-16" />;
  const { signed, tone } = flowFormat(market);
  return (
    <span className={cn("tabular flex items-baseline justify-end gap-1 whitespace-nowrap", className)}>
      {entry.figure?.map((part, i) =>
        "change" in part ? (
          <PercentChange key={i} value={part.change} />
        ) : "flow" in part ? (
          <span key={i} className={tone(part.flow)}>{signed(part.flow)}</span>
        ) : (
          <span key={i} className={cn(part.tone === "positive" && "text-positive", part.tone === "negative" && "text-negative")}>{part.text}</span>
        ),
      ) ?? <span className="text-muted-foreground">—</span>}
      {entry.date ? <span className="font-normal text-muted-foreground">· {formatDayMonth(entry.date)}</span> : null}
    </span>
  );
}
