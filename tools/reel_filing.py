"""The filing of the day: which order win a reel shows, and the words of the filing that prove it.

The pick is a rule, never a model (owner, 26 Dec 2026): of the order wins filed since the last evening
run by the ``LARGEST`` companies, the largest against the company's market value, at least
``MIN_SHARE`` of it. A company shows once in ``REST_DAYS``, and an order filed again is not new. The
amount must be found in the filing's own words and the order be a firm one, or the next is tried. Only order wins have a scene so far.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from screener.announcement_detail import amount_spans, form_text

LARGEST = 500
MIN_SHARE = 0.01
REST_DAYS = 7
REFILED_DAYS = 30
RUN_AT = time(20, 30)
PAGE_HEIGHT = 490.0  # points of the page a reel shows
LINE = 24            # characters a line of the quote holds
MONTHS_SHOWN = 12
#: The line where a letter stops and a person's name begins: "Yours faithfully", "For Acme Limited".
_SIGN_OFF = re.compile(r"^(?:(?i:yours|thanking you|thank you|digitally signed|signature)\b|For (?:\S+ ){1,6}(?:Limited|Ltd))")
#: Money that is not an order's value: what the company pays or spends (JSW Infra's port premium, 9 Dec 2026).
_NOT_AN_ORDER = re.compile(r"premium|invest|project cost|capex|capital expenditure|guarantee|deposit|loan|penalt|\bfees?\b|bid", re.IGNORECASE)
_ABBREVIATION = re.compile(r"(rs|cr|approx|no|nos|ltd|pvt|co|inr|m/s|mr|ms|dr|st)\.$", re.IGNORECASE)
#: What the site's line must say for a post nobody checks: a win, not an amendment or a cancellation.
_WON = re.compile(r"^(?:Won|Secured|Received|Bagged)\b(?!.*\b(?:cancel|terminat|amend|withdr|reduc))", re.IGNORECASE)
#: Not a firm order, whatever its label: Happy Forgings' "non-binding mandate" (23 Dec 2026), a memorandum of understanding.
_NOT_FIRM = re.compile(r"non[- ]binding|memorandum of understanding|\bMoU\b|letter of intent|expression of interest", re.IGNORECASE)
#: The winner is a subsidiary, not the company "along with its subsidiary" (KPIL, 15 Dec 2026).
_RELATED = re.compile(
    r"(?P<shared>\b(?:along|together|jointly) with\b[^.]{0,40}?)?\b(?P<who>subsidiary|associate|joint venture)\b[^.]{0,120}?"
    r"\b(?:has|have)\b[^.]{0,30}?\b(?:received|secured|won|bagged|been awarded)", re.IGNORECASE)
_FOREIGN_FIGURE = re.compile(r"(?:USD|US\$|\$|EUR|€|AED|SAR)\s?[\d.,]*\d\s?(?:million|billion|mn|bn)", re.IGNORECASE)
_MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
_DUE = re.compile(rf"\b(?:up ?to|until|till|completion by|completed by|delivered by|executed by)\s+(?:\d{{1,2}}(?:st|nd|rd|th)?\s+)?({_MONTH})[\s,]+(20\d\d)",
                  re.IGNORECASE)

Rect = tuple[float, float, float, float]


# --- which filing ----------------------------------------------------------
def _filed(row: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(row["announced_at"]).replace(tzinfo=None)


def _run_before(day: date) -> date:
    """The weekday whose evening run came before ``day``'s."""
    day -= timedelta(days=1)
    while day.weekday() > 4:
        day -= timedelta(days=1)
    return day


def candidates(rows: list[dict[str, Any]], caps: dict[str, float], day: date) -> list[dict[str, Any]]:
    """The day's order wins worth a reel, largest against the company first; each new to the last month."""
    largest = set(sorted(caps, key=lambda symbol: -caps[symbol])[:LARGEST])
    after, until = datetime.combine(_run_before(day), RUN_AT), datetime.combine(day, RUN_AT)
    wins = [r for r in rows if r.get("event") == "order_win" and r.get("value") and r["symbol"] in largest
            and _WON.match(r["title"].rpartition(" · ")[2])]

    def share(row: dict[str, Any]) -> float:
        return row["value"] * 1e7 / caps[row["symbol"]]

    def refiled(row: dict[str, Any]) -> bool:
        return any(other["symbol"] == row["symbol"] and abs(other["value"] - row["value"]) <= 0.01 * row["value"]
                   and _filed(row) - timedelta(days=REFILED_DAYS) <= _filed(other) <= after for other in wins)

    today = [r for r in wins if after < _filed(r) <= until and share(r) >= MIN_SHARE and not refiled(r)]
    return sorted(today, key=lambda r: (-share(r), r["announced_at"]))


def ranked(rows: list[dict[str, Any]], caps: dict[str, float], day: date) -> list[dict[str, Any]]:
    """``candidates`` less the companies shown in the last ``REST_DAYS``. Nothing records what was shown: the
    rule is run again over the days before, so a rerun of a day gives the same answer."""
    shown: dict[str, date] = {}

    def rested(on: date) -> list[dict[str, Any]]:
        return [r for r in candidates(rows, caps, on)
                if r["symbol"] not in shown or (on - shown[r["symbol"]]).days >= REST_DAYS]

    past = day - timedelta(days=3 * REST_DAYS)
    while past < day:
        if past.weekday() < 5 and (picks := rested(past)):
            shown[picks[0]["symbol"]] = past
        past += timedelta(days=1)
    return rested(day)


# --- the words that prove it -----------------------------------------------
def _bare(word: str) -> str:
    return word.strip("“”\"'‘’()[].,;:")


def find_words(words: list[tuple], quote: str) -> list[int]:
    """Where ``quote`` runs in a page's words (PyMuPDF's tuples), as their indexes; empty when it does not."""
    wanted = [_bare(w) for w in quote.split() if _bare(w)]
    held = [(i, _bare(w[4])) for i, w in enumerate(words) if _bare(w[4])]
    for start in range(len(held) - len(wanted) + 1):
        if all(held[start + k][1] == wanted[k] for k in range(len(wanted))):
            return [i for i, _ in held[start:start + len(wanted)]]
    return []


def wrap(words: list[str]) -> list[str]:
    lines: list[str] = []
    for word in words:
        if lines and len(lines[-1]) + 1 + len(word) <= LINE:
            lines[-1] += f" {word}"
        else:
            lines.append(word)
    return lines


def amount_quote(words: list[str], figures: Callable[[str], Iterator[tuple[int, int]]]) -> tuple[int, list[str]] | None:
    """The filing's words up to and with the amount: three lines at most, the amount on the last. Where the
    amount is printed more than once, a sentence is quoted before a headline: with the lines comes how
    much of a sentence they are."""
    text, starts, quotes = "", [], []
    for word in words:
        starts.append(len(text))
        text += f"{word} "
    for begin, end in figures(text):
        inside = [i for i, at in enumerate(starts) if at + len(words[i]) > begin and at < end]
        amount = " ".join(words[i] for i in inside).strip("“”\"'()[].,;:")
        if len(amount) > LINE:
            continue
        first, whole = inside[0], inside[0] == 0
        while first > 0:
            before = words[first - 1]
            ends = before.endswith((":", ";", "?")) or (before.endswith(".") and not _ABBREVIATION.search(before))
            whole = ends or first == 1
            if ends or len(wrap(words[first - 1:inside[0]])) > 2:
                break
            first -= 1
        lead = wrap([word.strip("“”\"") for word in words[first:inside[0]]])
        if not lead or _NOT_AN_ORDER.search(" ".join(words[max(0, first - 4):inside[-1] + 5])):
            continue
        prose = sum(word[:1].islower() for word in words[first:inside[0]])
        lead[0] = f"“{'' if whole else '…'}{lead[0]}"
        quotes.append((prose, [*lead, f"{amount}”"]))
    return max(quotes, key=lambda quote: quote[0], default=None)


def page_window(words: list[tuple], quoted: list[int], width: float, height: float) -> Rect:
    """The part of the page to show: around the quote, and never the signature below it."""
    top, bottom = min(words[i][1] for i in quoted), max(words[i][3] for i in quoted)
    lines: dict[tuple, list[tuple]] = {}
    for word in words:
        lines.setdefault(word[5:7], []).append(word)
    signs = [line[0][1] for line in lines.values() if _SIGN_OFF.match(" ".join(w[4] for w in line))]
    if any(y < top for y in signs):
        raise ValueError("the quote stands under a signature")
    end = min([y - 4 for y in signs if y > bottom] + [height, max(PAGE_HEIGHT, bottom + 70)])
    return (0.0, max(0.0, end - PAGE_HEIGHT), width, end)


def order_figures(value: float, form: str = "") -> Callable[[str], Iterator[tuple[int, int]]]:
    """Where a text prints the order's value: in rupees, or the foreign figure NSE's form gives for it."""
    foreign = [re.sub(r"\s", "", f).lower() for f in _FOREIGN_FIGURE.findall(form)]

    def spans(text: str) -> Iterator[tuple[int, int]]:
        for start, end, low, high in amount_spans(text):
            if min(abs(low - value), abs(high - value)) <= 0.006 * value:
                yield start, end
        for match in _FOREIGN_FIGURE.finditer(text):
            if re.sub(r"\s", "", match.group()).lower() in foreign:
                yield match.span()

    return spans


def due_month(text: str, filed: date) -> tuple[str, list[str]] | None:
    """The month a filing says deliveries end, and the months to it; None unless it names one within the year."""
    ends = {(m.group(1)[:3].title(), int(m.group(2))) for m in _DUE.finditer(re.sub(r"\s+", " ", text))}
    if len(ends) != 1:
        return None
    end = datetime.strptime("{} {}".format(*ends.pop()), "%b %Y")
    span = (end.year - filed.year) * 12 + end.month - filed.month
    if not 2 <= span <= MONTHS_SHOWN:
        return None
    step = 1 if span <= 7 else 2
    months = [(filed.month - 1 + n) % 12 for n in range(span, -1, -step)][::-1]
    return end.strftime("%B %Y"), [datetime(2000, m + 1, 1).strftime("%b") for m in months]


# --- the story -------------------------------------------------------------
def proof(row: dict[str, Any], rows: Iterable[dict[str, Any]], fetch: Callable[[str], Path]) -> dict[str, Any] | None:
    """The document, page and words that state the order's value. NSE's own form has no page to show, so
    the letter the company filed with it is looked for."""
    import pymupdf

    form, letters = "", [row]
    if row["url"].lower().endswith(".xml"):
        form = form_text(fetch(row["url"]).read_text(encoding="utf-8", errors="ignore"))
        near = [r for r in rows if r["symbol"] == row["symbol"] and r.get("category") == "orders"
                and str(r.get("url")).lower().endswith(".pdf") and abs(_filed(r) - _filed(row)) <= timedelta(days=4)]
        letters = sorted(near, key=lambda r: abs(_filed(r) - _filed(row)))
    figures = order_figures(row["value"], form)
    for letter in letters:
        with pymupdf.open(fetch(letter["url"])) as document:
            pages = [page.get_text("words") for page in document]
            text = " ".join(w[4] for words in pages for w in words)
            if _NOT_FIRM.search(text):
                return None
            best: tuple[int, int, list[str]] | None = None
            for number, words in enumerate(pages):
                size = document[number].rect
                found = amount_quote([w[4] for w in words], figures) if size.height > size.width else None
                if not found or (best and found[0] <= best[0]):
                    continue
                try:
                    page_window(words, find_words(words, quoted_words(found[1])), size.width, size.height)
                except ValueError:
                    continue
                best = (found[0], number, found[1])
            if best:
                return {"url": letter["url"], "filed": _filed(letter).date(), "page": best[1], "quote": best[2], "text": f"{text} {form}"}
    return None


def quoted_words(lines: list[str]) -> str:
    """The quote as one line of the filing's own words, without the marks a reel adds."""
    return " ".join(lines).strip("“”…")


def winner(text: str) -> str:
    """The tag: who won, where the filing says it was not the company itself."""
    related = _RELATED.search(text)
    if not related or related["shared"]:
        return "Order win"
    who = related["who"].lower()
    return f"Order won by {'an' if who == 'associate' else 'a'} {who}"


def filing_story(rows: list[dict[str, Any]], caps: dict[str, float], day: date, *, name_of: Callable[[str], str],
                 fetch: Callable[[str], Path], read_that_day: Callable[[date], int]) -> dict[str, Any] | None:
    for row in ranked(rows, caps, day):
        found = proof(row, rows, fetch)
        if not found:
            continue
        filed, company = found["filed"], name_of(row["symbol"])
        amount, _, words = row["title"].rpartition(" · ")
        amount = amount.split(" (")[0]
        event = winner(found["text"])
        when = f"{filed.day} {filed.strftime('%b %Y')}"
        due = due_month(found["text"], filed)
        return {
            "kind": "filing",
            "company": company,
            "amount": amount,
            "event": event,
            "proof": "Straight from the filing.",
            "source": {"url": found["url"], "page": found["page"]},
            "quote": found["quote"],
            "what": f"{words}.",
            **({"due": f"Deliveries run to {due[0]}.", "months": due[1]} if due
               else {"count": f"1 of {read_that_day(filed)} filings that day."}),
            "note": f"Source: NSE filing, {when}. Not investment advice.",
            "caption": "\n\n".join([f"{company}: {words[:1].lower()}{words[1:]}, worth {amount}." + ("" if event == "Order win" else f" {event.replace('Order', 'The order was')}."),
                                    f"In the filing: “{quoted_words(found['quote'])}”",
                                    f"Source: NSE filing, {when}. Not investment advice."]),
            "tags": [re.sub(r"[^A-Za-z0-9]", "", row["symbol"]), "NSE", "Nifty", "StockMarketIndia"],
        }
    return None
