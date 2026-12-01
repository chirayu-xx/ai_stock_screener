"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import { AppFrame, type ShellRun } from "@/components/app-frame";
import { TrialBanner } from "@/components/trial-banner";
import { readBellState, type BellState } from "@/lib/bell-reads";
import { localDay, MARKET_DAY_COLUMNS, marketDayFromRow, type MarketDay } from "@/lib/market-calendar.mjs";
import { marketFromSlug, type MarketCode, type MarketSlug } from "@/lib/markets";
import { shellAccess, tokenClaims } from "@/lib/shell-access.mjs";
import { createClient } from "@/lib/supabase/client";
import type { Viewer } from "@/lib/auth";

type Header = { run: ShellRun | null; marketDay: MarketDay | null };
type Ready = Header & { viewer: Viewer; bell: Promise<BellState> };

const RUN_COLUMNS = "run_date, price_bar_as_of, model_version, model_validation_status";
// The header's run and market day as last read, so the next page draws them in its first frame.
const headerKey = (market: MarketCode) => `cupel:header:${market}`;

type Client = ReturnType<typeof createClient>;

const ViewerContext = createContext<Viewer | null>(null);

/** The signed-in viewer of a static page, or null until the shell has decided. */
export function useShellViewer(): Viewer | null {
  return useContext(ViewerContext);
}

async function claimsOf(supabase: Client) {
  const { data, error } = await supabase.auth.getClaims();
  return error ? null : (data?.claims ?? null);
}

async function readRun(supabase: Client, market: MarketCode): Promise<ShellRun | null> {
  // As getLatestRun: a reservation (row_count 0) is not a run.
  const { data } = await supabase
    .from("screener_runs_visible")
    .select(RUN_COLUMNS)
    .eq("market", market)
    .gt("row_count", 0)
    .order("run_date", { ascending: false })
    .limit(1)
    .maybeSingle();
  return (data as ShellRun | null) ?? null;
}

async function readMarketDay(supabase: Client, market: MarketCode, timeZone: string): Promise<MarketDay | null> {
  const { data } = await supabase
    .from("market_calendar")
    .select(MARKET_DAY_COLUMNS)
    .eq("market", market)
    .eq("day", localDay(Date.now(), timeZone))
    .maybeSingle();
  return marketDayFromRow(data);
}

function keptHeader(market: MarketCode): Header {
  try {
    const kept = JSON.parse(localStorage.getItem(headerKey(market)) ?? "null") as Header | null;
    return { run: kept?.run ?? null, marketDay: kept?.marketDay ?? null };
  } catch {
    return { run: null, marketDay: null };
  }
}

/**
 * The signed-in chrome for every page served as a static file, mounted once by
 * app/(static)/[market]/layout.tsx, so a link between static pages swaps only the page
 * (docs/static_pages_plan.md). The HTML carries no viewer and no data.
 *
 * The first frame is decided from the session already in storage (its claims read locally,
 * lib/shell-access.mjs) with the header's last run and market day; the verified claims and
 * fresh header reads follow and replace them, and a refused viewer is sent away. Drawing
 * before verifying is safe because the frame shows nothing the token cannot read: every page
 * read is checked where the data is (RLS on Supabase, the token gate on /api/objects).
 */
export function BrowserShell({ slug, children }: { slug: MarketSlug; children: ReactNode }) {
  const market = marketFromSlug(slug)!;
  const [ready, setReady] = useState<Ready | null>(null);

  useEffect(() => {
    let current = true;
    const supabase = createClient();
    const path = `${window.location.pathname}${window.location.search}`;
    const leave = async (decision: { to: string; signOut?: boolean }) => {
      if (decision.signOut) await supabase.auth.signOut({ scope: "local" }).catch(() => undefined);
      window.location.replace(decision.to);
    };
    (async () => {
      const { data } = await supabase.auth.getSession();
      const quick = shellAccess(tokenClaims(data.session?.access_token), path);
      const bell = readBellState(supabase, market.code);
      if (quick.kind === "viewer" && current) setReady({ viewer: quick.viewer as Viewer, bell, ...keptHeader(market.code) });

      let decision = shellAccess(await claimsOf(supabase), path);
      if (decision.kind === "legacy") {
        // A token from before the access hook: a fresh one carries the plan claim.
        await supabase.auth.refreshSession();
        decision = shellAccess(await claimsOf(supabase), path);
        // shortcut: a token still without a plan claim is refused, not looked up in the allowlist; only if the access hook is ever removed.
        if (decision.kind === "legacy") decision = { kind: "redirect", to: "/no-access" };
      }
      if (decision.kind === "redirect") return leave(decision);
      if (decision.kind !== "viewer" || !current) return;
      const viewer = decision.viewer as Viewer;
      setReady((shown) => ({ ...(shown ?? { bell, ...keptHeader(market.code) }), viewer }));

      const [run, marketDay] = await Promise.all([
        readRun(supabase, market.code).catch(() => null),
        readMarketDay(supabase, market.code, market.timezone).catch(() => null),
      ]);
      if (!current) return;
      setReady((shown) => (shown ? { ...shown, run, marketDay } : shown));
      try {
        localStorage.setItem(headerKey(market.code), JSON.stringify({ run, marketDay }));
      } catch {
        // storage full or refused: the next page reads the header again
      }
    })();
    return () => {
      current = false;
    };
    // The market's code decides every read here; `market` itself is looked up from it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [market.code]);

  return (
    <AppFrame
      run={ready?.run ?? null}
      marketDay={ready?.marketDay ?? null}
      viewer={ready?.viewer ?? null}
      market={market}
      notifications={ready?.bell ?? null}
      // shortcut: TABLE_BACKEND is a Worker variable the static HTML cannot see; no static page reads live quotes yet.
      liveFromR2={false}
      // shortcut: no subscription read, so a trial viewer who already set up a plan sees "See the plan", not "Manage".
      trialBanner={ready?.viewer.access.kind === "trial" && ready.viewer.access.daysLeft ? <TrialBanner days={ready.viewer.access.daysLeft} /> : null}
    >
      <ViewerContext value={ready?.viewer ?? null}>{children}</ViewerContext>
    </AppFrame>
  );
}
