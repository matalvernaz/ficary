"""The reader's story as one continuous text: which chapters are in the text box, and where each one starts in it.

Matt, 2026-12-04: "every chapter opens in a separate panel, so once say all has finished one chapter I'd manually have to switch to the next one. Look at things like paperback for examples of how I want this to work." So the reader shows the story as one text, the way Paperback shows a book, and a screen reader's say-all reads from one chapter straight into the next. The chapter list, Jump to, bookmarks and the [ and ] keys move the caret within that text instead of swapping one chapter for another.

A long story does not go into the text box whole. Windows' rich edit box, the one NVDA reads, lays out everything up to the caret again whenever its text changes; Paperback measured 30 to 90 ms at the start of a 16.5-million-character book and 27 seconds at its end, and about 2 seconds to load half a million characters of plain text. Many of the stories in Matt's library run to millions of characters. So, as Paperback does, a story longer than WHOLE_STORY_CHARACTERS loads a stretch of whole chapters around the reading position, about WINDOW_CHARACTERS long, and more chapters are added to the end of it as the reader nears the end of what is loaded. Adding to the end changes no position a screen reader is holding, so a say-all reads straight on into them. Taking chapters off the front would move every position, so that only happens when the reader moves by hand (see ``needs_reload_behind``).

Every position here is counted the way the text box counts. On Windows and on a Mac that is in UTF-16 units, so a character outside the Basic Multilingual Plane (an emoji, or the "fancy" letters some authors use) counts as two; on Linux every character counts as one. Python counts characters, so ``utf16_length`` converts.

Saved reading positions and bookmarks keep the meaning they have always had: a chapter number, and an offset into that chapter as the reader lays it out (its heading, a blank line, then the chapter's text), counted in the text box's units. That is exactly what the reader stored when it showed one chapter at a time, so places saved by older versions still land where they were.

Nothing here touches wx, so all of it can be tested without a display.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Optional

WINDOW_CHARACTERS = 500_000
"""About how much of a long story is loaded at once: half before the reading position and half after it. Paperback's figure (its WINDOW_LEN), which keeps loading to a couple of seconds on Windows."""

WHOLE_STORY_CHARACTERS = 750_000
"""A story no longer than this is loaded whole, so nothing about it ever has to be loaded again while it is read. Paperback's WHOLE_DOCUMENT_LEN, one and a half windows."""

MARGIN_CHARACTERS = WINDOW_CHARACTERS // 4
"""How close the caret gets to the end of what is loaded before more is added, and how close it gets to the start of what is loaded, when the story goes back further, before what is loaded is centred on it again. A quarter of a window, as Paperback has it: at a reading speed of a few hundred words a minute that is the best part of an hour of reading."""

EXTEND_CHARACTERS = WINDOW_CHARACTERS // 2
"""About how much is added to the end of what is loaded at a time. More than the margin, so a steady read forward adds once per this much rather than on nearly every check."""

GROWN_CHARACTERS = WINDOW_CHARACTERS * 2
"""Past this, what is loaded has grown well beyond a window by being added to while the story was read, and is cut back to a window around the caret before anything that makes the text box lay its text out again (a new font size, a new theme, a resized window). Laying out a few million characters again takes the rich edit box tens of seconds; reading on through them costs it next to nothing."""

CHAPTER_SEPARATOR = "\n\n"
"""What stands between one chapter's last line and the next chapter's heading: a blank line, the same as between paragraphs."""

HEADING_SEPARATOR = "\n\n"
"""What stands between a chapter's heading and its text: a blank line. The reader has always laid a chapter out this way, and saved positions count it."""

_DROPPED_BY_RICH_EDIT = re.compile("[\x00￹-￿]")
"""Characters Windows' rich edit box drops or cuts the text at, which would move every position after them. Paperback found that the box silently drops U+FFF9 to U+FFFF (U+FFFD, the replacement character, turns up wherever a site sent malformed text); a NUL ends a string in Windows' own calls. Each becomes a space, so the text keeps its length."""

_LINE_BREAK = re.compile("\r\n?")
"""A Windows (CR LF) or old Mac (CR) line break. The rich edit box keeps either as one paragraph mark, where Python counts CR LF as two characters."""


def utf16_length(text: str) -> int:
    """How many UTF-16 units ``text`` takes: how Windows' and a Mac's text boxes count it."""
    return len(text.encode("utf-16-le")) // 2


def character_length(text: str) -> int:
    """How many characters ``text`` has: how Linux's text box counts it."""
    return len(text)


def measure_for_platform(platform: str) -> Callable[[str], int]:
    """The way the text box on ``platform`` (a ``wx.Platform`` value) counts text."""
    if platform in ("__WXMSW__", "__WXOSX__", "__WXMAC__"):
        return utf16_length
    return character_length


def clean_for_text_box(text: str) -> str:
    """``text`` with every character the text box would drop, cut at or count differently made safe (see ``_DROPPED_BY_RICH_EDIT`` and ``_LINE_BREAK``). Every character but a CR that ends up as part of a line break keeps its place, so an offset into the text means the same before and after."""
    without_dropped = _DROPPED_BY_RICH_EDIT.sub(" ", text)
    return _LINE_BREAK.sub("\n", without_dropped)


def index_for_units(text: str, units: int, measure: Callable[[str], int]) -> int:
    """The character index in ``text`` that is ``units`` text-box units from its start. A position between the two units of one character (which no caret can be at: Windows' box puts it before the character) counts as the character after it."""
    if units <= 0:
        return 0
    if measure(text) == len(text):
        return min(units, len(text))
    counted = 0
    for index, character in enumerate(text):
        if counted >= units:
            return index
        counted += measure(character)
    return len(text)


@dataclass
class ChapterBlock:
    """One chapter as it sits in the text box: its heading, a blank line, then its text.

    ``start`` and ``length`` are in the text box's units; ``body_start`` is how far into the block, in those units, the chapter's text begins."""

    number: int
    heading: str
    body: str
    start: int = 0
    length: int = 0
    body_start: int = 0

    @property
    def text(self) -> str:
        return f"{self.heading}{HEADING_SEPARATOR}{self.body}"

    @property
    def end(self) -> int:
        return self.start + self.length

    def measure_with(self, measure: Callable[[str], int]) -> None:
        """Count this block's length and where its text begins, the way the text box will."""
        self.body_start = measure(f"{self.heading}{HEADING_SEPARATOR}")
        self.length = self.body_start + measure(self.body)


def make_block(number: int, heading: str, body: str) -> ChapterBlock:
    """A chapter ready for the text box, its heading and text cleaned of what the box would mangle."""
    return ChapterBlock(
        number=number,
        heading=clean_for_text_box(heading).replace("\n", " "),
        body=clean_for_text_box(body),
    )


class LoadedChapters:
    """The run of whole chapters that is in the text box right now, and where each one starts there.

    The chapters always run without a gap, from ``first`` to ``last``. The text box holds each one's block, with ``CHAPTER_SEPARATOR`` between each and the next."""

    def __init__(self, measure: Callable[[str], int]):
        self.measure = measure
        self.blocks: list[ChapterBlock] = []
        self._separator_length = measure(CHAPTER_SEPARATOR)

    # What is loaded

    @property
    def first(self) -> int:
        return self.blocks[0].number if self.blocks else 0

    @property
    def last(self) -> int:
        return self.blocks[-1].number if self.blocks else 0

    @property
    def end(self) -> int:
        """Where the loaded text ends: the text box's last position."""
        return self.blocks[-1].end if self.blocks else 0

    def __contains__(self, number: int) -> bool:
        return bool(self.blocks) and self.first <= number <= self.last

    def block(self, number: int) -> Optional[ChapterBlock]:
        """The loaded block of chapter ``number``, or None when that chapter is not loaded."""
        if number not in self:
            return None
        return self.blocks[number - self.first]

    # Filling

    def replace(self, blocks: list[ChapterBlock]) -> str:
        """Make ``blocks`` (whole chapters, in order, without a gap) the loaded chapters. Returns the text for the text box."""
        self._check_run(blocks, after=None)
        self.blocks = []
        return self._place(blocks)

    def append(self, blocks: list[ChapterBlock]) -> str:
        """Add ``blocks``, the chapters straight after the last loaded one, to the end. Returns the text to add to the end of the text box, separator included."""
        if not blocks:
            return ""
        self._check_run(blocks, after=self.last if self.blocks else None)
        had_blocks = bool(self.blocks)
        placed = self._place(blocks)
        return f"{CHAPTER_SEPARATOR}{placed}" if had_blocks else placed

    def _check_run(self, blocks: list[ChapterBlock], *, after: Optional[int]) -> None:
        numbers = [block.number for block in blocks]
        expected_first = numbers[0] if after is None else after + 1
        if numbers != list(range(expected_first, expected_first + len(numbers))):
            raise ValueError(f"Chapters must follow on without a gap; got {numbers} after {after}.")

    def _place(self, blocks: list[ChapterBlock]) -> str:
        position = self.end + self._separator_length if self.blocks else 0
        for block in blocks:
            block.measure_with(self.measure)
            block.start = position
            position = block.end + self._separator_length
            self.blocks.append(block)
        return CHAPTER_SEPARATOR.join(block.text for block in blocks)

    # Positions

    def block_at(self, position: int) -> Optional[ChapterBlock]:
        """The chapter a text-box position is in. A position in the blank lines between two chapters belongs to the chapter before them."""
        if not self.blocks:
            return None
        low = 0
        high = len(self.blocks) - 1
        while low < high:
            middle = (low + high + 1) // 2
            if self.blocks[middle].start <= position:
                low = middle
            else:
                high = middle - 1
        return self.blocks[low]

    def locate(self, position: int) -> Optional[tuple[int, int]]:
        """A text-box position as a chapter number and an offset into that chapter's block: what a saved position or bookmark holds."""
        block = self.block_at(position)
        if block is None:
            return None
        offset = max(0, min(position - block.start, block.length))
        return block.number, offset

    def position_of(self, number: int, offset: int = 0) -> Optional[int]:
        """The text-box position of an offset into chapter ``number``'s block, kept inside the block; None when that chapter is not loaded."""
        block = self.block(number)
        if block is None:
            return None
        return block.start + max(0, min(offset, block.length))

    def body_position(self, number: int, index: int) -> Optional[int]:
        """The text-box position of character ``index`` of chapter ``number``'s text (not its heading), as the app voice counts it; None when that chapter is not loaded."""
        block = self.block(number)
        if block is None:
            return None
        index = max(0, min(index, len(block.body)))
        return block.start + block.body_start + self.measure(block.body[:index])

    def body_index(self, number: int, offset: int) -> int:
        """The character index into chapter ``number``'s text of an offset into its block: where the app voice should start reading. 0 for an offset in the heading."""
        block = self.block(number)
        if block is None:
            return 0
        return index_for_units(block.body, offset - block.body_start, self.measure)

    # Moving between chapters

    def chapter_start_before(self, position: int) -> Optional[int]:
        """The number of the loaded chapter whose heading is the nearest one before ``position``, or None when the first loaded chapter's heading is at or after it."""
        block = self.block_at(position)
        if block is None:
            return None
        if block.start < position:
            return block.number
        if block.number > self.first:
            return block.number - 1
        return None

    def chapter_start_after(self, position: int) -> Optional[int]:
        """The number of the loaded chapter whose heading is the nearest one after ``position``, or None when there is none loaded."""
        block = self.block_at(position)
        if block is None:
            return None
        if position < block.start:
            return block.number
        if block.number < self.last:
            return block.number + 1
        return None

    # When to load more, or load again

    def needs_more_after(self, position: int, chapter_count: int) -> bool:
        """Whether the caret has come close enough to the end of what is loaded, with more of the story after it, that the next chapters should be added."""
        return bool(self.blocks) and self.last < chapter_count and self.end - position < MARGIN_CHARACTERS

    def needs_reload_behind(self, position: int) -> bool:
        """Whether the caret has come close enough to the start of what is loaded, with more of the story before it, that what is loaded should be centred on it again. Only asked after a move made by hand: reloading moves every position, and a say-all in progress would lose its place."""
        return bool(self.blocks) and self.first > 1 and position - self.blocks[0].start < MARGIN_CHARACTERS

    def has_grown(self) -> bool:
        """Whether what is loaded has grown past ``GROWN_CHARACTERS`` by being added to."""
        return self.end > GROWN_CHARACTERS


def plan_window(
    target: int,
    chapter_count: int,
    length_of: Callable[[int], int],
    *,
    window: int = WINDOW_CHARACTERS,
    whole_story: int = WHOLE_STORY_CHARACTERS,
) -> tuple[int, int]:
    """The first and last chapter to load so that chapter ``target`` can be read: the whole story when it comes to no more than ``whole_story``, otherwise whole chapters around ``target`` until about half of ``window`` lies on each side of it, or all that there is on one side and the rest on the other.

    ``length_of(number)`` is the length of a chapter's block in the text box's units; asking it loads that chapter, so as few are asked as will do."""
    target = max(1, min(target, chapter_count))
    lengths = {target: length_of(target)}
    first = last = target
    loaded = lengths[target]

    # Load outward from the target, alternating sides, until either the
    # whole story is in or more than a whole story's worth is.
    while loaded <= whole_story and (first > 1 or last < chapter_count):
        if last < chapter_count:
            last += 1
            lengths[last] = length_of(last)
            loaded += lengths[last]
        if loaded <= whole_story and first > 1:
            first -= 1
            lengths[first] = length_of(first)
            loaded += lengths[first]
    if first == 1 and last == chapter_count and loaded <= whole_story:
        return first, last

    # Too long to load whole: about half a window either side of the
    # target, sliding over to the other side where one side runs out.
    half = window // 2
    before = after = 0
    first = last = target
    while first > 1 and before < half:
        first -= 1
        before += _length(lengths, length_of, first)
    while last < chapter_count and after < half + max(0, half - before):
        last += 1
        after += _length(lengths, length_of, last)
    while first > 1 and before + after < window:
        first -= 1
        before += _length(lengths, length_of, first)
    return first, last


def plan_more_after(
    last: int,
    chapter_count: int,
    length_of: Callable[[int], int],
    *,
    amount: int = EXTEND_CHARACTERS,
) -> tuple[int, int]:
    """The chapters to add after chapter ``last``: whole chapters until about ``amount`` is added, or the story ends. An empty run (first after last) when there is nothing more."""
    first = last + 1
    added = 0
    end = last
    while end < chapter_count and added < amount:
        end += 1
        added += length_of(end)
    return first, end


def _length(lengths: dict[int, int], length_of: Callable[[int], int], number: int) -> int:
    if number not in lengths:
        lengths[number] = length_of(number)
    return lengths[number]
