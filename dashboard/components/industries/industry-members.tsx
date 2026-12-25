"use client";

import { useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";

import { useShellViewer } from "@/components/browser-shell";
import { useMarket } from "@/components/market-provider";
import { MemberTable, type Member, type MemberRows } from "@/components/screener/member-table";
import { GridSkeleton } from "@/components/skeletons";
import { parseFilters, queryRecord } from "@/lib/filters";
import { INDUSTRY_PARAM } from "@/lib/industries.mjs";
import { latestRun } from "@/lib/latest-run";
import { pageKey } from "@/lib/page-cache.mjs";
import { runScores } from "@/lib/run-scores";
import { readSnapshotPage } from "@/lib/screener-reads";
import { createClient } from "@/lib/supabase/client";
import { usePageData } from "@/lib/use-page-data";

type Read = Pick<MemberRows, "page" | "factorModel">;

/** An industry's stocks in the screener's own table, its rows read in the browser: the page is static. */
export function IndustryMembers({ members, title }: { members: Member[]; title: string }) {
  const market = useMarket();
  const viewer = useShellViewer();
  const admin = viewer?.role === "admin";
  const searchParams = useSearchParams();
  const search = searchParams.toString();
  const params = useMemo(() => new URLSearchParams(search), [search]);
  // The page's own ?industry= names the page; to the screener it is a filter on the vendor's industry.
  const filters = useMemo(() => parseFilters({ ...queryRecord(params), [INDUSTRY_PARAM]: undefined }), [params]);
  const symbols = useMemo(() => members.map((member) => member.symbol), [members]);

  const read = usePageData<Read>(viewer ? pageKey(viewer.id, market.code, `industry-members?${search}`) : null, async () => {
    const run = await latestRun(market.code);
    if (!run) return { page: { rows: [], total: 0 }, factorModel: false };
    const page = await readSnapshotPage(createClient(), admin, market.code, run.run_date, filters, {
      symbols,
      scores: (weights) => runScores(run, market.code, weights, admin),
    });
    return { page, factorModel: run.factor_model_applied ?? false };
  });
  // The rows a sort or search leaves, drawn until the new ones land.
  const [last, setLast] = useState<Read | null>(null);
  if (read && read !== last) setLast(read);
  const shown = read ?? last;

  if (!shown) return <GridSkeleton />;
  return (
    <MemberTable
      id="members-title"
      title={title}
      noun="stock"
      admin={admin}
      // Every member came from the run's own rows, so none is unrated for want of one.
      data={{ ...shown, filters, params, members, rated: new Set(symbols) }}
    />
  );
}
