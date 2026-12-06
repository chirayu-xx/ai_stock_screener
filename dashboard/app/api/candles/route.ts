import type { NextRequest } from "next/server";

import { serveCandles } from "@/lib/candle-gate.mjs";
import { tokenVerifier } from "@/lib/object-gate.mjs";

export const dynamic = "force-dynamic";

const verify = tokenVerifier(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);

/**
 * The stock page's candle reads under `next dev`, and if a build ever runs without
 * worker.mjs. Deployed, worker.mjs answers this path before Next loads.
 */
export async function GET(request: NextRequest) {
  return serveCandles(request, verify, undefined, undefined);
}
