"""Trial the commitments ledger and call highlights on a few companies, locally.

Reads each company's stored filed transcripts, oldest first, through
`sentiment.commitments`: one extraction per call (kept under ``--out`` and
reused on the next run, so changing the matching costs no re-reading), then a
match of each later call's commitments against the ledger so far. Writes, per
company, ``{SYMBOL}.json`` (the ledger and the highlights) and one
``report.md`` to check by hand. Nothing is written to any table.

Token Harbor (free) is the default. ``--batch`` reads through OpenRouter's
batch API instead (GLM 5.3 Flash, the production model, at the batch price; the
owner's choice, 16 Dec 2026): one batch a round, each holding every company's
next unread call, so a run of four calls a company is four batches, each
minutes to hours. The batch id is kept under ``--out``, so a stopped run waits
on the same batch rather than paying for it again.

Usage::

    python -m tools.commitments_trial                       # the twenty trial companies
    python -m tools.commitments_trial --symbols DIXON KMEW  # others
    python -m tools.commitments_trial --report-only         # redraw report.md from the kept JSON
    python -m tools.commitments_trial --batch --out reports_advanced/commitments_glm  # paid, batch price

Needs ``SUPABASE_URL``, ``SUPABASE_SERVICE_ROLE_KEY`` and ``TOKENHARBOR_API_KEY``
(``OPENROUTER_API_KEY`` with ``--batch``) from the environment or ``.env``.
"""

from __future__ import annotations

import argparse
import collections
import gzip
import json
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sentiment.commitments import (  # noqa: E402
    CLOSED,
    apply_call,
    extract_body,
    ledger_matches,
    request_extract,
    request_match,
    verify_extraction,
)
from sentiment.llm_batch import BatchFailed, BatchPending, batch_line, parsed_rows, read_rows, submit  # noqa: E402
from sentiment.llm_provider import OPENROUTER, TOKENHARBOR, ProviderError, resolve_provider  # noqa: E402
from sentiment.outlook import QuotaSpentError  # noqa: E402
from tools.publish_price_series import load_env_file  # noqa: E402

logger = logging.getLogger("commitments_trial")

# Twenty companies across industries, each with 3+ stored filed calls: the
# first five were the 16 Dec 2026 pilot (two are the plan's own examples,
# docs/investorstack-plan); the rest add a telco, hospital, bank, IT, pharma,
# consumer, energy, defence, steel, internet and real-estate names.
TRIAL_SYMBOLS = (
    "MINDACORP", "KMEW", "DIXON", "ULTRACEMCO", "AMBER",
    "BHARTIARTL", "MAXHEALTH", "HDFCBANK", "PERSISTENT", "SUNPHARMA",
    "TITAN", "WAAREEENER", "SUZLON", "POLYCAB", "BEL",
    "TATASTEEL", "SONACOMS", "ETERNAL", "GODREJPROP", "PIIND",
)
DEFAULT_OUT = Path("reports_advanced/commitments_trial")
STATUS_ORDER = ("done", "on_track", "ahead", "mentioned", "new", "delayed", "silent", "dropped")


def _kept_text(text_dir, transcript_id):
    """The archived text from a local copy, ``{text_dir}/{id}.txt.gz``, when there is one.

    shortcut: a local .env has no R2 keys, so the archive (R2 only since 16 Nov
    2026) is copied here with ``npx wrangler r2 object get market-data/transcripts/NSE/{id}.txt.gz
    --remote --file ...``; a run with R2 keys reads it through the repository.
    """
    path = text_dir / f"{transcript_id}.txt.gz"
    return gzip.decompress(path.read_bytes()).decode("utf-8") if path.exists() else None


def filed_calls(repository, symbol, limit, text_dir):
    """The company's newest ``limit`` filed (not recorded) transcripts, oldest first, with text."""
    rows = repository._request(
        "GET",
        "transcripts",
        params={
            "select": "id,market,symbol,call_date,cleaned_text,transcript_documents!inner(extraction_method)",
            "market": f"eq.{repository.market}",
            "symbol": f"eq.{symbol}",
            "transcript_documents.extraction_method": "not.like.speech:*",
            "order": "call_date.desc",
            "limit": str(limit),
        },
    ) or []
    calls = []
    for row in reversed(rows):
        text = (
            row.get("cleaned_text") or _kept_text(text_dir, row["id"]) or repository.restore_transcript_text(row)
        )
        if text:
            calls.append({"id": row["id"], "call_date": str(row["call_date"])[:10], "text": text})
        else:
            logger.warning("%s %s has no text; skipped (missing: %s)", symbol, row.get("call_date"), row["id"])
    return calls


def extract_cached(session, provider, out, symbol, call, ledger=None):
    """This call's verified extraction, read from ``out`` when an earlier run kept it.

    shortcut: a reading given the ledger is kept by call alone, so a run whose
    earlier calls read differently reuses it; delete ``out/extract`` to redo.
    """
    path = _kept_path(out, call)
    if path.exists():
        return json.loads(path.read_text())
    extraction, usage = request_extract(session, provider, symbol, symbol, call["call_date"], call["text"], ledger)
    return _keep(out, call, extraction, usage)


def _kept_path(out, call):
    return out / "extract" / f"{call['id']}.json"


def _keep(out, call, extraction, usage):
    """Verify a reading against its transcript and keep it under ``out``."""
    path = _kept_path(out, call)
    verified, dropped = verify_extraction(extraction, call["text"])
    kept = {
        **verified,
        "quotes_not_found": dropped,
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(kept, indent=1, ensure_ascii=False))
    return kept


def build_ledger(session, provider, symbol, calls, extractions):
    """The ledger after every call, oldest first, with the match tokens spent."""
    ledger, tokens, matched = [], 0, 0
    for call, extraction in zip(calls, extractions):
        commitments = extraction["commitments"]
        if ledger and commitments:
            matches, usage = request_match(session, provider, ledger, commitments)
            tokens += int(usage.get("prompt_tokens") or 0) + int(usage.get("completion_tokens") or 0)
            matched += sum(1 for value in matches.values() if value)
        else:
            matches = {}
        ledger = apply_call(ledger, call, commitments, matches, symbol)
    return ledger, tokens, matched


def build_ledger_inline(session, provider, out, symbol, calls):
    """The ledger after every call, each read with the open ledger so far; the readings too."""
    ledger, readings, matched = [], [], 0
    for call in calls:
        open_entries = [entry for entry in ledger if entry["status"] not in CLOSED]
        reading = extract_cached(session, provider, out, symbol, call, open_entries)
        matches = ledger_matches(reading["commitments"], open_entries)
        matched += sum(1 for value in matches.values() if value)
        ledger = apply_call(ledger, call, reading["commitments"], matches, symbol)
        readings.append(reading)
    return ledger, readings, matched


def read_in_batches(session, provider, out, calls, *, only=None, poll_seconds=60, sleep=time.sleep):
    """Keep a reading of every call, a round at a time: round N is each company's Nth call, in one batch.

    A call is read with its company's ledger from the readings already kept,
    so each round waits for the one before. Calls already kept are not sent.
    """
    for number in range(max(map(len, calls.values()), default=0)):
        unread = [
            (symbol, history[: number + 1]) for symbol, history in calls.items()
            if number < len(history) and not _kept_path(out, history[number]).exists()
        ]
        if unread:
            _read_round(session, provider, out, number, unread, only, poll_seconds, sleep)


def _read_round(session, provider, out, number, unread, only, poll_seconds, sleep):
    pending = out / "batch" / f"round-{number + 1}.json"
    if pending.exists():
        batch_id = json.loads(pending.read_text())["id"]
        logger.info("Round %d: waiting on batch %s, submitted earlier", number + 1, batch_id)
    else:
        lines = []
        for symbol, history in unread:
            # Every earlier call is kept by now, so this builds the ledger without a request.
            ledger, _, _ = build_ledger_inline(session, provider, out, symbol, history[:-1])
            open_entries = [entry for entry in ledger if entry["status"] not in CLOSED]
            call = history[-1]
            body = extract_body(provider, symbol, symbol, call["call_date"], call["text"], open_entries)
            lines.append(batch_line(call["id"], body))
        batch_id = submit(session, provider, lines, only=only)
        pending.parent.mkdir(parents=True, exist_ok=True)
        pending.write_text(json.dumps({"id": batch_id, "calls": [line["custom_id"] for line in lines]}))
        logger.info("Round %d: batch %s submitted, %d calls", number + 1, batch_id, len(lines))
    while True:
        try:
            rows = read_rows(session, provider, batch_id)
            break
        except BatchPending:
            sleep(poll_seconds)
    results = parsed_rows(rows)
    failed = []
    for _, history in unread:
        call = history[-1]
        result = results.get(str(call["id"]))
        if isinstance(result, tuple):
            _keep(out, call, *result)
        else:
            failed.append(f"{call['id']}: {result or 'no row in the results'}")
    # Gone once read: a rerun sends only the calls that failed, in a new batch.
    pending.unlink()
    if failed:
        raise BatchFailed(f"round {number + 1}: {len(failed)} calls not read; rerun to resend them: {failed[:3]}")


def _figure(entry):
    low, high = entry.get("value_low"), entry.get("value_high")
    if low is None:
        return ""
    figure = f"{low:g}" if high in (None, low) else f"{low:g}–{high:g}"
    return f"{figure} {entry.get('unit') or ''}".strip()


def company_report(result):
    """Markdown for one company: counts, the ledger with each call's check, the latest call's highlights."""
    ledger = result["ledger"]
    counts = collections.Counter(entry["status"] for entry in ledger)
    lines = [
        f"## {result['symbol']}",
        "",
        f"Calls: {', '.join(result['call_dates'])} · {len(ledger)} commitments · "
        + " · ".join(f"{counts[s]} {s.replace('_', ' ')}" for s in STATUS_ORDER if counts[s])
        + f" · {result['matched']} matched to an earlier call · {result['quotes_not_found']} quotes not found, dropped",
        "",
        "| # | Commitment | Type | Figure | Due (first → now) | Status by call |",
        "|---|---|---|---|---|---|",
    ]
    for entry in ledger:
        due = entry.get("due") or "no date"
        if entry.get("first_due") and entry.get("first_due") != entry.get("due"):
            due = f"{entry['first_due']} → {due}"
        trail = " → ".join(f"{check['call_date'][5:]} {check['status']}" for check in entry["checks"])
        if entry["status"] == "silent":
            trail += " → silent"
        lines.append(
            f"| {entry['id'].rsplit('-', 1)[-1]} | {entry.get('title')} | {entry.get('type')} | "
            f"{_figure(entry)} | {due} | {trail} |"
        )
    lines += ["", "<details><summary>Quotes, call by call (check each: real? matched right?)</summary>", ""]
    for entry in ledger:
        lines.append(f"**{entry['id']} · {entry.get('title')}**")
        for check in entry["checks"]:
            lines.append(
                f"- [ ] {check['call_date']} · {check['status']} · said as “{check['title_as_said']}”"
                f" · due {check.get('due') or '—'}: “{check['quote']}”"
            )
        lines.append("")
    lines += ["</details>", "", f"**Highlights, {result['call_dates'][-1]}**", ""]
    for item in result["highlights"]:
        lines.append(f"- [ ] **{item['tag']}** · {item['caption']}  \n  “{item['quote']}”")
    return lines


def write_report(out, results, usage_lines):
    lines = [
        "# Commitments ledger trial",
        "",
        *usage_lines,
        "",
        "Tick a box when the item is a real commitment (or a real highlight) and, for a later call,",
        "when it was attached to the right earlier item. Precision = real / all; match rate = right / matched.",
        "",
    ]
    for result in results:
        lines += company_report(result) + [""]
    (out / "report.md").write_text("\n".join(lines))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--symbols", nargs="+", default=list(TRIAL_SYMBOLS))
    parser.add_argument("--calls", type=int, default=4, help="newest N filed calls per company")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--provider", default=TOKENHARBOR, choices=("openrouter", "tokenharbor"))
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument(
        "--mode", default="ledger", choices=("two-step", "ledger"),
        help="two-step: read each call alone, then match; ledger: read each call given the open ledger",
    )
    parser.add_argument("--text-dir", type=Path, default=DEFAULT_OUT / "text", help="local transcript copies")
    parser.add_argument("--report-only", action="store_true", help="redraw report.md from the kept JSON")
    parser.add_argument("--batch", action="store_true", help="read through OpenRouter's batch API (paid, slow)")
    # Together, the cheapest GLM 5.3 Flash batch provider, refused every batch on 16 Dec 2026; Sail
    # Research answered a probe in 6 minutes ($0.05 / $0.18 per million tokens, ~$1.34 per 1,000 calls).
    parser.add_argument("--batch-provider", default="sail-research", help="the OpenRouter batch provider")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args.out.mkdir(parents=True, exist_ok=True)

    if args.report_only:
        results = [json.loads((args.out / f"{s}.json").read_text()) for s in args.symbols]
        write_report(args.out, results, ["(redrawn from kept results)"])
        return 0

    load_env_file()
    import requests

    try:
        provider = resolve_provider(OPENROUTER if args.batch else args.provider)
    except ProviderError as exc:
        raise SystemExit(str(exc)) from exc
    from storage.supabase_repository import SupabaseRepository

    repository = SupabaseRepository.from_environment("NSE")
    calls = {symbol: filed_calls(repository, symbol, args.calls, args.text_dir) for symbol in args.symbols}
    jobs = [(symbol, call) for symbol in args.symbols for call in calls[symbol]]
    logger.info("%d calls to read for %s via %s / %s", len(jobs), ", ".join(args.symbols), provider.name, provider.model)

    session = requests.Session()
    symbols = [symbol for symbol in args.symbols if calls[symbol]]
    if args.batch:
        if args.mode != "ledger":
            raise SystemExit("--batch reads in ledger mode only")
        try:
            read_in_batches(
                session, provider, args.out, {symbol: calls[symbol] for symbol in symbols}, only=args.batch_provider
            )
        except BatchFailed as exc:
            raise SystemExit(str(exc)) from exc
    try:
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            if args.mode == "ledger":
                # A company's calls in order, the companies side by side.
                built = list(pool.map(
                    lambda symbol: build_ledger_inline(session, provider, args.out, symbol, calls[symbol]), symbols
                ))
            else:
                extractions = list(pool.map(lambda job: extract_cached(session, provider, args.out, *job), jobs))
    except QuotaSpentError as exc:
        raise SystemExit(f"Token Harbor's free allowance is spent: {exc}") from exc

    results, extract_tokens, match_tokens = [], 0, 0
    for index, symbol in enumerate(symbols):
        if args.mode == "ledger":
            ledger, readings, matched = built[index]
        else:
            by_call = {call["id"]: extraction for (_, call), extraction in zip(jobs, extractions)}
            readings = [by_call[call["id"]] for call in calls[symbol]]
            ledger, tokens, matched = build_ledger(session, provider, symbol, calls[symbol], readings)
            match_tokens += tokens
        extract_tokens += sum(r["prompt_tokens"] + r["completion_tokens"] for r in readings)
        result = {
            "symbol": symbol,
            "call_dates": [call["call_date"] for call in calls[symbol]],
            "ledger": ledger,
            "matched": matched,
            "quotes_not_found": sum(r["quotes_not_found"] for r in readings),
            "highlights": readings[-1]["highlights"] if readings else [],
            "highlights_by_call": {call["call_date"]: r["highlights"] for call, r in zip(calls[symbol], readings)},
        }
        (args.out / f"{symbol}.json").write_text(json.dumps(result, indent=1, ensure_ascii=False))
        results.append(result)

    usage = [
        f"Mode: {args.mode}. Model: {provider.name} / {provider.model}. Calls read: {len(jobs)}.",
        f"Tokens: reading {extract_tokens:,} ({extract_tokens // max(1, len(jobs)):,} a call), "
        f"matching {match_tokens:,}.",
    ]
    write_report(args.out, results, usage)
    logger.info("%s", " ".join(usage))
    logger.info("Report: %s", args.out / "report.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
