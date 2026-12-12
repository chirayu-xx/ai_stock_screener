"""What an exchange announcement is about, and what a stock's recent ones add up to.

The one owner of an announcement's category. Callers: ``workers.announcements``
(stores each NSE announcement with its reading), the screener's announcement
evidence (which reads those rows) and the backtest (``backtest.announcements``),
which classify with the same function so what is scored live is what was tested.

A reading comes from two fields every NSE announcement carries, in the API and
in the archive's feed alike: the subject the company chose (``desc``) and the
exchange's one-line summary (``attchmntText``). The PDF is not read: eight years
of history cannot be, and a rule the backtest did not see is not tested. Since
2023 SEBI's subjects name most material events ("Bagging/Receiving of
orders/contracts"); before that most sat under "Updates" or "Press Release",
so a generic subject is read from the summary text.

``direction`` is +1, -1 or 0; ``weight`` how much one such event moves a stock's
signal. Only a direction a filing states counts (an order won, a downgrade, an
auditor resigning); a results filing or a dividend is shown but not scored here,
since results are scored elsewhere and a dividend is routine.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

#: Bump when a rule changes; stored rows carry the version that read them.
CLASSIFIER_VERSION = 1

#: (id, label), in the order the dashboard shows them.
CATEGORIES = (
    ("orders", "Orders"),
    ("capacity", "Capacity"),
    ("approvals", "Approvals & launches"),
    ("deals", "M&A"),
    ("tie_ups", "Tie-ups"),
    ("fund_raise", "Fund raise"),
    ("payouts", "Dividend & buyback"),
    ("results", "Results"),
    ("calls", "Calls & meets"),
    ("rating", "Credit rating"),
    ("management", "Management"),
    ("pledge", "Pledge"),
    ("insider", "Insider & promoter"),
    ("legal", "Legal & regulatory"),
    ("disruption", "Disruption"),
    ("governance", "Governance"),
    ("other", "Other"),
    ("routine", "Routine"),
)
CATEGORY_IDS = tuple(category for category, _ in CATEGORIES)
#: Not stored: filings that say nothing about the business.
NOT_STORED = frozenset({"routine"})


@dataclass(frozen=True)
class Reading:
    category: str
    direction: int = 0
    weight: float = 0.0
    amount_cr: float | None = None


# --- subjects ------------------------------------------------------------
# The subject decides where it is specific. A generic subject falls to the text rules.
_SUBJECT_CATEGORY = {
    "bagging/receiving of orders/contracts": "orders",
    "award of order/receipt of order": "orders",
    "awarding of order(s)/contract(s)": "orders",
    "agreements": "tie_ups",
    "incorporation": "deals",
    "closure of operations": "disruption",
    "granting/withdrawal/surrender/cancellation/suspension of key licenses/ regulatory approvals": "approvals",
    "capacity addition": "capacity",
    "commencement of commercial production/operations": "capacity",
    "arrangements for strategic, technical, manufacturing, or marketing tie up": "tie_ups",
    "memorandum of understanding/agreements": "tie_ups",
    "acquisition": "deals",
    "amalgamation/merger": "deals",
    "scheme of arrangement": "deals",
    "sale or disposal": "deals",
    "diversification/disinvestment": "deals",
    "open offer": "deals",
    "public announcement-open offer": "deals",
    "post offer public announcement": "deals",
    "delisting": "deals",
    "voluntary delisting": "deals",
    "public announcement - delisting": "deals",
    "public notice - compulsory delisting": "governance",
    "issue of securities": "fund_raise",
    "allotment of securities": "fund_raise",
    "preferential issue": "fund_raise",
    "qualified institutional placement": "fund_raise",
    "rights issue": "fund_raise",
    "raising of funds": "fund_raise",
    "fund raising": "fund_raise",
    "dividend": "payouts",
    "dividend updates": "payouts",
    "buyback": "payouts",
    "public announcement - buyback of shares": "payouts",
    "bonus": "payouts",
    "stock split": "payouts",
    "financial result updates": "results",
    "financial results updates": "results",
    "publish audited results": "results",
    "board meeting intimation": "results",
    "integrated filing- financial": "results",
    "integrated filing - financial": "results",
    "analysts/institutional investor meet/con. call updates": "calls",
    "investor presentation": "calls",
    "investor meet": "calls",
    "credit rating": "rating",
    "credit rating- revision": "rating",
    "credit rating- others": "rating",
    "resignation": "management",
    "resignation of director/kmp/smp": "management",
    "cessation": "management",
    "change in director(s)": "management",
    "change in management": "management",
    "change in company secretary/compliance officer": "management",
    "change in key managerial personnel": "management",
    "appointment": "management",
    "reappointment": "management",
    "retirement": "management",
    "demise": "management",
    "change in auditors": "management",  # rotation; a resignation is caught first as governance
    "disclosure under sebi takeover regulations": "insider",
    "disc. under reg.30 of sebi (sast) reg.2011": "insider",
    "disclosure under sebi (pit) reg 2015": "insider",
    "insider trading": "insider",
    "offer for sale": "insider",
    "offer for sale-stock exchange mechanism": "insider",
    "action(s) taken or orders passed": "legal",
    "action(s) initiated or orders passed": "legal",
    "pendency of litigation(s)/dispute(s) or the outcome impacting the company": "legal",
    "litigation(s)/dispute(s)": "legal",
    "strikes/lockouts/disturbances": "disruption",
    "defaults on payment of interest/principal": "governance",
    "corporate insolvency resolution process": "governance",
    "reasons for delayed/non-submission of financial results": "governance",
    "suspension of trading": "governance",
    "fraud/default/arrest": "governance",
    "statement on impact of audit qualifications": "governance",
}
_ROUTINE_SUBJECT = re.compile(
    r"trading window|newspaper|share certificate|registrar|certificate under|regulation 74|address change|"
    r"code of conduct|investor complaints|compliance certificate|related party|statement of deviation|"
    r"monitoring agency|corrigendum|addendum|esop|esos|esps|interest rates updates|redemption|record date|"
    r"book closure|date of payment|agm|annual general meeting|shareholders meeting|postal ballot|e-voting|"
    r"committee meeting|price movement|spurt in volume|clarification|news verification|limited review|"
    r"option to submit|submission of standalone|unmodified opinion|name change|name and symbol|"
    r"amendment to aoa|authorised capital|trading plan|extinguishment|board meeting (adjourned|postponed|cancelled)|"
    r"auditor'?s report|loss of share|options to purchase securities|structural digital database|rumou?r verification|"
    r"integrated filing- governance|compliance report|utilisation of funds|duplicate share",
    re.IGNORECASE,
)
_ROUTINE_TEXT = re.compile(
    r"regulation\s*74\s*\(5\)|regulation\s*57|57\s*\(1\)|payment of (monthly )?interest|interest (and|&) principal|"
    r"newspaper|news paper|share certificate|duplicate share|transaction in own shares|regulation\s*47|"
    r"trading window|investor complaints|related party transactions|regulation\s*23\s*\(9\)|"
    r"regulation\s*7\s*\(2\)|annual general meeting|e-voting|postal ballot|book closure|record date",
    re.IGNORECASE,
)
# A company's name heads every summary: "X Limited has informed the Exchange about ...".
_PREFIX = re.compile(r"^.*?has (?:informed|submitted to) the exchange\s*(?:about|regarding|that|of)?\s*", re.IGNORECASE | re.DOTALL)

# --- text rules for a generic subject, first match wins --------------------
_GOVERNANCE = re.compile(
    r"resign\w*\s+(?:of\s+)?(?:the\s+)?(?:joint\s+)?(?:statutory|secretarial|internal)?\s*auditors?|auditors?\s+(?:has|have)\s+resigned|"
    r"default\w*\s+(?:in|on)\s+(?:the\s+)?(?:re)?payment|forensic audit|\bfraud\b|insolvency resolution|admitted.{0,40}(?:nclt|insolvency)|"
    r"delay(?:ed)? in (?:submission|declaration) of (?:the )?financial results|suspension of trading",
    re.IGNORECASE,
)
_RATING = re.compile(r"credit rating|\brating(?:s)? (?:action|outlook|agency)|\b(?:crisil|icra|care|india ratings|brickwork|acuite|infomerics)\b.{0,60}\brat", re.IGNORECASE)
_PLEDGE = re.compile(r"pledg|encumbranc", re.IGNORECASE)
_LEGAL = re.compile(
    r"warning letter|import alert|form\s*483|\b483\b|observations?\b|show cause|penalt|tax demand|demand (?:notice|order)|"
    r"assessment order|adjudicat|arbitra|\bcourt\b|tribunal|\bnclat\b|\bsebi order|\brbi\b.{0,30}(?:penalt|order)|"
    r"income tax (?:search|survey|department)|\bsearch\b.{0,30}(?:income tax|operation)|\braid\b|\bgst\b.{0,40}(?:order|demand|notice)",
    re.IGNORECASE,
)
_APPROVAL = re.compile(
    r"\b(?:usfda|fda|dcgi|ema|anda|nda)\b.{0,60}approv|approv\w*.{0,40}\b(?:usfda|fda|anda|dcgi)\b|final approval|tentative approval|"
    r"\blaunch(?:es|ed)?\b|\bpatent\b",
    re.IGNORECASE,
)
_ORDER = re.compile(
    r"(?:bag(?:s|ged)?|receiv\w*|secur\w*|won|wins|award\w*|bag)\b.{0,50}\b(?:orders?|contracts?|lo[ai]s?|letters? of (?:award|acceptance|intent)|work orders?)\b|"
    r"\b(?:orders?|contracts?)\b.{0,30}\b(?:worth|valued at|valuing|aggregating|amounting|of (?:rs|inr|₹|usd))|"
    r"letters? of (?:award|acceptance)|\bl\.?o\.?a\.?\b|lowest bidder|\bl-?1 bidder",
    re.IGNORECASE,
)
_DELAY = re.compile(r"\bdelay|postpone|defer", re.IGNORECASE)
_RESUMPTION = re.compile(r"resum\w* (?:of )?(?:commercial )?(?:production|operations?)|restart\w*", re.IGNORECASE)
_DISRUPTION = re.compile(
    r"\bfire\b|explosion|blast|accident|flood|cyclone|earthquake|\bstrike\b|lock-?out|shut ?down|"
    r"suspension of (?:production|operations?|manufacturing)|disruption|gas leak|plant (?:closure|closed)",
    re.IGNORECASE,
)
_CAPACITY = re.compile(
    r"commencement of (?:commercial )?(?:production|operations?)|commission(?:ed|ing)|"
    r"capacity (?:addition|expansion|enhancement|increase)|expansion (?:project|plan)|new (?:plant|facility|unit|line)|"
    r"greenfield|brownfield|\bcapex\b|capital expenditure",
    re.IGNORECASE,
)
_DEAL = re.compile(r"acqui|amalgamat|merger|demerger|scheme of arrangement|takeover|open offer|divest|slump sale|stake sale|delist", re.IGNORECASE)
_FUND = re.compile(r"\bqip\b|qualified institution|preferential (?:issue|allotment)|rights issue|fund ?rais|raising of funds|convertible warrants", re.IGNORECASE)
_BUYBACK = re.compile(r"buy-?\s?back", re.IGNORECASE)
_BONUS_SPLIT = re.compile(r"\bbonus\b|stock split|split of (?:equity )?shares|sub-?division", re.IGNORECASE)
_DIVIDEND = re.compile(r"dividend", re.IGNORECASE)
# What follows a buyback or bonus already decided: counted once, at the decision.
_FOLLOW_UP = re.compile(
    r"\bpost\b|\bclosure|completion|withdraw|allotment|record date|letter of offer|shareholders'? (?:resolution|approval)|"
    r"extinguish|credit of|listing of|tender",
    re.IGNORECASE,
)
_TIE_UP = re.compile(r"memorandum of understanding|\bmou\b|partnership|collaborat|joint venture|tie[- ]up|strategic alliance", re.IGNORECASE)
_RESULTS = re.compile(r"financial results?|results for the (?:quarter|year|half)", re.IGNORECASE)
_CALLS = re.compile(r"con\.? ?call|conference call|earnings call|investor (?:meet|presentation|conference)|analyst meet|transcript", re.IGNORECASE)
_MANAGEMENT = re.compile(r"resign|appoint|cessation|retire|demise|change in (?:director|management|kmp)", re.IGNORECASE)
_INSIDER = re.compile(r"regulation 29|regulation 31|sast|insider trading|\bpit\b", re.IGNORECASE)

# --- direction ------------------------------------------------------------
_SENIOR = re.compile(
    r"\bceo\b|chief executive|managing director|\bm\.?d\.?\b|\bcfo\b|chief financial|whole[- ]?time director|"
    r"executive director|independent director|chairman|\bcoo\b|chief operating",
    re.IGNORECASE,
)
_FAVOURABLE = re.compile(
    r"in favou?r of (?:the )?company|in (?:its|our|their) favou?r|quash|set aside|zero observation|no observations?|"
    r"nil observation|\beir\b|establishment inspection report|voluntary action indicated|\bvai\b|"
    r"closure of (?:the )?(?:warning letter|import alert)|lifted|withdrawn|\b(?:wins?|won|receives?|received)\b.{0,40}\baward\b",
    re.IGNORECASE,
)
_SEVERE_REGULATOR = re.compile(r"warning letter|import alert|official action indicated|\boai\b", re.IGNORECASE)
_ADVERSE = re.compile(
    r"penalt|demand|show cause|form\s*483|observations?|search|survey|raid|attach|freez|debar|restrain|\bban\b|suspen|"
    r"\bfine\b|levied|impos",
    re.IGNORECASE,
)

#: How far one event of each kind moves a stock's signal; 0 is shown, not scored.
WEIGHTS = {
    "order": 1.0,
    "capacity": 0.75,
    "resumption": 0.5,
    "approval": 0.5,
    "buyback": 1.0,
    "bonus_split": 0.75,
    "open_offer": 0.5,
    "rating_change": 0.75,
    "rating_outlook": 0.5,
    "rating_downgrade": 1.0,
    "senior_exit": 0.5,
    "pledge_created": 0.5,
    "pledge_invoked": 1.0,
    "pledge_released": 0.5,
    "legal_adverse": 0.5,
    "legal_severe": 1.0,
    "legal_favourable": 0.5,
    "disruption": 1.0,
    "governance": 1.0,
}

# --- amounts --------------------------------------------------------------
_AMOUNT = re.compile(
    r"(?:rs\.?|inr|₹|rupees)\s*([\d,]+(?:\.\d+)?)\s*(crores?|cr\.?|lakhs?|lacs?|million|mn\.?|billion|bn\.?)?(?![a-z])",
    re.IGNORECASE,
)
_UNIT_CRORE = {"cr": 1.0, "lakh": 0.01, "lac": 0.01, "million": 0.1, "mn": 0.1, "billion": 100.0, "bn": 100.0}


def amount_crore(text: str) -> float | None:
    """The largest rupee amount the text states, in crore; None when it states none.

    A figure with no unit is taken as rupees only when it is big enough to be one
    (a lakh or more): "Rs. 4.66" alone is not an amount. Other currencies are left out.
    """
    best = None
    for match in _AMOUNT.finditer(text or ""):
        try:
            value = float(match.group(1).replace(",", ""))
        except ValueError:
            continue
        unit = (match.group(2) or "").lower().rstrip(".")
        if unit:
            crore = value * next((factor for key, factor in _UNIT_CRORE.items() if unit.startswith(key)), 0.0)
        else:
            crore = value / 1e7 if value >= 1e5 else 0.0
        if crore > 0 and (best is None or crore > best):
            best = crore
    return best


def summary_text(record: dict[str, Any]) -> str:
    """The exchange's one-line summary without the company's name in front."""
    text = re.sub(r"\s+", " ", str(record.get("attchmntText") or "")).strip().strip("'\"").strip()
    return _PREFIX.sub("", text, count=1).strip().strip("'\"").strip()


def _category(subject: str, text: str) -> str:
    """Where an announcement belongs, before its direction is read."""
    both = f"{subject} {text}"
    # A governance red flag wins whatever subject it was filed under.
    if _GOVERNANCE.search(both):
        return "governance"
    if subject in _SUBJECT_CATEGORY:
        category = _SUBJECT_CATEGORY[subject]
        if category == "insider" and _PLEDGE.search(both):
            return "pledge"
        return category
    if _ROUTINE_SUBJECT.search(subject) or _ROUTINE_TEXT.search(text):
        return "routine"
    for category, pattern in (
        ("rating", _RATING),
        ("pledge", _PLEDGE),
        ("legal", _LEGAL),
        ("approvals", _APPROVAL),
        ("orders", _ORDER),
        ("capacity", _RESUMPTION),
        ("disruption", _DISRUPTION),
        ("capacity", _CAPACITY),
        ("deals", _DEAL),
        ("fund_raise", _FUND),
        ("payouts", _BUYBACK),
        ("payouts", _BONUS_SPLIT),
        ("payouts", _DIVIDEND),
        ("tie_ups", _TIE_UP),
        ("calls", _CALLS),
        ("management", _MANAGEMENT),
        ("insider", _INSIDER),
        ("results", _RESULTS),
    ):
        if pattern.search(both):
            return category
    return "results" if subject.startswith("outcome of board meeting") else "other"


def _direction(category: str, subject: str, text: str) -> tuple[int, float]:
    both = f"{subject} {text}"
    if category == "orders":
        return 1, WEIGHTS["order"]
    if category == "capacity":
        if _DELAY.search(both):
            return 0, 0.0
        return 1, WEIGHTS["resumption" if _RESUMPTION.search(both) else "capacity"]
    if category == "approvals":
        # SEBI's subject names grant and withdrawal alike: only the summary says which,
        # and a summary that repeats the subject says neither.
        if not text or text.lower() == subject:
            return 0, 0.0
        if re.search(r"withdraw|surrender|cancell|suspen|revok", text, re.IGNORECASE):
            return -1, WEIGHTS["approval"]
        return 1, WEIGHTS["approval"]
    if category == "disruption":
        return -1, WEIGHTS["disruption"]
    if category == "governance":
        return -1, WEIGHTS["governance"]
    if category == "payouts":
        if _FOLLOW_UP.search(both):
            return 0, 0.0
        if _BUYBACK.search(both):
            return 1, WEIGHTS["buyback"]
        if _BONUS_SPLIT.search(both):
            return 1, WEIGHTS["bonus_split"]
        return 0, 0.0
    if category == "deals":
        if _FOLLOW_UP.search(both):
            return 0, 0.0
        if re.search(r"open offer|voluntary delist", both, re.IGNORECASE) and not re.search(r"post offer", both, re.IGNORECASE):
            return 1, WEIGHTS["open_offer"]
        return 0, 0.0
    if category == "rating":
        return _rating_direction(both)
    if category == "pledge":
        if re.search(r"invo(?:k|cation)", both, re.IGNORECASE):
            return -1, WEIGHTS["pledge_invoked"]
        if re.search(r"reasons? for (?:the )?encumbrance", both, re.IGNORECASE):
            return 0, 0.0
        if re.search(r"\breleas|revo(?:k|cation)|unpledg|\bclos(?:ure|ed)\b", both, re.IGNORECASE):
            return 1, WEIGHTS["pledge_released"]
        return -1, WEIGHTS["pledge_created"]
    if category == "legal":
        if _FAVOURABLE.search(both):
            return 1, WEIGHTS["legal_favourable"]
        if _SEVERE_REGULATOR.search(both):
            return -1, WEIGHTS["legal_severe"]
        if _ADVERSE.search(both):
            return -1, WEIGHTS["legal_adverse"]
        return 0, 0.0
    if category == "management":
        exit_ = re.search(r"resign|step(?:ped|s)? down", both, re.IGNORECASE)
        if exit_ and _SENIOR.search(both) and not re.search(r"auditor", both, re.IGNORECASE):
            return -1, WEIGHTS["senior_exit"]
        return 0, 0.0
    return 0, 0.0


def _rating_direction(text: str) -> tuple[int, float]:
    if re.search(r"upgrad", text, re.IGNORECASE):
        return 1, WEIGHTS["rating_change"]
    if re.search(r"downgrad", text, re.IGNORECASE):
        return -1, WEIGHTS["rating_downgrade"]
    moved = re.search(r"\bto\s+['\"]?(positive|negative)\b", text, re.IGNORECASE)
    if moved:
        return (1 if moved.group(1).lower() == "positive" else -1), WEIGHTS["rating_outlook"]
    if re.search(r"(?:watch|implications?)\b.{0,20}negative|negative (?:implications?|watch|outlook)", text, re.IGNORECASE):
        return -1, WEIGHTS["rating_outlook"]
    if re.search(r"(?:watch|implications?)\b.{0,20}positive|positive (?:implications?|watch|outlook)", text, re.IGNORECASE):
        return 1, WEIGHTS["rating_outlook"]
    return 0, 0.0


def classify(record: dict[str, Any]) -> Reading:
    """An NSE announcement record (API or archive feed shape) read into category, direction and weight."""
    subject = re.sub(r"\s+", " ", str(record.get("desc") or "")).strip().lower()
    text = summary_text(record)
    category = _category(subject, text)
    direction, weight = _direction(category, subject, text)
    return Reading(category, direction, weight, amount_crore(text))


# --- a stock's signal -----------------------------------------------------
#: Events read for a stock's signal, and how fast one fades.
WINDOW_DAYS = 90
HALF_LIFE_DAYS = 30
#: Pseudo-weight of "nothing happened" every stock starts with: one order alone reads +0.5, not +1.
PRIOR_WEIGHT = 1.0
#: A second filing of the same kind and direction this soon after one counted is the same news
#: (the Reg. 30 notice and its press release; a buyback's follow-up notices).
REPEAT_DAYS = 7
#: Kinds whose follow-ups run longer: a buyback's or open offer's notices over weeks, a company in insolvency files monthly.
REPEAT_DAYS_BY_CATEGORY = {"payouts": 90, "deals": 90, "governance": 30, "pledge": 30}
#: An event the size of this share of the company's market cap counts double, twice it triple.
SIZE_SHARE = 0.05

_EVENT_COLUMNS = ["symbol", "announced_at", "category", "direction", "weight", "amount_cr"]


def events_frame(rows: Iterable[dict[str, Any]]) -> pd.DataFrame:
    """Directional events in the shape ``announcement_signal`` reads, from stored or classified rows.

    A row carries ``symbol``, ``announced_at`` and a reading (``category``, ``direction``,
    ``weight``, ``amount_cr``); a row with no direction is dropped.
    """
    frame = pd.DataFrame(list(rows), columns=_EVENT_COLUMNS)
    frame["direction"] = pd.to_numeric(frame["direction"], errors="coerce").fillna(0)
    frame = frame[frame["direction"].ne(0)].copy()
    stamp = pd.to_datetime(frame["announced_at"], errors="coerce", utc=True, format="mixed")
    frame["announced_at"] = stamp.dt.tz_convert(None)
    frame["symbol"] = frame["symbol"].astype(str).str.strip().str.upper()
    for column in ("weight", "amount_cr"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return frame.dropna(subset=["announced_at"]).sort_values("announced_at").reset_index(drop=True)


def _first_of_repeats(events: pd.DataFrame, repeat_days: float) -> pd.DataFrame:
    """Each run of same-kind, same-direction filings within ``repeat_days`` (or the kind's own
    ``REPEAT_DAYS_BY_CATEGORY``) of the last one counted, once."""
    keep = np.ones(len(events), dtype=bool)
    last: dict[tuple, pd.Timestamp] = {}
    for position, (symbol, category, direction, at) in enumerate(
        zip(events["symbol"], events["category"], events["direction"], events["announced_at"], strict=True)
    ):
        key = (symbol, category, direction)
        gap = pd.Timedelta(days=max(repeat_days, REPEAT_DAYS_BY_CATEGORY.get(category, 0)))
        if key in last and at - last[key] < gap:
            keep[position] = False
        else:
            last[key] = at
    return events[keep]


def announcement_signal(
    events: pd.DataFrame,
    symbols: Iterable[str],
    as_of,
    *,
    market_cap_cr: pd.Series | None = None,
    window_days: float = WINDOW_DAYS,
    half_life_days: float = HALF_LIFE_DAYS,
    prior_weight: float = PRIOR_WEIGHT,
    repeat_days: float = REPEAT_DAYS,
) -> pd.Series:
    """Each symbol's recent announcements as one number in (-1, 1), 0 when it filed nothing directional.

    A weighted mean of the directions of events known before ``as_of`` (strictly: the
    backtest passes the moment after the signal day's close), each faded by its age and
    sized by its amount against ``market_cap_cr`` where both are known, and shrunk toward
    0 by ``prior_weight``. A mean, not a count, so a company that files more is not
    favoured for filing; one event moves a stock half as far as a run of them. Symbols
    are those the caller knows the source covers: a symbol outside it is the caller's
    NaN, never a 0 from here. ``events`` is ``events_frame``'s shape, sorted by time.
    """
    wanted = list(dict.fromkeys(str(s).strip().upper() for s in symbols))
    result = pd.Series(0.0, index=wanted, dtype=float)
    if events is None or events.empty or not wanted:
        return result
    end = pd.Timestamp(as_of)
    end = end.tz_convert(None) if end.tzinfo else end
    window = events[
        (events["announced_at"] < end)
        & (events["announced_at"] >= end - pd.Timedelta(days=window_days))
        & events["symbol"].isin(result.index)
    ]
    window = _first_of_repeats(window, repeat_days)
    if window.empty:
        return result
    age = (end - window["announced_at"]).dt.total_seconds() / 86400.0
    fade = np.power(0.5, age / half_life_days)
    size = pd.Series(1.0, index=window.index)
    if market_cap_cr is not None:
        cap = window["symbol"].map(market_cap_cr)
        share = window["amount_cr"] / cap.where(cap > 0)
        size = (1.0 + (share / SIZE_SHARE).clip(lower=0, upper=2)).fillna(1.0)
    mass = window["weight"].fillna(0) * size * fade
    signed = (mass * window["direction"]).groupby(window["symbol"]).sum()
    total = mass.groupby(window["symbol"]).sum()
    result.loc[signed.index] = (signed / (prior_weight + total)).astype(float)
    return result


class AnnouncementEvidence:
    """Attach ``Announcement_Signal`` to a run's frame from the stored announcements.

    Reads ``company_announcements``, which ``workers.announcements`` fills as the
    exchange publishes; asks the exchange nothing. Off unless
    ``ANNOUNCEMENT_SCORE_ENABLED`` and the market profile names a source: off, or a
    store that cannot be read, leaves the frame without the column, so the factor
    model has no Events block (absent evidence, not a zero). A name the source does
    not cover (listed on BSE alone) reads NaN, which the block holds at neutral.
    """

    def __init__(self, config, *, loader=None, clock=None):
        from .markets import active_profile

        self.config = config
        self.profile = active_profile(config)
        self.enabled = bool(self.profile.announcements_source) and bool(
            getattr(config, "ANNOUNCEMENT_SCORE_ENABLED", False)
        )
        self._loader = loader
        self._clock = clock or (lambda: pd.Timestamp.now(tz="UTC"))
        self.diagnostics: dict[str, Any] = {"announcement_source_status": "disabled"}

    def _load(self, since: pd.Timestamp) -> list[dict[str, Any]]:
        if self._loader is not None:
            return self._loader(since)
        url = getattr(self.config, "SUPABASE_URL", "")
        key = getattr(self.config, "SUPABASE_SERVICE_ROLE_KEY", "")
        if not url or not key:
            raise RuntimeError("the announcement store is not configured (SUPABASE_URL)")
        from storage.supabase_repository import SupabaseRepository

        repository = SupabaseRepository(
            url,
            key,
            int(getattr(self.config, "SUPABASE_TIMEOUT_SECONDS", 30)),
            read_only=True,
            market=self.profile.code,
        )
        return repository.announcement_events(since.to_pydatetime())

    def enrich(self, frame: pd.DataFrame) -> pd.DataFrame:
        if not self.enabled or frame is None or frame.empty or "Symbol" not in frame:
            return frame
        from .markets import is_bse_only

        now = pd.Timestamp(self._clock())
        try:
            events = events_frame(self._load(now - pd.Timedelta(days=WINDOW_DAYS)))
        except Exception as exc:  # noqa: BLE001 -- an evidence block must never be why a run dies
            logger.warning("Stored announcements unavailable; no Events block this run: %s", exc)
            self.diagnostics["announcement_source_status"] = "unavailable"
            return frame
        symbols = frame["Symbol"].astype(str).str.strip().str.upper()
        covered = ~symbols.map(is_bse_only)
        # Amounts are parsed in rupee crore; Market_Cap is in rupees on the NSE run.
        cap_cr = pd.Series(pd.to_numeric(frame.get("Market_Cap"), errors="coerce").to_numpy() / 1e7, index=symbols.to_numpy())
        cap_cr = cap_cr[~cap_cr.index.duplicated()]
        signal = announcement_signal(events, symbols[covered], now, market_cap_cr=cap_cr)
        enriched = frame.copy()
        enriched["Announcement_Signal"] = symbols.map(signal).where(covered)
        self.diagnostics.update({
            "announcement_source_status": "ok",
            "announcement_events_read": int(len(events)),
            "announcement_symbols_with_signal": int(enriched["Announcement_Signal"].fillna(0).ne(0).sum()),
        })
        logger.info(
            "Announcements: %d directional events in %d days; %d of %d symbols moved",
            len(events), WINDOW_DAYS, self.diagnostics["announcement_symbols_with_signal"], len(frame),
        )
        return enriched
