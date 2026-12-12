"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { landingRedirect } from "@/lib/shell-access.mjs";

/**
 * Sends a viewer who already has access from the landing page into the app. A page load is
 * redirected by the Worker before any HTML (worker.mjs); this covers a client navigation to `/`
 * (the logo on a legal page) and `next dev`, which runs no worker.mjs.
 */
export function SignedInRedirect() {
  const router = useRouter();
  useEffect(() => {
    const home = landingRedirect(document.cookie);
    if (home) router.replace(home);
  }, [router]);
  return null;
}
