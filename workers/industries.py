"""Industries: one row per industry with its level's returns, breadth, RS and rotation.

Published as R2 objects only, by tools/publish_market_breadth.py
(``DashboardRepository.put_industry_objects``): ``industries/{MARKET}/directory.json``,
the Market tab's Industries table, and one ``industries/{MARKET}/{slug}.json`` per
industry, its detail sheet (the level, the rotation trail, every member). Built from
the closes and breadth panels the publisher already holds. Design:
docs/industries_design.md.

Grouping: NSE's basic industry (``workers/nse_sectors.py``) where the publisher has
that classification, under NSE's sector; otherwise the snapshot's industry and sector
(Yahoo's, the US). A stock with no industry is left off.

Display evidence only: nothing here feeds a score. (Group RS as a score input was
tested and rejected in P11.) Every group is published; the page hides small ones.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import date

import numpy as np
import pandas as pd

from screener.numeric import round_half_up, round_series_half_up, safe_float
from screener.stage import RS_HORIZONS, classify_stages
from workers.market_breadth import UNDEFINED, _delta_list, encode_sessions
from workers.period_movers import period_changes
from workers.sectors import by_cap, close_panel, group_level, sector_slug

# Snapshot columns the industry objects read, beyond grouping and cap.
SNAPSHOT_FIELDS = ("company", "market_cap", "pct_change_1d", "stage")
# The level's change over these sessions to its last close, plus YTD (period_changes).
RETURN_LOOKBACKS = {"d1": 1, "w1": 5, "m1": 21, "m3": 63, "m6": 126, "y1": 252}
# % of members whose weekly close is above its EMA over this many weeks (the plan's 4w/20w/40w).
WEEKLY_EMAS = {"e4w": 4, "e20w": 20, "e40w": 40}
# % of members in Stage 2: breadth's own panel (workers/market_breadth.py), so it equals the Breadth page.
STAGE2_PANEL = "stage2"
WEEK_SESSIONS = 5
# RRG: RS-ratio is the industry-over-benchmark line, smoothed over two weeks, against its own
# half-year mean; RS-momentum is that ratio against itself a month back; both centred on 100.
# At 50 and 10 sessions unsmoothed, 42% of industries changed quadrant every week and a fifth of
# the changes were undone the next; now 20% and 8% (331 industries, 157 weeks to 22 Dec 2026).
# Longer still only repeats the RS rating.
SMOOTH_SESSIONS = 10
RATIO_SESSIONS = 126
MOMENTUM_SESSIONS = 21
# Weekly points in the detail object's rotation trail, the run's week last.
TRAIL_WEEKS = 8
# What a basic industry's page shows of each of its sub-industries.
SUB_FIELDS = ("slug", "name", "count", "d1", "m1", "y1", "rs", "rotation")
QUADRANTS = {
    (True, True): "leading",
    (True, False): "weakening",
    (False, False): "lagging",
    (False, True): "improving",
}


def industry_groups(rows, classified: dict[str, dict] | None = None) -> dict[str, dict]:
    """``{slug: {"name", "sector", "members"}}``, members largest cap first.

    ``classified`` is ``{symbol: {"basic", "sector", ...}}`` (the nse_sectors rows): when
    given, a stock's industry is its NSE basic industry and one NSE has not classified is
    left off. A name spelt two ways is one group under its commonest spelling, and its
    sector is the one most of its members carry.
    """
    spellings: dict[str, Counter] = {}
    sectors: dict[str, Counter] = {}
    members: dict[str, list] = {}
    for row in rows:
        if classified is None:
            name, sector = row.get("industry"), row.get("sector")
        else:
            entry = classified.get(row["symbol"]) or {}
            name, sector = entry.get("basic"), entry.get("sector")
        name = (name or "").strip()
        if not name:
            continue
        slug = sector_slug(name)
        spellings.setdefault(slug, Counter())[name] += 1
        if sector:
            sectors.setdefault(slug, Counter())[sector] += 1
        members.setdefault(slug, []).append(row)
    return {
        slug: {
            "name": spellings[slug].most_common(1)[0][0],
            "sector": sectors[slug].most_common(1)[0][0] if slug in sectors else None,
            "members": by_cap(group),
        }
        for slug, group in members.items()
    }


def sub_industry_groups(groups: dict[str, dict], tags: dict[str, tuple[str, str]] | None) -> dict[str, dict]:
    """``{slug: {"name", "sector", "parent", "members"}}``: each basic industry's Cupel
    sub-industries (``workers.sub_industries.sub_industries``), members largest cap first.

    Its slug is ``{basic}--{sub}``: a basic slug never holds "--", so the two levels cannot collide.
    A sub-industry is a group only when its basic industry has two or more: a basic industry
    the list leaves whole is already its own page. A stock tagged under another basic
    industry than the one it now has waits for its next tag.
    """
    out: dict[str, dict] = {}
    for parent, group in groups.items():
        named: dict[str, list] = {}
        for row in group["members"]:
            basic, sub = (tags or {}).get(row["symbol"], (None, None))
            if basic == group["name"]:
                named.setdefault(sub, []).append(row)
        if len(named) < 2:
            continue
        for sub, members in named.items():
            out[f"{parent}--{sector_slug(sub)}"] = {
                "name": sub, "sector": group["sector"], "parent": parent, "members": by_cap(members),
            }
    return out


def week_keys(days) -> list[int]:
    """Each day's ISO week as ``year * 100 + week``: in order, one value a week."""
    return [year * 100 + week for year, week, _ in (day.isocalendar() for day in days)]


def weekly_ema_flags(observations, sessions, symbols) -> dict[str, np.ndarray]:
    """``{key: (2 x symbol) int8}``: whether each symbol's weekly close is above its weekly EMA.

    Row 1 is the run's week (its close so far, as a weekly chart draws it), row 0 the
    week before. UNDEFINED where the symbol has fewer weekly closes than the EMA spans.
    """
    if not sessions:
        return {key: np.full((2, len(symbols)), UNDEFINED, np.int8) for key in WEEKLY_EMAS}
    closes = pd.DataFrame(close_panel(observations, sessions, symbols))
    weekly = closes.groupby(week_keys(sessions), sort=True).last()
    out = {}
    for key, span in WEEKLY_EMAS.items():
        ema = weekly.ewm(span=span, adjust=False, min_periods=span).mean()
        flags = np.where(ema.notna() & weekly.notna(), (weekly > ema).astype(np.int8), UNDEFINED)
        tail = flags[-2:].astype(np.int8)
        out[key] = np.vstack([np.full((2 - len(tail), len(symbols)), UNDEFINED, np.int8), tail])
    return out


def breadth_share(panel: np.ndarray, columns: list[int], position: int) -> int | None:
    """% of ``columns`` flagged at ``position`` among those the flag is defined for; None if none are."""
    if position < 0 or not columns:
        return None
    block = panel[position, columns]
    defined = int((block != UNDEFINED).sum())
    return int(round_half_up(100.0 * int((block == 1).sum()) / defined, 0)) if defined else None


def share_and_change(panel: np.ndarray, columns: list[int], position: int, back: int) -> tuple[int | None, int | None]:
    """The share at ``position`` and its change in points since ``position - back``."""
    now = breadth_share(panel, columns, position)
    then = breadth_share(panel, columns, position - back)
    return now, (now - then if now is not None and then is not None else None)


def level_rs(levels: np.ndarray) -> float | None:
    """The level's ``RS_HORIZONS`` weighted return (the screener's RS rule); None where it does not reach back."""
    if len(levels) <= max(sessions for sessions, _ in RS_HORIZONS):
        return None
    return float(sum(weight * (levels[-1] / levels[-1 - sessions] - 1.0) for sessions, weight in RS_HORIZONS))


def rs_ratings(raw: dict[str, float | None]) -> dict[str, int]:
    """Each defined raw return as a 1-99 percentile across the groups, as breadth rates stocks."""
    defined = pd.Series({key: value for key, value in raw.items() if value is not None}, dtype=float)
    if defined.empty:
        return {}
    ranks = 1.0 + 98.0 * defined.rank(pct=True, method="average")
    return {key: int(round_half_up(value, 0)) for key, value in ranks.items()}


def _rrg_point(ratio: float, momentum: float) -> dict:
    return {
        "quadrant": QUADRANTS[(bool(ratio >= 100), bool(momentum >= 100))],
        "rs_ratio": round_half_up(float(ratio), 2),
        "rs_momentum": round_half_up(float(momentum), 2),
    }


def rotation(days: list[date], levels: np.ndarray, benchmark: dict) -> tuple[dict | None, list[dict]]:
    """``(now, trail)``: the RRG position against ``benchmark`` ({date: close or (close, volume)}).

    ``trail`` is the position at the last session of each of the last ``TRAIL_WEEKS``
    weeks, oldest first, each with its date ``d``. ``(None, [])`` where it does not reach back.
    """
    closes = {day: value[0] if isinstance(value, tuple) else value for day, value in (benchmark or {}).items()}
    if not closes or len(days) < RATIO_SESSIONS + MOMENTUM_SESSIONS:
        return None, []
    bench = pd.Series(closes, dtype=float).sort_index().reindex(pd.Index(days, dtype=object)).ffill()
    relative = pd.Series(levels, index=bench.index) / bench.where(bench > 0)
    ratio = 100.0 * relative.rolling(SMOOTH_SESSIONS).mean() / relative.rolling(RATIO_SESSIONS).mean()
    momentum = 100.0 * ratio / ratio.shift(MOMENTUM_SESSIONS)
    defined = ratio.notna() & momentum.notna() & np.isfinite(ratio) & np.isfinite(momentum)
    if not defined.iloc[-1]:
        return None, []
    week_ends = pd.Series(days).groupby(week_keys(days), sort=True).last()
    trail = [
        {"d": day.isoformat(), **_rrg_point(ratio[day], momentum[day])}
        for day in list(week_ends)[-TRAIL_WEEKS:]
        if defined[day]
    ]
    return _rrg_point(ratio.iloc[-1], momentum.iloc[-1]), trail


def stage_mix(members) -> tuple[dict[str, int], str | None]:
    """``({stage: members}, dominant)`` from the snapshot's stage (the stock page's); a tie goes to the larger caps."""
    counts = Counter(row["stage"] for row in members if row.get("stage"))
    return dict(sorted(counts.items())), (counts.most_common(1)[0][0] if counts else None)


def encode_level(days: list[date], levels: np.ndarray) -> dict | None:
    """The level as the sector objects carry theirs: delta-encoded sessions and hundredths."""
    if len(days) < 2:
        return None
    hundredths = round_series_half_up(pd.Series(levels * 100), 0).astype(np.int64)
    return {
        "sessions": encode_sessions(days),
        "series": json.dumps({"c": _delta_list(hundredths)}, separators=(",", ":")),
    }


def _member(row) -> dict:
    """What the page names a member by; its figures are the screener's own row."""
    return {"s": row["symbol"], "c": row.get("company"), "d1": safe_float(row.get("pct_change_1d"))}


def member_subs(directory: dict) -> dict[str, str]:
    """``{symbol: sub-industry}`` for every stock in one: what its stock page names and links."""
    return {symbol: row["name"] for row in directory["industries"] if row["parent"] for symbol in row["m"]}


def live_weights(directory: dict, sector_weights: dict[str, dict]) -> dict[str, dict]:
    """Each industry in ``workers.sectors.member_weights``' shape, for ``live_sector_changes``.

    From what is already published: the directory names each industry's stocks and the sector
    weights hold every stock's cap at that same close.
    """
    caps = {symbol: cap for sector in sector_weights.values() for symbol, cap in sector["members"]}
    return {
        row["slug"]: {"last_session": directory.get("last_session"), "members": [[symbol, caps.get(symbol)] for symbol in row.get("m") or []]}
        for row in directory["industries"]
    }


def build_industries(
    observations, sessions, rows, *, prepared, benchmark_points=None, run_date=None, classified=None, sub_tags=None,
):
    """``(directory, {slug: industry})``: the table, largest group first, and each group's detail.

    Each basic industry is a row (``parent`` None) and so is each of its sub-industries
    (``parent`` its basic industry's slug, ``sub_tags`` as ``sub_industry_groups`` takes them).
    RS ratings rank a row among the rows of its own level.

    ``prepared`` is ``market_breadth.breadth_panels``' ``(symbols, panels)`` over the same
    ``sessions``. Like the sector pages, everything ends on the run's session, so a
    member's cap and the level's last close are the same day's.
    """
    symbols, panels = prepared
    upto = [day for day in sessions if not run_date or day.isoformat() <= run_date]
    position = len(upto) - 1
    breadth_column = {symbol: index for index, symbol in enumerate(symbols)}
    basics = industry_groups(rows, classified)
    groups = {**basics, **sub_industry_groups(basics, sub_tags)}
    grouped = sorted({row["symbol"] for group in groups.values() for row in group["members"]})
    weekly_column = {symbol: index for index, symbol in enumerate(grouped)}
    weekly = weekly_ema_flags(observations, upto, grouped)

    table, details, raw = [], {}, {"basic": {}, "sub": {}}
    for slug, group in groups.items():
        members = group["members"]
        days, levels = group_level(observations, upto, members)
        closes = pd.Series(levels, index=days)
        returns = (
            period_changes(closes, RETURN_LOOKBACKS) if len(closes) > 1 else dict.fromkeys([*RETURN_LOOKBACKS, "ytd"])
        )
        weekly_columns = [weekly_column[row["symbol"]] for row in members]
        breadth = {}
        for key, panel in weekly.items():
            breadth[key], breadth[f"{key}_w"] = share_and_change(panel, weekly_columns, 1, 1)
        stage2_columns = [breadth_column[row["symbol"]] for row in members if row["symbol"] in breadth_column]
        breadth["s2"], breadth["s2_w"] = share_and_change(panels[STAGE2_PANEL], stage2_columns, position, WEEK_SESSIONS)
        stages, dominant = stage_mix(members)
        now, trail = rotation(days, levels, benchmark_points)
        raw["sub" if group.get("parent") else "basic"][slug] = level_rs(levels)
        entry = {
            "slug": slug,
            "name": group["name"],
            "sector": group["sector"],
            "parent": group.get("parent"),
            "count": len(members),
            "stage": classify_stages(levels).iloc[-1] if len(levels) else None,
            "dominant_stage": dominant,
            **returns,
            **breadth,
            "rotation": now,
        }
        table.append(entry)
        details[slug] = {
            "entry": entry,
            "stages": stages,
            "level": encode_level(days, levels),
            "trail": trail,
            "members": [_member(row) for row in members],
        }
    ratings = {**rs_ratings(raw["basic"]), **rs_ratings(raw["sub"])}
    for entry in table:
        entry["rs"] = ratings.get(entry["slug"])
    table.sort(key=lambda entry: (-entry["count"], entry["slug"]))
    # A basic industry's page lists its sub-industries; a sub-industry's page names its parent.
    for entry in table:
        parent = entry["parent"]
        if parent:
            details[parent].setdefault("subs", []).append({key: entry[key] for key in SUB_FIELDS})
            details[entry["slug"]]["parent_name"] = groups[parent]["name"]
    last_session = upto[-1].isoformat() if upto else None
    # Each row names its stocks, so an industry's page draws its header and its stocks from the table
    # the browser already holds, and only the charts wait for the industry's own object.
    directory = {
        "run_date": run_date, "last_session": last_session,
        "industries": [{**entry, "m": [row["symbol"] for row in groups[entry["slug"]]["members"]]} for entry in table],
    }
    objects = {
        slug: {"run_date": run_date, "last_session": last_session, **detail.pop("entry"), **detail}
        for slug, detail in details.items()
    }
    return directory, objects
