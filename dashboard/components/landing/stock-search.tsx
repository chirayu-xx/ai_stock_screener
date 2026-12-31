"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { SearchInput } from "@/components/filters/live-search";
import { SymbolText } from "@/components/symbol-text";
import { STOCK_NAMES_URL, findStocks, stockSignUpHref } from "@/lib/stock-names.mjs";

/**
 * The phone hero's search: a stock the visitor owns, then sign-up for that stock's page. The
 * names are a static file, asked for when the field is first touched, so the page loads without them.
 */
export function StockSearch({ className }: { className?: string }) {
  const router = useRouter();
  const [term, setTerm] = useState("");
  const [names, setNames] = useState<[string, string][] | null>(null);
  const [failed, setFailed] = useState(false);
  const asked = useRef(false);

  const load = () => {
    if (asked.current) return;
    asked.current = true;
    setFailed(false);
    fetch(STOCK_NAMES_URL)
      .then((response) => (response.ok ? response.json() : Promise.reject(new Error(`stock names: ${response.status}`))))
      .then(setNames)
      .catch(() => {
        asked.current = false; // the next key press asks again
        setFailed(true);
      });
  };

  const found = names ? findStocks(names, term) : [];
  const typed = term.trim() !== "";

  return (
    <form
      role="search"
      className={className}
      onFocus={load}
      onSubmit={(event) => {
        event.preventDefault();
        if (found[0]) router.push(stockSignUpHref(found[0].s));
      }}
    >
      <SearchInput
        value={term}
        onChange={(value) => {
          setTerm(value);
          load();
        }}
        label="Search a stock you own"
        placeholder="Search a stock you own"
        pending={typed && !names && !failed}
        className="[&_input]:h-12"
      />
      {typed ? (
        <div aria-live="polite">
          {found.length > 0 ? (
            <ul className="panel mt-2 divide-y">
              {found.map((stock) => (
                <li key={stock.s}>
                  <Link
                    href={stockSignUpHref(stock.s)}
                    prefetch={false}
                    className="flex min-h-12 items-center justify-between gap-3 px-4 py-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
                  >
                    <span className="truncate text-sm font-medium">{stock.c}</span>
                    <span className="shrink-0 font-mono text-xs text-muted-foreground"><SymbolText symbol={stock.s} /></span>
                  </Link>
                </li>
              ))}
            </ul>
          ) : names ? (
            <p className="mt-2 text-sm text-muted-foreground">No NSE or BSE company matches. US stocks are searchable once you sign in.</p>
          ) : failed ? (
            <p className="mt-2 text-sm text-muted-foreground">The company list did not load. Check your connection and type again.</p>
          ) : null}
        </div>
      ) : null}
    </form>
  );
}
