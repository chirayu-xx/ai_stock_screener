"use client";

import { useTransition } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Info } from "lucide-react";

import { BrandMark } from "@/components/brand-mark";
import { PendingMarker } from "@/components/nav-pending";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { BLEND_LABEL, BLEND_QUERY, blendMix } from "@/lib/cupel-blend.mjs";
import { applyView, removeView, viewIsActive } from "@/lib/view-match.mjs";
import { cn } from "@/lib/utils";

const MIX = blendMix();
const LARGEST = Math.max(...MIX.map((entry) => entry.share));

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
        <PopoverContent align="end" className="w-72 gap-3 p-3.5">
          <p className="text-sm font-semibold">{BLEND_LABEL}</p>
          <ul className="space-y-1.5" aria-label="The mix">
            {MIX.map((entry) => (
              <li key={entry.key} className="grid grid-cols-[6.5rem_1fr_2.5rem] items-center gap-2 text-xs">
                <span className="text-muted-foreground">{entry.label}</span>
                <span className="h-1.5 overflow-hidden rounded-full bg-muted" aria-hidden>
                  <span
                    className="block h-full rounded-full bg-brand"
                    style={{ width: `${(entry.share / LARGEST) * 100}%` }}
                  />
                </span>
                <span className="tabular text-right font-medium">{entry.share}%</span>
              </li>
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
