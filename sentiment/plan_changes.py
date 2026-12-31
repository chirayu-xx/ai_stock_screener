"""Whether a plan itself was made bigger or smaller between two calls.

A plan's figure moves for many reasons: one call gives the whole of it and the next the phase being built, or what is left of
the year. Asked outright whether a plan had changed, models took such figures for a cut one time in four (31 Dec 2026). So a model
says what each figure counts, and code calls it a change only where both are the whole goal.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sentiment.outlook import ExtractionError

LEAST_MOVE = 0.05
BIGGER, SMALLER, NEITHER = "bigger", "smaller", "neither"
QUOTE_CHARS = 420

GOAL = "goal"

PROMPT = """Each numbered item is one plan of an Indian listed company as told on two calls: the figure noted on each and the sentence it came from. \
Return JSON only: plans, one for every numbered item. For each of the two figures say what it counts:
"goal": all the company means to have done or added by the date of the plan.
"part": one phase, site or first step of a bigger plan.
"done": what is finished, won, opened, signed or in use by the day of that call, even where more is to come.
"rest": what is left of it: the remainder of the year, the second half, "another" so many, capacity still spare.
"other": a length of time, a total the plan adds to, a rough figure for the same number, or the sentence does not show it.
Judge each figure by its own sentence and the plan's words; do not suppose the two count the same thing. same is true only when both \
count the same thing in the same way over the same time."""
_COUNTS = {"type": "string", "enum": [GOAL, "part", "done", "rest", "other"]}
_PLAN = {"id": {"type": "integer"}, "before": _COUNTS, "last": _COUNTS, "same": {"type": "boolean"}}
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
    prompt, schema, example = PROMPT, SCHEMA, '{"plans": [{"id": 1, "before": "goal", "last": "part", "same": false}]}'

    def text(self) -> str:
        def said(check):
            low, high = _ends(check)
            return (f"{low:g}{'' if low == high else f' to {high:g}'} {check.get('unit') or ''}, due {check.get('due') or 'not said'}: "
                    f"\"{str(check.get('quote') or '')[:QUOTE_CHARS]}\"")

        return "\n".join(f"{number}. {symbol}: {title}\n   call before: {said(before)}\n   last call: {said(now)}"
                         for number, (symbol, title, before, now) in enumerate(self.rows, 1))

    def answers(self, reply: Any) -> dict[int, str]:
        """Whether each plan was made bigger or smaller, by its place: only where both its figures are the whole goal."""
        found = {}
        for row in reply.get("plans") or [] if isinstance(reply, dict) else []:
            place = row.get("id", 0) - 1 if isinstance(row, dict) and isinstance(row.get("id"), int) else -1
            if 0 <= place < len(self.rows) and {"before", "last", "same"} <= row.keys():
                before, now = (sum(_ends(check)) for check in self.rows[place][2:])
                changed = row["before"] == row["last"] == GOAL and row["same"] is True
                found[place] = (BIGGER if now > before else SMALLER) if changed else NEITHER
        if len(found) < len(self.rows):
            raise ExtractionError(f"{len(found)} of {len(self.rows)} plans were answered")
        return found
