"""Cupel sub-industries: a split of NSE's basic industries, read from what each company files it sells.

Three commands, all NSE:

``products`` (scheduled, no model): reads NSE's BRSR listing and keeps each filing's
product lines (``screener.brsr``) in ``live/NSE/brsr-products.json``, reading only a
filing whose address changed (a new year, a revision).

``draft`` (by hand, once; again only to redo the list): for each basic industry, the
model reads its filers' product lines and names its sub-industries, assigning every
filer to one. The answer is written to ``screener/sub_industries.json``, which is
checked in and may be edited by hand: it *is* the list. Its assignments are the tags of
the companies it names.

``tag`` (scheduled): a filer the list does not name yet (a new BRSR, a new listing) is
put into one of its basic industry's names by the model, from its product lines, into
``live/NSE/sub-industries.json``; a filing revised since its tag is read again. A basic
industry with one name needs no model.

The evidence for a tag is the company's largest filed product line, kept by code, never
written by the model. The list's own placements were checked by hand against each company's
filings (24 Dec 2026); ``screener/sub_industry_evidence.json`` keeps what put each one there,
and a company with no statement stays at its basic industry until it files one. Nothing scores it. Design: docs/industries_design.md.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from screener.brsr import INDEX_REFERER, INDEX_URL, filings, read_product_lines
from workers.nse_sectors import on_current_scheme

logger = logging.getLogger(__name__)

PRODUCTS = "brsr-products"
TAGS = "sub-industries"
LIST_PATH = Path(__file__).resolve().parents[1] / "screener" / "sub_industries.json"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
FREE_MODEL = "z-ai/glm-5.3:free"

READ_PAUSE_SECONDS = 0.5
READ_BUDGET_SECONDS = 600.0
# A sub-industry is worth a page from three filers: below that the basic industry stays whole.
MIN_GROUP = 3
MAX_GROUPS = 8
LINES_PER_COMPANY = 3
DRAFT_OUTPUT_TOKENS = 6000
TAG_OUTPUT_TOKENS = 300


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# --- products: the filed facts ---------------------------------------------------------


def due_filings(listed: dict[str, dict[str, Any]], held: dict[str, dict[str, Any]],
                named=frozenset()) -> list[tuple[str, dict[str, Any]]]:
    """Filings not yet read, or replaced since: a new address is a new filing.

    A filer the list does not name (``named``) comes first: only it is waiting for a tag, and
    reading all ~1,260 from nothing takes 90 minutes (18 Dec 2026), days of the step's budget.
    """
    return sorted(((symbol, entry) for symbol, entry in listed.items()
                   if (held.get(symbol) or {}).get("xbrl") != entry["xbrl"]),
                  key=lambda item: (item[0] in named, item[0]))


def refresh_products(repo, session, *, named=frozenset(), budget_seconds: float = READ_BUDGET_SECONDS,
                     pause: float = READ_PAUSE_SECONDS, sleep=time.sleep) -> dict[str, int]:
    counts = {"listed": 0, "read": 0, "failed": 0, "left": 0}
    try:
        held = repo.live_rows(PRODUCTS)
    except Exception as exc:  # never overwrite an object that could not be read
        logger.warning("BRSR products not refreshed: the object is unreadable (%s)", exc)
        return counts
    held = dict(held or {})
    response = session.get(INDEX_URL, headers={"Referer": INDEX_REFERER, "Accept": "application/json"}, timeout=60)
    response.raise_for_status()
    listed = filings(response.json())
    counts["listed"] = len(listed)
    todo = due_filings(listed, held, named)
    deadline = time.monotonic() + budget_seconds
    for n, (symbol, entry) in enumerate(todo):
        if time.monotonic() > deadline:
            counts["left"] = len(todo) - n
            break
        try:
            lines = read_product_lines(session, entry["xbrl"])
        except Exception as exc:  # one refused file waits for the next run
            logger.warning("%s: BRSR not read (%s)", symbol, exc)
            counts["failed"] += 1
            continue
        held[symbol] = {"symbol": symbol, **entry, "products": lines}
        counts["read"] += 1
        sleep(pause)
    if counts["read"]:
        repo.put_live_rows(PRODUCTS, held)
    return counts


# --- the list ---------------------------------------------------------------------------


def load_list(path: Path = LIST_PATH) -> dict[str, Any]:
    """``{"version", "unplaced": [symbols], "industries": {basic: {name: [symbols]}}}``; empty before the first draft.

    ``unplaced`` are companies none of their industry's names describes (a lead recycler among miners):
    they stay at their basic industry and are never tagged, which would force one of the names on them.
    """
    return json.loads(path.read_text()) if path.exists() else {"version": None, "industries": {}}


def listed_tags(sub_list: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """``{symbol: (basic, name)}`` from the list's own assignments."""
    return {symbol: (basic, name)
            for basic, names in sub_list["industries"].items()
            for name, symbols in names.items() for symbol in symbols}


def max_groups(filers: int) -> int:
    return max(1, min(MAX_GROUPS, filers // MIN_GROUP))


def company_line(symbol: str, products: list[dict[str, Any]]) -> str:
    """One company as the model reads it: its largest filed lines, each with NIC code and share."""
    parts = []
    for line in products[:LINES_PER_COMPANY]:
        facts = ", ".join(x for x in (f"NIC {line['nic']}" if line.get("nic") else "",
                                      f"{line['share']:g}%" if line.get("share") is not None else "") if x)
        parts.append(f"{line['name'] or '(unnamed)'}" + (f" ({facts})" if facts else ""))
    return f"{symbol}: " + "; ".join(parts)


DRAFT_SYSTEM = """You classify Indian listed companies into sub-industries.

You are given one NSE basic industry and, for each company in it, the products or services it filed in its \
Business Responsibility and Sustainability Report (BRSR), each with its NIC 2008 code and share of turnover.

Name the sub-industries that split this industry into groups an investor would compare against each other, \
and put every company in exactly one.

Rules:
1. Use between 1 and {limit} sub-industries. Each must hold at least {minimum} companies; a group that would \
be smaller joins the nearest one. If the companies do not split cleanly, use one sub-industry.
2. Split by what the company sells and how it earns: product family, stage of the value chain (raw material, \
intermediate, finished product), customer (OEM, aftermarket, export), or business model (contract \
manufacturing, trading, services). Use the largest-share line first; NIC codes help, but the product names decide.
3. Names are short (2-5 words), plain and specific, in title case, e.g. "Active Pharmaceutical Ingredients", \
"Formulations", "Contract Development & Manufacturing". Never a company name, never "Others" or "Miscellaneous" \
unless the industry's own name is that vague, never the basic industry's name alone when there are several groups.
4. Use only the symbols given, each exactly once."""

DRAFT_SCHEMA = {
    "type": "object",
    "properties": {
        "sub_industries": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "symbols": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["name", "symbols"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["sub_industries"],
    "additionalProperties": False,
}


def draft_messages(basic: str, companies: dict[str, list[dict[str, Any]]]) -> list[dict[str, str]]:
    limit = max_groups(len(companies))
    lines = "\n".join(company_line(symbol, products) for symbol, products in sorted(companies.items()))
    return [
        {"role": "system", "content": DRAFT_SYSTEM.format(limit=limit, minimum=MIN_GROUP)},
        {"role": "user", "content": f"Basic industry: {basic}\n{len(companies)} companies:\n{lines}"},
    ]


def parse_draft(reply: dict[str, Any], symbols: set[str]) -> dict[str, list[str]]:
    """``{name: [symbols]}`` checked against the rules the model was given.

    A symbol not given is dropped; one named twice keeps its first group; one left out goes
    untagged (it stays at its basic industry). Groups under ``MIN_GROUP`` are folded into the
    largest, and more than ``max_groups`` are cut to the largest; {} when no group is left.
    """
    groups: dict[str, list[str]] = {}
    seen: set[str] = set()
    for group in reply.get("sub_industries") or []:
        name = " ".join(str(group.get("name") or "").split())
        members = [s for s in dict.fromkeys(group.get("symbols") or []) if s in symbols and s not in seen]
        if not name or not members:
            continue
        seen.update(members)
        groups.setdefault(name, []).extend(members)
    ordered = sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))
    keep = [item for item in ordered if len(item[1]) >= MIN_GROUP][:max_groups(len(symbols))]
    if not keep:
        return {}
    kept = dict(keep)
    largest = keep[0][0]
    for name, members in ordered:
        if name not in kept:
            kept[largest] = kept[largest] + members
    return {name: sorted(members) for name, members in kept.items()}


def filers_by_basic(products: dict[str, dict[str, Any]], classified: dict[str, dict[str, Any]]) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """``{basic: {symbol: product lines}}`` for every filer NSE classified and that filed a product."""
    out: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(dict)
    for symbol, row in products.items():
        basic = (classified.get(symbol) or {}).get("basic")
        if basic and row.get("products"):
            out[basic][symbol] = row["products"]
    return dict(out)


def draft(products, classified, ask, *, basics=None, held: dict[str, Any] | None = None, save=None) -> dict[str, Any]:
    """The list, one basic industry per model call; an industry already in ``held`` is kept as it is.

    ``save`` is given the list after each industry, so a run stopped part-way keeps what it drafted.
    """
    industries = dict((held or {}).get("industries") or {})

    def current():
        return {"version": datetime.now(UTC).date().isoformat(), "unplaced": (held or {}).get("unplaced") or [],
                "industries": dict(sorted(industries.items()))}

    for basic, companies in sorted(filers_by_basic(products, classified).items()):
        if (basics and basic not in basics) or (not basics and basic in industries):
            continue
        if len(companies) < 2 * MIN_GROUP:
            industries[basic] = {basic: sorted(companies)}
            continue
        try:
            reply = ask(draft_messages(basic, companies), DRAFT_SCHEMA, "sub_industries", DRAFT_OUTPUT_TOKENS)
        except Exception as exc:  # one industry the model could not answer is drafted next time
            logger.warning("%s: not drafted (%s)", basic, str(exc)[:200])
            continue
        industries[basic] = parse_draft(reply, set(companies)) or {basic: sorted(companies)}
        logger.info("%s: %d companies -> %s", basic, len(companies),
                    {name: len(members) for name, members in industries[basic].items()})
        if save:
            save(current())
    return current()


# --- tags for filers the list does not name ---------------------------------------------

TAG_SYSTEM = """You put one Indian listed company into one sub-industry of its NSE basic industry.

You are given the company's products or services from its Business Responsibility and Sustainability Report \
(BRSR), each with its NIC 2008 code and share of turnover, and the sub-industries to choose from. Choose the \
one that best matches what it sells, by its largest-share line first. Answer with the name exactly as given."""


def tag_schema(names: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {"sub_industry": {"type": "string", "enum": names}},
        "required": ["sub_industry"],
        "additionalProperties": False,
    }


def tag_messages(basic: str, names: list[str], symbol: str, products: list[dict[str, Any]]) -> list[dict[str, str]]:
    options = "\n".join(f"- {name}" for name in names)
    return [
        {"role": "system", "content": TAG_SYSTEM},
        {"role": "user", "content": f"Basic industry: {basic}\nSub-industries:\n{options}\n\nCompany: {company_line(symbol, products)}"},
    ]


def evidence(products: list[dict[str, Any]]) -> str | None:
    """The largest filed product line, as filed: what a tag can be checked against."""
    return company_line("", products[:1])[2:] if products else None


def due_tags(products, classified, sub_list, held) -> list[tuple[str, str, list[str]]]:
    """``(symbol, basic, names)`` for each filer to tag: not in the list, and untagged, or tagged
    from an older filing, under an older list, or under another basic industry."""
    named = {*listed_tags(sub_list), *(sub_list.get("unplaced") or ())}
    todo = []
    for basic, companies in sorted(filers_by_basic(products, classified).items()):
        names = list(sub_list["industries"].get(basic) or {})
        if not names:
            continue  # an industry the list has not drafted waits for the next draft
        for symbol in sorted(companies):
            if symbol in named:
                continue
            tag = held.get(symbol) or {}
            if (tag.get("xbrl") != products[symbol]["xbrl"] or tag.get("version") != sub_list["version"]
                    or tag.get("basic") != basic):
                todo.append((symbol, basic, names))
    return todo


def tag(repo, products, classified, sub_list, ask, *, limit: int) -> dict[str, int]:
    counts = {"due": 0, "tagged": 0, "failed": 0}
    try:
        held = repo.live_rows(TAGS)
    except Exception as exc:  # never overwrite an object that could not be read
        logger.warning("Sub-industry tags not refreshed: the object is unreadable (%s)", exc)
        return counts
    held = dict(held or {})
    todo = due_tags(products, classified, sub_list, held)
    counts["due"] = len(todo)
    for symbol, basic, names in todo[:limit]:
        lines = products[symbol]["products"]
        if len(names) == 1:
            name = names[0]
        else:
            try:
                name = ask(tag_messages(basic, names, symbol, lines), tag_schema(names), "sub_industry",
                           TAG_OUTPUT_TOKENS).get("sub_industry")
            except Exception as exc:  # left for the next run
                logger.warning("%s: not tagged (%s)", symbol, str(exc)[:200])
                counts["failed"] += 1
                continue
            if name not in names:
                counts["failed"] += 1
                continue
        held[symbol] = {"symbol": symbol, "basic": basic, "sub": name, "evidence": evidence(lines),
                        "xbrl": products[symbol]["xbrl"], "version": sub_list["version"], "tagged_at": _now()}
        counts["tagged"] += 1
    if counts["tagged"]:
        repo.put_live_rows(TAGS, held)
    return counts


def sub_industries(sub_list: dict[str, Any], tags: dict[str, dict[str, Any]] | None) -> dict[str, tuple[str, str]]:
    """Every company's ``(basic, sub-industry)``: the list's own assignments, then later tags
    whose name is still in the list (a renamed or removed name waits to be tagged again)."""
    out, unplaced = listed_tags(sub_list), set(sub_list.get("unplaced") or ())
    for symbol, row in (tags or {}).items():
        names = sub_list["industries"].get(row.get("basic")) or {}
        if symbol not in out and symbol not in unplaced and row.get("sub") in names:
            out[symbol] = (row["basic"], row["sub"])
    return out


# --- running it -------------------------------------------------------------------------


def asker(session, provider):
    """``ask(messages, schema, name, max_tokens) -> reply`` with the provider's structured output."""
    from sentiment.outlook import _post, request_body

    def ask(messages, schema, name, max_tokens):
        reply, _usage = _post(session, provider, request_body(provider, messages, schema=schema, name=name,
                                                              max_tokens=max_tokens), 240)
        return reply

    return ask


class LocalRows:
    """The repository, with some live objects kept in local files (a developer's run has no R2 keys)."""

    def __init__(self, repo, files: dict[str, Path]):
        self._repo, self._files = repo, files

    def __getattr__(self, name):
        return getattr(self._repo, name)

    def live_rows(self, name):
        path = self._files.get(name)
        if path is None:
            return self._repo.live_rows(name)
        return {row["symbol"]: row for row in json.loads(path.read_text())["rows"]} if path.exists() else {}

    def put_live_rows(self, name, rows):
        path = self._files.get(name)
        if path is None:
            return self._repo.put_live_rows(name, rows)
        path.write_text(json.dumps({"written_at": _now(), "rows": [rows[s] for s in sorted(rows)]}))
        return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("command", choices=("products", "draft", "tag"))
    parser.add_argument("--market", default="NSE")
    parser.add_argument("--budget-seconds", type=float, default=READ_BUDGET_SECONDS)
    parser.add_argument("--limit", type=int, default=100, help="companies to tag this run")
    parser.add_argument("--basics", nargs="*", help="draft: only these basic industries (redrafts them)")
    parser.add_argument("--products-file", type=Path, help="keep the products in this file, not R2 (local runs)")
    parser.add_argument("--sectors-file", type=Path, help="NSE's classification object, from a file (local runs)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.market != "NSE":
        logger.info("Sub-industries: nothing to do for %s (no BRSR)", args.market)
        return 0

    import requests

    from storage.dashboard_repository import DashboardRepository

    repo = DashboardRepository.from_environment(args.market)
    if args.products_file:
        repo = LocalRows(repo, {PRODUCTS: args.products_file})
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT

    if args.command == "products":
        logger.info("BRSR products: %s", refresh_products(
            repo, session, named=set(listed_tags(load_list())) | set(load_list().get("unplaced") or ()), budget_seconds=args.budget_seconds))
        return 0

    from sentiment.llm_provider import OPENROUTER, resolve_provider

    ask = asker(session, replace(resolve_provider(OPENROUTER), model=FREE_MODEL))
    products = repo.live_rows(PRODUCTS) or {}
    if args.sectors_file:
        rows = json.loads(args.sectors_file.read_text())["rows"]
    else:
        rows = (repo.nse_sectors_object() or {}).get("rows") or []
    classified = on_current_scheme(rows)
    if args.command == "draft":
        def save(drafted):
            LIST_PATH.write_text(json.dumps(drafted, indent=1, ensure_ascii=False) + "\n")

        drafted = draft(products, classified, ask, basics=set(args.basics or []), held=load_list(), save=save)
        save(drafted)
        logger.info("Wrote %s: %d industries, %d sub-industries", LIST_PATH,
                    len(drafted["industries"]), sum(len(n) for n in drafted["industries"].values()))
        return 0
    logger.info("Sub-industry tags: %s", tag(repo, products, classified, load_list(), ask, limit=args.limit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
