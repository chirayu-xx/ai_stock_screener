/**
 * Who may see a page served as a static file (the browser shell,
 * components/browser-shell.tsx) or read the objects it shows (lib/object-gate.mjs),
 * from the session token's claims. The same rule as the proxy's redirect and
 * requireAccess() (lib/auth.ts), which a static page never reaches: no session goes
 * to /login, an over-age one to /login with `session_expired`, a lapsed plan to
 * /pricing. A token with no plan claim predates the access hook; the shell
 * refreshes it once and refuses it after that.
 */

import { authCookieNames } from "./auth-cookies.mjs";
import { accessFromClaims, isEntitled } from "./billing.mjs";
import { isSessionExpired } from "./session-policy.mjs";

/**
 * A session token's payload, read without verifying it: what the browser shell decides its
 * first frame from, before the verified claims arrive. Never a gate for data -- every read is
 * checked where the data is -- so a forged token only draws an empty frame. Null when unreadable.
 * @param {string | null | undefined} token
 * @returns {Record<string, unknown> | null}
 */
export function tokenClaims(token) {
  const part = typeof token === "string" ? token.split(".")[1] : undefined;
  if (!part) return null;
  try {
    const claims = JSON.parse(base64UrlText(part));
    return claims && typeof claims === "object" ? claims : null;
  } catch {
    return null;
  }
}

const base64UrlText = (text) => {
  const base64 = text.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(text.length / 4) * 4, "=");
  return new TextDecoder().decode(Uint8Array.from(atob(base64), (c) => c.charCodeAt(0)));
};

/**
 * The access token in Supabase's session cookie, read from a Cookie header or `document.cookie`:
 * one cookie or its .0, .1 ... chunks joined, `base64-` and base64url JSON (@supabase/ssr), or
 * the older URI-encoded JSON. Unverified, like tokenClaims. Null when absent or unreadable.
 * @param {string | null | undefined} cookie
 */
export function sessionToken(cookie) {
  const jar = new Map();
  for (const part of (cookie ?? "").split(";")) {
    const at = part.indexOf("=");
    if (at > 0) jar.set(part.slice(0, at).trim(), part.slice(at + 1).trim());
  }
  const key = authCookieNames(cookie ?? "")[0]?.replace(/\.\d+$/, "");
  if (!key) return null;
  let value = jar.get(key) ?? "";
  for (let i = 0; !jar.has(key) && jar.has(`${key}.${i}`); i += 1) value += jar.get(`${key}.${i}`);
  try {
    const json = value.startsWith("base64-") ? base64UrlText(value.slice(7)) : decodeURIComponent(value);
    const token = JSON.parse(json)?.access_token;
    return typeof token === "string" ? token : null;
  } catch {
    return null;
  }
}

/** Where a viewer who already has the app's access goes instead of the landing page: /screener's own destination. */
export const APP_HOME = "/ind";

/**
 * The landing page's signed-in redirect: APP_HOME for a session shellAccess would let in, null
 * for anyone else (signed out, over-age, lapsed, a token from before the access hook), who sees
 * the landing page. Decided from the unverified cookie, as the shell's first frame is: a forged
 * token only reaches the shell, which verifies it and sends it to sign-in.
 * @param {string | null | undefined} cookie
 */
export function landingRedirect(cookie, nowSeconds = Date.now() / 1000) {
  const claims = tokenClaims(sessionToken(cookie));
  return claims && shellAccess(claims, "/", nowSeconds).kind === "viewer" ? APP_HOME : null;
}

/** The login page, keeping the destination as the proxy does. */
export function loginPath(next, expired = false) {
  const query = new URLSearchParams({ next });
  if (expired) query.set("error", "session_expired");
  return `/login?${query}`;
}

/**
 * @param {Record<string, unknown> | null | undefined} claims a verified (or, in the browser, the session's) token payload
 * @param {string} path the page asked for, path and query
 * @returns {{ kind: "viewer", viewer: { id: string, email: string, role: "admin" | "viewer", access: ReturnType<typeof accessFromClaims> } }
 *   | { kind: "redirect", to: string, signOut?: boolean } | { kind: "legacy" }}
 */
export function shellAccess(claims, path, nowSeconds = Date.now() / 1000) {
  const email = typeof claims?.email === "string" ? claims.email.trim() : "";
  if (!claims?.sub || !email) return { kind: "redirect", to: loginPath(path) };
  if (isSessionExpired(claims, nowSeconds)) return { kind: "redirect", to: loginPath(path, true), signOut: true };
  const access = accessFromClaims(claims, nowSeconds);
  if (access.kind === "legacy") return { kind: "legacy" };
  if (!isEntitled(access)) return { kind: "redirect", to: "/pricing?lapsed=1" };
  const role = access.kind === "admin" ? "admin" : "viewer";
  return { kind: "viewer", viewer: { id: String(claims.sub), email, role, access } };
}
