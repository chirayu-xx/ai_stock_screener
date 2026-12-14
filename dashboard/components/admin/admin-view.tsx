"use client";

import Link from "next/link";
import { Fragment, useActionState, useRef, useState, useTransition } from "react";
import { flushSync } from "react-dom";
import { ChevronLeft, ExternalLink, Loader2, Search, UserPlus } from "lucide-react";

import {
  changeTrial, deleteUser, inviteUser, previewRefund, refundAndEndAccess, renameUser, setComplimentary, undoTrialDenial,
  type AdminState, type RefundPreview,
} from "@/app/admin/actions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  FILTERS, STATE_LABEL, dateAxis, lastSeen, razorpayLinkLabel, razorpayUrl, relDays, rowState, selectedRow, stepSelection,
} from "@/lib/admin.mjs";
import { formatDate } from "@/lib/format";
import { NAME_MAX } from "@/lib/display-name.mjs";
import { cn } from "@/lib/utils";
import type { AdminRow } from "@/lib/admin";

const IDLE: AdminState = { status: "idle" };

const FILTER_LABEL: Record<string, string> = {
  all: "All users", trialing: "Trialing", active: "Active", past_due: "Past due", cancelled: "Cancelled", refunded: "Refunded", expired: "Expired",
  denied: "Trial denied", complimentary: "Complimentary", admin: "Admins", none: "No plan", unconfirmed: "Not confirmed",
};

/** Ink for a status mark and for the date axis tones lib/admin.mjs names. */
const TONE: Record<string, string> = {
  trialing: "text-brand", active: "text-positive", past_due: "text-destructive", cancelled: "text-caution", refunded: "text-muted-foreground",
  expired: "text-muted-foreground", none: "text-muted-foreground", unconfirmed: "text-muted-foreground",
  muted: "text-muted-foreground", brand: "text-brand", caution: "text-caution", positive: "text-positive", negative: "text-destructive",
};

function Result({ state }: { state: AdminState }) {
  if (state.status === "idle" || !state.message) return null;
  return (
    <p role={state.status === "error" ? "alert" : "status"} className={state.status === "error" ? "text-sm text-destructive" : "text-sm text-positive"}>
      {state.message}
    </p>
  );
}

function Submit({ pending, disabled = false, children, variant = "default" }: { pending: boolean; disabled?: boolean; children: React.ReactNode; variant?: "default" | "destructive" | "outline" }) {
  return (
    <Button type="submit" size="sm" variant={variant} disabled={pending || disabled}>
      {pending ? <Loader2 className="size-3.5 animate-spin" aria-hidden /> : null}
      {children}
    </Button>
  );
}

function Invite() {
  const [state, action, pending] = useActionState(inviteUser, IDLE);
  return (
    <form action={action} className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
      <label htmlFor="invite-email" className="sr-only">Invite a user</label>
      <Input key={state.status === "done" ? state.message : "new"} id="invite-email" name="email" type="email" required placeholder="name@example.com" autoComplete="off" className="h-9 min-w-0 flex-1 sm:w-64" />
      <Button type="submit" size="sm" className="h-9" disabled={pending}>
        {pending ? <Loader2 className="size-3.5 animate-spin" aria-hidden /> : <UserPlus className="size-3.5" aria-hidden />}
        Send invite
      </Button>
      <div className="basis-full empty:hidden"><Result state={state} /></div>
    </form>
  );
}

function State({ row }: { row: AdminRow }) {
  const state = rowState(row);
  return (
    <span className={cn("inline-flex items-center gap-1.5 whitespace-nowrap font-medium", TONE[state])}>
      <span aria-hidden className={cn("size-1.5 shrink-0 rounded-full", state === "unconfirmed" ? "ring-1 ring-current ring-inset" : "bg-current")} />
      {STATE_LABEL[state]}
    </span>
  );
}

function Manage({ row, adminId, razorpayKeyId, trialDays }: { row: AdminRow; adminId: string; razorpayKeyId: string; trialDays: number }) {
  const [trial, trialAction, trialPending] = useActionState(changeTrial, IDLE);
  const [comp, compAction, compPending] = useActionState(setComplimentary, IDLE);
  const [undo, undoAction, undoPending] = useActionState(undoTrialDenial, IDLE);
  const [rename, renameAction, renamePending] = useActionState(renameUser, IDLE);
  const [del, deleteAction, deletePending] = useActionState(deleteUser, IDLE);
  const [refund, refundAction, refundPending] = useActionState(refundAndEndAccess, IDLE);
  const dialog = useRef<HTMLDialogElement>(null);
  const refundDialog = useRef<HTMLDialogElement>(null);
  const [typed, setTyped] = useState("");
  const [typedRefund, setTypedRefund] = useState("");
  const [preview, setPreview] = useState<RefundPreview | null>(null);
  const [loading, startLoading] = useTransition();
  const openRefund = () => {
    setPreview(null);
    setTypedRefund("");
    refundDialog.current?.showModal();
    startLoading(async () => setPreview(await previewRefund(row.id)));
  };
  const link = razorpayUrl(row.razorpay_subscription_id);
  const isAdminRow = row.role === "admin";
  const denied = row.guard?.result === "denied";

  return (
    <div className="grid gap-6 border-t p-5 text-sm md:grid-cols-2">
      <form action={renameAction} className="space-y-2">
        <input type="hidden" name="id" value={row.id} />
        <label htmlFor={`name-${row.id}`} className="font-medium">Display name</label>
        <div className="flex gap-2">
          <Input id={`name-${row.id}`} name="name" defaultValue={row.name} placeholder="No name" maxLength={NAME_MAX + 20} className="h-9 max-w-xs" />
          <Submit pending={renamePending} variant="outline">Save</Submit>
        </div>
        <Result state={rename} />
      </form>

      <form action={trialAction} className="space-y-2">
        <input type="hidden" name="id" value={row.id} />
        <label htmlFor={`days-${row.id}`} className="font-medium">Trial</label>
        <div className="flex flex-wrap items-center gap-2">
          <Input id={`days-${row.id}`} name="days" type="number" min={1} max={365} defaultValue={7} className="h-9 w-20" aria-label="Days" />
          <span className="text-muted-foreground">days</span>
          <Button type="submit" name="mode" value="extend" size="sm" variant="outline" disabled={trialPending}>Extend</Button>
          <Button type="submit" name="mode" value="restart" size="sm" variant="outline" disabled={trialPending}>Restart</Button>
        </div>
        <Result state={trial} />
      </form>

      <div className="space-y-2">
        <p className="font-medium">Complimentary access</p>
        {isAdminRow ? (
          <p className="text-muted-foreground">Admin · changed in SQL</p>
        ) : (
          <form action={compAction}>
            <input type="hidden" name="id" value={row.id} />
            <input type="hidden" name="grant" value={row.complimentary ? "0" : "1"} />
            <Submit pending={compPending} variant="outline">{row.complimentary ? "Remove access" : "Give access"}</Submit>
          </form>
        )}
        <Result state={comp} />
      </div>

      {denied || undo.status !== "idle" ? (
        <div className="space-y-2">
          <p className="font-medium">Trial guard</p>
          {denied ? (
            <form action={undoAction}>
              <input type="hidden" name="id" value={row.id} />
              <Submit pending={undoPending} variant="outline">Undo denial ({trialDays}-day trial)</Submit>
            </form>
          ) : null}
          <Result state={undo} />
        </div>
      ) : null}

      <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-4 md:col-span-2">
        {link ? (
          <a href={link} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1.5 underline-offset-2 hover:underline">
            {razorpayLinkLabel(razorpayKeyId)} <ExternalLink className="size-3.5" aria-hidden />
          </a>
        ) : (
          <span className="text-muted-foreground">No Razorpay subscription</span>
        )}
        {row.id === adminId || isAdminRow ? (
          <span className="text-muted-foreground">{row.id === adminId ? "This is you." : "Admins are removed in SQL."}</span>
        ) : (
          <div className="flex flex-wrap gap-2">
            {row.razorpay_subscription_id ? (
              <>
                <Button type="button" size="sm" variant="destructive" onClick={openRefund}>Refund &amp; end access</Button>
                <dialog ref={refundDialog} aria-labelledby={`refund-${row.id}`} className="m-auto w-[min(26rem,calc(100vw-2rem))] rounded-lg border bg-card p-5 text-foreground shadow-lg backdrop:bg-black/40">
                  <form action={refundAction} className="space-y-3">
                    <input type="hidden" name="id" value={row.id} />
                    <input type="hidden" name="payment" value={preview?.ok ? preview.paymentId : ""} />
                    <h3 id={`refund-${row.id}`} className="text-base font-semibold">Refund {row.email} and end access?</h3>
                    {loading || !preview ? (
                      <p className="text-muted-foreground">Reading the latest payment from Razorpay…</p>
                    ) : preview.ok ? (
                      <p>
                        Refunds payment <span className="font-mono">{preview.paymentId}</span> of{" "}
                        <strong>{preview.currency} {(preview.paise / 100).toFixed(2)}</strong> taken {formatDate(preview.at)}
                        {preview.refundablePaise === 0 ? " (already refunded: only the cancel and the access end are repeated)" : preview.refundablePaise < preview.paise ? ` (${(preview.refundablePaise / 100).toFixed(2)} still refundable)` : ""}.
                        Then cancels the subscription at once and ends access now. Real money if the keys are live.
                      </p>
                    ) : (
                      <p role="alert" className="text-destructive">{preview.message}</p>
                    )}
                    <label htmlFor={`refund-confirm-${row.id}`} className="block">Type the address to confirm</label>
                    <Input id={`refund-confirm-${row.id}`} name="confirm" value={typedRefund} onChange={(event) => setTypedRefund(event.target.value)} autoComplete="off" placeholder={row.email} className="h-9" />
                    <Result state={refund} />
                    <div className="flex justify-end gap-2">
                      <Button type="button" size="sm" variant="outline" onClick={() => refundDialog.current?.close()}>Close</Button>
                      <Submit pending={refundPending} disabled={!preview?.ok || typedRefund.trim().toLowerCase() !== row.email || refund.status === "done"} variant="destructive">Refund &amp; end access</Submit>
                    </div>
                  </form>
                </dialog>
              </>
            ) : null}
            <Button type="button" size="sm" variant="destructive" onClick={() => dialog.current?.showModal()}>Delete user</Button>
            <dialog ref={dialog} aria-labelledby={`del-${row.id}`} className="m-auto w-[min(26rem,calc(100vw-2rem))] rounded-lg border bg-card p-5 text-foreground shadow-lg backdrop:bg-black/40">
              <form action={deleteAction} className="space-y-3">
                <input type="hidden" name="id" value={row.id} />
                <h3 id={`del-${row.id}`} className="text-base font-semibold">Delete {row.email}?</h3>
                <p className="text-muted-foreground">
                  This removes the account for good.
                  {row.razorpay_subscription_id && !["cancelled", "refunded", "expired"].includes(row.status ?? "")
                    ? " Its live Razorpay subscription is cancelled first, in the same step; refunds stay in Razorpay."
                    : ""}
                </p>
                <label htmlFor={`confirm-${row.id}`} className="block">Type the address to confirm</label>
                <Input id={`confirm-${row.id}`} name="confirm" value={typed} onChange={(event) => setTyped(event.target.value)} autoComplete="off" placeholder={row.email} className="h-9" />
                <Result state={del} />
                <div className="flex justify-end gap-2">
                  <Button type="button" size="sm" variant="outline" onClick={() => dialog.current?.close()}>Close</Button>
                  <Submit pending={deletePending} disabled={typed.trim().toLowerCase() !== row.email} variant="destructive">Delete user</Submit>
                </div>
              </form>
            </dialog>
          </div>
        )}
      </div>
    </div>
  );
}

const when = (value: string | null) => (value ? formatDate(value) : "–");
const dayMonth = (value: string) => formatDate(value).replace(/ \d{4}$/, "");

/** The person's dates on one axis, today marked. The facts below repeat every date, so it is hidden from screen readers. */
function DateAxis({ row, now }: { row: AdminRow; now: number }) {
  const axis = dateAxis(row, now);
  return (
    <div aria-hidden className="relative mx-5 mt-4 h-28">
      <span className="absolute inset-x-0 top-8 h-px bg-border-strong" />
      {axis.window ? (
        <span className={cn("absolute top-[calc(2rem-1px)] h-[3px] rounded-full bg-current opacity-55", TONE[axis.window.tone])} style={{ left: `${axis.window.from}%`, width: `${axis.window.to - axis.window.from}%` }} />
      ) : null}
      <span className="absolute top-5 h-6 w-px bg-foreground" style={{ left: `${axis.today}%` }} />
      <span className="absolute top-0 -translate-x-1/2 text-micro font-medium" style={{ left: `${axis.todayLabel}%` }}>Today</span>
      {axis.marks.map((mark) => (
        <Fragment key={mark.key}>
          <span className={cn("absolute top-[calc(2rem-4px)] -ml-[4.5px] size-[9px] rounded-full bg-card ring-2 ring-current ring-inset", TONE[mark.tone])} style={{ left: `${mark.x}%` }} />
          <span
            className={cn("absolute whitespace-nowrap text-micro", mark.align === "start" ? "text-left" : mark.align === "end" ? "-translate-x-full text-right" : "-translate-x-1/2 text-center")}
            style={{ left: `${mark.x}%`, top: mark.lane ? "4.85rem" : "2.6rem" }}
          >
            <span className="block font-medium text-muted-foreground">{mark.label}</span>
            <span className="tabular">{dayMonth(mark.at)}</span>
          </span>
        </Fragment>
      ))}
    </div>
  );
}

function Dated({ value, now, className }: { value: string | null; now: number; className?: string }) {
  if (!value) return <>–</>;
  return <><span className={className}>{formatDate(value)}</span> <span className="text-xs text-muted-foreground">{relDays(value, now)}</span></>;
}

function Detail({ row, now, onBack, ...manage }: { row: AdminRow; now: number; onBack: () => void; adminId: string; razorpayKeyId: string; trialDays: number }) {
  const denied = row.guard?.result === "denied";
  const facts: [string, React.ReactNode][] = [
    ["Plan", row.plan_claim],
    ["Status", <State key="s" row={row} />],
    ["Signed up", when(row.created_at)],
    ["Last sign-in", row.last_sign_in_at ? formatDate(row.last_sign_in_at) : "Never"],
    ["Trial ends", <Dated key="t" value={row.trial_ends_at} now={now} />],
    row.access_until
      ? ["Access until", <Dated key="n" value={row.access_until} now={now} />]
      : ["Next charge", <Dated key="n" value={row.next_charge} now={now} className={row.status === "past_due" ? "text-destructive" : ""} />],
    ["Trial guard", <span key="g" className={denied ? "text-destructive" : ""}>{row.guard ? `${denied ? "Denied" : "Granted"}${row.guard.reason ? ` · ${row.guard.reason}` : ""}` : "–"}</span>],
    ["Complimentary", row.role === "admin" ? "Admin" : row.complimentary ? "Yes" : "No"],
    ["Razorpay", row.razorpay_subscription_id ?? "–"],
  ];
  return (
    <>
      <Button type="button" variant="ghost" size="sm" className="mx-3 mt-3 lg:hidden" onClick={onBack}>
        <ChevronLeft aria-hidden /> Users
      </Button>
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2 px-5 pt-5">
        <div className="min-w-0">
          <h2 id="admin-detail" className="text-heading break-all">{row.email}</h2>
          {row.name ? <p className="text-sm text-muted-foreground">{row.name}</p> : null}
        </div>
        <div className="flex items-center gap-3 text-sm"><State row={row} /><span className="text-muted-foreground">{row.plan_claim}</span></div>
      </div>
      <DateAxis row={row} now={now} />
      <dl className="grid grid-cols-2 gap-x-6 sm:grid-cols-4 gap-y-4 border-t p-5">
        {facts.map(([term, value]) => (
          <div key={term} className={cn("min-w-0", term === "Razorpay" && "col-span-full")}>
            <dt className="text-xs text-muted-foreground">{term}</dt>
            <dd className="tabular mt-0.5 text-sm break-words">{value}</dd>
          </div>
        ))}
      </dl>
      <Manage key={row.id} row={row} {...manage} />
    </>
  );
}

/** Two panes from lg up; below that, one at a time: the list, or the person picked from it. */
export function AdminView({ rows, total, q, status, adminId, razorpayKeyId, trialDays, now, initialOpen = null }: {
  rows: AdminRow[]; total: number; q: string; status: string; adminId: string; razorpayKeyId: string; trialDays: number; now: number; initialOpen?: string | null;
}) {
  const [picked, setPicked] = useState<string | null>(initialOpen);
  const [view, setView] = useState<"list" | "detail">(initialOpen ? "detail" : "list");
  const list = useRef<HTMLUListElement>(null);
  const detail = useRef<HTMLElement>(null);
  const current = selectedRow(rows, picked);
  const narrow = () => !window.matchMedia("(min-width: 64rem)").matches;
  const focusItem = (id: string) => list.current?.querySelector<HTMLButtonElement>(`[data-id="${id}"]`)?.focus();

  // flushSync: the pane must be shown before it can be scrolled to or focused.
  const pick = (id: string) => {
    flushSync(() => { setPicked(id); setView("detail"); });
    if (narrow()) detail.current?.scrollIntoView({ block: "start" });
  };
  const back = () => {
    flushSync(() => setView("list"));
    if (current) focusItem(current.id);
  };
  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    const next = stepSelection(rows.map((row) => row.id), current?.id ?? null, event.key === "ArrowDown" ? 1 : -1);
    if (!next) return;
    setPicked(next);
    focusItem(next);
  };

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-x-8 gap-y-4">
        <div>
          <p className="mb-2 text-sm"><Link href="/admin/plans" className="underline underline-offset-2 hover:text-foreground">Plans and prices</Link></p>
          <div className="flex items-baseline gap-3">
            <h1 className="text-title font-semibold tracking-tight">Users</h1>
            <span className="tabular text-sm text-muted-foreground">{rows.length === total ? `${total} users` : `${rows.length} of ${total} users`}</span>
          </div>
        </div>
        <Invite />
      </header>

      <div className="grid items-start gap-4 lg:grid-cols-[minmax(16rem,20rem)_minmax(0,1fr)]">
        <aside aria-label="Users" className={cn("panel flex min-w-0 flex-col overflow-hidden lg:sticky lg:top-4 lg:max-h-[calc(100dvh-2rem)]", view === "detail" && "max-lg:hidden")}>
          <form method="get" role="search" className="grid gap-2 border-b p-3">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-muted-foreground" aria-hidden />
              <Input name="q" defaultValue={q} placeholder="Search email or name" aria-label="Search by email or name" className="h-9 pl-8" />
            </div>
            <div className="flex gap-2">
              <select name="status" defaultValue={status} aria-label="Filter by status" className="h-9 min-w-0 flex-1 rounded-md border bg-card px-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                {FILTERS.map((f: string) => <option key={f} value={f}>{FILTER_LABEL[f]}</option>)}
              </select>
              <Button type="submit" size="sm" className="h-9">Apply</Button>
            </div>
          </form>
          {rows.length ? (
            <ul ref={list} onKeyDown={onKeyDown} className="min-h-0 flex-1 overflow-y-auto p-1.5">
              {rows.map((row) => (
                <li key={row.id}>
                  <button
                    type="button"
                    data-id={row.id}
                    aria-current={row.id === current?.id ? "true" : undefined}
                    onClick={() => pick(row.id)}
                    className="grid w-full min-w-0 gap-0.5 rounded-row px-2.5 py-2 text-left outline-none transition-colors duration-(--duration-fast) hover:bg-(--control) focus-visible:ring-3 focus-visible:ring-ring/50 aria-[current=true]:bg-(--lens) aria-[current=true]:shadow-(--lens-shadow)"
                  >
                    <span className="truncate text-sm font-medium">{row.email}</span>
                    <span className="flex min-w-0 items-center gap-2 text-xs text-muted-foreground">
                      <State row={row} />
                      <span className="truncate">{row.plan_claim} · {lastSeen(row, now)}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <div className="grid justify-items-center gap-3 px-4 py-8 text-center text-sm text-muted-foreground">
              <p>No user matches.</p>
              <a href="?" className="underline underline-offset-2 hover:text-foreground">Show all users</a>
            </div>
          )}
        </aside>

        {current ? (
          <section ref={detail} aria-labelledby="admin-detail" className={cn("panel min-w-0 scroll-mt-4", view === "list" && "max-lg:hidden")}>
            <Detail row={current} now={now} onBack={back} adminId={adminId} razorpayKeyId={razorpayKeyId} trialDays={trialDays} />
          </section>
        ) : null}
      </div>
    </div>
  );
}
