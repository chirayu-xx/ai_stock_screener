/** Public-site SEO helpers: the site's address, its indexable pages, and FAQ structured data. Plain .mjs so `node --test` covers it. */

export const SITE_URL = "https://cupel.in";

/**
 * The share card (public/og.png, 1200x630): a static file, because next/og's renderer put the
 * Worker bundle over its 3 MiB limit. The landing's headline, mark and colours.
 */
export const OG_IMAGE = { url: "/og.png", width: 1200, height: 630, alt: "Cupel: see which companies keep their promises. NSE earnings calls, read and tracked." };

/** The pages meant to be found: the landing page, the price and the legal pages. Everything else is the signed-in app. */
export const PUBLIC_PATHS = ["/", "/pricing", "/help", "/terms", "/privacy", "/refunds", "/disclaimer"];

/**
 * App and auth routes crawlers must leave alone (they are behind sign-in and noindex). A market is
 * the exact path (`$`) and its subtree, so a future /users or /industries page is not caught by it.
 */
export const APP_PATHS = ["/screener", "/account", "/admin", "/api/", "/auth/", "/login", "/no-access", "/ind$", "/ind/", "/us$", "/us/", "/nse$", "/nse/"];

/** schema.org FAQPage JSON-LD for [question, answer] pairs, as a script-safe string. */
export function faqJsonLd(pairs) {
  return scriptJson({
    "@context": "https://schema.org",
    "@type": "FAQPage",
    mainEntity: pairs.map(([q, a]) => ({ "@type": "Question", name: q, acceptedAnswer: { "@type": "Answer", text: a } })),
  });
}

/** schema.org Organization and WebSite JSON-LD for the home page, as a script-safe string. */
export function siteJsonLd() {
  return scriptJson({
    "@context": "https://schema.org",
    "@graph": [
      { "@type": "Organization", "@id": `${SITE_URL}/#organization`, name: "Cupel", url: SITE_URL, logo: `${SITE_URL}/icon.svg` },
      { "@type": "WebSite", "@id": `${SITE_URL}/#website`, name: "Cupel", url: SITE_URL, publisher: { "@id": `${SITE_URL}/#organization` } },
    ],
  });
}

/** JSON for inside a <script>: a "<" is escaped so no value can close the tag. */
function scriptJson(json) {
  return JSON.stringify(json).replace(/</g, "\\u003c");
}
