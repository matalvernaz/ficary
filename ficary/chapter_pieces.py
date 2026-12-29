"""A chapter taken apart into its top-level pieces, for the passes that
remove author's notes from it.

A pass picks a run of pieces; :class:`ChapterPieces` decides whether
that run may be removed at all, by what is in it, and removes it.
"""

from __future__ import annotations

import logging

from bs4 import NavigableString, Tag

from .note_text import (
    _CLOSING_NOTE_SHARE,
    _NOTE_ALWAYS_SMALL_WORDS,
    _NOTE_MAX_WORDS,
    _STORY_DIALOGUE_LINES,
    _dialogue_line_count,
    _seen_text,
    _word_count,
)

logger = logging.getLogger(__name__)


class ChapterPieces:
    """The pieces of one parsed chapter. A piece is ``(kind, node)``,
    where the kind is "tag" or "text"."""

    def __init__(self, soup):
        self._soup = soup
        # Pieces already removed, by identity. A span can reach back
        # over them. They must not be counted again, and a stock phrase
        # in one of them is not a signal about what is left.
        self._dropped: set[int] = set()

    def top_level(self) -> list:
        """The pieces as the chapter stands now, so the passes can
        index into dividers without looking again after a removal."""
        pieces = []
        for child in self._soup.children:
            if isinstance(child, NavigableString):
                if child.strip():
                    pieces.append(("text", child))
            elif isinstance(child, Tag):
                pieces.append(("tag", child))
        return pieces

    def words(self) -> int:
        """How many words the chapter holds at this moment, with
        everything removed so far left out."""
        return sum(
            _word_count(_seen_text(child)) for child in self._soup.children
        )

    def refused(self, span_words: int, where: str, why: str) -> None:
        """Put on record that a span was left in, so "why is that note
        still in my book" has an answer in the log."""
        logger.debug(
            "Note stripping left %d words %s in place: %s "
            "(the chapter has %d).",
            span_words, where, why, self.words(),
        )

    def is_dropped(self, node) -> bool:
        return id(node) in self._dropped

    def drop(self, items) -> None:
        """Remove ``items`` from the chapter."""
        for kind, node in self.still_there(items):
            self._dropped.add(id(node))
            if kind == "tag":
                node.decompose()
            else:
                node.extract()

    def still_there(self, items) -> list:
        """``items`` without the ones already removed."""
        return [item for item in items if id(item[1]) not in self._dropped]

    def may_remove(self, items, where: str, closing_limit: int = 0) -> bool:
        """Whether what is left of ``items`` may be removed as a note.
        ``where`` names the span for the log when it may not.

        ``closing_limit`` is for the passes that go by what a span says
        and not by a banner beside it: the span may hold no more than
        that many words, and must be the smaller part of the chapter by
        a wide margin.
        """
        nodes = [node for _kind, node in self.still_there(items)]
        span_words = sum(_word_count(_seen_text(node)) for node in nodes)
        why = None
        if span_words > _NOTE_MAX_WORDS:
            why = "more words than a note holds"
        elif _dialogue_line_count(nodes) >= _STORY_DIALOGUE_LINES:
            why = "it holds lines of dialogue"
        elif closing_limit and span_words > closing_limit:
            why = "more words than a closing note holds"
        elif (
            closing_limit
            and span_words > _NOTE_ALWAYS_SMALL_WORDS
            and span_words * _CLOSING_NOTE_SHARE > self.words()
        ):
            why = "it is more than a third of the chapter"
        if why is not None:
            self.refused(span_words, where, why)
        return why is None
