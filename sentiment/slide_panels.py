"""Whose a number on a chart is: the title above its bar and the period under it, by where they stand on the slide.

A table's number has its label in its row. A bar's has not: the chart's name is over it and its period below, in the
same column of the slide, with other charts beside it. The file says where every word stands, so the nearest of each
is the number's own. On six decks' 215 key figures the row alone held back 89 that had
been read right (20 Dec 2026).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from screener.business_figures import period_name

_MONTHS = {"mar": "Q4", "jun": "Q1", "sep": "Q2", "dec": "Q3"}
_PERIOD_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:(?:Q[1-4]|[12]H|H[12]|12M|[369]M)\s*[-'’ ]?\s*)?[FH]Y\s*[-'’ ]?\s*(?:20)?\d\d(?!\d)(?:\s*E\b)?"
    r"|(?<![A-Za-z0-9])(?:Q[1-4]|H[12])20\d\d(?!\d)"  # "Q22027": a year of its own only beside what the reader says
    # "Sep-26", "Sep'26", "September 2026"; not the day in "September 30, 2026".
    r"|(?<![A-Za-z0-9])(?:Mar|Jun|Sep|Dec)[a-z]*(?:\s?[-'’]\s?(?:20)?\d\d|\s+20\d\d)(?!\d)"
    r"|(?<![\d,.-])20\d\d[-–]\d\d(?![\d,.])", re.IGNORECASE)
_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
#: Places are kept in hundred-and-fiftieths of the slide's width. Words further apart than this belong to two charts.
COLUMNS, APART = 150, 2.2
#: How far from a number its title or period is looked for, in lines.
ABOVE, BELOW, TILE = 30, 24, 3
#: A title and its unit, one over the other; and how far off its column a centred word may stand.
TITLE_LINES, TITLE_WORDS, SLACK = 2, 8, 4
_TOTAL_RE = re.compile(r"\b(?:total|overall|group|consolidated|company)\b", re.IGNORECASE)
_TO_DATE_RE = re.compile(r"\bYTD\b|\byear[- ]to[- ]date\b", re.IGNORECASE)
#: Words over a bar that name no chart.
_UNITS = {"rs", "cr", "crore", "lac", "lakh", "quintal", "mn", "bn", "tn", "mt", "kg", "llpd", "mtpd", "yoy", "growth", "qoq", "night", "unit", "in", "bl", "mtpa"}


@dataclass(frozen=True)
class Piece:
    text: str
    row: int
    middle: float
    width: int
    share: bool = False  # a number printed with a "%"


def months_period(text: str) -> tuple[str, ...]:
    """"Mar-26" -> ("Q4 FY26", "FY26"), "Sep-26" -> ("Q2 FY27", "H1 FY27"); a period by its name -> itself."""
    if match := re.match(r"([a-z]{3})[a-z]*\W*(?:20)?(\d\d)", text.strip(), re.IGNORECASE):
        month, year = match[1].lower(), int(match[2])
        if month in _MONTHS:
            year = f"FY{(year + (month != 'mar')) % 100:02d}"
            whole = {"mar": (year,), "sep": (f"H1 {year}",), "dec": (f"9M {year}",)}.get(month, ())
            return (f"{_MONTHS[month]} {year}", *whole)
    if match := re.fullmatch(r"(Q[1-4]|H[12])20(\d\d)", text.strip(), re.IGNORECASE):
        return (f"{match[1].upper()} FY{match[2]}",)
    if match := re.fullmatch(r"20\d\d[-–](\d\d)", text.strip()):
        return (f"FY{match[1]}",)
    name = period_name(re.sub(r"[-'’]", " ", text))
    return (name,) if name else ()


def _value(number: Piece) -> float:
    return float(number.text.replace(",", ""))


def _places(number: Piece) -> int:
    return len(number.text.partition(".")[2])


class _Line:
    """One line of a slide as text, and where on the slide each letter of it stands."""

    def __init__(self, words: list[tuple[float, float, str]], row: int):
        self.row, self.text, self.start, self.end = row, "", [], []
        self.breaks = [0]  # where a new group of words begins
        for number, (x0, x1, word) in enumerate(sorted(words)):
            if number:
                apart = x0 - self.end[-1] > APART
                self.text += " "
                self.start.append(self.end[-1])
                self.end.append(x0)
                if apart:
                    self.breaks.append(len(self.text))
            step = (x1 - x0) / max(1, len(word))
            self.text += word
            self.start += [x0 + step * k for k in range(len(word))]
            self.end += [x0 + step * (k + 1) for k in range(len(word))]

    def piece(self, start: int, end: int) -> Piece:
        x0, x1 = self.start[start], self.end[end - 1]
        return Piece(self.text[start:end], self.row, (x0 + x1) / 2, x1 - x0, self.text[end:end + 2].lstrip().startswith("%"))

    def pieces(self, pattern: re.Pattern[str], text: str | None = None) -> list[Piece]:
        return [self.piece(m.start(), m.end()) for m in pattern.finditer(self.text if text is None else text)]

    def groups(self) -> list[Piece]:
        """Its groups of words; a bar's number or a period alone is none."""
        ends = [*(at - 1 for at in self.breaks[1:]), len(self.text)]
        return [self.piece(start, end) for start, end in zip(self.breaks, ends)
                if end > start and re.search(r"[A-Za-z]{2}", _PERIOD_RE.sub(" ", self.text[start:end]))]


def _words(text: str) -> set[str]:
    return {word.removesuffix("s") for word in re.findall(r"[a-z&]{2,}", text.lower().replace("realiz", "realis").replace("utiliz", "utilis"))}


class Slide:
    """One slide's numbers, titles and periods by where they stand."""

    def __init__(self, words: list[tuple[float, float, float, float, str]], width: float):
        """``words`` as a PDF page gives them: left, top, right, bottom, the word."""
        rows: list[tuple[float, list]] = []
        scale = COLUMNS / (width or 1)
        for x0, y0, x1, y1, word, *_ in sorted(words, key=lambda w: (w[1] + w[3], w[0])):
            middle = (y0 + y1) / 2
            if not rows or middle - rows[-1][0] > (y1 - y0) / 2:
                rows.append((middle, []))
            rows[-1][1].append((x0 * scale, x1 * scale, word))
        self.lines = [_Line(found, row) for row, (_, found) in enumerate(rows)]
        self.periods = [line.pieces(_PERIOD_RE) for line in self.lines]
        self.numbers = [piece for line in self.lines
                        for piece in line.pieces(_NUMBER_RE, _PERIOD_RE.sub(lambda m: " " * len(m[0]), line.text))]
        self.titles = [line.groups() for line in self.lines]
        # Not a number among words, "(1 of 2)" or a footnote's mark on a row's label.
        self._bare = [piece for piece in self.numbers
                      if not any(abs(title.middle - piece.middle) < title.width / 2 for title in self.titles[piece.row])]
        # A sentence or a footnote may hold a chart's name; it is no chart's title.
        self._names = [_words(piece.text) for line in self.titles for piece in line if len(piece.text.split()) <= TITLE_WORDS]
        self._to_date = any(_TO_DATE_RE.search(line.text) for line in self.lines)
        self._printed = {found.replace(",", "") for line in self.lines for found in _NUMBER_RE.findall(line.text)}

    def prints(self, quote: str) -> bool:
        """Whether every number of a quote is on the slide: "18 419" is one table's row, an 18 alone is on any slide."""
        text = _PERIOD_RE.sub(" ", quote)
        return {found.replace(",", "") for found in _NUMBER_RE.findall(text)} <= self._printed

    def _is_table_row(self, number: Piece) -> bool:
        """A label, then numbers: its period is the heading's, above."""
        numbers = [piece for piece in self._bare if piece.row == number.row]
        if numbers and numbers[0].text.isdigit() and len(numbers[0].text) < 3 and number != numbers[0]:
            numbers = numbers[1:]  # the row's serial number, before its label
        return len(numbers) > 1 and any(title.middle + title.width / 2 < numbers[0].middle for title in self.titles[number.row])

    def _period_at(self, number: Piece) -> tuple[str, ...]:
        """The period whose column the number stands in; () where none does."""
        printed = self._axis_at(number)
        return months_period(printed.text) if printed else ()

    def _axis_at(self, number: Piece) -> Piece | None:
        below = range(number.row + 1, min(len(self.lines), number.row + BELOW))
        above = range(number.row - 1, max(-1, number.row - (ABOVE if self._is_table_row(number) else TILE) - 1), -1)
        for row in above if self._is_table_row(number) else [*below, *above]:
            periods = self.periods[row]
            if not periods:
                continue
            gaps = [b.middle - a.middle for a, b in zip(periods, periods[1:])]
            nearest = min(periods, key=lambda piece: abs(piece.middle - number.middle))
            if abs(nearest.middle - number.middle) <= min([*gaps, 24]) / 2 + 1:
                return nearest
        return None

    def _over(self, piece: Piece, middle: float) -> bool:
        return abs(piece.middle - middle) <= piece.width / 2 + SLACK

    def _captions(self, number: Piece) -> list[set[str]]:
        """The words of what stands closest over the number, and of a tile's caption just under it.

        Going up, the first lines of words in the number's column are its chart's title and unit; what is over those
        is the slide's. A slide of one chart has its title at the left, over nothing: then that is the title.
        """
        over, at = set(), None
        for row in range(number.row - 1, max(-1, number.row - ABOVE), -1):
            if at is not None and at - row > TITLE_LINES:
                break
            for piece in self.titles[row]:
                if self._over(piece, number.middle) and _words(piece.text) - _UNITS:
                    over |= _words(piece.text)
                    at = at if at is not None else row
        if not over:
            over = self._of_the_row_of_titles(number)
        found = [over] if over else [_words(self.titles[row][0].text) for row in range(min(3, len(self.lines))) if len(self.titles[row]) == 1]
        under: set[str] = set()
        for row in range(number.row + 1, min(len(self.lines), number.row + TILE + 1)):
            if any(abs(other.middle - number.middle) < SLACK for other in self.numbers if other.row == row):
                break
            for piece in self.titles[row]:
                if self._over(piece, number.middle):
                    under |= _words(piece.text)
        # "1,155 wagons dispatched", the words smaller and so on a line of their own.
        beside = [_words(piece.text) for row in (number.row - 1, number.row, number.row + 1) if 0 <= row < len(self.lines)
                  for piece in self.titles[row] if 0 <= piece.middle - piece.width / 2 - number.middle - number.width / 2 <= APART]
        return [*found, *([under] if under else []), *beside]

    def _of_the_row_of_titles(self, number: Piece) -> set[str]:
        """Charts side by side have their titles on one line: a bar past its title's end is still nearest to its own."""
        for row in range(number.row - 1, -1, -1):
            titles = [piece for piece in self.titles[row] if _words(piece.text) - _UNITS]
            if len(titles) > 1:
                return _words(min(titles, key=lambda piece: abs(piece.middle - number.middle)).text)
        return set()

    def _bars(self, number: Piece, near: bool = False) -> list[Piece]:
        """The other numbers over its place on the axis, or ``near`` it: a thin slice's is printed beside its bar.

        A share is not one of amounts' bars."""
        axis = self._axis_at(number)
        gap = min([abs(piece.middle - axis.middle) for piece in self.periods[axis.row] if piece != axis], default=0)
        return [piece for piece in self._bare if piece != number and piece.share == number.share and (its := self._axis_at(piece))
                and (its == axis or near and its.row == axis.row and abs(piece.middle - axis.middle) < gap)]

    def _sums(self, total: Piece, part: Piece) -> bool:
        """Whether a stacked bar's total is this slice and the others printed at it, all to as many places."""
        places = _places(total)
        if _places(part) != places:
            return False
        rest, step = _value(total) - _value(part), 1.01 * 10.0 ** -places
        others = [_value(piece) for piece in self._bars(total) if piece != part and _places(piece) == places]
        beside = [_value(piece) for piece in self._bars(total, near=True) if piece != part and _places(piece) == places]
        return rest > 0 and any(abs(rest - value) <= step for value in (*beside, sum(others)) if value)

    def _slice(self, number: Piece) -> bool:
        """Whether the number is a slice of a stacked bar, and not the sum on top."""
        if not self._axis_at(number) or self._is_table_row(number):
            return False
        top = max([number, *self._bars(number)], key=_value)
        return _value(number) < _value(top) and self._sums(top, number)

    def period_of(self, figure: str, labels: list[str]) -> tuple[str, ...]:
        """The period on the axis under the figure's bar, where the bar stands under one of the labels and the number
        is printed once; () where the slide leaves a doubt."""
        wanted = _NUMBER_RE.search(figure)
        alike = [number for number in self.numbers if wanted and number.text.replace(",", "") == wanted[0].replace(",", "")]
        if len(alike) != 1 or self._is_table_row(alike[0]) or not self._is_named(alike[0], labels, over_only=True):
            return ()
        period = self._period_at(alike[0])
        # An axis is periods alone; with words on its line it is a table's heading, under a tile that is none of its.
        axis = next((row for row in range(alike[0].row + 1, len(self.lines)) if len(self.periods[row]) > 1), None)
        if not period or axis is None or self.titles[axis]:
            return ()
        # Two bars for one year are two measures': which is whose is told by colour (Muthoot's gross and net NPA).
        if others := self._bars(alike[0]):
            largest = max(others, key=_value)
            if _value(largest) >= _value(alike[0]) or not self._sums(alike[0], largest):
                return ()
        return period if any(period == months_period(piece.text) for piece in self.periods[axis]) else ()

    def _is_named(self, number: Piece, labels: list[str], over_only: bool = False) -> bool:
        captions = self._captions(number)[:1 if over_only else None]  # a tile's words are under or beside its number
        return not self._named_elsewhere(_words(labels[0]), captions) and any(self._fits(words, captions) for words in map(_words, labels))

    def _section(self, number: Piece, part: str) -> set[str] | None:
        """The words over a table's rows of parts, "Sales (MT)" over "Shrimp Feed" and "Shrimp Processing": they name the
        row's measure. An empty set where the row is another part's, None where the table is not laid out so."""
        if not part or not self._is_table_row(number):
            return None
        numbered = {piece.row for piece in self.numbers}
        row = next((row for row in range(number.row - 1, -1, -1) if self.titles[row] and row not in numbered), None)
        if row is None or self.periods[row]:
            return None
        end = next((at for at in range(number.row, len(self.titles)) if self.titles[at] and at not in numbered), len(self.titles))
        names = {at: _words(" ".join(title.text for title in self.titles[at])) for at in range(row + 1, end)}
        if not _words(part) or not any(_words(part) <= name for name in names.values()):
            return None
        return _words(" ".join(title.text for title in self.titles[row])) - _UNITS if _words(part) <= names[number.row] else set()

    def _fits(self, words: set[str], captions: list[set[str]]) -> bool:
        """Whether a caption is the label, and no other title on the slide is more so: a "Net Sugar Recovery" is not the
        number under "Sugar Recovery Pre-Sacrifice" beside it."""
        own = max((len(words & said) for said in captions), default=0)
        if not words or 2 * own <= len(words):
            return False
        return own == len(words) or own >= max((len(words & name) for name in self._names), default=0)

    def _named_elsewhere(self, words: set[str], captions: list[set[str]]) -> bool:
        """Whether a title on the slide is the label word for word, and it is not the one over the number."""
        return bool(words) and not any(words <= said for said in captions) and any(words <= name for name in self._names)

    def another_groups(self, figure: str, row_label: str, said: str) -> bool:
        """Whether the figure stands in a table's group of columns that ``said`` does not name.

        Where a heading repeats its columns ("Hotels Keys Hotels Keys", or the same quarters twice), what stands over
        each set says whose they are: owned, managed, total; Telangana, Andhra Pradesh. Taj's 5,124 rooms were the
        owned ones, of 13,849 (Indian Hotels, Q2 FY27). A total needs no name.
        """
        wanted, label = _NUMBER_RE.search(figure), _words(row_label)
        if wanted is None:
            return False
        judged = []
        for number in self.numbers:
            if number.text.replace(",", "") != wanted[0].replace(",", "") or not self._is_table_row(number):
                continue
            row = set().union(*(_words(title.text) for title in self.titles[number.row]))
            group = self._group_over(number) if label & row else None
            if group is not None:
                judged.append(not _TOTAL_RE.search(group) and not _words(group) & _words(said))
        return bool(judged) and all(judged)

    def _group_over(self, number: Piece) -> str | None:
        """What stands over the number's set of columns, None where the table has one set."""
        for row in range(number.row - 1, max(-1, number.row - ABOVE), -1):
            heads = [*self.periods[row], *(piece for piece in self.titles[row] if len(piece.text.split()) <= 2)]
            named = Counter(re.sub(r"\W", "", head.text.lower()) for head in heads)
            again = sorted((head for head in heads if named[re.sub(r"\W", "", head.text.lower())] > 1), key=lambda head: head.middle)
            sets = max(named.values(), default=0)
            if sets < 2 or len(again) < 4 or len(again) % sets:
                continue
            size = len(again) // sets
            spans = [(some[0].middle - some[0].width / 2, some[-1].middle + some[-1].width / 2)
                     for some in (again[at:at + size] for at in range(0, len(again), size))]
            over = [" ".join(piece.text for above in range(max(0, row - 3), row) for piece in self.titles[above]
                             if left - SLACK <= piece.middle <= right + SLACK) for left, right in spans]
            # Only where each set has a name of its own: a P&L's second set is the same quarters as a share of revenue.
            if not all(over) or len(set(over)) < len(over):
                return None
            return over[min(range(len(spans)), key=lambda at: max(spans[at][0] - number.middle, number.middle - spans[at][1], 0))]
        return None

    def _of_the_part(self, number: Piece, part: str) -> bool:
        """Whether a table's row is the part's: it names it, or is the total's where the figure is the company's."""
        label = " ".join(title.text for title in self.titles[number.row] if title.middle < number.middle)
        return bool(_words(part) & _words(label)) if part else not label or bool(_TOTAL_RE.search(label))

    def bears_out(self, figure: str, labels: list[str], period: str | None, part: str = "",
                  quarter: str | None = None) -> bool | None:
        """True where the number stands under one of the labels and over its period, False where over another period,
        None where the slide does not say. In a table whose columns are the measures the row must be the ``part``'s.
        A slide that prints no period is of the ``quarter`` its document reports."""
        wanted = _NUMBER_RE.search(figure)
        if wanted is None or period is None:
            return None
        printed = {name for row in self.periods for piece in row for name in months_period(piece.text)}
        alike = [number for number in self.numbers if number.text.replace(",", "") == wanted[0].replace(",", "")]
        contradicted = False
        for number in alike:
            section = self._section(number, part)
            named = self._is_named(number, labels) if section is None else any(
                words and section and (words <= section or section <= words) for words in map(_words, labels))
            if not named or (not part and self._slice(number)) or self._told_by_colour(number, part):
                continue
            periods = self._period_at(number)
            if not periods and self._is_table_row(number) and not self._of_the_part(number, part):
                continue
            # A slide of one period prints it once, over everything, or says only "as on 30th September".
            only = {period, *_wider(period)}
            if period in periods or (not periods and (printed <= only if printed else quarter in only)):
                return True
            contradicted = contradicted or bool(periods)
        # Beds that stayed 7,459 for three quarters are each quarter's, whichever of them is under the name.
        return False if contradicted and not any(self._over_period(number, period) for number in alike) else None

    def _told_by_colour(self, number: Piece, part: str) -> bool:
        """Whether only a legend says which of several numbers over one period is the part's: ICICI AMC's passives were
        read as its debt funds (Q2 FY27)."""
        if not part or self._is_table_row(number) or not self._axis_at(number) or not self._bars(number):
            return False
        top = [_words(line[0].text) for line in self.titles[:TITLE_LINES + 1] if len(line) == 1]
        return not any(_words(part) & said for said in (*self._captions(number), *top))

    def in_a_table(self, figure: str) -> bool:
        wanted = _NUMBER_RE.search(figure)
        return any(wanted and number.text.replace(",", "") == wanted[0].replace(",", "") and self._is_table_row(number) for number in self._bare)

    def contradicts(self, figure: str, period: str) -> bool:
        """Whether the figure stands in table rows only, and under other periods alone."""
        wanted = _NUMBER_RE.search(figure)
        alike = [number for number in self._bare if wanted and number.text.replace(",", "") == wanted[0].replace(",", "")]
        return bool(alike) and all(self._is_table_row(number) and self._period_at(number) for number in alike) and not any(
            self._over_period(number, period) for number in alike)

    def _over_period(self, number: Piece, period: str) -> bool:
        """Whether the number stands over the period, or over its year on a slide of the year to date ("YTD" over "FY27")."""
        over = self._period_at(number)
        return period in over or (self._to_date and period.startswith(("H1 ", "9M ")) and period[3:] in over)


def _wider(period: str) -> tuple[str, ...]:
    """The other names a quarter's end goes by: "Sep-26" is Q2's and the half year's."""
    quarter, _, year = period.rpartition(" ")
    return {"Q2": (f"H1 {year}",), "H1": (f"Q2 {year}",), "Q4": (year,), "": (f"Q4 {year}",)}.get(quarter, ())
