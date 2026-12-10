"""Finding what someone searches for in story text: the one way Ficary matches a search, used by the reader's Find, and to be used by the library's Find in stories and the command line.

Matt, 2026-12-09, asking for Find in the reader: "Remember when I said to model the reader after paperback". Then: "Is there a way, and would it be worth it, to wire a find thing into the entire program including the cli? ... Should it be more of a core part of the program than an addon?" So the matching lives here, with nothing about windows in it, and everything that searches story text asks it. A story found in the library is then found at the very place the reader's own Find lands on.

A search is some text and the three options Paperback's Find has: match case, match whole word, and use regular expressions. Plain text is found exactly as typed, spaces and punctuation included. Whole word means the match has no letter, digit or underscore straight before or after it, so "Mr." is found in "Mr. Smith" and "cat" is not found in "cats" (a plain \\b on each side, as Paperback has it, would miss "Mr." altogether). In a regular expression, ^ and $ match at the start and end of every paragraph, as they do in Notepad++, and not only at the ends of a whole chapter.

A match of no characters at all (a pattern such as "a*" matches nothing at every place) is never a find: there would be nothing to select, and Find Next would stay where it was. Matches always come in the order they are in the text and never overlap; a pattern that would search backwards, with the regex library's (?r), is refused, since the Direction setting says which way Find goes.

Regular expressions go through the regex library, not Python's own re module. A badly written pattern (the textbook one is "(a+)+b") can keep re busy for minutes or for ever over a long story, with Ficary frozen, and re can't be stopped. regex can be told to give up after a while, and is, here: a search that matches for longer than its time allows stops with TookTooLong. Paperback's matcher, Rust's, can't run away like that in the first place. Matt approved adding the library for this (2026-12-09). The time limit covers matching and nothing else: reading a story's chapters off the disk the first time is not counted, and can take seconds of its own in a very long story.
"""
from __future__ import annotations

import time
from contextlib import closing
from dataclasses import dataclass
from typing import Iterator, Optional

import regex

TIME_LIMIT_SECONDS = 5.0
"""How long one search may spend matching before it gives up. Finding a word in the longest story in Matt's library (13.5 million characters) takes about a third of a second on the homelab (measured 2026-12-09), so only a pattern that has run away, or one that matches nearly every character, gets near this."""

Span = tuple[int, int]
"""A match: where it starts and where it ends, as character indexes into the text searched."""


@dataclass(frozen=True)
class FindOptions:
    """How to match: the three choices the Find dialogs offer."""

    match_case: bool = False
    whole_word: bool = False
    regular_expression: bool = False


@dataclass(frozen=True)
class Search:
    """Something searched for: the text typed and the options it was searched with. F3 finds it again."""

    query: str
    options: FindOptions = FindOptions()


class FindError(Exception):
    """A search that can't be made or finished. The message says why, in words for the person searching."""


class BadPattern(FindError):
    """The text to find, read as a regular expression, isn't one Find can use."""


class TookTooLong(FindError):
    """Matching ran past its time."""


class TimeBudget:
    """The time a search has left for matching. One search shares one budget across every text it looks through, so a pattern that is slow in each of many chapters is stopped as surely as one that is slow in a single chapter."""

    def __init__(self, seconds: float = TIME_LIMIT_SECONDS):
        self.seconds = seconds
        self.seconds_left = seconds

    def time_for_one_call(self) -> float:
        """What the next call to the matcher may take. Raises TookTooLong when nothing is left."""
        if self.seconds_left <= 0:
            raise TookTooLong(took_too_long(self.seconds))
        return self.seconds_left

    def spend(self, seconds: float) -> None:
        self.seconds_left -= seconds


def took_too_long(seconds: float) -> str:
    """What to say when a search ran out of its ``seconds``."""
    return (
        f"The search stopped after {seconds:g} seconds without finishing. "
        "A regular expression that matches almost everything, or that tries many ways to match the same text, does this; "
        "try a narrower one."
    )


def is_empty_query(query: Optional[str]) -> bool:
    """Whether there is nothing to search for: no text, or only spaces."""
    return not (query or "").strip()


def pattern_for(query: str, options: FindOptions) -> str:
    """The regular expression that finds ``query`` with ``options``: the text itself when it is a regular expression, else the text with every character taken literally; inside a whole-word guard when whole words are asked for."""
    if options.regular_expression:
        core = query
    else:
        core = regex.escape(query)
    if not options.whole_word:
        return core
    # No word character just before or just after: unlike \b on each side, this works for text that starts or ends with punctuation.
    return rf"(?<!\w)(?:{core})(?!\w)"


class Matcher:
    """A search, ready to look through text: ``query`` matched with ``options``. Raises BadPattern when the query is meant as a regular expression and isn't one Find can use.

    Matching lets go of Python's lock while it works, so the rest of Ficary's threads go on meanwhile: the reader says "Searching" during a slow match, and the screen reader's speech isn't held up. Story text is a str, which can't change under the match, the one thing the regex library asks of text it matches that way. Asked not to (concurrent=False), the regex library holds the lock for as long as a match takes, five seconds for one that runs away."""

    def __init__(self, query: str, options: FindOptions):
        self.query = query
        self.options = options
        flags = regex.MULTILINE
        if not options.match_case:
            flags |= regex.IGNORECASE
        try:
            self._pattern = regex.compile(pattern_for(query, options), flags)
        except regex.error as error:
            raise BadPattern(f"That isn't a regular expression Ficary can search with: {error}.") from error
        # (?r) makes the regex library hand matches back from the end of the text to its start, wherever in the pattern it is written; everything below counts on them coming in order.
        if self._pattern.flags & regex.REVERSE:
            raise BadPattern("That regular expression searches backwards ((?r)), which Find can't use. Choose Up under Direction instead.")

    def iter_spans(self, text: str, budget: TimeBudget, start: int = 0) -> Iterator[Span]:
        """Every match in ``text`` that starts at or after ``start``, in order, none of them empty and none overlapping another. What comes before ``start`` still counts as what is around a match, so a whole word isn't found in the middle of one.

        The time this takes, the caller's own time between matches included, is spent from ``budget``, so a whole-story Find All is held to the budget as a whole. The regex library's time limit runs on the clock from the first match asked for, but it only looks at the clock while it is matching, and finding that a text has no more matches can take it no time at all. So the clock is looked at here too, each time the caller asks for the next match, and the search stops with TookTooLong once the time is gone, whether it went on matching or on what the caller did with the matches."""
        timeout = budget.time_for_one_call()
        started = time.monotonic()
        deadline = started + timeout
        try:
            for match in self._pattern.finditer(text, start, concurrent=True, timeout=timeout):
                match_start, match_end = match.span()
                if match_end > match_start:
                    yield match_start, match_end
                    if time.monotonic() >= deadline:
                        raise TookTooLong(took_too_long(budget.seconds))
        except TimeoutError as error:
            raise TookTooLong(took_too_long(budget.seconds)) from error
        finally:
            budget.spend(time.monotonic() - started)

    def first_in(self, text: str, budget: TimeBudget, start: int = 0) -> Optional[Span]:
        """The first match in ``text`` that starts at or after ``start``, or None."""
        if start >= len(text):
            return None
        with closing(self.iter_spans(text, budget, max(0, start))) as spans:
            for span in spans:
                return span
        return None

    def last_in(self, text: str, budget: TimeBudget, end: Optional[int] = None) -> Optional[Span]:
        """The last match in ``text`` that ends at or before ``end`` (the end of the text when None), or None: going back, the one before ``end``, as Paperback's Find Previous finds it.

        The text is matched from its start with nothing cut off: cut off at ``end``, the text would end where it doesn't, and "cats" cut after its "t" would end in the whole word "cat". Matches come in order without overlapping, so the first to end past ``end`` means none after it can end before it."""
        if end is None:
            end = len(text)
        if end <= 0:
            return None
        last = None
        with closing(self.iter_spans(text, budget)) as spans:
            for span in spans:
                if span[1] > end:
                    break
                last = span
        return last

    def count_in(self, text: str, budget: TimeBudget) -> int:
        """How many matches ``text`` holds."""
        with closing(self.iter_spans(text, budget)) as spans:
            return sum(1 for _span in spans)
