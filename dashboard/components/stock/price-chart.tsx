"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useTheme } from "next-themes";
import {
  AreaSeries,
  HistogramSeries,
  LineSeries,
  createChart,
  createSeriesMarkers,
  type IChartApi,
  type ISeriesApi,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import { X } from "lucide-react";

import { useMarket } from "@/components/market-provider";
import { formatDate, formatMoney, formatPercent } from "@/lib/format";
import { isLive, liveOverlay } from "@/lib/live-quotes.mjs";
import { cn } from "@/lib/utils";
import { useLiveQuotes, useNow } from "@/lib/use-live-quotes";

import {
  RANGES,
  clipFrom,
  decodeSeries,
  measureReturn,
  movingAverage,
  rangeReturns,
  sliceRange,
  withTail,
} from "@/lib/price-series.mjs";
import { SegmentedControl } from "@/components/segmented-control";

/**
 * Daily price, volume and the 50/200-day averages for one symbol.
 *
 * Drawn from this project's own archive rather than an embed. TradingView's
 * free widget does not serve NSE equities, and even where a third-party feed is
 * available it is the wrong source here: the chart has to agree with the prices
 * the model scored on, which are corporate-action adjusted by
 * `backtest/corporate_actions.py`. A chart that disagrees with the screener
 * beside it is worse than no chart.
 *
 * The averages are computed over the whole series and then clipped to the
 * visible range, so a 1M view still shows a true 200-day average rather than
 * one restarted at the left edge of the window.
 *
 * During the session the five-minute quote (lib/live-quotes.mjs) is drawn as
 * today's point and moved in place on each read, without redrawing the chart,
 * and the line's end pulses while the quote is live. The averages stay on
 * completed sessions: a 50-day mean of 49 closes and a price mid-session is
 * neither.
 */

/**
 * The encoded row, decoded in the browser rather than on the server.
 *
 * Decoding server-side would put ~2,100 expanded objects into the RSC payload,
 * roughly triple the ~22 KB the three encoded arrays cost. The decoder is a few
 * hundred bytes, so shipping it and the compact form is the cheaper trade.
 */
export type EncodedSeries = {
  session_deltas: string;
  closes: string;
  volumes: string;
};

/**
 * Volume occupies the lower quarter of the pane.
 *
 * A separate pane would halve the space given to price, and price is what the
 * reader came for; scaling volume into its own margin keeps both legible
 * without splitting the frame.
 */
const VOLUME_SCALE_MARGIN = { top: 0.78, bottom: 0 };
const PRICE_SCALE_MARGIN = { top: 0.08, bottom: 0.26 };

const MA50_COLOR = "#f59e0b";

function palette(dark: boolean) {
  return {
    text: dark ? "#8b95a8" : "#64748b",
    grid: dark ? "rgba(148,163,184,0.10)" : "rgba(100,116,139,0.14)",
    price: dark ? "#818cf8" : "#4f46e5",
    priceFillTop: dark ? "rgba(129,140,248,0.28)" : "rgba(79,70,229,0.22)",
    priceFillBottom: dark ? "rgba(129,140,248,0.02)" : "rgba(79,70,229,0.02)",
    ma50: MA50_COLOR,
    ma200: dark ? "#94a3b8" : "#64748b",
    volume: dark ? "rgba(129,140,248,0.42)" : "rgba(79,70,229,0.30)",
    // Stage markers. Canvas cannot read CSS variables, so these repeat the
    // --positive and --caution tokens from globals.css.
    positive: dark ? "#4db6ac" : "#00796b",
    caution: dark ? "#ffb74d" : "#b45309",
  };
}

/**
 * A dated event drawn on the price line, e.g. the session a stock entered
 * Stage 2. `tone` picks the colour; the text is the marker's label.
 */
export type ChartMarker = {
  time: string;
  label: string;
  tone: "positive" | "caution";
};

export function PriceChart({
  series,
  sessions,
  tail = [],
  height = 380,
  markers = [],
  live,
}: {
  series: EncodedSeries | null;
  sessions: string[];
  /** Sessions after the published base, from the daily run. */
  tail?: { time: string; close: number; volume: number }[];
  height?: number;
  markers?: ChartMarker[];
  /** Draw today's live quote for this symbol, when it is newer than `barDate`. */
  live?: { symbol: string; barDate: string | null };
}) {
  const container = useRef<HTMLDivElement>(null);
  const priceSeries = useRef<ISeriesApi<"Area"> | null>(null);
  const volumeSeries = useRef<ISeriesApi<"Histogram"> | null>(null);
  const chart = useRef<IChartApi | null>(null);
  const market = useMarket();
  const now = useNow();
  const liveQuote = useLiveQuotes(live ? market.code : null, live ? [live.symbol] : [])(
    live?.symbol ?? "",
  );
  const quote = liveOverlay(liveQuote, live?.barDate);
  const { resolvedTheme } = useTheme();
  const [rangeLabel, setRangeLabel] = useState("1Y");
  // Press on the chart and drag: the return from the press to the release.
  const [span, setSpan] = useState<{ a: string; b: string } | null>(null);
  const [held, setHeld] = useState(false);

  const decoded = useMemo(
    () => decodeSeries(series, sessions),
    [series, sessions],
  );
  const points = useMemo(
    () => withTail(decoded.points, tail),
    [decoded.points, tail],
  );

  const range = RANGES.find((entry) => entry.label === rangeLabel) ?? RANGES[2];

  // `quote` is already only a session the evening run has not published
  // (liveOverlay, against the row's bar date). The price series, though, can
  // hold that session's bar already, a partial one the series worker wrote
  // mid-session, so a quote of the same session replaces it (`>=`); `>` left
  // the chart on the stale partial bar, with no live point and no heartbeat.
  const lastTime = points[points.length - 1]?.time;
  const livePrice = quote && (!lastTime || quote.session >= lastTime) ? quote.price : null;
  const liveVolume = livePrice === null ? null : (quote?.volume ?? null);
  const liveSession = livePrice === null ? null : (quote?.session ?? null);
  const pulsing = livePrice !== null && isLive(quote?.fetched_at, now);
  // Read by the chart's build effect, so a rebuild (a range change, the
  // theme) keeps today's point without rebuilding on every quote.
  const livePoint = useRef<{ time: string; price: number; volume: number | null } | null>(null);

  // The series with today's live point, so a return measured to today, and each
  // range's return, end at the price the header shows.
  const priced = useMemo(
    () =>
      livePrice === null || liveSession === null
        ? points
        : [...points.filter((point) => point.time < liveSession), { time: liveSession, close: livePrice, volume: liveVolume ?? 0 }],
    [points, livePrice, liveSession, liveVolume],
  );
  const returns = useMemo(() => rangeReturns(priced), [priced]);
  const measure = span ? measureReturn(priced, span.a, span.b) : null;

  // Averages come from the full series; only the view is sliced.
  const { visible, ma50, ma200 } = useMemo(() => {
    const full50 = movingAverage(points, 50);
    const full200 = movingAverage(points, 200);
    const slice = sliceRange(points, range.sessions);
    const from = slice[0]?.time;
    return {
      visible: slice,
      ma50: clipFrom(full50, from),
      ma200: clipFrom(full200, from),
    };
  }, [points, range.sessions]);

  useEffect(() => {
    if (!resolvedTheme) return;
    const node = container.current;
    if (!node || visible.length === 0) return;

    const colors = palette(resolvedTheme === "dark");
    const instance: IChartApi = createChart(node, {
      // The library owns the ResizeObserver. A hand-rolled one missed the first
      // layout pass on mobile, leaving the canvas narrower than its container
      // with a band of dead space down the right. `height` stays as the
      // documented fallback for when ResizeObserver is unavailable.
      autoSize: true,
      height,
      layout: {
        background: { color: "transparent" },
        textColor: colors.text,
        attributionLogo: false,
      },
      grid: {
        vertLines: { color: colors.grid },
        horzLines: { color: colors.grid },
      },
      rightPriceScale: { borderVisible: false, scaleMargins: PRICE_SCALE_MARGIN },
      timeScale: { borderVisible: false, fixLeftEdge: true, fixRightEdge: true },
      crosshair: { mode: 1 },
      handleScroll: false,
      handleScale: false,
    });

    // Volume first, so the price line draws over it.
    const volume = instance.addSeries(HistogramSeries, {
      color: colors.volume,
      priceFormat: { type: "volume" },
      priceScaleId: "volume",
      lastValueVisible: false,
      priceLineVisible: false,
    });
    instance
      .priceScale("volume")
      .applyOptions({ scaleMargins: VOLUME_SCALE_MARGIN });
    volume.setData(
      visible.map((point) => ({
        time: point.time as unknown as UTCTimestamp,
        value: point.volume,
      })),
    );
    volumeSeries.current = volume;

    const price = instance.addSeries(AreaSeries, {
      lineColor: colors.price,
      topColor: colors.priceFillTop,
      bottomColor: colors.priceFillBottom,
      lineWidth: 2,
      priceLineVisible: false,
    });
    price.setData(
      visible.map((point) => ({
        time: point.time as unknown as UTCTimestamp,
        value: point.close,
      })),
    );
    priceSeries.current = price;
    chart.current = instance;
    drawLive(price, volume, livePoint.current);

    // Only draw an average that has a full window behind it.
    // No `title` on these: it renders an on-canvas badge that overlaps the
    // price line on a phone, and the swatch legend above already names them.
    const averages = [
      { data: ma50, color: colors.ma50 },
      { data: ma200, color: colors.ma200 },
    ];
    for (const average of averages) {
      if (average.data.length === 0) continue;
      const line = instance.addSeries(LineSeries, {
        color: average.color,
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
      });
      line.setData(
        average.data.map((point) => ({
          time: point.time as unknown as UTCTimestamp,
          value: point.value,
        })),
      );
    }

    // Snapped to the first plotted session on or after the event: the stage
    // dates come from the model's price download, and a session missing here
    // (an untraded day left as a gap) must not silently drop the marker.
    // Markers before the visible range are left out rather than pinned to its
    // left edge, where they would claim a date they do not have.
    const from = visible[0]?.time;
    const shown = markers
      .filter((marker) => from !== undefined && marker.time >= from)
      .map((marker) => {
        const at = visible.find((point) => point.time >= marker.time);
        return at ? { ...marker, time: at.time } : null;
      })
      .filter((marker): marker is ChartMarker => marker !== null)
      .sort((a, b) => a.time.localeCompare(b.time));
    if (shown.length) {
      createSeriesMarkers(
        price,
        shown.map((marker) => ({
          time: marker.time as unknown as UTCTimestamp,
          position: marker.tone === "positive" ? ("belowBar" as const) : ("aboveBar" as const),
          shape: marker.tone === "positive" ? ("arrowUp" as const) : ("arrowDown" as const),
          color: marker.tone === "positive" ? colors.positive : colors.caution,
          text: marker.label,
        })),
      );
    }

    instance.timeScale().fitContent();

    return () => {
      priceSeries.current = null;
      volumeSeries.current = null;
      chart.current = null;
      instance.remove();
    };
  }, [visible, ma50, ma200, resolvedTheme, height, markers]);

  // Each new quote moves today's point in place.
  useEffect(() => {
    const point =
      livePrice === null || liveSession === null
        ? null
        : { time: liveSession, price: livePrice, volume: liveVolume };
    const added = point !== null && livePoint.current === null;
    livePoint.current = point;
    const price = priceSeries.current;
    if (!price || !volumeSeries.current || !point) return;
    drawLive(price, volumeSeries.current, point);
    // The first live point is a new bar at the right edge; bring it into view.
    if (added) chart.current?.timeScale().fitContent();
  }, [livePrice, liveVolume, liveSession, visible]);

  // The heartbeat: a ring at the line's end while the quote is live, the same
  // one the Market page's breadth chart draws (CSS, positioned from the chart's
  // own coordinates). The library's lastPriceAnimation never ran on this page.
  const [edge, setEdge] = useState<{ x: number; y: number } | null>(null);
  useEffect(() => {
    const node = container.current;
    const timeScale = chart.current?.timeScale();
    if (!pulsing || !node || !timeScale) {
      setEdge(null);
      return;
    }
    // The chart applies an update and rescales on its next frame, so the
    // coordinates are read a frame later; read at once, the ring sat at the
    // previous quote's place (or vanished on a new bar, which had no x yet).
    let frame = 0;
    const place = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const point = livePoint.current;
        const x = point ? timeScale.timeToCoordinate(point.time as unknown as UTCTimestamp) : null;
        const y = point ? (priceSeries.current?.priceToCoordinate(point.price) ?? null) : null;
        setEdge(x === null || y === null ? null : { x, y });
      });
    };
    place();
    timeScale.subscribeVisibleLogicalRangeChange(place);
    const resize = new ResizeObserver(place);
    resize.observe(node);
    return () => {
      cancelAnimationFrame(frame);
      timeScale.unsubscribeVisibleLogicalRangeChange(place);
      resize.disconnect();
    };
  }, [pulsing, livePrice, liveSession, visible, ma50, ma200, resolvedTheme, height, markers]);

  // The measured span, placed from the chart's own coordinates as the heartbeat is.
  const [band, setBand] = useState<{ left: number; width: number } | null>(null);
  const fromTime = measure?.from.time ?? null;
  const toTime = measure?.to.time ?? null;
  useEffect(() => {
    const node = container.current;
    const timeScale = chart.current?.timeScale();
    if (!fromTime || !toTime || !node || !timeScale) {
      setBand(null);
      return;
    }
    const place = () => {
      const a = timeScale.timeToCoordinate(fromTime as unknown as UTCTimestamp);
      const b = timeScale.timeToCoordinate(toTime as unknown as UTCTimestamp);
      setBand(a === null || b === null ? null : { left: Math.min(a, b), width: Math.max(1, Math.abs(b - a)) });
    };
    place();
    timeScale.subscribeVisibleLogicalRangeChange(place);
    const resize = new ResizeObserver(place);
    resize.observe(node);
    return () => {
      timeScale.unsubscribeVisibleLogicalRangeChange(place);
      resize.disconnect();
    };
  }, [fromTime, toTime, visible, resolvedTheme, height]);

  useEffect(() => {
    if (!span) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setSpan(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [span]);

  // The session under the pointer, read from the chart's own time scale.
  const timeAt = (event: React.PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    return timeKey(chart.current?.timeScale().coordinateToTime(event.clientX - box.left) ?? undefined);
  };

  if (points.length === 0) {
    return (
      <p className="py-10 text-center text-sm text-muted-foreground">
        {decoded.ok
          ? "No price history published for this symbol yet."
          : "This symbol's price series could not be read. The scores on this page are unaffected."}
      </p>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        {/* A range longer than the series renders an identical chart under a
            different label, which reads as a bug. Max always stays. */}
        <div className="max-w-full overflow-x-auto overflow-y-hidden [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
          <SegmentedControl
            label="Chart range"
            value={rangeLabel}
            onChange={(label) => {
              setRangeLabel(label);
              setSpan(null);
            }}
            options={RANGES.filter(
              (entry) => entry.sessions === null || entry.sessions < points.length,
            ).map((entry) => {
              const value = returns[entry.label];
              return {
                value: entry.label,
                label: (
                  <span className="inline-flex items-baseline gap-1.5">
                    {entry.label}
                    {value === null ? null : (
                      <span className={cn("tabular text-[11px] font-medium", value >= 0 ? "text-positive" : "text-negative")}>
                        {formatPercent(value, Math.abs(value) >= 100 ? 0 : 1, true)}
                      </span>
                    )}
                  </span>
                ),
              };
            })}
          />
        </div>
        {/* Right-aligned only when it shares the row; a wrapped legend pinned
            right reads as detached from the buttons above it. */}
        <span className="flex w-full items-center gap-3 pt-1 text-[11px] text-muted-foreground sm:ml-auto sm:w-auto sm:pt-0">
          {/* The 200 DMA's colour follows the theme, as its line does. A fixed
              swatch matched the line only in dark mode. */}
          {/* An average needs a full window; with fewer sessions there is no line,
              so no key for it. Judged on the whole series, not the zoomed view. */}
          {points.length >= 50 ? <Swatch color={MA50_COLOR} label="50 DMA" /> : null}
          {points.length >= 200 ? (
            <Swatch color={palette(resolvedTheme === "dark").ma200} label="200 DMA" />
          ) : null}
        </span>
      </div>

      <div
        className="relative cursor-crosshair touch-pan-y select-none"
        onPointerDown={(event) => {
          if (event.button !== 0) return;
          const time = timeAt(event);
          if (!time) return;
          event.currentTarget.setPointerCapture(event.pointerId);
          setHeld(true);
          setSpan({ a: time, b: time });
        }}
        onPointerMove={(event) => {
          if (!held) return;
          const time = timeAt(event);
          if (time) setSpan((prev) => (prev ? { ...prev, b: time } : prev));
        }}
        onPointerUp={() => {
          setHeld(false);
          // A press with no drag measures nothing: it clears the last span.
          setSpan((prev) => (prev && prev.a === prev.b ? null : prev));
        }}
        onPointerCancel={() => {
          setHeld(false);
          setSpan(null);
        }}
      >
        <div
          ref={container}
          style={{ height }}
          role="img"
          aria-label="Price chart. Press and drag across it to read the return between two sessions; Escape clears it."
        />
        {measure && band ? (
          <span
            aria-hidden
            className={cn(
              "pointer-events-none absolute top-0 border-x",
              measure.pct >= 0 ? "border-positive/60 bg-positive/10" : "border-negative/60 bg-negative/10",
            )}
            style={{ left: band.left, width: band.width, height }}
          />
        ) : null}
        {measure ? (
          <div
            aria-live="polite"
            className="absolute left-2 top-2 z-10 flex flex-wrap items-center gap-x-2.5 gap-y-0.5 rounded-row border bg-popover/95 px-2.5 py-1.5 text-xs shadow-sm backdrop-blur"
          >
            <span className={cn("tabular text-sm font-semibold", measure.pct >= 0 ? "text-positive" : "text-negative")}>
              {formatPercent(measure.pct, 2, true)}
            </span>
            <span className="tabular">
              {formatMoney(measure.from.close, market)} → {formatMoney(measure.to.close, market)}
            </span>
            <span className="tabular text-muted-foreground">
              {formatDate(measure.from.time)} – {formatDate(measure.to.time)} · {measure.sessions} sessions
            </span>
            {!held ? (
              <button
                type="button"
                onPointerDown={(event) => event.stopPropagation()}
                onClick={() => setSpan(null)}
                aria-label="Clear the measured return"
                className="-mr-1 rounded p-0.5 text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <X className="size-3.5" aria-hidden />
              </button>
            ) : null}
          </div>
        ) : null}
        {pulsing && edge ? (
          // As the breadth chart draws it: a ring swelling from the end (r 3),
          // over it a dot (r 2) in a 2px ring of the card's colour.
          <span
            aria-hidden
            className="pointer-events-none absolute"
            style={{ left: edge.x, top: edge.y, color: palette(resolvedTheme === "dark").price }}
          >
            <span className="absolute -left-[3px] -top-[3px] size-1.5 rounded-full bg-current animate-heartbeat" />
            <span className="absolute -left-[2px] -top-[2px] size-1 rounded-full bg-current ring-2 ring-(--card)" />
          </span>
        ) : null}
      </div>

    </div>
  );
}

/** A chart event's session as the series keys it ("YYYY-MM-DD"), whichever form the library hands back. */
function timeKey(time: Time | undefined): string | null {
  if (time === undefined) return null;
  if (typeof time === "string") return time;
  if (typeof time === "number") return new Date(time * 1000).toISOString().slice(0, 10);
  return `${time.year}-${String(time.month).padStart(2, "0")}-${String(time.day).padStart(2, "0")}`;
}

/** Today's point on the price line and, where the vendor reports it, its volume so far. */
function drawLive(
  price: ISeriesApi<"Area">,
  volume: ISeriesApi<"Histogram">,
  point: { time: string; price: number; volume: number | null } | null,
) {
  if (!point) return;
  const time = point.time as unknown as UTCTimestamp;
  price.update({ time, value: point.price });
  if (point.volume !== null) volume.update({ time, value: point.volume });
}

function Swatch({ color, label }: { color: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span
        aria-hidden
        className="inline-block h-0.5 w-3.5 rounded-full"
        style={{ background: color }}
      />
      {label}
    </span>
  );
}
