"""Whether a plan itself was made bigger or smaller between two calls.

A plan's figure moves for many reasons: one call gives the whole of it and the next the phase being built, or what is left of
the year. Of 163 plants and launches whose figure moved by 5% or more, about half had changed (31 Dec 2026). Code finds the
figures that moved; a model reads both sentences and says what the move is.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sentiment.outlook import ExtractionError

LEAST_MOVE = 0.05
BIGGER, SMALLER, NEITHER = "bigger", "smaller", "neither"
QUOTE_CHARS = 420

PROMPT = """Each numbered item is one plan of an Indian listed company as told on two calls: the figure noted on each and the sentence it came from. \
Return JSON only: plans, one for every numbered item. says is:
"bigger" or "smaller": the company now means to do more, or less, of the same thing over the same time than it did on the call before.
"neither": the plan is the same and the figures count different things. So it is when one is a phase, a first part, or what is already \
done; when one is only the rest of the year or its second half; when one is what is added and the other the total that makes; when it is a \
length of time, spare capacity or the same figure rounded; and whenever the sentences do not show which it is."""
_PLAN = {"id": {"type": "integer"}, "says": {"type": "string", "enum": [BIGGER, SMALLER, NEITHER]}}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["plans"], "properties": {"plans": {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": list(_PLAN), "properties": _PLAN}}}}


def _ends(check: dict[str, Any]) -> tuple[float, float] | None:
    low, high = check.get("value_low"), check.get("value_high")
    low, high = high if low is None else low, low if high is None else high
    return None if low is None or low <= 0 or high < low else (low, high)


def moved(entry: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """A plan's last two checks where the figure moved, in the same unit; one range inside the other is the same figure."""
    if len(entry.get("checks") or []) < 2:
        return None
    before, now = entry["checks"][-2:]
    was, is_ = _ends(before), _ends(now)
    if was is None or is_ is None or before.get("unit") != now.get("unit"):
        return None
    if (was[0] <= is_[0] and is_[1] <= was[1]) or (is_[0] <= was[0] and was[1] <= is_[1]):
        return None
    return (before, now) if abs(sum(is_) / sum(was) - 1) >= LEAST_MOVE else None


@dataclass(frozen=True)
class Changes:
    """Some plans whose figure moved: ``(symbol, title, check before, check now)`` each."""

    rows: tuple[tuple[str, str, dict[str, Any], dict[str, Any]], ...]
    symbol: str = "plan changes"
    prompt, schema, example = PROMPT, SCHEMA, '{"plans": [{"id": 1, "says": "neither"}]}'

    def text(self) -> str:
        def said(check):
            low, high = _ends(check)
            return (f"{low:g}{'' if low == high else f' to {high:g}'} {check.get('unit') or ''}, due {check.get('due') or 'not said'}: "
                    f"\"{str(check.get('quote') or '')[:QUOTE_CHARS]}\"")

        return "\n".join(f"{number}. {symbol}: {title}\n   call before: {said(before)}\n   last call: {said(now)}"
                         for number, (symbol, title, before, now) in enumerate(self.rows, 1))

    def answers(self, reply: Any) -> dict[int, str]:
        """What a reply says of each plan, by its place. A model that says the figure moved the way it did not is not believed."""
        found = {}
        for row in reply.get("plans") or [] if isinstance(reply, dict) else []:
            place = row.get("id", 0) - 1 if isinstance(row, dict) and isinstance(row.get("id"), int) else -1
            if 0 <= place < len(self.rows) and row.get("says") in (BIGGER, SMALLER, NEITHER):
                before, now = (sum(_ends(check)) for check in self.rows[place][2:])
                found[place] = row["says"] if row["says"] == (BIGGER if now > before else SMALLER) else NEITHER
        if len(found) < len(self.rows):
            raise ExtractionError(f"{len(found)} of {len(self.rows)} plans were answered")
        return found
