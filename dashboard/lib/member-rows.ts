import type { Member, MemberRows } from "@/components/screener/member-table";
import { parseFilters, toSearchParams, type RawParams } from "@/lib/filters";
import type { MarketCode } from "@/lib/markets";
import { getRatedSymbols, getSnapshotPage } from "@/lib/queries";
import type { ScreenerRun } from "@/lib/types";

/**
 * A set of stocks (an index's constituents, a sector's members) read as the
 * screener's own rows: `getSnapshotPage` restricted to them, so every column,
 * sort, view option and live figure is the screener's. A member the run does
 * not rate has no row; `rated` lets the caller name those apart. The largest
 * set, an NSE sector of ~840, is a ~8 KB `in` filter; PostgREST takes 15 KB.
 */
export async function readMembers(market: MarketCode, run: ScreenerRun | null, members: Member[], query: RawParams): Promise<MemberRows> {
  const filters = parseFilters(query);
  const symbols = members.map((member) => member.symbol);
  const [page, rated] =
    run && symbols.length
      ? await Promise.all([
          getSnapshotPage(market, run.run_date, filters, { symbols }),
          getRatedSymbols(market, run.run_date, symbols),
        ])
      : [{ rows: [], total: 0 }, new Set<string>()];
  return { filters, params: toSearchParams(query), page, rated, members, factorModel: run?.factor_model_applied ?? false };
}
