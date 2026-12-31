/**
 * The landing page's one real company: KIMS Hospitals, as Cupel holds it, drawn by the app's own
 * components. Every quote, date and figure was read against KIMS's filed transcripts (calls of
 * 18 May, 4 Aug and 5 Nov 2026) and its November presentation on 31 Dec 2026. No price, rating or
 * score of ours.
 * shortcut: picked by hand, so it ages; replace it after KIMS's December-quarter call.
 */
const NSE = "https://nsearchives.nseindia.com/corporate/";

export const COMPANY = { symbol: "KIMS", name: "KIMS Hospitals", asOf: "2026-12-31" };

export const SOURCES = {
  transcript: `${NSE}KIMS_11112026023357_Transcript_of_Investor_call_held_on_05112026_FINAL.pdf`,
  presentation: `${NSE}KIMS_04112026200444_Investorpresentationfinal.pdf`,
};

/** The days the calls were held, oldest first. */
export const CALLS = [
  "2026-05-18",
  "2026-08-04",
  "2026-11-05"
];

/** @type {import("./commitments.mjs").Commitment[]} */
export const PROMISES = [
  {
    "id": "KIMS-16",
    "type": "launch",
    "title": "Insurance tie-ups for the Bangalore hospitals",
    "metric": null,
    "value_low": null,
    "value_high": null,
    "unit": null,
    "due": "Q3 FY27",
    "first_due": "Q2 FY27",
    "first_call": "2026-05-18",
    "last_call": "2026-11-05",
    "status": "delayed",
    "checks": [
      {
        "status": "delayed",
        "stated_status": "delayed",
        "value_low": null,
        "value_high": null,
        "unit": null,
        "due": "Q2 FY27",
        "quote": "As far as Bangalore, it will take 3-4 more months before we are able to get the empanelment.",
        "call_date": "2026-05-18",
        "title_as_said": null
      },
      {
        "status": "on_track",
        "stated_status": "on_track",
        "value_low": null,
        "value_high": null,
        "unit": null,
        "due": "Q2 FY27",
        "quote": "Most of these empanelments, these are big ones, the key ones, will be done by end of August, mid-September.",
        "call_date": "2026-08-04",
        "title_as_said": null
      },
      {
        "status": "delayed",
        "stated_status": "delayed",
        "value_low": null,
        "value_high": null,
        "unit": null,
        "due": "Q3 FY27",
        "quote": "Maybe towards the end of the year, all the other smaller companies and some major companies and some of the hospitals should be completed.",
        "call_date": "2026-11-05",
        "title_as_said": null
      }
    ]
  },
  {
    "id": "KIMS-4",
    "type": "capex",
    "title": "Two more floors at Kondapur",
    "metric": null,
    "value_low": null,
    "value_high": null,
    "unit": null,
    "due": "Q4 FY27",
    "first_due": "FY28",
    "first_call": "2026-05-18",
    "last_call": "2026-11-05",
    "status": "ahead",
    "checks": [
      {
        "status": "new",
        "stated_status": "stated",
        "value_low": null,
        "value_high": null,
        "unit": null,
        "due": "FY28",
        "quote": "I would say around INR 50 crores to INR 75 crores, which we will incur not in the FY '27, but in FY '28 and beyond, which is to complete two additional floors, which we don't require at this point in time.",
        "call_date": "2026-05-18",
        "title_as_said": null
      },
      {
        "status": "on_track",
        "stated_status": "on_track",
        "value_low": null,
        "value_high": null,
        "unit": null,
        "due": "FY28",
        "quote": "And Kondapur CAPEX also mostly it is done.",
        "call_date": "2026-08-04",
        "title_as_said": null
      },
      {
        "status": "ahead",
        "stated_status": "ahead",
        "value_low": null,
        "value_high": null,
        "unit": null,
        "due": "Q4 FY27",
        "quote": "In the next quarter, we actually thought of commissioning the remaining beds next year, but we're going to commission the beds in the next two quarters.",
        "call_date": "2026-11-05",
        "title_as_said": null
      }
    ]
  },
  {
    "id": "KIMS-11",
    "type": "target",
    "title": "Electronic City hospital past break-even",
    "metric": null,
    "value_low": null,
    "value_high": null,
    "unit": null,
    "due": "Q4 FY27",
    "first_due": "Q4 FY27",
    "first_call": "2026-05-18",
    "last_call": "2026-11-05",
    "status": "on_track",
    "checks": [
      {
        "status": "new",
        "stated_status": "on_track",
        "value_low": null,
        "value_high": null,
        "unit": null,
        "due": "Q4 FY27",
        "quote": "As far as PES is concerned, again, we are pretty confident with the trajectory. End of the financial year, we should get to a EBITDA positive kind of a number.",
        "call_date": "2026-05-18",
        "title_as_said": null
      },
      {
        "status": "on_track",
        "stated_status": "on_track",
        "value_low": null,
        "value_high": null,
        "unit": null,
        "due": "Q4 FY27",
        "quote": "Electronic City is where the drag is, which like we had indicated earlier, towards the end of the year, that also should become zero.",
        "call_date": "2026-08-04",
        "title_as_said": null
      },
      {
        "status": "on_track",
        "stated_status": "on_track",
        "value_low": null,
        "value_high": null,
        "unit": null,
        "due": "Q4 FY27",
        "quote": "I think it's safe to assume Q4 rather than Q3, though we've seen the month of September break-even.",
        "call_date": "2026-11-05",
        "title_as_said": null
      }
    ]
  },
  {
    "id": "KIMS-9",
    "type": "target",
    "title": "Mahadevapura hospital past break-even by October",
    "metric": null,
    "value_low": null,
    "value_high": null,
    "unit": null,
    "due": "Q2 FY27",
    "first_due": "Q2 FY27",
    "first_call": "2026-05-18",
    "last_call": "2026-08-04",
    "status": "done",
    "checks": [
      {
        "status": "new",
        "stated_status": "on_track",
        "value_low": null,
        "value_high": null,
        "unit": null,
        "due": "Q2 FY27",
        "quote": "But I think before October, we should become EBITDA positive, single-digit positive in Mahadevapuram.",
        "call_date": "2026-05-18",
        "title_as_said": null
      },
      {
        "status": "done",
        "stated_status": "done",
        "value_low": null,
        "value_high": null,
        "unit": null,
        "due": "Q2 FY27",
        "quote": "At Mahadevapura, Bangalore operated a break-even less than seven months, and we are EBITDA positive.",
        "call_date": "2026-08-04",
        "title_as_said": null
      }
    ]
  },
  {
    "id": "KIMS-1",
    "type": "capital",
    "title": "Raise ₹1,500 crore from institutions",
    "metric": null,
    "value_low": 1500,
    "value_high": 1500,
    "unit": "Rs crore",
    "due": "Q2 FY27",
    "first_due": "Q2 FY27",
    "first_call": "2026-05-18",
    "last_call": "2026-08-04",
    "status": "done",
    "checks": [
      {
        "status": "new",
        "stated_status": "stated",
        "value_low": 1500,
        "value_high": 1500,
        "unit": "Rs crore",
        "due": "Q2 FY27",
        "quote": "So, the change is only because of we are coming up, we are planning for a QIP in a month or two.",
        "call_date": "2026-05-18",
        "title_as_said": null
      },
      {
        "status": "done",
        "stated_status": "done",
        "value_low": 1500,
        "value_high": 1500,
        "unit": "Rs crore",
        "due": "Q2 FY27",
        "quote": "The QIP successfully raised INR 1,500 crores and has oversubscribed, demonstrating the deep trust and confidence of institutional investors in the vision of your company.",
        "call_date": "2026-08-04",
        "title_as_said": null
      }
    ]
  },
  {
    "id": "KIMS-8",
    "type": "capacity",
    "title": "Secunderabad expansion",
    "metric": null,
    "value_low": null,
    "value_high": null,
    "unit": null,
    "due": "Q2 FY28",
    "first_due": "Q2 FY28",
    "first_call": "2026-05-18",
    "last_call": "2026-11-05",
    "status": "on_track",
    "checks": [
      {
        "status": "new",
        "stated_status": "stated",
        "value_low": null,
        "value_high": null,
        "unit": null,
        "due": "Q2 FY28",
        "quote": "And in the next 18 months, expansion in Secunderabad will happen.",
        "call_date": "2026-05-18",
        "title_as_said": null
      },
      {
        "status": "mentioned",
        "stated_status": "stated",
        "value_low": null,
        "value_high": null,
        "unit": null,
        "due": "Q2 FY28",
        "quote": "But when the new facility gets ready by end of next year, and when we operationalize, then the ramp-up will continue to happen.",
        "call_date": "2026-08-04",
        "title_as_said": null
      },
      {
        "status": "on_track",
        "stated_status": "on_track",
        "value_low": null,
        "value_high": null,
        "unit": null,
        "due": "Q2 FY28",
        "quote": "First phase, we will only get the 250 beds that are not operational today operational because they are under renovation.",
        "call_date": "2026-11-05",
        "title_as_said": null
      }
    ]
  }
];

/** From the 5 Nov call: the statement that leads, then the rest. */
export const HIGHLIGHTS = /** @type {{quote: string, caption: string, tag: string, tone: "positive" | "negative" | "neutral"}[]} */ ([
  {
    "quote": "But I think, yes, this is the bottom Q2 number. I think from here, the trajectory should be upward.",
    "caption": "Margins have bottomed this quarter and should improve from here.",
    "tag": "Margins",
    "tone": "positive"
  },
  {
    "quote": "Yes, we've not commissioned the full hospital. We've only commissioned 500 beds, 500 odd beds of the total capacity, of which we are already at a 70%, 75% kind of an occupancy.",
    "caption": "New Kondapur hospital is already 70 to 75% full on 500 beds.",
    "tag": "Capacity",
    "tone": "positive"
  },
  {
    "quote": "As insurance is concerned, that struggle is still on, Rahul. Even today, Thane does not have empanelment with two, three major companies.",
    "caption": "Insurance tie-ups are still incomplete at Thane and other new hospitals.",
    "tag": "Risks",
    "tone": "negative"
  },
  {
    "quote": "I think it's safe to assume Q4 rather than Q3, though we've seen the month of September break-even. The trajectory for October also has been good.",
    "caption": "Electronic City break-even moved to the March quarter. September on its own broke even.",
    "tag": "Margins",
    "tone": "neutral"
  },
  {
    "quote": "The total capex outflow over the period of next 18 odd months would be about INR1,100 crores on these three projects together.",
    "caption": "₹1,100 crore more to be spent on three projects.",
    "tag": "Spending",
    "tone": "neutral"
  }
]);

/** The Growth plans card (lib/growth-card.mjs growthCard) after that call. */
export const PLANS = {
  headline: [{ text: "3 new", tone: "neutral" }],
  call: "2026-11-05",
  lines: [
    { id: "oncology", name: "Secunderabad oncology hospital", detail: null, key: "new", was: null, due: "Mar 2028", tone: "neutral" },
    { id: "beds", name: "More beds", detail: "400 to 500 over 24 months", key: "new", was: null, due: "Mar 2029", tone: "neutral" },
    { id: "chennai", name: "Chennai hospital", detail: "300 beds", key: "new", was: null, due: "Mar 2029", tone: "neutral" },
  ],
  next: { name: "Secunderabad expansion", size: null, due: "By Sep 2027" },
  moved: null,
};

/** The filed figures behind the Drivers card, September 2026 quarter and the year before. */
export const BEDS = {
  capacity: { now: 7459, yearAgo: 6114 },
  operational: { now: 5605, yearAgo: 4560 },
  occupancy: { now: 54.3, yearAgo: 55.0 },
};

const more = ({ now, yearAgo }) => `+${((now / yearAgo - 1) * 100).toFixed(1)}%`;

/**
 * The Drivers card (lib/business-card.mjs businessCard), from those figures.
 * @type {Omit<NonNullable<ReturnType<typeof import("./business-card.mjs").businessCard>>, "opens">}
 */
export const DRIVERS = {
  title: "Drivers",
  caption: "Beds · Sep 2026 quarter against a year before",
  figures: [
    { key: "capacity", label: "Bed capacity", text: BEDS.capacity.now.toLocaleString("en-IN"), change: { text: more(BEDS.capacity), tone: "good" } },
    { key: "operational", label: "Operational beds", text: BEDS.operational.now.toLocaleString("en-IN"), change: { text: more(BEDS.operational), tone: "good" } },
    { key: "occupancy", label: "Beds occupied", text: `${BEDS.occupancy.now}%`, change: { text: `${(BEDS.occupancy.now - BEDS.occupancy.yearAgo).toFixed(1)} points`, tone: "bad" } },
  ],
  planned: [{ key: "beds", name: "Beds", part: null, period: "Next 24 months", text: "400 to 500" }],
  segments: [],
  period: null,
};

/** The Industries page on 2026-12-29: KIMS's own industry against the Nifty 50, week by week, and every NSE industry by signal. */
export const INDUSTRY = {
  name: "Multi-Specialty Hospitals",
  count: 20,
  asOf: "2026-12-29",
  trail: [
  {
    "d": "2026-11-13",
    "quadrant": "lagging",
    "rs_ratio": 94.72,
    "rs_momentum": 96.75
  },
  {
    "d": "2026-11-20",
    "quadrant": "improving",
    "rs_ratio": 95.38,
    "rs_momentum": 100.94
  },
  {
    "d": "2026-11-27",
    "quadrant": "improving",
    "rs_ratio": 97.87,
    "rs_momentum": 105.44
  },
  {
    "d": "2026-12-04",
    "quadrant": "improving",
    "rs_ratio": 99.26,
    "rs_momentum": 105.59
  },
  {
    "d": "2026-12-11",
    "quadrant": "leading",
    "rs_ratio": 100.23,
    "rs_momentum": 105.49
  },
  {
    "d": "2026-12-18",
    "quadrant": "leading",
    "rs_ratio": 102.67,
    "rs_momentum": 108.05
  },
  {
    "d": "2026-12-24",
    "quadrant": "leading",
    "rs_ratio": 104.18,
    "rs_momentum": 107.72
  },
  {
    "d": "2026-12-29",
    "quadrant": "leading",
    "rs_ratio": 104.91,
    "rs_momentum": 107.2
  }
],
};
export const SIGNALS = [["leading", 57], ["improving", 95], ["weakening", 18], ["lagging", 155]];

/** The promises the first screen shows, good ones first: their ids in PROMISES. */
export const FIRST_SEEN = ["KIMS-1", "KIMS-9", "KIMS-16"];

/** What callsRead gave on 30 Dec 2026: shown when the live list cannot be read, and by the build, which has no store. */
export const CALLS_READ = { count: 3485, latest: "2026-12-30" };

/**
 * How many NSE calls Cupel has read and the latest day one was held, from the list the reading job
 * rewrites after every batch (live/NSE/call-highlights-index.json: [symbol, day held]). Null for an empty list.
 * @param {unknown} rows
 */
export function callsRead(rows) {
  const days = (Array.isArray(rows) ? rows : []).map((row) => row?.[1]).filter((day) => /^\d{4}-\d{2}-\d{2}$/.test(day ?? "")).sort();
  return days.length ? { count: days.length, latest: days[days.length - 1] } : null;
}

/** The stricter Cupel's Blend, by mark (screener/cupel_blend.py WEIGHTS; a test keeps them equal). */
export const BLEND = {
  call: 25,
  momentum: 10, average: 7, stage: 4, industry: 8,
  quality: 11, capital: 7,
  future_growth: 6, growth: 4, pace: 3,
  peg: 10, return: 2, value: 2,
  steadiness: 1,
};
/** What each group of the Blend looks at, in plain words. Our own forecasts are not named: no viewer sees them. */
export const BLEND_MEANS = {
  "Earnings call": "What management said, and how it sounded",
  Momentum: "The share price, its trend and its industry",
  Quality: "Earns well, on its new money too",
  Growth: "Sales growth, and pace against its own guidance",
  Value: "Cheap for what it earns",
  Steadiness: "Smaller falls",
};

/** Foreign investors' net buying by sector, rupees crore, from NSDL's fortnightly report: the three most bought and the two most sold. */
export const FLOWS = {
  period: "1 to 15 Dec 2026",
  url: "https://www.fpi.nsdl.co.in/web/StaticReports/Fortnightly_Sector_wise_FII_Investment_Data/FIIInvestSector_Dec152026.html",
  sectors: [
    { name: "Financials", net: 24332 },
    { name: "Consumer services", net: 8587 },
    { name: "IT", net: 6500 },
    { name: "Oil and gas", net: -3063 },
    { name: "Power", net: -18414 },
  ],
};

/** Two filings as the Announcements page sums them up. */
export const FILINGS = [
  { company: "Data Patterns", filed: "2026-12-31", event: "Order win", text: "₹148 crore order for a radar system.", url: `${NSE}Datapatterns_31122026130122_IntimationofReceiptofNewOrder31Dec2026.pdf` },
  { company: "Bharat Electronics", filed: "2026-12-23", event: "Order win", text: "₹1,035 crore of orders since 10 December, electronic warfare systems among them.", url: `${NSE}BEL_23122026153135_Lettersigned.pdf` },
];

/** The rest of what is inside: [name, what it tells you]. */
export const ALSO = [
  ["Stage analysis", "Whether a stock is basing, advancing, topping or declining"],
  ["Relative strength", "Every stock rated 1 to 99 against its own market"],
  ["FII and DII flows", "What institutions bought and sold each day"],
  ["Shareholding and big deals", "Who owns a company, and who just bought or sold"],
  ["IPOs", "Demand by investor group while bidding is open"],
  ["Market breadth", "How many stocks are rising, beyond the index"],
  ["Results as filed", "The quarter's figures, from the company's own filing"],
  ["Watchlists and alerts", "Told when a company you follow reports"],
  ["US stocks", "Screened and ranked beside India, in the same plan"],
];

const QUARTER_END = { Q1: "Jun", Q2: "Sep", Q3: "Dec", Q4: "Mar", H1: "Sep", H2: "Mar" };
/** "Q3 FY27" as "Dec 2026" and "FY28" as "Mar 2028": a financial year is named by the March it ends in. */
function month(text) {
  const found = /^(?:([QH][1-4]) )?FY(\d\d)$/.exec(text);
  if (!found) return text;
  const name = QUARTER_END[found[1] ?? "Q4"];
  return `${name} ${2000 + Number(found[2]) - (name === "Mar" ? 0 : 1)}`;
}

/** The board's dates for someone who does not think in financial quarters (components/stock/timeline.tsx BoardWords). */
export const PLAIN_WORDS = {
  period: month,
  due: (text) => {
    const [was, now] = text.split(" \u2192 ");
    if (!now) return text ? `By ${month(text)}` : text;
    const before = month(/FY/.test(was) ? was : `${was} ${now.split(" ").at(-1)}`);
    const after = month(now);
    return `${before.slice(-4) === after.slice(-4) ? before.slice(0, -5) : before}, now ${after}`;
  },
  quarter: (text) => ({ Q1: "Jun", Q2: "Sep", Q3: "Dec", Q4: "Mar" })[text] ?? text,
  year: (text) => text.replace(/^FY(\d\d)/, (_, year) => `20${Number(year) - 1}\u2013${year}`),
  section: (text) => text.replace(/^(?:Rest of )?FY(\d\d)$/, "By March 20$1"),
};

/** Where an industry's trail began and since when it has been where it is: { from, since, to }. */
export function journey(trail) {
  const last = trail[trail.length - 1];
  let start = trail.length - 1;
  while (start > 0 && trail[start - 1].quadrant === last.quadrant) start -= 1;
  return { from: trail[0], since: trail[start], to: last };
}
