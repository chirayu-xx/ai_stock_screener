import { getCloudflareContext } from "@opennextjs/cloudflare";
import type { NextRequest } from "next/server";

import { localCloses, serveListPrices } from "@/lib/list-prices.mjs";
import { tokenVerifier } from "@/lib/object-gate.mjs";

export const dynamic = "force-dynamic";

const verify = tokenVerifier(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);

/** A list's closes under `next dev`. Deployed, worker.mjs answers this path before Next loads. */
export async function GET(request: NextRequest) {
  const bucket = (getCloudflareContext().env as unknown as Record<string, unknown>).MARKET_DATA;
  return serveListPrices(request, localCloses(bucket as Parameters<typeof localCloses>[0]), verify);
}
