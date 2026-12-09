/**
 * Every page readable in under 2 s (owner, CLAUDE.md). A page the Worker's Next server renders
 * costs 60-600 ms of CPU and was readable only after 3-9 s (9 Dec 2026, signed in, India); a
 * static shell under app/(static) that reads its data in the browser was readable in under 2 s
 * (docs/static_pages_plan.md). These are the signed-in pages still rendered on the server. The
 * list only shrinks: a new page is a static shell, and a page that moves leaves the list
 * (lib/page-speed.test.mjs fails otherwise).
 */
export const SERVER_RENDERED_PAGES = [
  "(app)/[market]/(market)/breadth",
  "(app)/[market]/(market)/indices",
  "(app)/[market]/(market)/indices/[index]",
  "(app)/[market]/(market)/market",
  "(app)/[market]/(market)/sectors",
  "(app)/[market]/(market)/sectors/[sector]",
  "(app)/[market]/(tools)/concalls",
  "(app)/[market]/(tools)/ipos",
  "(app)/[market]/(tools)/ipos/[symbol]",
  "(app)/[market]/(tools)/results",
  "(app)/[market]/(tools)/results/analysis",
  "(app)/[market]/(tools)/returns",
  "(app)/[market]/health",
  "(app)/[market]/movers",
  "(app)/[market]/notifications",
  "(app)/[market]/screener",
  "(app)/[market]/stocks/[symbol]",
  "(app)/[market]/watchlists",
];

/**
 * The directories, relative to app/, that hold a page.tsx under a top-level route group.
 *
 * @param {string[]} pageFiles page.tsx paths relative to app/, "/"-separated
 * @param {string} group e.g. "(app)"
 */
export function pagesIn(pageFiles, group) {
  return pageFiles
    .filter((file) => file.startsWith(`${group}/`) && file.endsWith("/page.tsx"))
    .map((file) => file.slice(0, -"/page.tsx".length))
    .sort();
}

/**
 * What breaks the 2 s rule: a server-rendered page not on the list (build it static), a listed
 * page that is gone (take it off), a static page that does not declare itself static.
 *
 * @param {string[]} pageFiles page.tsx paths relative to app/
 * @param {(file: string) => string} read a page file's source, by its path relative to app/
 */
export function speedViolations(pageFiles, read) {
  const server = pagesIn(pageFiles, "(app)");
  return [
    ...server
      .filter((page) => !SERVER_RENDERED_PAGES.includes(page))
      .map((page) => `${page} renders on the server: build it as a static shell under app/(static) (docs/static_pages_plan.md)`),
    ...SERVER_RENDERED_PAGES.filter((page) => !server.includes(page)).map(
      (page) => `${page} is no longer server-rendered: take it off SERVER_RENDERED_PAGES in lib/page-speed.mjs`,
    ),
    ...pagesIn(pageFiles, "(static)")
      .filter((page) => !/export const dynamic = "force-static"/.test(read(`${page}/page.tsx`)))
      .map((page) => `${page} must export dynamic = "force-static", or the Worker renders it on every request`),
  ];
}
