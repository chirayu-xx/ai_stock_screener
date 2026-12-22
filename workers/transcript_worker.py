"""Scheduled, idempotent NSE transcript collection and sentiment worker."""

from __future__ import annotations

import hashlib
import logging
import os
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from sentiment.analyzer import ANALYSIS_VERSION, analyze_transcripts
from storage.supabase_repository import SupabaseRepository
from transcripts.cleaner import clean_transcript_text
from transcripts.collector import discover_nse_transcripts, filing_payload
from transcripts.extractor import extract_pdf_text
from transcripts.linked import (
    COVER_LETTER_MAX_CHARACTERS,
    fetch_linked_transcript,
    is_cover_letter,
)
from transcripts.periods import reporting_period_end_for_call

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

COVER_LETTER_ERROR = "cover letter; the transcript it links to was not found"
# A company that has not put its transcript up after this many runs is not
# going to; the filing stops being fetched three times a day.
COVER_LETTER_MAX_ATTEMPTS = 15
# A filing in one of these states is done: nothing about it is fetched or written again.
FINISHED_STATUSES = frozenset({"document_ready", "rejected"})


@dataclass(frozen=True)
class TranscriptSettings:
    lookback_days: int = 120
    max_pages: int = 120
    min_text_characters: int = 1000
    enable_ocr: bool = True
    model_name: str = "textblob-finance-lexicon"
    max_documents_per_run: int = 60
    max_analyses_per_run: int = 60
    analysis_batch_size: int = 10
    max_cover_letter_repairs_per_run: int = 250

    @classmethod
    def from_environment(cls) -> TranscriptSettings:
        finbert_enabled = os.getenv("TRANSCRIPT_ENABLE_FINBERT", "1").lower() in {
            "1", "true", "yes"
        }
        return cls(
            lookback_days=int(os.getenv("TRANSCRIPT_LOOKBACK_DAYS", "120")),
            max_pages=int(os.getenv("TRANSCRIPT_MAX_PAGES", "120")),
            min_text_characters=int(os.getenv("TRANSCRIPT_MIN_TEXT_CHARACTERS", "1000")),
            enable_ocr=os.getenv("TRANSCRIPT_OCR_ENABLED", "true").lower() in {"1", "true", "yes"},
            model_name=os.getenv("TRANSCRIPT_MODEL_NAME", "").strip()
            or ("finbert-finance-hybrid" if finbert_enabled else "textblob-finance-lexicon"),
            max_documents_per_run=max(1, int(os.getenv("TRANSCRIPT_MAX_DOCUMENTS_PER_RUN", "60"))),
            max_analyses_per_run=max(1, int(os.getenv("TRANSCRIPT_MAX_ANALYSES_PER_RUN", "60"))),
            analysis_batch_size=max(1, int(os.getenv("TRANSCRIPT_ANALYSIS_BATCH_SIZE", "10"))),
            max_cover_letter_repairs_per_run=max(
                0, int(os.getenv("TRANSCRIPT_MAX_COVER_LETTER_REPAIRS_PER_RUN", "250"))
            ),
        )


class TranscriptWorker:
    def __init__(self, repository: SupabaseRepository, settings: TranscriptSettings):
        self.repository = repository
        self.settings = settings
        self._cover_letters = {"resolved": 0, "unresolved": 0}

    def run(self) -> dict[str, int]:
        summary = {
            "discovered": 0, "documents_ready": 0, "analyzed": 0, "deferred": 0, "failed": 0,
            "cover_letters_resolved": 0, "cover_letters_unresolved": 0,
            "cover_letters_repaired": 0, "cover_letters_removed": 0, "already_stored": 0,
        }
        self._cover_letters = {"resolved": 0, "unresolved": 0}
        logger.info("Discovering NSE earnings transcripts from the last %s day(s)", self.settings.lookback_days)
        records = discover_nse_transcripts(self.settings.lookback_days)
        summary["discovered"] = len(records)
        logger.info("NSE discovery completed: %s matching transcript(s)", summary["discovered"])
        finished = self._finished_seq_ids()
        with TemporaryDirectory(prefix="nse_transcripts_") as temporary_directory:
            download_directory = Path(temporary_directory)
            for record in records:
                if summary["documents_ready"] >= self.settings.max_documents_per_run:
                    logger.info(
                        "Transcript collection batch limit reached: %s document(s)",
                        self.settings.max_documents_per_run,
                    )
                    break
                if str(record.get("seq_id") or "").strip() in finished:
                    summary["already_stored"] += 1
                    continue
                try:
                    if self._process_filing(record, download_directory):
                        summary["documents_ready"] += 1
                except Exception as exc:
                    summary["failed"] += 1
                    logger.exception("Transcript collection failed: %s", exc)
            summary["cover_letters_resolved"] = self._cover_letters["resolved"]
            summary["cover_letters_unresolved"] = self._cover_letters["unresolved"]
            try:
                summary.update(self._repair_stored_cover_letters(download_directory))
            except Exception as exc:  # noqa: BLE001 - a repair pass must not stop the scoring of real calls
                logger.exception("Cover-letter repair failed: %s", exc)
        analysis_summary = self._analyze_pending_transcripts()
        summary["analyzed"] = analysis_summary["analyzed"]
        summary["deferred"] = analysis_summary["deferred"]
        return summary

    def _finished_seq_ids(self) -> set[str]:
        """NSE filings already stored or given up on, read in one paged request.

        Without it every run wrote each of the window's ~2,000 filings back one
        request at a time (an upsert) only to learn it was done. A failed read
        falls back to that: the upsert still skips a finished filing.
        """
        try:
            rows = self.repository.transcript_filings("NSE")
        except Exception as exc:  # noqa: BLE001 - the per-filing check still holds
            logger.warning("Stored filings unreadable (%s); checking each filing instead", exc)
            return set()
        # A filing found in the archive feed is keyed by its attachment's address
        # (it carries no seq_id); one stored from the API is known by that address too.
        return {
            str(key) for row in rows if row.get("status") in FINISHED_STATUSES
            for key in (row.get("seq_id"), row.get("attachment_url")) if key
        }

    def _process_filing(self, record: dict, download_directory: Path) -> bool:
        filing = filing_payload(record)
        if filing is None:
            logger.warning("Skipping NSE record without seq_id or symbol")
            return False
        logger.info(
            "Processing NSE filing: symbol=%s company=%s seq_id=%s",
            filing["symbol"],
            filing.get("company_name") or "Unknown",
            filing["seq_id"],
        )
        stored_filing = self.repository.upsert_filing(filing)
        if stored_filing["status"] in FINISHED_STATUSES:
            return False
        if (
            stored_filing.get("last_error") == COVER_LETTER_ERROR
            and int(stored_filing.get("attempt_count") or 0) >= COVER_LETTER_MAX_ATTEMPTS
        ):
            return False
        try:
            attachment_url = filing.get("attachment_url") or ""
            if ".pdf" not in attachment_url.lower():
                self.repository.update_filing(stored_filing["id"], status="rejected", last_error="attachment is not a PDF")
                return False

            pdf_path = self._download_pdf(attachment_url, download_directory)
            sha256 = _sha256(pdf_path)
            document = self.repository.find_document_by_sha256(sha256)
            transcript = self.repository.find_transcript_by_document_id(document["id"]) if document else None
            if transcript is None:
                extracted = extract_pdf_text(
                    pdf_path,
                    self.settings.min_text_characters,
                    self.settings.enable_ocr,
                    self.settings.max_pages,
                )
                cleaned_text = clean_transcript_text(extracted.text)
                extraction_method = extracted.method
                if is_cover_letter(cleaned_text):
                    # The filing says where the transcript is, not what was
                    # said. Scored as it stands it reads as a neutral call.
                    linked = self._linked_transcript(
                        pdf_path, download_directory, filing.get("announcement_date")
                    )
                    if linked is None:
                        self._cover_letters["unresolved"] += 1
                        self.repository.update_filing(
                            stored_filing["id"],
                            status="failed",
                            attempt_count=int(stored_filing.get("attempt_count") or 0) + 1,
                            last_error=COVER_LETTER_ERROR,
                        )
                        logger.info("Cover letter without a reachable transcript: %s", filing["symbol"])
                        return False
                    self._cover_letters["resolved"] += 1
                    cleaned_text, extraction_method = linked.text, linked.method
                if document is None:
                    document = self.repository.create_document({
                        "sha256": sha256,
                        "size_bytes": pdf_path.stat().st_size,
                        "extraction_method": extraction_method,
                    })
                call_date = _announcement_date(filing.get("announcement_date"))
                token_count = (len(cleaned_text) + 3) // 4
                if self._one_transcript_per_call(filing["symbol"], call_date, token_count):
                    self.repository.upsert_transcript({
                        "document_id": document["id"],
                        "symbol": filing["symbol"],
                        "quarter": _results_period(filing.get("announcement_date")),
                        "call_date": call_date,
                        "cleaned_text": cleaned_text,
                        "token_count": token_count,
                        "text_hash": hashlib.sha256(cleaned_text.encode("utf-8")).hexdigest(),
                    })
            self.repository.link_filing_document(stored_filing["id"], document["id"])
            self.repository.update_filing(stored_filing["id"], status="document_ready", last_error=None)
            self._supersede_recording(filing["symbol"], _announcement_date(filing.get("announcement_date")))
            return True
        except Exception as exc:
            self.repository.update_filing(
                stored_filing["id"],
                status="failed",
                attempt_count=int(stored_filing.get("attempt_count") or 0) + 1,
                last_error=str(exc)[:1000],
            )
            raise

    def _one_transcript_per_call(self, symbol: str, call_date: str | None, token_count: int) -> bool:
        """Whether to store this document as the call's transcript.

        A company sometimes files one call twice -- a re-filed copy, a scan
        beside the text. Both stored, the second would be the first's
        "previous quarter" in `latest_transcript_sentiment` and the call would
        be scored twice. The longer text is kept, as the more complete; a
        stored copy no longer than this one is removed with its scores.
        Recording transcripts are `_supersede_recording`'s. A store that
        cannot be read stores the document, as before this rule.
        """
        if not call_date:
            return True
        try:
            stored = self.repository.call_transcripts(symbol, call_date)
            if any(int(row.get("token_count") or 0) > token_count for row in stored):
                logger.info("A longer transcript of %s's %s call is stored; keeping it", symbol, call_date)
                return False
            if stored and not self.repository.read_only:
                for row in stored:
                    self.repository.delete_transcript(row["id"])
                logger.info("Transcript of %s's %s call replaces %d stored copy(ies)", symbol, call_date, len(stored))
        except Exception as exc:  # noqa: BLE001 - must not fail the filing
            logger.warning("Could not check %s's %s call for a stored copy: %s", symbol, call_date, exc)
        return True

    def _supersede_recording(self, symbol: str, filed_on: str | None) -> None:
        """Remove the same call's transcript made from its recording, if any.

        `workers/call_recordings.py` stores one the evening of the call. Left
        beside the filed transcript it would be that call's "previous quarter"
        in `latest_transcript_sentiment`, and every quarter-on-quarter change
        would read as none. Never raises: the filed transcript is stored either
        way, and the next filing for the company tries again.
        """
        if not filed_on:
            return
        try:
            if self.repository.read_only:
                return
            removed = self.repository.delete_speech_transcripts(symbol, date.fromisoformat(filed_on))
        except Exception as exc:  # noqa: BLE001 - must not fail a transcript already stored
            logger.warning("Could not remove the recording transcript of %s: %s", symbol, exc)
            return
        if removed:
            logger.info("Filed transcript replaces the recording transcript of %s", symbol)

    def _linked_transcript(self, pdf_path: Path, download_directory: Path, filed_at: str | None):
        """The call a cover letter points at, or None. Never raises."""
        try:
            filed_on = date.fromisoformat(str(filed_at)[:10]) if filed_at else None
        except ValueError:
            filed_on = None
        try:
            found = fetch_linked_transcript(
                pdf_path,
                download_directory,
                filed_on,
                min_characters=self.settings.min_text_characters,
                enable_ocr=self.settings.enable_ocr,
                max_pages=self.settings.max_pages,
            )
        except Exception as exc:  # noqa: BLE001 - a company's website must not fail the run
            logger.warning("Following a cover letter failed: %s", exc)
            return None
        if found is None:
            return None
        extraction, url = found
        logger.info("Cover letter resolved to %s (%s characters)", url, len(extraction.text))
        return extraction

    def _repair_stored_cover_letters(self, download_directory: Path) -> dict[str, int]:
        """Replace cover letters already stored as transcripts, or remove them.

        Found: the row gets the call's text and loses the scores computed on
        the letter, so the analysis below reads it afresh. Not found: the row
        is removed -- a company with no transcript is unscored, which is what
        it should have been -- and its filing is marked so that collection
        tries the link again on later runs.
        """
        summary = {"cover_letters_repaired": 0, "cover_letters_removed": 0}
        if self.repository.read_only or not self.settings.max_cover_letter_repairs_per_run:
            return summary
        stored = self.repository.short_transcripts(COVER_LETTER_MAX_CHARACTERS // 4)
        for transcript in stored[: self.settings.max_cover_letter_repairs_per_run]:
            filing = transcript.get("filing") or {}
            linked = None
            try:
                if ".pdf" in str(filing.get("attachment_url") or "").lower():
                    pdf_path = self._download_pdf(filing["attachment_url"], download_directory)
                    linked = self._linked_transcript(
                        pdf_path, download_directory,
                        filing.get("announcement_date") or transcript.get("call_date"),
                    )
            except Exception as exc:  # noqa: BLE001 - leave this row for the next run
                logger.warning("Cover letter for %s could not be re-read: %s", transcript.get("symbol"), exc)
                continue
            if linked is not None:
                self.repository.replace_transcript_text(transcript, linked.text)
                summary["cover_letters_repaired"] += 1
                continue
            self.repository.delete_transcript(transcript["id"])
            if filing.get("id"):
                self.repository.update_filing(
                    filing["id"],
                    status="failed",
                    attempt_count=int(filing.get("attempt_count") or 0) + 1,
                    last_error=COVER_LETTER_ERROR,
                )
            summary["cover_letters_removed"] += 1
        logger.info("Stored cover letters: %s", summary)
        return summary

    def _download_pdf(self, attachment_url: str, download_directory: Path) -> Path:
        from screener.nse_archive import download

        downloaded_path = download(attachment_url, download_directory)
        if not downloaded_path.is_file() or downloaded_path.stat().st_size == 0:
            raise ValueError("NSE download returned no file")
        if downloaded_path.read_bytes()[:5] != b"%PDF-":
            raise ValueError("NSE attachment is not a valid PDF")
        return downloaded_path

    def _with_text(self, pending: list[dict]) -> list[dict]:
        """Restore archived text; drop, and count, any transcript that has none.

        A scored call's text is moved to Storage, leaving the column empty. It
        is offered again only when the analysis is re-run under a new model or
        version, and must then be scored on its real text -- never on "".
        """
        ready, self._missing_text = [], 0
        for transcript in pending:
            if not transcript.get("cleaned_text"):
                restored = self.repository.restore_transcript_text(transcript)
                if not restored:
                    self._missing_text += 1
                    logger.warning(
                        "Transcript %s has no text in the table or the archive; skipped",
                        transcript.get("id"),
                    )
                    continue
                transcript = {**transcript, "cleaned_text": restored}
            ready.append(transcript)
        return ready

    def _archive_text(self, transcript: dict) -> None:
        """Move a scored call's text to Storage; a failure leaves it in place."""
        if self.repository.read_only:
            return
        try:
            self.repository.archive_transcript_text(transcript)
        except Exception as exc:  # noqa: BLE001 - archiving must never lose a saved sentiment
            logger.warning("Could not archive text for transcript %s: %s", transcript.get("id"), exc)

    def analyze_pending(self) -> dict[str, int]:
        """Score every stored transcript that has no tone score yet."""
        return self._analyze_pending_transcripts()

    def _analyze_pending_transcripts(self) -> dict[str, int]:
        summary = {"analyzed": 0, "deferred": 0}
        pending = self.repository.list_transcripts_for_analysis(
            self.settings.model_name,
            ANALYSIS_VERSION,
            self.settings.max_analyses_per_run,
        )
        pending = self._with_text(pending[:self.settings.max_analyses_per_run])
        summary["deferred"] += self._missing_text
        for start in range(0, len(pending), self.settings.analysis_batch_size):
            batch = pending[start:start + self.settings.analysis_batch_size]
            started_at = time.perf_counter()
            logger.info(
                "Analyzing transcript batch: size=%s model=%s progress=%s/%s",
                len(batch),
                self.settings.model_name,
                start,
                len(pending),
            )
            try:
                results = analyze_transcripts([transcript["cleaned_text"] for transcript in batch])
            except Exception as exc:
                summary["deferred"] += len(batch)
                logger.warning(
                    "Transcript analysis batch failed: size=%s error=%s",
                    len(batch),
                    exc,
                )
                continue
            for transcript, result in zip(batch, results):
                saved_sentiment = self.repository.save_sentiment({
                    "transcript_id": transcript["id"],
                    "overall_score": result["overall_score"],
                    "optimism_score": result["optimism"],
                    "guidance_score": result["guidance_strength"],
                    "risk_score": result["risk_intensity"],
                    "confidence_score": result["confidence_score"],
                    "analyst_pressure": result["analyst_pressure"],
                    "management_confidence": result["management_confidence"],
                    "answer_quality": result["answer_quality"],
                    "guidance_direction": result["guidance_direction"],
                    "structured_output": result,
                    "model_name": self.settings.model_name,
                    "analysis_version": ANALYSIS_VERSION,
                    "estimated_cost_usd": 0,
                })
                summary["analyzed"] += 1
                self._archive_text(transcript)
                logger.info(
                    "Saved transcript sentiment: transcript_id=%s sentiment_id=%s symbol=%s overall_score=%s guidance=%s",
                    transcript["id"],
                    (saved_sentiment or {}).get("id", "unknown"),
                    transcript["symbol"],
                    result["overall_score"],
                    result["guidance_direction"],
                )
            elapsed = max(time.perf_counter() - started_at, 0.001)
            logger.info(
                "Transcript batch completed: analyzed=%s elapsed=%.1fs throughput=%.2f transcripts/s",
                len(batch),
                elapsed,
                len(batch) / elapsed,
            )
        return summary


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _announcement_date(value: str | None) -> str | None:
    return value[:10] if value else None


def _results_period(value: str | None) -> str | None:
    if not value:
        return None
    try:
        announcement = date.fromisoformat(value[:10])
    except ValueError:
        return None
    return reporting_period_end_for_call(announcement).isoformat()


def main() -> None:
    settings = TranscriptSettings.from_environment()
    summary = TranscriptWorker(SupabaseRepository.from_environment(), settings).run()
    logger.info("Transcript worker summary: %s", summary)
    if summary["deferred"] and not summary["analyzed"]:
        raise RuntimeError("Every pending transcript analysis failed or was deferred")


if __name__ == "__main__":
    main()
