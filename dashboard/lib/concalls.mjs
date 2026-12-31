/**
 * What the Concalls page says about a call.
 *
 * Kept free of React and of the Supabase client so the wording and the
 * thresholds can be tested directly (see the .test.mjs beside this).
 */

import { callOutlook } from "./call-outlook.mjs";
import { inScope } from "./results-page.mjs";
import { quarterLabel } from "./results.mjs";

/** The concall_feed columns the stock page asks for. */
export const CONCALL_COLUMNS =
  "symbol, company, quarter, call_date, source, tone_score, tone_percentile, guidance_direction, outlook_score, highlights, updated_at, management_stance, management_stance_quote";

function number(value) {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

/**
 * Management's stance: the call's outlook score in a word, with the statement
 * that moved it most that way.
 *
 * The feed derives it from the score (`sentiment.outlook.stance_from_score`),
 * so the page says what the ranking reads. (It was first the word-list tone
 * score, which called a wealth manager "Bearish" for discussing market risk;
 * then a language model's own label, which cost more than the outlook and
 * scored nothing.)
 *
 * Null for a call whose outlook verified nothing: no stance is not a neutral one.
 */
const STANCES = {
  bullish: { label: "Bullish", tone: "positive" },
  optimistic: { label: "Optimistic", tone: "positive" },
  neutral: { label: "Neutral", tone: "muted" },
  cautious: { label: "Cautious", tone: "negative" },
  bearish: { label: "Bearish", tone: "negative" },
};

export function stanceLabel(stance, quote) {
  const known = typeof stance === "string" ? STANCES[stance.trim().toLowerCase()] : undefined;
  if (!known) return null;
  return { ...known, quote: typeof quote === "string" ? quote.trim() : "" };
}

/**
 * Where the call's text came from, and what that means for the reader.
 *
 * A recording has no speaker labels and its figures are as the model heard
 * them, so the row says so until the company's own transcript replaces it.
 */
export function sourceLabel(source) {
  if (source === "recording") {
    return {
      label: "From the recording",
      title:
        "Transcribed by a speech model from the recording the company filed. Replaced by the company's transcript when it is filed.",
      provisional: true,
    };
  }
  // Not "filed": a US transcript is a vendor's (Alpha Vantage), not a filing.
  return { label: "Transcript", title: "The transcript of the call.", provisional: false };
}

/**
 * The outlook score against the neutral 50 it starts from: the score only
 * moves on something the call stated, so 50 means "nothing scored", not
 * "average".
 */
export function outlookTone(score) {
  const value = number(score);
  if (value === null) return null;
  if (value > 50) return "positive";
  if (value < 50) return "negative";
  return "muted";
}

/** Highlights as stored are lower-case reasons; "tailwind: x" reads as "Tailwind: x". */
export function highlightList(value) {
  if (!Array.isArray(value)) return [];
  return value
    .map((item) => {
      const text = typeof item?.text === "string" ? item.text.trim() : "";
      return {
        text: text ? text[0].toUpperCase() + text.slice(1) : "",
        tone: item?.tone === "negative" ? "negative" : "positive",
        quote: typeof item?.quote === "string" ? item.quote.trim() : "",
      };
    })
    .filter((item) => item.text);
}

/**
 * How a call's panel names the call it is compared with. An earnings call is
 * compared with the company's previous quarter; an investor call with the
 * earnings call it follows (workers/concall_feed.build_feed).
 */
export function previousCallLabels(kind) {
  return kind === "investor"
    ? { tile: "Earnings call", against: "earnings call", missing: "No earnings call to compare with", since: "Since the earnings call", first: "No earnings call on record before this one." }
    : { tile: "Previous call", against: "previous call", missing: "No earlier call to compare with", since: "Since the previous call", first: "This is the first call on record for this company." };
}

/**
 * What kind of call a row is, and for a results call the quarter it explains:
 * "Earnings call" with "Sep 2026 · Q2 FY27" (the fiscal quarter in India), or
 * "Investor call", which explains no quarter. A row stored before calls had a
 * kind is an earnings call.
 */
export function callKindLabel(kind, quarter, { fiscal = false } = {}) {
  if (kind === "investor") return { label: "Investor call", period: null };
  // Nearly every call is an earnings call, so only the exception is named; an earnings call shows its quarter.
  const end = isoDate(quarter);
  return { label: null, period: end ? quarterLabel(end, { fiscal }) : null };
}

/**
 * The calls a filtered or searched page lists, at most `limit`, in the order given: those of `symbols`
 * (null for any), with one of `stances` (empty for any), whose symbol or company holds `search`.
 *
 * @template {{ symbol: string, company?: string | null, management_stance?: string | null }} T
 * @param {T[]} calls
 * @param {{ symbols?: string[] | null, search?: string, stances?: string[] }} filters
 * @param {number} limit
 * @returns {T[]}
 */
export function callsShown(calls, { symbols = null, search = "", stances = [] }, limit) {
  return inScope(calls, { symbols, search })
    .filter((call) => !stances.length || stances.includes(call.management_stance ?? ""))
    .slice(0, limit);
}

/** Calls grouped by the day they were held, in the order given. */
export function groupByCallDate(calls) {
  const groups = [];
  for (const call of calls ?? []) {
    const last = groups[groups.length - 1];
    if (last && last.date === call.call_date) last.calls.push(call);
    else groups.push({ date: call.call_date, calls: [call] });
  }
  return groups;
}

/**
 * What the stock page's "What management said" should read: the published
 * run's own fields, or a newer call's from the concall feed.
 *
 * The page reads a run, and the screener runs once a day. A call transcribed
 * this evening is read for its outlook within the hour, so until the next run
 * the panel would describe last quarter's call. When the feed has a call held
 * after the one the run scored, with an outlook to show, the panel reads that
 * call instead and says it is not in the score yet. Once a run scores it the
 * dates match and the panel is the run's again -- one panel throughout. The
 * same holds for the call the run scored when the run has no outlook for it.
 *
 * The feed's detail carries the same field names a run publishes, so it is
 * laid over the run's. Two things stay the run's: the median it compares
 * against, and the fact that this call has not been applied.
 *
 * Dates compare as ISO strings; anything that is not a date -- the page's
 * dash for "none" included -- is no call, older than any.
 */
export function callPanelSource(payload, call) {
  const run = payload ?? {};
  const held = readDate(call);
  const scored = isoDate(run.Transcript_Call_Date);
  const fromRun = { payload: held && held === scored ? onHeldDay(run, call) : run, pending: null };
  // A run can score a call's tone before its outlook is read; the feed's
  // outlook of that same call fills the panel until a run carries one.
  const runHasOutlook = number(run.Transcript_Outlook_Score) !== null;
  if (!held || held < scored || (held === scored && runHasOutlook)) return fromRun;
  return feedPanel(run, call) ?? fromRun;
}

/**
 * The date a run knows a feed call by: its transcript's, the day the company filed it. The call's
 * own `call_date` is the day it was held, up to two weeks earlier; a row stored before the feed
 * kept both has that alone.
 */
function readDate(call) {
  const held = isoDate(call?.call_date);
  return held && (isoDate(call.outlook_detail?.Transcript_Read_Date) || held);
}

/** The run's panel of a call the feed has too, under the day it was held. */
function onHeldDay(run, call) {
  const held = isoDate(call.call_date);
  return held === isoDate(run.Transcript_Call_Date) ? run : { ...run, Transcript_Call_Date: held };
}

/** "2026-10-12" from a date or timestamp string; "" for anything else. */
function isoDate(value) {
  const text = typeof value === "string" ? value.trim().slice(0, 10) : "";
  return /^\d{4}-\d{2}-\d{2}$/.test(text) ? text : "";
}

/** A feed call's own panel, laid over the run's median; null without an outlook to show. */
function feedPanel(run, call) {
  const detail = call?.outlook_detail;
  if (!detail || typeof detail !== "object" || number(detail.Transcript_Outlook_Score) === null) return null;
  return {
    payload: {
      Transcript_Outlook_Neutral_Score: run.Transcript_Outlook_Neutral_Score,
      ...detail,
      Transcript_Outlook_Applied: false,
    },
    pending: {
      source: sourceLabel(call.source),
      stance: stanceLabel(call.management_stance, call.management_stance_quote),
    },
  };
}

/**
 * The stock page's "What management said" panels: the latest earnings call
 * (`callPanelSource`), then an investor call held since, each with its kind;
 * two are drawn as tabs (`CallTabs`). Only a call with an outlook is a panel.
 *
 * `calls` is the company's newest feed rows, newest first, any kind; a row
 * without a kind is an earnings call. An investor call older than the earnings
 * call shown is last quarter's news and is left out. A run that scored the
 * investor call (the screener reads the newest transcript, whatever it was)
 * shows it as the investor panel it is, and the earnings call comes from the feed.
 *
 * @returns {Array<{ kind: "earnings" | "investor", payload: Record<string, unknown>, pending: { source: { label: string, title: string }, stance: { label: string, quote: string } | null } | null }>}
 */
export function callPanels(payload, calls) {
  const run = payload ?? {};
  const list = Array.isArray(calls) ? calls : [];
  const earnings = list.find((call) => (call?.kind ?? "earnings") === "earnings") ?? null;
  const investor = list.find((call) => call?.kind === "investor") ?? null;
  const runIsInvestor = Boolean(investor) && isoDate(run.Transcript_Call_Date) !== "" &&
    readDate(investor) === isoDate(run.Transcript_Call_Date);

  const panels = [];
  const main = runIsInvestor ? feedPanel(run, earnings) : callPanelSource(run, earnings);
  if (main) panels.push({ kind: "earnings", ...main });
  const extra = runIsInvestor ? { payload: onHeldDay(run, investor), pending: null } : feedPanel(run, investor);
  const since = isoDate(main?.payload?.Transcript_Call_Date);
  if (extra && (runIsInvestor || isoDate(investor.call_date) >= since)) panels.push({ kind: "investor", ...extra });
  // A panel with no outlook to show draws nothing, so it is no tab either.
  return panels.filter((panel) => callOutlook(panel.payload) !== null);
}

/** The stances a call can be filtered by, in the order they are offered. */
export const STANCE_FILTERS = Object.entries(STANCES).map(([value, { label }]) => ({ value, label }));

/**
 * A search box's text, made safe to place inside a PostgREST `or=(...)`
 * filter: commas, brackets, quotes and wildcards are that filter's own
 * syntax, and a company name needs none of them. Capped, because the text
 * comes from a URL.
 */
export function searchTerm(value) {
  const first = Array.isArray(value) ? value[0] : value;
  if (typeof first !== "string") return "";
  return first
    .replace(/[^\p{L}\p{N}&.' -]+/gu, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 60);
}

/**
 * Each company's latest earnings call with an outlook, by symbol, from feed
 * rows read newest call first (`call_date` descending): the first outlook seen
 * for a symbol is its latest. A row without a numeric outlook is passed over.
 * The Earnings call measure (`callSignals`) reads its outlook, tone and date
 * from this one call.
 *
 * @param {Array<{ symbol: unknown, call_date?: unknown, outlook_score: unknown, tone_score?: unknown }>} feed
 * @returns {Record<string, { outlook: number, tone: number | null, callDate: string }>}
 */
export function latestOutlooks(feed) {
  const outlooks = {};
  for (const call of feed) {
    const symbol = String(call.symbol ?? "");
    const score = number(call.outlook_score);
    if (symbol && !(symbol in outlooks) && score !== null) {
      outlooks[symbol] = { outlook: score, tone: number(call.tone_score), callDate: isoDate(call.call_date) };
    }
  }
  return outlooks;
}

/** The first call date a ranking reads: a call older than 180 days adds nothing (concallRecency). */
export function outlookSince(runDate) {
  return new Date(Date.parse(runDate) - 190 * 86_400_000).toISOString().slice(0, 10);
}

/** The run's transcript statuses that mean it scored, or at least found, a call (scoring/transcript_enricher.py). */
const RUN_CALL_STATUSES = new Set(["Available", "Prior-cycle", "Expired"]);

/**
 * Whether the run found a call for this company, so the stock page's
 * "Management transcript" audit has something to show. Null, "No transcript"
 * and "Not configured" leave every field a dash: the panel is left out.
 *
 * @param {unknown} status the snapshot's `transcript_status`
 */
export function runHasCall(status) {
  return typeof status === "string" && RUN_CALL_STATUSES.has(status.trim());
}
