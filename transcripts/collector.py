"""NSE corporate-announcement discovery for earnings call transcripts."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

_INCLUDED_PHRASES = (
    "transcript",
    "conference call transcript",
    "concall transcript",
    "earnings call transcript",
    "analyst meet transcript",
    "investor call transcript",
)
_EXCLUDED_PHRASES = (
    "annual general meeting",
    "extraordinary general meeting",
    "agm transcript",
    "egm transcript",
    "postal ballot",
    "court proceeding",
)

logger = logging.getLogger(__name__)


def is_earnings_transcript(record: dict[str, Any]) -> bool:
    text = " ".join(
        str(record.get(key) or "").lower()
        for key in ("desc", "attchmntText")
    )
    return any(phrase in text for phrase in _INCLUDED_PHRASES) and not any(
        phrase in text for phrase in _EXCLUDED_PHRASES
    )


def discover_nse_transcripts(lookback_days: int) -> list[dict[str, Any]]:
    """The earnings-call transcripts NSE announced over a bounded window."""
    return discover_nse_announcements(lookback_days, is_earnings_transcript)


def discover_nse_announcements(
    lookback_days: int,
    matches: Callable[[dict[str, Any]], bool],
    *,
    loader: Callable[[date, date], list[dict[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    """The announcements of a bounded NSE window that ``matches`` accepts, newest first.

    From the archive's announcements feed as ``workers.nse_feeds`` keeps it:
    NSE's API refuses scripts since 3 Dec 2026.
    """
    end_date = date.today()
    start_date = end_date - timedelta(days=max(1, lookback_days))
    if loader is None:
        from storage.dashboard_repository import DashboardRepository
        from workers import nse_feeds

        loader = nse_feeds.index_loader(DashboardRepository.from_environment("NSE"), "announcements", today=end_date)
    matching = [record for record in loader(start_date, end_date) if matches(record)]
    return sorted(
        matching,
        key=lambda record: _parse_nse_datetime(record.get("an_dt") or record.get("sort_date")) or "",
        reverse=True,
    )


def filing_payload(record: dict[str, Any]) -> dict[str, Any] | None:
    seq_id = str(record.get("seq_id") or "").strip()
    symbol = str(record.get("symbol") or "").strip().upper()
    if not seq_id or not symbol:
        return None
    return {
        "exchange": "NSE",
        "seq_id": seq_id,
        "symbol": symbol,
        "company_name": record.get("sm_name"),
        "announcement_date": _parse_nse_datetime(record.get("an_dt") or record.get("sort_date")),
        "attachment_url": record.get("attchmntFile"),
        "description": " ".join(
            part for part in (str(record.get("desc") or "").strip(), str(record.get("attchmntText") or "").strip())
            if part
        ),
    }


def _parse_nse_datetime(value: Any) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).isoformat()
    except ValueError:
        pass
    for pattern in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%d-%b-%Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, pattern).isoformat()
        except ValueError:
            continue
    return None
