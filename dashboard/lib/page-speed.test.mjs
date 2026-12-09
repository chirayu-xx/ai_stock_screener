// The 2 s page rule's guards (CLAUDE.md, "Every page readable in under 2 s"). Each failure
// message says what to do.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";

import { SERVER_RENDERED_PAGES, speedViolations } from "./page-speed.mjs";

const app = new URL("../app/", import.meta.url);
const source = (file) => readFileSync(new URL(file, app), "utf8");
const pageFiles = readdirSync(app, { recursive: true })
  .map((file) => String(file).replaceAll("\\", "/"))
  .filter((file) => file.endsWith("page.tsx"));

test("no page breaks the 2 s rule", () => {
  assert.deepEqual(speedViolations(pageFiles, source), []);
});

test("a new server-rendered page, a page that moved, and a static page without force-static are named", () => {
  const files = [
    ...SERVER_RENDERED_PAGES.filter((page) => page !== "(app)/[market]/watchlists").map((page) => `${page}/page.tsx`),
    "(app)/[market]/brand-new/page.tsx",
    "(static)/[market]/flows/page.tsx",
    "(static)/[market]/page.tsx",
  ];
  const read = (file) => (file.includes("flows") ? 'export const dynamic = "force-static";' : "export default Page;");
  const found = speedViolations(files, read);
  assert.equal(found.length, 3);
  assert.match(found[0], /^\(app\)\/\[market\]\/brand-new renders on the server/);
  assert.match(found[1], /^\(app\)\/\[market\]\/watchlists is no longer server-rendered/);
  assert.match(found[2], /^\(static\)\/\[market\] must export dynamic/);
});

// 9 Dec 2026: without these every load asked again for ~25 hashed scripts (4-6 s on a slow link)
// and a new isolate evaluated the whole Next server before answering a static page.
test("hashed build output is cached for good", () => {
  const headers = readFileSync(new URL("../public/_headers", import.meta.url), "utf8");
  assert.match(headers, /^\/_next\/static\/\*\n\s+Cache-Control: public,max-age=31536000,immutable$/m);
});

test("the Worker entry loads the Next server only when a request needs it", () => {
  const entry = readFileSync(new URL("../worker.mjs", import.meta.url), "utf8");
  assert.doesNotMatch(entry, /^(import|export)[^\n]*\.open-next\/worker\.js/m);
  assert.match(entry, /import\("\.\/\.open-next\/worker\.js"\)/);
});
