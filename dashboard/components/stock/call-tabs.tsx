"use client";

import { useState } from "react";

import { SegmentedControl } from "@/components/segmented-control";

type CallKind = "earnings" | "investor";

const LABELS: Record<CallKind, string> = { earnings: "Earnings call", investor: "Investor call" };

/**
 * "What management said" for a company with an earnings call and an investor
 * call since: one panel, a tab a call, opening on the earnings call. Each tab's
 * body is drawn on the server (`CallOutlook` bare); this only switches them.
 */
export function CallTabs({ panels }: { panels: { kind: CallKind; body: React.ReactNode }[] }) {
  const [shown, setShown] = useState<CallKind>(panels[0]?.kind ?? "earnings");
  return (
    <section className="panel p-5 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lead font-semibold tracking-[-0.011em]">What management said</h2>
        <SegmentedControl
          label="Call"
          kind="tabs"
          idPrefix="calls"
          value={shown}
          onChange={setShown}
          options={panels.map(({ kind }) => ({ value: kind, label: LABELS[kind] }))}
        />
      </div>
      {panels.map(({ kind, body }) => (
        <div
          key={kind}
          id={`calls-panel-${kind}`}
          role="tabpanel"
          aria-labelledby={`calls-tab-${kind}`}
          hidden={kind !== shown}
          className="mt-2"
        >
          {body}
        </div>
      ))}
    </section>
  );
}
