"""Each tracked index's largest rises and falls over a week, a month, a year and
the year to date, at the close.

Built by tools/publish_market_breadth.py from the price history it already
holds for breadth, and written to R2 as ``live/{MARKET}/period-movers.json``.
The Movers page reads it in the browser for every period but the day, which
stays on the five-minute quotes. The lookbacks are the screener's own
(``calculate_pct_return``: 5, 21 and 252 sessions), so a stock's 1M here is its
1M on the stock page. Display evidence only: nothing scores it, and it carries
no rating.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd

from screener.market_data import TechnicalEnhancer
from screener.numeric import round_half_up
from workers.market_breadth import _as_series

# Sessions back for each period; "ytd" is measured from the last close of the previous year.
LOOKBACKS = {"w1": 5, "m1": 21, "y1": 252}
PERIODS = (*LOOKBACKS, "ytd")
# The Movers page shows ten a side and twenty-five once expanded.
LIMIT = 25


def period_changes(closes: pd.Series, lookbacks: dict[str, int] = LOOKBACKS) -> dict[str, float | None]:
    """Percent change over each period to the last close; None where the history is too short."""
    out: dict[str, float | None] = {}
    for key, sessions in lookbacks.items():
        change = TechnicalEnhancer.calculate_pct_return(closes, sessions)
        out[key] = None if pd.isna(change) else round_half_up(float(change), 2)
    year = closes.index[-1].year
    before = closes[[day.year < year for day in closes.index]]
    out["ytd"] = round_half_up((float(closes.iloc[-1]) / float(before.iloc[-1]) - 1) * 100, 2) if len(before) else None
    return out


def period_movers(
    observations: dict[str, Any],
    sessions: list[date],
    members: list[dict[str, Any]],
    *,
    names: dict[str, str],
    rated: set[str],
    limit: int = LIMIT,
) -> list[dict[str, Any]]:
    """One row per index, in display order: its member count and, per period, the
    largest `limit` gainers and losers among members that closed on the last of
    `sessions`. A stock that did not trade that session is left out of every list."""
    if not sessions:
        return []
    as_of, session_set = sessions[-1], set(sessions)
    figures: dict[str, tuple[float, dict[str, float | None]]] = {}
    for symbol in {row["symbol"] for row in members}:
        closes = _as_series(observations.get(symbol) or {}, session_set)
        if closes is not None and closes.index[-1] == as_of:
            figures[symbol] = (round_half_up(float(closes.iloc[-1]), 2), period_changes(closes))

    indices: dict[str, list[dict[str, Any]]] = {}
    for row in sorted(members, key=lambda r: (r["position"], r["index_name"])):
        indices.setdefault(row["index_name"], []).append(row)

    def mover(row: dict[str, Any], period: str) -> dict[str, Any]:
        price, changes = figures[row["symbol"]]
        return {"symbol": row["symbol"], "company": names.get(row["symbol"]) or row.get("company"),
                "price": price, "change_pct": changes[period], "rated": row["symbol"] in rated}

    out = []
    for name, rows in indices.items():
        periods = {}
        for period in PERIODS:
            moved = [r for r in rows if r["symbol"] in figures and figures[r["symbol"]][1][period] is not None]
            moved.sort(key=lambda r: figures[r["symbol"]][1][period])
            periods[period] = {
                "gainers": [mover(r, period) for r in reversed(moved) if figures[r["symbol"]][1][period] > 0][:limit],
                "losers": [mover(r, period) for r in moved if figures[r["symbol"]][1][period] < 0][:limit],
            }
        out.append({"name": name, "members": len(rows), "periods": periods})
    return out
