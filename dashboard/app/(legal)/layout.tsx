import Link from "next/link";

import { BrandMark } from "@/components/brand-mark";
import { SiteFooter } from "@/components/site-footer";
import { LEGAL } from "@/lib/legal";

/**
 * Terms, Privacy and Disclaimer: public pages, readable without signing in
 * (proxy.ts lets them through), because a visitor must be able to read them
 * before agreeing to them.
 *
 * The prose styles live here rather than in each page, so the three read as one
 * document set.
 */
export default function LegalLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="flex min-h-screen flex-col">
      <main className="mx-auto w-full max-w-2xl flex-1 px-4 py-10 sm:py-14">
        <Link
          href="/"
          className="mb-8 inline-flex items-center gap-2.5 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <BrandMark className="size-7" />
          <span className="text-lead font-semibold tracking-[-0.011em]">{LEGAL.service}</span>
        </Link>

        <article className="text-sm leading-relaxed text-foreground [&_a]:underline [&_a]:underline-offset-2 [&_h1]:text-heading [&_h1]:font-semibold [&_h2]:mt-8 [&_h2]:text-base [&_h2]:font-semibold [&_li]:mt-1 [&_p]:mt-3 [&_ul]:mt-3 [&_ul]:list-disc [&_ul]:pl-5">
          {children}
        </article>
      </main>
      <SiteFooter width="max-w-2xl px-4" />
    </div>
  );
}
