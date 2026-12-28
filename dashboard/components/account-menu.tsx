"use client";

import Link from "next/link";
import { Activity, LogOut, UserRound } from "lucide-react";

import { signOut } from "@/components/sign-out-form";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

/**
 * The account's initials, opening who is signed in, the way to /account and Sign out by name. Sign
 * out was an unlabelled icon beside the initials, one stray click from ending the session.
 * Shown at every width: on a phone it is the only way to /account, and an admin's to Run health
 * (`healthHref`), which the header has room for from `sm` up.
 */
export function AccountMenu({ email, healthHref }: { email: string; healthHref: string | null }) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label={`Account: ${email}`}
        title={email}
        className="flex size-9 shrink-0 items-center justify-center rounded-full bg-muted text-[0.625rem] font-semibold tracking-[0.02em] text-muted-foreground ring-1 ring-border hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:ml-1 sm:size-7"
      >
        {email.slice(0, 2).toUpperCase()}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-60">
        <DropdownMenuGroup>
          <DropdownMenuLabel className="truncate px-2.5">{email}</DropdownMenuLabel>
          <DropdownMenuItem render={<Link prefetch={false} href="/account" />}>
            <UserRound aria-hidden />
            Account
          </DropdownMenuItem>
          {healthHref ? (
            <DropdownMenuItem className="sm:hidden" render={<Link prefetch={false} href={healthHref} />}>
              <Activity aria-hidden />
              Run health
            </DropdownMenuItem>
          ) : null}
        </DropdownMenuGroup>
        <DropdownMenuSeparator />
        <DropdownMenuItem onClick={() => void signOut()}>
          <LogOut aria-hidden />
          Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
