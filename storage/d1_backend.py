"""Tables on Cloudflare D1 behind the repositories' PostgREST calls.

Both repositories send every call through ``self.session.request(method, url,
...)`` against PostgREST. ``table_session()`` hands them the session for
``TABLE_BACKEND``:

* ``supabase`` (also unset or ""): a plain ``requests.Session``, as before.
* ``dual``: writes go to Supabase, then to D1, where an error is logged and never
  fails the run; reads go to Supabase.
* ``d1``: D1 alone.

That value is the default; a table can be moved on its own by naming it in
``TABLE_BACKEND_DUAL``, ``TABLE_BACKEND_DUAL_D1`` (writes as ``dual``, reads from
D1) or ``TABLE_BACKEND_D1``, comma lists of tables.

The D1 session turns the small part of PostgREST the repositories use into one
SQLite statement per call (`translate`) and runs it through D1's REST API. A bulk
upsert is one statement with one parameter, a JSON array read by ``json_each``,
so it stays inside D1's 100-parameter and 100 KB statement limits. An update that
changes nothing (``updated_at`` aside) is not written, which is what keeps a
re-sent run inside the Free plan's 100k rows written a day.
"""

from __future__ import annotations

import contextlib
import csv
import json
import logging
import os
import re
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import requests

from storage.d1_layout import COLUMNS, EXTRA_COLUMN, SKIPPED_COLUMNS, TABLES, packed, real_columns, to_d1

logger = logging.getLogger(__name__)

BACKENDS = ("supabase", "dual", "d1")
# Per-table overrides of TABLE_BACKEND; dual_d1 writes like dual and reads D1.
TABLE_MODE_LISTS = {"TABLE_BACKEND_DUAL": "dual", "TABLE_BACKEND_DUAL_D1": "dual_d1", "TABLE_BACKEND_D1": "d1"}
D1_API = "https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{database}/query"
# D1 refuses a string over 2 MB; a bulk write's JSON array is split below that.
MAX_PAYLOAD_BYTES = 1_500_000
DEFAULT_MAX_ROWS_WRITTEN = 90_000
WRITE_METHODS = {"POST", "PATCH", "DELETE"}
MIRROR_TIMEOUT_SECONDS = 15
MIRROR_FAILURES_BEFORE_OFF = 3
# A column the writer stamps on every run; a row equal in all else is unchanged.
STAMP_COLUMN = "updated_at"
# A table whose key is a counter Postgres fills in (a sequence); D1 counts on from the largest.
COUNTER_KEYS = {"market_events": "id"}
# Its rows' identity in D1, where the counter is D1's own: a copy from Supabase is matched on it.
NATURAL_KEYS = {"market_events": ("market", "kind", "symbol", "event_key")}
# Postgres deletes these children with their parent (a foreign key); D1 has no such key.
# parent: ((child, child's columns, the parent's columns they hold), ...), in one database.
CASCADES = {
    "screener_runs": (("screener_snapshot", ("market", "run_date"), ("market", "run_date")),),
    "transcripts": (
        ("transcript_sentiments", ("transcript_id",), ("id",)),
        ("transcript_outlooks", ("transcript_id",), ("id",)),
    ),
}
# Supabase fills in these tables' ids, defaults and (transcript_filings) updated_at, so a copy of
# the request would reach D1 without them: D1 gets the rows Supabase returns, upserted on the
# writer's own on_conflict or else on the key named here.
RETURNED_ROW_KEYS = {
    "transcript_filings": "id", "transcript_filing_documents": "filing_id", "transcript_documents": "id",
    "transcripts": "id", "transcript_sentiments": "id", "transcript_outlooks": "id",
}
REFUSED = "D1 backend: "  # how a D1 session's refusal (UnsupportedQuery) begins
PRUNE_RPC = "prune_screener_snapshots"
_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$")
_COMPARISONS = {"eq": "=", "neq": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}

Statement = tuple[str, list[Any]]
Executor = Callable[[str, str, list[Any]], tuple[list[dict[str, Any]], int]]


class UnsupportedQuery(ValueError):
    """A PostgREST feature with no D1 form yet (an embedded resource, an RPC)."""


class WriteCeilingReached(RuntimeError):
    """This run has written ``D1_MAX_ROWS_WRITTEN`` rows; further writes are refused."""


def backend_name(env: Mapping[str, str] | None = None) -> str:
    name = str((os.environ if env is None else env).get("TABLE_BACKEND") or "supabase").strip().lower()
    if name not in BACKENDS:
        raise ValueError(f"TABLE_BACKEND must be one of {BACKENDS}, not {name!r}")
    return name


def table_modes(env: Mapping[str, str]) -> dict[str, str]:
    """Each table named in a ``TABLE_BACKEND_*`` list, with its mode."""
    modes: dict[str, str] = {}
    for variable, mode in TABLE_MODE_LISTS.items():
        for table in filter(None, (t.strip().lower() for t in str(env.get(variable) or "").split(","))):
            if modes.setdefault(table, mode) != mode:
                raise ValueError(f"{table} is named in more than one of {', '.join(TABLE_MODE_LISTS)}")
    return modes


def table_of(url: str) -> str:
    """The table a PostgREST URL names (an RPC's function name, which no list holds)."""
    return urlsplit(url).path.rsplit("/", 1)[-1]


def table_session(env: Mapping[str, str] | None = None) -> requests.Session:
    """The session a repository sends its PostgREST calls through."""
    env = os.environ if env is None else env
    name = backend_name(env)
    modes = table_modes(env)
    if name == "supabase" and not modes:
        return requests.Session()
    # A mirror must never hold a run up: a short timeout, as the R2 mirror has.
    # Once any table reads D1 the shared session waits 60 s, dual tables too.
    reads_d1 = name == "d1" or any(mode != "dual" for mode in modes.values())
    timeout = int(env.get("D1_TIMEOUT_SECONDS") or (60 if reads_d1 else MIRROR_TIMEOUT_SECONDS))
    d1 = D1Session(
        rest_executor(env, timeout),
        max_rows_written=int(env.get("D1_MAX_ROWS_WRITTEN") or DEFAULT_MAX_ROWS_WRITTEN),
    )
    supabase = requests.Session()
    sessions = {
        "supabase": supabase,
        "dual": DualSession(supabase, d1),
        "dual_d1": DualSession(supabase, d1, read_mirror=True),
        "d1": d1,
    }
    if not modes:
        return sessions[name]
    return TableRouter(sessions[name], {table: sessions[mode] for table, mode in modes.items()})


# -- PostgREST -> SQLite ----------------------------------------------------


def _name(value: str) -> str:
    if not _IDENTIFIER.match(value):
        raise UnsupportedQuery(f"not a plain column or table name: {value!r}")
    return f'"{value}"'


def _column(table: str, column: str) -> str:
    """A column as SQL: a packed table's overflow column is read out of its JSON "extra"."""
    name = _name(column)
    if packed(table) and column not in real_columns(table):
        return f"json_extract({EXTRA_COLUMN}, '$.\"{column}\"')"
    return name


def _in_list(value: str) -> list[str]:
    inner = value.strip()
    if not (inner.startswith("(") and inner.endswith(")")):
        raise UnsupportedQuery(f"bad in-list: {value!r}")
    return next(csv.reader([inner[1:-1]], skipinitialspace=True), [])


def _condition(table: str, column: str, expression: str) -> Statement:
    negate = expression.startswith("not.")
    if negate:
        expression = expression[4:]
    op, _, value = expression.partition(".")
    target = _column(table, column)
    if op in _COMPARISONS:
        # D1 stores a boolean as 0/1; PostgREST spells it true/false.
        bound = {"true": 1, "false": 0}.get(value, value) if op in ("eq", "neq") else value
        if target.startswith("json_extract") and isinstance(bound, str):
            # A JSON value has no column affinity: "10" would compare as text, above every number.
            with contextlib.suppress(ValueError):
                bound = float(bound)
        sql, args = f"{target} {_COMPARISONS[op]} ?", [bound]
    elif op == "like":
        sql, args = f"{target} LIKE ?", [value.replace("*", "%")]
    elif op == "in":
        # One parameter whatever the list's length: D1 allows 100 per statement.
        sql, args = f"{target} IN (SELECT value FROM json_each(?))", [json.dumps(_in_list(value))]
    elif op == "is":
        literal = {"null": "NULL", "true": "1", "false": "0"}.get(value.lower())
        if literal is None:
            raise UnsupportedQuery(f"is.{value}")
        sql, args = (f"{target} IS NULL" if literal == "NULL" else f"{target} = {literal}"), []
    else:
        raise UnsupportedQuery(f"filter operator {op!r}")
    return (f"NOT ({sql})" if negate else sql), args


def _where(table: str, filters: list[tuple[str, str]]) -> Statement:
    parts, args = [], []
    for column, expression in filters:
        sql, values = _condition(table, column, expression)
        parts.append(sql)
        args.extend(values)
    return (" WHERE " + " AND ".join(parts) if parts else ""), args


def _order(table: str, value: str) -> str:
    terms = []
    for term in value.split(","):
        column, *modifiers = term.strip().split(".")
        descending = "desc" in modifiers
        # PostgREST's defaults: nulls last ascending, first descending.
        nulls = "FIRST" if "nullsfirst" in modifiers or (descending and "nullslast" not in modifiers) else "LAST"
        terms.append(f"{_column(table, column)} {'DESC' if descending else 'ASC'} NULLS {nulls}")
    return ", ".join(terms)


def _select(table: str, value: str | None) -> str:
    if not value or value.strip() == "*":
        return "*"
    if "(" in value or "->" in value or ":" in value:
        raise UnsupportedQuery(f"select {value!r}: embedded resources, aliases and JSON paths have no D1 form yet")
    columns = [column.strip() for column in value.split(",")]
    if not packed(table):
        return ", ".join(_name(column) for column in columns)
    skipped = SKIPPED_COLUMNS.get(table, set())
    return ", ".join(
        f"NULL AS {_name(column)}" if column in skipped
        else _name(column) if column in real_columns(table)
        else f"{_column(table, column)} AS {_name(column)}"
        for column in columns
    )


def _rows_body(body: Any) -> list[dict[str, Any]]:
    rows = body if isinstance(body, list) else [body]
    if not all(isinstance(row, dict) for row in rows):
        raise UnsupportedQuery("a write body must be an object or a list of objects")
    return rows


def _insert(
    table: str, rows: list[dict[str, Any]], resolution: str | None, conflict: str | None, *, returning: bool = False
) -> Statement:
    columns = list(dict.fromkeys(key for row in rows for key in row))
    values = [f"json_extract(value, '$.\"{column}\"')" for column in columns]
    counter = COUNTER_KEYS.get(table)
    generated = bool(counter) and counter not in columns
    if generated:
        # One statement, so the largest key is read once: each row takes the next number.
        columns.append(counter)
        values.append(f"(SELECT coalesce(max({_name(counter)}), 0) FROM {_name(table)}) + json_each.key + 1")
    names = ", ".join(_name(column) for column in columns)
    sql = f"INSERT INTO {_name(table)} ({names}) SELECT {', '.join(values)} FROM json_each(?) WHERE true"
    if resolution == "ignore-duplicates":
        sql += " ON CONFLICT DO NOTHING"
    elif resolution == "merge-duplicates":
        if not conflict:
            raise UnsupportedQuery(f"an upsert into {table} needs on_conflict")
        keys = [key.strip() for key in conflict.split(",")]
        # A stored row keeps its number: a generated one is for a new row only.
        rest = [column for column in columns if column not in keys and not (generated and column == counter)]
        target = f"{_name(table)}."
        # A packed row's overflow columns are merged into the stored ones, so a row
        # written with a few columns (logo domains) keeps the rest.
        merged = {
            column: f"json_patch(coalesce({target}{_name(column)}, '{{}}'), excluded.{_name(column)})"
            for column in rest if column == EXTRA_COLUMN and packed(table)
        }
        new = {column: merged.get(column, f"excluded.{_name(column)}") for column in rest}
        if rest and returning:
            # PostgREST returns the row even when nothing changed, and callers read it.
            sets = ", ".join(f"{_name(column)} = {new[column]}" for column in rest)
            sql += f" ON CONFLICT ({', '.join(_name(key) for key in keys)}) DO UPDATE SET {sets}"
        elif rest:
            changes = " OR ".join(
                f"{target}{_name(column)} IS NOT {new[column]}" for column in rest if column != STAMP_COLUMN
            ) or "0"
            sets = ", ".join(f"{_name(column)} = {new[column]}" for column in rest)
            sql += f" ON CONFLICT ({', '.join(_name(key) for key in keys)}) DO UPDATE SET {sets} WHERE {changes}"
        else:
            sql += " ON CONFLICT DO NOTHING"
    return sql, [json.dumps(rows, default=str)]


def translate(method: str, url: str, params: Mapping[str, Any] | None, body: Any, prefer: str = "") -> Statement:
    """One PostgREST call as one SQLite statement and its arguments."""
    parts = urlsplit(url)
    path = parts.path.rsplit("/rest/v1/", 1)[-1].strip("/")
    if path.startswith("rpc/"):
        raise UnsupportedQuery(f"{path} has no D1 form yet")
    table = _name(path)
    query = [*parse_qsl(parts.query, keep_blank_values=True), *((params or {}).items())]
    controls = {key: str(value) for key, value in query if key in {"select", "order", "limit", "offset", "on_conflict"}}
    filters = [(key, str(value)) for key, value in query if key not in controls]
    returning = " RETURNING *" if "return=representation" in prefer else ""
    if method == "GET":
        where, args = _where(path, filters)
        sql = f"SELECT {_select(path, controls.get('select'))} FROM {table}{where}"
        if "order" in controls:
            sql += f" ORDER BY {_order(path, controls['order'])}"
        if "limit" in controls or "offset" in controls:
            sql += " LIMIT ? OFFSET ?"
            args += [int(controls.get("limit", -1)), int(controls.get("offset", 0))]
        return sql, args
    if method == "POST":
        resolution = next((part.split("=", 1)[1] for part in prefer.split(",") if part.strip().startswith("resolution=")), None)
        rows = [to_d1(path, row) for row in _rows_body(body)]
        sql, args = _insert(
            path, rows, resolution and resolution.strip(), controls.get("on_conflict"), returning=bool(returning)
        )
        return sql + returning, args
    if method == "PATCH":
        if not isinstance(body, dict) or not body:
            raise UnsupportedQuery("PATCH needs an object body")
        where, args = _where(path, filters)
        body = {key: value for key, value in body.items() if path not in COLUMNS or key in COLUMNS[path]}
        loose = {key: body.pop(key) for key in list(body) if packed(path) and key not in real_columns(path)}
        loose = {key: value for key, value in loose.items() if key not in SKIPPED_COLUMNS.get(path, set())}
        sets = [f"{_name(column)} = ?" for column in body]
        values = [json.dumps(value) if isinstance(value, (dict, list)) else value for value in body.values()]
        if loose:
            sets.append(f"{EXTRA_COLUMN} = json_patch(coalesce({EXTRA_COLUMN}, '{{}}'), ?)")
            values.append(json.dumps(loose, default=str))
        if not sets:
            raise UnsupportedQuery(f"PATCH on {path} names no column D1 keeps")
        return f"UPDATE {table} SET {', '.join(sets)}{where}{returning}", values + args
    if method == "DELETE":
        where, args = _where(path, filters)
        if not where:
            raise UnsupportedQuery(f"refusing an unfiltered DELETE on {path}")
        return f"DELETE FROM {table}{where}{returning}", args
    raise UnsupportedQuery(f"method {method}")


def _cascade(url: str, params: Mapping[str, Any] | None, child: str, columns: tuple[str, ...], held: tuple[str, ...]) -> Statement:
    """Delete the child rows of the parent rows a DELETE names, read before the parent goes."""
    parents, args = translate("GET", url, {**(params or {}), "select": ",".join(held)}, None)
    return f"DELETE FROM {_name(child)} WHERE ({', '.join(map(_name, columns))}) IN ({parents})", args


def _split(rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Rows in groups whose JSON stays under D1's string limit."""
    groups, group, size = [], [], 0
    for row in rows:
        length = len(json.dumps(row, default=str))
        if group and size + length > MAX_PAYLOAD_BYTES:
            groups.append(group)
            group, size = [], 0
        group.append(row)
        size += length
    return [*groups, group] if group else groups


def _decoded(table: str, row: dict[str, Any]) -> dict[str, Any]:
    # shortcut: any text holding a JSON object or array is read back as JSON, since D1
    # stores jsonb as text; upgrade to the column types once storage/d1/*.sql exists.
    out = {}
    for key, value in row.items():
        if isinstance(value, str) and value[:1] in "{[":
            with contextlib.suppress(ValueError):
                value = json.loads(value)
        out[key] = value
    if packed(table) and EXTRA_COLUMN in out:
        extra = out.pop(EXTRA_COLUMN)
        out = {**(extra if isinstance(extra, dict) else {}), **out}  # a real column wins
    return out


# -- sessions ----------------------------------------------------------------


def _response(status: int, payload: Any = None, text: str | None = None) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response._content = (text if text is not None else ("" if payload is None else json.dumps(payload, default=str))).encode()
    response.headers["Content-Type"] = "application/json"
    return response


class D1Session:
    """A stand-in for ``requests.Session`` that answers PostgREST calls from D1."""

    def __init__(self, execute: Executor, *, max_rows_written: int = DEFAULT_MAX_ROWS_WRITTEN):
        self.execute = execute
        self.max_rows_written = max_rows_written
        # shortcut: the ceiling counts this process's writes, not the account's day;
        # upgrade to D1's analytics API if two writers ever share a day's budget.
        self.rows_written = 0

    def request(self, method: str, url: str, *, params=None, json=None, headers=None, **_: Any) -> requests.Response:
        method = method.upper()
        prefer = (headers or {}).get("Prefer", "")
        table = table_of(url)
        try:
            if method in WRITE_METHODS and self.rows_written >= self.max_rows_written:
                raise WriteCeilingReached(
                    f"D1 write ceiling reached: {self.rows_written} rows written by this run "
                    f"(D1_MAX_ROWS_WRITTEN={self.max_rows_written})"
                )
            if table == PRUNE_RPC:
                return _response(200, self._prune(json or {}))
            if method == "DELETE":
                translate(method, url, params, None)  # an unfiltered delete is refused before any child goes
                for child, columns, held in CASCADES.get(table, ()):
                    self._run(child, *_cascade(url, params, child, columns, held))
            bodies = _split(_rows_body(json)) if method == "POST" else [json]
            found: list[dict[str, Any]] = []
            for body in bodies:
                sql, args = translate(method, url, params, body, prefer)
                found.extend(_decoded(table, row) for row in self._run(table, sql, args))
        except UnsupportedQuery as exc:
            return _response(400, text=f"{REFUSED}{exc}")
        if method == "GET" or "return=representation" in prefer:
            return _response(200, found)
        return _response(201 if method == "POST" else 204)

    def _run(self, table: str, sql: str, args: list[Any]) -> list[dict[str, Any]]:
        rows, written = self.execute(table, sql, args)
        self.rows_written += written
        return rows

    def _prune(self, body: Mapping[str, Any]) -> int:
        """``prune_screener_snapshots``: all but each market's newest ``keep_runs`` runs, rows first."""
        doomed = (
            "SELECT market, run_date FROM (SELECT market, run_date, row_number() OVER "
            "(PARTITION BY market ORDER BY run_date DESC) AS position FROM screener_runs "
            "WHERE ? IS NULL OR market = ?) WHERE position > max(1, ?)"
        )
        args = [body.get("p_market"), body.get("p_market"), int(body.get("keep_runs") or 2)]
        self._run("screener_snapshot", f"DELETE FROM screener_snapshot WHERE (market, run_date) IN ({doomed})", args)
        removed = self._run(
            "screener_runs", f"DELETE FROM screener_runs WHERE (market, run_date) IN ({doomed}) RETURNING 1", args
        )
        return len(removed)


class DualSession:
    """Supabase stays the system of record; D1 receives a copy of every write."""

    def __init__(self, primary: requests.Session, mirror: D1Session, *, read_mirror: bool = False):
        self.primary = primary
        self.mirror = mirror
        self.read_mirror = read_mirror  # dual_d1: reads come from D1 while every copy has landed
        self.failures = 0
        self.mirroring = True

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        if self.read_mirror and method.upper() not in WRITE_METHODS:
            try:
                response = self.mirror.request(method, url, **kwargs)
            except Exception as exc:  # D1 down, or past its daily limit: Supabase holds every row
                logger.warning("D1 read failed for %s (%s); read from Supabase", urlsplit(url).path, exc)
            else:
                if response.status_code != 400 or not response.text.startswith(REFUSED):
                    return response
                # An embedded resource has no D1 form yet: Supabase answers it, D1 never guesses.
                logger.info("D1 cannot answer %s %s; read from Supabase", method, urlsplit(url).path)
        elif table_of(url) in RETURNED_ROW_KEYS and method.upper() in ("POST", "PATCH"):
            return self._write_returned(method, url, kwargs)
        response = self.primary.request(method, url, **kwargs)
        if self.mirroring and method.upper() in WRITE_METHODS and response.ok:
            self._copy(method, url, kwargs)
        return response

    def _write_returned(self, method: str, url: str, kwargs: dict[str, Any]) -> requests.Response:
        """Write Supabase asking for the rows back, and upsert those rows into D1."""
        headers = dict(kwargs.get("headers") or {})
        prefer = [part.strip() for part in str(headers.get("Prefer", "")).split(",") if part.strip()]
        asked = "return=representation" in prefer
        headers["Prefer"] = ",".join([*(part for part in prefer if not part.startswith("return=")), "return=representation"])
        response = self.primary.request(method, url, **{**kwargs, "headers": headers})
        if not response.ok:
            return response
        rows = response.json() if response.content else []
        if self.mirroring and rows:
            parts = urlsplit(url)
            query = dict([*parse_qsl(parts.query), *((kwargs.get("params") or {}).items())])
            key = (method.upper() == "POST" and query.get("on_conflict")) or RETURNED_ROW_KEYS[table_of(url)]
            self._copy(
                "POST",
                f"{parts.scheme}://{parts.netloc}{parts.path}?on_conflict={key}",
                {"json": rows, "headers": {"Prefer": "resolution=merge-duplicates,return=minimal"}},
            )
        # The caller asked for no rows (return=minimal): it gets none, as from Supabase.
        return response if asked else _response(201 if method.upper() == "POST" else 204)

    def _stop_reading_mirror(self) -> None:
        """A missed copy leaves D1 stale: dual_d1 reads Supabase for the rest of the run."""
        if self.read_mirror:
            logger.warning("D1 missed a copy; reads go to Supabase for the rest of this run")
            self.read_mirror = False

    def _copy(self, method: str, url: str, kwargs: dict[str, Any]) -> None:
        """Copy one write to D1; a slow or failing D1 is switched off for the run."""
        path = urlsplit(url).path
        try:
            copy = self.mirror.request(method, url, **kwargs)
            failure = None if copy.ok else f"refused: {copy.text[:300]}"
        except WriteCeilingReached as exc:
            logger.warning("D1 copy switched off for this run: %s", exc)
            self.mirroring = False
            self._stop_reading_mirror()
            return
        except Exception as exc:  # noqa: BLE001 - the copy never fails the run
            failure = f"failed: {exc}"
        if failure is None:
            self.failures = 0
            return
        self.failures += 1
        logger.warning("D1 copy of %s %s %s", method, path, failure)
        self._stop_reading_mirror()
        if self.failures >= MIRROR_FAILURES_BEFORE_OFF:
            logger.warning("D1 copy switched off for this run after %d failures in a row", self.failures)
            self.mirroring = False


class TableRouter:
    """Sends each call to the session of its table's mode; any other table to the default."""

    def __init__(self, default: Any, by_table: Mapping[str, Any]):
        self.default = default
        self.by_table = dict(by_table)

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        table = table_of(url)
        return self.by_table.get(table, self.default).request(method, url, **kwargs)


def rest_executor(env: Mapping[str, str], timeout: int = 60) -> Executor:
    """Run one statement through D1's REST API, in the table's database."""
    account, token = env.get("D1_ACCOUNT_ID", ""), env.get("D1_API_TOKEN", "")
    default = env.get("D1_DATABASE_ID", "")
    if not (account and token and default):
        raise ValueError("TABLE_BACKEND=d1|dual needs D1_ACCOUNT_ID, D1_API_TOKEN and D1_DATABASE_ID")
    # "table:id,table:id" for a table kept in another database (history, evidence).
    # Each table's database from the layout (D1_CORE_ID, D1_EVIDENCE_ID, D1_HISTORY_ID);
    # D1_TABLE_DATABASES ("table:id,...") still wins where a step names it.
    per_table = {
        table: env[f"D1_{database.upper()}_ID"]
        for table, database in TABLES.items()
        if env.get(f"D1_{database.upper()}_ID")
    }
    per_table.update(
        item.split(":", 1) for item in str(env.get("D1_TABLE_DATABASES") or "").split(",") if ":" in item
    )
    http = requests.Session()
    http.headers.update({"Authorization": f"Bearer {token}"})

    def execute(table: str, sql: str, args: list[Any]) -> tuple[list[dict[str, Any]], int]:
        url = D1_API.format(account=account, database=per_table.get(table, default))
        reply = http.post(url, json={"sql": sql, "params": args}, timeout=timeout)
        payload = reply.json() if reply.content else {}
        if not reply.ok or not payload.get("success"):
            raise RuntimeError(f"D1 {reply.status_code}: {payload.get('errors') or reply.text[:300]}")
        result = (payload.get("result") or [{}])[0]
        return result.get("results") or [], int((result.get("meta") or {}).get("rows_written") or 0)

    return execute
