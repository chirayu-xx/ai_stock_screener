import type { Metadata } from "next";

import { IndexDirectory } from "@/components/indices/index-directory";
import { groupIndices } from "@/lib/indices.mjs";
import { marketFromSlug } from "@/lib/markets";
import { getIndexDirectory } from "@/lib/queries";

export const metadata: Metadata = { title: "Indices" };
export const dynamic = "force-dynamic";

/**
 * Every index the market publishes a chart or a constituent list for, each
 * opening its own page, then NSE's own indices by NSE's group
 * (lib/indices.mjs groupIndices) as a denser list: there are some 120. The
 * header search finds the same list; this is where "All indices" on an index
 * page goes back to.
 */
export default async function IndicesPage({ params }: PageProps<"/[market]/indices">) {
  const market = marketFromSlug((await params).market)!;
  const indices = await getIndexDirectory(market.code);
  const sections = groupIndices(indices);
  return (
    <div className="space-y-6 px-4 py-5 sm:px-6">
      {indices.length ? (
        <IndexDirectory market={market} sections={sections} />
      ) : (
        <>
          <h1 className="text-title font-semibold">Indices</h1>
          <div className="panel px-5 py-12 text-center">
            <p className="text-sm font-medium">No index is published for {market.label} yet.</p>
          </div>
        </>
      )}
    </div>
  );
}
