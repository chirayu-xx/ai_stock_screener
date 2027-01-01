"""PostgREST adapter for the dashboard read model.

Kept separate from `SupabaseRepository`, which owns private transcript data.
The two touch disjoint tables and have different failure expectations: a
transcript write loss is a research-evidence loss, while a dashboard write loss
only means the site serves the previous run behind a staleness banner.
"""

from __future__ import annotations

import gzip
import json
import logging
import os
import time
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

import requests

from screener.markets import DEFAULT_MARKET
from screener.markets import resolve as resolve_market
from screener.numeric import round_half_up, safe_float
from storage.d1_backend import table_session
from storage.object_backend import MIRROR_TIMEOUT_SECONDS, open_object_store, r2_from_env

logger = logging.getLogger(__name__)

#: The search object's fields: never a rating, rank or score (lib/ratings.mjs).
SEARCH_FIELDS = ("symbol", "company", "logo_domain", "sector")
# What a feed page filters and labels a company by (dashboard/lib/event-filters.mjs, the Results
# cards): no rating, rank or score, since every viewer reads the object.
FACT_FIELDS = ("symbol", "company", "industry", "market_cap", "median_turnover_20d_inr", "pe_ratio", "logo_domain")
# What a Concalls row shows (dashboard/components/concalls/concall-row.tsx); the calls an unfiltered page lists.
CONCALL_FIELDS = ("symbol", "company", "quarter", "kind", "call_date", "source", "outlook_score", "highlights",
                  "management_stance", "management_stance_quote")
CONCALLS_LATEST = 150
UPCOMING_DATES = ("next_result_date", "next_call_at", "next_call_date")

# A snapshot row is ~150 typed columns, so a batch of rows is large in bytes
# even though the row count is modest. Chunks are sized for request-body
# limits rather than row count.
DEFAULT_CHUNK_SIZE = 200

# A price-series row carries three encoded arrays and runs 20-30 KB, so the
# snapshot chunk size would produce a ~6 MB request body.
PRICE_SERIES_CHUNK_SIZE = 25

#: Parallel object transfers. One series is one object, so a full publish is a
#: few thousand small requests; sixteen at a time keeps it to about a minute.
STORAGE_WORKERS = 16

#: Snapshot rows deleted per statement when pruning. A row was ~27 KB while it
#: carried its payload, and a whole run (~2,300 rows) in one statement outran
#: the database's statement timeout; 250 stays well inside it.
PRUNE_BATCH_SIZE = 250

#: Pause before each retry of an idempotent write that hit a transient network
#: error. Doubles each time: 5, 10, 20 seconds.
RETRY_BACKOFF_SECONDS = 5

#: Gateway answers that mean the database was briefly unreachable, not that
#: the request was wrong: Cloudflare's 520-524 in front of Supabase, and the
#: proxy's own 502-504. Retried like a timeout (NSE publish, 26 Oct 2026: one
#: 520 on a snapshot chunk failed the run).
TRANSIENT_STATUS_CODES = frozenset({502, 503, 504, 520, 521, 522, 523, 524})


def chunked(rows: list[dict[str, Any]], size: int) -> Iterator[list[dict[str, Any]]]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


def fii_dii_years(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Calendar-year totals per category from daily FII/DII rows, newest year first."""
    years: dict[tuple[int, str], dict[str, Any]] = {}
    for row in rows:
        key = (int(str(row["session_date"])[:4]), row["category"])
        total = years.setdefault(key, {"year": key[0], "category": key[1], "buy_value": 0.0,
                                       "sell_value": 0.0, "net_value": 0.0, "sessions": 0})
        for field in ("buy_value", "sell_value", "net_value"):
            total[field] += safe_float(row.get(field)) or 0.0
        total["sessions"] += 1
    return [{**total, **{f: round_half_up(total[f], 2) for f in ("buy_value", "sell_value", "net_value")}}
            for _, total in sorted(years.items(), key=lambda item: (-item[0][0], item[0][1]))]


class DashboardRepository:
    """Read-model writer for one market.

    The repository is market-scoped rather than taking a market argument on
    every method: a publisher process loads exactly one market's run, so
    binding it once at construction removes a dozen chances to forget the
    filter. Every read is narrowed to ``self.market`` and every write is
    stamped with it.
    """

    def __init__(
        self,
        url: str,
        service_role_key: str,
        timeout_seconds: int = 60,
        market: str = DEFAULT_MARKET,
    ):
        if not url or not service_role_key:
            raise ValueError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required")
        self.base_url = f"{url.rstrip('/')}/rest/v1"
        self._objects = open_object_store(url, service_role_key, timeout_seconds)
        # Raises on an unknown code, so a typo cannot publish a US run into the
        # NSE market.
        self.market = resolve_market(market).code
        self.timeout_seconds = timeout_seconds
        self.session = table_session()
        self.headers = {
            "apikey": service_role_key,
            "Authorization": f"Bearer {service_role_key}",
            "Content-Type": "application/json",
        }

    @classmethod
    def from_environment(cls, market: str | None = None) -> DashboardRepository:
        return cls(
            os.getenv("SUPABASE_URL", ""),
            os.getenv("SUPABASE_SERVICE_ROLE_KEY", ""),
            int(os.getenv("SUPABASE_TIMEOUT_SECONDS", "60")),
            market or os.getenv("MARKET", DEFAULT_MARKET),
        )

    # -- market scoping -----------------------------------------------------

    def _scoped(self, params: dict[str, Any]) -> dict[str, Any]:
        """Narrow a PostgREST query to this repository's market."""
        return {**params, "market": f"eq.{self.market}"}

    def _stamped(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Stamp rows with this repository's market before a write."""
        return [{**row, "market": self.market} for row in rows]

    def _request(self, method: str, path: str, *, retries: int = 0, **kwargs: Any) -> Any:
        """One PostgREST call.

        ``retries`` re-sends after a connection error, a timeout or a gateway
        error (``TRANSIENT_STATUS_CODES``). Pass it only for idempotent calls --
        an upsert on a conflict key, a delete -- since a write that timed out
        may still have landed.
        """
        headers = {**self.headers, **kwargs.pop("headers", {})}
        for attempt in range(retries + 1):
            try:
                response = self.session.request(
                    method,
                    f"{self.base_url}/{path.lstrip('/')}",
                    headers=headers,
                    timeout=self.timeout_seconds,
                    **kwargs,
                )
                if response.status_code not in TRANSIENT_STATUS_CODES or attempt == retries:
                    break
                failure: object = f"HTTP {response.status_code}"
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt == retries:
                    raise
                failure = exc
            pause = RETRY_BACKOFF_SECONDS * 2**attempt
            logger.warning(
                "%s %s failed (%s); retry %d of %d in %ds",
                method, path, failure, attempt + 1, retries, pause,
            )
            time.sleep(pause)
        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            # PostgREST reports the offending column and constraint in the body.
            # Without it a schema mismatch surfaces only as "400 Bad Request",
            # which is not enough to diagnose a wide upsert.
            detail = (response.text or "").strip()[:800]
            raise requests.HTTPError(
                f"{exc} | {method} {path} | {detail}", response=response
            ) from exc
        if not response.content:
            return None
        return response.json()

    # -- runs ---------------------------------------------------------------

    def upsert_run(self, run: dict[str, Any]) -> dict[str, Any]:
        rows = self._request(
            "POST",
            "screener_runs?on_conflict=market,run_date",
            json={**run, "market": self.market},
            headers={"Prefer": "resolution=merge-duplicates,return=representation"},
        )
        return rows[0] if rows else {}

    def latest_run(self) -> dict[str, Any] | None:
        rows = self._request(
            "GET",
            "screener_runs",
            params=self._scoped(
                {"select": "*", "order": "run_date.desc", "limit": "1"}
            ),
        )
        return rows[0] if rows else None

    def previous_completed_run_date(self, before: str) -> str | None:
        """The completed run published immediately before ``before``.

        One published run corresponds to one completed NSE session, because the
        scheduled session guard refuses to publish a weekend, a holiday, or an
        already-published session. So the previous run is normally the previous
        session -- but not if a scheduled run was missed, which is why callers
        that care about adjacency must check the gap themselves.

        Read from ``screener_history`` rather than ``screener_runs``: runs are
        pruned to the latest one, while history keeps every published day, and
        rank 1 appears exactly once per published run.
        """
        rows = self._request(
            "GET",
            "screener_history",
            params=self._scoped({
                "select": "observed_on",
                "observed_on": f"lt.{before}",
                "investment_rank": "eq.1",
                "order": "observed_on.desc",
                "limit": "1",
            }),
        )
        return str(rows[0]["observed_on"]) if rows else None

    def latest_completed_run(self) -> dict[str, Any] | None:
        """Return the newest published run, ignoring in-flight reservations."""
        rows = self._request(
            "GET",
            "screener_runs",
            params=self._scoped({
                "select": "*",
                "row_count": "gt.0",
                "order": "run_date.desc",
                "limit": "1",
            }),
        )
        return rows[0] if rows else None

    # -- snapshot -----------------------------------------------------------

    def replace_snapshot_rows(
        self,
        run_date: str,
        rows: list[dict[str, Any]],
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ) -> int:
        """Upsert every row of one run.

        Rows are merged rather than deleted-then-inserted so a partially failed
        load leaves the previous run's data intact and readable, instead of
        emptying the table the dashboard is serving from.
        """
        written = 0
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "screener_snapshot?on_conflict=market,run_date,symbol",
                json=self._stamped(chunk),
                headers={
                    "Prefer": "resolution=merge-duplicates,return=minimal",
                },
                retries=2,
            )
            written += len(chunk)
        return written

    def snapshot_logo_candidates(
        self,
        run_date: str,
        *,
        only_missing: bool = True,
        page_size: int = 1000,
    ) -> list[dict[str, Any]]:
        """Read the small set of fields needed for a logo-domain backfill."""
        rows: list[dict[str, Any]] = []
        for offset in range(0, 1_000_000, page_size):
            params: dict[str, Any] = self._scoped({
                "select": "symbol,company,logo_domain",
                "run_date": f"eq.{run_date}",
                "order": "symbol.asc",
                "limit": str(page_size),
                "offset": str(offset),
            })
            if only_missing:
                params["logo_domain"] = "is.null"
            page = self._request(
                "GET",
                "screener_snapshot",
                params=params,
            ) or []
            rows.extend(page)
            if len(page) < page_size:
                break
        return rows

    def upsert_snapshot_logo_domains(
        self,
        run_date: str,
        domains: list[dict[str, Any]],
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ) -> int:
        """Patch logo domains without replacing any other snapshot fields."""
        written = 0
        rows = [
            {
                "run_date": run_date,
                "symbol": row["symbol"],
                "logo_domain": row["logo_domain"],
            }
            for row in domains
        ]
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "screener_snapshot?on_conflict=market,run_date,symbol",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
            written += len(chunk)
        return written

    def snapshot_session_change_state(
        self,
        run_date: str,
        page_size: int = 1000,
    ) -> dict[str, Any]:
        """Symbol -> current ``pct_change_1d`` for one snapshot.

        Reads the one field it sets: the session change is written with PATCH,
        so nothing else of the row has to make the round trip.
        """
        state: dict[str, Any] = {}
        for offset in range(0, 1_000_000, page_size):
            page = self._request(
                "GET",
                "screener_snapshot",
                params=self._scoped({
                    "select": "symbol,pct_change_1d",
                    "run_date": f"eq.{run_date}",
                    "order": "symbol.asc",
                    "limit": str(page_size),
                    "offset": str(offset),
                }),
            ) or []
            for row in page:
                state[str(row.get("symbol") or "")] = row.get("pct_change_1d")
            if len(page) < page_size:
                break
        state.pop("", None)
        return state

    def history_closes(
        self,
        observed_on: str,
        page_size: int = 1000,
    ) -> dict[str, float]:
        """Symbol -> raw close recorded for one observation date.

        `screener_history.current_price` is the *unadjusted* close, which is
        what makes a difference of two of these a raw-basis return.
        """
        closes: dict[str, float] = {}
        for offset in range(0, 1_000_000, page_size):
            page = self._request(
                "GET",
                "screener_history",
                params=self._scoped({
                    "select": "symbol,current_price",
                    "observed_on": f"eq.{observed_on}",
                    "order": "symbol.asc",
                    "limit": str(page_size),
                    "offset": str(offset),
                }),
            ) or []
            for row in page:
                symbol = str(row.get("symbol") or "").strip().upper()
                price = row.get("current_price")
                if not symbol or price is None:
                    continue
                try:
                    closes[symbol] = float(price)
                except (TypeError, ValueError):
                    continue
            if len(page) < page_size:
                break
        return closes

    def patch_snapshot_row(
        self,
        run_date: str,
        symbol: str,
        values: dict[str, Any],
    ) -> None:
        """Update named fields on one snapshot row.

        A real UPDATE, not an upsert. PostgREST applies one request body to
        every matching row, so a per-row value needs a per-row request -- which
        is the deliberate trade here. It touches exactly the columns named,
        where an upsert of 2,370 rows would put every column of the run in the
        blast radius to set one nullable number.
        """
        self._request(
            "PATCH",
            "screener_snapshot",
            params=self._scoped({"run_date": f"eq.{run_date}", "symbol": f"eq.{symbol}"}),
            json=values,
            headers={"Prefer": "return=minimal"},
        )

    # -- price series (Supabase Storage) ------------------------------------
    #
    # One gzip JSON object per symbol, plus one calendar object per market,
    # each holding exactly the fields the price_series / price_calendar rows
    # held, so the readers decode them unchanged.

    def _price_path(self, name: str) -> str:
        return f"price-series/{self.market}/{name}.json.gz"

    def _series_path(self, symbol: str) -> str:
        return self._price_path(f"symbols/{symbol}")

    def _storage(self, method: str, path: str, body: bytes | None = None) -> bytes | None:
        """One object transfer. Returns the body of a read; None when absent."""
        if method == "GET":
            return self._objects.get(path)
        self._objects.put(path, body or b"")
        return None

    def _put_json(self, path: str, payload: dict[str, Any]) -> None:
        # mtime=0 keeps an unchanged payload byte-identical across publishes.
        body = gzip.compress(json.dumps(payload, separators=(",", ":")).encode(), mtime=0)
        self._storage("POST", path, body)

    def _get_json(self, path: str) -> dict[str, Any] | None:
        body = self._storage("GET", path)
        return None if body is None else json.loads(gzip.decompress(body))

    def upsert_price_calendar(self, calendar: dict[str, Any]) -> None:
        """Replace this market's trading calendar.

        One per market: NSE and NYSE sessions do not line up, so a shared
        calendar would misindex every US series.
        """
        self._put_json(self._price_path("calendar"), {**calendar, "market": self.market})

    def read_price_calendar(self) -> dict[str, Any] | None:
        """This market's calendar object, or None if none is published."""
        return self._get_json(self._price_path("calendar"))

    def published_calendar_size(self) -> int | None:
        """Session count of the live calendar, or None if none is published."""
        calendar = self.read_price_calendar()
        if not calendar:
            return None
        return int(calendar.get("session_count") or 0) or None

    def upsert_price_series(
        self,
        rows: list[dict[str, Any]],
        chunk_size: int = PRICE_SERIES_CHUNK_SIZE,
    ) -> int:
        """Write each encoded series as its own object; returns the count.

        ``chunk_size`` is kept for the old signature; objects are written one
        per request, sixteen at a time.
        """
        del chunk_size

        def write(row: dict[str, Any]) -> None:
            self._put_json(self._series_path(row["symbol"]), {**row, "market": self.market})

        with ThreadPoolExecutor(STORAGE_WORKERS) as pool:
            list(pool.map(write, rows))
        return len(rows)

    def read_price_series(self, symbols: Iterable[str]) -> dict[str, dict[str, Any]]:
        """Symbol -> series object, for the symbols that have one."""
        symbols = list(dict.fromkeys(symbols))
        with ThreadPoolExecutor(STORAGE_WORKERS) as pool:
            found = pool.map(lambda symbol: self._get_json(self._series_path(symbol)), symbols)
        return {symbol: row for symbol, row in zip(symbols, found) if row is not None}

    # -- snapshot payloads (Supabase Storage) --------------------------------
    #
    # Each snapshot row's complete source record, one gzip JSON object per
    # symbol in its run's folder. At ~20 KB a row it was nine-tenths of
    # screener_snapshot and a third of the free database for a single day
    # (Oct 2026), and only the stock page reads it, one symbol at a time.

    def _payload_folder(self, run_date: str | None = None) -> str:
        folder = f"snapshot-payload/{self.market}"
        return f"{folder}/{run_date}" if run_date else folder

    def _payload_path(self, run_date: str, symbol: str) -> str:
        return f"{self._payload_folder(run_date)}/{symbol}.json.gz"

    def upsert_snapshot_payloads(self, run_date: str, payloads: dict[str, dict[str, Any]]) -> int:
        """Write each symbol's payload as its own object; returns the count."""

        def write(item: tuple[str, dict[str, Any]]) -> None:
            symbol, payload = item
            self._put_json(self._payload_path(run_date, symbol), payload)

        with ThreadPoolExecutor(STORAGE_WORKERS) as pool:
            list(pool.map(write, payloads.items()))
        return len(payloads)

    def prune_snapshot_payloads(self) -> int:
        """Delete the payload folders of runs this market no longer holds.

        Swept against ``screener_runs`` rather than the runs a prune just
        removed, so a folder left behind by a failed publish -- whose
        reservation the compensation deleted -- goes on the next prune too.
        Returns the number of objects deleted.
        """
        runs = self._request(
            "GET", "screener_runs", params=self._scoped({"select": "run_date"})
        ) or []
        held = {str(row["run_date"]) for row in runs}
        removed = 0
        for run_date in self._objects.folders(self._payload_folder()):
            if run_date not in held:
                removed += self._objects.remove(self._objects.list(self._payload_folder(run_date)))
        return removed

    # -- financial statements -----------------------------------------------

    def _paged(self, path: str, params: dict[str, Any], page: int = 1000) -> list[dict[str, Any]]:
        """Read every row of a filtered query, past PostgREST's row cap."""
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            batch = self._request(
                "GET",
                path,
                params=self._scoped({**params, "limit": str(page), "offset": str(offset)}),
            ) or []
            rows.extend(batch)
            if len(batch) < page:
                return rows
            offset += page

    def _keyed(self, path: str, params: dict[str, Any], key: str = "symbol", page: int = 1000) -> list[dict[str, Any]]:
        """``_paged`` by key, not offset: each page starts where the last one stopped.

        D1 counts every row an OFFSET skips as read, so offset paging reads a table
        about pages/2 times over; this reads each row about once, on Supabase and D1
        alike. The key need not be unique: a full page's last key is read again, whole,
        by the next page. Rows come in key order only.
        """
        rows: list[dict[str, Any]] = []
        start = None
        while True:
            query = {**params, "order": f"{key}.asc", "limit": str(page)}
            if start is not None:
                query[key] = f"gte.{start}"
            batch = self._request("GET", path, params=self._scoped(query)) or []
            if len(batch) < page:
                return rows + batch
            start = batch[-1][key]
            whole = [row for row in batch if row[key] != start]
            if not whole:
                raise RuntimeError(f"{path}: one {key} fills a page of {page} rows")
            rows += whole

    def latest_publish_time(self) -> str | None:
        """When the newest published run was generated: one field, not the run's manifest."""
        rows = self._request(
            "GET",
            "screener_runs",
            params=self._scoped({
                "select": "generated_at_utc", "row_count": "gt.0", "order": "run_date.desc", "limit": "1",
            }),
        )
        return str(rows[0]["generated_at_utc"]) if rows and rows[0].get("generated_at_utc") else None

    def latest_snapshot_symbols(self) -> list[str]:
        """Symbols in this market's newest published run, in rank order."""
        run = self.latest_completed_run()
        if not run:
            return []
        rows = self._paged(
            "screener_snapshot",
            {
                "select": "symbol",
                "run_date": f"eq.{run['run_date']}",
                "order": "investment_rank.asc.nullslast,symbol.asc",
            },
        )
        return [str(row["symbol"]) for row in rows if row.get("symbol")]

    def financial_statement_state(self) -> dict[str, dict[str, Any]]:
        """Per-symbol refresh state: when it was fetched, its latest quarter and whether it had data."""
        rows = self._keyed("financial_statements", {"select": "symbol,fetched_at,latest_quarter,has_data"})
        return {str(row["symbol"]): row for row in rows}

    def upsert_financial_statements(
        self,
        rows: list[dict[str, Any]],
        chunk_size: int = 50,
    ) -> int:
        """Upsert per-symbol statement payloads (a few KB each)."""
        written = 0
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "financial_statements?on_conflict=market,symbol",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
            written += len(chunk)
        return written

    def financial_statement_rows(
        self, symbols: Iterable[str], chunk_size: int = 100
    ) -> list[dict[str, Any]]:
        """Whole stored rows for ``symbols``, the ones that have one."""
        rows: list[dict[str, Any]] = []
        for chunk in chunked(list(dict.fromkeys(symbols)), chunk_size):
            symbols_csv = ",".join(f'"{symbol}"' for symbol in chunk)
            rows += self._paged(
                "financial_statements",
                {
                    "select": (
                        "symbol,statements,has_data,currency,source,"
                        "latest_annual,latest_quarter,fetched_at"
                    ),
                    "symbol": f"in.({symbols_csv})",
                    "order": "symbol.asc",
                },
                page=200,
            )
        return rows

    def annual_statements(self) -> dict[str, dict[str, Any]]:
        """Each symbol's stored annual income statement, balance sheet and cash flow."""
        rows = self._keyed("financial_statements", {"select": "symbol,statements", "has_data": "eq.true"}, page=500)
        return {str(row["symbol"]): (row["statements"] or {}).get("annual") or {} for row in rows}

    # -- quarterly filings ----------------------------------------------------

    def has_rows(self, table: str) -> bool:
        """Whether this market has any row in ``table``: one row read, not the table."""
        return bool(self._request("GET", table, params=self._scoped({"select": "symbol", "limit": "1"})))

    def _paged_for_symbols(
        self, path: str, params: dict[str, Any], symbols: Iterable[str] | None, chunk_size: int = 100
    ) -> list[dict[str, Any]]:
        """Every row (paged by symbol), or, given symbols, theirs alone (in URL-sized chunks)."""
        if symbols is None:
            return self._keyed(path, params)
        rows: list[dict[str, Any]] = []
        for chunk in chunked(list(dict.fromkeys(symbols)), chunk_size):
            symbols_csv = ",".join(f'"{symbol}"' for symbol in chunk)
            rows += self._paged(path, {**params, "symbol": f"in.({symbols_csv})"})
        return rows

    def quarterly_filing_state(
        self, symbols: Iterable[str] | None = None, *, keys_only: bool = False
    ) -> dict[tuple[str, str, bool], dict[str, Any]]:
        """What is stored for each (symbol, quarter, basis), to tell what is new.

        Every stored row, or only those of ``symbols``: an incremental run asks
        for the companies in its index window, not the whole table.
        """
        rows = self._paged_for_symbols(
            "quarterly_filings",
            {
                "select": "symbol,period_end,is_consolidated"
                + ("" if keys_only else ",seq_id,parser_version,broadcast_at"),
                "order": "symbol.asc,period_end.asc,is_consolidated.asc",
            },
            symbols,
        )
        return {
            (str(row["symbol"]), str(row["period_end"])[:10], bool(row["is_consolidated"])): row
            for row in rows
        }

    def upsert_quarterly_filings(self, rows: list[dict[str, Any]], chunk_size: int = 100) -> int:
        written = 0
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "quarterly_filings?on_conflict=market,symbol,period_end,is_consolidated",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
                retries=2,
            )
            written += len(chunk)
        return written

    def quarterly_filings(
        self, symbols: Iterable[str], chunk_size: int = 100
    ) -> dict[str, list[dict[str, Any]]]:
        """Symbol -> its stored filings, each with its parsed ``lines``."""
        found: dict[str, list[dict[str, Any]]] = {}
        for row in self._paged_for_symbols(
            "quarterly_filings",
            {
                "select": "symbol,period_end,is_consolidated,filed_at,taxonomy,lines",
                "order": "symbol.asc,period_end.asc,is_consolidated.asc",
            },
            list(symbols),
            chunk_size,
        ):
            found.setdefault(str(row["symbol"]), []).append(row)
        return found

    def stored_filing_documents(self) -> list[dict[str, Any]]:
        """Every stored filing's key, taxonomy and document address."""
        return self._keyed(
            "quarterly_filings", {"select": "symbol,period_end,is_consolidated,taxonomy,document_url"})

    def filing_detail_state(self) -> dict[tuple[str, str, bool], tuple[str, int]]:
        """(symbol, quarter, basis) -> the document its details were read from, and by which parser."""
        rows = self._keyed(
            "filing_details", {"select": "symbol,period_end,is_consolidated,document_url,parser_version"})
        return {
            (str(row["symbol"]), str(row["period_end"])[:10], bool(row["is_consolidated"])):
                (str(row["document_url"]), int(row["parser_version"]))
            for row in rows
        }

    def upsert_filing_details(self, rows: list[dict[str, Any]]) -> int:
        """Segments and balance sheets (``screener.filing_details``); D1 only (``TABLE_BACKEND_D1``)."""
        if rows:
            self._request(
                "POST",
                "filing_details?on_conflict=market,symbol,period_end,is_consolidated",
                json=self._stamped(rows),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
                retries=2,
            )
        return len(rows)

    def segment_tables(self, symbols: Iterable[str], since: str) -> dict[str, list[dict[str, Any]]]:
        """Each symbol's filed segment tables from ``since``, a company of one segment left out; D1 only."""
        found: dict[str, list[dict[str, Any]]] = {}
        for row in self._paged_for_symbols("filing_details", {
                "select": "symbol,period_end,is_consolidated,segments", "period_end": f"gte.{since}",
                "order": "symbol.asc,period_end.asc,is_consolidated.asc"}, symbols):
            table = json.loads(row["segments"]) if isinstance(row["segments"], str) else row["segments"]
            if table and table.get("rows"):
                found.setdefault(row["symbol"], []).append(row | {"segments": table})
        return found

    def bank_quality(self) -> list[dict[str, Any]]:
        """Every bank's stored quarters (``screener.bank_quality``); D1 only (``TABLE_BACKEND_D1``)."""
        return self._keyed("bank_quality", {"select": "*"})

    def upsert_bank_quality(self, rows: list[dict[str, Any]]) -> int:
        """Banks' quarters (``workers.bank_quality``); D1 only (``TABLE_BACKEND_D1``)."""
        if rows:
            self._request(
                "POST",
                "bank_quality?on_conflict=market,symbol,period_end,is_consolidated",
                json=self._stamped(rows),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
                retries=2,
            )
        return len(rows)

    def result_broadcasts_since(self, since: str) -> list[dict[str, Any]]:
        """Each stored filing first announced at or after ``since``: symbol and time only, in symbol order.

        Paged by symbol, not offset: with no index on ``broadcast_at`` every offset page
        scanned the whole table (some 1.2M D1 rows read a day, Dec 2026)."""
        return self._keyed("quarterly_filings", {"select": "symbol,broadcast_at", "broadcast_at": f"gte.{since}"})

    def recent_filed_results(self, since: str) -> list[dict[str, Any]]:
        """Stored filings of quarters first announced at or after ``since``."""
        return self._paged(
            "quarterly_filings",
            {
                "select": (
                    "symbol,period_end,broadcast_at,"
                    "revenue:lines->revenue,net_profit:lines->net_profit"
                ),
                "broadcast_at": f"gte.{since}",
                "order": "broadcast_at.asc,symbol.asc",
            },
        )

    def result_filings_after(self, period_end: str) -> list[dict[str, Any]]:
        """Every stored filing of a quarter ending after ``period_end``, with its figures (``workers.result_objects``)."""
        return self._keyed("quarterly_filings", {
            "select": "symbol,period_end,is_consolidated,filed_at,broadcast_at,company,document_url,viewer_url,lines",
            "period_end": f"gt.{period_end}"})

    def put_result_quarter(self, end: str, feed_fields, feed: list[list[Any]], line_fields, lines: list[list[Any]]) -> bool:
        """One quarter's results and figures (``workers.result_objects``); the figures first, as the feed names them."""
        return self._cloudflare_put(f"results-lines/{end}", lines, fields=list(line_fields)) and self._cloudflare_put(
            f"results/{end}", feed, fields=list(feed_fields))

    def result_lines(self, end: str) -> list[dict[str, Any]]:
        """Every filing's figures for the quarter ending on ``end``, from its object; [] when absent. Unreadable raises."""
        store = self._cloudflare()
        data = store.get(self._live_path(f"results-lines/{end}")) if store is not None else None
        body = json.loads(data) if data else {"fields": (), "rows": ()}
        return [dict(zip(body["fields"], row)) for row in body["rows"]]

    def result_first_seen(self) -> dict[tuple[str, str], str]:
        """When the bell first recorded each (symbol, quarter end) result, baselines included."""
        rows = self._keyed("market_events", {"select": "symbol,event_key,occurred_at", "kind": "eq.results"})
        return {(str(row["symbol"]), str(row["event_key"])[:10]): str(row["occurred_at"]) for row in rows}

    # -- shareholding ---------------------------------------------------------

    def shareholding_state(self, symbols: Iterable[str] | None = None) -> dict[tuple[str, str], dict[str, Any]]:
        """What is stored for each (symbol, quarter end), to tell what is new; all, or ``symbols``' alone."""
        rows = self._paged_for_symbols(
            "shareholding_patterns",
            {
                "select": "symbol,period_end,record_id,parser_version",
                "order": "symbol.asc,period_end.asc",
            },
            symbols,
        )
        return {(str(row["symbol"]), str(row["period_end"])[:10]): row for row in rows}

    def shareholding_since(self, since: str, symbols: Iterable[str] | None = None) -> list[dict[str, Any]]:
        """Every stored quarter ending on or after ``since``: the group percentages only, in symbol
        order; all, or ``symbols``' alone. Paged by symbol for the reason ``result_broadcasts_since``
        gives (1.1M rows a day). Given symbols, each is one key range from ``since``, so D1 reads
        only the quarters it returns, not the whole table."""
        return self._paged_for_symbols("shareholding_patterns", {
            "select": "symbol,period_end,promoter,fii,dii,public",
            "period_end": f"gte.{since}",
            "order": "symbol.asc,period_end.asc",
        }, symbols)

    def upsert_shareholding_patterns(self, rows: list[dict[str, Any]], chunk_size: int = 100) -> int:
        written = 0
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "shareholding_patterns?on_conflict=market,symbol,period_end",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
                retries=2,
            )
            written += len(chunk)
        return written

    # FII/DII cash flows (workers/market_flows.py): a D1-only table, keyed
    # (market, session_date, category); its R2 object holds the newest 260 sessions.

    def latest_flow_session(self) -> str | None:
        rows = self._request("GET", "fii_dii_flows", params=self._scoped(
            {"select": "session_date", "order": "session_date.desc", "limit": "1"}))
        return rows[0]["session_date"] if rows else None

    def upsert_fii_dii_flows(self, rows: list[dict[str, Any]]) -> int:
        self._request(
            "POST",
            "fii_dii_flows?on_conflict=market,session_date,category",
            json=self._stamped(rows),
            headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
        )
        return len(rows)

    def sync_fii_dii_object(self, keep_sessions: int = 260) -> bool:
        """Rewrite live/{market}/fii-dii-flows.json from the table when it lacks the latest session."""
        store = self._cloudflare()
        latest = self.latest_flow_session() if store is not None else None
        if latest is None:
            return False
        name = "fii-dii-flows"
        try:
            body = store.get(self._live_path(name))
            held = max((row["session_date"] for row in json.loads(body)["rows"]), default=None) if body else None
        except Exception as exc:  # noqa: BLE001 -- unreadable: rebuild it
            logger.warning("R2 %s object unreadable, rebuilding: %s", name, exc)
            held = None
        if held == latest:
            return False
        # The whole history (2014 on, ~6.5k rows) is read so each calendar year can be totalled;
        # by session, not offset, so D1 reads it once (offset pages read it about four times over).
        rows = sorted(self._keyed("fii_dii_flows", {"select": "*"}, key="session_date"),
                      key=lambda row: (row["session_date"], row["category"]))
        sessions = set(sorted({row["session_date"] for row in rows})[-keep_sessions:])
        return self._cloudflare_put(
            name, [row for row in rows if row["session_date"] in sessions], years=fii_dii_years(rows))

    # FPI flows by sector and the largest foreign deals (workers/fpi_flows.py):
    # R2 only, the object is its own store (live/{market}/fpi-flows.json).

    def fpi_flows_object(self) -> dict[str, Any] | None:
        """The object's body; None when R2 is off or it is absent. An unreadable object raises."""
        store = self._cloudflare()
        body = store.get(self._live_path("fpi-flows")) if store is not None else None
        return json.loads(body) if body else None

    def put_fpi_flows_object(self, rows: list[dict[str, Any]], **extra: Any) -> bool:
        return self._cloudflare_put("fpi-flows", rows, **extra)

    # NSE's industry classification per symbol (workers/nse_sectors.py): R2 only.
    def nse_sectors_object(self) -> dict[str, Any] | None:
        """The object's body; None when R2 is off or it is absent. An unreadable object raises."""
        store = self._cloudflare()
        body = store.get(self._live_path("nse-sectors")) if store is not None else None
        return json.loads(body) if body else None

    def put_nse_sectors_object(self, rows: list[dict[str, Any]]) -> bool:
        return self._cloudflare_put("nse-sectors", rows)

    # Each BRSR filing's product lines, and each company's sub-industry when tagged after the
    # list was drafted (workers/sub_industries.py): R2 only, each object its own store.
    def live_rows(self, name: str) -> dict[str, dict[str, Any]] | None:
        """``{symbol: row}`` of a live object; None when R2 is off, {} when absent. Unreadable raises."""
        store = self._cloudflare()
        if store is None:
            return None
        body = store.get(self._live_path(name))
        return {row["symbol"]: row for row in json.loads(body)["rows"]} if body else {}

    def put_live_rows(self, name: str, rows: dict[str, dict[str, Any]]) -> bool:
        return self._cloudflare_put(name, [rows[symbol] for symbol in sorted(rows)])

    def live_object(self, name: str) -> dict[str, Any] | None:
        """``live/{market}/{name}.json`` whole, with when it was written; None when R2 is off or it is absent. Unreadable raises."""
        store = self._cloudflare()
        body = store.get(self._live_path(name)) if store is not None else None
        return json.loads(body) if body else None

    def put_figure_scores(self, rows: list[dict[str, Any]]) -> bool:
        """``live/{market}/figure-scores.json``: one row a week, how many of a random sample of figures were right."""
        return self._cloudflare_put("figure-scores", rows)

    # What NSE's archive feeds listed (workers/nse_feeds.py): R2 only, one object per feed.
    def feed_object(self, feed: str) -> list[dict[str, Any]] | None:
        """The feed's kept items; None when R2 is off, [] when the object is absent. Unreadable raises."""
        store = self._cloudflare()
        if store is None:
            return None
        body = store.get(self._live_path(f"feed-{feed}"))
        return json.loads(body)["rows"] if body else []

    def put_feed_object(self, feed: str, rows: list[dict[str, Any]]) -> bool:
        return self._cloudflare_put(f"feed-{feed}", rows)

    def newest_deals(self) -> dict[str, list[Any]]:
        """Each kind's newest deal date and how many deals that date holds: a day's rows
        read, where ``bulk_block_deals_since`` reads a month. Deals arrive by the day, so
        an unchanged answer means an unchanged month (workers/fpi_flows.py)."""
        marker: dict[str, list[Any]] = {}
        for kind in ("bulk", "block"):
            newest = self._request("GET", "bulk_block_deals", params=self._scoped({
                "select": "deal_date", "kind": f"eq.{kind}", "order": "deal_date.desc", "limit": "1"})) or []
            day = newest[0]["deal_date"] if newest else None
            held = self._paged("bulk_block_deals", {
                "select": "deal_date", "kind": f"eq.{kind}", "deal_date": f"eq.{day}"}) if day else []
            marker[kind] = [day, len(held)]
        return marker

    def bulk_block_deals_since(self, since: str) -> list[dict[str, Any]]:
        # One kind at a time, in primary-key order: D1 walks the key from the date on,
        # with no sort of every match per page. (A day can hold over 1,000 block deals,
        # so these cannot page by date.)
        order = "deal_date.asc,symbol.asc,client_name.asc,side.asc,quantity.asc,price.asc"
        return [
            {**row, "kind": kind}  # so a trade both lists carry is counted once (fpi_flows.unique_deals)
            for kind in ("bulk", "block")
            for row in self._paged("bulk_block_deals", {
                "select": "deal_date,symbol,client_name,side,quantity,price", "kind": f"eq.{kind}",
                "deal_date": f"gte.{since}", "order": order})
        ]

    def company_names(self, symbols: list[str]) -> dict[str, str]:
        """Each symbol's company name from its latest snapshot row."""
        if not symbols:
            return {}
        symbols_csv = ",".join(f'"{symbol}"' for symbol in symbols)
        rows = self._request("GET", "screener_snapshot", params=self._scoped({
            "select": "symbol,company", "symbol": f"in.({symbols_csv})", "order": "run_date.desc",
            "limit": str(len(symbols) * 5)}))
        names: dict[str, str] = {}
        for row in rows or []:
            if row.get("company"):
                names.setdefault(row["symbol"], row["company"])
        return names

    # NSE IPOs (workers/ipos.py): a D1-only table keyed (market, symbol); its R2
    # object, live/{market}/ipos.json, holds every row the IPOs page shows.

    def ipo_issues(self) -> list[dict[str, Any]]:
        return self._paged("ipo_issues", {"select": "*", "order": "symbol.asc"})

    def upsert_ipo_issues(self, rows: list[dict[str, Any]]) -> int:
        self._request(
            "POST",
            "ipo_issues?on_conflict=market,symbol",
            json=self._stamped(rows),
            headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
        )
        return len(rows)

    def put_ipos_object(self, rows: list[dict[str, Any]]) -> bool:
        return self._cloudflare_put("ipos", rows)

    def put_ipo_risks_object(self, symbol: str, risks: list[dict[str, Any]]) -> bool:
        """``live/{market}/ipo-risks/{symbol}.json``: one issue's RHP risk factors, read by its page alone."""
        return self._cloudflare_put(f"ipo-risks/{symbol}", risks)

    def upsert_bulk_block_deals(self, rows: list[dict[str, Any]], chunk_size: int = 1000) -> int:
        """Store deals not stored yet. The key is the whole trade, so a stored deal
        never changes; re-sending the history each run used to rewrite every row."""
        written = 0
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "bulk_block_deals?on_conflict="
                "market,kind,deal_date,symbol,client_name,side,quantity,price",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=ignore-duplicates,return=minimal"},
                retries=2,
            )
            written += len(chunk)
        return written

    # -- market breadth ---------------------------------------------------

    def latest_snapshot_classification(self) -> dict[str, tuple[str | None, str | None]]:
        """Symbol -> (sector, industry) for this market's newest published run."""
        run = self.latest_completed_run()
        if not run:
            return {}
        rows = self._paged(
            "screener_snapshot",
            {
                "select": "symbol,sector,industry",
                "run_date": f"eq.{run['run_date']}",
                "order": "symbol.asc",
            },
        )
        return {
            str(row["symbol"]): (row.get("sector") or None, row.get("industry") or None)
            for row in rows
            if row.get("symbol")
        }

    def latest_snapshot_fields(self, fields: Iterable[str]) -> tuple[str | None, list[dict[str, Any]]]:
        """``(run_date, rows)``: ``fields`` of every row in this market's newest published run."""
        run = self.latest_completed_run()
        if not run:
            return None, []
        rows = self._paged(
            "screener_snapshot",
            {
                "select": ",".join(["symbol", *fields]),
                "run_date": f"eq.{run['run_date']}",
                "order": "symbol.asc",
            },
        )
        return str(run["run_date"]), rows

    def put_sector_objects(
        self,
        directory: dict[str, Any],
        sectors: dict[str, dict[str, Any]],
        weights: dict[str, Any] | None = None,
        symbols: dict[str, str] | None = None,
        industries: dict[str, str] | None = None,
        subs: dict[str, str] | None = None,
    ) -> bool:
        """``sectors/{market}/{slug}.json`` for each sector, ``weights.json`` and ``symbols.json``, then ``directory.json``.

        R2 only; no table. The directory goes last, so it never names a sector
        whose object is not there yet. Without R2 secrets nothing is written.
        """
        bodies = dict(sectors)
        if weights is not None:
            bodies["weights"] = weights
        if symbols is not None:
            bodies["symbols"] = {
                "market": self.market, "symbols": symbols, "industries": industries or {}, "subs": subs or {},
            }
        return self._replace_folder("sectors", bodies, directory)

    def put_industry_objects(self, directory: dict[str, Any], industries: dict[str, dict[str, Any]]) -> bool:
        """``industries/{market}/{slug}.json`` for each industry, then ``directory.json`` (workers/industries.py).

        R2 only; an industry no longer grouped is removed. Without R2 secrets nothing is written.
        """
        return self._replace_folder("industries", industries, directory)

    def industry_directory(self) -> dict[str, Any] | None:
        """``industries/{market}/directory.json`` (workers/industries.py), or None when absent or unreadable."""
        return self._cloudflare_json(f"industries/{self.market}/directory.json")

    def put_cupel_blend(
        self, run_date: str, weights: dict[str, int], rows: list[dict[str, Any]], viewers: list[dict[str, Any]]
    ) -> bool:
        """``live/{market}/cupel-blend.json``, an admin's, and ``cupel-blend-viewers.json``, everyone's (workers/cupel_blend.py)."""
        shared = {"run_date": run_date, "weights": weights}
        return all([self._cloudflare_put("cupel-blend", rows, **shared),
                    self._cloudflare_put("cupel-blend-viewers", viewers, **shared)])

    def _replace_folder(self, folder: str, bodies: dict[str, dict[str, Any]], directory: dict[str, Any]) -> bool:
        """Write ``{folder}/{market}/{name}.json`` for each body, then ``directory.json``, then remove the rest.

        The directory goes after the bodies, so it never names an object not there yet,
        and the sweep after the directory, so it never names a removed one: a group no
        longer published must not stay readable at its old URL.
        """
        store = self._cloudflare()
        if store is None:
            return False
        prefix = f"{folder}/{self.market}"
        for name, body in [*bodies.items(), ("directory", {"market": self.market, **directory})]:
            data = json.dumps(body, separators=(",", ":"), allow_nan=False).encode()
            store.put(f"{prefix}/{name}.json", data, "application/json")
        keep = {f"{prefix}/{name}.json" for name in (*bodies, "directory")}
        try:
            stale = [path for path in store.list(prefix) if path not in keep]
            if stale:
                logger.info("Removed %d stale objects from %s", store.remove(stale), prefix)
        except Exception as exc:  # noqa: BLE001 - a stale object is unlinked; never fail the publish for it
            logger.warning("Stale objects in %s not removed: %s", prefix, exc)
        return True

    def sector_weights(self) -> dict[str, Any] | None:
        """``sectors/{market}/weights.json`` (workers/sectors.member_weights), or None when absent or unreadable."""
        return self._cloudflare_json(f"sectors/{self.market}/weights.json")

    def index_bar_names(self) -> list[str]:
        """The index names ``index-bars/{market}/directory.json`` (workers/index_bars.py) publishes candles for."""
        directory = self._cloudflare_json(f"index-bars/{self.market}/directory.json") or {}
        return [entry["name"] for entry in directory.get("indices") or []]

    def _cloudflare_json(self, path: str) -> Any:
        """One R2 JSON object, or None when absent or unreadable."""
        store = self._cloudflare()
        if store is None:
            return None
        try:
            body = store.get(path)
            return json.loads(body) if body else None
        except Exception as exc:  # noqa: BLE001 -- a reading aid; quotes must still be written
            logger.warning("R2 object %s unreadable: %s", path, exc)
            return None

    def put_live_sectors_object(self, rows: list[dict[str, Any]]) -> bool:
        """``live/{market}/sectors.json``: each sector's change in the live session."""
        return self._cloudflare_put("sectors", rows)

    def put_live_industries_object(self, rows: list[dict[str, Any]]) -> bool:
        """``live/{market}/industries.json``: each industry's change in the live session."""
        return self._cloudflare_put("industries", rows)

    def live_market(self, limit: int) -> Any:
        """``live_market()``'s answer: the session's movers by index (storage/live_quotes_schema.sql)."""
        return self._request("POST", "rpc/live_market", json={"p_market": self.market, "p_limit": int(limit)})

    def live_breadth(self) -> Any:
        """``live_breadth()``'s answer for the whole market (storage/market_breadth_schema.sql)."""
        return self._request("POST", "rpc/live_breadth", json={"p_market": self.market})

    def put_live_breadth_object(self, answer: dict[str, Any]) -> bool:
        """``live/{market}/breadth.json``: the whole market's live counts, as ``live_breadth()`` answers."""
        return self._cloudflare_put("breadth", [], **answer)

    def put_home_market_object(self, rows: list[dict[str, Any]]) -> bool:
        """``live/{market}/home-market.json``: the breadth and index rows Home draws (``market_breadth.home_rows``)."""
        return self._cloudflare_put("home-market", rows)

    def put_live_market_object(self, answer: dict[str, Any]) -> bool:
        """``live/{market}/market.json``: ``answer``'s indices as rows, with no rating (every viewer reads it)."""
        unrated = lambda movers: [{**row, "rating": None} for row in movers or []]  # noqa: E731
        indices = [
            {**index, "gainers": unrated(index.get("gainers")), "losers": unrated(index.get("losers"))}
            for index in answer.get("indices") or []
        ]
        return self._cloudflare_put(
            "market",
            indices,
            session=answer.get("session"),
            fetched_at=answer.get("fetched_at"),
            traded_at=answer.get("traded_at"),
        )

    def put_live_intraday_object(self, rows: list[dict[str, Any]], session: str) -> bool:
        """``live/{market}/intraday.json``: today's line of each headline index (workers/live_quotes.py)."""
        return self._cloudflare_put("intraday", rows, session=session)

    def live_index_days_object(self) -> dict[str, Any] | None:
        """``live/{market}/index-days.json`` as the last quote run left it, or None."""
        return self._cloudflare_json(self._live_path("index-days"))

    def put_live_index_days_object(self, times: list[int], lines: dict[str, list[float | None]], session: str) -> bool:
        """``live/{market}/index-days.json``: every index's levels at ``times`` (workers/live_quotes.py)."""
        return self._cloudflare_put("index-days", [], session=session, t=times, c=lines)

    def latest_snapshot_unrated(self) -> frozenset[str]:
        """Symbols of this market's newest published run that carry no rating."""
        run = self.latest_completed_run()
        if not run:
            return frozenset()
        rows = self._paged(
            "screener_snapshot",
            {
                "select": "symbol",
                "run_date": f"eq.{run['run_date']}",
                "unrated_reason": "not.is.null",
                "order": "symbol.asc",
            },
        )
        return frozenset(str(row["symbol"]) for row in rows if row.get("symbol"))

    def replace_market_breadth(self, rows: list[dict[str, Any]], chunk_size: int = 5) -> int:
        """Make this market's breadth rows exactly ``rows``.

        Upsert first, then delete the difference, as ``replace_new_listings``
        does. A row runs ~90 KB, so chunks are small, and each is retried: the
        US publish of 30 Sept 2026 died eight minutes in on one ~900 KB chunk
        whose upload timed out, leaving the page on the previous session.
        """
        written = 0
        # A merge-duplicates upsert does not run the column's default on a row
        # that exists, so without this updated_at stayed at its first write.
        stamp = datetime.now(UTC).isoformat(timespec="seconds")
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "market_breadth?on_conflict=market,scope,name",
                retries=3,
                json=self._stamped([{**row, "updated_at": stamp} for row in chunk]),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
            written += len(chunk)
        keep = {(row["scope"], row["name"]) for row in rows}
        stored = self._paged("market_breadth", {"select": "scope,name", "order": "scope,name"})
        for row in stored:
            if (row["scope"], row["name"]) in keep:
                continue
            self._request(
                "DELETE",
                "market_breadth",
                params=self._scoped({"scope": f"eq.{row['scope']}", "name": f"eq.{row['name']}"}),
                headers={"Prefer": "return=minimal"},
            )
        return written

    def replace_breadth_members(
        self,
        members: dict[str, list[str]],
        session: str,
        chunk_size: int = 1000,
    ) -> int:
        """Make this market's latest-session breadth lists exactly ``members``.

        Every written row is stamped with this call's time, and one DELETE then
        removes anything older. A stock that dropped out of a list since the
        last publish goes with it, and a failure between the two steps leaves
        yesterday's extras for a day rather than empty lists.
        """
        stamp = datetime.now(UTC).isoformat(timespec="seconds")
        rows = [
            {"metric": metric, "symbol": symbol, "session": session, "published_at": stamp}
            for metric, symbols in sorted(members.items())
            for symbol in symbols
        ]
        written = 0
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "market_breadth_members?on_conflict=market,metric,symbol",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
            written += len(chunk)
        self._request(
            "DELETE",
            "market_breadth_members",
            params=self._scoped({"published_at": f"lt.{stamp}"}),
            headers={"Prefer": "return=minimal"},
        )
        self._cloudflare_put("breadth-members", rows)
        return written

    def replace_breadth_levels(self, rows: list[dict[str, Any]], chunk_size: int = 1000) -> int:
        """Make this market's live-breadth levels exactly ``rows``.

        As ``replace_breadth_members``: every row is stamped with this call's
        time and one DELETE removes anything older, so a stock that left the
        universe goes with it, and a failure between the steps leaves
        yesterday's levels -- which ``live_breadth`` ignores once they are
        not the newest -- rather than none.
        """
        stamp = datetime.now(UTC).isoformat(timespec="seconds")
        written = 0
        for chunk in chunked([{**row, "published_at": stamp} for row in rows], chunk_size):
            self._request(
                "POST",
                "market_breadth_levels?on_conflict=market,symbol",
                retries=3,
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
            written += len(chunk)
        self._request(
            "DELETE",
            "market_breadth_levels",
            params=self._scoped({"published_at": f"lt.{stamp}"}),
            headers={"Prefer": "return=minimal"},
        )
        self._cloudflare_put("breadth-levels", [{**row, "published_at": stamp} for row in rows])
        return written

    # -- new listings -----------------------------------------------------

    def new_listing_symbols(self) -> list[str]:
        """Recent listings not yet rated, newest listing first."""
        rows = self._paged(
            "new_listings", {"select": "symbol", "order": "listed_on.desc,symbol.asc"}
        )
        return [str(row["symbol"]) for row in rows if row.get("symbol")]

    def replace_new_listings(self, rows: list[dict[str, Any]], chunk_size: int = 200) -> int:
        """Make this market's new_listings exactly ``rows``.

        Upsert first, then delete the difference, so a listing that entered the
        scored universe since the last run leaves the table -- and so a failure
        between the two steps leaves stale extras rather than an empty table.
        """
        written = 0
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "new_listings?on_conflict=market,symbol",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
            written += len(chunk)
        keep = {str(row["symbol"]) for row in rows}
        obsolete = sorted(set(self.new_listing_symbols()) - keep)
        for chunk in chunked(obsolete, 100):
            symbols_csv = ",".join(f'"{symbol}"' for symbol in chunk)
            self._request(
                "DELETE",
                "new_listings",
                params=self._scoped({"symbol": f"in.({symbols_csv})"}),
                headers={"Prefer": "return=minimal"},
            )
        return written

    # -- live quotes ------------------------------------------------------

    def upsert_live_quotes(self, rows: list[dict[str, Any]], chunk_size: int = 1000) -> int:
        """Overwrite this market's latest quote for each row's symbol.

        One row per symbol, replaced in place every run, so the table stays
        the size of the universe however long it runs. Retried: an upsert on
        the primary key is idempotent.
        """
        written = 0
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "live_quotes?on_conflict=market,symbol",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
                retries=2,
            )
            written += len(chunk)
        return written

    def prune_live_quotes(self, before: str) -> None:
        """Drop quotes no run has refreshed since ``before`` (a delisted symbol)."""
        self._request(
            "DELETE",
            "live_quotes",
            params=self._scoped({"fetched_at": f"lt.{before}"}),
            headers={"Prefer": "return=minimal"},
        )

    def fire_watch_alerts(self) -> None:
        """Mark each price alert the stored quotes have reached (storage/watchlist_alerts_schema.sql)."""
        self._request("POST", "rpc/fire_watch_alerts", json={"p_market": self.market})

    # -- market calendar --------------------------------------------------

    def market_calendar(self, since: str) -> list[dict[str, Any]]:
        """This market's holidays and special sessions from ``since`` (a date) on."""
        return self._request(
            "GET",
            "market_calendar",
            params=self._scoped({"select": "day,kind,reason,session_open,session_close", "day": f"gte.{since}", "order": "day.asc"}),
        ) or []

    def market_calendar_refreshed_at(self) -> str | None:
        """When this market's calendar was last rebuilt (any row, past or future), or None."""
        rows = self._request(
            "GET",
            "market_calendar",
            params=self._scoped({"select": "refreshed_at", "order": "refreshed_at.desc", "limit": "1"}),
        ) or []
        return rows[0]["refreshed_at"] if rows else None

    def replace_market_calendar(self, rows: list[dict[str, Any]]) -> int:
        """Make this market's future calendar exactly ``rows``: stamped and upserted, then older stamps deleted."""
        if not rows:  # never post nothing and then delete everything older
            return 0
        stamp = datetime.now(UTC).isoformat(timespec="seconds")
        self._request(
            "POST",
            "market_calendar?on_conflict=market,day",
            json=self._stamped([{**row, "refreshed_at": stamp} for row in rows]),
            headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
        )
        self._request(
            "DELETE",
            "market_calendar",
            params=self._scoped({"refreshed_at": f"lt.{stamp}"}),
            headers={"Prefer": "return=minimal"},
        )
        self._cloudflare_put("calendar", [{**row, "refreshed_at": stamp} for row in rows])
        return len(rows)

    def index_members_refreshed_at(self) -> str | None:
        """When this market's constituent lists were last replaced, or None."""
        rows = self._request(
            "GET",
            "index_members",
            params=self._scoped(
                {"select": "refreshed_at", "order": "refreshed_at.desc", "limit": "1"}
            ),
        ) or []
        return rows[0]["refreshed_at"] if rows else None

    def index_member_symbols(self) -> list[str]:
        """Every symbol in any of this market's tracked indices."""
        rows = self._paged("index_members", {"select": "symbol", "order": "symbol.asc"})
        return sorted({str(row["symbol"]) for row in rows if row.get("symbol")})

    def index_member_rows(self) -> list[dict[str, Any]]:
        """Each tracked index's constituents: index_name, position, symbol, company."""
        return self._paged("index_members", {
            "select": "index_name,position,symbol,company", "order": "position.asc,symbol.asc"})

    def put_period_movers_object(self, rows: list[dict[str, Any]], session: str) -> bool:
        """The Movers page's week, month, year and YTD lists (workers/period_movers.py): R2 only."""
        return self._cloudflare_put("period-movers", rows, session=session)

    def replace_index_members(self, rows: list[dict[str, Any]], chunk_size: int = 1000) -> int:
        """Make this market's constituent lists exactly ``rows``.

        Stamped and upserted, then everything older deleted -- as for the
        breadth lists -- so a stock that left an index leaves its list, and a
        failure between the two steps leaves yesterday's extras, never an
        empty list.
        """
        stamp = datetime.now(UTC).isoformat(timespec="seconds")
        stamped = [{**row, "refreshed_at": stamp} for row in rows]
        written = 0
        for chunk in chunked(stamped, chunk_size):
            self._request(
                "POST",
                "index_members?on_conflict=market,index_name,symbol",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
            written += len(chunk)
        self._request(
            "DELETE",
            "index_members",
            params=self._scoped({"refreshed_at": f"lt.{stamp}"}),
            headers={"Prefer": "return=minimal"},
        )
        self._cloudflare_put("index-members", stamped)
        return written

    # -- Cloudflare objects -----------------------------------------------
    # What the Cloudflare dashboard reads in place of a table
    # (docs/d1_migration_plan.md): R2 only, never the Supabase bucket, written
    # beside the table while the dashboard still reads Supabase. Live objects
    # are plain JSON, so the Worker parses them without a gunzip.

    def _cloudflare(self):
        """The R2 store, or None when the run has no R2 secrets."""
        if not hasattr(self, "_r2"):
            self._r2 = None
            if os.getenv("R2_BUCKET"):
                try:
                    self._r2 = r2_from_env(timeout_seconds=MIRROR_TIMEOUT_SECONDS, retries=0)
                except ValueError as exc:  # a half-set secret must not stop live quotes
                    logger.warning("R2 objects off: %s", exc)
        return self._r2

    def writes_objects(self) -> bool:
        """Whether this run holds the R2 secrets, for a job that would read a table only to write an object."""
        return self._cloudflare() is not None

    def _live_path(self, name: str) -> str:
        return f"live/{self.market}/{name}.json"

    def _cloudflare_put(self, name: str, rows: list[dict[str, Any]], **extra: Any) -> bool:
        """Replace one live object with ``rows`` (and any ``extra`` fields). An R2 failure is logged, never raised."""
        store = self._cloudflare()
        if store is None:
            return False
        body = {
            "market": self.market,
            "written_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "rows": rows,
            **extra,
        }
        try:
            store.put(self._live_path(name), json.dumps(body, separators=(",", ":"), default=str).encode(), "application/json")
        except Exception as exc:  # noqa: BLE001 -- the table is still what the dashboard reads
            logger.warning("R2 object %s not written: %s", self._live_path(name), exc)
            return False
        return True

    def listed_ipo_symbols(self) -> list[str]:
        """The listed issues in the IPO object (``workers/ipos.py``): too new for the snapshot, still quoted.

        [] when R2 is off, the object is absent (the US) or unreadable: live quotes go on without them.
        """
        store = self._cloudflare()
        if store is None:
            return []
        try:
            body = store.get(self._live_path("ipos"))
            rows = json.loads(body)["rows"] if body else []
        except Exception as exc:  # noqa: BLE001 -- a reading aid; quotes must still be written
            logger.warning("R2 IPO object unreadable, listed issues not quoted: %s", exc)
            return []
        return sorted({str(row["symbol"]) for row in rows if row.get("symbol") and row.get("listing_date")})

    def put_live_quotes_object(self, rows: list[dict[str, Any]], before: str) -> bool:
        """The market's quotes object: last object's rows, overlaid by ``rows``.

        As the table: a symbol this run did not quote keeps its last quote, and
        one no run has refreshed since ``before`` is dropped. Only an absent
        object is started from this run; an unreadable one is left alone, so
        an R2 hiccup cannot drop every symbol this run missed.
        """
        store = self._cloudflare()
        if store is None:
            return False
        try:
            body = store.get(self._live_path("quotes"))
            previous = json.loads(body)["rows"] if body else []
        except Exception as exc:  # noqa: BLE001 -- keep the last object over a shrunken one
            logger.warning("R2 quotes object unreadable, left as it was: %s", exc)
            return False
        merged = {row["symbol"]: row for row in previous if (row.get("fetched_at") or "") >= before}
        merged.update({row["symbol"]: row for row in rows})
        return self._cloudflare_put("quotes", [merged[symbol] for symbol in sorted(merged)])

    def put_search_index(self, run_date: str, rows: list[dict[str, Any]]) -> bool:
        """``search-index/{market}/{run_date}.json``: what search needs of a run, no rating.

        Largest company first, as ``getSearchIndex`` orders it, so the Worker
        parses ~0.5 MB instead of the run.
        """
        store = self._cloudflare()
        if store is None:
            return False
        ordered = sorted(rows, key=lambda row: (row.get("market_cap") is None, -(row.get("market_cap") or 0), row["symbol"]))
        entries = [{key: row.get(key) for key in SEARCH_FIELDS} for row in ordered]
        path = f"search-index/{self.market}/{run_date}.json"
        store.put(path, json.dumps({"market": self.market, "run_date": run_date, "rows": entries}, separators=(",", ":")).encode(), "application/json")
        return True

    def put_company_facts(self, run_date: str, price_bar_as_of: Any, rows: list[dict[str, Any]]) -> bool:
        """``facts/{market}/latest.json``: the newest run's company facts, one read for a static page.

        Rows are arrays in ``FACT_FIELDS`` order. A publish of an older run (a re-publish
        or backfill) leaves a newer object alone. False without R2 or when skipped.
        """
        store = self._cloudflare()
        if store is None:
            return False
        path = f"facts/{self.market}/latest.json"
        try:
            held = json.loads(store.get(path) or b"null")
        except ValueError:
            held = None
        if isinstance(held, dict) and str(held.get("run_date") or "") > run_date:
            logger.info("%s holds run %s; run %s not written over it", path, held["run_date"], run_date)
            return False
        body = {
            "market": self.market,
            "run_date": run_date,
            "price_bar_as_of": price_bar_as_of,
            "fields": list(FACT_FIELDS),
            "rows": [[row.get(field) for field in FACT_FIELDS] for row in sorted(rows, key=lambda row: row["symbol"])],
        }
        store.put(path, json.dumps(body, separators=(",", ":"), default=str).encode(), "application/json")
        return True

    def archive_history(self, run_date: str, rows: list[dict[str, Any]]) -> str | None:
        """Keep the run's whole history rows in R2, checked by reading them back.

        ``archive/screener-history/{market}/{run_date}.json.gz``. D1 keeps only
        the columns the pages read, so this is the full history. Returns the
        path, or None without R2; raises if the read-back differs.
        """
        store = self._cloudflare()
        if store is None:
            return None
        path = f"archive/screener-history/{self.market}/{run_date}.json.gz"
        body = gzip.compress(json.dumps(rows, separators=(",", ":"), default=str).encode(), mtime=0)
        store.put(path, body)
        if store.get(path) != body:
            raise RuntimeError(f"R2 archive {path} did not read back as written")
        return path

    # -- notifications ----------------------------------------------------

    def snapshot_companies(self) -> dict[str, str | None]:
        """Symbol -> company name for this market's newest published run."""
        run = self.latest_completed_run()
        if not run:
            return {}
        rows = self._paged(
            "screener_snapshot",
            {
                "select": "symbol,company",
                "run_date": f"eq.{run['run_date']}",
                "order": "symbol.asc",
            },
        )
        return {str(row["symbol"]): row.get("company") for row in rows if row.get("symbol")}

    def recorded_event_keys(self, kind: str) -> dict[str, str]:
        """Each symbol's latest recorded event key of ``kind``, baselines included."""
        rows = self._keyed("market_events", {"select": "symbol,event_key", "kind": f"eq.{kind}"})
        latest: dict[str, str] = {}
        for row in rows:
            symbol, key = str(row["symbol"]), str(row["event_key"])
            if key > latest.get(symbol, ""):
                latest[symbol] = key
        return latest

    def recent_transcripts(self, since: str) -> list[dict[str, Any]]:
        """Call transcripts stored at or after ``since`` (an ISO timestamp)."""
        return self._paged(
            "transcripts",
            {
                "select": "symbol,quarter,call_date,created_at",
                "created_at": f"gte.{since}",
                "order": "created_at.asc",
            },
        )

    def recent_announcements(self, since: str, *, every: bool = False) -> list[dict[str, Any]]:
        """Announcements made at or after ``since`` (an ISO timestamp): the positive and negative ones, or ``every`` one."""
        params = {
            "select": "symbol,seq_id,announced_at,category,direction,event,summary,url,detail,value_cr",
            "announced_at": f"gte.{since}",
            "order": "announced_at.asc,symbol.asc,seq_id.asc",
        }
        if not every:
            params["direction"] = "neq.0"
        return self._paged("company_announcements", params)

    def announcements_to_describe(self, limit: int, since: str | None = None) -> list[dict[str, Any]]:
        """The newest announcements waiting for a line (workers.announcement_details), announced from ``since`` when given:
        positive or negative, or left in "other" by the rules, with a filing.

        Only those rows are stored with a null ``detail``; the table's partial index holds just them."""
        return self._request(
            "GET",
            "company_announcements",
            params=self._scoped({
                **({"announced_at": f"gte.{since}"} if since else {}),
                "select": "symbol,seq_id,announced_at,category,direction,event,subject,summary,url,classifier_version",
                "detail": "is.null",
                "url": "not.is.null",
                "order": "announced_at.desc",
                "limit": str(limit),
            }),
        ) or []

    def read_announcements_again(self, events: list[str], older_than: int) -> None:
        """Put the described announcements under these events back in line, where a reader before ``older_than`` labelled them."""
        self._request(
            "PATCH",
            "company_announcements",
            params=self._scoped({"event": f"in.({','.join(events)})", "classifier_version": f"lt.{older_than}", "url": "not.is.null"}),
            json={"detail": None},
            headers={"Prefer": "return=minimal"},
            retries=2,
        )

    def describe_company_announcements(self, rows: list[dict[str, Any]]) -> int:
        """Store each row's ``detail`` and ``value_cr``: the one write that changes a stored announcement."""
        for chunk in chunked(rows, 500):
            self._request(
                "POST",
                "company_announcements?on_conflict=market,symbol,seq_id",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
                retries=2,
            )
        return len(rows)

    def market_caps_and_prices(self, symbols: list[str]) -> dict[str, tuple[float | None, float | None]]:
        """Each symbol's (market cap in crore, close in rupees) at the newest published run (the snapshot keeps rupees)."""
        run = self.latest_completed_run()
        if not run or not symbols:
            return {}
        rows = self._paged_for_symbols(
            "screener_snapshot", {"select": "symbol,market_cap,current_price", "run_date": f"eq.{run['run_date']}"}, symbols
        )
        return {
            row["symbol"]: (float(row["market_cap"]) / 1e7 if row.get("market_cap") else None,
                            float(row["current_price"]) if row.get("current_price") else None)
            for row in rows
        }

    def oldest_announcement(self) -> str | None:
        """The earliest stored announcement's time (ISO), or None: where the backfill resumes."""
        rows = self._request(
            "GET",
            "company_announcements",
            params=self._scoped({"select": "announced_at", "order": "announced_at.asc", "limit": "1"}),
        )
        return rows[0]["announced_at"] if rows else None

    # -- concall feed ----------------------------------------------------------

    def calls_since(self, since: str) -> list[dict[str, Any]]:
        """Stored calls held on or after ``since``, with their scores, their filings' descriptions and no text."""
        return self._paged(
            "transcripts",
            {
                "select": (
                    "id,symbol,quarter,call_date,created_at,"
                    "transcript_documents(extraction_method,transcript_filing_documents(transcript_filings(description))),"
                    "transcript_sentiments(overall_score,guidance_direction,created_at),"
                    "transcript_outlooks(outlook_score,verified_fields,extraction,analysis_version,created_at)"
                ),
                "call_date": f"gte.{since}",
                "order": "call_date.desc,id.asc",
            },
            page=200,
        )

    def concall_call_dates(self) -> dict[tuple[str, str, str], str]:
        """The call date each feed row carries, keyed by (symbol, quarter, kind).

        A table without ``kind`` yet (storage/concalls_schema.sql not re-applied)
        holds earnings calls only.
        """
        order = {"order": "symbol.asc,quarter.asc"}
        try:
            rows = self._paged("concall_feed", {"select": "symbol,quarter,kind,call_date", **order})
        except Exception:  # noqa: BLE001 - Supabase or D1, an unknown column; a missing table fails again below
            rows = self._paged("concall_feed", {"select": "symbol,quarter,call_date", **order})
        return {
            (str(row["symbol"]), str(row["quarter"])[:10], str(row.get("kind") or "earnings")): str(row["call_date"])[:10]
            for row in rows
        }

    def scored_calls(self, since: str) -> list[dict[str, Any]]:
        """Earnings calls held on or after ``since`` whose tone and outlook are both scored: symbol, date, scores.

        An investor meeting is not the company's latest results call, and must not stand in for it.
        """
        return self._keyed("concall_feed", {
            "select": "symbol,call_date,tone_score,outlook_score", "kind": "eq.earnings", "call_date": f"gte.{since}",
            "tone_score": "not.is.null", "outlook_score": "not.is.null"})

    def replace_concall_feed(self, rows: list[dict[str, Any]], since: str, chunk_size: int = 200) -> int:
        """Write the feed's rows and drop calls older than ``since``.

        Keyed by kind where the rows carry it; rows written without it (a table
        not migrated yet) are earnings calls, one a quarter.
        """
        key = "market,symbol,quarter,kind" if any("kind" in row for row in rows) else "market,symbol,quarter"
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                f"concall_feed?on_conflict={key}",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
                retries=2,
            )
        self._request(
            "DELETE",
            "concall_feed",
            params=self._scoped({"call_date": f"lt.{since}"}),
            headers={"Prefer": "return=minimal"},
            retries=2,
        )
        self._put_concalls_objects(rows)
        return len(rows)

    def _put_concalls_objects(self, rows: list[dict[str, Any]]) -> None:
        """The Concalls page's calls, newest day first and, within a day, the last stored first.

        ``live/{market}/concalls.json`` is the newest ``CONCALLS_LATEST``, all an unfiltered page
        shows (~40 KB sent, against ~550 KB for ``concalls-all.json``, which a filter or a search reads).
        """
        ordered = sorted(rows, key=lambda row: row["symbol"])
        ordered.sort(key=lambda row: str(row.get("stored_at") or ""), reverse=True)
        ordered.sort(key=lambda row: str(row["call_date"]), reverse=True)
        calls = [{field: row.get(field) for field in CONCALL_FIELDS} for row in ordered]
        self._cloudflare_put("concalls-all", calls)
        self._cloudflare_put("concalls", calls[:CONCALLS_LATEST])

    def delete_concall_calls(self, keys: list[tuple[str, str, str]]) -> None:
        """Delete feed rows by (symbol, quarter, kind), one request each."""
        for symbol, quarter, kind in keys:
            self._request(
                "DELETE",
                "concall_feed",
                params=self._scoped({"symbol": f"eq.{symbol}", "quarter": f"eq.{quarter}", "kind": f"eq.{kind}"}),
                headers={"Prefer": "return=minimal"},
                retries=2,
            )

    def insert_market_events(
        self, rows: list[dict[str, Any]], chunk_size: int = 200
    ) -> int:
        """Record events not already recorded; returns how many were new.

        Idempotent on (market, kind, symbol, event_key): a worker that sees the
        same filing on its next run writes nothing, and the first sighting
        keeps its ``detected_at``.
        """
        written = 0
        for chunk in chunked(rows, chunk_size):
            inserted = self._request(
                "POST",
                "market_events?on_conflict=market,kind,symbol,event_key&select=id",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=ignore-duplicates,return=representation"},
                retries=2,
            )
            written += len(inserted or [])
        return written

    # -- upcoming events -------------------------------------------------------

    def upcoming_events(self) -> dict[str, dict[str, Any]]:
        """Every stored upcoming-events row, by symbol."""
        rows = self._keyed("upcoming_events", {"select": "*"})
        return {str(row["symbol"]): row for row in rows}

    def upsert_upcoming_events(self, rows: list[dict[str, Any]], chunk_size: int = 200) -> int:
        """Write whole rows, replacing a stock's earlier one."""
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "upcoming_events?on_conflict=market,symbol",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
                retries=2,
            )
        return len(rows)

    def put_upcoming_object(self, rows: Iterable[dict[str, Any]]) -> bool:
        """``live/{market}/upcoming.json``: every stock with a result or call date (Results, Concalls)."""
        return self._cloudflare_put("upcoming", [
            {field: row.get(field) for field in ("symbol", *UPCOMING_DATES)}
            for row in rows if any(row.get(field) for field in UPCOMING_DATES)
        ])

    def company_documents(self, kind: str) -> dict[str, list[dict[str, Any]]]:
        """Every stored document of one kind, by symbol."""
        found: dict[str, list[dict[str, Any]]] = {}
        for row in self._paged("company_documents", {"select": "symbol,url", "kind": f"eq.{kind}", "order": "symbol.asc,url.asc"}):
            found.setdefault(str(row["symbol"]), []).append(row)
        return found

    def upsert_company_documents(self, rows: list[dict[str, Any]], chunk_size: int = 500) -> int:
        """Write document links; one already stored is left as it is."""
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "company_documents?on_conflict=market,symbol,kind,url",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=ignore-duplicates,return=minimal"},
                retries=2,
            )
        return len(rows)

    def delete_company_documents(self, rows: list[dict[str, Any]], kind: str = "annual_report") -> int:
        """Remove the given ``symbol``/``url`` documents of one kind."""
        for row in rows:
            self._request(
                "DELETE",
                "company_documents",
                params=self._scoped({"symbol": f"eq.{row['symbol']}", "kind": f"eq.{kind}", "url": f"eq.{row['url']}"}),
                headers={"Prefer": "return=minimal"},
            )
        return len(rows)

    def prune_company_documents(self, before: str) -> None:
        """Drop links announced before ``before`` (an ISO timestamp); annual reports are kept to a count instead."""
        self._request(
            "DELETE",
            "company_documents",
            params=self._scoped({"announced_at": f"lt.{before}", "kind": "neq.annual_report"}),
            headers={"Prefer": "return=minimal"},
        )

    # -- commitments ledger (D1 only: workers/commitments.py) ----------------

    def commitment_call_ids(self) -> dict[str, list[str]]:
        """Each company's calls already applied to its ledger, without the ledger itself."""
        rows = self._paged("commitment_ledgers", self._scoped({"select": "symbol,call_ids", "order": "symbol.asc"}))
        return {row["symbol"]: _json_list(row["call_ids"]) for row in rows}

    def commitment_ledgers(self, symbols: list[str]) -> dict[str, list[dict[str, Any]]]:
        """The stored ledger of each of ``symbols`` that has one."""
        ledgers: dict[str, list[dict[str, Any]]] = {}
        for chunk in chunked(symbols, 100):
            rows = self._request("GET", "commitment_ledgers", params=self._scoped(
                {"select": "symbol,ledger", "symbol": f"in.({','.join(chunk)})"}))
            ledgers.update({row["symbol"]: _json_list(row["ledger"]) for row in rows or []})
        return ledgers

    def calls_with_highlights(self) -> list[list[str]]:
        """``[symbol, call date]`` of every call whose reading found a highlight."""
        rows = self._paged("commitment_readings", self._scoped(
            {"select": "symbol,call_date", "highlights": "neq.[]", "order": "symbol.asc,call_date.asc"}))
        return [[row["symbol"], str(row["call_date"])[:10]] for row in rows]

    def commitment_timelines(self, symbols: Iterable[str]) -> list[dict[str, Any]]:
        """Each of ``symbols``' ledgers with the dates of the calls applied to it."""
        rows = self._paged_for_symbols(
            "commitment_ledgers", {"select": "symbol,ledger,call_dates", "order": "symbol.asc"}, symbols)
        return [row | {"ledger": _json_list(row["ledger"]), "call_dates": _json_list(row["call_dates"])} for row in rows]

    def commitment_highlights(self, symbols: Iterable[str]) -> list[dict[str, Any]]:
        """Each reading of ``symbols``' calls: symbol, call date and its highlights."""
        rows = self._paged_for_symbols(
            "commitment_readings", {"select": "symbol,call_date,highlights", "order": "symbol.asc,call_date.desc"}, symbols)
        return [row | {"highlights": _json_list(row["highlights"])} for row in rows]

    def result_broadcasts(self, symbols: Iterable[str]) -> list[dict[str, Any]]:
        """When each stored filing of ``symbols`` was first announced: symbol and time only."""
        return self._paged_for_symbols(
            "quarterly_filings", {"select": "symbol,broadcast_at", "order": "symbol.asc,broadcast_at.asc"}, symbols)

    def put_call_highlights_object(self, symbol: str, rows: list[dict[str, Any]]) -> bool:
        """``live/{market}/call-highlights/{symbol}.json``: a company's call highlights, newest call first."""
        return self._cloudflare_put(f"call-highlights/{symbol}", rows)

    def put_read_calls_object(self, rows: list[list[str]]) -> bool:
        """``live/{market}/call-highlights-index.json``: the calls a link may open."""
        return self._cloudflare_put("call-highlights-index", rows)

    def put_commitments_object(self, symbol: str, ledger: list[dict[str, Any]], call_dates: list[str]) -> bool:
        """``live/{market}/commitments/{symbol}.json``: a company's ledger and the calls it was read from."""
        return self._cloudflare_put(f"commitments/{symbol}", ledger, call_dates=call_dates)

    def store_commitment_reading(self, reading: dict[str, Any], ledger: dict[str, Any]) -> None:
        """One call's reading, then its company's ledger with the call applied.

        In that order: a ledger written without its reading would mark the call
        applied with nothing kept; a reading without its ledger is read again
        next run and overwritten. Both tables are D1 only (``TABLE_BACKEND_D1``).
        """
        for table, key, row in (("commitment_readings", "market,transcript_id", reading),
                                ("commitment_ledgers", "market,symbol", ledger)):
            self._request("POST", f"{table}?on_conflict={key}", json=self._stamped([row]),
                          headers={"Prefer": "resolution=merge-duplicates,return=minimal"}, retries=2)

    # -- growth filings (D1 only: workers/growth_filings.py) ------------------

    def newest_growth_filing(self) -> str | None:
        """When the newest filing taken in was made, or None: where the next run goes on from."""
        rows = self._request("GET", "growth_filings", params=self._scoped(
            {"select": "announced_at", "order": "announced_at.desc", "limit": "1"}), retries=2)
        return rows[0]["announced_at"] if rows else None

    def take_growth_filings(self, rows: list[dict[str, Any]]) -> None:
        """Put filings in line to be read; one already there is left as it is."""
        for chunk in chunked(rows, 500):
            self._request("POST", "growth_filings?on_conflict=market,symbol,seq_id", json=self._stamped(chunk),
                          headers={"Prefer": "resolution=ignore-duplicates,return=minimal"}, retries=2)

    def waiting_growth_filings(self, queue: str, limit: int) -> list[dict[str, Any]]:
        """The filings waiting in a line ("sort", "read"): those never tried first, then the newest."""
        return self._request("GET", "growth_filings", params=self._scoped(
            {"select": "symbol,seq_id,announced_at,category,heading,url,queue,tries", "queue": f"eq.{queue}",
             "order": "tries.asc,announced_at.desc", "limit": str(limit)}), retries=2) or []

    def growth_filings(self, symbol: str) -> list[dict[str, Any]]:
        """One company's filings, oldest first, those read with what they state."""
        rows = self._request("GET", "growth_filings", params=self._scoped(
            {"select": "symbol,seq_id,announced_at,category,heading,url,queue,tries,items,read_by", "symbol": f"eq.{symbol}",
             "order": "announced_at.asc"}), retries=2) or []
        return [row | {"items": None if row["items"] is None else _json_list(row["items"])} for row in rows]

    def store_growth_filings(self, rows: list[dict[str, Any]]) -> None:
        """Write filings as they now stand: read, sorted, or tried once more."""
        for chunk in chunked(rows, 200):
            self._request("POST", "growth_filings?on_conflict=market,symbol,seq_id", json=self._stamped(chunk),
                          headers={"Prefer": "resolution=merge-duplicates,return=minimal"}, retries=2)

    def prune_growth_filings(self, since: str, before: str) -> None:
        """Drop the filings made between two dates (YYYY-MM-DD) that announce nothing; the rest are kept for good."""
        self._request("DELETE", f"growth_filings?announced_at=gte.{since}", params=self._scoped(
            {"announced_at": f"lt.{before}", "items": "eq.[]"}), headers={"Prefer": "return=minimal"}, retries=2)

    # -- company figures (D1 and R2 only: workers/company_facts.py) -----------

    def dated_documents(self, kind: str, since: str) -> list[dict[str, Any]]:
        """Stored documents of one kind announced since a date, with when they were."""
        return self._paged("company_documents", self._scoped(
            {"select": "symbol,url,announced_at", "kind": f"eq.{kind}", "announced_at": f"gte.{since}",
             "order": "symbol.asc,url.asc"}))

    def read_fact_documents(self) -> set[str]:
        """The ``source_id`` of every document already read, without its figures."""
        rows = self._paged("fact_readings", self._scoped(
            {"select": "symbol,source,source_id", "order": "symbol.asc,source.asc,source_id.asc"}))
        return {row["source_id"] for row in rows}

    def fact_companies(self) -> set[str]:
        """The companies with a stored reading."""
        return {row["symbol"] for row in self._paged("fact_readings", self._scoped(
            {"select": "symbol", "order": "symbol.asc,source.asc,source_id.asc"}))}

    def fact_readings(self, symbol: str) -> list[dict[str, Any]]:
        """Every reading of one company's documents."""
        rows = self._request("GET", "fact_readings", params=self._scoped(
            {"select": "source,source_id,filed_on,read_at,facts", "symbol": f"eq.{symbol}"}), retries=2) or []
        return [row | {"facts": _json_list(row["facts"])} for row in rows]

    def store_fact_reading(self, reading: dict[str, Any]) -> None:
        """One document's figures; a second reading of it replaces the first."""
        self._request("POST", "fact_readings?on_conflict=market,symbol,source,source_id", json=self._stamped([reading]),
                      headers={"Prefer": "resolution=merge-duplicates,return=minimal"}, retries=2)

    def store_settled_facts(self, symbol: str, reading: dict[str, Any]) -> None:
        """A stored document's figures, with the charts and parts their names were settled as."""
        self._request("PATCH", "fact_readings", params=self._scoped(
            {"symbol": f"eq.{symbol}", "source": f"eq.{reading['source']}", "source_id": f"eq.{reading['source_id']}"}),
            json={"facts": reading["facts"]}, headers={"Prefer": "return=minimal"}, retries=2)

    def remove_business_object(self, symbol: str) -> None:
        """Take down a company's file; no error where there is none."""
        if (store := self._cloudflare()) is not None:
            store.remove([f"business/{self.market}/{symbol}.json"])

    def put_business_object(self, symbol: str, body: dict[str, Any]) -> bool:
        """``business/{market}/{symbol}.json``: one company's operating figures over time."""
        store = self._cloudflare()
        if store is None:
            return False
        body = {"market": self.market, "written_at": datetime.now(UTC).isoformat(timespec="seconds"), **body}
        store.put(f"business/{self.market}/{symbol}.json",
                  json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode(), "application/json")
        return True

    def upsert_company_announcements(self, rows: list[dict[str, Any]], chunk_size: int = 500) -> int:
        """Write classified announcements; one already stored is left as it is.

        A D1-only table (``storage/d1/company_announcements.sql``): its step sets
        ``TABLE_BACKEND_D1=company_announcements``."""
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "company_announcements?on_conflict=market,symbol,seq_id",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=ignore-duplicates,return=minimal"},
                retries=2,
            )
        return len(rows)

    def prune_company_announcements(self, before: str) -> None:
        """Drop announcements made before ``before`` (an ISO timestamp)."""
        self._request(
            "DELETE",
            "company_announcements",
            params=self._scoped({"announced_at": f"lt.{before}"}),
            headers={"Prefer": "return=minimal"},
        )

    def announcements_object(self, name: str = "announcements") -> list[dict[str, Any]] | None:
        """The rows of ``live/{market}/{name}.json``; None when R2 is off, or the object absent or unreadable."""
        store = self._cloudflare()
        if store is None:
            return None
        try:
            body = store.get(self._live_path(name))
            return json.loads(body)["rows"] if body else None
        except Exception as exc:  # noqa: BLE001 -- rebuilt from the table instead
            logger.warning("R2 announcements object unreadable: %s", exc)
            return None

    def put_announcements_object(self, rows: list[dict[str, Any]], name: str = "announcements") -> bool:
        """``live/{market}/{name}.json``: recent announcements, or one day's (``announcements-day/{date}``)."""
        return self._cloudflare_put(name, rows)

    def remove_live_objects(self, names: list[str]) -> None:
        """Delete ``live/{market}/{name}.json`` for each name; R2 off or an R2 error only logs."""
        store = self._cloudflare()
        if store is None or not names:
            return
        try:
            store.remove([self._live_path(name) for name in names])
        except Exception as exc:  # noqa: BLE001 -- a stale object is unread, not wrong
            logger.warning("R2 objects not removed (%s): %s", ", ".join(names), exc)

    def prune_market_events(self, before: str) -> None:
        """Drop events first seen before ``before`` (an ISO timestamp)."""
        self._request(
            "DELETE",
            "market_events",
            params=self._scoped({"detected_at": f"lt.{before}"}),
            headers={"Prefer": "return=minimal"},
        )

    def delete_stale_snapshot_rows(self, run_date: str, symbols: Iterable[str]) -> None:
        """Remove rows for a re-ingested date that the new run no longer covers.

        A merge-only upsert cannot express a shrinking universe: if a symbol is
        delisted between two loads of the same date, its old row would survive
        and the dashboard would keep showing a stock the run did not evaluate.
        """
        keep = sorted({str(symbol) for symbol in symbols if symbol})
        if not keep:
            return
        # PostgREST puts filters in the URL, so an ~2,400-symbol `not.in` list
        # would exceed practical URL limits. Read the stored symbols back and
        # delete only the difference, which is empty on the normal path.
        stored = self._request(
            "GET",
            "screener_snapshot",
            params=self._scoped({"select": "symbol", "run_date": f"eq.{run_date}"}),
        ) or []
        obsolete = sorted({row["symbol"] for row in stored} - set(keep))
        for chunk in chunked([{"symbol": s} for s in obsolete], 100):
            symbols_csv = ",".join(f'"{row["symbol"]}"' for row in chunk)
            self._request(
                "DELETE",
                "screener_snapshot",
                params=self._scoped({
                    "run_date": f"eq.{run_date}",
                    "symbol": f"in.({symbols_csv})",
                }),
                headers={"Prefer": "return=minimal"},
            )

    # -- history ------------------------------------------------------------

    def upsert_history_rows(
        self,
        rows: list[dict[str, Any]],
        chunk_size: int = 500,
    ) -> int:
        written = 0
        # History rows are narrow, so they chunk larger than snapshot rows.
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "screener_history?on_conflict=market,observed_on,symbol",
                json=self._stamped(chunk),
                retries=2,
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
            written += len(chunk)
        return written

    def upsert_estimate_rows(
        self,
        rows: list[dict[str, Any]],
        chunk_size: int = 500,
    ) -> int:
        """Record analyst-estimate observations, first sighting wins.

        Keyed on the vendor fetch, and ignore-duplicates rather than merge: a
        cached fetch reaches several daily runs, and the row must keep the
        run date it was first published under.
        """
        written = 0
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "estimate_history?on_conflict=market,symbol,fetched_at",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=ignore-duplicates,return=minimal"},
            )
            written += len(chunk)
        return written

    def upsert_simulated_rankings(
        self,
        rows: list[dict[str, Any]],
        chunk_size: int = 1000,
    ) -> int:
        """Backtest rankings for the Returns page; written only by the backfill tool."""
        written = 0
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "simulated_rankings?on_conflict=market,observed_on,symbol",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
            written += len(chunk)
        return written

    def delete_simulated_rankings(self, before: str) -> None:
        """Drop this market's backtest rankings dated before ``before``.

        A rebuild under different weights ranks different symbols, and the
        upsert key includes the symbol, so writing the new top 50 over the old
        would leave every name that dropped out sitting beside its replacement.
        """
        self._request(
            "DELETE",
            "simulated_rankings",
            params=self._scoped({"observed_on": f"lt.{before}"}),
            headers={"Prefer": "return=minimal"},
            retries=2,
        )

    def delete_simulated_states(self, before: str) -> None:
        """Drop this market's weekly hold-rule sets dated before ``before``.

        A rebuild that ends on a different day signals on different dates, so a
        week the old build had and the new one does not would otherwise stay.
        """
        self._request(
            "DELETE",
            "simulated_states",
            params=self._scoped({"observed_on": f"lt.{before}"}),
            headers={"Prefer": "return=minimal"},
            retries=2,
        )

    def upsert_simulated_states(
        self,
        rows: list[dict[str, Any]],
        chunk_size: int = 50,
    ) -> int:
        """Weekly hold-rule sets for the Returns page; a few KB a row, so small chunks."""
        written = 0
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "simulated_states?on_conflict=market,observed_on",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
            written += len(chunk)
        return written

    def upsert_universe_index(
        self,
        rows: list[dict[str, Any]],
        chunk_size: int = 1000,
    ) -> int:
        """Daily equal-weight universe returns, one row per session."""
        written = 0
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "universe_index?on_conflict=market,observed_on",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
            written += len(chunk)
        return written

    def valuation_bases(self) -> list[dict[str, Any]]:
        """Each symbol's trailing year, balance sheet and shares (`screener.valuation_basis`)."""
        return self._keyed("valuation_basis", {"select": (
            "symbol,net_profit_ttm,book_equity,ebitda_ttm,revenue_ttm,total_debt,total_cash,period_end")})

    def valuation_basis_periods(
        self, symbols: Iterable[str], chunk_size: int = 100
    ) -> dict[str, str | None]:
        """Symbol -> the quarter its stored basis runs to (None: unknown)."""
        found: dict[str, str | None] = {}
        for chunk in chunked(list(dict.fromkeys(symbols)), chunk_size):
            symbols_csv = ",".join(f'"{symbol}"' for symbol in chunk)
            for row in self._paged(
                "valuation_basis",
                {"select": "symbol,period_end", "symbol": f"in.({symbols_csv})"},
            ):
                found[str(row["symbol"])] = row.get("period_end")
        return found

    def upsert_valuation_basis(
        self,
        rows: list[dict[str, Any]],
        chunk_size: int = 1000,
    ) -> int:
        """Each symbol's valuation basis, replacing the one it had.

        One row per symbol; see storage/valuation_basis_schema.sql.
        """
        written = 0
        for chunk in chunked(rows, chunk_size):
            self._request(
                "POST",
                "valuation_basis?on_conflict=market,symbol",
                json=self._stamped(chunk),
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
                retries=2,
            )
            written += len(chunk)
        return written

    # -- retention ----------------------------------------------------------

    def prune_snapshots(self, keep_runs: int = 2, batch_size: int = PRUNE_BATCH_SIZE) -> int:
        """Drop all but this market's newest ``keep_runs`` snapshots.

        The snapshot rows of each doomed run are deleted first, a batch at a
        time, and only then the run itself through ``prune_screener_snapshots``.
        Left to the function alone, deleting a run cascades to its ~2,300
        snapshot rows of ~27 KB each in one statement, which outran the
        database's statement timeout on every publish (October 2026) and left
        three runs per market behind. With the rows gone first the cascade is
        empty and the function's delete is instant.
        """
        runs = self._request(
            "GET",
            "screener_runs",
            params=self._scoped({"select": "run_date", "order": "run_date.desc"}),
        ) or []
        doomed = [str(row["run_date"]) for row in runs[max(1, int(keep_runs)) :]]
        for run_date in doomed:
            self._delete_snapshot_rows(run_date, batch_size)
        removed = self._request(
            "POST",
            "rpc/prune_screener_snapshots",
            json={"keep_runs": int(keep_runs), "p_market": self.market},
        )
        return int(removed or 0)

    def _delete_snapshot_rows(self, run_date: str, batch_size: int) -> int:
        """Delete one run's snapshot rows, ``batch_size`` symbols per statement."""
        deleted = 0
        previous: list[str] = []
        while True:
            rows = self._request(
                "GET",
                "screener_snapshot",
                params=self._scoped(
                    {
                        "select": "symbol",
                        "run_date": f"eq.{run_date}",
                        "order": "symbol.asc",
                        "limit": str(batch_size),
                    }
                ),
            ) or []
            symbols = [str(row["symbol"]) for row in rows if row.get("symbol")]
            if not symbols:
                return deleted
            if symbols == previous:
                # The last delete removed nothing; looping would never end.
                raise RuntimeError(f"Snapshot rows of {self.market} {run_date} were not deleted")
            previous = symbols
            symbols_csv = ",".join(f'"{symbol}"' for symbol in symbols)
            self._request(
                "DELETE",
                "screener_snapshot",
                params=self._scoped(
                    {"run_date": f"eq.{run_date}", "symbol": f"in.({symbols_csv})"}
                ),
                headers={"Prefer": "return=minimal"},
                retries=2,
            )
            deleted += len(symbols)
            logger.info("Pruned %d snapshot rows of %s %s", deleted, self.market, run_date)

    # -- access control -----------------------------------------------------

    def grant_access(self, email: str, role: str = "viewer") -> dict[str, Any]:
        rows = self._request(
            "POST",
            "dashboard_allowlist?on_conflict=email",
            json={"email": email.strip().lower(), "role": role},
            headers={"Prefer": "resolution=merge-duplicates,return=representation"},
        )
        return rows[0] if rows else {}

    def revoke_access(self, email: str) -> None:
        self._request(
            "DELETE",
            "dashboard_allowlist",
            params={"email": f"eq.{email.strip().lower()}"},
            headers={"Prefer": "return=minimal"},
        )

    def list_access(self) -> list[dict[str, Any]]:
        return self._request(
            "GET",
            "dashboard_allowlist",
            params={"select": "*", "order": "email.asc"},
        ) or []


def _json_list(value: Any) -> list[Any]:
    """A JSON array column as D1 returns it: text, or already parsed."""
    if isinstance(value, str):
        value = json.loads(value or "[]")
    return list(value or [])
