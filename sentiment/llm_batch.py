"""OpenRouter's batch API: many chat requests in one submission, answered within 24 hours.

A batch costs about a third of the sync price for GLM 5.3 Flash ($0.57 against
$1.89 per 1,000 commitment readings, 16 Dec 2026). The model is named by its
normal slug; its ``:batch`` variant cannot be sent to chat/completions. Each
request body is the sync body (`sentiment.outlook.request_body`) less the
model, named once for the batch, and the ``provider`` routing, which batch
refuses: it always routes by price.

Results are read from ``/batches/{id}/results``, which answers 409 while the
batch runs (503 just after submit), so asking for them is the poll. Rows come
in any order and are matched on ``custom_id``.
"""

from __future__ import annotations

from typing import Any

from sentiment.llm_provider import OPENROUTER, Provider
from sentiment.outlook import ExtractionError, parse_response

BATCHES_URL = "https://openrouter.ai/api/v1/batches"
ENDPOINT = "/v1/chat/completions"
PAGE_ROWS = 500
_STILL_RUNNING = (409, 429, 503)


class BatchPending(RuntimeError):
    """The batch has not finished; ask again later."""


class BatchFailed(RuntimeError):
    """The batch was refused, or ended without results: failed, expired or cancelled."""


def _headers(provider: Provider) -> dict[str, str]:
    if provider.name != OPENROUTER:
        raise ValueError("batches are OpenRouter's; Token Harbor has none")
    return {"Authorization": f"Bearer {provider.api_key}", "Content-Type": "application/json"}


def batch_line(custom_id, body: dict[str, Any]) -> dict[str, Any]:
    """One request of a batch: the sync body, less the model and the routing."""
    return {"custom_id": str(custom_id), "body": {k: v for k, v in body.items() if k not in ("model", "provider")}}


def submit(session, provider: Provider, lines: list[dict[str, Any]], *, only: str | None = None) -> str:
    """Submit ``lines`` (from `batch_line`); returns the batch id.

    ``only`` pins one batch provider (an OpenRouter slug, e.g. ``sail-research``):
    the cheapest is chosen otherwise, and a provider that refuses the batch is
    not passed over -- Together refused every GLM 5.3 Flash batch, 16 Dec 2026.
    """
    # Endpoint, model and provider before the requests: OpenRouter reads the
    # body as a stream and refuses one whose requests come first.
    payload: dict[str, Any] = {"endpoint": ENDPOINT, "model": provider.model}
    if only:
        payload["provider"] = {"only": [only], "allow_fallbacks": False}
    payload["requests"] = lines
    response = session.post(BATCHES_URL, headers=_headers(provider), json=payload, timeout=300)
    if response.status_code >= 400:
        raise BatchFailed(f"submit refused ({response.status_code}): {response.text[:300]}")
    return str(response.json()["id"])


def read_rows(session, provider: Provider, batch_id: str) -> list[dict[str, Any]]:
    """Every result row of a finished batch; `BatchPending` while it runs."""
    rows: list[dict[str, Any]] = []
    cursor = None
    while True:
        params = {"limit": str(PAGE_ROWS)} | ({"cursor": cursor} if cursor else {})
        response = session.get(
            f"{BATCHES_URL}/{batch_id}/results", headers=_headers(provider), params=params, timeout=300
        )
        if response.status_code in _STILL_RUNNING:
            raise BatchPending(f"batch {batch_id} still running ({response.status_code})")
        response.raise_for_status()
        page = response.json()
        rows.extend(page.get("data") or [])
        cursor = page.get("next_cursor")
        if not (page.get("has_more") and cursor):
            break
    if not rows:
        # An empty first page is also how a failed, expired or cancelled batch answers.
        batch = session.get(f"{BATCHES_URL}/{batch_id}", headers=_headers(provider), timeout=120).json()
        if batch.get("status") != "completed":
            message = (batch.get("error") or {}).get("message") or batch.get("status")
            raise BatchFailed(f"batch {batch_id} ended {batch.get('status')}: {message}")
    return rows


def parsed_rows(rows: list[dict[str, Any]]) -> dict[str, tuple[dict[str, Any], dict[str, Any]] | ExtractionError]:
    """``custom_id`` -> ``(reply, usage)`` as `parse_response` gives it, or the error that row ended in."""
    out: dict[str, tuple[dict[str, Any], dict[str, Any]] | ExtractionError] = {}
    for row in rows:
        key = str(row.get("custom_id"))
        response = row.get("response") or {}
        if row.get("error") or int(response.get("status_code") or 200) >= 400:
            out[key] = ExtractionError(f"row failed: {str(row.get('error') or response.get('body'))[:300]}")
            continue
        try:
            out[key] = parse_response(response.get("body") or {})
        except ExtractionError as exc:
            out[key] = exc
    return out
