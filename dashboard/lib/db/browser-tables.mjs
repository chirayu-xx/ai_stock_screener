/**
 * The browser's half of the D1 seam: a Supabase client's `from`, answering a moved table
 * through the Worker's gate (lib/d1-gate.mjs) when TABLE_BACKEND moves it, so a reader keeps
 * its supabase-js code on either backend, as the server's seam does (lib/db/market-repository.ts).
 *
 * Reads asked for in the same tick go as one POST, so a page's Promise.all is one round trip.
 * A read the gate turns back (`{ error: "supabase" }`: the setting changed since the cookie was
 * written) fails like any failed read; the next page load brings the cookie up to date.
 */

import { D1_PATH } from "../d1-gate.mjs";
import { SOURCES } from "./d1-sources.mjs";
import { readsOffSupabase } from "./table-backend.mjs";
import { TableQuery } from "./table-query.mjs";

const WRAPPED = Symbol("browser-tables");

/**
 * @template {{ from: (relation: string) => any }} T
 * @param {T} client
 * @param {{ setting: () => string, token: () => Promise<string | null>, fetch?: typeof fetch }} io
 * @returns {T}
 */
export function withBrowserTables(client, { setting, token, fetch: send = (...args) => fetch(...args) }) {
  if (client[WRAPPED]) return client;
  const supabaseFrom = client.from.bind(client);
  let queue = null;

  const post = async (items) => {
    const bearer = await token();
    if (!bearer) return items.map(() => ({ rows: [], count: 0 }));
    const response = await send(D1_PATH, {
      method: "POST",
      headers: { "content-type": "application/json", authorization: `Bearer ${bearer}` },
      body: JSON.stringify({ reads: items.map(({ relation, plan }) => ({ relation, plan })) }),
    });
    if (!response.ok) throw new Error(`${D1_PATH} ${response.status}`);
    return (await response.json()).results;
  };

  const ask = (relation, plan) =>
    new Promise((resolve, reject) => {
      if (!queue) {
        queue = [];
        queueMicrotask(() => {
          const items = queue;
          queue = null;
          post(items).then(
            (results) => items.forEach((item, at) => item.resolve(results[at] ?? { error: "no answer" })),
            (error) => items.forEach((item) => item.reject(error)),
          );
        });
      }
      queue.push({ relation, plan, resolve, reject });
    });

  client.from = (relation) => {
    const source = Object.hasOwn(SOURCES, relation) ? SOURCES[relation] : null;
    if (!source || !readsOffSupabase(setting(), source.table)) return supabaseFrom(relation);
    return new TableQuery(async (plan) => {
      const answer = await ask(relation, plan);
      if (answer.error) throw new Error(answer.error);
      return { rows: answer.rows, count: answer.count };
    });
  };
  client[WRAPPED] = true;
  return client;
}
