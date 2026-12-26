"""What an exchange announcement is about, and whether it reads as good or bad news.

The one owner of an announcement's category and impact. ``workers.announcements``
stores each NSE announcement with its reading; the dashboard shows and filters it.
Nothing scores it: a point-in-time study found a score from it did not help the
ranking (docs/Review/p12_announcements_preregistration.md).

A reading comes from two fields every NSE announcement carries, in the API and
in the archive's feed alike: the subject the company chose (``desc``) and the
exchange's one-line summary (``attchmntText``). That is the label until the PDF is read, minutes later: then
the event the model names there decides (``decided``), because a heading is often filed wrong. Since 2023
SEBI's subjects name most material events ("Bagging/Receiving of
orders/contracts"); before that most sat under "Updates" or "Press Release",
so a generic subject is read from the summary text.

``direction`` is the impact: +1 (positive), -1 (negative) or 0. Only an impact a
filing states counts (an order won, a downgrade, an auditor resigning); a results
filing or a dividend is neutral here, since a dividend is routine and a result's
impact is in its numbers.

``event`` names what happened ("order_win", "auditor_resigned"), from the rule that
read it, or None where the category says it all. The dashboard shows the event, never
the direction: the viewer filters by impact, the product does not call news good or
bad. Its words are in dashboard/lib/announcements.mjs (``EVENTS``).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

#: Bump when a rule changes; stored rows carry the version that read them.
CLASSIFIER_VERSION = 6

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


#: Every event id a row can carry: ``classify``'s, and the kinds of share issue NSE's fund-raising form
#: names (screener.announcement_detail.fund_raise). Tests keep dashboard/lib/announcements.mjs equal.
EVENTS = (
    "order_win", "order_placed", "capacity_added", "capacity_expansion", "operations_resumed", "project_delayed",
    "qip", "preferential_issue", "rights_issue",
    "approval_granted", "launch", "patent", "approval_withdrawn",
    "operations_disrupted", "strike",
    "auditor_resigned", "payment_default", "insolvency", "fraud", "results_delayed",
    "trading_suspended", "governance_flag",
    "buyback", "bonus", "stock_split", "dividend",
    "open_offer", "delisting_offer",
    "rating_upgrade", "rating_downgrade", "outlook_raised", "outlook_lowered",
    "pledge_invoked", "pledge_released", "shares_pledged",
    "ruling_for_company", "clean_inspection", "action_lifted", "award",
    "regulator_warning", "penalty", "show_cause", "inspection_observations", "tax_search", "regulatory_restraint",
    "ceo_resigned", "md_resigned", "cfo_resigned", "coo_resigned", "chair_resigned", "director_resigned",
)


#: What the model that reads a filing may name (workers.announcement_details): each event's category, impact and
#: meaning. Not here, so never asked: a rating's move (its grades decide), the kinds of share issue (NSE's form does),
#: and the two flags only a subject gives (``governance_flag``, ``trading_suspended``).
MODEL_LABELS = {
    "order_win": ("orders", 1, "the company or its subsidiary won or received an order, contract or letter of award from a customer"),
    "order_placed": ("orders", 0, "the company or its subsidiary is the buyer: it placed the order or awarded the contract to a supplier or contractor"),
    "capacity_added": ("capacity", 1, "a new plant, line, unit or project has started operating or been completed"),
    "capacity_expansion": ("capacity", 1, "new capacity is only planned, approved or under construction"),
    "operations_resumed": ("capacity", 1, "operations that had stopped have restarted"),
    "project_delayed": ("capacity", 0, "a project is delayed"),
    "approval_granted": ("approvals", 1, "a regulator or government body granted the company a product approval, licence or permission"),
    "approval_withdrawn": ("approvals", -1, "a licence or approval was withdrawn, cancelled or surrendered"),
    "launch": ("approvals", 1, "the company launched a product, service or project"),
    "patent": ("approvals", 1, "a patent was granted (not merely applied for)"),
    "operations_disrupted": ("disruption", -1, "a fire, flood, accident or closure stopped or damaged the company's own operations"),
    "strike": ("disruption", -1, "a strike or lockout at the company"),
    "auditor_resigned": ("governance", -1, "the statutory auditor resigned"),
    "payment_default": ("governance", -1, "the company failed to repay a loan, or to pay interest or redemption money, when due"),
    "insolvency": ("governance", -1, "the company or its subsidiary is in an insolvency process, or was admitted to one"),
    "fraud": ("governance", -1, "a fraud on, in or by the company, a forensic audit of it, or an arrest of its people"),
    "results_delayed": ("governance", -1, "the company is late with its financial results"),
    "buyback": ("payouts", 1, "the company is buying back its own shares"),
    "bonus": ("payouts", 1, "a bonus share issue"),
    "stock_split": ("payouts", 1, "a split of the company's shares"),
    "dividend": ("payouts", 0, "a dividend"),
    "open_offer": ("deals", 1, "an open offer for the company's shares"),
    "delisting_offer": ("deals", 1, "an offer to delist the company's shares"),
    "pledge_invoked": ("pledge", -1, "a lender took pledged shares"),
    "pledge_released": ("pledge", 1, "a pledge on shares was released"),
    "shares_pledged": ("pledge", -1, "shares were pledged"),
    "ruling_for_company": ("legal", 1, "a court, tribunal or authority decided for the company: a penalty, tax demand, notice or insolvency stayed, dropped, quashed or set aside"),
    "clean_inspection": ("legal", 1, "a regulator's inspection ended with no observations, or was closed"),
    "action_lifted": ("legal", 1, "a regulator lifted a suspension, ban, warning or attachment"),
    "award": ("legal", 1, "the company was given an award"),
    "regulator_warning": ("legal", -1, "a regulator sent a warning letter or import alert"),
    "penalty": ("legal", -1, "an authority or exchange imposed or confirmed a fine, penalty or tax demand on the company"),
    "show_cause": ("legal", -1, "the company received a show-cause notice, and no order has been passed yet"),
    "inspection_observations": ("legal", -1, "a drug regulator's inspection ended with observations (Form 483)"),
    "tax_search": ("legal", -1, "a search, survey or inspection by tax or investigating officers at the company"),
    "regulatory_restraint": ("legal", -1, "a regulator suspended, restrained or debarred the company, or attached or froze its assets"),
    "ceo_resigned": ("management", -1, "the CEO resigned"),
    "md_resigned": ("management", -1, "the managing director resigned"),
    "cfo_resigned": ("management", -1, "the CFO resigned"),
    "coo_resigned": ("management", -1, "the COO resigned"),
    "chair_resigned": ("management", -1, "the chairperson resigned"),
    "director_resigned": ("management", -1, "another director resigned"),
}
#: The ones asked of a filing's heading alone, where these rules leave it in "other". A press release's own title is
#: often the only words that say what happened: "Press release on receipt of large customer order" (BBOX, 14 Dec 2026).
HEADING_EVENTS = frozenset({
    "order_win", "capacity_added", "launch", "approval_granted", "patent", "operations_disrupted", "penalty",
    "payment_default", "insolvency", "fraud",
})


@dataclass(frozen=True)
class Reading:
    category: str
    direction: int = 0
    event: str | None = None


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
    "delay/default in the payment of fines/penalties/dues etc. to authority": "legal",  # a fine or demand, not a loan unpaid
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
    r"default\w*\s+(?:in|on)\s+(?:the\s+)?(?:re)?payment(?!s?\s+of\s+(?:the\s+)?(?:fines|penalt|dues))|forensic audit|\bfraud\b|insolvency resolution|admitted.{0,40}(?:nclt|insolvency)|"
    r"delay(?:ed)? in (?:submission|declaration) of (?:the )?financial results|suspension of trading",
    re.IGNORECASE,
)
#: "status regarding default in payment of interest ... with no default" (VARDMNPOLY, 6 Jul 2026).
_NO_DEFAULT = re.compile(r"\bno default", re.IGNORECASE)
_RATING = re.compile(r"credit rating|\brating(?:s)? (?:action|outlook|agency)|\b(?:crisil|icra|care|india ratings|brickwork|acuite|infomerics)\b.{0,60}\brat", re.IGNORECASE)
_PLEDGE = re.compile(r"pledg|encumbranc", re.IGNORECASE)
#: An order a tax officer passed, not one a customer placed: "the order received from Deputy Commissioner of
#: State Tax, Pune" read as Eternal's order win (25 Dec 2026).
_TAX_ORDER = re.compile(
    r"\bcommission(?:er(?:ate)?)?\b.{0,60}\b(?:appeals?|\w{0,2}gst|customs|excise|(?:income|state|central|commercial|services?)[- ]tax)\b|"
    r"\b(?:income|state|central|commercial)[- ]tax\b.{0,30}\b(?:authorit|department|officer)|\btax authorit|\border-in-(?:appeal|original)\b",
    re.IGNORECASE,
)
#: An order of a company-law tribunal, read by the rules after the orders' (a scheme is "deals").
_TRIBUNAL_ORDER = re.compile(r"\bnclt\b|certified (?:true )?copy", re.IGNORECASE)
_LEGAL = re.compile(
    _TAX_ORDER.pattern + r"|warning letter|import alert|form\s*483|\b483\b|observations?\b|show cause|penalt|tax demand|demand (?:notice|order)|"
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
#: The company as the buyer: "the Company has placed a Purchase Order on Candour India" (GLOBAL, 26 Dec 2026),
#: not a customer that has: "IVC Logistics Limited has issued Purchase Order" (TEXRAIL, 12 Aug 2026).
_PLACED = re.compile(
    r"(?:\bwe|\b(?:the|our) company|[(\"“”']company)\b\W{1,4}(?:has|have)\s+(?:placed|awarded|issued)\b"
    r"[^.]{0,80}?\b(?:orders?|contracts?|letters? of \w+)\b(?![^.]{0,80}\b(?:to|on|upon|with)\s+(?:us\b|(?:the|our)\s+company\b))",
    re.IGNORECASE,
)
#: NSE's form for an awarded order names its other side in this one field, customer and supplier alike (East Coast
#: Railways for ABINFRA, Bondada for GIPCL, 18 Dec 2026): the model can only guess, so the form alone proves no win.
_FORM_OTHER_SIDE = "NameOfTheEntityToWhichOrdersOrContractsIsAwarded"
_WON = re.compile(r"receiv|receipt|secur|\bbagged\b|\bbags\b(?=.{0,40}\b(?:order|contract))|\bw[io]ns?\b|\bgot\b|\bordered\b", re.IGNORECASE)
_ENDED = re.compile(r"terminat|cancel|short-?\s?clos", re.IGNORECASE)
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
#: Capacity that has started. NSE's "Capacity addition" is a proposal (its form asks for the "proposed capacity
#: addition"): Sambhv's board approved plants due by March 2029 and read "Capacity added" (23 Dec 2026).
_COMMISSIONED = re.compile(r"commenc|commission(?:ed|ing)|inaugurat|(?:start|began|begun)\w* .{0,30}(?:production|operations?)", re.IGNORECASE)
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
    r"closure of (?:the )?(?:warning letter|import alert)|lifted|withdrawn|\bdropped\b|\b(?:wins?|won|receives?|received)\b.{0,40}\baward\b",
    re.IGNORECASE,
)
#: A penalty, demand or insolvency stayed, dropped or set aside is relief, whatever its heading's other words:
#: "Bombay High Court stays proceedings relating to proposed penalty" read as a new penalty (IIFL, 23 Dec 2026).
_BURDEN = r"(?:penalt|\bfines?\b|demand|show cause|insolvency|\bcirp\b|tax liability)"
_RELIEF = re.compile(
    rf"(?:\bstay(?:s|ed)?\b|\bdrop+(?:s|ed|ing)?\b(?! in\b)|quash|\bset(?:s|ting)? aside|\bwaive[sd]\b|waiver of)[^.]{{0,100}}?{_BURDEN}|"
    rf"{_BURDEN}[^.]{{0,100}}?\b(?:stayed|dropped|quashed|waived|set(?:ting)? aside)\b|"
    r"\bnil demand|demand to nil|closure of (?:the )?(?:corporate insolvency|cirp)",
    re.IGNORECASE,
)
#: Relief refused or only asked for.
_NO_RELIEF = re.compile(
    r"\b(?:reject|refus|dismiss|declin|denied|vacat)|"
    r"(?:seek\w*|sought|(?:appl\w+|request\w*|petition|plea|appeal) for)\s+(?:\w+\s+){0,3}(?:stay|waiver|quash|setting aside|dropping)",
    re.IGNORECASE,
)
_SEVERE_REGULATOR = re.compile(r"warning letter|import alert|official action indicated|\boai\b", re.IGNORECASE)
#: Regulator's restraints. Assets attached, not a document: "please find attached" made 26 of 28 false (25 Dec 2026).
_RESTRAINT = (
    r"attachment of\b|(?:bank|property|provisional) attachment|attach(?:ed|es|ing) (?:the |its |our )?(?:bank|propert|asset|immovable|receivable)|"
    r"freez|\bdebar(?!red from holding)|restrain|\bban\b|suspen"
)
_ADVERSE = re.compile(
    r"penalt|demand|show cause|form\s*483|observations?|search|survey|raid|" + _RESTRAINT + r"|"
    r"\bfine\b|levied|impos",
    re.IGNORECASE,
)

def summary_text(record: dict[str, Any]) -> str:
    """The exchange's one-line summary without the company's name in front."""
    text = re.sub(r"\s+", " ", str(record.get("attchmntText") or "")).strip().strip("'\"").strip()
    return _PREFIX.sub("", text, count=1).strip().strip("'\"").strip()


def _won(text: str) -> bool:
    return bool(_WON.search(text)) and not _ENDED.search(text)


def _relieved(text: str) -> bool:
    return bool(_RELIEF.search(text)) and not _NO_RELIEF.search(text)


def _category(subject: str, text: str) -> str:
    """Where an announcement belongs, before its direction is read."""
    both = f"{subject} {text}"
    # A governance red flag wins whatever subject it was filed under.
    if _GOVERNANCE.search(both):
        return "legal" if _relieved(both) else "governance"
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
        if pattern.search(both) and not (category == "orders" and _TRIBUNAL_ORDER.search(both)):
            return category
    return "results" if subject.startswith("outcome of board meeting") else "other"


def _direction(category: str, subject: str, text: str) -> int:
    both = f"{subject} {text}"
    if category == "orders":
        # SEBI's "Awarding of order(s)" is the company giving an order, but most companies file the ones they won
        # under it (17 of 189 were placed, Jun-Dec 2026): a bare heading says neither until its filing is read.
        if _PLACED.search(text) or (subject.startswith("awarding") and not _won(text)):
            return 0
        return 1
    if category == "capacity":
        if _DELAY.search(both):
            return 0
        return 1
    if category == "approvals":
        # SEBI's subject names grant and withdrawal alike: only the summary says which,
        # and a summary that repeats the subject says neither.
        if not text or text.lower() == subject:
            return 0
        if re.search(r"withdraw|surrender|cancell|suspen|revok", text, re.IGNORECASE):
            return -1
        return 1
    if category == "disruption":
        return -1
    if category == "governance":
        return 0 if _NO_DEFAULT.search(text) else -1
    if category == "payouts":
        if _FOLLOW_UP.search(both):
            return 0
        return 1 if _BUYBACK.search(both) or _BONUS_SPLIT.search(both) else 0
    if category == "deals":
        if _FOLLOW_UP.search(both):
            return 0
        if re.search(r"open offer|voluntary delist", both, re.IGNORECASE) and not re.search(r"post offer", both, re.IGNORECASE):
            return 1
        return 0
    if category == "rating":
        return _rating_direction(both)
    if category == "pledge":
        if re.search(r"invo(?:k|cation)", both, re.IGNORECASE):
            return -1
        if re.search(r"reasons? for (?:the )?encumbrance", both, re.IGNORECASE):
            return 0
        if re.search(r"\breleas|revo(?:k|cation)|unpledg|\bclos(?:ure|ed)\b", both, re.IGNORECASE):
            return 1
        return -1
    if category == "legal":
        if _relieved(both) or _FAVOURABLE.search(both):
            return 1
        if _SEVERE_REGULATOR.search(both):
            return -1
        if _ADVERSE.search(both):
            return -1
        return 0
    if category == "management":
        exit_ = re.search(r"resign|step(?:ped|s)? down", both, re.IGNORECASE)
        if exit_ and _SENIOR.search(both) and not re.search(r"auditor", both, re.IGNORECASE):
            return -1
        return 0
    return 0


def _rating_direction(text: str) -> int:
    if re.search(r"upgrad", text, re.IGNORECASE):
        return 1
    if re.search(r"downgrad", text, re.IGNORECASE):
        return -1
    moved = re.search(r"\bto\s+['\"]?(positive|negative)\b", text, re.IGNORECASE)
    if moved:
        return 1 if moved.group(1).lower() == "positive" else -1
    if re.search(r"(?:watch|implications?)\b.{0,20}negative|negative (?:implications?|watch|outlook)", text, re.IGNORECASE):
        return -1
    if re.search(r"(?:watch|implications?)\b.{0,20}positive|positive (?:implications?|watch|outlook)", text, re.IGNORECASE):
        return 1
    return 0


#: Rating scales, best first. A pair of grades is compared on the first scale that holds both:
#: Indian and S&P long-term, Indian short-term, Moody's (whose "A1" is also a short-term grade).
_SCALES = (
    ("AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-",
     "B+", "B", "B-", "CCC+", "CCC", "CCC-", "CC", "C+", "C", "C-", "D"),
    ("A1+", "A1", "A2+", "A2", "A3+", "A3", "A4+", "A4", "D"),
    ("AAA", "AA1", "AA2", "AA3", "A1", "A2", "A3", "BAA1", "BAA2", "BAA3", "BA1", "BA2", "BA3",
     "B1", "B2", "B3", "CAA1", "CAA2", "CAA3", "CA", "C"),
)
#: A grade as an agency prints it: "CRISIL AA-/Stable", "[ICRA]A1+", "IND AA(CE)", "Baa3"; never inside a word (CARE, ICRA).
_GRADE = re.compile(
    r"(?<![A-Za-z0-9])(Aaa|Aa[1-3]|Baa[1-3]|Ba[1-3]|Caa[1-3]|Ca|A[1-4]\+?|B[1-3]|AAA|AA[+-]?|A[+-]?|BBB[+-]?|BB[+-]?|B[+-]?|CCC[+-]?|CC|C[+-]?|D)"
    r"(?![A-Za-z0-9+])"
)
_OUTLOOK = (("positive", 1), ("stable", 0), ("developing", 0), ("negative", -1))
_RATING_EVENTS = {(1, True): "rating_upgrade", (-1, True): "rating_downgrade", (1, False): "outlook_raised", (-1, False): "outlook_lowered"}


def rating_grade(text: str | None) -> tuple[str, str | None] | None:
    """The first grade in ``text`` and its outlook word, if any: ("AA-", "Stable")."""
    found = _GRADE.search(str(text or ""))
    if not found:
        return None
    outlook = next((word for word, _ in _OUTLOOK if word in str(text).lower()), None)
    return found.group(1), outlook.title() if outlook else None


def rating_move(before: str | None, after: str | None) -> tuple[int, str] | None:
    """(direction, event) when the rating moved from ``before`` to ``after``; None when it did not, or cannot be told.

    The grade decides; at the same grade, the outlook does (Stable to Positive is raised)."""
    old, new = rating_grade(before), rating_grade(after)
    if not (old and new):
        return None
    scale = next((scale for scale in _SCALES if old[0].upper() in scale and new[0].upper() in scale), None)
    if scale is None:
        return None
    step = scale.index(old[0].upper()) - scale.index(new[0].upper())
    if step:
        direction = 1 if step > 0 else -1
        return direction, _RATING_EVENTS[(direction, True)]
    ranks = dict(_OUTLOOK)
    if old[1] and new[1] and ranks[old[1].lower()] != ranks[new[1].lower()]:
        direction = 1 if ranks[new[1].lower()] > ranks[old[1].lower()] else -1
        return direction, _RATING_EVENTS[(direction, False)]
    return None


def payout_kind(category: str, event: str | None, subject: str, summary: str) -> str | None:
    """"dividend" or "buyback" for a payout whose filing states a price a share; None otherwise."""
    if category != "payouts":
        return None
    if event == "dividend":
        return "dividend"
    return "buyback" if _BUYBACK.search(f"{subject} {summary}") else None


def read_when_neutral(category: str, event: str | None, subject: str, summary: str) -> bool:
    """A neutral filing still read: a rating (did the grade move?), a dividend or buyback (its price a share),
    a legal matter (a penalty, a demand, or one dropped? most headings say only "orders passed"),
    an order (won or placed?)
    and NSE's form for an issue of securities (its kind and size, read without a model)."""
    if category == "fund_raise":
        return "xbrl" in subject.lower() and "issuance" in summary.lower()
    return category in ("rating", "legal", "orders") or payout_kind(category, event, subject, summary) is not None


def _first(text: str, rules: tuple[tuple[str, str], ...]) -> str | None:
    """The event of the first pattern that matches ``text``."""
    return next((event for event, pattern in rules if re.search(pattern, text, re.IGNORECASE)), None)


_GOVERNANCE_EVENTS = (
    ("auditor_resigned", r"auditor"),
    ("payment_default", r"default"),
    ("insolvency", r"insolvency"),
    ("fraud", r"fraud|forensic|arrest"),
    ("results_delayed", r"delay|non-submission"),
    ("trading_suspended", r"suspension of trading"),
)
#: SEBI's subject for any of the three: which one is in the summary or the filing, never the subject.
_FRAUD_OR_DEFAULT = "fraud/default/arrest"
_FRAUD_OR_DEFAULT_EVENTS = (("fraud", r"fraud|forensic|arrest"), ("payment_default", r"default"))
_FAVOURABLE_EVENTS = (
    ("award", r"\baward\b"),
    ("clean_inspection", r"observation|\beir\b|establishment inspection|voluntary action|\bvai\b"),
    ("action_lifted", r"closure of|lifted|withdrawn"),
)
_ADVERSE_EVENTS = (
    ("show_cause", r"show cause"),
    ("inspection_observations", r"form\s*483|observation"),
    ("tax_search", r"search|survey|raid"),
    ("regulatory_restraint", _RESTRAINT),
    ("penalty", r"penalt|demand|\bfine\b|levied|impos"),
)
_ROLES = (
    ("ceo_resigned", r"\bceo\b|chief executive"),
    ("cfo_resigned", r"\bcfo\b|chief financial"),
    ("coo_resigned", r"\bcoo\b|chief operating"),
    ("md_resigned", r"managing director|\bm\.?d\.?\b"),
    ("chair_resigned", r"chairman|chairperson"),
    ("director_resigned", r"director"),
)


def _event(category: str, direction: int, subject: str, text: str) -> str | None:
    """What happened, by the rule that set the category and direction; None where the category is enough."""
    both = f"{subject} {text}"
    if category == "orders":
        if direction:
            return "order_win"
        return "order_placed" if _PLACED.search(text) else None
    if category == "capacity":
        if not direction:
            return "project_delayed"
        if _RESUMPTION.search(both):
            return "operations_resumed"
        return "capacity_added" if _COMMISSIONED.search(both) else "capacity_expansion"
    if category == "approvals":
        if direction < 0:
            return "approval_withdrawn"
        if direction > 0:
            return _first(both, (("patent", r"\bpatent\b"), ("launch", r"\blaunch"))) or "approval_granted"
        return None
    if category == "disruption":
        return "strike" if re.search(r"\bstrike|lock-?out", both, re.IGNORECASE) else "operations_disrupted"
    if category == "governance":
        if not direction:
            return None
        if subject.startswith(_FRAUD_OR_DEFAULT):
            said = "" if text.lower().startswith(_FRAUD_OR_DEFAULT) else text
            return _first(said, _FRAUD_OR_DEFAULT_EVENTS) or "governance_flag"
        return _first(both, _GOVERNANCE_EVENTS) or "governance_flag"
    if category == "payouts":
        if _FOLLOW_UP.search(both):
            return None
        if _BUYBACK.search(both):
            return "buyback"
        if re.search(r"\bbonus\b", both, re.IGNORECASE):
            return "bonus"
        if _BONUS_SPLIT.search(both):
            return "stock_split"
        return "dividend" if _DIVIDEND.search(both) else None
    if category == "deals" and direction > 0:
        return "delisting_offer" if re.search(r"delist", both, re.IGNORECASE) else "open_offer"
    if category == "rating" and direction:
        if re.search(r"upgrad|downgrad", both, re.IGNORECASE):
            return "rating_upgrade" if direction > 0 else "rating_downgrade"
        return "outlook_raised" if direction > 0 else "outlook_lowered"
    if category == "pledge" and direction:
        if direction > 0:
            return "pledge_released"
        return "pledge_invoked" if re.search(r"invo(?:k|cation)", both, re.IGNORECASE) else "shares_pledged"
    if category == "legal" and direction:
        if direction > 0:
            return "ruling_for_company" if _relieved(both) else _first(both, _FAVOURABLE_EVENTS) or "ruling_for_company"
        if _SEVERE_REGULATOR.search(both):
            return "regulator_warning"
        return _first(both, _ADVERSE_EVENTS) or "penalty"
    if category == "management" and direction < 0:
        return _first(both, _ROLES) or "director_resigned"
    return None


def decided(rules: Reading, named: str | None, *, line: str | None = None, filing: str = "") -> Reading:
    """The label of a filing the model has read: the event it names, whatever the heading suggested.

    On the 104 filings kept apart (tests/fixtures/announcements/known_labels.json; tools.announcement_label_trial,
    26 Dec 2026) this was right on 91, wrong on 5 and silent on 8; ``classify`` alone on 71, 17 and 16. Code keeps what it can prove about an order: the filing's own words that the company placed
    it, and that a win the heading does not state is one the model's line states too. "none" is a neutral row; no
    answer leaves the heading's reading. A rating's grades and a payout's follow-ups are decided by their own rules."""
    if named is None or rules.category in ("rating", "payouts", "fund_raise"):
        return rules
    if named == "order_win":
        if _PLACED.search(filing):
            named = "order_placed"
        elif rules.event != "order_win" and (_FORM_OTHER_SIDE in filing or not _won(str(line or ""))):
            named = "none"
    if named not in MODEL_LABELS:
        return Reading(rules.category)
    category, direction, _ = MODEL_LABELS[named]
    return Reading(category, direction, named)


def classify(record: dict[str, Any]) -> Reading:
    """An NSE announcement record (API or archive feed shape) read into its category, impact and event."""
    subject = re.sub(r"\s+", " ", str(record.get("desc") or "")).strip().lower()
    text = summary_text(record)
    category = _category(subject, text)
    direction = _direction(category, subject, text)
    return Reading(category, direction, _event(category, direction, subject, text))
