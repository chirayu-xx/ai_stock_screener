import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { AdminView } from "@/components/admin/admin-view";
import { adminContext, loadUsers } from "@/lib/admin";
import { asFilter, filterRows } from "@/lib/admin.mjs";
import { getTrialDays } from "@/lib/trial-days";
import { getSession } from "@/lib/auth";

export const metadata: Metadata = { title: "Admin" };
export const dynamic = "force-dynamic";

export default async function AdminPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  // Checked on every request from the verified token; anyone else is sent away before any data is read.
  const ctx = await adminContext();
  if (!ctx) redirect((await getSession()) ? "/screener" : "/login");

  const params = await searchParams;
  const q = typeof params.q === "string" ? params.q.slice(0, 120) : "";
  const status = asFilter(typeof params.status === "string" ? params.status : "all");
  const all = await loadUsers(ctx.db).catch(() => null);
  if (!all) return <p role="alert" className="panel p-4 text-sm text-destructive">The users could not be read. Check the Supabase service key and try again.</p>;
  const rows = filterRows(all, { q, status });
  // filterRows' default leaves out addresses never confirmed, so they are not counted as users.
  return <AdminView rows={rows} total={filterRows(all).length} q={q} status={status} adminId={ctx.viewer.id} razorpayKeyId={process.env.RAZORPAY_KEY_ID ?? ""} trialDays={await getTrialDays()} now={new Date().valueOf()} />;
}
