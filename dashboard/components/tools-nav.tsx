"use client";

import { useShellViewer } from "@/components/browser-shell";
import { SubNav } from "@/components/sub-nav";
import type { Market } from "@/lib/markets";

/** The Tools tab's row on a static page: the admin-only tools once the shell knows the viewer is one. */
export function ToolsNav({ market }: { market: Market }) {
  const viewer = useShellViewer();
  return (
    <div className="px-4 pt-5 sm:px-6">
      <SubNav group="Tools" market={market} admin={viewer?.role === "admin"} />
    </div>
  );
}
