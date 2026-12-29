"""The filings of the day: which ones a reel shows, and the words of each that prove it.

The pick is a rule, never a model (owner, 26 Dec 2026). Of what the ``LARGEST`` companies filed since the last
evening run it takes order wins, buybacks approved, credit ratings moved, approvals granted and capacity added
(``KINDS``; capacity by its size, or by what it costs where the line gives none: ``kind_of``): those with a value (``worth_telling``) largest first against the company's market value, then the rest
by the company's size, one a company. An hourly run takes the best one not yet sent, the evening run what is left
(``SLOTS``). The figure or name a post rests on must be found in the filing's own words, or the filing is passed over.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from screener.announcement_detail import amount_spans, form_text

logger = logging.getLogger(__name__)

LARGEST = 2000
MIN_SHARE = 0.01
ANY_COMPANY_CRORE = 100  # news at any company: ABB's order of Rs 271 crore is 0.2% of it (21 Dec 2026)
MIN_CRORE = 25           # 1% of the smallest companies is an order of Rs 4 crore
MIN_MEGAWATTS = 50
#: When the filings the hourly runs left go out, best first: (days after, hour). The next day's own runs start at 10:00.
SLOTS = ((0, time(21)), (0, time(21, 45)), (0, time(22, 30)), (1, time(7, 45)))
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
_AGENCY = r"\[?(?:CRISIL|CARE|ICRA|IND|India Ratings|ACUITE|BWR|Brickwork|Infomerics)"
_MOVE = re.compile(r"^([A-D]{1,3}[+-]?)/(Stable|Positive|Negative) → ([A-D]{1,3}[+-]?)/(Stable|Positive|Negative) · ")
_CAPACITY = re.compile(r"(?<![\d.,])\d[\d,]*(?:\.\d+)?\s?(?:MWh|MWp|MW|GW|GWh|MTPA|MMTPA|TPD|TPA|KLPD)\b", re.IGNORECASE)
_BUILT = re.compile(r"^(?:Commissioned|Commenced|Started|Declared|Added|Expanded|Approved)\b", re.IGNORECASE)
#: What is built, in a line that gives no capacity: never "Approved buyback of NCDs", which the site once filed as capacity.
_WORKS = re.compile(r"\b(?:capacity|cap(?:ital )?ex|expansion|expand|plants?|facilit(?:y|ies)|factor(?:y|ies)|units?|project|furnace|lines?|hospital|hotel)\b", re.IGNORECASE)
#: Not "Added": WeWork's "Added 3,13,633 sq ft" was space due by July 2027 (12 Nov 2026).
_DECIDED = re.compile(r"^(?:Approved|Commissioned|Commenced|Started)\b(?!.*\bconstruction\b)", re.IGNORECASE)
_INVESTED = re.compile(r"invest|cap(?:ital )?ex|capital (?:expenditure|outlay)|outlay|(?:project|total|estimated) cost|cost of", re.IGNORECASE)
_APPROVED = re.compile(r"^(?:Received|Got)\b.*\b(?:(?:US)?FDA|CDSCO|DCGI|EMA|MHRA|Health Canada|ANVISA|TGA)\b.*\bapproval for\b", re.IGNORECASE)
_VERB = re.compile(r"^(?:Won|Secured|Received|Bagged|Got|Commissioned|Commenced|Started|Declared|Added|Expanded|Approved|Upgraded)\b")
#: Not a firm order, whatever its label: Happy Forgings' "non-binding mandate" (23 Dec 2026), a memorandum of understanding.
_NOT_FIRM = re.compile(r"non[- ]binding|memorandum of understanding|\bMoU\b|letter of intent|expression of interest", re.IGNORECASE)
#: A buyback put off or dropped. Every public announcement of one says it "shall not be withdrawn", as the rules ask
#: (Dhampur Bio Organics, 29 Dec 2026), and results approved the same day speak of deferred tax.
_CALLED_OFF = re.compile(
    r"(?<!not )(?<!not be )\b(?:deferr?(?:ed|ing|s|al)?|withdr(?:aw|awn|awing|aws|awal|ew))\b (?:of )?(?:(?:the|its|this|said|proposed|proposal|for|of) ){0,4}buy-? ?back"
    r"|\bbuy-? ?back\b[^.;]{0,60}?\b(?:has|have|is|was|stands?|been)\b(?: \w+){0,2}? (?:deferred|withdrawn)", re.IGNORECASE)
#: The winner is a subsidiary, not the company "along with its subsidiary" (KPIL, 15 Dec 2026).
_RELATED = re.compile(
    r"(?P<shared>\b(?:along|together|jointly) with\b[^.]{0,40}?)?\b(?P<who>subsidiary|associate|joint venture)\b[^.]{0,120}?"
    r"\b(?:has|have)\b[^.]{0,30}?\b(?:received|secured|won|bagged|been awarded)", re.IGNORECASE)
#: "Evey Trans Private Limited (EVEY) has received": who took it, by the name before the verb.
_TOOK = re.compile(r"(?P<who>(?:[A-Z][\w&.'-]*\s+){1,6}(?:Limited|Ltd\.?|LLC|LLP|Inc\.?))\s*(?:\([^)]{1,60}\)\s*)?,?\s*(?:has|have)\s+(?:\w+ly\s+)?(?:been\s+)?"
                   r"(?:received|secured|won|bagged|awarded)\b")
_COMMON = {"the", "and", "private", "pvt", "limited", "ltd", "llc", "llp", "inc", "company", "india", "indian", "industries", "that", "inform", "sir",
           "madam", "sub", "dear", "you", "our"}
#: The rating is a subsidiary's (Choice International's letter on Choice Finserv, 22 Dec 2026), not an agency
#: saying it looked at the company and its subsidiaries together.
_SUBSIDIARYS_RATING = re.compile(r"\bratings?\b(?:(?!consolidat|combined|approach)[^.]){0,200}?\b(?:of|to)\b(?:(?!consolidat|combined|approach)[^.]){0,140}?\bsubsidiary\b",
                                 re.IGNORECASE)
_FOREIGN_FIGURE = re.compile(r"(?:USD|US\$|\$|EUR|€|AED|SAR)\s?[\d.,]*\d\s?(?:million|billion|mn|bn)", re.IGNORECASE)
_MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
_DUE = re.compile(rf"\b(?:up ?to|until|till|completion by|completed by|delivered by|executed by)\s+(?:\d{{1,2}}(?:st|nd|rd|th)?\s+)?({_MONTH})[\s,]+(20\d\d)",
                  re.IGNORECASE)

Rect = tuple[float, float, float, float]


# --- which filing ----------------------------------------------------------
def _filed(row: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(row["announced_at"]).replace(tzinfo=None)


def words_of(row: dict[str, Any]) -> str:
    """The site's line for a filing, without its figures: "Won order to supply line pipes in the USA". A rating it
    ends on is left off: the post prints the ratings themselves, and the line may cut one short."""
    return re.sub(r"\s+(?:at|to) [A-D]{1,3}[+-]?(?:\s*[/;].*)?$", "", row["title"].rpartition(" · ")[2])


def worth_telling(value: float, cap: float) -> bool:
    """Whether a value (Rs crore) is news at a company of this market value (Rs): large for it, or large for anyone.
    One above the whole company is left for a person to judge: BLUECLOUDS' Rs 1,425 crore, 111% of it (22 Dec 2026)."""
    share = value * 1e7 / cap
    return share <= 1 and (value >= ANY_COMPANY_CRORE or (value >= MIN_CRORE and share >= MIN_SHARE))


def candidates(rows: list[dict[str, Any]], caps: dict[str, float], day: date) -> list[dict[str, Any]]:
    """The day's filings worth a post, best first; each new to the last month, and one a company."""
    largest = set(sorted(caps, key=lambda symbol: -caps[symbol])[:LARGEST])
    until = datetime.combine(day, RUN_AT)
    after = until - timedelta(days=1)  # the run is every evening, weekends too (owner, 26 Dec 2026)
    known = [r for r in rows if r.get("event") in KINDS and r["symbol"] in largest and kind_of(r).worth(r)]

    def share(row: dict[str, Any]) -> float:
        return (row.get("value") or 0) * 1e7 / caps[row["symbol"]] if kind_of(row).valued else 0.0

    def refiled(row: dict[str, Any]) -> bool:
        return any(other["symbol"] == row["symbol"] and other.get("value") and abs(other["value"] - row["value"]) <= 0.01 * row["value"]
                   and _filed(row) - timedelta(days=REFILED_DAYS) <= _filed(other) <= after for other in known)

    today = [r for r in known if after < _filed(r) <= until
             and (not kind_of(r).valued or (worth_telling(r["value"], caps[r["symbol"]]) and not refiled(r)))]
    today.sort(key=lambda r: (-share(r), -caps[r["symbol"]], r["announced_at"]))
    return today


def ranked(rows: list[dict[str, Any]], caps: dict[str, float], day: date) -> list[dict[str, Any]]:
    """``candidates`` less what was shown lately: a company's news of one kind rests for that kind's days. Nothing
    records what was shown: the rule is run again over the days before, so a rerun of a day gives the same answer."""
    shown: dict[tuple[str, str], date] = {}

    def rested(on: date) -> list[dict[str, Any]]:
        return [r for r in candidates(rows, caps, on)
                if (seen := shown.get((r["symbol"], kind_of(r).name))) is None or (on - seen).days >= kind_of(r).rest]

    past = day - timedelta(days=REFILED_DAYS)
    while past < day:
        for row in rested(past):
            shown[row["symbol"], kind_of(row).name] = past
        past += timedelta(days=1)
    return rested(day)


# --- the words that prove it -----------------------------------------------
def _bare(word: str) -> str:
    return word.strip("“”\"'‘’()[].,;:").removesuffix("/-")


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


def _trimmed(words: str) -> str:
    """Without the marks around them, but for a bracket whose pair is inside: "[ICRA]A+(Stable)"."""
    def bare(text: str) -> str:  # never a lone "-": "AA-" is another rating than "AA"
        return text.strip("“”\"'‘’.,;:").removesuffix("/-")

    words = bare(words)
    for opening, closing in ("()", "[]"):
        if words.endswith(closing) and words.count(closing) > words.count(opening):
            words = words[:-1]
        if words.startswith(opening) and words.count(opening) > words.count(closing):
            words = words[1:]
    return bare(words)


def amount_quote(words: list[str], figures: Callable[[str], Iterator[tuple[int, int]]],
                 never: re.Pattern | None = None) -> tuple[int, list[str]] | None:
    """The filing's words up to and with the amount: three lines at most, the amount on the last. Where the
    amount is printed more than once, a sentence is quoted before a headline: with the lines comes how
    much of a sentence they are. ``never`` is what may not stand beside it."""
    text, starts, quotes = "", [], []
    for word in words:
        starts.append(len(text))
        text += f"{word} "
    for begin, end in figures(text):
        inside = [i for i, at in enumerate(starts) if at + len(words[i]) > begin and at < end]
        amount = _trimmed(" ".join(words[i] for i in inside))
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
        if not lead or never and never.search(" ".join(words[max(0, first - 4):inside[-1] + 5])):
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


def rating_move(row: dict[str, Any]) -> tuple[str, str, str, str] | None:
    """(grade, outlook, new grade, new outlook) as the site's line gives them: "AA-/Positive → AA/Stable"."""
    found = _MOVE.match(row["title"])
    return found.groups() if found else None  # type: ignore[return-value]


def rating_figures(row: dict[str, Any], form: str = "") -> Callable[[str], Iterator[tuple[int, int]]]:
    """Where a text prints the new rating within a few words of the old one and of the move."""
    grade, _, new, outlook = rating_move(row)  # type: ignore[misc]

    def spans(text: str) -> Iterator[tuple[int, int]]:
        for match in re.finditer(rf"{_AGENCY}[\s\]]*{re.escape(new)}(?![\w+-])(?:[\s/;(]*{outlook})?", text, re.IGNORECASE):
            near = text[max(0, match.start() - 160):match.end() + 160]
            if re.search(rf"{_AGENCY}[\s\]]*{re.escape(grade)}(?![\w+-])", near, re.IGNORECASE) and re.search("upgrad|downgrad|revis", near, re.IGNORECASE):
                yield match.span()

    return spans


def capacity_of(words: str) -> str | None:
    found = _CAPACITY.search(words)
    return re.sub(r"\s+", " ", found.group()) if found else None


def capacity_figures(row: dict[str, Any], form: str = "") -> Callable[[str], Iterator[tuple[int, int]]]:
    wanted = re.sub(r"\s", "", capacity_of(words_of(row)) or "").lower()
    return lambda text: (m.span() for m in _CAPACITY.finditer(text) if re.sub(r"\s", "", m.group()).lower() == wanted)


def investment_figures(row: dict[str, Any], form: str = "") -> Callable[[str], Iterator[tuple[int, int]]]:
    """Where a text prints the value beside a word that says it is what the capacity costs."""
    return lambda text: ((start, end) for start, end in order_figures(row["value"], form)(text)
                         if _INVESTED.search(text[max(0, start - 160):end + 60]))


def approval_figures(row: dict[str, Any], form: str = "") -> Callable[[str], Iterator[tuple[int, int]]]:
    """Where a text names what was approved soon after the word itself; the name as long as the filing prints it."""
    name = words_of(row).partition(" for ")[2].split()

    def spans(text: str) -> Iterator[tuple[int, int]]:
        for size in range(len(name), 0, -1):
            wanted = " ".join(name[:size])
            if len(wanted) > LINE or len(wanted) < 6:
                continue
            found = [m for m in re.finditer(re.escape(wanted), text, re.IGNORECASE)
                     if re.search(r"approv", text[max(0, m.start() - 160):m.start()], re.IGNORECASE)]
            if found:
                yield from (m.span() for m in found)
                return

    return spans


def _capacity_worth(row: dict[str, Any]) -> bool:
    words = words_of(row)
    figure = capacity_of(words)
    if not figure or not _BUILT.match(words):
        return False
    size = float(re.sub(r"[^\d.]", "", figure))
    return not figure.lower().endswith("mw") or size >= MIN_MEGAWATTS


def _investment_worth(row: dict[str, Any]) -> bool:
    words = words_of(row)
    return bool(row.get("value") and _DECIDED.match(words) and _WORKS.search(words))


@dataclass(frozen=True)
class Kind:
    """What makes one kind of filing worth a post, and how the post is worded."""

    name: str
    worth: Callable[[dict[str, Any]], bool]
    figures: Callable[..., Callable[[str], Iterator[tuple[int, int]]]]
    headline: Callable[[dict[str, Any]], str]          # the largest words on the post
    tag: Callable[[dict[str, Any], str], str]          # what happened, from the row and the filing's text
    sentence: Callable[[dict[str, Any], str], str]     # after the company's name in the caption
    rest: int = 7
    valued: bool = False                               # ranked by its value against the company's
    never: re.Pattern | None = None                    # beside the figure
    voids: re.Pattern | None = None                    # anywhere in the filing


def _amount(row: dict[str, Any]) -> str:
    return row["title"].partition(" · ")[0].split(" (")[0]


def _lower(words: str) -> str:
    """A line to follow "Company: ", its first letter small unless it begins with a name (CRISIL, India Ratings)."""
    return words if not _VERB.match(words) else words[:1].lower() + words[1:]


def _price(row: dict[str, Any], text: str = "") -> str:
    """The price of a buyback, "up to" it where the filing gives the most the company will pay: through the open market
    it buys at the day's price (Dhampur Bio Organics' Rs 200, 30% above the market; 29 Dec 2026)."""
    found = re.search(r"Buyback at ₹([\d,.]+) a share", row["title"])
    if not found:
        return ""
    most = re.search(rf"(?:price not exceeding|maximum (?:buy-? ?back )?price)\b[^.;]{{0,60}}?(?<![\d,.]){re.escape(found[1])}(?![\d,]|\.[1-9])", text, re.IGNORECASE)
    return f" at {'up to ' if most else ''}₹{found[1]} a share"


def _rating_tag(row: dict[str, Any], text: str) -> str:
    what = {"rating_upgrade": "Rating upgrade", "rating_downgrade": "Rating downgrade",
            "outlook_raised": "Outlook raised", "outlook_lowered": "Outlook lowered"}[row["event"]]
    return f"Subsidiary's {what.lower()}" if _SUBSIDIARYS_RATING.search(text) else what


def _moved(row: dict[str, Any]) -> str:
    grade, outlook, new, new_outlook = rating_move(row)  # type: ignore[misc]
    return f"{grade} → {new}" if grade != new else f"{outlook} → {new_outlook}"


ORDER = Kind(
    "order", valued=True, never=_NOT_AN_ORDER, voids=_NOT_FIRM,
    worth=lambda row: bool(row.get("value") and _WON.match(words_of(row))),
    figures=lambda row, form="": order_figures(row["value"], form),
    headline=_amount,
    tag=lambda row, text: winner(text),
    sentence=lambda row, text: f"{_lower(words_of(row))}, worth {_amount(row)}."
    + ("" if winner(text) == "Order win" else f" {winner(text).replace('Order', 'The order was')}."),
)
BUYBACK = Kind(
    "buyback", valued=True, rest=30, voids=_CALLED_OFF,
    worth=lambda row: bool(row.get("value") and _price(row) and words_of(row).startswith("Approved buyback")),
    figures=lambda row, form="": order_figures(row["value"], form),
    headline=_amount,
    tag=lambda row, text: "Buyback approved",
    sentence=lambda row, text: f"the board has approved a buyback of {_amount(row)}{_price(row, text)}.",
)
RATING = Kind(
    "rating", rest=30,
    worth=lambda row: bool((move := rating_move(row)) and move[:2] != move[2:]),
    figures=rating_figures,
    headline=_moved,
    tag=_rating_tag,
    sentence=lambda row, text: "{}, from {}/{} to {}/{}.".format(_lower(words_of(row)), *rating_move(row))  # type: ignore[misc]
    + (" The rating is a subsidiary's." if _SUBSIDIARYS_RATING.search(text) else ""),
)
APPROVAL = Kind(
    "approval", worth=lambda row: bool(_APPROVED.match(words_of(row))), figures=approval_figures,
    headline=lambda row: f"{'USFDA' if re.search('FDA', words_of(row)) else 'Regulator'} approval",
    tag=lambda row, text: "Tentative approval" if re.search(r"tentative(?:ly)? approv", text, re.IGNORECASE) else "Approval granted",
    sentence=lambda row, text: f"{_lower(words_of(row))}.",
)
CAPACITY = Kind(
    "capacity", worth=_capacity_worth, figures=capacity_figures,
    headline=lambda row: capacity_of(words_of(row)) or "",
    tag=lambda row, text: "Capacity approved" if words_of(row).startswith("Approved") else "Capacity added",
    sentence=lambda row, text: f"{_lower(words_of(row))}.",
)
#: Capacity told by what it costs: Sona Comstar's "capacity expansion of reducer gears", Rs 149 crore (28 Dec 2026).
INVESTMENT = Kind(
    "capacity", valued=True, worth=_investment_worth, figures=investment_figures, never=re.compile(r"revenue|turnover|\bsales\b|order book", re.IGNORECASE),
    headline=_amount,
    tag=lambda row, text: "Investment approved" if words_of(row).startswith("Approved") else "New capacity",
    sentence=lambda row, text: f"{_lower(words_of(row))}, an investment of {_amount(row)}.",
)
#: The site's event -> its kind. An event not here is never posted.
KINDS = {"order_win": ORDER, "buyback": BUYBACK, "approval_granted": APPROVAL, "capacity_added": CAPACITY, "capacity_expansion": CAPACITY,
         **dict.fromkeys(("rating_upgrade", "rating_downgrade", "outlook_raised", "outlook_lowered"), RATING)}
WORSE = {"rating_downgrade", "outlook_lowered"}


def kind_of(row: dict[str, Any]) -> Kind:
    """The kind of a filing whose event is in ``KINDS``: capacity whose line gives no MW or tonnes is told by its cost."""
    kind = KINDS[row["event"]]
    return INVESTMENT if kind is CAPACITY and not capacity_of(words_of(row)) else kind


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
    """The document, page and words that state what the post says. NSE's own form has no page to show, so
    the letter the company filed with it is looked for."""
    import pymupdf

    kind, form, letters = kind_of(row), "", [row]
    if row["url"].lower().endswith(".xml"):
        form = form_text(fetch(row["url"]).read_text(encoding="utf-8", errors="ignore"))
        near = [r for r in rows if r["symbol"] == row["symbol"] and r.get("category") == row.get("category")
                and str(r.get("url")).lower().endswith(".pdf") and abs(_filed(r) - _filed(row)) <= timedelta(days=4)]
        letters = sorted(near, key=lambda r: abs(_filed(r) - _filed(row)))
    figures = kind.figures(row, form)
    for letter in letters:
        with pymupdf.open(fetch(letter["url"])) as document:
            pages = [page.get_text("words") for page in document]
            text = " ".join(w[4] for words in pages for w in words)
            if kind.voids and kind.voids.search(text):
                return None
            best: tuple[int, int, list[str]] | None = None
            for number, words in enumerate(pages):
                size = document[number].rect
                found = amount_quote([w[4] for w in words], figures, kind.never) if size.height > size.width else None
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


def someone_elses(text: str, company: str) -> str | None:
    """The company a filing says was awarded the order, where that is neither this one nor said to be part of it: Evey
    Trans was awarded the 700 buses it buys from Olectra. Still Olectra's order win, as its own letter has it; the
    caption adds who was awarded it (owner, 26 Dec 2026)."""
    if winner(text) != "Order win":
        return None  # a subsidiary's or an associate's, and the post says so
    ours = {word.lower() for word in re.findall(r"[A-Za-z]{3,}", company)} - _COMMON
    for match in _TOOK.finditer(re.sub(r"\s+", " ", text)):
        named = {word.lower() for word in re.findall(r"[A-Za-z]{3,}", match["who"])} - _COMMON
        if named and not named & ours:
            return match["who"].strip()
    return None


def winner(text: str) -> str:
    """The tag: who won, where the filing says it was not the company itself."""
    related = _RELATED.search(text)
    if not related or related["shared"]:
        return "Order win"
    who = related["who"].lower()
    return f"Order won by {'an' if who == 'associate' else 'a'} {who}"


def filing_stories(rows: list[dict[str, Any]], caps: dict[str, float], day: date, *, name_of: Callable[[str], str],
                   fetch: Callable[[str], Path], read_that_day: Callable[[date], int], limit: int = len(SLOTS),
                   sent: Callable[[str], bool] = lambda symbol: False) -> list[dict[str, Any]]:
    """The day's posts, best first, but for the companies already ``sent`` today. A filing that cannot be read or
    proved is passed over, never the rest with it."""
    stories: list[dict[str, Any]] = []
    for row in ranked(rows, caps, day):
        if len(stories) == limit:
            break
        if any(story["symbol"] == row["symbol"] for story in stories) or sent(row["symbol"]):
            continue
        try:
            found = proof(row, rows, fetch)
        except Exception as exc:  # noqa: BLE001 -- a document refused or damaged
            logger.warning("%s: %s not read: %s", row["symbol"], row["url"], exc)
            continue
        if not found:
            continue
        company = name_of(row["symbol"])
        stories.append(filing_story(row, found, company=company, read_that_day=read_that_day))
    return stories


def filing_story(row: dict[str, Any], found: dict[str, Any], *, company: str, read_that_day: Callable[[date], int]) -> dict[str, Any]:
    kind, filed = kind_of(row), found["filed"]
    when = f"{filed.day} {filed.strftime('%b %Y')}"
    due = due_month(found["text"], filed) if kind is ORDER else None
    awarded = someone_elses(found["text"], company) if kind is ORDER else None
    what = f"Buyback{_price(row, found['text'])}." if kind is BUYBACK else f"{words_of(row)}."
    return {
        "kind": "filing",
        "symbol": row["symbol"],
        "company": company,
        "amount": kind.headline(row),
        "event": kind.tag(row, found["text"]),
        **({"tone": "down"} if row["event"] in WORSE else {}),
        "proof": "Straight from the filing.",
        "source": {"url": found["url"], "page": found["page"]},
        "quote": found["quote"],
        "what": what,
        **({"due": f"Deliveries run to {due[0]}.", "months": due[1]} if due
           else {"count": f"1 of {read_that_day(filed)} filings that day."}),
        "note": f"Source: NSE filing, {when}. Not investment advice.",
        "caption": "\n\n".join([f"{company}: {kind.sentence(row, found['text'])}" + (f" It was awarded to {awarded}." if awarded else ""),
                                f"In the filing: “{quoted_words(found['quote'])}”",
                                f"Source: NSE filing, {when}. Not investment advice."]),
        "tags": [re.sub(r"[^A-Za-z0-9]", "", row["symbol"]), "NSE", "Nifty", "StockMarketIndia"],
    }
