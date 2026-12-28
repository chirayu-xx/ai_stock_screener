import { BrowserShell } from "@/components/browser-shell";
import { MARKET_SLUGS, marketFromSlug } from "@/lib/markets";

/*
 * The one shell every static page shares (docs/static_pages_plan.md): built once per market,
 * served from the assets with its page, and kept mounted across links between static pages,
 * so a navigation swaps only the page. No server code runs for it; the access check, the
 * header and every page's data are read in the browser (BrowserShell).
 */
export const dynamic = "force-static";
export const dynamicParams = false;

export function generateStaticParams() {
  return MARKET_SLUGS.map((market) => ({ market }));
}

export default async function StaticMarketLayout({ params, children }: LayoutProps<"/[market]">) {
  const market = marketFromSlug((await params).market)!;
  return (
    <>
      {/* Every page's first reads go there: the connection is open by the time the script asks. */}
      <link rel="preconnect" href={process.env.NEXT_PUBLIC_SUPABASE_URL} crossOrigin="anonymous" />
      <BrowserShell slug={market.slug}>{children}</BrowserShell>
    </>
  );
}
