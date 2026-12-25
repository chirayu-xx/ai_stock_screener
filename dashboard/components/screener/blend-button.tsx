"use client";

import { useTransition } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Info } from "lucide-react";

import { BrandMark } from "@/components/brand-mark";
import { PendingMarker } from "@/components/nav-pending";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { BLEND_LABEL, BLEND_QUERY, blendMix } from "@/lib/cupel-blend.mjs";
import { formatDate } from "@/lib/format";
import { useStrictBlend } from "@/lib/strict-blend-reads";
import { strictMix } from "@/lib/strict-blend.mjs";
import { applyView, removeView, viewIsActive } from "@/lib/view-match.mjs";
import { cn } from "@/lib/utils";


type MixEntry = { key: string; label: string; share: number; parts?: { label: string; share: number }[] };

/** One part of the mix: its share, a bar cut where its measures meet, and those measures by weight. */
function MixRow({ entry, largest }: { entry: MixEntry; largest: number }) {
  const parts = entry.parts?.length ? entry.parts : [entry];
  return (
    <li>
      <div className="flex items-baseline justify-between text-sm">
        <span>{entry.label}</span>
        <span className="tabular font-semibold">{entry.share}%</span>
      </div>
      <div className="mt-1.5 flex h-1.5 gap-0.5" style={{ width: `${(entry.share / largest) * 100}%` }} aria-hidden>
        {parts.map((part) => (
          <span key={part.label} className="h-full min-w-1 rounded-full bg-brand" style={{ flex: `${part.share} 0 0` }} />
        ))}
      </div>
      {entry.parts?.length ? (
        <ul className="mt-1.5 flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-muted-foreground">
          {entry.parts.map((part) => (
            <li key={part.label} className="whitespace-nowrap">
              {part.label} <span className="tabular text-foreground">{part.share}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </li>
  );
}

/**
 * Cupel's Blend pinned in the toolbar, beside Filters: one tap ranks the list by it, a second takes
 * it off (the same URL view as its entry in the Views menu). The (i) half shows what is in the mix.
 */
export function BlendButton() {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const [pending, startTransition] = useTransition();
  const on = viewIsActive(searchParams, BLEND_QUERY);
  const strict = useStrictBlend();
  const mix: MixEntry[] = strict ? strictMix(strict.weights) : blendMix();
  const largest = Math.max(...mix.map((entry) => entry.share));

  const toggle = () => {
    const current = new URLSearchParams(searchParams.toString());
    const next = on ? removeView(current, BLEND_QUERY) : applyView(current, BLEND_QUERY);
    startTransition(() => {
      router.push(next.toString() ? `${pathname}?${next.toString()}` : pathname, { scroll: false });
    });
  };
  // The app's indigo, its one accent: the Blend is the toolbar's signature control, not one more outline.
  const idle = "border-brand/50 bg-brand-soft text-brand hover:bg-brand-soft hover:text-brand aria-expanded:bg-brand-soft aria-expanded:text-brand";
  const lit = "border-brand bg-brand text-background hover:bg-brand/90 hover:text-background aria-expanded:bg-brand aria-expanded:text-background";

  return (
    <div data-tour="blend" className="inline-flex">
      <PendingMarker pending={pending} />
      <Button
        variant="outline"
        className={cn("gap-1.5 rounded-r-none", on ? lit : idle)}
        aria-pressed={on}
        onClick={toggle}
      >
        <span className="size-3.5 shrink-0">
          <BrandMark mono />
        </span>
        <span aria-live="polite">{pending ? "Sorting…" : BLEND_LABEL}</span>
      </Button>
      <Popover>
        <PopoverTrigger
          render={
            <Button
              variant="outline"
              size="icon"
              className={cn("-ml-px rounded-l-none", on ? cn(lit, "border-l-background/30") : idle)}
              aria-label={`What is in ${BLEND_LABEL}`}
            />
          }
        >
          <Info className="size-3.5" aria-hidden />
        </PopoverTrigger>
        <PopoverContent align="end" className="max-h-(--available-height) w-80 max-w-[calc(100vw-2rem)] gap-4 overflow-y-auto p-4">
          <div className="flex items-baseline justify-between gap-3">
            <p className="text-sm font-semibold">{BLEND_LABEL}</p>
            {strict ? <p className="text-xs text-muted-foreground">Admin · {formatDate(strict.runDate)}</p> : null}
          </div>
          <ul className="space-y-3" aria-label="The mix">
            {mix.map((entry) => (
              <MixRow key={entry.key} entry={entry} largest={largest} />
            ))}
          </ul>
          <Button variant={on ? "outline" : "default"} className="w-full" onClick={toggle}>
            {on ? "Turn off" : `Rank by ${BLEND_LABEL}`}
          </Button>
          <p className="text-[11px] text-muted-foreground">A score mix, not advice.</p>
        </PopoverContent>
      </Popover>
    </div>
  );
}
