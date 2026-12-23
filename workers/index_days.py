"""The whole day's line of every NSE index, from the exchange's own index charts.

The live-quotes run adds one level a run to ``live/NSE/index-days.json``, which costs no request
of its own but knows nothing from before the first run, or of a run that was missed. This reads
the day itself -- one request an index, ~5 s for 122 (23 Dec 2026) -- so it is asked only for a
day with a hole in it (``workers/live_quotes.py publish_index_days``) and once after the close
(``workers/index_bars.py``), never on every run. Its levels agree with Yahoo's five-minute line
of Nifty 50 to 0.004% on average.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from screener.markets import NSE, MarketProfile, resolve
from workers.index_bars import NSE_HEADERS, index_slug, name_key

logger = logging.getLogger(__name__)

NSE_CHART_URL = "https://www.nseindia.in/api/NextApi/apiClient"
STEP = timedelta(minutes=5)
WORKERS = 6
# Refusals after which the exchange is left alone: it blocked every script once (3 Dec 2026).
MAX_FAILURES = 5
# A run every five minutes: two missed, or a start this late, is a hole worth asking about.
MAX_GAP = timedelta(minutes=11)

ChartFetcher = Callable[[str], Any]
Day = tuple[list[int], dict[str, list[float | None]]]


def session_hours(session: str, profile: MarketProfile) -> tuple[datetime, datetime]:
    zone = ZoneInfo(profile.timezone)
    return tuple(  # type: ignore[return-value]
        datetime.fromisoformat(f"{session}T{clock}").replace(tzinfo=zone)
        for clock in (profile.session_open, profile.session_close)
    )


def has_hole(times: list[int], session: str, profile: MarketProfile) -> bool:
    """Whether a day's ``times`` start late or skip more than ``MAX_GAP``."""
    start = int(session_hours(session, profile)[0].timestamp())
    marks = [start, *times]
    return any(b - a > MAX_GAP.total_seconds() for a, b in zip(marks, marks[1:], strict=False))


def day_levels(payload: Any, session: str, profile: MarketProfile) -> dict[int, float]:
    """``{epoch: level}`` every five minutes of ``session`` from one index's chart.

    The chart stamps the exchange's wall clock as if it were UTC, and tags each level: ``NM`` is
    a traded one, the pre-open's and the closing auction's indications are left out. The close's
    mark takes the last traded level, which the auction settles after 15:30.
    """
    data = payload.get("data") if isinstance(payload, dict) else None
    zone = ZoneInfo(profile.timezone)
    traded = [
        (datetime.fromtimestamp(row[0] / 1000, UTC).replace(tzinfo=zone), float(row[1]))
        for row in (data or {}).get("grapthData") or []
        if row[2] == "NM" and row[1]
    ]
    traded = [row for row in traded if row[0].date().isoformat() == session]
    out: dict[int, float] = {}
    if not traded:
        return out
    mark, close = session_hours(session, profile)
    while mark <= min(close, traded[-1][0]):
        seen = [level for at, level in traded if at <= mark or mark == close]
        if seen:
            out[int(mark.timestamp())] = seen[-1]
        mark += STEP
    return out


def index_symbols(payload: Any) -> dict[str, str]:
    """``{name_key: the name its chart is asked by}`` from ``allIndices``."""
    rows = payload.get("data") if isinstance(payload, dict) else None
    return {name_key(str(row.get("index") or "")): row["indexSymbol"] for row in rows or [] if row.get("indexSymbol")}


def whole_day(names: Iterable[str], payload: Any, session: str, fetch: ChartFetcher, profile: MarketProfile | None = None) -> Day | None:
    """Every named index's levels at the day's shared five-minute marks, null where one has none."""
    profile = profile or resolve(NSE)
    symbols = index_symbols(payload)
    failures: list[str] = []

    def read(name: str) -> tuple[str, dict[int, float]]:
        symbol = symbols.get(name_key(name))
        if symbol is None or len(failures) >= MAX_FAILURES:
            return name, {}
        try:
            return name, day_levels(fetch(symbol), session, profile)
        except Exception as error:  # noqa: BLE001 -- one index's line is not worth the run
            failures.append(name)
            logger.warning("Day line for %s not read: %s", name, error)
            return name, {}

    with ThreadPoolExecutor(WORKERS) as pool:
        found = {index_slug(name): levels for name, levels in pool.map(read, dict.fromkeys(names)) if levels}
    if not found:
        return None
    times = sorted({at for levels in found.values() for at in levels})
    logger.info("Day lines read for %d indices, %d marks", len(found), len(times))
    return times, {slug: [levels.get(at) for at in times] for slug, levels in found.items()}


def nse_chart(symbol: str, get: Callable[..., Any] | None = None) -> Any:
    """One index's chart of the current (or last) session, as the exchange serves it."""
    if get is None:
        import requests

        get = requests.get
    response = get(
        NSE_CHART_URL, params={"functionName": "getGraphChart", "type": symbol, "flag": "1D"}, headers=NSE_HEADERS, timeout=15
    )
    response.raise_for_status()
    return response.json()


def day_object(day: Day, session: str) -> dict[str, Any]:
    """``live/NSE/index-days.json`` (dashboard/lib/index-lines.mjs dayLines reads it)."""
    times, lines = day
    return {"market": NSE, "written_at": datetime.now(UTC).isoformat(timespec="seconds"), "session": session, "t": times, "c": lines}
