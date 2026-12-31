// Rewrites public/stock-names.json, the names the landing page's search finds, from the newest run:
//   OBJECT_STORE_BACKEND=r2 python -m tools.storage_peek cat facts/NSE/latest.json | node dashboard/scripts/stock-names.mjs
// shortcut: a listing newer than the file is not found; have the publisher write it when that matters.
import { readFileSync, writeFileSync } from "node:fs";

import { stockNames } from "../lib/stock-names.mjs";

const names = stockNames(JSON.parse(readFileSync(0, "utf8")));
if (names.length < 1000) throw new Error(`only ${names.length} names: not writing`);
writeFileSync(new URL("../public/stock-names.json", import.meta.url), JSON.stringify(names));
console.log(`${names.length} names`);
