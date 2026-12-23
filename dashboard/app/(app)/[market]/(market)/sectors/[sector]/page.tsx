import { notFound } from "next/navigation";

import { MemberTable } from "@/components/screener/member-table";
import { isAdmin } from "@/lib/auth";
import { SectorView } from "@/components/sectors/sector-view";
import { marketFromSlug } from "@/lib/markets";
import { readMembers } from "@/lib/member-rows";
import { getLatestRun } from "@/lib/queries";
import { sectorIndices } from "@/lib/indices.mjs";
import { readIndexBarDirectory, readSector } from "@/lib/sector-objects";

export const dynamic = "force-dynamic";

export async function generateMetadata({ params }: PageProps<"/[market]/sectors/[sector]">) {
  const { market: slug, sector } = await params;
  const market = marketFromSlug(slug);
  const object = market ? await readSector(market.code, sector) : null;
  return { title: object ? `${object.name} · ${market!.label}` : "Sector" };
}

/**
 * One sector, from its R2 object (lib/sector-objects.ts); its members in the
 * screener's own table, as an index's constituents are.
 */
export default async function SectorPage({ params, searchParams }: PageProps<"/[market]/sectors/[sector]">) {
  const { market: slug, sector: sectorSlug } = await params;
  const market = marketFromSlug(slug)!;
  const [sector, run, nse] = await Promise.all([
    readSector(market.code, sectorSlug),
    getLatestRun(market.code),
    readIndexBarDirectory(market.code).catch(() => null),
  ]);
  if (!sector) notFound();
  const members = sector.members.map((member) => ({ symbol: member.s, company: member.c }));
  const table = await readMembers(market.code, run, members, await searchParams);
  return (
    <SectorView
      market={market}
      sector={sector}
      indices={sectorIndices(market.code, sector.name, nse?.indices)}
      table={
        <MemberTable
          id="members-title"
          title={`All ${sector.summary.count.toLocaleString(market.locale)} stocks`}
          noun="stock"
          admin={await isAdmin()}
          data={table}
        />
      }
    />
  );
}
