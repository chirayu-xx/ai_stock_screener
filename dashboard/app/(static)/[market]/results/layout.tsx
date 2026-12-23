import { ResultsTabs } from "@/components/results/results-tabs";
import { ToolsNav } from "@/components/tools-nav";
import { marketFromSlug, marketPath } from "@/lib/markets";

/** Results and its Analysis under the Tools tab's row; a layout, so moving between them keeps it. */
export default async function ResultsLayout({ params, children }: LayoutProps<"/[market]/results">) {
  const market = marketFromSlug((await params).market)!;
  return (
    <>
      <ToolsNav market={market} />
      {/* The US keeps five quarters a company: too few to analyse. */}
      {market.code === "NSE" ? (
        <div className="px-4 pt-4 sm:px-6">
          <ResultsTabs base={marketPath(market.slug, "/results")} />
        </div>
      ) : null}
      {children}
    </>
  );
}
