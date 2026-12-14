"use client";

import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { Button } from "@/components/ui/button";
import { tourSteps } from "@/lib/screener-tour.mjs";

type Step = ReturnType<typeof tourSteps>[number];
type Box = { top: number; left: number; width: number; height: number };

const GAP = 12; // card to control
const PAD = 4; // spotlight around control
const EDGE = 12; // card to viewport edge
const CARD = 320;

function anchor(step: Step): HTMLElement | null {
  const el = document.querySelector<HTMLElement>(`[data-tour="${step.id}"]`);
  return el && el.getBoundingClientRect().width > 0 ? el : null;
}

/**
 * The screener's first-visit tour (lib/screener-tour.mjs): a spotlight on one toolbar control at a
 * time and a card beside it. It sits under popovers and panels (z-40) and takes no clicks outside the
 * card, so the viewer can try the control it points at. A step whose control is not on screen is left out.
 */
export function ScreenerTour({ factorModel, onDone }: { factorModel: boolean; onDone: () => void }) {
  const [steps, setSteps] = useState<Step[] | null>(null);
  const [at, setAt] = useState(0);
  const [box, setBox] = useState<Box | null>(null);
  const [view, setView] = useState({ width: 0, height: 0 });
  const next = useRef<HTMLButtonElement>(null);
  const titleId = useId();

  // The anchors are read a frame after the toolbar commits, so a control drawn in the same render is there.
  useEffect(() => {
    const frame = requestAnimationFrame(() => setSteps(tourSteps({ factorModel }).filter((step) => anchor(step))));
    return () => cancelAnimationFrame(frame);
  }, [factorModel]);
  useEffect(() => {
    if (steps && !steps.length) onDone();
  }, [steps, onDone]);

  const step = steps?.[at];
  useEffect(() => {
    if (!step) return;
    const el = anchor(step);
    if (!el) return;
    el.scrollIntoView({ block: "nearest" });
    const measure = () => {
      const rect = el.getBoundingClientRect();
      setBox({ top: rect.top, left: rect.left, width: rect.width, height: rect.height });
      setView({ width: window.innerWidth, height: window.innerHeight });
    };
    measure();
    next.current?.focus({ preventScroll: true });
    window.addEventListener("resize", measure);
    window.addEventListener("scroll", measure, true);
    return () => {
      window.removeEventListener("resize", measure);
      window.removeEventListener("scroll", measure, true);
    };
  }, [step]);

  useEffect(() => {
    const escape = (event: KeyboardEvent) => event.key === "Escape" && onDone();
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [onDone]);

  if (!step || !box) return null;
  const last = at === steps.length - 1;
  const width = Math.min(CARD, view.width - EDGE * 2);
  const left = Math.min(Math.max(box.left, EDGE), view.width - width - EDGE);
  // Below the control when there is room, else above it.
  const below = view.height - (box.top + box.height) > 200;
  const place = below ? { top: box.top + box.height + GAP } : { bottom: view.height - box.top + GAP };

  const hole = { x1: box.left - PAD, y1: box.top - PAD, x2: box.left + box.width + PAD, y2: box.top + box.height + PAD };

  return createPortal(
    <div className="pointer-events-none fixed inset-0 z-40">
      {/* The page dimmed around the control, as four bands (an even-odd clip-path hole did not paint in Chrome). */}
      {[
        { top: 0, left: 0, right: 0, height: Math.max(0, hole.y1) },
        { top: hole.y2, left: 0, right: 0, bottom: 0 },
        { top: hole.y1, left: 0, width: Math.max(0, hole.x1), height: hole.y2 - hole.y1 },
        { top: hole.y1, left: hole.x2, right: 0, height: hole.y2 - hole.y1 },
      ].map((band, index) => (
        <div
          key={index}
          aria-hidden
          className="absolute bg-black/45 transition-all duration-300 ease-out motion-reduce:transition-none"
          style={band}
        />
      ))}
      <div
        aria-hidden
        className="absolute rounded-lg ring-2 ring-brand transition-[top,left,width,height] duration-300 ease-out motion-reduce:transition-none"
        style={{ top: hole.y1, left: hole.x1, width: hole.x2 - hole.x1, height: hole.y2 - hole.y1 }}
      />
      <div
        role="dialog"
        aria-labelledby={titleId}
        className="pointer-events-auto absolute flex flex-col gap-2 rounded-(--radius-glass) glass-thick p-4 text-sm shadow-lg transition-[top,left,bottom] duration-300 ease-out motion-reduce:transition-none"
        style={{ left, width, ...place }}
      >
        <p className="tabular text-xs text-muted-foreground">
          {at + 1} of {steps.length}
        </p>
        <p id={titleId} className="text-base font-semibold">
          {step.title}
        </p>
        <p className="leading-relaxed text-muted-foreground">{step.body}</p>
        <div className="mt-2 flex items-center justify-between">
          <Button variant="ghost" size="sm" onClick={onDone}>
            Skip
          </Button>
          <Button ref={next} size="sm" onClick={() => (last ? onDone() : setAt(at + 1))}>
            {last ? "Done" : "Next"}
          </Button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
