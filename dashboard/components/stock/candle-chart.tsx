"use client";

import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useTheme } from "next-themes";
import {
  dispose,
  init,
  registerIndicator,
  type CandleType,
  type Chart,
  type DeepPartial,
  type KLineData,
  type OverlayCreate,
  type Styles,
} from "klinecharts";
import { Camera, Check, ChevronDown, Maximize2, Minimize2 } from "lucide-react";

import { ChartRail, type MagnetMode } from "@/components/stock/chart-rail";
import { registerChartOverlays } from "@/components/stock/chart-overlays";
import { SegmentedControl } from "@/components/segmented-control";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { readObject } from "@/lib/browser-objects";
import { CANDLES_PATH } from "@/lib/candle-gate.mjs";
import {
  DEFAULT_INTERVAL,
  INDEX_INTERVALS,
  INTERVALS,
  RS_INTERVALS,
  TIME_ZONES,
  candlePulses,
  indexBars,
  indexWithQuote,
  lacksPreviousSession,
  periodBars,
  ratingPoints,
  ratingSeries,
  relativeStrength,
  sectorLevels,
  signedPercent,
  withMissingSessions,
  withQuote,
  yahooBars,
} from "@/lib/candles.mjs";
import { DRAWING_TOOLS, TOOL_GROUPS, drawingsKey, keptDrawings, readDrawings } from "@/lib/chart-drawings.mjs";
import { CHART_TYPES, INDICATORS, RANGES, SCALES, barsInRange, heikinAshi, readIndicators } from "@/lib/chart-tools.mjs";
import type { MarketCode } from "@/lib/markets";
import { createClient } from "@/lib/supabase/client";
import { useLiveQuotes, useNow } from "@/lib/use-live-quotes";

type Interval = keyof typeof INTERVALS;
type ChartType = (typeof CHART_TYPES)[number]["value"];
type Scale = (typeof SCALES)[number]["value"];
type Bar = { timestamp: number; open: number; high: number; low: number; close: number; volume: number };
type Level = { date: string; close: number };
type RsData = { levels: Level[]; timeZone: string; sector: string; up: string; down: string };
type Rating = { date: string; value: number };
type RatingData = { ratings: Rating[]; timeZone: string };
type Editing = { id: string; x: number; y: number; value: string };
export type CandleSector = { name: string; level: { sessions: string; series: string } | null };
/**
 * An index: an NSE one's page slug names its daily bars (`index-bars`, workers/index_bars.py);
 * with a Yahoo `ticker` (lib/indices.mjs `indexTicker`) its intraday bars are Yahoo's, and a
 * US index's are Yahoo's at every interval.
 */
export type CandleIndex = { slug: string; ticker?: string | null };

const options = (values: readonly string[]) => (values as Interval[]).map((value) => ({ value, label: value }));
const OPTIONS = options(Object.keys(INTERVALS));
const INDEX_OPTIONS = options(INDEX_INTERVALS);
const RS = "CUPEL_RS";
const RSR = "CUPEL_RSR";
const MA50 = "#f59e0b";
// v2: the RS rating joined the defaults; a list stored before it would leave it off.
const INDICATORS_KEY = "cupel:chart-indicators-v2";
const TEXT_TOOLS = new Set(DRAWING_TOOLS.filter((tool) => "text" in tool && tool.text).map((tool) => tool.name));
const FIRST_CHOICES = Object.fromEntries(TOOL_GROUPS.map((group) => [group.id, group.tools[0].name]));

// The stock against its sector's level since the first bar on screen (lib/candles.mjs relativeStrength), in percent.
registerIndicator<{ rs?: number }, number, RsData | undefined>({
  name: RS,
  shortName: "RS",
  precision: 1,
  figures: [{ key: "rs", title: "", type: "line" }],
  calc: (dataList, indicator) => {
    const data = indicator.extendData;
    if (!data) return dataList.map(() => ({}));
    // calcParams[0] is the first bar on screen: a change there recalculates, extendData only redraws.
    return relativeStrength(dataList as Bar[], data.levels, data.timeZone, indicator.calcParams[0]).map((rs) => (rs === null ? {} : { rs }));
  },
  createTooltipDataSource: ({ indicator, crosshair }) => {
    const data = indicator.extendData as RsData | undefined;
    const result = indicator.result;
    const value = result[crosshair.dataIndex ?? result.length - 1]?.rs ?? result.at(-1)?.rs;
    return {
      name: `RS vs ${data?.sector ?? "sector"}`,
      calcParamsText: "",
      features: [],
      legends:
        value === undefined || !data
          ? []
          : [{ title: "", value: { text: signedPercent(value), color: value >= 0 ? data.up : data.down } }],
    };
  },
});

// The screener's daily RS rating (1-99) on each bar (lib/candles.mjs ratingSeries).
registerIndicator<{ rsr?: number }, number, RatingData | undefined>({
  name: RSR,
  shortName: "RS Rating",
  precision: 0,
  minValue: 1,
  maxValue: 99,
  figures: [{ key: "rsr", title: "", type: "line" }],
  calc: (dataList, indicator) => {
    const data = indicator.extendData;
    if (!data) return dataList.map(() => ({}));
    return ratingSeries(dataList as Bar[], data.ratings, data.timeZone).map((rsr) => (rsr === null ? {} : { rsr }));
  },
});

/** The stock's daily RS ratings, read in the browser through the viewer's view; [] when the read fails. */
async function readRatings(market: MarketCode, symbol: string): Promise<Rating[]> {
  // shortcut: the newest 1,000 sessions (PostgREST's row cap), about four years of runs.
  const { data, error } = await createClient()
    .from("screener_history_visible")
    .select("observed_on, rs_rating")
    .eq("market", market)
    .eq("symbol", symbol.toUpperCase())
    .order("observed_on", { ascending: false })
    .limit(1000);
  return error ? [] : ratingPoints(data);
}

const line = (color: string, size = 1.5) => ({ style: "solid" as const, smooth: false, size, color, dashedValue: [2, 2] });

/** Canvas cannot read CSS variables; these repeat globals.css (--positive, --negative) and price-chart.tsx. */
function palette(dark: boolean) {
  return {
    text: dark ? "#8b95a8" : "#64748b",
    grid: dark ? "rgba(148,163,184,0.10)" : "rgba(100,116,139,0.14)",
    up: dark ? "#4db6ac" : "#00796b",
    down: dark ? "#ff8a80" : "#c62828",
    accent: dark ? "#818cf8" : "#4f46e5",
    ma200: dark ? "#94a3b8" : "#64748b",
    background: dark ? "#0b0d12" : "#ffffff",
  };
}

function chartStyles(dark: boolean, type: ChartType): DeepPartial<Styles> {
  const { text, grid, up, down, accent } = palette(dark);
  const change = { upColor: up, downColor: down, noChangeColor: text };
  const axis = { axisLine: { color: grid }, tickLine: { color: grid }, tickText: { color: text } };
  const shade = type === "area" ? (dark ? "rgba(129,140,248,0.22)" : "rgba(79,70,229,0.16)") : "rgba(0,0,0,0)";
  return {
    grid: { horizontal: { color: grid }, vertical: { show: false } },
    candle: {
      type: (CHART_TYPES.find((option) => option.value === type)?.type ?? "candle_solid") as CandleType,
      bar: { ...change, upBorderColor: up, downBorderColor: down, noChangeBorderColor: text, upWickColor: up, downWickColor: down, noChangeWickColor: text },
      area: { lineColor: accent, lineSize: 1.5, backgroundColor: [{ offset: 0, color: shade }, { offset: 1, color: "rgba(0,0,0,0)" }] },
      priceMark: { high: { color: text }, low: { color: text }, last: change },
      // The OHLC readout covers the candles on a phone, so it shows only while the crosshair is out.
      tooltip: { showRule: "follow_cross", title: { color: text }, legend: { color: text } },
    },
    indicator: {
      bars: [{ ...change, style: "fill" }],
      tooltip: { title: { color: text }, legend: { color: text } },
    },
    overlay: { line: { color: accent }, point: { color: accent, borderColor: accent, activeColor: accent, activeBorderColor: accent } },
    xAxis: axis,
    yAxis: axis,
    separator: { color: grid },
  };
}

// The chart's own period text reads a 15-minute chart as "15".
const titleStyle = (interval: Interval): DeepPartial<Styles> => ({ candle: { tooltip: { title: { template: `{ticker} · ${interval}` } } } });

/** An NSE index's daily bars from its R2 object; null when the read fails. W and M are folded from them. */
async function readIndexBars(market: MarketCode, index: CandleIndex): Promise<Bar[] | null> {
  const object = await readObject<Parameters<typeof indexBars>[0]>(market, "index-bars", index.slug);
  return object ? (indexBars(object, TIME_ZONES[market]) as Bar[]) : null;
}

/** One stock's bars, read with the viewer's token; null when the read fails. */
async function readCandles(market: MarketCode, symbol: string, interval: Interval): Promise<Bar[] | null> {
  try {
    const { data } = await createClient().auth.getSession();
    const token = data.session?.access_token;
    if (!token) return null;
    const query = new URLSearchParams({ market, symbol: symbol.toUpperCase(), interval });
    const response = await fetch(`${CANDLES_PATH}?${query}`, { headers: { authorization: `Bearer ${token}` } });
    if (!response.ok) return null;
    return yahooBars(await response.json(), interval) as Bar[];
  } catch {
    return null;
  }
}

type Feeds = { RS: RsData | null; RSR: RatingData | null };
const OURS: Record<string, string> = { RS, RSR };

/**
 * Adds the chosen indicators the chart lacks and removes the rest. The RS line and the RS
 * rating need their data and a daily, weekly or monthly chart (both are one value a session).
 */
function syncIndicators(chart: Chart, names: string[], interval: Interval, feeds: Feeds, dark: boolean) {
  const colors = palette(dark);
  for (const spec of INDICATORS) {
    const name = OURS[spec.name] ?? spec.name;
    const feed = spec.name in feeds ? feeds[spec.name as keyof Feeds] : undefined;
    const want = names.includes(spec.name) && (feed === undefined || (Boolean(feed) && RS_INTERVALS.has(interval)));
    const shown = chart.getIndicators({ name }).length > 0;
    if (!want) {
      if (shown) chart.removeIndicator({ name });
      continue;
    }
    if (shown) continue;
    const params = "calcParams" in spec && spec.calcParams ? { calcParams: [...spec.calcParams] } : {};
    if (spec.main) {
      const styles = spec.name === "MA" ? { lines: [line(MA50), line(colors.ma200)] } : undefined;
      chart.createIndicator({ name, shortName: spec.short, paneId: "candle_pane", styles, ...params }, true);
      continue;
    }
    if (feed) chart.createIndicator({ name, extendData: feed, styles: { lines: [line(spec.name === "RS" ? colors.accent : MA50)] } });
    else chart.createIndicator({ name, ...params });
    const paneId = chart.getIndicators({ name })[0]?.paneId;
    if (paneId) chart.setPaneOptions({ id: paneId, height: 80 });
  }
}

function stored(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

/**
 * The candles of a stock page and an index page (lib/candles.mjs): a stock's are Yahoo's
 * bars at six intervals, read in the browser once per interval chosen, and so are a US
 * index's (`index.ticker`); an NSE index's (`index`, with `symbol` its name) are NSE's
 * own daily bars, read once, at D, W and M, and Yahoo's intraday where it has a ticker.
 * Either way: the viewer's indicators (SMA 50/200, volume and RS against the sector to
 * start), chart types, ranges and scales, the live quote moving the last bar, and aayq's
 * drawing tools (docs/chart_parity.md) kept in this browser (lib/chart-drawings.mjs).
 */
export function CandleChart({
  market,
  symbol,
  sector,
  index = null,
  height = 520,
}: {
  market: MarketCode;
  symbol: string;
  sector: CandleSector | null;
  index?: CandleIndex | null;
  height?: number;
}) {
  const frame = useRef<HTMLDivElement>(null);
  const container = useRef<HTMLDivElement>(null);
  const chartRef = useRef<Chart | null>(null);
  const raw = useRef<{ interval: Interval; bars: Bar[] } | null>(null);
  // An index's daily bars, read once; W and M are folded from them.
  const daily = useRef<Promise<Bar[] | null> | null>(null);
  // The same bars once read: a live quote moves the day and refolds W and M from them.
  const days = useRef<Bar[] | null>(null);
  const push = useRef<((bar: KLineData) => void) | null>(null);
  // Whether these daily bars were checked for a session Yahoo has not added yet.
  const filled = useRef(false);
  const handlers = useRef<Partial<OverlayCreate>>({});
  const save = useRef<(removed?: string) => void>(() => undefined);

  const [interval, setChoice] = useState<Interval>(DEFAULT_INTERVAL as Interval);
  const [chartType, setChartType] = useState<ChartType>("candles");
  const [scale, setScale] = useState<Scale>("normal");
  const [indicators, setIndicators] = useState<string[]>(() => readIndicators(typeof window === "undefined" ? null : stored(INDICATORS_KEY)));
  const [state, setState] = useState<"loading" | "ready" | "empty" | "error">("loading");
  const [tool, setTool] = useState<string | null>(null);
  const [choices, setChoices] = useState<Record<string, string>>(FIRST_CHOICES);
  const [magnet, setMagnet] = useState<MagnetMode>("normal");
  const [stay, setStay] = useState(false);
  const [locked, setLocked] = useState(false);
  const [hidden, setHidden] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [drawn, setDrawn] = useState(0);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [full, setFull] = useState(false);
  // The timestamp of the bar a live quote last moved, and where the heartbeat sits on it.
  const [movedAt, setMovedAt] = useState<number | null>(null);
  const [edge, setEdge] = useState<{ x: number; y: number; color: string } | null>(null);

  // Chart callbacks outlive renders; they read the current choices from here.
  const live = useRef({ interval, chartType, scale, indicators, magnet, stay, locked, hidden });
  // Declared before the chart's own effect, so the chart starts from these choices.
  useEffect(() => {
    live.current = { interval, chartType, scale, indicators, magnet, stay, locked, hidden };
  });

  const { resolvedTheme } = useTheme();
  const dark = resolvedTheme === "dark";
  const quote = useLiveQuotes(market, [symbol], index ? "index" : "stock")(symbol);
  const now = useNow();
  const levels = useMemo(() => sectorLevels(sector?.level), [sector?.level]);
  const rsData = useMemo<RsData | null>(() => {
    if (!sector || !levels.length) return null;
    const { up, down } = palette(dark);
    return { levels, timeZone: TIME_ZONES[market], sector: sector.name, up, down };
  }, [levels, sector, market, dark]);
  const [ratings, setRatings] = useState<Rating[]>([]);
  useEffect(() => {
    // An index has no RS rating; the screener rates stocks.
    if (index) return;
    let current = true;
    void readRatings(market, symbol).then((rows) => current && setRatings(rows));
    return () => {
      current = false;
    };
  }, [market, symbol, index]);
  const feeds = useMemo<Feeds>(
    () => ({ RS: rsData, RSR: ratings.length ? { ratings, timeZone: TIME_ZONES[market] } : null }),
    [rsData, ratings, market],
  );
  // The chart starts from these; the indicator effect adds a pane when its data arrives, without a rebuild.
  const startFeeds = useRef(feeds);
  useEffect(() => {
    startFeeds.current = feeds;
  });
  const key = drawingsKey(market, index ? `index:${index.slug}` : symbol);
  // NSE's own daily bars for an NSE index (D/W/M); Yahoo's for the rest, as a stock's.
  const slug = index && market === "NSE" ? index.slug : null;
  const ticker = index?.ticker ?? symbol;

  const shown = (bars: Bar[]) => (live.current.chartType === "heikin_ashi" ? heikinAshi(bars) : bars);

  /** A new drawing of `name`, with the rail's settings and the chart's handlers. */
  const draw = (chart: Chart, name: string, extra: Partial<OverlayCreate> = {}) =>
    chart.createOverlay({
      name,
      mode: live.current.magnet,
      lock: live.current.locked,
      visible: !live.current.hidden,
      ...(TEXT_TOOLS.has(name) && !("extendData" in extra) ? { extendData: name === "cupelText" ? "Text" : "Note" } : {}),
      ...extra,
      ...handlers.current,
    });

  useEffect(() => {
    registerChartOverlays();
  }, []);

  useEffect(() => {
    const node = container.current;
    if (!node || !resolvedTheme) return;
    const chart = init(node, { timezone: TIME_ZONES[market], locale: "en-US", styles: chartStyles(dark, live.current.chartType) });
    if (!chart) return;
    chartRef.current = chart;
    chart.setStyles(titleStyle(live.current.interval));
    let seq = 0;
    let restored = false;
    // Disposing removes every overlay; saving then would erase what the viewer drew.
    let disposing = false;

    save.current = (removed) => {
      if (disposing) return;
      const kept = keptDrawings(chart.getOverlays(), removed);
      setDrawn(kept.length);
      try {
        if (kept.length) localStorage.setItem(key, JSON.stringify(kept));
        else localStorage.removeItem(key);
      } catch {
        // Storage full or blocked: the drawing stays on screen for this visit.
      }
    };
    handlers.current = {
      onDrawEnd: ({ overlay, x, y }) => {
        save.current();
        // The finished shape is otherwise painted only on the next pointer move.
        setTimeout(() => chart.resize(), 0);
        if (TEXT_TOOLS.has(overlay.name)) {
          const value = typeof overlay.extendData === "string" ? overlay.extendData : "";
          setEditing({ id: overlay.id, x: x ?? 80, y: y ?? 80, value });
        }
        // Another of the same tool when the viewer stays in drawing mode.
        if (live.current.stay) setTimeout(() => draw(chart, overlay.name), 0);
        else setTool(null);
      },
      onPressedMoveEnd: () => save.current(),
      onRemoved: ({ overlay }) => {
        save.current(overlay.id);
        setSelected(null);
      },
      onSelected: ({ overlay }) => setSelected(overlay.id),
      onDeselected: () => setSelected(null),
      onDoubleClick: ({ overlay, x, y }) => {
        if (TEXT_TOOLS.has(overlay.name)) setEditing({ id: overlay.id, x: x ?? 80, y: y ?? 80, value: String(overlay.extendData ?? "") });
      },
    };

    syncIndicators(chart, live.current.indicators, live.current.interval, startFeeds.current, dark);
    chart.overrideYAxis({ paneId: "candle_pane", name: live.current.scale });

    chart.setDataLoader({
      getBars: async ({ type, callback }) => {
        if (type !== "init") return callback([], false);
        const current = live.current.interval;
        // A change of chart type redraws the bars already read for this interval.
        if (raw.current?.interval === current) {
          callback(shown(raw.current.bars), false);
          return;
        }
        const mine = ++seq;
        setState("loading");
        setMovedAt(null);
        let bars: Bar[] | null;
        if (slug && INDEX_INTERVALS.includes(current)) {
          daily.current ??= readIndexBars(market, { slug });
          days.current = await daily.current;
          bars = days.current && (periodBars(days.current, current, TIME_ZONES[market]) as Bar[]);
        } else {
          bars = await readCandles(market, ticker, current);
        }
        if (mine !== seq) return;
        raw.current = bars ? { interval: current, bars } : null;
        filled.current = false;
        callback(shown(bars ?? []), false);
        setState(bars === null ? "error" : bars.length ? "ready" : "empty");
        if (!restored && bars?.length) {
          restored = true;
          const saved = readDrawings(stored(key));
          for (const drawing of saved) draw(chart, drawing.name, drawing);
          setDrawn(saved.length);
        }
      },
      subscribeBar: ({ callback }) => {
        push.current = callback;
      },
      unsubscribeBar: () => {
        push.current = null;
      },
    });

    // Scrolling or zooming moves the left edge, and the RS line is re-based there.
    let next = 0;
    const rebase = () => {
      cancelAnimationFrame(next);
      next = requestAnimationFrame(() => {
        const rs = chart.getIndicators({ name: RS })[0];
        const first = chart.getDataList()[chart.getVisibleRange().from]?.timestamp;
        if (!rs || first === undefined || first === rs.calcParams[0]) return;
        chart.overrideIndicator({ name: RS, calcParams: [first] });
      });
    };
    chart.subscribeAction("onVisibleRangeChange", rebase);
    chart.setSymbol({ ticker: symbol, pricePrecision: 2, volumePrecision: 0 });
    chart.setPeriod(INTERVALS[live.current.interval].period);

    const resize = new ResizeObserver(() => chart.resize());
    resize.observe(node);
    return () => {
      disposing = true;
      cancelAnimationFrame(next);
      chart.unsubscribeAction("onVisibleRangeChange", rebase);
      resize.disconnect();
      push.current = null;
      chartRef.current = null;
      raw.current = null;
      daily.current = null;
      days.current = null;
      setTool(null);
      setSelected(null);
      setEditing(null);
      dispose(node);
    };
  }, [market, symbol, slug, ticker, key, resolvedTheme, dark]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    syncIndicators(chart, indicators, interval, feeds, dark);
    const next = INTERVALS[interval].period;
    const period = chart.getPeriod();
    // The chart's own effect sets the first period; setting it again would read the bars twice.
    if (period?.type !== next.type || period?.span !== next.span) {
      chart.setStyles(titleStyle(interval));
      chart.setPeriod(next);
    }
  }, [interval, indicators, feeds, dark]);

  useEffect(() => {
    try {
      localStorage.setItem(INDICATORS_KEY, JSON.stringify(indicators));
    } catch {
      // Storage blocked: the choice lasts this visit.
    }
  }, [indicators]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    chart.setStyles(chartStyles(dark, chartType));
    // Heikin Ashi is other bars, not another look: the chart takes them again (no new read).
    if (raw.current) chart.resetData();
  }, [chartType, dark]);

  useEffect(() => {
    chartRef.current?.overrideYAxis({ paneId: "candle_pane", name: scale });
  }, [scale]);

  useEffect(() => {
    const bars = raw.current?.bars;
    const next = slug && days.current?.length && INDEX_INTERVALS.includes(live.current.interval)
      ? (indexWithQuote(days.current, quote, live.current.interval, TIME_ZONES[market]) as Bar | null)
      : withQuote(bars?.at(-1), quote, live.current.interval, TIME_ZONES[market]);
    if (bars && quote && !slug && !filled.current && raw.current?.interval === "D" && lacksPreviousSession(bars, quote, TIME_ZONES[market])) {
      filled.current = true;
      void readCandles(market, ticker, "1h").then((hours) => {
        const current = raw.current;
        if (!hours || current?.interval !== "D") return;
        const merged = withMissingSessions(current.bars, hours, quote, TIME_ZONES[market]) as Bar[];
        if (merged === current.bars) return;
        raw.current = { ...current, bars: merged };
        chartRef.current?.resetData();
      });
    }
    if (!raw.current || !bars || !next || !push.current) return;
    const updated = next.timestamp === bars.at(-1)?.timestamp ? [...bars.slice(0, -1), next] : [...bars, next];
    raw.current = { ...raw.current, bars: updated };
    push.current(shown(updated).at(-1) as KLineData);
    setMovedAt(next.timestamp);
    // `state`: a quote read before the bars arrived is applied once they have.
  }, [quote, market, state, slug, ticker]);

  // The heartbeat: the line chart's ring, at the last bar's close while the quote that
  // moved it is live (candlePulses); placed a frame later, once the chart has redrawn.
  useEffect(() => {
    const chart = chartRef.current;
    const node = container.current;
    if (!chart || !node || !candlePulses(movedAt, chart.getDataList().at(-1)?.timestamp, quote, now)) {
      setEdge(null);
      return;
    }
    let frame = 0;
    const place = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const last = chart.getDataList().at(-1);
        const pane = chart.getSize("candle_pane");
        const main = chart.getSize("candle_pane", "main");
        const { x, y } = last ? (chart.convertToPixel({ timestamp: last.timestamp, value: last.close }) as { x?: number; y?: number }) : {};
        // Scrolled or zoomed away from the last bar: no ring at the chart's edge.
        const seen = last && x !== undefined && y !== undefined && pane && main && x >= 0 && x <= main.width && y >= 0 && y <= main.height;
        const { up, down } = palette(dark);
        setEdge(seen ? { x: main.left + x, y: pane.top + y, color: last.close >= last.open ? up : down } : null);
      });
    };
    place();
    const actions = ["onVisibleRangeChange", "onZoom", "onScroll", "onPaneDrag"] as const;
    for (const action of actions) chart.subscribeAction(action, place);
    const resize = new ResizeObserver(place);
    resize.observe(node);
    return () => {
      cancelAnimationFrame(frame);
      for (const action of actions) chart.unsubscribeAction(action, place);
      resize.disconnect();
    };
  }, [movedAt, quote, now, chartType, scale, indicators, full, dark]);

  useEffect(() => {
    const onChange = () => setFull(document.fullscreenElement === frame.current);
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, []);

  const pickTool = (group: string, name: string) => {
    const chart = chartRef.current;
    if (!chart) return;
    setChoices((current) => ({ ...current, [group]: name }));
    // Another press puts the tool down; an unfinished drawing goes with it.
    for (const overlay of chart.getOverlays()) {
      if (overlay.totalStep > 0 && overlay.currentStep > 0 && overlay.currentStep < overlay.totalStep) chart.removeOverlay({ id: overlay.id });
    }
    if (tool === name) return setTool(null);
    draw(chart, name);
    setTool(name);
  };

  const applyToAll = (override: Partial<OverlayCreate>) => {
    const chart = chartRef.current;
    for (const overlay of chart?.getOverlays() ?? []) chart?.overrideOverlay({ id: overlay.id, ...override });
  };

  const showRange = (months: number | null) => {
    const chart = chartRef.current;
    const bars = raw.current?.bars ?? [];
    const width = chart?.getSize("candle_pane")?.width;
    if (!chart || !bars.length || !width) return;
    chart.setBarSpace(Math.max(1, width / barsInRange(bars, months)));
    chart.scrollToRealTime();
  };

  const snapshot = () => {
    const url = chartRef.current?.getConvertPictureUrl(true, "png", palette(dark).background);
    if (!url) return;
    const link = document.createElement("a");
    link.href = url;
    link.download = `${symbol}-${interval}.png`;
    link.click();
  };

  const toggleFull = () => {
    if (document.fullscreenElement) void document.exitFullscreen();
    else frame.current?.requestFullscreen?.().catch(() => {}); // refused in some embedded browsers
  };

  const finishText = (event?: KeyboardEvent<HTMLInputElement>) => {
    if (event && event.key !== "Enter" && event.key !== "Escape") return;
    if (editing && event?.key !== "Escape") {
      chartRef.current?.overrideOverlay({ id: editing.id, extendData: editing.value.trim() || "Text" });
      save.current();
    }
    setEditing(null);
  };

  const typeLabel = CHART_TYPES.find((option) => option.value === chartType)?.label ?? "Candles";
  const scaleLabel = SCALES.find((option) => option.value === scale)?.label ?? "Regular";
  const menuButton = "h-8 gap-1 px-2.5 text-[0.8rem] text-muted-foreground";

  return (
    <div ref={frame} className={full ? "flex h-full flex-col gap-2 bg-background p-3" : "space-y-2"}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <SegmentedControl label="Candle interval" value={interval} onChange={setChoice} options={slug && !index?.ticker ? INDEX_OPTIONS : OPTIONS} />
        <DropdownMenu>
          <DropdownMenuTrigger render={<Button type="button" variant="ghost" className={menuButton} aria-label="Chart type" />}>
            {typeLabel}
            <ChevronDown className="size-3.5" aria-hidden />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start">
            {CHART_TYPES.map((option) => (
              <DropdownMenuItem key={option.value} onClick={() => setChartType(option.value)} className="gap-2">
                {option.label}
                {chartType === option.value ? <Check className="ml-auto size-3.5 text-muted-foreground" aria-hidden /> : null}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
        <div role="group" aria-label="Range" className="flex items-center">
          {RANGES.map((range) => (
            <Button key={range.value} type="button" variant="ghost" className={menuButton} onClick={() => showRange(range.months)}>
              {range.value}
            </Button>
          ))}
        </div>
        <DropdownMenu>
          <DropdownMenuTrigger render={<Button type="button" variant="ghost" className={menuButton} aria-label="Scale" />}>
            {scaleLabel}
            <ChevronDown className="size-3.5" aria-hidden />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start">
            {SCALES.map((option) => (
              <DropdownMenuItem key={option.value} onClick={() => setScale(option.value)} className="gap-2">
                {option.label}
                {scale === option.value ? <Check className="ml-auto size-3.5 text-muted-foreground" aria-hidden /> : null}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
        <DropdownMenu>
          <DropdownMenuTrigger render={<Button type="button" variant="ghost" className={menuButton} />}>
            Indicators
            <ChevronDown className="size-3.5" aria-hidden />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" className="min-w-64">
            {INDICATORS.map((spec) => (
              <DropdownMenuCheckboxItem
                key={spec.name}
                checked={indicators.includes(spec.name)}
                disabled={spec.name in feeds && !feeds[spec.name as keyof Feeds]}
                onCheckedChange={(on) =>
                  setIndicators((current) => INDICATORS.map((item) => item.name).filter((name) => (name === spec.name ? on : current.includes(name))))
                }
              >
                {spec.label}
              </DropdownMenuCheckboxItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
        <div className="ml-auto flex items-center">
          <Button type="button" variant="ghost" size="icon-sm" aria-label="Snapshot" title="Snapshot" onClick={snapshot} className="text-muted-foreground">
            <Camera />
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label={full ? "Leave full screen" : "Full screen"}
            title={full ? "Leave full screen" : "Full screen"}
            onClick={toggleFull}
            className="text-muted-foreground"
          >
            {full ? <Minimize2 /> : <Maximize2 />}
          </Button>
        </div>
      </div>
      <div className={full ? "flex min-h-0 flex-1 gap-2 max-md:flex-col" : "flex gap-2 max-md:flex-col"}>
        <ChartRail
          tool={tool}
          choices={choices}
          onPick={pickTool}
          magnet={magnet}
          onMagnet={(mode) => {
            setMagnet(mode);
            applyToAll({ mode });
          }}
          stay={stay}
          onStay={() => setStay((on) => !on)}
          locked={locked}
          onLock={() => {
            applyToAll({ lock: !locked });
            setLocked(!locked);
          }}
          hidden={hidden}
          onHide={() => {
            applyToAll({ visible: hidden });
            setHidden(!hidden);
          }}
          onZoom={(factor) => chartRef.current?.zoomAtCoordinate(factor)}
          canDelete={Boolean(selected)}
          onDelete={() => selected && chartRef.current?.removeOverlay({ id: selected })}
          canClear={drawn > 0}
          onClear={() => {
            if (!window.confirm(`Remove every drawing on ${symbol}?`)) return;
            chartRef.current?.removeOverlay();
            setTool(null);
          }}
        />
        <div className={full ? "relative min-h-0 min-w-0 flex-1" : "relative min-w-0 md:flex-1"} style={full ? undefined : { height }}>
          <div ref={container} className="h-full w-full" aria-label={`${symbol} candle chart`} />
          {edge ? (
            // The line chart's heartbeat: a swelling ring under a dot, in the last candle's colour.
            <span aria-hidden className="pointer-events-none absolute" style={{ left: edge.x, top: edge.y, color: edge.color }}>
              <span className="absolute -left-[3px] -top-[3px] size-1.5 animate-heartbeat rounded-full bg-current" />
              <span className="absolute -left-[2px] -top-[2px] size-1 rounded-full bg-current ring-2 ring-(--card)" />
            </span>
          ) : null}
          {state === "empty" || state === "error" ? (
            <p className="absolute inset-0 flex items-center justify-center text-sm text-muted-foreground">
              {state === "empty" ? "No candles for this interval." : "Candles could not be loaded. Try again shortly."}
            </p>
          ) : null}
          {editing ? (
            <input
              autoFocus
              aria-label="Drawing text"
              value={editing.value}
              maxLength={500}
              onChange={(event) => setEditing({ ...editing, value: event.target.value })}
              onKeyDown={finishText}
              onBlur={() => finishText()}
              className="absolute z-10 w-48 rounded-md border border-border bg-background px-2 py-1 text-sm shadow-sm outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
              style={{ left: Math.max(0, editing.x - 8), top: Math.max(0, editing.y - 16) }}
            />
          ) : null}
        </div>
      </div>
    </div>
  );
}
