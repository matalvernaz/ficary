"""What one section of a chapter, the text between two dividers, reads
as: story, a joke scene, or the author talking.

:mod:`ficary.note_sections` walks the sections and decides what goes.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from itertools import takewhile

from .author_signs import (
    _ANONYMOUS_REVIEWER,
    _ANSWER_RE,
    _LABELLED_LINE_RE,
    _SIGN_OFF_REACH,
    _USER_NAME_RE,
    AuthorSigns,
    is_thought_or_letter,
)
from .fic_talk import (
    fic_talk,
    is_fic_talk_of_the_author,
    may_be_fic_talk,
)
from .note_text import (
    _CLOSING_NOTE_MAX_WORDS,
    _HARD_NOTE_KEYWORDS,
    _STORY_DIALOGUE_LINES,
    _has_stock_phrase,
    _holds_a_picture,
    _dialogue_line_count,
    _narration_holds_any,
    _paragraph_lines,
    _word_count,
)

# "NOTE:-" or "End Notes" on a line by itself is the head of a note.
_NOTE_LABEL_RE = re.compile(r"^\W*(?:end\s+)?notes?\W*$", re.IGNORECASE)
_OMAKE_RE = re.compile(r"^\W*omakes?\b", re.IGNORECASE)

# How sure a section's own text makes us that it is a note.
_NO_SIGN = 0
_LEANS = 1
_SURE = 2

# "Mum: Are you coming home?" is labelled with a name, and a name is no
# longer than this.
_NAME_MAX_WORDS = 3
# The most words of a line that may stand between two lines of the
# author's own and be taken for theirs as well.
_ASIDE_MAX_WORDS = 15


def _is_answered_once(names: list[str]) -> bool:
    """Whether ``names`` are people being answered and not people
    talking to each other, who would each speak again and again."""
    named = [n.lower() for n in names if n.lower() != _ANONYMOUS_REVIEWER]
    return len(set(named)) * 3 >= len(named) * 2


@dataclass(frozen=True)
class _Section:
    """What lies between two dividers. ``items`` opens with the divider
    above it, which goes when the section goes.

    ``has_stock_phrase`` is for the text under a chapter's last divider
    when one of the stock phrases, "next chapter" among them, has given
    it away. There a line that holds one is the note's. In any other
    section "The next chapter was blank" may be a line of the story."""

    items: list
    has_stock_phrase: bool = False

    @property
    def lines(self) -> list[str]:
        return [line for item in self.items for line in _item_lines(item)]

    @property
    def words(self) -> int:
        return sum(map(_word_count, self.lines))

    def reads_as_story(self) -> bool:
        nodes = [node for _kind, node in self.items]
        return (
            _dialogue_line_count(nodes) >= _STORY_DIALOGUE_LINES
            or self.words > _CLOSING_NOTE_MAX_WORDS
        )

    def is_omake(self, signs: AuthorSigns) -> bool:
        """Whether it is a joke scene: headed so, or written as a
        script the story's own characters speak in. In a script
        somebody speaks twice. In a list of spells and what they do,
        whose names the characters say too, nothing is listed twice."""
        lines = self.lines
        if lines and _OMAKE_RE.match(lines[0]):
            return True
        labels = (_LABELLED_LINE_RE.match(line) for line in lines)
        spoken = Counter(
            label.group(1) for label in labels
            if label and signs.is_character(label.group(1))
        )
        return (
            spoken.total() * 2 > len(lines)
            and max(spoken.values()) >= _STORY_DIALOGUE_LINES
        )

    def is_signed(self, signs: AuthorSigns) -> bool:
        return any(signs.signs(line) for line in self.lines[-_SIGN_OFF_REACH:])

    def note_strength(self, signs: AuthorSigns) -> int:
        """How sure its text makes us that it is a note."""
        if self.is_signed(signs):
            return _SURE
        lines = self.lines
        found = (
            len({phrase for line in lines for phrase in fic_talk(line, signs)})
            + any(may_be_fic_talk(line, signs) for line in lines)
            + self.answers_reviewers(signs)
        )
        if not found and _narration_holds_any(self.items, _HARD_NOTE_KEYWORDS):
            found = _LEANS
        return min(found, _SURE)

    def answers_reviewers(self, signs: AuthorSigns) -> bool:
        """Whether most of it is answers, one to a reviewer. Messages
        between people in the story can look the same, so somebody in
        it has to go by the kind of name a web site gives, and even
        then this is one sign of a note and not proof of it."""
        lines = self.lines
        answered = [name for name in map(signs.reviewer_in, lines) if name]
        return (
            len(answered) * 2 > len(lines)
            and _is_answered_once(answered)
            and any(map(_USER_NAME_RE.search, answered))
        )

    def may_hold_story(self, signs: AuthorSigns) -> bool:
        """Whether anything in it could be the story's: a picture, or a
        line that nothing marks as the author's own. No kind of line is
        left out. A list of names reads like one of patrons and like a
        poem, and "[The ward has fallen.]" is how magic speaks."""
        return self._may_be_story(
            self.items, signs, self.answers_reviewers(signs),
        )

    def _may_be_story(self, items: list, signs: AuthorSigns, answers: bool) -> bool:
        """:meth:`may_hold_story` for some of the section's items.
        ``answers`` is whether the whole of it answers reviewers, which
        one line of it cannot tell."""
        return any(_holds_a_picture(node) for _kind, node in items) or any(
            not _is_the_authors(line, signs, answers)
            for item in items
            for line in self._lines_beside_the_note(item, signs, answers)
        )

    def _lines_beside_the_note(
        self, item, signs: AuthorSigns, answers: bool,
    ) -> list[str]:
        """The lines of ``item`` above the first that says "note" and
        those under the last of the author's: all of them when none is.
        A stock phrase under the last divider speaks for what follows
        it as well."""
        lines = _item_lines(item)
        above = list(takewhile(
            lambda line: not self._line_says_note(line, signs), lines,
        ))
        if self.has_stock_phrase or len(above) == len(lines):
            return above
        return above + list(takewhile(
            lambda line: not self._is_of_the_note(line, signs, answers),
            reversed(lines),
        ))

    def _line_says_note(self, line: str, signs: AuthorSigns) -> bool:
        """Whether nobody in the story can have said ``line``. Under
        the last divider, with a stock phrase to speak for it, any talk
        of the story is enough."""
        if signs.signs(line) or _NOTE_LABEL_RE.match(line):
            return True
        if self.has_stock_phrase:
            return bool(fic_talk(line, signs)) or _has_stock_phrase(line)
        return is_fic_talk_of_the_author(line, signs)

    def _is_of_the_note(self, line: str, signs: AuthorSigns, answers: bool) -> bool:
        return self._line_says_note(line, signs) or _is_the_authors(
            line, signs, answers,
        )

    def _where_the_note_starts(self, signs: AuthorSigns) -> int:
        """The place in ``items`` of the first that belongs to the
        note, or their number when none does. 0 when nothing above the
        note may be story.

        The note is what starts at the first line that says so, and the
        author's own words right above it. A paragraph that holds both
        the scene and the note stays whole."""
        answers = self.answers_reviewers(signs)
        lines_of = [_item_lines(item) for item in self.items]
        authors = [
            any(_is_the_authors(line, signs, answers) for line in lines)
            for lines in lines_of
        ]
        says_note = [
            any(self._line_says_note(line, signs) for line in lines)
            for lines in lines_of
        ]
        known = says_note if any(says_note) else authors
        if not any(known):
            return len(self.items)
        start = known.index(True)
        if self._may_be_story([self.items[start]], signs, answers):
            return start + 1
        # A letter says "I" in every line, not only in its first.
        if not any(map(is_thought_or_letter, _Section(self.items[:start]).lines)):
            start = _up_through_the_authors_words(start, authors, lines_of)
            if not self._may_be_story(self.items[:start], signs, answers):
                return 0
        return start

    def split_under_the_scene(self, signs: AuthorSigns) -> tuple[list, list]:
        """What may be the last scene at the top of a section known to
        hold a note, with no divider between them, and all under it."""
        start = self._where_the_note_starts(signs)
        return self.items[:start], self.items[start:]

    def split_at_the_note(self, signs: AuthorSigns) -> tuple[list, list]:
        """What of the section may be story, above the note in it and
        under it, and the note. There is no note when nothing in it is
        the author's own.

        A line between two of the author's is theirs. In 434 chapters
        with notes like these all 153 such lines were."""
        scene, rest = self.split_under_the_scene(signs)
        answers = self.answers_reviewers(signs)
        end = max((
            index for index, item in enumerate(rest, 1)
            if any(
                self._is_of_the_note(line, signs, answers)
                for line in _item_lines(item)
            )
        ), default=0)
        if self._may_be_story(rest[max(end - 1, 0):end], signs, answers):
            end -= 1
        if self._may_be_story(rest[end:], signs, answers):
            divider = [] if scene else rest[:1]
            scene, rest = [*scene, *divider, *rest[end:]], rest[len(divider):end]
        return scene, rest


def _item_lines(item) -> list[str]:
    """The lines of text in one top-level piece of a chapter, without
    those that are only marks, as a divider's is."""
    stripped = (line.strip() for line in _paragraph_lines(item[1]))
    return [line for line in stripped if any(map(str.isalnum, line))]


def _up_through_the_authors_words(
    start: int, authors: list[bool], lines_of: list[list[str]],
) -> int:
    """How far up from ``start`` the author goes on talking, with an
    aside among it. ``authors`` is which items are the author's words
    and ``lines_of`` the lines of each."""
    for index in range(start - 1, -1, -1):
        words = sum(map(_word_count, lines_of[index]))
        if authors[index]:
            start = index
        elif words > _ASIDE_MAX_WORDS or index < start - 1:
            break
    return start


def _is_message(line: str) -> bool:
    """Whether ``line`` is somebody, named before a colon, speaking to
    somebody."""
    label = _LABELLED_LINE_RE.match(line)
    return bool(
        label
        and _word_count(label.group(1)) <= _NAME_MAX_WORDS
        and _ANSWER_RE.search(label.group(2))
    )


def _is_the_authors(line: str, signs: AuthorSigns, answers: bool) -> bool:
    """Whether ``line`` is the author's own words. ``answers`` is
    whether the lines round it are answers to reviewers: a message is
    only the author's when they are."""
    if answers and signs.reviewer_in(line):
        return True
    return not _is_message(line) and signs.is_author_talking(line)
