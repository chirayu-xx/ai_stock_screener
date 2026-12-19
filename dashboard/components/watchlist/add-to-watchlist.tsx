"use client";

import { useState, useTransition } from "react";

import { useMarket } from "@/components/market-provider";
import { BookmarkCheck, BookmarkPlus, Loader2 } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import { createClient } from "@/lib/supabase/client";
import { readWatchlistMembership, readWatchlists } from "@/lib/watchlist-reads";
import { addSymbol, createList, quickAddToWatchlist, removeSymbol } from "@/lib/watchlist-writes";
import { WATCHLIST_MAX_LISTS, type Watchlist } from "@/lib/types";

/**
 * Put a symbol on one or more lists, from the stock page.
 *
 * Checkboxes rather than an "add" button, because membership is the state being
 * edited and a symbol can be on several lists at once. Unchecking removes, so
 * the control is symmetric and the reader does not have to go to the watchlist
 * page to undo an add.
 *
 * The list of lists is passed in: the page already reads it to render this
 * component's initial checked state. Writes go from the browser under RLS (the
 * stock page is static and cannot call a server action), and a change that adds a
 * list reads the lists again.
 */
export function AddToWatchlist({
  symbol,
  lists,
  memberOf,
}: {
  symbol: string;
  lists: Watchlist[];
  /** Ids of the lists that already contain this symbol. */
  memberOf: string[];
}) {
  const market = useMarket();
  const [pending, startTransition] = useTransition();
  const [creating, setCreating] = useState(false);
  const [draft, setDraft] = useState("");

  // The database is the source of truth; this mirrors it so a checkbox responds
  // to the click rather than to the round trip. Reconciled by `reload`.
  const [checked, setChecked] = useState<Set<string>>(new Set(memberOf));
  const [shown, setShown] = useState(lists);
  const reload = async () => {
    const db = createClient();
    const [fresh, member] = await Promise.all([readWatchlists(db, market.code), readWatchlistMembership(db, market.code, symbol)]);
    setShown(fresh);
    setChecked(new Set(member));
  };

  const toggle = (list: Watchlist) => {
    const isMember = checked.has(list.id);
    // Optimistic, then reverted on failure. The alternative -- waiting for the
    // server -- makes a checkbox feel broken at ~200ms of latency.
    setChecked((current) => {
      const next = new Set(current);
      if (isMember) next.delete(list.id);
      else next.add(list.id);
      return next;
    });

    startTransition(async () => {
      const db = createClient();
      const result = await (isMember ? removeSymbol(db, list.id, symbol) : addSymbol(db, list.id, symbol));

      if (!result.ok) {
        setChecked((current) => {
          const next = new Set(current);
          if (isMember) next.add(list.id);
          else next.delete(list.id);
          return next;
        });
        toast.error(result.error);
      }
    });
  };

  const quickAdd = () =>
    startTransition(async () => {
      const result = await quickAddToWatchlist(createClient(), market.code, symbol);
      if (!result.ok) {
        toast.error(result.error);
        return;
      }
      await reload();
    });

  const submitCreate = () => {
    const name = draft.trim();
    if (!name) return;
    startTransition(async () => {
      const result = await createList(createClient(), market, name);
      if (!result.ok) {
        toast.error(result.error);
        return;
      }
      setDraft("");
      setCreating(false);
      toast.success(`Created “${name}”`, {
        description: `Tick it to add ${symbol}.`,
      });
      await reload();
    });
  };

  const count = checked.size;

  return (
    <Popover>
      <PopoverTrigger
        render={
          <Button
            variant="outline"
            className="gap-1.5 max-sm:size-9 max-sm:px-0"
            aria-label={count ? `On ${count} list${count > 1 ? "s" : ""}` : "Watch"}
          />
        }
      >
        {pending ? (
          <Loader2 className="size-3.5 animate-spin" aria-hidden />
        ) : count ? (
          <BookmarkCheck className="size-3.5" aria-hidden />
        ) : (
          <BookmarkPlus className="size-3.5" aria-hidden />
        )}
        <span className="max-sm:sr-only">{count ? `On ${count} list${count > 1 ? "s" : ""}` : "Watch"}</span>
      </PopoverTrigger>

      <PopoverContent align="end" className="w-72">
        <div className="space-y-3">
          <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Watchlists
          </p>

          {shown.length ? (
            <div className="max-h-56 space-y-1.5 overflow-y-auto pr-1">
              {shown.map((list) => (
                <div key={list.id} className="flex items-center gap-2">
                  <Checkbox
                    id={`watch-${list.id}`}
                    checked={checked.has(list.id)}
                    onCheckedChange={() => toggle(list)}
                  />
                  <Label
                    htmlFor={`watch-${list.id}`}
                    className="flex min-w-0 flex-1 cursor-pointer items-baseline gap-1.5 text-sm font-normal"
                  >
                    <span className="truncate">{list.name}</span>
                    <span className="tabular ml-auto shrink-0 font-mono text-[11px] text-muted-foreground">
                      {list.symbols.length}
                    </span>
                  </Label>
                </div>
              ))}
            </div>
          ) : (
            // No list to tick yet: one tap makes the first and puts the stock on it,
            // as the home page's quick watch does, rather than asking for a name first.
            <Button className="w-full gap-1.5" disabled={pending} onClick={quickAdd}>
              <BookmarkPlus className="size-3.5" aria-hidden />
              Add {symbol} to a watchlist
            </Button>
          )}

          {creating ? (
            <div className="flex items-center gap-1">
              <Input
                autoFocus
                value={draft}
                maxLength={60}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    event.preventDefault();
                    submitCreate();
                  }
                  if (event.key === "Escape") {
                    setCreating(false);
                    setDraft("");
                  }
                }}
                placeholder="Name the list…"
                aria-label="Name for the new watchlist"
                className="h-8 text-xs"
              />
              <Button
                variant="outline"
                className="h-8 px-2.5 text-xs"
                disabled={pending || !draft.trim()}
                onClick={submitCreate}
              >
                Add
              </Button>
            </div>
          ) : shown.length < WATCHLIST_MAX_LISTS ? (
            <Button
              variant="ghost"
              className="h-8 w-full justify-start gap-1.5 px-2 text-xs"
              onClick={() => setCreating(true)}
            >
              <BookmarkPlus className="size-3.5" aria-hidden />
              New list
            </Button>
          ) : null}
        </div>
      </PopoverContent>
    </Popover>
  );
}
