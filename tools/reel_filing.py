"""The filings of the day: which ones a reel shows, and the words of each that prove it.

The pick is a rule, never a model (owner, 26 Dec 2026). Of what the ``LARGEST`` companies filed since the last
evening run it takes order wins, buybacks approved, credit ratings moved, approvals granted, capacity added and launches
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
from tools.reel_reading import Ask, checked_impact

logger = logging.getLogger(__name__)

LARGEST = 2000
LAUNCH_LARGEST = 1000    # a launch has no figure to weigh it by, and small companies announce the most of them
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
_ABBREVIATION = re.compile(r"(rs|cr|approx|no|nos|ltd|pvt|co|inr|m/s|mr|ms|dr|st|jr|sr|u\.s|inc)\.$", re.IGNORECASE)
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
#: A permit that opens something, by the words the site's line has for it, and the ones that are routine or paperwork.
_PERMIT = re.compile(r"\bapprov(?:al|als|ed)\b|\bclearance\b|\blicen[cs]e\b|\bMAs?\b|\bmarketing authori[sz]ations?\b|\bCEPs?\b|\bconsent to operate\b"
                     r"|\bNBFC certificate\b|\bregistration from SEBI\b", re.IGNORECASE)
_PAPERWORK = re.compile(r"renew|(?:trading|listing|in-principle) approval|\bRERA\b|\bMTN\b|programme|equity shares|reclassif|corporate agent|\bISO\b|inspection|\bEIR\b"
                        r"|empanel|free sale|scheme|merger|amalgamation|\bnotes?\b", re.IGNORECASE)
_REGULATOR = re.compile(r"\b(COFEPRIS|CDSCO|DCGI|EMA|MHRA|Health Canada|ANVISA|TGA|RBI|SEBI|IRDAI|CCI|BIS|PMDA|IFSCA|DGCA|AERB)\b")
_LAUNCHED = re.compile(r"\b(?:launch(?:ed|es)|unveil(?:ed|s))\b (?!of\b)", re.IGNORECASE)
#: A launch that is advertising, paperwork or a sale of securities, not something new the company sells.
_NOT_A_PRODUCT = re.compile(r"campaign|website|\boffers?\b|\bsale\b|report\b|\bissue\b|\bNCDs?\b|\bQIP\b|\bIPO\b|holidays|catalogue|results|collaboration|contest|to launch|themed"
                            r"|collectors?\b|collector's|edition|brand film|logo", re.IGNORECASE)
#: Where a filing's own words say it happened, for a post with no figure to look for.
_HAPPENED = re.compile(r"^(?:launch\w*|unveil\w*|introduc\w*|approv\w*|receiv\w*|grant\w*|obtain\w*|secur\w*|gets?|got|new)$", re.IGNORECASE)
_VERB = re.compile(r"^(?:Won|Secured|Received|Bagged|Got|Commissioned|Commenced|Started|Declared|Added|Expanded|Approved|Upgraded|Launched|Unveiled)\b")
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
_NEXT = {"We", "Dear", "This", "Pursuant", "Please", "Sir", "Sir/", "Madam", "The", "Ref", "Ref:", "Ref.:", "Kindly"}  # what follows a title with no full stop
_JOINING = {"and", "the", "for", "with", "from", "its", "into", "to", "of", "in", "a", "an", "on", "by", "at", "or", "as", "&"}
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
    place = {symbol: n for n, symbol in enumerate(sorted(caps, key=lambda symbol: -caps[symbol]))}
    until = datetime.combine(day, RUN_AT)
    after = until - timedelta(days=1)  # the run is every evening, weekends too (owner, 26 Dec 2026)
    known = [r for r in rows if r.get("event") in KINDS and place.get(r["symbol"], LARGEST) < kind_of(r).largest and kind_of(r).worth(r)]

    def share(row: dict[str, Any]) -> float:
        return (row.get("value") or 0) * 1e7 / caps[row["symbol"]] if kind_of(row).valued else 0.0

    def refiled(row: dict[str, Any]) -> bool:
        return any(other["symbol"] == row["symbol"] and other.get("value") and abs(other["value"] - row["value"]) <= 0.01 * row["value"]
                   and _filed(row) - timedelta(days=REFILED_DAYS) <= _filed(other) <= after for other in known)

    today = [r for r in known if after < _filed(r) <= until
             and (not kind_of(r).valued or (worth_telling(r["value"], caps[r["symbol"]]) and not refiled(r)))]
    today.sort(key=lambda r: (-share(r), kind_of(r) is LAUNCH, -caps[r["symbol"]], r["announced_at"]))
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


def _key(word: str) -> str:
    """A word as it is compared: small, without its marks or a trade mark's."""
    return re.sub(r"[^\w&+.-]", "", word.lower()).strip(".-_")


def _starts(words: list[str], at: int) -> tuple[int, bool]:
    """Where the sentence or title that ``words[at]`` stands in begins, and whether that is within a few words of it."""
    for first in range(at, max(-1, at - 9), -1):
        before = words[first - 1] if first else "."
        if (words[first][:1] in "“\"‘'" or before[-1:] in ":;?!”\"•–" or _key(before) in {"that", "titled", "sub", "subject", "release"}
                or (before.endswith(".") and not _ABBREVIATION.search(before))):
            return first, True
    return max(0, at - 5), False


def named_quote(words: list[str], line: str, name: str = "") -> tuple[int, list[str]] | None:
    """The filing's own sentence or title that says what ``line`` does, where there is no figure to look for: from its
    beginning, four lines at most, with half of the line's words in it and all of ``name``. With it, how well it fits."""
    told = {_key(word) for word in line.split() if len(_key(word)) > 1 and not _HAPPENED.match(_key(word))} - _COMMON - _JOINING
    must = {_key(word) for word in name.split()} - _JOINING
    best: tuple[int, list[str]] | None = None
    for at in (i for i, word in enumerate(words) if _HAPPENED.match(_key(word))):
        first, whole = _starts(words, at)
        last = first
        while last + 1 < min(len(words), first + 30):
            ends = words[last][-1:] in "”\"" or (words[last].endswith(".") and not _ABBREVIATION.search(words[last])) or words[last + 1] in _NEXT or (
                words[last + 1][:-1].isupper() and len(words[last + 1]) > 4 and words[last + 1].endswith(",") and not words[last].isupper())  # "MUMBAI,"
            if last >= at and ends:
                break
            last += 1
        said = [w.strip("“”\"") for w in words[first:last + 1]]
        lines = wrap(said)[:4]
        shown = " ".join(lines).split()
        cut = len(shown) < len(said)
        while cut and len(shown) > 3 and _key(shown[-1]) in _JOINING:
            shown.pop()  # never ends on "to" or "and"
        lines, held = wrap(shown), {_key(w) for w in shown}
        if any(len(each) > LINE for each in lines) or not must <= held or len(told) < 2 or len(held & told) < max(2, 0.5 * len(told)):
            continue
        score = 10 * len(held & told) + 5 * whole + (not cut)
        if best is None or score > best[0]:
            lines[0] = f"“{'' if whole else '…'}{lines[0].lstrip('‘')}"
            lines[-1] = lines[-1].rstrip(" .,;:’”•") + ("…”" if cut else "”")
            best = (score, lines)
    return best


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
    named: bool = False                                # proved by the filing's own sentence, not by a figure in it
    largest: int = LARGEST                             # of companies of this rank by market value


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
    tag=lambda row, text: "Tentative approval" if _tentative(row, text) else "Approval granted",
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
#: An approval that names no drug: a factory cleared, a licence granted, Sakar's marketing authorisations (29 Dec 2026).
PERMIT = Kind(
    "approval", named=True,
    worth=lambda row: bool(_PERMIT.search(words_of(row)) and not _PAPERWORK.search(words_of(row))),
    figures=lambda row, form="": lambda text: iter(()),
    headline=lambda row: _permit(words_of(row)),
    tag=lambda row, text: "Tentative approval" if _tentative(row, text) else "Approval granted",
    sentence=lambda row, text: f"{_lower(words_of(row))}.",
)
#: A launch, by its name: Coforge's product for insurers (29 Dec 2026). No figure is needed (owner, the same day).
LAUNCH = Kind(
    "launch", named=True, largest=LAUNCH_LARGEST,
    worth=lambda row: bool(_LAUNCHED.search(f"{words_of(row)} ") and not _NOT_A_PRODUCT.search(words_of(row))),
    figures=lambda row, form="": lambda text: iter(()),
    headline=lambda row: _launched(words_of(row)) or "New launch",
    tag=lambda row, text: "Launch" if _launched(words_of(row)) else f"Announced {_filed(row).day} {_filed(row).strftime('%b')}",
    sentence=lambda row, text: f"{_lower(words_of(row))}.",
)
#: The site's event -> its kind. An event not here is never posted.
KINDS = {"order_win": ORDER, "buyback": BUYBACK, "approval_granted": APPROVAL, "launch": LAUNCH, "capacity_added": CAPACITY, "capacity_expansion": CAPACITY,
         **dict.fromkeys(("rating_upgrade", "rating_downgrade", "outlook_raised", "outlook_lowered"), RATING)}
WORSE = {"rating_downgrade", "outlook_lowered"}


def kind_of(row: dict[str, Any]) -> Kind:
    """The kind of a filing whose event is in ``KINDS``: capacity whose line gives no MW or tonnes is told by its cost,
    and an approval that names no drug by the filing's own sentence."""
    kind = KINDS[row["event"]]
    if kind is APPROVAL and not APPROVAL.worth(row):
        return PERMIT
    return INVESTMENT if kind is CAPACITY and not capacity_of(words_of(row)) else kind


def _tentative(row: dict[str, Any], text: str) -> bool:
    """Whether the USFDA's approval waits on a patent. Alembic's letters on final ones count its tentative ones too."""
    if re.search("tentative", words_of(row), re.IGNORECASE):
        return True
    return bool(re.search(r"tentative(?:ly)? approv", text, re.IGNORECASE)) and not re.search(r"final approval (?:from|for|by|of)\b", text, re.IGNORECASE)


def _name(row: dict[str, Any]) -> str:
    """What a quote must name: the drug approved, or the thing launched."""
    kind, words = kind_of(row), words_of(row)
    return words.partition(" for ")[2].partition(" ")[0] if kind is APPROVAL else (kind is LAUNCH and _launched(words)) or ""


def _permit(words: str) -> str:
    regulator = _REGULATOR.search(words)
    what = "licence" if re.search(r"licen[cs]e", words, re.IGNORECASE) else "approval"
    if regulator:
        return f"{regulator[1]} {what}"
    if re.search(r"FDA\b", words) and not re.search("Maharashtra|state", words, re.IGNORECASE):
        return f"USFDA {what}"
    return "Green clearance" if re.search("environment", words, re.IGNORECASE) else f"New {what}s" if re.search(r"\bMAs\b|approvals", words) else f"New {what}"


def _launched(words: str) -> str | None:
    """The name of what was launched, where the line gives one short enough to lead a post: "Coforge Lexicon"."""
    after = _LAUNCHED.split(f"{words} ", maxsplit=1)[1]
    name = re.split(r",| (?:for|in|on|to|at|with|of|from|through|as|across|that|against) ", after)[0].strip(" '\"")
    return name if re.match(r"[A-Z](?!hase\b)", name) and len(name) <= 22 else None


# --- what it means for the company --------------------------------------------
@dataclass(frozen=True)
class Size:
    """The company beside its news: its market value in rupees, and the sales of its last four filed quarters."""

    cap: float | None = None
    sales: float | None = None


#: SEBI's form asks what an approval means to the company; its answer, and what a launch says it is for.
_RELEVANCE = re.compile(r"impact ?/ ?relevance of such approval ?/ ?licen[cs]e to the listed entity[:.]?\s*(.{20,400})", re.IGNORECASE)
_ENABLES = re.compile(r"\b(?:enables?|allows?|permits?|authori[sz]es?|authori[sz]ing|enabling|allowing) (?:the Company|it|us|[A-Z]\w+) to ([a-z][^.;]*)")
_AIM = re.compile(r"\bto ((?:help|address|accelerate|revive|bring|support|enable|offer|scale|modernis?z?e|transform|simplify|reduce|improve|protect|connect|treat|speed|cut|power"
                  r"|make|give|strengthen|meet|solve|tackle|boost|expand)\b[^.”\";:|•]{8,120})", re.IGNORECASE)
#: What a title says the news does: "Airtel launches virtual IPTV service, eliminating the need for a set-top box".
_DOES = {"eliminating": "removes", "adding": "adds", "marking": "marks", "expanding": "expands", "offering": "offers", "bringing": "brings", "giving": "gives",
         "making": "makes", "enabling": "enables", "strengthening": "strengthens", "opening": "opens", "opens": "opens", "expands": "expands", "strengthens": "strengthens"}
_DOING = re.compile(rf"\b({'|'.join(_DOES)}) (?!(?:that|which|is|are|was|to|from|for|and|in|of|on|by|with)\b)([^.”\";:|•]{{8,120}})", re.IGNORECASE)
_HOMES = re.compile(r"\b(?:GDV|gross development value)\b", re.IGNORECASE)
_DRUG_SALES = re.compile(r"(?:annual sales|market size)[^.$]{0,30}?(?:US ?\$|USD|\$) ?([\d,]+(?:\.\d+)?) ?(million|billion)", re.IGNORECASE)
#: Praise, not a fact: "marks a significant step towards", "opens up significant growth opportunities".
_PRAISE = re.compile(r"significant|strategic|leading|leader|pioneer|world-class|milestone|step (?:towards|forward)|growth|opportunit|\bbest\b|journey|commitment|vision|unparallel|unmatched|strong"
                     r"|new era|trusted|seamless|next level|shareholder|value creation", re.IGNORECASE)
_PLACES = {"India", "Indian", "India's", "Africa", "African", "Europe", "European", "Asia", "Mexico", "Japan", "America", "American", "Middle", "East", "UK", "Germany", "Canada"}
IMPACT = 84  # characters a reel can show, without the line under it


def _short(words: str) -> str | None:
    """The words up to the limit, ended where a clause does; None when no clause ends soon enough."""
    words = re.sub(r"\s+", " ", words).strip(" ,.-–‘’'")
    if _PRAISE.search(words):
        return None
    if len(words) <= IMPACT - 14:
        return words or None
    ends = [m.start() for m in re.finditer(r", | (?:while|which|including|thereby) ", words) if 20 <= m.start() <= IMPACT - 14]
    return words[:ends[-1]].rstrip(" ,") if ends else None


def _plain_case(words: str, text: str, line: str) -> str:
    """A Title Case phrase as a sentence has it: a word is small where the filing also writes it small, and stays as it
    is in a place's name or one the site's line has. Empty when a word is left that could be either."""
    each = words.split()
    if sum(w[:1].isupper() for w in each[:6]) < 0.5 * len(each[:6]):
        return words
    kept = {w.strip(",.") for w in line.split()} | _PLACES
    plain = [w.lower() if w[:1].isupper() and w[1:].strip("'’,").islower() and w.strip(",") not in kept
             and re.search(rf"(?<![\w-]){re.escape(w.lower().strip(chr(39) + '’,'))}\b", text) else w for w in each]
    unsure = any(w[:1].isupper() and w[1:].strip("'’,").islower() and w.strip(",") not in kept for w in plain)
    return "" if unsure else " ".join(plain)


def _of_sales(what_is: str, value: float, size: Size) -> str | None:
    """A sum in crore beside the company's sales of a year, or beside its market value where none are filed."""
    base, what = (size.sales, "its yearly sales") if size.sales else (size.cap, "its market value")
    if not base:
        return None
    share = 100 * value * 1e7 / base
    if share >= 150:
        return f"{what_is} is {_rounded(share / 100, 1):g} times {what}."
    return f"{what_is} is {_rounded(share, 0 if share >= 10 else 1):g}% of {what}." if share >= 0.1 else None


def _drug_impact(row: dict[str, Any], text: str) -> str | None:
    """The size of the market an American approval opens, as the company's letter gives it, or that it is open."""
    if "FDA" not in words_of(row):
        return None
    sold = _DRUG_SALES.search(text)
    if sold:
        million = float(sold[1].replace(",", "")) * (1000 if sold[2].lower() == "billion" else 1)
        return f"A ${_rounded(million / 1000, 1):g} billion US market." if million >= 1000 else f"A ${_rounded(million, 0):g} million US market."
    return "US sales wait for patents." if _tentative(row, text) else "It can now be sold in the US."


def _said_impact(text: str) -> str | None:
    """What an approval lets the company do, in the filing's own words."""
    answer = _RELEVANCE.search(text)
    enabled = _ENABLES.search(answer[1] if answer else text)
    said = enabled and _short(enabled[1])
    return f"It can now {said}." if said else None


def _aim(row: dict[str, Any], text: str) -> str | None:
    """What a launch or an approval is for, from the filing's title or first sentence on it. It is the company's own
    claim, and what it hopes for is told as an aim."""
    named = {_key(w) for w in words_of(row).split() if len(_key(w)) > 2} - _COMMON - _JOINING
    for start in (m.end() for m in re.finditer(r"\b(?:launch|unveil|introduc|approv|receiv)\w*", text, re.IGNORECASE)):
        title = re.split(r"[.”\"](?:\s|$)|’ (?=[a-z])", text[start:start + 260])[0]
        if len({_key(w) for w in title.split()} & named) < min(2, len(named)):
            continue  # another launch, or the company's boilerplate
        aim, does = _AIM.search(title), _DOING.search(title)
        if aim and (said := _plain_case(_short(aim[1]) or "", text, words_of(row))):
            return f"It aims to {said[:1].lower()}{said[1:]}."
        if does and (said := _plain_case(_short(does[2]) or "", text, words_of(row))):
            return f"It {_DOES[does[1].lower()]} {said}."
    return None


def impact(row: dict[str, Any], text: str, size: Size) -> str | None:
    """What the news means for the company, by a rule and from what is filed: never an opinion of the share."""
    kind, text = kind_of(row), re.sub(r"\s+", " ", text)
    if kind is BUYBACK:
        share = re.search(r"\(([\d.]+)% of market cap\)", row["title"])  # as the site gives it, at the price of its day
        return f"Up to {float(share[1]):g}% of the company." if share else None
    if kind.valued:
        return _of_sales("The order" if kind is ORDER else "The cost", row["value"], size)
    said = {RATING.name: lambda: {"rating_upgrade": "Its loans can get cheaper.", "rating_downgrade": "Its loans can cost more.",
                                  "outlook_raised": "An upgrade may follow.", "outlook_lowered": "A downgrade may follow."}[row["event"]],
            APPROVAL.name: lambda: _drug_impact(row, text) or _said_impact(text) or _aim(row, text),
            LAUNCH.name: lambda: f"Homes worth {_amount(row)} to sell." if row.get("value") and _HOMES.search(text) else _aim(row, text)}.get(kind.name, lambda: None)()
    if said or not size.sales:
        return said
    return f"The company sells ₹{_grouped(size.sales / 1e7)} cr a year."


def _rounded(number: float, places: int) -> float:
    from screener.numeric import round_half_up  # pandas, which the jobs that narrate and post do not install

    return round_half_up(number, places)


def _grouped(number: float) -> str:
    from tools.reel_data import grouped

    return grouped(number)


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
def proof(row: dict[str, Any], rows: Iterable[dict[str, Any]], fetch: Callable[[str], Path], ask: Ask | None = None) -> dict[str, Any] | None:
    """The document, page and words that state what the post says. NSE's own form has no page to show, so
    the letter the company filed with it is looked for. Where no rule finds the words of a filing with no figure,
    ``ask`` (the model, ``tools.reel_reading``) names them, and they must stand on a page all the same."""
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
            reply: dict[str, Any] = {}

            def shown(number: int, lines: list[str], pages: list = pages, document: Any = document) -> bool:
                size, words = document[number].rect, pages[number]
                try:
                    page_window(words, find_words(words, quoted_words(lines)), size.width, size.height)
                except ValueError:  # not on the page, or under a signature
                    return False
                return size.height > size.width

            for number, words in enumerate(pages):
                size = document[number].rect
                said = [w[4] for w in words]
                if size.height <= size.width:
                    continue
                found = named_quote(said, words_of(row), _name(row)) if kind.named or kind is APPROVAL else None
                found = found or (None if kind.named else amount_quote(said, figures, kind.never))
                if found and (not best or found[0] > best[0]) and shown(number, found[1]):
                    best = (found[0], number, found[1])
            if not best and kind.named and ask:
                reply = ask(words_of(row), text)
                lines = quote_lines(reply.get("quote") or "", words_of(row))
                best = next(((0, number, lines) for number in range(len(pages)) if lines and shown(number, lines)), None)
            if best:
                return {"reply": reply, "url": letter["url"], "filed": _filed(letter).date(), "page": best[1], "quote": best[2], "text": f"{text} {form}"}
    return None


def quote_lines(sentence: str, line: str) -> list[str]:
    """The part of a filing's sentence that says what ``line`` does, as the reel shows it: four lines at most, from
    where most of the line's words follow. Empty when it has fewer than two of them: another sentence, not the news."""
    words, told = sentence.split(), {_key(word) for word in line.split() if len(_key(word)) > 2} - _COMMON - _JOINING

    def at(first: int) -> list[str]:
        return " ".join(wrap(words[first:])[:4]).split()

    first = max(range(len(words)), key=lambda n: (len({_key(w) for w in at(n)} & told), -n), default=0)
    shown = at(first)
    if len({_key(w) for w in shown} & told) < 2:
        return []
    cut = first + len(shown) < len(words)
    while cut and len(shown) > 3 and _key(shown[-1]) in _JOINING:
        shown.pop()
    lines = wrap([w.strip("“”\"") for w in shown])
    if any(len(each) > LINE for each in lines):
        return []
    lines[0] = f"“{'…' if first else ''}{lines[0]}"
    lines[-1] = lines[-1].rstrip(" .,;:’”•") + ("…”" if cut else "”")
    return lines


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


def _read_impact(row: dict[str, Any], found: dict[str, Any], ask: Ask | None) -> str | None:
    """What the model read the news to mean, where no rule could say and its words pass every check. Never of an order,
    a buyback or a rating, whose meaning is worked out."""
    kind = kind_of(row)
    if not ask or not (kind.named or kind in (APPROVAL, CAPACITY)):
        return None
    reply = found.get("reply") or ask(words_of(row), found["text"])
    said, why = checked_impact(reply, found["text"], words_of(row))
    if reply:
        logger.info("%s: the model says %r%s", row["symbol"], reply.get("impact"), f", refused: {why}" if why else "")
    return said


class NoneOpened(RuntimeError):
    """Filings were waiting and not one could be opened: NSE refused a runner all five of the day's (29 Dec 2026)."""


def filing_stories(rows: list[dict[str, Any]], caps: dict[str, float], day: date, *, name_of: Callable[[str], str],
                   fetch: Callable[[str], Path], read_that_day: Callable[[date], int], limit: int = len(SLOTS),
                   sent: Callable[[str], bool] = lambda symbol: False, sales: Callable[[str], float | None] = lambda symbol: None,
                   ask: Ask | None = None) -> list[dict[str, Any]]:
    """The day's posts, best first, but for the companies already ``sent`` today. A filing that cannot be read or
    proved is passed over, never the rest with it; when not one could be opened, ``NoneOpened``."""
    stories: list[dict[str, Any]] = []
    refused, opened = [], False
    for row in ranked(rows, caps, day):
        if len(stories) == limit:
            break
        if any(story["symbol"] == row["symbol"] for story in stories) or sent(row["symbol"]):
            continue
        try:
            found = proof(row, rows, fetch, ask)
        except Exception as exc:  # noqa: BLE001 -- a document refused or damaged
            logger.warning("%s: %s not read: %s", row["symbol"], row["url"], exc)
            refused.append(row["symbol"])
            continue
        opened = True
        if not found:
            continue
        company = name_of(row["symbol"])
        stories.append(filing_story(row, found, company=company, read_that_day=read_that_day,
                                    size=Size(caps.get(row["symbol"]), sales(row["symbol"])), ask=ask))
    if refused and not opened:
        raise NoneOpened(f"{len(refused)} filings waiting and none could be opened: {', '.join(refused)}")
    return stories


def filing_story(row: dict[str, Any], found: dict[str, Any], *, company: str, read_that_day: Callable[[date], int],
                 size: Size = Size(), ask: Ask | None = None) -> dict[str, Any]:  # noqa: B008 -- frozen
    kind, filed = kind_of(row), found["filed"]
    when = f"{filed.day} {filed.strftime('%b %Y')}"
    due = due_month(found["text"], filed) if kind is ORDER else None
    awarded = someone_elses(found["text"], company) if kind is ORDER else None
    means = impact(row, found["text"], Size()) or _read_impact(row, found, ask) or impact(row, found["text"], size)
    what = f"Buyback{_price(row, found['text'])}." if kind is BUYBACK else f"{words_of(row)}."
    return {
        "kind": "filing",
        "symbol": row["symbol"],
        "company": company,
        "amount": kind.headline(row),
        "event": kind.tag(row, found["text"]),
        **({"tone": "down"} if row["event"] in WORSE else {}),
        "type": kind.name,
        **({"impact": means} if means else {}),
        "source": {"url": found["url"], "page": found["page"]},
        "quote": found["quote"],
        "what": what,
        **({"due": f"Deliveries run to {due[0]}.", "months": due[1]} if due
           else {} if means else {"count": f"1 of {read_that_day(filed)} filings that day."}),
        "note": f"Source: NSE filing, {when}. Not investment advice.",
        "caption": "\n\n".join([f"{company}: {kind.sentence(row, found['text'])}" + (f" It was awarded to {awarded}." if awarded else ""),
                                *([means] if means else []),
                                f"In the filing: “{quoted_words(found['quote'])}”",
                                f"Source: NSE filing, {when}. Not investment advice."]),
        "tags": [re.sub(r"[^A-Za-z0-9]", "", row["symbol"]), "NSE", "Nifty", "StockMarketIndia"],
    }
