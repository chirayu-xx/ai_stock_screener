import assert from "node:assert/strict";
import { test } from "node:test";

import { STANCE_FILTERS, callKindLabel, callPanelSource, callPanels, callsShown, previousCallLabels, groupByCallDate, highlightList, latestOutlooks, outlookSince, outlookTone, runHasCall, searchTerm, sourceLabel, stanceLabel } from "./concalls.mjs";

test("management's stance is the outlook score's band, with its sentence", () => {
  assert.deepEqual(stanceLabel("optimistic", " We expect a strong second half. "), {
    label: "Optimistic",
    tone: "positive",
    quote: "We expect a strong second half.",
  });
  assert.equal(stanceLabel("Bearish", null).tone, "negative");
  assert.equal(stanceLabel("neutral").tone, "muted");
  assert.equal(stanceLabel("cautious").quote, "");
});

test("a call with no stance gets no word rather than a neutral one", () => {
  assert.equal(stanceLabel(null), null);
  assert.equal(stanceLabel(""), null);
  assert.equal(stanceLabel("unknown"), null);
  assert.equal(stanceLabel("elated"), null);
});

test("a call read from its recording says so", () => {
  assert.equal(sourceLabel("recording").provisional, true);
  assert.equal(sourceLabel("recording").label, "From the recording");
  assert.equal(sourceLabel("transcript").provisional, false);
  // An unknown source is not presented as provisional.
  assert.equal(sourceLabel(undefined).label, "Transcript");
});

test("the outlook is read against the neutral 50", () => {
  assert.equal(outlookTone(68), "positive");
  assert.equal(outlookTone("41.5"), "negative");
  assert.equal(outlookTone(50), "muted");
  assert.equal(outlookTone(null), null);
});

test("highlights are sentence-cased and malformed ones dropped", () => {
  assert.deepEqual(
    highlightList([
      { text: "guidance raised", tone: "positive", quote: " We now expect more. " },
      { text: "tailwind: lower freight", tone: "negative" },
      { text: "  " },
      null,
    ]),
    [
      { text: "Guidance raised", tone: "positive", quote: "We now expect more." },
      { text: "Tailwind: lower freight", tone: "negative", quote: "" },
    ],
  );
  assert.deepEqual(highlightList("not a list"), []);
});

test("calls are grouped by the day they were held", () => {
  const groups = groupByCallDate([
    { symbol: "A", call_date: "2026-10-12" },
    { symbol: "B", call_date: "2026-10-12" },
    { symbol: "C", call_date: "2026-10-10" },
  ]);
  assert.deepEqual(
    groups.map((group) => [group.date, group.calls.length]),
    [["2026-10-12", 2], ["2026-10-10", 1]],
  );
  assert.deepEqual(groupByCallDate(null), []);
});

const RUN = {
  Transcript_Call_Date: "2026-07-15",
  Transcript_Outlook_Score: 53,
  Transcript_Outlook_Neutral_Score: 66,
  Transcript_Outlook_Applied: true,
};
const NEWER = {
  call_date: "2026-10-12",
  source: "recording",
  management_stance: "optimistic",
  outlook_detail: {
    Transcript_Call_Date: "2026-10-12",
    Transcript_Outlook_Score: 67,
    Transcript_Outlook_Previous_Score: 53,
  },
};

test("a call held after the one the run scored takes the panel, marked as not applied", () => {
  const { payload, pending } = callPanelSource(RUN, NEWER);
  assert.equal(payload.Transcript_Call_Date, "2026-10-12");
  assert.equal(payload.Transcript_Outlook_Score, 67);
  assert.equal(payload.Transcript_Outlook_Previous_Score, 53);
  // The run's median still applies; its "applied" does not.
  assert.equal(payload.Transcript_Outlook_Neutral_Score, 66);
  assert.equal(payload.Transcript_Outlook_Applied, false);
  assert.equal(pending.source.label, "From the recording");
  assert.equal(pending.stance.label, "Optimistic");
});

test("the panel is the run's own once the run has the call, or when there is nothing newer to show", () => {
  const same = { payload: RUN, pending: null };
  assert.deepEqual(callPanelSource({ ...RUN, Transcript_Call_Date: "2026-10-12" }, NEWER), {
    payload: { ...RUN, Transcript_Call_Date: "2026-10-12" },
    pending: null,
  });
  // The run scored the transcript filed days after the call.
  assert.equal(callPanelSource({ ...RUN, Transcript_Call_Date: "2026-10-16" }, NEWER).pending, null);
  assert.deepEqual(callPanelSource(RUN, null), same);
  // A newer call not yet read for its outlook has nothing to put in the panel.
  assert.deepEqual(callPanelSource(RUN, { ...NEWER, outlook_detail: null }), same);
  assert.deepEqual(callPanelSource(RUN, { ...NEWER, call_date: "soon" }), same);
});

test("the call the run scored without an outlook is filled from the feed", () => {
  const toneOnly = { Transcript_Call_Date: "2026-10-12", Transcript_Outlook_Neutral_Score: 66 };
  const { payload, pending } = callPanelSource(toneOnly, NEWER);
  assert.equal(payload.Transcript_Outlook_Score, 67);
  assert.equal(payload.Transcript_Outlook_Applied, false);
  assert.equal(pending.stance.label, "Optimistic");
});

test("a run that scored no call is older than any call", () => {
  for (const date of ["", undefined, "\u2014"]) {
    assert.equal(callPanelSource({ Transcript_Call_Date: date }, NEWER).payload.Transcript_Outlook_Score, 67);
  }
  assert.equal(callPanelSource(null, NEWER).pending.source.provisional, true);
});

test("a search is reduced to what a company name can contain", () => {
  assert.equal(searchTerm("  anand   rathi "), "anand rathi");
  assert.equal(searchTerm("M&M"), "M&M");
  // PostgREST filter syntax and wildcards never reach the query.
  assert.equal(searchTerm("a,symbol.eq.X)*%(\"b"), "a symbol.eq.X b");
  assert.equal(searchTerm(["tcs", "infy"]), "tcs");
  assert.equal(searchTerm(undefined), "");
  assert.equal(searchTerm("x".repeat(200)).length, 60);
});

test("the stance filter offers the five stances, best first", () => {
  assert.deepEqual(
    STANCE_FILTERS.map((item) => item.value),
    ["bullish", "optimistic", "neutral", "cautious", "bearish"],
  );
});

test("a company's call is its newest with an outlook, with that call's tone and date", () => {
  const feed = [
    { symbol: "AAPL", call_date: "2026-11-01", outlook_score: 64, tone_score: 55.2 },
    { symbol: "MSFT", call_date: "2026-10-28", outlook_score: null, tone_score: 70 },
    { symbol: "AAPL", call_date: "2026-08-01", outlook_score: 51, tone_score: 40 },
    { symbol: "MSFT", call_date: "2026-07-25", outlook_score: "58.5", tone_score: null },
  ];
  assert.deepEqual(latestOutlooks(feed), {
    AAPL: { outlook: 64, tone: 55.2, callDate: "2026-11-01" },
    MSFT: { outlook: 58.5, tone: null, callDate: "2026-07-25" },
  });
  assert.deepEqual(latestOutlooks([]), {});
});

test("a ranking reads calls from 190 days before the run", () => {
  assert.equal(outlookSince("2026-11-19"), "2026-05-13");
});

test("the stock page's transcript audit shows only when the run found a call", () => {
  for (const status of ["Available", "Prior-cycle", "Expired"]) assert.equal(runHasCall(status), true, status);
  for (const status of [null, undefined, "", "No transcript", "Not configured"]) assert.equal(runHasCall(status), false, String(status));
});

test("only an investor call is labelled by its kind; an earnings call shows the quarter it explains", () => {
  assert.deepEqual(callKindLabel("earnings", "2026-09-30", { fiscal: true }), { label: null, period: "Sep 2026 · Q2 FY27" });
  assert.deepEqual(callKindLabel("earnings", "2026-09-30"), { label: null, period: "Sep 2026" });
  // A row stored before calls had a kind is an earnings call.
  assert.deepEqual(callKindLabel(undefined, "2026-06-30", { fiscal: true }), { label: null, period: "Jun 2026 · Q1 FY27" });
  assert.deepEqual(callKindLabel("investor", "2026-09-30", { fiscal: true }), { label: "Investor call", period: null });
  assert.deepEqual(callKindLabel("earnings", null), { label: null, period: null });
});

const EARNINGS = { ...NEWER, kind: "earnings" };
const INVESTOR = {
  kind: "investor",
  call_date: "2026-12-10",
  source: "transcript",
  management_stance: "cautious",
  outlook_detail: { Transcript_Call_Date: "2026-12-10", Transcript_Outlook_Score: 48 },
};

test("an investor call held since the earnings call shows beside it, each with its kind", () => {
  const panels = callPanels(RUN, [INVESTOR, EARNINGS]);
  assert.deepEqual(panels.map((panel) => [panel.kind, panel.payload.Transcript_Call_Date]), [
    ["earnings", "2026-10-12"],
    ["investor", "2026-12-10"],
  ]);
  assert.equal(panels[1].payload.Transcript_Outlook_Applied, false);
  assert.equal(panels[1].payload.Transcript_Outlook_Neutral_Score, 66);
  assert.equal(panels[1].pending.stance.label, "Cautious");
});

test("an investor call older than the earnings call shown is left out", () => {
  const older = { ...INVESTOR, call_date: "2026-09-01" };
  assert.deepEqual(callPanels(RUN, [EARNINGS, older]).map((panel) => panel.kind), ["earnings"]);
});

test("with no investor call, or no feed, the panel is the earnings call's alone", () => {
  assert.deepEqual(callPanels(RUN, [EARNINGS]), [{ kind: "earnings", ...callPanelSource(RUN, EARNINGS) }]);
  // A row stored before calls had a kind is an earnings call.
  assert.deepEqual(callPanels(RUN, [NEWER]), [{ kind: "earnings", ...callPanelSource(RUN, NEWER) }]);
  assert.deepEqual(callPanels(RUN, null), [{ kind: "earnings", payload: RUN, pending: null }]);
});

test("a call with no outlook to show is no panel, so it is never an empty tab", () => {
  assert.deepEqual(callPanels({}, null), []);
  // A company with only an investor call (TAC, Dec 2026) gets that panel alone.
  assert.deepEqual(callPanels({}, [INVESTOR]).map((panel) => panel.kind), ["investor"]);
});

test("a run that scored the investor call shows it as one, beside the feed's earnings call", () => {
  const run = { ...RUN, Transcript_Call_Date: "2026-12-10" };
  const panels = callPanels(run, [INVESTOR, EARNINGS]);
  assert.deepEqual(panels.map((panel) => [panel.kind, panel.payload.Transcript_Call_Date]), [
    ["earnings", "2026-10-12"],
    ["investor", "2026-12-10"],
  ]);
  assert.equal(panels[1].payload, run);
  assert.equal(panels[1].pending, null);
});

test("an investor call's panel is compared with its earnings call; an earnings call's, or one without a kind, with the previous call", () => {
  assert.equal(previousCallLabels("investor").since, "Since the earnings call");
  assert.equal(previousCallLabels("investor").tile, "Earnings call");
  assert.equal(previousCallLabels("investor").against, "earnings call");
  assert.equal(previousCallLabels("earnings").since, "Since the previous call");
  assert.deepEqual(previousCallLabels(undefined), previousCallLabels("earnings"));
});

test("a filter keeps the calls' order, and none keeps them all up to the limit", () => {
  const calls = [
    { symbol: "TCS", company: "Tata Consultancy", management_stance: "bullish" },
    { symbol: "INFY", company: "Infosys", management_stance: null },
    { symbol: "TATASTEEL", company: "Tata Steel", management_stance: "cautious" },
  ];
  const shown = (filters, limit = 150) => callsShown(calls, filters, limit).map((call) => call.symbol);
  assert.deepEqual(shown({}), ["TCS", "INFY", "TATASTEEL"]);
  assert.deepEqual(shown({}, 2), ["TCS", "INFY"]);
  assert.deepEqual(shown({ search: "tata", stances: ["cautious", "bearish"] }), ["TATASTEEL"]);
  assert.deepEqual(shown({ symbols: ["INFY"] }), ["INFY"]);
  assert.deepEqual(shown({ symbols: [] }), []);
});

// Held on 5 Nov, its transcript filed on 11 Nov: a run knows the call by the filing (KIMS, 31 Dec 2026).
const FILED_LATER = {
  ...NEWER,
  kind: "earnings",
  call_date: "2026-11-05",
  outlook_detail: { ...NEWER.outlook_detail, Transcript_Call_Date: "2026-11-05", Transcript_Read_Date: "2026-11-11" },
};

test("the run's own panel shows the day the call was held, not the day its transcript was filed", () => {
  const run = { ...RUN, Transcript_Call_Date: "2026-11-11" };
  assert.deepEqual(callPanelSource(run, FILED_LATER), { payload: { ...run, Transcript_Call_Date: "2026-11-05" }, pending: null });
  // Another call's date is left alone.
  const other = { ...RUN, Transcript_Call_Date: "2026-11-12" };
  assert.equal(callPanelSource(other, FILED_LATER).payload, other);
});

test("a call the run scored without an outlook is still filled from the feed when it was filed later", () => {
  const { payload, pending } = callPanelSource({ Transcript_Call_Date: "2026-11-11" }, FILED_LATER);
  assert.equal(payload.Transcript_Outlook_Score, 67);
  assert.equal(payload.Transcript_Call_Date, "2026-11-05");
  assert.ok(pending);
});

test("a run that scored an investor call filed later is still that call, on the day it was held", () => {
  const investor = { ...INVESTOR, outlook_detail: { ...INVESTOR.outlook_detail, Transcript_Read_Date: "2026-12-14" } };
  const panels = callPanels({ ...RUN, Transcript_Call_Date: "2026-12-14" }, [investor, FILED_LATER]);
  assert.deepEqual(panels.map((panel) => [panel.kind, panel.payload.Transcript_Call_Date]), [
    ["earnings", "2026-11-05"],
    ["investor", "2026-12-10"],
  ]);
  assert.equal(panels[1].pending, null);
});
