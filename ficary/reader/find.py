"""Find in the story open in the reader: through the whole story, not only the stretch of it loaded in the text box, the way Paperback's Find searches a whole book.

Matt, 2026-12-09: "In ficary, there is no find in the reader at all. Remember when I said to model the reader after paperback". It is Paperback's Find with two things from Notepad's that Matt asked for: a direction (up or down) and a choice of whether to wrap round at the ends of the story. F3 finds again the way the direction says and Shift+F3 the other way. Find All lists every paragraph with a match in it.

A place in the story is a chapter number and a character index into that chapter's text as the reader lays it out: its heading, a blank line, then its text (``ChapterBlock.text`` in document.py). The reader turns those into text-box positions; nothing here knows about the text box, so all of it can be tested without a window.

Chapters are asked for one at a time, as the search comes to them (``text_of``), so a find that matches near the reading place reads no more of a long story than it has to. A search never matches across two chapters.

Which paragraph a match is in: a line runs from just after one line break up to and including the line break that ends it, and a match belongs to the first line it touches that has more than spaces in it. A match of nothing but line breaks and spaces belongs to no paragraph. So a regular expression that starts on a blank line and runs into a paragraph is in that paragraph, which is what Find All lists and what is said when Find lands on it.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from ..text_find import Matcher, TimeBudget

ROW_CHARACTERS = 160
"""At most how many characters of its paragraph a Find All row shows, around its match. A row of a whole paragraph would have the screen reader read up to a thousand characters of it before getting to the match."""

ELLIPSIS = "…"


@dataclass(frozen=True, order=True)
class Place:
    """A place in the story: a chapter number and a character index into that chapter's text as laid out (heading, blank line, text)."""

    chapter: int
    index: int


@dataclass(frozen=True)
class Found:
    """A match: its chapter, where in that chapter's text it starts and ends, and whether the search went round past an end of the story to reach it."""

    chapter: int
    start: int
    end: int
    wrapped: bool = False


def find_in_story(
    matcher: Matcher,
    budget: TimeBudget,
    *,
    chapter_count: int,
    text_of: Callable[[int], str],
    origin: Place,
    forward: bool,
) -> Optional[Found]:
    """The nearest match after ``origin`` going ``forward``, or before it going back. When there is none that way, the first from the other end of the story, marked ``wrapped``: without Wrap around it is not gone to, but it tells "no more matches this way" from "no match anywhere". None when the story has no match at all.

    Forward, a match counts when it starts at or after ``origin``; back, when it ends at or before ``origin``. So with a match selected, F3 starts from its end and Shift+F3 from its start, and neither finds the same match again, unless it is the only one: then going round comes back to it, as it does in Paperback and Notepad."""
    if chapter_count < 1:
        return None
    here = max(1, min(origin.chapter, chapter_count))
    if forward:
        return _find_forward(matcher, budget, chapter_count, text_of, here, origin.index)
    return _find_back(matcher, budget, chapter_count, text_of, here, origin.index)


def _find_forward(matcher, budget, chapter_count, text_of, here, index) -> Optional[Found]:
    # The rest of the chapter the search starts in, then the chapters after it.
    span = matcher.first_in(text_of(here), budget, max(0, index))
    if span is not None:
        return Found(here, span[0], span[1])
    for number in range(here + 1, chapter_count + 1):
        span = matcher.first_in(text_of(number), budget)
        if span is not None:
            return Found(number, span[0], span[1])
    # Round from the start of the story, as far as the chapter the search started in. A match there after the starting place would have been found already, so one found there now starts before it.
    for number in range(1, here + 1):
        span = matcher.first_in(text_of(number), budget)
        if span is not None:
            return Found(number, span[0], span[1], wrapped=True)
    return None


def _find_back(matcher, budget, chapter_count, text_of, here, index) -> Optional[Found]:
    # The chapter the search starts in, up to the starting place, then the chapters before it.
    span = matcher.last_in(text_of(here), budget, max(0, index))
    if span is not None:
        return Found(here, span[0], span[1])
    for number in range(here - 1, 0, -1):
        span = matcher.last_in(text_of(number), budget)
        if span is not None:
            return Found(number, span[0], span[1])
    # Round from the end of the story, as far back as the chapter the search started in.
    for number in range(chapter_count, here - 1, -1):
        span = matcher.last_in(text_of(number), budget)
        if span is not None:
            return Found(number, span[0], span[1], wrapped=True)
    return None


@dataclass(frozen=True, slots=True)
class FoundLine:
    """A Find All row: one paragraph with a match in it. Its chapter, where the paragraph starts and ends in that chapter's text (the end is where its line break is), and the match Go goes to: the paragraph's first, or in the chapter being read, its first at or after the reading place when it has one there.

    Only that is kept, not every match: a regular expression such as "." matches every character, millions of them in a long story, where a story has only tens of thousands of paragraphs."""

    chapter: int
    line_start: int
    line_end: int
    match_start: int
    match_end: int


@dataclass(frozen=True)
class AllFound:
    """What Find All found: a row for every paragraph with a match, in story order, and the row the list starts on."""

    lines: list[FoundLine]
    first_row: int


def find_all_in_story(
    matcher: Matcher,
    budget: TimeBudget,
    *,
    chapter_count: int,
    text_of: Callable[[int], str],
    origin: Place,
) -> AllFound:
    """Every paragraph in the story with a match in it, in story order: what Find All lists. The list starts on the first row with a match at or after ``origin``, the reading place, as Paperback's does; on the first row when there is none after it.

    Each chapter is matched once from its start, so the matches are exactly the ones F3 stops at going down from the chapter's start; a later match in the same paragraph only counts for which match Go goes to."""
    lines: list[FoundLine] = []
    for number in range(1, chapter_count + 1):
        text = text_of(number)
        # Where the paragraph of this chapter's last row ends: a match starting at or before it is in that paragraph.
        row_paragraph_end = -1
        for start, end in matcher.iter_spans(text, budget):
            if start <= row_paragraph_end:
                row = lines[-1]
                # The first match at or after the reading place, in the paragraph it is in, is the one Go goes to there.
                if number == origin.chapter and row.match_start < origin.index <= start:
                    lines[-1] = FoundLine(number, row.line_start, row.line_end, start, end)
                continue
            paragraph = owning_line(text, start, end)
            if paragraph is None:
                continue
            lines.append(FoundLine(number, paragraph[0], paragraph[1], start, end))
            row_paragraph_end = paragraph[1]
    return AllFound(lines, _first_row_from(lines, origin))


def _first_row_from(lines: list[FoundLine], origin: Place) -> int:
    for row, line in enumerate(lines):
        if Place(line.chapter, line.match_start) >= origin:
            return row
    return 0


def line_around(text: str, index: int) -> tuple[int, int]:
    """Where the line (in a story, the paragraph) that holds character ``index`` starts, and where its line break is (the end of the text when it has none). A line break belongs to the line it ends."""
    start = text.rfind("\n", 0, index) + 1
    end = text.find("\n", index)
    if end == -1:
        end = len(text)
    return start, end


def owning_line(text: str, start: int, end: int) -> Optional[tuple[int, int]]:
    """The paragraph the match from ``start`` to ``end`` is in, as ``line_around`` gives it: the first line the match touches that has more than spaces in it. None for a match of nothing but line breaks and spaces."""
    line_start, line_end = line_around(text, start)
    while True:
        if text[line_start:line_end].strip():
            return line_start, line_end
        next_start = line_end + 1
        # The match holds no character of the next line.
        if next_start >= end:
            return None
        line_start = next_start
        line_end = text.find("\n", line_start)
        if line_end == -1:
            line_end = len(text)


def paragraph_to_say(text: str, start: int, end: int) -> Optional[str]:
    """The paragraph the match from ``start`` to ``end`` is in, as one line with its spacing tidied: what the reader says after Find lands on it, as Paperback says the line it found. None when the match is in no paragraph."""
    paragraph = owning_line(text, start, end)
    if paragraph is None:
        return None
    return " ".join(text[paragraph[0]:paragraph[1]].split())


def snippet(text: str, line: FoundLine, *, width: int = ROW_CHARACTERS) -> str:
    """The paragraph of ``line`` as a Find All row shows it: whole when it is ``width`` characters or shorter, else at most ``width`` of them around its match, cut at spaces where it can be, with an ellipsis where it was cut. However long the match, the row stays that short; Go still selects all of the match."""
    paragraph_start = line.line_start
    paragraph_end = line.line_end
    if paragraph_end - paragraph_start <= width:
        return " ".join(text[paragraph_start:paragraph_end].split())
    # The part of the match in this paragraph: one that began on a blank line before it is shown from the paragraph's start.
    match_start = min(max(line.match_start, paragraph_start), paragraph_end)
    match_end = min(max(line.match_end, match_start), paragraph_end)
    match_length = match_end - match_start
    # A few words before the match, when the match leaves room for them.
    before = 0
    if match_length < width:
        before = min(width // 3, width - match_length)
    cut_start = max(paragraph_start, match_start - before)
    cut_end = min(paragraph_end, cut_start + width)
    # Cut at spaces rather than in the middle of a word: after the last space before the match, and at the last space after it that fits.
    if cut_start > paragraph_start:
        space = text.find(" ", cut_start, match_start)
        if space != -1:
            cut_start = space + 1
    if cut_end < paragraph_end:
        space = text.rfind(" ", min(match_end, cut_end), cut_end)
        if space > cut_start:
            cut_end = space
    shown = " ".join(text[cut_start:cut_end].split())
    if cut_start > paragraph_start:
        shown = ELLIPSIS + shown
    if cut_end < paragraph_end:
        shown = shown + ELLIPSIS
    return shown


def row_label(heading: str, text: str, line: FoundLine) -> str:
    """A Find All row: the chapter's heading, then the words around the match, as Paperback's rows give the page and then the line. A match in the heading itself is the heading alone."""
    if line.line_start == 0:
        return heading
    return f"{heading}: {snippet(text, line)}"
