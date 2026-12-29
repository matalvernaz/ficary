"""The phrases that talk about a story as something being written,
posted and reviewed, and how much each one says of who is talking.

:mod:`ficary.chapter_section` counts them to tell a note from a scene.
"""

from __future__ import annotations

import re

from .author_signs import AuthorSigns
from .note_text import _OPENING_QUOTES

# What nobody in a story says. A phrase is here only if the lines that
# hold it in the middle half of a chapter, outside dialogue, were all an
# author breaking in. That was read off 20,154 chapters, 1.9 million
# lines, and it took "this chapter" and "posted on" out of this list.
_ONLY_AN_AUTHOR_SAYS_RE = re.compile(
    r"""\b(?:
        this\s+chapter\s+(?:
            has\s+been\s+(?:edited|updated|re-?(?:posted|uploaded|written))
            | is\s+dedicated
        )
        | next\s+chapter\s*: | read\s+(?:and|&)\s+review
        | feedback\b[\w\s,]{0,20}\bwelcome
        | (?:read|check\s+out)\s+my\s+(?:\w+\s+)?(?:story|stories)
        | my\s+other\s+(?:story|stories)
        | \d[\d,.]{0,11}k?\+?\s+(?:favs?|favou?rites|reviews)
        | (?:favou?rite|follow|review),?\s+(?:and\s+)?(?:favou?rite|follow|review)
        | keep\s+voting | update\s+(?:speed|schedule)
        | note\s+to\s+(?:(?:all|my|the)\s+)*(?:readers|reviewers)
        | beta(?:[\s-]?(?:ing|ed|read(?:er|ing)?)|[’']?d\s+by)
        | that(?:[’']s|\s+is)\s+(?:it|all)\s+for\s+this\s+chapter
        | pm\s+me | p\s?a\s?t[\s-]?r\s?e[\s-]?o\s?n | author[’']?s?\s+note
        | discord\s+(?:server|channel|link) | discord\s*\.\s*(?:gg|com)
        | thank(?:s|\s+you)\s+for\s+reading | on\s+my\s+profile
        | (?:leave|drop)\s+a\s+(?:review|comment)
    )(?!\w)""",
    re.IGNORECASE | re.VERBOSE,
)
# What an author says at the head of a line: "And... DONE!", and
# "Dearest readers!" with nothing after it. "But the true scandal, dear
# readers, was yet to unfold" is the story's.
_AN_AUTHOR_OPENS_WITH_RE = re.compile(
    r"""^\W*(?:
        a/n\b | (?:tw|trigger\s+warnings?)\s*:
        | and[\s.…]+(?:done|cut|end)\s*!
        | (?:dear(?:est)?|hey|hi|hello)\s+(?:readers|reviewers)\W*$
    )""",
    re.IGNORECASE | re.VERBOSE,
)
# What an author says and so may anybody. In the same chapters people
# had seals to update, sat through the review of an old law, wrote for
# "dear readers", could one-shot a goblin and read this chapter of a
# book about themselves, and a hundred messages on a forum were "Posted
# on February 28, 2011". One of these is a sign of a note close by. It
# does not make its own line the author's.
_ANYBODY_MAY_SAY_RE = re.compile(
    r"""\b(?:
        (?:this|another)\s+chapter(?!\s+(?:of|in)\b)
        | (?:this|my|new|your|the)\s+(?:\w+\s+)?(?:fic|fanfic|fanfiction)
        | (?:fan)?fics? | fanfiction | cliff[\s-]?hangers? | one-shots?
        | (?:dear(?:est)?|hey|hi|hello|my)\s+(?:readers|reviewers) | the\s+readers
        | (?:your|for|all|the)\s+reviews?
        | \d[\d,.]{0,11}k?\+?\s+follow(?:s|ers)
        | favou?rited\s+(?:and|or)\s+(?:followed|reviewed)
        | (?:followed|reviewed)\s+(?:and|or)\s+favou?rited
        | (?:late|next|my|for)\s+updates?
        | (?:will|to|can|can't|cannot)\s+update
        | (?:re-?)?(?:posted|updated|edited)(?:\s+on)?:?\s+(?:
            \d{1,4}[/.-]\d{1,2}[/.-]\d{1,4}
            | (?:\d{1,2}\s+)?[a-z]{3,9}\.?\s+\d{1,4}
        )
        | my\s+patrons | (?:my|a|the|on)\s+discord
        | hope\s+(?:that\s+)?you(?:\s+(?:all|guys|are))*\s+(?:liked?|enjoy(?:ed|ing)?)
        | voting\s+will | (?-i:AU)
    )(?!\w)""",
    re.IGNORECASE | re.VERBOSE,
)
# "Thanks to everyone who favorited and followed!" and "NOTE: This
# chapter has new scenes" are said to readers.
_TO_THE_READERS_RE = re.compile(
    r"^\W*(?:(?:thanks?|thank\s+you|please)\b|note\s*:)", re.IGNORECASE,
)
# Which chapter an author means, and it may be one of a book in the
# story: "The next chapter was blank." It is the author's when the line
# says "I" or "you" as well. "The next chapter of our lives" never is:
# many a last scene ends on it.
_CHAPTER_TALK_RE = re.compile(
    r"\b(?:(?:previous|last|next)\s+chapter(?!\s+(?:of|in)\b)|chapters?\s+\d+)\b",
    re.IGNORECASE,
)
# Words an author uses of the story and the people in it may use of
# their own affairs: a cathedral has a canon, and a council votes. All
# of them together, with a chapter nobody says "I" beside, are one sign
# of a note, not proof of it.
_MAYBE_FIC_TALK_RE = re.compile(
    r"\b(?:canon|reviewers?|\d+\s+votes?)\b", re.IGNORECASE,
)
# "Chapter 3" or "Chapter 3: The Bridge" is a heading, in a post that
# holds two chapters, and says nothing about the chapter.
_HEADING_RE = re.compile(r"^\W*chapter\s+\d+\s*(?:[:.–—-].*)?$", re.IGNORECASE)


def _is_speech_or_heading(line: str) -> bool:
    return line[0] in _OPENING_QUOTES or bool(_HEADING_RE.match(line))


def _distinct(phrases: list[str]) -> set[str]:
    return {" ".join(phrase.lower().split()) for phrase in phrases}


def what_only_an_author_says(line: str) -> set[str]:
    """The phrases in ``line`` that no story uses. None in a line of
    dialogue: that is a character. None in a heading either."""
    if _is_speech_or_heading(line):
        return set()
    return _distinct(
        _ONLY_AN_AUTHOR_SAYS_RE.findall(line) + _AN_AUTHOR_OPENS_WITH_RE.findall(line)
    )


def _what_anybody_may_say(line: str, signs: AuthorSigns) -> set[str]:
    if _is_speech_or_heading(line):
        return set()
    phrases = _ANYBODY_MAY_SAY_RE.findall(line)
    if signs.is_author_talking(line):
        phrases += _CHAPTER_TALK_RE.findall(line)
    return _distinct(phrases)


def fic_talk(line: str, signs: AuthorSigns) -> set[str]:
    """The phrases in ``line`` that talk about the story as a thing
    being posted, whoever else may use them."""
    return what_only_an_author_says(line) | _what_anybody_may_say(line, signs)


def is_fic_talk_of_the_author(line: str, signs: AuthorSigns) -> bool:
    """Whether ``line`` talks about the story and nobody in the story
    can have said it. A phrase anybody may use takes an "I" or a "you"
    of the author's beside it, or a word to the readers over it."""
    return bool(what_only_an_author_says(line)) or (
        bool(_what_anybody_may_say(line, signs))
        and (
            signs.is_author_talking(line)
            or bool(_TO_THE_READERS_RE.match(line))
        )
    )


def may_be_fic_talk(line: str, signs: AuthorSigns) -> bool:
    if _is_speech_or_heading(line):
        return False
    return bool(_MAYBE_FIC_TALK_RE.search(line)) or (
        bool(_CHAPTER_TALK_RE.search(line)) and not signs.is_author_talking(line)
    )
