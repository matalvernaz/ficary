"""What tells a book's author from the people in the story: how they
sign off, how they answer reviewers, and whether an "I" in the text can
be anybody else.

It is learned from the whole book before any chapter is written, by
:func:`learn_author_signs`, and used by the note passes in
:mod:`ficary.note_sections`.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from functools import cached_property
from html import unescape
from typing import Iterable

from .note_text import _OPENING_QUOTES, _word_count

# "SomeReader42: Thank you!" The name a reply is addressed to is short;
# a longer run of words before a colon is a sentence.
_LABELLED_LINE_RE = re.compile(r"^\s*([^\s:][^:\n]{0,48}?)\s*:\s*(\S.*)")
# An answer speaks to somebody or for somebody. "Surviving defenders:
# 11,666" and "Fire Wall: burns whoever crosses it, no cure" do neither.
_ANSWER_RE = re.compile(
    r"\b(?:i|i['’][a-z]+|my|me|you|your|you['’][a-z]+)\b"
    r"|^(?:thanks?|thnx|thx|sorry|yes|no|nope|yep)\b",
    re.IGNORECASE,
)
# "marsh_fan", "SomeReader42": nobody in a story is called that. "Mum"
# and "Harbour" may be, and "Mum: Are you coming home?" is a message.
# "McNair" is a name with a capital inside. "ichika aono" is a user's
# name too, but "mum" alone may be how a phone lists somebody.
_USER_NAME_RE = re.compile(
    r"_|[A-Za-z]\d|\b(?!Ma?c[A-Z])[A-Za-z]*[a-z][A-Z]|^[Gg]uest$"
    r"|^[a-z]\w*\s+[a-z]"
)
# How alike a line and a sign-off are when they differ by a typo.
_SAME_BUT_FOR_A_TYPO = 0.9
# What fanfiction.net calls every reviewer who was not signed in.
_ANONYMOUS_REVIEWER = "guest"
# A line that stands with the author's name in this many chapters is
# part of how they sign off.
_SIGN_OFF_MIN_CHAPTERS = 3
# How many lines from the end of a chapter a signature may be.
_SIGN_OFF_REACH = 4
# "Thanks!" beside a name three times is not a sign-off; "Stay safe and
# keep reading!" is.
_SIGN_OFF_MIN_WORDS = 3
# A shorter author name is too likely to be a word of the story.
_PEN_NAME_MIN_LEN = 3

# The share of a book's narration that says "I" or "you" when somebody
# in the story tells it or is told it. Of 492 saved books, four in five
# were under one line in ten (their authors' notes, mostly), few lay
# between that and three in ten, and the books told by a character were
# above.
_TOLD_BY_OR_TO_SOMEBODY = 0.2
_I_OR_YOU_RE = re.compile(
    r"\b(?:I|I['’]\w+|[Mm]y|me|[Yy]ou|[Yy]ou['’]\w+|[Yy]our|YOUR?)\b"
)
# "I should have stayed, she thought." and "My darling, I will not be
# coming home." An author's own letter is to the readers.
_THOUGHT_OR_WRITTEN_RE = re.compile(
    r"\b(?:he|she|they|[A-Z]\w+)\s+(?:thought|wondered|mused|wrote|prayed)\b"
    r"|[,.?!…]\s+(?:thought|wondered|mused|wrote|prayed)\s+(?:he|she|they|[A-Z]\w+)\b"
    r"|^(?:[Mm]y\s+)?(?:[Dd]ear(?:est)?|[Dd]arling|[Bb]eloved|[Ll]ove)\b"
    r"(?!\s+(?:\w+\s+)?(?:[Rr]eaders?|[Rr]eviewers?|[Aa]ll|[Ff]ans?|[Ee]veryone)\b)"
)
# "~Open for me.~", "<Can you hear me?>": how snakes and minds talk.
_ANOTHER_VOICE_RE = re.compile(r"^[~<\[{_/|*].*[~>\]}_/|*]$")
# What somebody says out loud, in double quotation marks or in single
# ones. A single one closes where no letter follows it: "‘I'm home,’".
_QUOTED_RE = re.compile(
    r"[\"“][^\"”]*[\"”]?"
    r"|(?<!\w)['‘](?=[\w.…])(?:[^'’]|['’](?=\w)){0,1000}['’](?!\w)"
)

_LINE_END_RE = re.compile(r"</?(?:p|div|br|li|h[1-6]|hr)\b[^>]*>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_WORD_RE = re.compile(r"\w+")


def _letters_of(text: str) -> str:
    """``text`` with only its letters and digits, in lower case, so
    "Stay Safe! Keep Reading!" and "STAY SAFE, keep reading" match."""
    return "".join(c for c in text.casefold() if c.isalnum())


def _lines_of_html(html: str) -> list[str]:
    """The lines of text in a chapter, without building a tree of it.
    Every chapter of a book is read this way before the first is
    written."""
    pieces = _LINE_END_RE.split(html or "")
    lines = (unescape(_TAG_RE.sub("", piece)).strip() for piece in pieces)
    return [line for line in lines if line]


def is_thought_or_letter(line: str) -> bool:
    """Whether ``line`` is what somebody in the story thinks or says
    without a sound, or opens a letter of theirs."""
    return bool(
        _ANOTHER_VOICE_RE.match(line)
        or _THOUGHT_OR_WRITTEN_RE.search(_QUOTED_RE.sub("", line))
    )


@dataclass(frozen=True)
class AuthorSigns:
    """What tells this book's author from its characters.

    ``sign_offs`` are the lines the author closes a note with, as
    :func:`_letters_of` gives them. ``dialogue`` is every line of
    dialogue in the book, in lower case: a name spoken there belongs to
    a character, so "Harry: You're kidding." is a line of a script and
    "SomeReader42: No, he isn't." an answer to a reviewer.
    ``narrator_says_i_or_you`` is whether the story is told by somebody
    in it or to somebody in it, and is taken to be so of a book nobody
    has read.
    """

    sign_offs: frozenset[str] = frozenset()
    dialogue: str = ""
    narrator_says_i_or_you: bool = True

    @cached_property
    def _spoken_words(self) -> frozenset[str]:
        return frozenset(_WORD_RE.findall(self.dialogue))

    def signs(self, line: str) -> bool:
        """Whether ``line`` is the author signing off, typos and all."""
        letters = _letters_of(line)
        return letters in self.sign_offs or any(
            abs(len(letters) - len(sign_off)) * 10 <= len(sign_off)
            and SequenceMatcher(None, letters, sign_off).ratio()
            >= _SAME_BUT_FOR_A_TYPO
            for sign_off in self.sign_offs
        )

    @cached_property
    def _names_looked_up(self) -> dict[str, bool]:
        return {}

    def is_character(self, name: str) -> bool:
        """Whether the people in the story say ``name``."""
        name = name.lower()
        if name not in self._names_looked_up:
            self._names_looked_up[name] = self._is_said(name)
        return self._names_looked_up[name]

    def _is_said(self, name: str) -> bool:
        if name == _ANONYMOUS_REVIEWER:
            return False
        # Most names are said by nobody, and the words of a book are
        # quicker to look in than its text.
        if not self._spoken_words.issuperset(_WORD_RE.findall(name)):
            return False
        return bool(re.search(rf"\b{re.escape(name)}\b", self.dialogue))

    def reviewer_in(self, line: str) -> str | None:
        """The name ``line`` is labelled with, if it can be that of a
        reviewer being answered: nobody the characters talk about."""
        label = _LABELLED_LINE_RE.match(line)
        if label is None:
            return None
        name = label.group(1)
        return None if self.is_character(name) else name

    def is_author_talking(self, line: str) -> bool:
        """Whether ``line`` says "I" or "you" outside quotation marks in
        a story whose narrator doesn't, and is not what somebody in the
        story says, thinks or writes."""
        said = _QUOTED_RE.sub("", line)
        return (
            not self.narrator_says_i_or_you
            and line[0] not in _OPENING_QUOTES
            and bool(_I_OR_YOU_RE.search(said))
            and not is_thought_or_letter(line)
        )


NO_SIGNS = AuthorSigns()


def _narrator_says_i_or_you(chapter_lines: list[list[str]]) -> bool:
    """Whether a book, given as the lines of each chapter, is told in
    the first person or the second."""
    narration = [
        _QUOTED_RE.sub("", line) for lines in chapter_lines for line in lines
        if line[0] not in _OPENING_QUOTES
    ]
    says_it = sum(bool(_I_OR_YOU_RE.search(line)) for line in narration)
    return says_it >= _TOLD_BY_OR_TO_SOMEBODY * len(narration)


def learn_author_signs(author: str, chapters: Iterable) -> AuthorSigns:
    """Read how ``author`` signs off from ``chapters``.

    It starts from their name on a line by itself at the end of enough
    chapters to be a habit: "Hope" under one last scene is a word of
    the story, and over a chapter it is a heading. A line that keeps
    turning up beside the name is part of the sign-off too, and then
    counts in a chapter where they left the name out. A name the characters say is a
    character's, and a letter signed with it is part of the story, so
    it teaches nothing.
    """
    chapter_lines = [_lines_of_html(chapter.html) for chapter in chapters]
    dialogue = "\n".join(
        line.lower() for lines in chapter_lines for line in lines
        if line[0] in _OPENING_QUOTES
    )
    unsigned = AuthorSigns(
        dialogue=dialogue, narrator_says_i_or_you=_narrator_says_i_or_you(chapter_lines),
    )
    pen_name = _letters_of(author or "")
    if len(pen_name) < _PEN_NAME_MIN_LEN or unsigned.is_character(author.strip()):
        return unsigned

    beside_the_name: Counter = Counter()
    for lines in chapter_lines:
        closing = lines[-_SIGN_OFF_REACH:]
        if pen_name in map(_letters_of, closing):
            beside_the_name.update({pen_name} | {
                _letters_of(line) for line in closing
                if _word_count(line) >= _SIGN_OFF_MIN_WORDS
            })
    repeated = {
        line for line, count in beside_the_name.items()
        if line and count >= _SIGN_OFF_MIN_CHAPTERS
    }
    return replace(unsigned, sign_offs=frozenset(repeated))
