"""NSE's industry classification for every NSE-listed stock, for the sector pages.

NSE classifies each security on four levels -- macro-economic sector (12),
sector (22, the scheme NSDL's FPI report uses), industry and basic industry --
and states them only in the stock's own quote (``secInfo.macro``, ``sector``,
``industryInfo``, ``basicIndustry``); no file lists them all. So this worker
asks the quote for each symbol of the latest snapshot, within a time budget per
run: unclassified symbols first, then each again after ``RECHECK_DAYS``, since a
company is reclassified rarely. An SME stock is quoted under its own series
(SM/ST/SZ), a mainboard stock under EQ (BE/BZ for one in the trade-for-trade
segment), so each series is tried in turn until one answers.

The result is the R2 object ``live/NSE/nse-sectors.json`` (one row per symbol,
its own store, no table), which ``tools/publish_market_breadth.py`` reads to
group the sector and industry pages. It holds the names as NSE states them; a reader
that groups by them takes ``on_current_scheme``. A BSE-only name
(``SYMBOL.BO``) has no NSE quote and is not asked. Display evidence only:
nothing scores on it.
"""

from __future__ import annotations

import argparse
import contextlib
import logging
import re
import time
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from typing import Any

from screener.markets import is_bse_only

logger = logging.getLogger(__name__)

RECHECK_DAYS = 30
TIME_BUDGET_SECONDS = 150
# This many symbols asked in a row with none classified means the endpoint, not the symbols, failed.
FAILED_STREAK = 20
# A timed-out or dropped request is tried this many times in all, RETRY_PAUSE_SECONDS longer each time.
ATTEMPTS = 3
RETRY_PAUSE_SECONDS = 10.0
REQUEST_PAUSE_SECONDS = 0.4
MAINBOARD_SERIES = ("EQ", "BE", "BZ")
SME_SERIES = ("SM", "ST", "SZ")
# NSE's sectors since its 2023 classification: the 22 the sector pages are. The quote of a
# stock "Permitted to trade" (listed elsewhere) can still carry the scheme before it, in
# capitals: AUTOMOBILE, TEXTILES, SERVICES (10 stocks, 27 Dec 2026). See ``on_current_scheme``.
SECTORS = (
    "Automobile and Auto Components", "Capital Goods", "Chemicals", "Construction",
    "Construction Materials", "Consumer Durables", "Consumer Services", "Diversified",
    "Fast Moving Consumer Goods", "Financial Services", "Forest Materials", "Healthcare",
    "Information Technology", "Media Entertainment & Publication", "Metals & Mining",
    "Oil Gas & Consumable Fuels", "Power", "Realty", "Services", "Telecommunication",
    "Textiles", "Utilities",
)
# Placed by the owner over NSE's own basic industry, or where NSE gives none (27 Dec 2026). What each files as its
# largest business: AZAD turbine airfoils, BEML dozers and dump trucks 41% (defence vehicles 35%), DYNAMATECH aircraft
# structures 50%, MTARTECH fuel-cell equipment 70%, VINYAS electronics manufacturing; HIGHENE lists on BSE alone.
# AVALON assembles circuit boards (100%), as SYRMA and KAYNES do, which NSE has under Industrial Products.
PLACED = {
    **dict.fromkeys(("AZAD", "BEML", "DYNAMATECH", "HIGHENE.BO", "MTARTECH", "VINYAS"), "Aerospace & Defense"),
    "AVALON": "Industrial Products",
}
LEVELS = {"macro": "macro", "sector": "sector", "industry": "industryInfo", "basic": "basicIndustry"}


def classification(quote: dict[str, Any]) -> dict[str, str] | None:
    """The four levels from a quote record; None when it carries no sector."""
    info = (quote or {}).get("secInfo") or {}
    out = {key: str(info.get(field) or "").strip() for key, field in LEVELS.items()}
    return out if out["sector"] else None


def _words(name: str) -> tuple[str, ...]:
    """A name without its punctuation, which NSE varies; case is kept, since it tells the two schemes apart."""
    return tuple(re.findall(r"\w+", name))


def sector_slug(name: str) -> str:
    """'Oil, Gas & Consumable Fuels' -> 'oil-gas-consumable-fuels' (lib/indices.mjs' rule)."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower().replace("&", "")).strip("-")


def on_current_scheme(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """``{symbol: row}`` for the stocks NSE's current scheme classifies: what a page may group by.

    A row on the retired scheme takes the classification NSE gives the basic industry of the
    same name today ("HOSPITAL" -> "Hospital"); one with no such name is left out, as unclassified.
    A stock in ``PLACED`` takes its named industry's the same way. A sector is spelt as in ``SECTORS``.
    NSE's own JSON holds U+FFFD where a dash was lost
    ("Dealers\ufffd\ufffd\ufffdCommercial Vehicles"), one per byte: a run of them is written " - ".
    """
    sectors = {_words(name): name for name in SECTORS}
    out: dict[str, dict[str, Any]] = {}
    retired, today = [], {}
    for row in rows:
        row = {key: re.sub(r"\s*\ufffd+\s*", " - ", value) if isinstance(value, str) else value
               for key, value in row.items()}
        sector = sectors.get(_words(row.get("sector") or ""))
        if sector:
            out[row["symbol"]] = {**row, "sector": sector}
            if row.get("basic"):
                today.setdefault(sector_slug(row["basic"]), {**{level: row.get(level) for level in LEVELS}, "sector": sector})
        elif row.get("sector"):
            retired.append(row)
    for row in retired:
        if levels := today.get(sector_slug(row.get("basic") or "")):
            out[row["symbol"]] = {**row, **levels}
        else:
            logger.info("%s is on NSE's retired scheme (%s): unclassified", row["symbol"], row.get("basic"))
    for symbol, basic in PLACED.items():
        if levels := today.get(sector_slug(basic)):
            out[symbol] = {**out.get(symbol, {"symbol": symbol}), **levels}
    return out


def classify(quote: Callable[[str, str], dict[str, Any]], symbol: str, sme: bool) -> dict[str, str] | None:
    """The symbol's classification, or None."""
    return from_quote(quote, symbol, sme, classification)


def from_quote(quote: Callable[[str, str], dict[str, Any]], symbol: str, sme: bool, read: Callable[[dict[str, Any]], Any]) -> Any:
    """What ``read`` finds in the quote of the first series NSE quotes the symbol under that has it, or None.

    A series the symbol does not trade in answers with an empty body or a 404,
    which the client raises as a decode or lookup error or as a ConnectionError
    naming the 404; anything else (a dropped session, a refusal) is not about
    this symbol and is raised.
    """
    for series in (*SME_SERIES, *MAINBOARD_SERIES) if sme else (*MAINBOARD_SERIES, *SME_SERIES):
        try:
            found = read(quote(symbol, series))
        except (ValueError, KeyError, IndexError, TypeError):
            continue
        except ConnectionError as exc:
            if " 404:" in str(exc):
                continue
            raise
        if found:
            return found
    return None


def due(universe: Iterable[tuple[str, bool]], held: dict[str, dict[str, Any]], today: date) -> list[tuple[str, bool]]:
    """Symbols to ask this run: never asked first, then the oldest check past RECHECK_DAYS."""
    stale = (today - timedelta(days=RECHECK_DAYS)).isoformat()
    fresh, old = [], []
    for symbol, sme in universe:
        if is_bse_only(symbol):
            continue
        checked = (held.get(symbol) or {}).get("checked")
        if not checked:
            fresh.append((symbol, sme))
        elif checked < stale:
            old.append((checked, symbol, sme))
    return fresh + [(symbol, sme) for _, symbol, sme in sorted(old)]


class Exchange:
    """NSE quotes over a session that is opened afresh when it stops answering.

    NSE's session cookies last minutes: a run asked ~530 quotes over six
    minutes, then every request timed out, however long it waited (22 Nov
    2026). A new session (a new warm-up request) answers again.
    """

    def __init__(self, open_session: Callable[[], Any]):
        self._open, self._nse = open_session, None

    def open(self) -> None:
        self.close()
        self._nse = self._open()

    def quote(self, symbol: str, series: str) -> dict[str, Any]:
        if self._nse is None:
            self.open()
        return self._nse.quote(symbol, series)

    def close(self) -> None:
        if self._nse is not None:
            with contextlib.suppress(Exception):  # closing a session that already failed
                self._nse.exit()
            self._nse = None


def _patiently(retry_pause: float, renew: Callable[[], None] | None, ask: Callable[..., Any], *args: Any) -> Any:
    """``ask(*args)``, again on a new session after a pause when the exchange times out or drops it.

    The last failure is raised.
    """
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return ask(*args)
        except (TimeoutError, ConnectionError) as exc:
            if attempt == ATTEMPTS or " 404:" in str(exc):
                raise
            logger.info("NSE quote failed (%s); trying again on a new session", exc)
            time.sleep(retry_pause * attempt)
            if renew is not None:
                renew()
    return None


def run(
    repo,
    quote: Callable[[str, str], dict[str, Any]],
    *,
    today: date | None = None,
    budget_seconds: float = TIME_BUDGET_SECONDS,
    pause: float = REQUEST_PAUSE_SECONDS,
    retry_pause: float = RETRY_PAUSE_SECONDS,
    renew: Callable[[], None] | None = None,
    dry_run: bool = False,
) -> dict[str, int]:
    today = today or date.today()
    counts = {"asked": 0, "classified": 0, "unclassified": 0, "held": 0}
    try:
        body = repo.nse_sectors_object()
    except Exception as exc:  # never overwrite an object that could not be read
        logger.warning("NSE sectors not refreshed: the object is unreadable (%s)", exc)
        return counts
    held = {row["symbol"]: row for row in (body or {}).get("rows") or [] if row.get("symbol")}

    _, snapshot = repo.latest_snapshot_fields(("is_sme",))
    todo = due(((row["symbol"], bool(row.get("is_sme"))) for row in snapshot), held, today)
    deadline = time.monotonic() + budget_seconds
    learnt: dict[str, dict[str, Any]] = {}
    streak = 0
    try:
        for symbol, sme in todo:
            if time.monotonic() > deadline:
                break
            found = _patiently(retry_pause, renew, classify, quote, symbol, sme)
            counts["asked"] += 1
            counts["classified" if found else "unclassified"] += 1
            streak = 0 if found else streak + 1
            # An unclassified symbol is stamped too, so it waits RECHECK_DAYS like the rest.
            learnt[symbol] = {"symbol": symbol, **(found or {}), "checked": today.isoformat()}
            if streak >= FAILED_STREAK:
                raise RuntimeError(f"{streak} symbols in a row unclassified")
            time.sleep(pause)
    except Exception as exc:  # the session or the endpoint failed: keep what this run did learn
        logger.warning("NSE quotes stopped after %d symbols (%s)", counts["asked"], exc)
        # The failed streak is the endpoint's doing, not the symbols': none of it is stamped.
        for symbol in list(learnt)[len(learnt) - streak:] if streak else []:
            del learnt[symbol]
    held.update(learnt)

    counts["held"] = sum(1 for row in held.values() if row.get("sector"))
    logger.info(
        "NSE sectors: asked %d (%d classified, %d not), %d of %d left, %d symbols classified in all",
        counts["asked"], counts["classified"], counts["unclassified"],
        len(todo) - counts["asked"], len(todo), counts["held"],
    )
    if learnt and not dry_run:
        repo.put_nse_sectors_object(sorted(held.values(), key=lambda row: row["symbol"]))
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--market", default="NSE")
    parser.add_argument("--budget-seconds", type=float, default=TIME_BUDGET_SECONDS)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.market != "NSE":
        logger.info("NSE sectors: nothing to do for %s", args.market)
        return 0

    from tempfile import TemporaryDirectory

    from storage.dashboard_repository import DashboardRepository
    from workers.upcoming_events import open_session

    repo = DashboardRepository.from_environment(args.market)
    with TemporaryDirectory(prefix="nse_sectors_") as folder:
        exchange = Exchange(lambda: open_session(folder))
        try:
            exchange.open()
        except Exception as exc:  # a refused warm-up: nothing to read this run, not a failed step
            logger.warning("Exchange session not opened (%s); nothing read this run", exc)
            return 0
        try:
            run(repo, exchange.quote, budget_seconds=args.budget_seconds, renew=exchange.open, dry_run=args.dry_run)
        finally:
            exchange.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
