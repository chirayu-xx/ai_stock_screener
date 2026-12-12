"""Minimal PostgREST adapter for private transcript data in Supabase."""

from __future__ import annotations

import hashlib
import os
from datetime import UTC, date, datetime, timedelta
from typing import Any

import requests

from screener.markets import DEFAULT_MARKET
from screener.markets import resolve as resolve_market
from storage.d1_backend import table_session
from storage.object_backend import open_object_store

READ_ONLY_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
# Results seasons are a quarter apart; two transcripts closer than this are
# the same season's call and a follow-up meeting.
PREVIOUS_CALL_MIN_GAP_DAYS = 45
# Red-flag audit history is kept this long (~2,300 rows a trading day).
RED_FLAG_HISTORY_RETENTION_DAYS = 90


def _same_value(stored: Any, sent: Any) -> bool:
    """Equal as stored: a timestamp sent without a zone is UTC, as Postgres reads it."""
    if stored == sent:
        return True
    try:
        times = [datetime.fromisoformat(str(value)) for value in (stored, sent)]
    except ValueError:
        return False
    return times[0].replace(tzinfo=times[0].tzinfo or UTC) == times[1].replace(tzinfo=times[1].tzinfo or UTC)


def _days_between(earlier: Any, later: Any) -> int:
    """Whole days from ``earlier`` to ``later``; -1 when either is not a date."""
    try:
        return (date.fromisoformat(str(later)[:10]) - date.fromisoformat(str(earlier)[:10])).days
    except ValueError:
        return -1


class SupabaseReadOnlyError(RuntimeError):
    """Raised when a read-only repository is asked to modify stored data."""


class SupabaseRepository:
    def __init__(
        self,
        url: str,
        service_role_key: str,
        timeout_seconds: int = 30,
        read_only: bool = False,
        market: str = DEFAULT_MARKET,
    ):
        if not url or not service_role_key:
            raise ValueError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required")
        self.base_url = f"{url.rstrip('/')}/rest/v1"
        self.market = resolve_market(market).code
        self.timeout_seconds = timeout_seconds
        # A validation run needs the cached transcript sentiment to produce a
        # comparable ranking, but must not be able to alter shared state. This
        # enforces that at the transport instead of trusting every call site.
        self.read_only = bool(read_only)
        self.session = table_session()
        self.headers = {
            "apikey": service_role_key,
            "Authorization": f"Bearer {service_role_key}",
            "Content-Type": "application/json",
        }
        self.objects = open_object_store(url, service_role_key, timeout_seconds, read_only=self.read_only)

    @classmethod
    def from_environment(cls, market: str | None = None) -> SupabaseRepository:
        return cls(
            os.getenv("SUPABASE_URL", ""),
            os.getenv("SUPABASE_SERVICE_ROLE_KEY", ""),
            int(os.getenv("SUPABASE_TIMEOUT_SECONDS", "30")),
            read_only=str(os.getenv("SUPABASE_READ_ONLY", "")).strip().lower()
            in {"1", "true", "yes", "y"},
            market=market or os.getenv("MARKET", DEFAULT_MARKET),
        )

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        if self.read_only and str(method).upper() not in READ_ONLY_METHODS:
            raise SupabaseReadOnlyError(
                f"{method} {path} blocked: this Supabase client is read-only"
            )
        headers = {**self.headers, **kwargs.pop("headers", {})}
        response = self.session.request(
            method,
            f"{self.base_url}/{path.lstrip('/')}",
            headers=headers,
            timeout=self.timeout_seconds,
            **kwargs,
        )
        response.raise_for_status()
        if not response.content:
            return None
        return response.json()

    def upsert_filing(self, filing: dict[str, Any]) -> dict[str, Any]:
        # The workers send every filing they see on every run (172,740 updates for
        # 4,956 rows by 1 Dec 2026), almost all unchanged: a stored row equal in
        # what is sent is returned as it is, and only a new or changed one is written.
        stored = self._request(
            "GET",
            "transcript_filings",
            params={"exchange": f"eq.{filing['exchange']}", "seq_id": f"eq.{filing['seq_id']}", "limit": "1"},
        )
        if stored and all(_same_value(stored[0].get(key), value) for key, value in filing.items()):
            return stored[0]
        rows = self._request(
            "POST",
            "transcript_filings?on_conflict=exchange,seq_id",
            json=filing,
            headers={"Prefer": "resolution=merge-duplicates,return=representation"},
        )
        return rows[0]

    def update_filing(self, filing_id: str, **fields: Any) -> None:
        self._request(
            "PATCH",
            f"transcript_filings?id=eq.{filing_id}",
            json=fields,
            headers={"Prefer": "return=minimal"},
        )

    def transcript_filings(self, exchange: str, page: int = 1000) -> list[dict[str, Any]]:
        """Every stored filing of one exchange: its key, symbol and how far it got."""
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            batch = self._request(
                "GET",
                "transcript_filings",
                params={
                    "exchange": f"eq.{exchange}",
                    "select": "id,seq_id,symbol,status,attempt_count,attachment_url",
                    "order": "seq_id.asc",
                    "limit": str(page),
                    "offset": str(offset),
                },
            ) or []
            rows.extend(batch)
            if len(batch) < page:
                return rows
            offset += page

    def index_members(self, index_name: str) -> list[str]:
        """This market's members of one index, as the live-quotes worker last stored them."""
        rows = self._request(
            "GET",
            "index_members",
            params={"select": "symbol", "market": f"eq.{self.market}", "index_name": f"eq.{index_name}", "limit": "5000"},
        ) or []
        return sorted({str(row["symbol"]) for row in rows})

    def find_document_by_sha256(self, sha256: str) -> dict[str, Any] | None:
        rows = self._request("GET", f"transcript_documents?sha256=eq.{sha256}&limit=1")
        return rows[0] if rows else None

    def create_document(self, document: dict[str, Any]) -> dict[str, Any]:
        rows = self._request(
            "POST",
            "transcript_documents",
            json=document,
            headers={"Prefer": "return=representation"},
        )
        return rows[0]

    def find_transcript_by_document_id(self, document_id: str) -> dict[str, Any] | None:
        rows = self._request(
            "GET",
            "transcripts",
            params={"document_id": f"eq.{document_id}", "limit": "1"},
        )
        return rows[0] if rows else None

    def link_filing_document(self, filing_id: str, document_id: str) -> None:
        self._request(
            "POST",
            "transcript_filing_documents?on_conflict=filing_id",
            json={"filing_id": filing_id, "document_id": document_id},
            headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
        )

    def upsert_transcript(self, transcript: dict[str, Any]) -> dict[str, Any]:
        # Stamped rather than taken from the caller, for the same reason the
        # read above is filtered: the symbol on its own does not say which
        # market's company this call belongs to.
        rows = self._request(
            "POST",
            "transcripts?on_conflict=document_id",
            json={"market": self.market, **transcript},
            headers={"Prefer": "resolution=merge-duplicates,return=representation"},
        )
        return rows[0]

    # -- transcripts made from a call's recording ------------------------------
    #
    # workers/call_recordings.py stores a call the evening it is held, from the
    # recording. Its document's extraction_method starts "speech:". The filed
    # transcript, when it comes, replaces it.

    def has_transcript(self, symbol: str, quarter: str) -> bool:
        """Whether any transcript of this market's company is stored for the quarter."""
        rows = self._request(
            "GET",
            "transcripts",
            params={
                "select": "id",
                "market": f"eq.{self.market}",
                "symbol": f"eq.{symbol}",
                "quarter": f"eq.{quarter}",
                "limit": "1",
            },
        )
        return bool(rows)

    def delete_speech_transcripts(self, symbol: str, quarter: str) -> int:
        """Remove the quarter's transcripts made from a recording; returns how many."""
        rows = self._request(
            "GET",
            "transcripts",
            params={
                "select": "id,transcript_documents!inner(extraction_method)",
                "market": f"eq.{self.market}",
                "symbol": f"eq.{symbol}",
                "quarter": f"eq.{quarter}",
                "transcript_documents.extraction_method": "like.speech:*",
            },
        )
        for row in rows or []:
            self.delete_transcript(row["id"])
        return len(rows or [])

    def call_transcripts(self, symbol: str, call_date: str) -> list[dict[str, Any]]:
        """This market's filed (not recorded) transcripts of one company's call."""
        return self._request(
            "GET",
            "transcripts",
            params={
                "select": "id,token_count,transcript_documents!inner(extraction_method)",
                "market": f"eq.{self.market}",
                "symbol": f"eq.{symbol}",
                "call_date": f"eq.{call_date}",
                "transcript_documents.extraction_method": "not.like.speech:*",
            },
        ) or []

    # -- cover letters stored as transcripts -----------------------------------
    #
    # A filing that only says where the transcript can be found was, until
    # transcripts/linked.py, stored and scored as the call. These let the
    # worker find those rows and either give them the real text or remove them.

    def short_transcripts(self, max_tokens: int) -> list[dict[str, Any]]:
        """Transcripts of this market too short to be a call, with their filing."""
        transcripts: list[dict[str, Any]] = []
        offset = 0
        while True:
            rows = self._request(
                "GET",
                "transcripts",
                params={
                    "select": "id,market,document_id,symbol,call_date,token_count",
                    "market": f"eq.{self.market}",
                    "token_count": f"lt.{int(max_tokens)}",
                    "order": "call_date.desc.nullslast,id.asc",
                    "limit": "500",
                    "offset": str(offset),
                },
            )
            transcripts.extend(rows or [])
            if not rows or len(rows) < 500:
                break
            offset += 500
        filings: dict[str, dict[str, Any]] = {}
        document_ids = [row["document_id"] for row in transcripts]
        for start in range(0, len(document_ids), 100):
            rows = self._request(
                "GET",
                "transcript_filing_documents",
                params={
                    "select": (
                        "document_id,transcript_filings"
                        "(id,attachment_url,announcement_date,attempt_count)"
                    ),
                    "document_id": f"in.({','.join(document_ids[start:start + 100])})",
                },
            )
            for row in rows or []:
                filing = row.get("transcript_filings") or {}
                if isinstance(filing, list):
                    filing = filing[0] if filing else {}
                if filing:
                    filings[row["document_id"]] = filing
        return [{**row, "filing": filings.get(row["document_id"])} for row in transcripts]

    def replace_transcript_text(self, transcript: dict[str, Any], text: str) -> None:
        """Give a transcript new text and drop everything scored from the old.

        The tone score and the outlook were computed on the cover letter; both
        are removed so the next analysis pass reads the call.
        """
        self.delete_transcript_analyses(transcript["id"])
        self._request(
            "PATCH",
            f"transcripts?id=eq.{transcript['id']}",
            json={
                "cleaned_text": text,
                "token_count": (len(text) + 3) // 4,
                "text_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            },
            headers={"Prefer": "return=minimal"},
        )

    def delete_transcript_analyses(self, transcript_id: str) -> None:
        for table in ("transcript_sentiments", "transcript_outlooks"):
            self._request(
                "DELETE",
                f"{table}?transcript_id=eq.{transcript_id}",
                headers={"Prefer": "return=minimal"},
            )

    def delete_transcript(self, transcript_id: str) -> None:
        """Remove a transcript; its sentiments and outlooks go with it."""
        self._request(
            "DELETE",
            f"transcripts?id=eq.{transcript_id}",
            headers={"Prefer": "return=minimal"},
        )

    def get_sentiment(self, transcript_id: str, model_name: str, analysis_version: str) -> dict[str, Any] | None:
        rows = self._request(
            "GET",
            "transcript_sentiments",
            params={
                "transcript_id": f"eq.{transcript_id}",
                "model_name": f"eq.{model_name}",
                "analysis_version": f"eq.{analysis_version}",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    # -- archived transcript text --------------------------------------------
    #
    # Once a call has been scored, its text is needed again only if the
    # analysis is re-run under a new model or version. It is moved to Storage
    # (transcripts/{MARKET}/{id}.txt.gz) and the column left empty, which the
    # free database's 500 MB cannot otherwise afford: ~50 MB for 2,300 calls.

    def _transcript_path(self, transcript: dict[str, Any]) -> str:
        return f"transcripts/{transcript.get('market') or self.market}/{transcript['id']}.txt.gz"

    def archive_transcript_text(self, transcript: dict[str, Any]) -> bool:
        """Move one transcript's text to Storage; True when the column was emptied.

        Lossless by construction: the object is read back and its SHA-256
        compared with the row's ``text_hash`` before the column is cleared, so
        a failed or corrupted upload leaves the text where it was.
        """
        text = transcript.get("cleaned_text") or ""
        if not text:
            return False
        path = self._transcript_path(transcript)
        self.objects.put_gzip_text(path, text)
        stored = self.objects.get_gzip_text(path)
        if stored is None or hashlib.sha256(stored.encode("utf-8")).hexdigest() != transcript["text_hash"]:
            raise ValueError(f"archived text for transcript {transcript['id']} does not match its hash")
        self._request(
            "PATCH",
            f"transcripts?id=eq.{transcript['id']}",
            json={"cleaned_text": ""},
            headers={"Prefer": "return=minimal"},
        )
        return True

    def restore_transcript_text(self, transcript: dict[str, Any]) -> str | None:
        """The archived text of a transcript whose column is empty, or None."""
        return self.objects.get_gzip_text(self._transcript_path(transcript))

    def list_transcripts_for_analysis(
        self,
        model_name: str,
        analysis_version: str,
        limit: int = 60,
    ) -> list[dict[str, Any]]:
        payload = {
            "requested_model_name": model_name,
            "requested_analysis_version": analysis_version,
            "requested_limit": max(1, int(limit)),
        }
        try:
            transcripts = self._request(
                "POST",
                "rpc/pending_transcripts_for_analysis",
                json=payload,
            )
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code not in {400, 404}:
                raise
            # Transitional compatibility with the previous two-argument RPC.
            payload.pop("requested_limit")
            transcripts = self._request(
                "POST",
                "rpc/pending_transcripts_for_analysis",
                json=payload,
            )[: max(1, int(limit))]
        company_names = self.company_names_by_document_id(
            [transcript["document_id"] for transcript in transcripts if transcript.get("document_id")]
        )
        # The RPC does not return the market, and a call's archived text is
        # stored under its market's folder: without it a US call would go to NSE's.
        markets = self._markets_by_transcript_id([t["id"] for t in transcripts if t.get("id")])
        for transcript in transcripts:
            transcript["company_name"] = company_names.get(transcript.get("document_id"), "")
            transcript.setdefault("market", markets.get(transcript.get("id")))
        return transcripts

    def _markets_by_transcript_id(self, ids: list[str], batch_size: int = 100) -> dict[str, str]:
        found: dict[str, str] = {}
        for start in range(0, len(ids), batch_size):
            rows = self._request(
                "GET",
                "transcripts",
                params={"select": "id,market", "id": f"in.({','.join(ids[start:start + batch_size])})"},
            ) or []
            found.update({row["id"]: row["market"] for row in rows})
        return found

    def company_names_by_document_id(
        self, document_ids: list[str], batch_size: int = 100
    ) -> dict[str, str]:
        if not document_ids:
            return {}
        # A UUID is 36 characters; a few hundred in one filter overruns the
        # URL limit (414), so the ids go in batches.
        rows: list[dict[str, Any]] = []
        safe_batch_size = max(1, int(batch_size))
        for start in range(0, len(document_ids), safe_batch_size):
            batch = document_ids[start:start + safe_batch_size]
            rows.extend(
                self._request(
                    "GET",
                    "transcript_filing_documents",
                    params={
                        "select": "document_id,transcript_filings(company_name)",
                        "document_id": f"in.({','.join(batch)})",
                    },
                )
                or []
            )
        company_names: dict[str, str] = {}
        for row in rows:
            filing = row.get("transcript_filings") or {}
            if isinstance(filing, list):
                filing = filing[0] if filing else {}
            company_name = str(filing.get("company_name") or "").strip()
            if company_name:
                company_names[row["document_id"]] = company_name
        return company_names

    def save_sentiment(self, sentiment: dict[str, Any]) -> dict[str, Any]:
        rows = self._request(
            "POST",
            "transcript_sentiments?on_conflict=transcript_id,model_name,analysis_version",
            json=sentiment,
            headers={"Prefer": "resolution=merge-duplicates,return=representation"},
        )
        return rows[0]

    def save_outlook(self, outlook: dict[str, Any]) -> None:
        self._request(
            "POST",
            "transcript_outlooks?on_conflict=transcript_id,model_name,analysis_version",
            json=outlook,
            headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
        )

    def stored_outlooks(self, analysis_version: str) -> list[dict[str, Any]]:
        """Every outlook of this market and version, any model, with its extraction."""
        outlooks: list[dict[str, Any]] = []
        offset = 0
        while True:
            rows = self._request(
                "GET",
                "transcript_outlooks",
                params={
                    "select": "id,symbol,call_date,outlook_score,extraction",
                    "market": f"eq.{self.market}",
                    "analysis_version": f"eq.{analysis_version}",
                    "order": "id.asc",
                    "limit": "1000",
                    "offset": str(offset),
                },
            )
            outlooks.extend(rows or [])
            if not rows or len(rows) < 1000:
                return outlooks
            offset += 1000

    def update_outlook_score(self, outlook_id: Any, outlook_score: float, extraction: dict[str, Any]) -> None:
        """Replace one stored outlook's score and extraction, the reading itself unchanged."""
        self._request(
            "PATCH",
            "transcript_outlooks",
            params={"id": f"eq.{outlook_id}"},
            json={"outlook_score": outlook_score, "extraction": extraction},
            headers={"Prefer": "return=minimal"},
        )

    def outlook_transcript_ids(self, model_name: str | None, analysis_version: str) -> set[str]:
        """Transcripts that already have an outlook from this model (any model if None) and version."""
        ids: set[str] = set()
        offset = 0
        while True:
            rows = self._request(
                "GET",
                "transcript_outlooks",
                params={
                    "select": "transcript_id",
                    **({"model_name": f"eq.{model_name}"} if model_name else {}),
                    "analysis_version": f"eq.{analysis_version}",
                    "order": "transcript_id.asc",
                    "limit": "1000",
                    "offset": str(offset),
                },
            )
            ids.update(row["transcript_id"] for row in rows or [])
            if not rows or len(rows) < 1000:
                return ids
            offset += 1000

    def transcripts_for_outlook(self) -> list[dict[str, Any]]:
        """Every transcript of this market, newest call first, without its text."""
        transcripts: list[dict[str, Any]] = []
        offset = 0
        while True:
            rows = self._request(
                "GET",
                "transcripts",
                params={
                    "select": "id,market,symbol,call_date,document_id,token_count,cleaned_text",
                    "market": f"eq.{self.market}",
                    "order": "call_date.desc.nullslast,id.asc",
                    "limit": "500",
                    "offset": str(offset),
                },
            )
            transcripts.extend(rows or [])
            if not rows or len(rows) < 500:
                return transcripts
            offset += 500

    def latest_sentiments(
        self,
        symbols: list[str],
        batch_size: int = 200,
    ) -> list[dict[str, Any]]:
        normalized = list(dict.fromkeys(
            str(symbol).strip().upper()
            for symbol in symbols
            if str(symbol).strip()
        ))
        if not normalized:
            return []
        base_select = (
            "symbol,call_date,overall_score,optimism_score,guidance_score,"
            "risk_score,management_confidence,guidance_direction,optimism_qoq_delta,"
            "uncertainty_qoq_delta,previous_guidance_direction"
        )
        rows: list[dict[str, Any]] = []
        include_structured_output = True
        safe_batch_size = max(1, int(batch_size))
        for start in range(0, len(normalized), safe_batch_size):
            batch = normalized[start:start + safe_batch_size]
            params = {
                # Symbol alone is not a company across two markets: TCS is
                # Tata Consultancy on the NSE and The Container Store in the
                # US. Without this filter one market's call would score the
                # other market's stock.
                "market": f"eq.{self.market}",
                "symbol": f"in.({','.join(batch)})",
                "select": (
                    f"{base_select},structured_output"
                    if include_structured_output
                    else base_select
                ),
            }
            try:
                batch_rows = self._request(
                    "GET",
                    "latest_transcript_sentiment",
                    params=params,
                )
            except requests.HTTPError as exc:
                if (
                    not include_structured_output
                    or exc.response is None
                    or exc.response.status_code != 400
                ):
                    raise
                # Transitional compatibility: once an older view rejects the
                # structured column, avoid repeating the failed probe for every
                # remaining symbol batch.
                include_structured_output = False
                params["select"] = base_select
                batch_rows = self._request(
                    "GET",
                    "latest_transcript_sentiment",
                    params=params,
                )
            rows.extend(batch_rows or [])
        return rows

    def latest_outlooks(
        self,
        symbols: list[str],
        analysis_version: str,
        model_name: str | None = None,
        batch_size: int = 200,
    ) -> list[dict[str, Any]]:
        """The newest call's outlook for each symbol.

        Each row carries ``previous``: the same company's outlook from the
        quarter before, or None. A second document from the same results
        season -- an analyst meet days after the call -- is not a previous
        quarter, so it must be at least `PREVIOUS_CALL_MIN_GAP_DAYS` older.
        Scoped to this market for the same reason as `latest_sentiments`.
        """
        normalized = list(dict.fromkeys(
            str(symbol).strip().upper()
            for symbol in symbols
            if str(symbol).strip()
        ))
        calls: dict[str, list[dict[str, Any]]] = {}
        safe_batch_size = max(1, int(batch_size))
        for start in range(0, len(normalized), safe_batch_size):
            batch = normalized[start:start + safe_batch_size]
            offset = 0
            while True:
                params = {
                    "market": f"eq.{self.market}",
                    "symbol": f"in.({','.join(batch)})",
                    "analysis_version": f"eq.{analysis_version}",
                    "select": (
                        "symbol,call_date,outlook_score,verified_fields,"
                        "model_name,extraction"
                    ),
                    "order": "call_date.desc.nullslast,created_at.desc,id.asc",
                    "limit": "1000",
                    "offset": str(offset),
                }
                if model_name:
                    params["model_name"] = f"eq.{model_name}"
                rows = self._request("GET", "transcript_outlooks", params=params)
                for row in rows or []:
                    calls.setdefault(str(row["symbol"]).upper(), []).append(row)
                if not rows or len(rows) < 1000:
                    break
                offset += 1000
        latest = []
        for rows in calls.values():
            # Newest first, as ordered.
            newest = rows[0]
            newest["previous"] = next(
                (
                    row for row in rows[1:]
                    if _days_between(row.get("call_date"), newest.get("call_date"))
                    >= PREVIOUS_CALL_MIN_GAP_DAYS
                ),
                None,
            )
            latest.append(newest)
        return latest

    def upsert_red_flag_snapshots(self, snapshots: list[dict[str, Any]], batch_size: int = 250) -> int:
        fetched_at = datetime.now(UTC).isoformat()
        rows = [{**snapshot, "fetched_at": fetched_at} for snapshot in snapshots]
        saved = 0
        for start in range(0, len(rows), batch_size):
            batch = rows[start:start + batch_size]
            self._request(
                "POST",
                "red_flag_snapshots?on_conflict=source,symbol",
                json=batch,
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
            saved += len(batch)
        return saved

    def upsert_red_flag_snapshot_history(
        self,
        snapshots: list[dict[str, Any]],
        observed_on: str,
        batch_size: int = 250,
    ) -> int:
        """Save one idempotent point-in-time observation per policy and day."""

        fetched_at = datetime.now(UTC).isoformat()
        rows = []
        for snapshot in snapshots:
            details = snapshot.get("snapshot") if isinstance(snapshot.get("snapshot"), dict) else {}
            rows.append({
                **snapshot,
                "policy": details.get("policy") or "legacy",
                "observed_on": observed_on,
                "fetched_at": fetched_at,
            })
        saved = 0
        for start in range(0, len(rows), batch_size):
            batch = rows[start:start + batch_size]
            self._request(
                "POST",
                "red_flag_snapshot_history?on_conflict=source,symbol,policy,observed_on",
                json=batch,
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
            saved += len(batch)
        return saved

    def prune_red_flag_snapshot_history(self, today: date) -> None:
        """Delete observations older than the retention window, by the observed_on index."""
        cutoff = today - timedelta(days=RED_FLAG_HISTORY_RETENTION_DAYS)
        self._request(
            "DELETE",
            "red_flag_snapshot_history",
            params={"observed_on": f"lt.{cutoff.isoformat()}"},
            headers={"Prefer": "return=minimal"},
        )

    def latest_red_flag_snapshots(self, symbols: list[str], batch_size: int = 200) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        normalized = list(dict.fromkeys(str(symbol).strip().upper() for symbol in symbols if str(symbol).strip()))
        for start in range(0, len(normalized), batch_size):
            batch = normalized[start:start + batch_size]
            rows.extend(self._request(
                "GET",
                "red_flag_snapshots",
                params={
                    "source": "eq.VIGIL",
                    "symbol": f"in.({','.join(batch)})",
                    "select": "source,symbol,severity,flag_count,summary,source_status,source_as_of,snapshot",
                },
            ))
        return rows

    def quarterly_filing_facts(self, since: date, page: int = 1000) -> list[dict[str, Any]]:
        """This market's stored results filings for quarters ending on or after ``since``.

        Only what the growth and trailing-year arithmetic reads: written by
        ``workers.quarterly_filings``, see storage/quarterly_filings_schema.sql.
        """
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            batch = self._request(
                "GET",
                "quarterly_filings",
                params={
                    "market": f"eq.{self.market}",
                    "period_end": f"gte.{since.isoformat()}",
                    "select": (
                        "symbol,period_end,is_consolidated,seq_id,filed_at,taxonomy,"
                        "revenue:lines->revenue,pat:lines->pat,net_profit:lines->net_profit,"
                        "operating_profit:lines->operating_profit,pbt:lines->pbt,"
                        "interest:lines->interest,other_income:lines->other_income"
                    ),
                    "order": "symbol.asc,period_end.asc,is_consolidated.asc",
                    "limit": str(page),
                    "offset": str(offset),
                },
            ) or []
            rows.extend(batch)
            if len(batch) < page:
                return rows
            offset += page

    def announcement_events(self, since: datetime, page: int = 1000) -> list[dict[str, Any]]:
        """This market's stored announcements with a direction, announced on or after ``since``.

        Written by ``workers.announcements``; see storage/company_announcements_schema.sql.
        """
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            batch = self._request(
                "GET",
                "company_announcements",
                params={
                    "market": f"eq.{self.market}",
                    "announced_at": f"gte.{since.isoformat()}",
                    "direction": "neq.0",
                    "select": "symbol,announced_at,category,direction,weight,amount_cr",
                    "order": "announced_at.asc,symbol.asc,url.asc",
                    "limit": str(page),
                    "offset": str(offset),
                },
            ) or []
            rows.extend(batch)
            if len(batch) < page:
                return rows
            offset += page
