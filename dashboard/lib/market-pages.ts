import { Activity, ArrowLeftRight, ArrowUpDown, ChartCandlestick, Factory, Grid3x3, Megaphone, type LucideIcon } from "lucide-react";

/**
 * The Market tab's pages: what is moving now, each index, how each sector is
 * doing, and how broad the move is. This list is what the Market tab in the header stays
 * lit for and what its menu offers (NavMenu). A new page is one entry here, one
 * in MENU_GROUPS (lib/market-menu.mjs) and one folder under `app/(app)/[market]/(market)`.
 *
 * A plain module for the same reason as lib/tools.ts: the header is a server
 * component and needs the array, not a client reference.
 */
export const MARKET_PAGES: readonly { path: string; label: string; icon: LucideIcon; adminOnly?: boolean }[] = [
  { path: "/market", label: "Movers", icon: ArrowUpDown },
  { path: "/indices", label: "Indices", icon: ChartCandlestick },
  { path: "/sectors", label: "Sectors", icon: Grid3x3 },
  { path: "/industries", label: "Industries", icon: Factory },
  { path: "/breadth", label: "Breadth", icon: Activity },
  { path: "/flows", label: "Flows", icon: ArrowLeftRight },
  { path: "/announcements", label: "Announcements", icon: Megaphone },
];
