"""What the author's-note passes ask about a piece of a chapter: how
many words it holds, whether it reads as dialogue, whether it holds one
of the phrases authors use in notes, and how big a note may be.

The passes themselves are in :mod:`ficary.exporters` (whole chapters)
and :mod:`ficary.note_sections` (the notes at a chapter's two ends).
"""

from __future__ import annotations

import re

from bs4 import NavigableString, Tag


# An end-of-chapter marker on a line of its own.
_END_BANNER_RE = re.compile(
    r"""^\s*[-–—\s]*
        (?:
            end\s*(?:of\s+)?(?:chapter|ch\.?|part|story)?
            | fin
            | the\s+end
            | to\s+be\s+continued | to\s+be\s+concluded | tbc
        )
        [-–—\s.!…]*$
    """,
    re.IGNORECASE | re.VERBOSE,
)

# Phrases that almost always appear in an author's note and virtually
# never appear in narrative prose. Multi-word where possible — single
# words would misfire (``patron`` shows up in fantasy prose, ``review``
# in board-meeting scenes). Kept lowercase; the checker lowercases the
# candidate text once per block.
_NOTE_KEYWORDS = (
    "patreon",
    "pat re on",          # the Kairomaru-style anti-linkify spelling
    "ko-fi",
    "kofi",
    "please review",
    "please favorite", "please favourite",
    "please follow",
    "leave a review",
    "leave a comment", "drop a comment",
    "review and", "favorite and", "favourite and",
    "thanks for reading", "thank you for reading",
    "hope you enjoyed", "hope you enjoy",
    "next chapter", "next update", "until next",
    "keep reading to find out",
    "let me know what you think",
    "check out my", "check out my profile", "on my profile",
    "subscribe", "subscribers",
    "author's note", "author note", "a/n",  # belt-and-braces: the
    # prefix pass catches these when they *start* the paragraph, this
    # list catches them when they're buried mid-paragraph.
    # Ownership disclaimers — virtually always part of an A/N block,
    # the wording is a near-template across fandom.
    "disclaimer",
    "i do not own", "i don't own", "i own nothing",
    "all rights belong", "rights belong to",
    "credit goes to", "credit to the author",
    # Beta/proofreader credits.
    "beta'd by", "beta-d by", "betaed by",
    "thank you to my beta", "thanks to my beta",
)


# Subset of ``_NOTE_KEYWORDS`` that's so strongly indicative of an
# author's note that the structural pass treats it as a *hard* signal —
# enough to drop a pre-divider all-bold block on its own without
# requiring a Chapter-banner paragraph after the divider. Keep this
# list ruthlessly tight: anything that can plausibly appear in narrative
# prose belongs in the soft list above, not here. (For example
# ``thanks for reading`` is real-prose-plausible — a character
# thanking another in-world; ``patreon`` and ``i do not own`` are not.)
_HARD_NOTE_KEYWORDS = (
    "patreon",
    "pat re on",
    "ko-fi", "kofi",
    "disclaimer",
    "i do not own", "i don't own", "i own nothing",
    "beta'd by", "beta-d by", "betaed by",
    "leave a review",
    "please review",
    "please favorite", "please favourite",
    "author's note", "author note", "a/n",
)


def _block_has_hard_note_keyword(items):
    """Stricter sibling of :func:`_block_has_note_keyword`. Returns True
    when any paragraph contains a phrase from ``_HARD_NOTE_KEYWORDS``.

    Used by the relaxed pre-divider pass: a single all-bold pre-divider
    block with a hard signal is enough to drop the block without the
    usual post-divider banner requirement, because the combination of
    "fully bold" + "patreon/disclaimer/I do not own" is virtually never
    real prose.
    """
    return _narration_holds_any(items, _HARD_NOTE_KEYWORDS)


# "They began the next chapter of their lives" is a last scene, not a
# promise of an update.
_CHAPTER_OF_A_LIFE_RE = re.compile(
    r"\bchapter\s+(?:of|in)\s+(?:[\w'’]+\s+){0,3}?(?:life|lives|history)\b"
)


def _block_has_note_keyword(items):
    """Return True if any paragraph's text in ``items`` (a slice of the
    top_level list produced by ``strip_note_paragraphs``) contains a
    note keyword."""
    return _narration_holds_any(items, _NOTE_KEYWORDS)


def _has_stock_phrase(line: str) -> bool:
    """Whether ``line`` holds a note keyword and is not dialogue."""
    return _line_holds_any(line, _NOTE_KEYWORDS)


def _line_holds_any(line: str, phrases) -> bool:
    stripped = line.strip()
    if not stripped or stripped[0] in _OPENING_QUOTES:
        return False
    lower = _CHAPTER_OF_A_LIFE_RE.sub("", stripped.lower())
    return any(phrase in lower for phrase in phrases)


def _narration_holds_any(items, phrases) -> bool:
    """Whether any line in ``items`` that is not a line of dialogue
    holds one of ``phrases``.

    A stock phrase spoken by a character is the character speaking,
    not the author: "I subscribe to a bulletin," said by somebody in
    the story, once cost a chapter all of its text. Lines that open
    with a quotation mark are left out of the search, and so are
    comments and scripts, which no reader sees. Words that stand in a
    wrapper beside its paragraphs are left out too: they are read to
    find story, and one phrase in them must not cost the whole wrapper.
    """
    return any(
        _line_holds_any(line, phrases)
        for _kind, node in items for line in _lines_in_paragraphs(node)
    )


# ── What the note stripper may remove ─────────────────────────────
#
# Every rule in ``strip_note_paragraphs`` removes a span: a labelled
# block, everything above a chapter banner, everything after the last
# divider, everything under an end marker. Each used to judge its span
# by where it sat, and one of them by a single stock phrase, never by
# what was in it. A chapter whose only divider sat under its opening
# notes lost all 5,970 words of its story to a closing "Check out my
# forums", and another lost 6,192 to a character saying "I subscribe
# to".
#
# Measured over 891 cached chapters from nine sites. The rules removed
# 323 spans. Two were the chapters above, with 124 and 116 paragraphs
# that open with a quotation mark. The other 321 held no such
# paragraph at all, and the longest of them was 859 words. In those
# chapters, 13 of the 342 scenes that lie between two dividers hold
# one of the stock phrases ("until next", "hope you enjoy", "next
# chapter"), so a phrase alone says very little.

# A span holding this many lines of dialogue is story, whatever else
# is in it. Two, so that one quoted line in a note (an epigraph, a
# reader's question) does not make story of it.
_STORY_DIALOGUE_LINES = 2
# What a line of dialogue opens with.
_OPENING_QUOTES = "\"“„«‹「『‘'"
# The most words one removal may hold. The longest note measured was
# 859 words.
_NOTE_MAX_WORDS = 1000
# The most words one labelled paragraph or block may hold and still be
# taken for the note its label names. The longest measured was 210. A
# chapter posted as one wall of text that opens "Disclaimer:" is
# several times that.
_LABELLED_BLOCK_MAX_WORDS = 400
# The text after a chapter's last divider is taken for a closing note
# on the strength of one stock phrase in it, which is the weakest
# evidence any pass goes on, so it gets the tightest limits. It may
# hold this many words: the longest closing note measured was 569,
# apart from one AO3 end-notes block of 859, and ``--chapter-notes``
# is the setting for those.
_CLOSING_NOTE_MAX_WORDS = 600
# And it may be this share of its chapter: one part in three. The
# largest closing note measured was 27% of its chapter (thirteen
# numbered notes under a short story). Text after the only divider of
# a chapter with long notes above it is the story, and it is most of
# the chapter.
_CLOSING_NOTE_SHARE = 3
# A removal this small is allowed whatever share of the chapter it is:
# a two-line chapter with a one-line note under it is still a chapter
# with a note.
_NOTE_ALWAYS_SMALL_WORDS = 50

# Characters of scripts written without spaces between words. To
# ``str.split`` a paragraph of Chinese is one word, which would let a
# whole chapter pass for a fifty-word note, so each of these counts as
# a word of its own.
_SPACELESS_SCRIPT_CHARS = (
    "぀-ヿ"                           # kana
    "㐀-䶿一-鿿豈-﫿"  # CJK ideographs
    "฀-๿຀-໿"              # Thai, Lao
    "က-႟ក-៿"              # Myanmar, Khmer
)
_WORD_RE = re.compile(
    f"[{_SPACELESS_SCRIPT_CHARS}]|[^\\s{_SPACELESS_SCRIPT_CHARS}]+"
)
# Tags whose contents are not text a reader sees.
_UNSEEN_TEXT_TAGS = frozenset({"script", "style", "template"})
# Tags that show a reader something other than text.
_PICTURE_TAGS = [
    "img", "picture", "svg", "video", "audio", "iframe", "object", "embed",
    "canvas",
]
# Stands in :func:`_paragraph_lines` for the place where a line ends.
_LINE_ENDS = object()
# Tags that make a block of their own inside another block.
_INNER_BLOCK_TAGS = [
    "p", "div", "blockquote", "center", "li", "pre", "tr",
    "h1", "h2", "h3", "h4", "h5", "h6",
]


# Tags that mark up words inside a line, not a block of their own.
_INLINE_TAGS = frozenset({
    "a", "b", "big", "cite", "code", "em", "font", "i", "s", "small",
    "span", "strike", "strong", "sub", "sup", "tt", "u",
})


def _is_inside_a_line(node, words_after_count: bool = True) -> bool:
    """Whether ``node`` is inline markup with words of the same line
    beside it: a word in italics in the middle of a sentence.

    In a chapter laid out as bare text with line breaks, such a tag is
    a child of the chapter like any paragraph. "It was not <i>the
    end</i>, she told herself" then offers "the end" as a paragraph of
    its own, and the end-marker pass took the rest of the chapter. A
    marker set in bold on a line by itself has line breaks, blocks or
    nothing around it, not words.

    ``words_after_count`` False asks only about words before the tag.
    That is for a chapter banner, which may have its title after it on
    the same line ("<b>Chapter 74</b> – <u>The Title</u>") but opens
    the line it is on.
    """
    if not isinstance(node, Tag) or node.name not in _INLINE_TAGS:
        return False
    sides = [node.previous_siblings]
    if words_after_count:
        sides.append(node.next_siblings)
    for neighbours in sides:
        for neighbour in neighbours:
            if isinstance(neighbour, Tag):
                # A line break or a block ends the line on this side;
                # more inline markup with words in it carries it on.
                if neighbour.name in _INLINE_TAGS and _seen_text(neighbour):
                    return True
                break
            if _seen_text(neighbour):
                return True
    return False


def _word_count(text: str) -> int:
    """How many words ``text`` holds."""
    return len(_WORD_RE.findall(text))


def _seen_text(node) -> str:
    """The text of ``node`` that a reader sees. Nothing for a comment,
    a script or a style sheet, which a plain ``str(node)`` or
    ``get_text`` on the tag itself would hand back as words."""
    if isinstance(node, Tag):
        if node.name in _UNSEEN_TEXT_TAGS:
            return ""
        return node.get_text(" ", strip=True)
    # Comments, doctypes and the like are NavigableString subclasses.
    if type(node) is NavigableString:
        return str(node).strip()
    return ""


def _paragraph_lines(node) -> list[str]:
    """The paragraph-sized pieces of text inside ``node``, split where
    a block in it begins or ends and at its line breaks. A chapter
    kept as one block of lines, and a wrapper around many paragraphs,
    both come apart into the lines a reader would hear as separate,
    and words that stand in a wrapper beside its paragraphs are lines
    too."""
    if not isinstance(node, Tag):
        return [_seen_text(node)]
    lines = [""]
    to_read: list = [node]
    while to_read:
        piece = to_read.pop()
        if piece is _LINE_ENDS or getattr(piece, "name", None) == "br":
            lines.append("")
        elif type(piece) is NavigableString:
            lines[-1] += str(piece)
        elif isinstance(piece, Tag) and piece.name not in _UNSEEN_TEXT_TAGS:
            is_block = piece.name in _INNER_BLOCK_TAGS
            edge = [_LINE_ENDS] if is_block else []
            to_read += [*edge, *reversed(piece.contents), *edge]
    return lines


def _lines_in_paragraphs(node) -> list[str]:
    """The lines of the innermost blocks inside ``node``, or its own
    when it holds none."""
    blocks = node.find_all(_INNER_BLOCK_TAGS) if isinstance(node, Tag) else []
    innermost = [block for block in blocks if block.find(_INNER_BLOCK_TAGS) is None]
    return [line for block in innermost or [node] for line in _paragraph_lines(block)]


def _holds_a_picture(node) -> bool:
    """Whether ``node`` shows something that is not text, which may be
    an illustration of the story and says nothing of whose it is."""
    return isinstance(node, Tag) and (
        node.name in _PICTURE_TAGS or node.find(_PICTURE_TAGS) is not None
    )


def _dialogue_line_count(nodes) -> int:
    """How many paragraph-sized lines in ``nodes`` open with a
    quotation mark and say something. A lone "'" is a mark some authors
    type between the parts of a note, not somebody speaking."""
    count = 0
    for node in nodes:
        for line in _paragraph_lines(node):
            if (
                line.lstrip()[:1] in _OPENING_QUOTES
                and any(c.isalnum() for c in line)
            ):
                count += 1
    return count


def _is_note_sized(span_words: int, words_left_after: int) -> bool:
    """Whether a span is small enough, beside what would be left of its
    chapter, to be an author's note.

    ``words_left_after`` is how much text the chapter would still hold
    with the span gone. No note is longer than :data:`_NOTE_MAX_WORDS`,
    and past :data:`_NOTE_ALWAYS_SMALL_WORDS` it may not be more than
    it leaves behind.

    This is the test for a span nothing vouches for but a label on its
    first line or a model's say-so: a wrapper around a whole chapter,
    a block of lines, a run of paragraphs a model flagged. A span that
    fails is left in the chapter. A note left in costs the reader a few
    lines. Story taken out is gone from the saved book, and nothing
    says so.
    """
    if span_words > _NOTE_MAX_WORDS:
        return False
    if span_words <= _NOTE_ALWAYS_SMALL_WORDS:
        return True
    return span_words <= words_left_after
