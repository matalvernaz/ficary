"""Finds the author's notes at the two ends of a chapter, section by
section.

An author's closing note is often not one block. "And done! Hope you
liked it", the answers to reviewers, a link to a chat server, a list of
their other stories and a sign-off each sit between dividers of their
own, and the last of them may be two lines that hold no stock phrase at
all: a cheerful line and the author's name. Looking only at what
follows the last divider leaves all of it in the book.

So the end of a chapter is read upwards, one section at a time, for as
long as the sections are notes. What says a section is one:

* the author signs it (:mod:`ficary.author_signs`),
* it talks about the story as a thing being posted ("this chapter",
  "your reviews", see :mod:`ficary.chapter_section`), or
* it answers reviewers ("SomeReader42: Thank you!").

The walk stops at the first section that reads as story. An omake, a
joke scene set among the notes, is not a note: it stays, and the walk
goes on above it. So does anything else that could be a line of the
story. Leaving a note in the book is the smaller mistake.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from .author_signs import NO_SIGNS, AuthorSigns, learn_author_signs
from .chapter_pieces import ChapterPieces
from .chapter_section import _LEANS, _SURE, _item_lines, _Section
from .note_text import (
    _CLOSING_NOTE_MAX_WORDS,
    _END_BANNER_RE,
    _NOTE_MAX_WORDS,
    _OPENING_QUOTES,
    _block_has_note_keyword,
    _is_inside_a_line,
    _seen_text,
)

# What a note above the story says of the chapter under it. Narrower,
# because a story may open on "This is my story".
_ABOUT_THIS_CHAPTER_RE = re.compile(
    r"\b(?:(?:this|previous)\s+chapter|author[’']?s?\s+note)\b",
    re.IGNORECASE,
)

# A line that is nothing but a mark or two ("."), which some authors
# type between the parts of a note because the site drops blank lines.
_BARE_MARK_MAX_LEN = 2

# The most words the walk will pass over without knowing what they are
# and still look for a note above them, and the most it takes on a
# single phrase. Quiet scenes with no dialogue in the book this was measured
# on were 190 words and up.
_UNVOUCHED_MAX_WORDS = 150
# The most words a note above the first divider may hold.
_OPENING_NOTE_MAX_WORDS = 150


def _is_bare_mark(text: str) -> bool:
    return 0 < len(text) <= _BARE_MARK_MAX_LEN and not any(
        c.isalnum() for c in text
    )


def _sections_under_dividers(items: list, dividers: set[int]) -> list[_Section]:
    """The sections of ``items`` that have a divider above them.
    Dividers with nothing between them are one."""
    sections: list[list] = []
    said_something = True
    for index, item in enumerate(items):
        text = _seen_text(item[1])
        if index in dividers or _is_bare_mark(text):
            if said_something:
                sections.append([])
            said_something = False
        elif text:
            said_something = True
        if sections:
            sections[-1].append(item)
    return [_Section(section) for section in sections]


def _stock_phrase_note(items: list, dividers: set[int]) -> list:
    """Everything from the last divider on, when what is under it holds
    a stock phrase ("leave a review"), with the "-End Chapter-" banner
    above the divider if there is one."""
    if not dividers:
        return []
    start = max(dividers)
    under = items[start + 1:]
    if not under or not _block_has_note_keyword(under):
        return []
    if start > 0:
        kind, node = items[start - 1]
        if (
            kind == "tag"
            and not _is_inside_a_line(node)
            and _END_BANNER_RE.match(_seen_text(node))
        ):
            start -= 1
    return items[start:]


def _note_under_the_last_divider(
    items: list,
    dividers: set[int],
    signs: AuthorSigns,
    may_remove: Callable[[list, int], bool],
) -> list:
    """The closing note a stock phrase under the last divider gives
    away, or nothing when the span may not be removed.

    The last scene may be under that divider too, and it stays. In a
    story told as "I" or "you" nothing would tell it from the note, so
    there the whole span is taken for one."""
    note = _stock_phrase_note(items, dividers)
    if (
        not note
        or _Section(note).is_omake(signs)
        or not may_remove(note, _CLOSING_NOTE_MAX_WORDS)
    ):
        return []
    if not signs.narrator_says_i_or_you:
        _last_scene, note = _Section(
            note, has_stock_phrase=True,
        ).split_under_the_scene(signs)
    return note


def _is_a_note(section: _Section, signs: AuthorSigns, beside_a_note: bool) -> bool:
    """Whether what ``section`` says is enough to take it for a note. A
    single sign is only enough right above a note already found."""
    strength = section.note_strength(signs)
    return strength == _SURE or (
        strength == _LEANS and beside_a_note
        and (
            section.words <= _UNVOUCHED_MAX_WORDS
            or section.answers_reviewers(signs)
        )
    )


def _closing_note_items(
    items: list,
    dividers: set[int],
    signs: AuthorSigns,
    may_remove: Callable[[list, int], bool],
    first_run: bool,
) -> list:
    """The items of a chapter that are its author's closing notes.

    ``items`` are the chapter's top-level pieces, ``dividers`` the
    places among them that are scene breaks. ``may_remove(items,
    most_words)`` has the last word on every step: it refuses a span
    that holds story or is too much of the chapter. "After the last
    divider" is the end of the chapter only when there is a divider
    near its end; when the last one is under the opening notes, or
    before the final scene, what follows is story.

    A section that nothing vouches for is passed over. When all it
    holds is the author saying "I" or "you", it goes with the notes if
    there turns out to be one above it. A section with a line in it
    that may be story stays whatever is round it: some authors put a
    last short scene among their notes.
    """
    taken = (
        _note_under_the_last_divider(items, dividers, signs, may_remove)
        if first_run else []
    )
    left = items[: len(items) - len(taken)]
    limit = _CLOSING_NOTE_MAX_WORDS
    passed_over: list = []
    unsure_words = 0
    for section in reversed(_sections_under_dividers(left, dividers)):
        if section.reads_as_story():
            break
        if section.is_omake(signs):
            continue
        unsure, note = section.items, []
        if _is_a_note(section, signs, bool(taken) and not unsure_words):
            unsure, note = section.split_at_the_note(signs)
        if note:
            if section.is_signed(signs):
                limit = _NOTE_MAX_WORDS
            if not may_remove(note + passed_over + taken, limit):
                break
            taken = note + passed_over + taken
            passed_over = []
            unsure_words = 0
        unsure_words += _Section(unsure).words
        if unsure_words > _UNVOUCHED_MAX_WORDS:
            break
        if _Section(unsure).may_hold_story(signs):
            passed_over = []
        else:
            passed_over = unsure + passed_over
    return taken


def _opening_note_items(
    items: list, first_divider: int, signs: AuthorSigns,
) -> list:
    """The items above a chapter's first divider that are a short note
    about the chapter ("This chapter has been edited, please read it
    again"), with the divider when nothing else is above it. Empty when
    there is no such note.

    The line about the chapter has to be one that only an author
    writes, and the note ends at the first line that is not the
    author's: what stands under it may be a song quoted over the
    chapter, or its first scene. A story told as
    "I" or "you" may open on "This chapter begins with the day I
    left", so there nothing is taken.
    """
    above = items[:first_divider]
    about_the_chapter = [
        index for index, item in enumerate(above)
        if any(map(_ABOUT_THIS_CHAPTER_RE.search, _item_lines(item)))
    ]
    if (
        signs.narrator_says_i_or_you
        or not about_the_chapter
        or _Section(above).words > _OPENING_NOTE_MAX_WORDS
        or any(line[0] in _OPENING_QUOTES for line in _Section(above).lines)
        or _Section(above[: about_the_chapter[0] + 1]).may_hold_story(signs)
    ):
        return []
    end = about_the_chapter[0] + 1
    while end < first_divider and not _Section([above[end]]).may_hold_story(signs):
        end += 1
    return items[: end + 1] if end == first_divider else above[:end]


def drop_note_sections(
    pieces: ChapterPieces,
    signs: AuthorSigns,
    is_divider: Callable[..., bool],
    opening: bool = True,
    first_run: bool = True,
) -> None:
    """Remove the notes that sit in sections of their own from a
    chapter: those at its end and, when ``opening``, the one above its
    first divider.

    ``first_run`` False is for a chapter that has been through this
    before, read back from a saved book. Its real closing note may be
    gone already, and the scene now last must not go for one stock
    phrase in it, so the section has to say more than that.
    """
    items = pieces.top_level()
    dividers = {
        index for index, (_kind, node) in enumerate(items) if is_divider(node)
    }
    pieces.drop(_closing_note_items(
        items, dividers, signs,
        lambda span, limit: pieces.may_remove(
            span, "after the last divider", limit,
        ),
        first_run,
    ))
    preamble = []
    if opening and dividers:
        preamble = _opening_note_items(items, min(dividers), signs)
    if preamble and pieces.may_remove(
        preamble, "above the first divider", _CLOSING_NOTE_MAX_WORDS,
    ):
        pieces.drop(preamble)


@dataclass(frozen=True)
class NoteRules:
    """What the built-in note passes may do in one chapter, and what
    they know of its author."""

    structural: bool = True
    signs: AuthorSigns = NO_SIGNS
    # The user asked for the notes to be taken out of a saved book, so
    # a chapter read back from it gets the section pass as well.
    recheck: bool = False


def _structural_notes_for(chapter) -> bool:
    """Whether the note stripper's position-based passes may run on
    ``chapter``. Only on a chapter as it was downloaded.

    An update merges the saved file's chapters with the new ones and
    exports the lot again. A saved chapter has been through those
    passes already, and they are not safe to repeat: the first run
    takes the chapter's banner and its closing note, and a second run
    finds the next line that reads like a banner, or the scene that is
    now last, and takes story. A saved chapter still gets the label
    pass, which is what strips the obvious "A/N:" paragraphs out of a
    file that came from another program, and which finds nothing the
    second time round.
    """
    return not getattr(chapter, "from_existing_file", False)


def note_rules_for_book(story, strip_notes: bool) -> Callable[..., NoteRules]:
    """A function giving the :class:`NoteRules` for each chapter of
    ``story``. How the author signs off is read from the whole book
    once, here, and not at all when notes are being kept."""
    signs = (
        learn_author_signs(story.author, story.chapters)
        if strip_notes else NO_SIGNS
    )

    def rules_for(chapter) -> NoteRules:
        return NoteRules(
            _structural_notes_for(chapter), signs,
            getattr(chapter, "recheck_notes", False),
        )

    return rules_for
