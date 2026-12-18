"use client";

import { createContext, useContext, useEffect, useRef, useState } from "react";

import { SegmentedControl } from "@/components/segmented-control";

/** Opens a tab from inside another, with its own query (`?call=`), and brings the strip into view. */
const OpenTab = createContext<((key: string, params?: Record<string, string>) => void) | null>(null);
// What the last open asked for; the URL carries it too, but Next does not re-read a replaceState.
const OpenedWith = createContext<Record<string, string>>({});

export function useOpenStockTab() {
  return useContext(OpenTab);
}

export function useStockTabParams() {
  return useContext(OpenedWith);
}

export type StockTab = {
  key: string;
  label: string;
  content: React.ReactNode;
};

/**
 * Overview / Financials / Shareholding (NSE) / Audit.
 *
 * Every tab's content is already rendered on the server, so switching is a
 * local state change with no round trip: the lens moves on pointer-down and the
 * panel is there on the same frame. The URL follows along (`?tab=financials`)
 * through `replaceState`, so a tab can be linked or reloaded without each
 * switch becoming a history entry the Back button has to walk through.
 *
 * A tab mounts the first time it is shown and then stays mounted. Mounting
 * everything up front would build the Overview's charts inside a hidden box,
 * where they measure zero width; mounting on every switch would throw away
 * scroll position and replay entrance motion.
 */
export function StockTabs({
  tabs,
  initial,
}: {
  tabs: StockTab[];
  initial: string;
}) {
  const first = tabs.some((tab) => tab.key === initial) ? initial : tabs[0].key;
  const [active, setActive] = useState(first);
  const strip = useRef<HTMLDivElement>(null);
  const [visited, setVisited] = useState<Set<string>>(() => new Set([first]));
  const [openedWith, setOpenedWith] = useState<Record<string, string>>({});

  // A deep link (?tab=documents) opens with its tab in view, not past the edge.
  useEffect(() => {
    const box = strip.current;
    const tab = box?.querySelector<HTMLElement>("[aria-selected=true]");
    if (!box || !tab) return;
    // Only the strip moves, never the page.
    const offset = tab.getBoundingClientRect().left - box.getBoundingClientRect().left;
    box.scrollLeft += offset - (box.clientWidth - tab.offsetWidth) / 2;
  }, [active]);

  const select = (key: string, params: Record<string, string> = {}) => {
    setActive(key);
    setVisited((seen) => (seen.has(key) ? seen : new Set(seen).add(key)));
    try {
      const url = new URL(window.location.href);
      if (key === tabs[0].key) url.searchParams.delete("tab");
      else url.searchParams.set("tab", key);
      for (const [name, value] of Object.entries(params)) url.searchParams.set(name, value);
      window.history.replaceState(window.history.state, "", url);
    } catch {
      // A URL that cannot be rewritten only costs deep-linking, not the tab.
    }
  };

  const open = (key: string, params?: Record<string, string>) => {
    select(key, params);
    setOpenedWith(params ?? {});
    // After the sheet that asked has closed and handed focus back.
    window.setTimeout(() => strip.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 250);
  };

  return (
    <OpenTab.Provider value={open}>
    <OpenedWith.Provider value={openedWith}>
    <div className="space-y-4">
      {/* Scrolls inside itself when the strip is wider than the screen, and starts
          at the left; a centred flex box would spill off the left edge instead. */}
      <div ref={strip} className="overflow-x-auto overflow-y-hidden py-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        <SegmentedControl
          label="Stock sections"
          kind="tabs"
          size="md"
          idPrefix="stock"
          value={active}
          onChange={select}
          options={tabs.map((tab) => ({ value: tab.key, label: tab.label }))}
          className="mx-auto sm:mx-0"
        />
      </div>

      {tabs.map((tab) =>
        visited.has(tab.key) ? (
          <div
            key={tab.key}
            role="tabpanel"
            id={`stock-panel-${tab.key}`}
            aria-labelledby={`stock-tab-${tab.key}`}
            hidden={tab.key !== active}
            // Arriving content fades up; a quick settle so figures are never
            // withheld. Reduced motion collapses it through the global rule.
            className="space-y-4 data-[shown=true]:animate-rise"
            data-shown={tab.key === active}
          >
            {tab.content}
          </div>
        ) : null,
      )}
    </div>
    </OpenedWith.Provider>
    </OpenTab.Provider>
  );
}
