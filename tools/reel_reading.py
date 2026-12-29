"""What a filing means for the company, read by Cloudflare Workers AI's free Llama and checked by code.

Asked for the filing about to be posted, where the rules have only the company's size to give (``reel_filing.impact``)
or no sentence to quote (``proof``). Nobody checks a post before it goes out, so nothing the model says is taken on
trust: it points at the filing's sentences by number, since it words them anew when asked to copy them (7 of 8 filings,
29 Dec 2026), its own sentence may hold only what the one it points at does, every figure too, and praise, advice and the
share price are refused. A reply that fails, or no reply, leaves the post to the rules. ~50 of the free 10,000 neurons.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)

Ask = Callable[[str, str], dict[str, Any]]  # (headline, the filing's text) -> the model's reply, {} for none

TEXT_CHARS = 7000
IMPACT_CHARS = 84     # what the reel shows large (reel_filing.IMPACT)
SENTENCE_WORDS = 45   # a table has no full stops: cut there
SYSTEM = """You read one Indian stock-exchange filing, given as numbered sentences, and explain it to an ordinary investor.
Reply with JSON only: {"news": 0, "effect": 0, "impact": "..."}
news: the number of the sentence that states the news in the headline.
effect: the number of the ONE sentence that says what this news changes for the company: what it can now make, sell or do, in which country or for whom, \
how much, or by when. Prefer a date, a quantity, a market or a customer to a general claim. It may be the same sentence as news. \
Never an address, a registration number or the company's description of itself. 0 if the filing says only that the event happened.
impact: what that sentence means, in ONE complete plain sentence of 8 to 14 words, for someone who does not know the industry. Start with "It" or "The company". \
Use only facts and figures in that sentence, figures in digits. A running total is not this news: say "It now has", with the total. What has not happened yet is "expects to", "aims to" or "plans to"; what is allowed or done already is "can now" or "has". \
It must add something the headline does not say. No praise, no opinion, nothing about the share price or investors. Spell out short forms. Empty if effect is 0.
Example of the form only: {"news": 4, "effect": 9, "impact": "It can now sell the medicine in Canada from March."}"""
#: Praise, a forecast of our own or talk of the share: never in a post, whoever wrote it.
_REFUSED = re.compile(
    r"signific|strateg|strong|leading|leader|pioneer|world-class|milestone|growth|opportunit|\bbest\b|robust|boost|enhanc|position(?:s|ed|ing)?\b|credib|reput|"
    r"competitive|profitab|confidence|share ?(?:price|holder)|\bstock\b|\binvestors? (?:can|should|will|may)\b|good for|\bbuy\b|valuation|likely|\bcould\b|\bmay\b|\bmight\b|should|guarantee", re.IGNORECASE)
#: What the filing hopes for must be told as a hope; what a licence already granted "will enable" is no hope.
_HOPED = re.compile(r"\b(?!will (?:enable|allow|permit|authori[sz]e)\b)(?:expect|aim|plan|propos|intend|target|will|would|shall|anticipat|subject to|likely|upon|once)\w*", re.IGNORECASE)
#: A count of all the company holds, where the news is a few more of them: Sakar's 26 authorisations "in the EU, the UK,
#: Canada and LatAm" were read as what its 4 new ones allow (29 Dec 2026).
_HELD = re.compile(r"\b(\d+)[ -](?:new )?(?:marketing authori[sz]ation|MAs?\b|approval|licen[cs]e|ANDA|CEP|registration|patent|site)", re.IGNORECASE)
_AS_HOPED = re.compile(r"\b(?:expect|aim|plan|propos|intend|target|will)\w*", re.IGNORECASE)
_SMALL = {"the", "and", "its", "it", "company", "now", "can", "will", "for", "with", "from", "that", "this", "has", "have", "are", "was", "expects", "aims", "plans",
          "into", "their", "such", "also", "more", "than", "which", "to", "in", "of", "a", "an", "by", "on", "is", "be", "or", "as", "at", "sell", "make", "allows", "lets"}


def _plain(text: str) -> str:
    """Text as it is compared: small, one space between words, no marks around them."""
    return re.sub(r"[^\w%$₹€.,/+-]+", " ", str(text or "").lower().replace("™", "").replace("®", "")).strip(" .,")


def _figures(text: str) -> set[str]:
    return {re.sub(r"[,\s]", "", number).rstrip(".") for number in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def _roots(text: str) -> set[str]:
    return {re.sub(r"(?:ing|ed|es|s|e|ion|ions)$", "", word) for word in re.findall(r"[a-z]{3,}", text.lower()) if word not in _SMALL}


def checked_impact(reply: dict[str, Any], text: str, headline: str) -> tuple[str | None, str]:
    """(the sentence fit to be posted, "") or (None, why not)."""
    said = re.sub(r"\s+", " ", str(reply.get("impact") or "")).strip().rstrip(".")
    evidence = str(reply.get("evidence") or "").strip()
    if not said or not evidence:
        return None, "nothing said"
    if _plain(evidence) not in _plain(text):
        return None, "its evidence is not in the filing"
    if not re.match(r"(?:It|Its|The company)\b", said) or len(said) >= IMPACT_CHARS or re.search(r"[.!?;]\s", said):
        return None, "not one short sentence"
    if refused := _REFUSED.search(said):
        return None, f"it says {refused[0]!r}"
    if missing := _figures(said) - _figures(evidence):
        return None, f"figures not in its evidence: {sorted(missing)}"
    if _HOPED.search(evidence) and not _AS_HOPED.search(said):
        return None, "a hope told as a fact"
    if total := set(_HELD.findall(evidence)) - _figures(headline) - _figures(said):
        return None, f"a total of {sorted(total)}, not this news"
    words, known = _roots(said), _roots(evidence)
    if not words or len(words & known) < 0.6 * len(words):
        return None, "words its evidence does not have"
    if len(words - _roots(headline)) < 2:
        return None, "the headline again"
    return f"{said}.", ""


def sentences(text: str) -> list[str]:
    """The filing's sentences, in its own words, as the model is given them."""
    found: list[str] = []
    for part in re.split(r"(?<=[a-z0-9)”\"%]{2}[.;?!])\s+(?=[A-Z“\"(•\d])|\s*•\s*|(?<=[”])\s+", re.sub(r"\s+", " ", text[:TEXT_CHARS]).strip()):
        words = part.split()
        found += [" ".join(words[at:at + SENTENCE_WORDS]) for at in range(0, len(words), SENTENCE_WORDS)]
    return [each for each in found if len(each.split()) >= 4]


def pointed_at(reply: dict[str, Any], told: list[str]) -> dict[str, Any]:
    """The reply with the sentences its numbers stand for; one it has no number for is left out."""
    def one(name: str) -> str:
        number = str(reply.get(name) or "").strip()
        return told[int(number) - 1] if number.isdecimal() and 0 < int(number) <= len(told) else ""

    return {"impact": reply.get("impact"), "evidence": one("effect"), "quote": one("news")}


def reader(session: Any, keys: tuple[str, str] | None) -> Ask:
    """Ask for a (headline, text); {} once Workers AI refuses (the allowance is spent), and for any failure."""
    from workers.announcement_details import MODEL, AIRefused, _ask

    refused = not keys

    def read(headline: str, text: str) -> dict[str, Any]:
        nonlocal refused
        if refused or len(text) < 200:
            return {}
        try:
            told = sentences(text)
            listed = "\n".join(f"{n}. {each}" for n, each in enumerate(told, 1))
            return pointed_at(_ask(session, *keys, MODEL, SYSTEM, f"Headline: {headline}\nFiling:\n{listed}", 120), told)  # type: ignore[misc]
        except AIRefused as exc:
            refused = True
            logger.warning("Workers AI refused; the rules word the rest: %s", exc)
        except Exception as exc:  # noqa: BLE001 -- a post never waits on the model
            logger.warning("%s: not read by the model: %s", headline, exc)
        return {}

    return read
