"""What a filing means for the company, read by Cloudflare Workers AI's free Llama and checked by code.

Asked for the filing about to be posted, where the rules have only the company's size to give (``reel_filing.impact``)
or no sentence to quote (``proof``). Nobody checks a post before it goes out, so nothing the model says is taken on
trust: the words it rests on and the words it quotes must be in the filing, every figure too, and praise, advice and the
share price are refused. A reply that fails, or no reply, leaves the post to the rules. ~100 of the free 10,000 neurons.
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
QUOTE_WORDS = (4, 40)
SYSTEM = """You read one Indian stock-exchange filing and explain it to an ordinary investor. Reply with JSON only: {"evidence": "...", "impact": "...", "quote": "..."}
evidence: the words of the filing, copied exactly, that say what this news changes for the company: what it can now make, sell or do, in which country or for whom, \
how much, or by when. Prefer a date, a quantity, a market or a customer to a general claim. Never the company's description of itself. \
Empty if the filing says only that the event happened.
impact: that evidence in ONE plain sentence of at most 13 words, for someone who does not know the industry. Start with "It" or "The company". \
Say only what the evidence says, with its figures as written. What has not happened yet is "expects to", "aims to" or "plans to". \
Do not repeat the headline. No praise (leading, strong, significant, growth, opportunity), no opinion, nothing about the share price or investors. \
Spell out short forms. Empty if evidence is empty.
quote: the sentence or title of the filing, copied exactly, that states the news in the headline. At most 30 words."""
#: Praise, a forecast of our own or talk of the share: never in a post, whoever wrote it.
_REFUSED = re.compile(
    r"signific|strateg|strong|leading|leader|pioneer|world-class|milestone|growth|opportunit|\bbest\b|robust|boost|enhanc|position(?:s|ed|ing)?\b|credib|reput|"
    r"competitive|profitab|confidence|share ?(?:price|holder)|\bstock\b|invest(?:or|ors)\b|\bbuy\b|valuation|likely|\bcould\b|\bmay\b|\bmight\b|should|guarantee", re.IGNORECASE)
#: What the filing hopes for must be told as a hope.
_HOPED = re.compile(r"\b(?:expect|aim|plan|propos|intend|target|will|would|shall|anticipat|subject to|likely|upon|once)\w*", re.IGNORECASE)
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
    words, known = _roots(said), _roots(evidence)
    if not words or len(words & known) < 0.6 * len(words):
        return None, "words its evidence does not have"
    if len(words - _roots(headline)) < 2:
        return None, "the headline again"
    return f"{said}.", ""


def checked_quote(reply: dict[str, Any], text: str) -> str | None:
    quote = re.sub(r"\s+", " ", str(reply.get("quote") or "")).strip(" “”\"")
    return quote if QUOTE_WORDS[0] <= len(quote.split()) <= QUOTE_WORDS[1] and _plain(quote) in _plain(text) else None


def reader(session: Any, keys: tuple[str, str] | None) -> Ask:
    """Ask for a (headline, text); {} once Workers AI refuses (the allowance is spent), and for any failure."""
    from workers.announcement_details import MODEL, AIRefused, _ask

    refused = not keys

    def read(headline: str, text: str) -> dict[str, Any]:
        nonlocal refused
        if refused or len(text) < 200:
            return {}
        try:
            return _ask(session, *keys, MODEL, SYSTEM, f"Headline: {headline}\nFiling:\n{text[:TEXT_CHARS]}", 260)  # type: ignore[misc]
        except AIRefused as exc:
            refused = True
            logger.warning("Workers AI refused; the rules word the rest: %s", exc)
        except Exception as exc:  # noqa: BLE001 -- a post never waits on the model
            logger.warning("%s: not read by the model: %s", headline, exc)
        return {}

    return read
