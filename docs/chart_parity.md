# Stock page chart: what aayq has, what we have

aayq.in's company chart (read 6 Dec 2026, signed in, CUPID) against our candles
(`dashboard/components/stock/candle-chart.tsx`). aayq draws on Lightweight Charts with
tools of its own; ours is KLineChart. "Built" means on the branch and drawn in the
browser (CUPID and AAPL, at 375, 768 and 1280 px), except snapshot, full screen and
remove all, which the in-app browser blocks (download, Fullscreen API, `confirm`), and
the magnet; "Later" is not started.

| Area | aayq | Ours |
|---|---|---|
| Intervals | D, W, M | Built: 5m, 15m, 1h, D, W, M (aayq has no intraday) |
| Chart type | Candles, Hollow candles, Volume candles, Heikin Ashi, Bars, Line, Area, Renko, Volume footprint | Built: Candles, Hollow, Bars, Line, Area, Heikin Ashi. Later: Volume candles, Renko. No: volume footprint (needs trades at each price; Yahoo has none, and aayq has daily bars only) |
| Ranges | 3M, 6M, 1Y, 3Y, Max | Built |
| Scale | Regular, Logarithmic, Percent, Indexed to 100 | Built: Regular, Log, Percent. Later: Indexed to 100 |
| Indicators: averages | SMA, EMA, WMA, VWMA, RMA, MA sets, weekly MA on daily | Built: SMA, EMA. Later: the rest |
| Indicators: trend | ADX, DMI, Parabolic SAR, Supertrend, Index line, CPR | Built: DMI (with ADX), SAR. Later: Supertrend, index line, CPR |
| Indicators: momentum | RSI, MACD, CCI, ROC, RS line, RS rating, EPS line, result grades, call tone, upcoming results | Built: RSI, MACD, CCI, ROC, RS line (vs sector), RS rating (the screener's, since its first run). Later: EPS line, result and call markers |
| Indicators: volatility | Bollinger, ATR, ADR % | Built: Bollinger. Later: ATR, ADR % |
| Indicators: volume | Volume, OBV, FinallyNitin volume, insider trades | Built: Volume, OBV. Later: insider markers |
| Indicator templates | Save / load | Later (the chosen indicators are remembered per browser) |
| Lines | Trend, Ray, Info line, Extended, Trend angle, Horizontal line, Horizontal ray, Vertical, Cross line | Built: all but Trend angle |
| Channels | Parallel, Regression trend, Flat top/bottom, Disjoint | Built: Parallel, Price channel. Later: the rest |
| Pitchforks | Pitchfork, Schiff, Modified Schiff, Inside | Later |
| Fibonacci | Retracement, Trend-based extension, Channel, Time zone, Speed resistance fan, Trend-based time | Built: Retracement, Extension, Time zone, Speed resistance fan. Later: the rest |
| Patterns | XABCD, Head and shoulders, ABCD, Triangle | Built |
| Forecasting | Long position, Short position | Built |
| Volume-based | Anchored VWAP, Fixed range / anchored volume profile | Built: Anchored VWAP. Later: volume profiles |
| Measurers | Price range, Date range, Date and price range, Measure | Built |
| Brushes, arrows, shapes | Brush, Highlighter, 4 arrows, Rectangle, Circle, Ellipse, Triangle, Path, Polyline, Rotated rectangle, Arc, Curve | Built: Brush, Arrow, Arrow up, Arrow down, Rectangle, Circle, Triangle. Later: the rest |
| Text and notes | Text, Note, Callout, Price label, Price note, Pin, Flag, Anchored text/note, Comment, Signpost | Built: Text, Note, Price label. Later: the rest |
| Icons and emoji | Yes | Later |
| Cursor | Cross, Dot, Arrow, Demonstration, Eraser | Cross only |
| Rail controls | Zoom in/out, Magnet (off/weak/strong), Stay in drawing mode, Lock all, Hide all, Undo/Redo, Delete selected, Remove all | Built: all but Undo/Redo |
| Top bar | Snapshot, Full screen | Built |
| Layout | 1-8 charts, synced | Later |
| Bar replay | Yes | Later |
| Settings dialog | Status line, scales, canvas, precision | Later |
| Drawings kept | Account | This browser (localStorage) |
