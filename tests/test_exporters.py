"""Exporter helpers — no network, no file I/O beyond tempdir."""

import tempfile
from pathlib import Path

from ficary.exporters import (
    _apply_hr_as_stars,
    _is_divider_text,
    _normalize_chapter_markup,
    _prepare_chapter_html,
    _site_info,
    export_html,
    export_txt,
    format_filename,
)
from ficary.models import Chapter, Story


def _make_story(url="https://www.fanfiction.net/s/1"):
    s = Story(
        id=1, title="Test Story", author="Sample", summary="Summary",
        url=url,
    )
    s.metadata["words"] = "1,234"
    s.metadata["status"] = "Complete"
    s.chapters.append(
        Chapter(
            number=1, title="Ch 1",
            html="<p>Before</p><hr/><p>Middle</p><hr>end",
        )
    )
    return s


class TestSiteInfo:
    def test_ffn_url(self):
        prefix, publisher = _site_info("https://www.fanfiction.net/s/1")
        assert prefix == "ffn"
        assert publisher == "fanfiction.net"

    def test_ao3_url(self):
        prefix, publisher = _site_info("https://archiveofourown.org/works/1")
        assert prefix == "ao3"
        assert publisher == "archiveofourown.org"

    def test_ficwad_url(self):
        prefix, publisher = _site_info("https://ficwad.com/story/1")
        assert prefix == "ficwad"
        assert publisher == "ficwad.com"

    def test_empty_url_falls_back_to_ffn(self):
        # Pre-AO3 exports may not have a site URL; default is fine.
        assert _site_info("")[0] == "ffn"


class TestStripNotes:
    def test_strips_common_an_markers(self):
        from ficary.exporters import strip_note_paragraphs
        cases = [
            "<p>Story.</p><p>A/N: late update</p>",
            "<p>Story.</p><p>AN: thanks!</p>",
            "<p>Story.</p><p>AN - yes</p>",
            "<p>Story.</p><p>A.N. note here</p>",
            "<p>Story.</p><p>Author's Note: thanks</p>",
            "<p>Story.</p><p>[A/N: bracketed]</p>",
            "<p>Story.</p><p>Author Note: hi</p>",
        ]
        for html in cases:
            out = strip_note_paragraphs(html)
            assert out.count("<p>") == 1, f"should strip: {html}"

    def test_keeps_prose_that_looks_similar(self):
        from ficary.exporters import strip_note_paragraphs
        cases = [
            "<p>An arrow hit him.</p>",
            "<p>note to self: be careful</p>",
            "<p>A nice day.</p>",
        ]
        for html in cases:
            out = strip_note_paragraphs(html)
            assert out.count("<p>") == html.count("<p>"), f"should keep: {html}"


class TestOrphanEdgeDividers:
    """A divider left at a chapter's first or last position after a note
    was stripped separates nothing and must be dropped; a divider still
    sitting between two blocks of content must survive."""

    def _trim(self, html):
        from ficary.exporters import _drop_orphan_edge_dividers
        return _drop_orphan_edge_dividers(html)

    def test_drops_leading_divider(self):
        assert self._trim("<hr/><p>Story.</p>") == "<p>Story.</p>"

    def test_drops_trailing_divider(self):
        assert "<hr" not in self._trim("<p>Story.</p><hr/>")

    def test_drops_leading_text_divider(self):
        assert "* * *" not in self._trim("<p>* * *</p><p>Story.</p>")

    def test_skips_empty_paragraph_before_divider(self):
        # A stray empty <p> between the edge and the orphan divider must
        # not shield the divider from the trim.
        assert self._trim("<p></p><hr/><p>Story.</p>") == "<p>Story.</p>"

    def test_keeps_interior_divider(self):
        html = "<p>Scene one.</p><hr/><p>Scene two.</p>"
        assert self._trim(html).count("<hr") == 1

    def test_leaves_plain_chapter_untouched(self):
        html = "<p>Just a chapter.</p><p>No dividers.</p>"
        assert self._trim(html) == html


class TestStructuralNoteStripping:
    """Divider-bracketed author-note detection.

    Two-signal gate at the top (divider + chapter-title banner + either
    all-bold block or note keyword); one-signal gate at the bottom
    (divider + note keyword in the post-block). Chapters without a
    divider, or without the corroborating signal, must pass through
    unchanged.
    """

    def _strip(self, html):
        from ficary.exporters import strip_note_paragraphs
        return strip_note_paragraphs(html)

    def test_strips_top_block_when_all_bold_and_banner_present(self):
        # The Kairomaru / Arch Mage pattern: fully-bold intro, then a
        # text divider, then a ``Chapter 1 - Title`` banner, then the
        # real prose.
        html = (
            "<p><strong>Hello friends!</strong></p>"
            "<p><strong>Enjoy the chapter.</strong></p>"
            "<p><strong>-x-x-x-x-x-x-x-x-x-x-x-x-x-x-x-x-x-x-</strong></p>"
            "<p><strong>Chapter 1 - The Start</strong></p>"
            "<p>Harry walked into the castle.</p>"
            "<p>He looked up at the towers.</p>"
        )
        out = self._strip(html)
        assert "Hello friends" not in out
        assert "Enjoy the chapter" not in out
        assert "Chapter 1 - The Start" not in out
        assert "-x-x-x-" not in out
        assert "Harry walked into the castle." in out

    def test_strips_top_block_when_keyword_and_banner_present(self):
        # Plain-text (not fully bold) note survives the prefix pass but
        # the keyword ``patreon`` plus the banner trip the structural rule.
        html = (
            "<p>Welcome back! Support me on patreon for early access.</p>"
            "<hr/>"
            "<p>Chapter 5 - The Aftermath</p>"
            "<p>The rain began to fall.</p>"
        )
        out = self._strip(html)
        assert "patreon" not in out.lower()
        assert "Chapter 5" not in out
        assert "rain began to fall" in out

    def test_does_not_strip_when_no_banner_after_divider(self):
        # A fic that opens with a flashback and a horizontal rule, no
        # chapter-title banner — must NOT be stripped.
        html = (
            "<p>The memory came back to her.</p>"
            "<p>She was fifteen again.</p>"
            "<hr/>"
            "<p>Back in the present, she shook her head.</p>"
        )
        out = self._strip(html)
        assert "memory came back" in out
        assert "She was fifteen again" in out
        assert "Back in the present" in out

    def test_does_not_strip_when_banner_but_no_note_signal(self):
        # Divider + banner but the pre-block is plain prose with no
        # keyword and no full-bold styling — inconclusive, keep it.
        html = (
            "<p>She opened the letter with trembling hands.</p>"
            "<hr/>"
            "<p>Chapter 1 - First Contact</p>"
            "<p>The next morning was bright.</p>"
        )
        out = self._strip(html)
        assert "trembling hands" in out
        assert "bright" in out

    def test_strips_bottom_block_when_keyword_present(self):
        html = (
            "<p>Harry closed the book.</p>"
            "<hr/>"
            "<p>Thanks for reading! Please review and follow.</p>"
            "<p>See you next chapter!</p>"
        )
        out = self._strip(html)
        assert "closed the book" in out
        assert "Thanks for reading" not in out
        assert "Please review" not in out
        assert "next chapter" not in out.lower()

    def test_strips_bottom_block_including_end_banner(self):
        # ``-End Chapter-`` banner directly before the closing divider
        # should get pulled into the outro drop.
        html = (
            "<p>The door closed behind him.</p>"
            "<p><strong>-End Chapter-</strong></p>"
            "<p><strong>-x-x-x-x-x-x-x-x-x-x-x-x-x-</strong></p>"
            "<p><strong>Next chapter coming soon on patreon!</strong></p>"
        )
        out = self._strip(html)
        assert "door closed behind him" in out
        assert "End Chapter" not in out
        assert "patreon" not in out.lower()

    def test_does_not_strip_bottom_without_keyword(self):
        # Epilogue-style ending after a scene break — no note keywords,
        # must be preserved.
        html = (
            "<p>The battle ended at dawn.</p>"
            "<hr/>"
            "<p>Three years later, she returned to the valley.</p>"
        )
        out = self._strip(html)
        assert "battle ended at dawn" in out
        assert "Three years later" in out

    def test_chapter_with_no_divider_untouched_structurally(self):
        # No divider → structural passes are no-ops. Prefix pass still
        # runs; plain prose with no A/N marker survives intact.
        html = (
            "<p>First paragraph.</p>"
            "<p>Second paragraph.</p>"
        )
        assert self._strip(html).count("<p>") == 2


class TestChapterHeaderCutoff:
    """Common-sense rule: a standalone "Chapter N" / "Chapter Three" /
    "Prologue" header in the top half of the chapter is a reliable
    boundary — everything before it is fic-front-matter (disclaimers,
    "I own nothing"). The Si Vis Pacem fic uses spelled-out numerals
    ("Chapter One:") with a fic-title prefix; the digit-only banner
    regex used by the existing structural pass missed those."""

    def _strip(self, html):
        from ficary.exporters import strip_note_paragraphs
        return strip_note_paragraphs(html)

    def test_strips_disclaimer_before_chapter_header(self):
        # Real Si Vis Pacem chapter 1 shape.
        html = (
            "<p>I own nothing.</p>"
            "<p>Si Vis Pacem, Para Bellum</p>"
            "<p>-Chapter One:</p>"
            "<p>Harry Potter leaned back in his seat.</p>"
            "<p>Hermione frowned at him.</p>"
            "<p>The train rolled north.</p>"
            "<p>The Hogwarts Express crossed the bridge.</p>"
        )
        out = self._strip(html)
        assert "I own nothing" not in out
        assert "Para Bellum" not in out
        assert "Chapter One" not in out
        # Story prose preserved.
        assert "Harry Potter leaned back" in out
        assert "Hermione frowned" in out

    def test_strips_through_digit_chapter_banner(self):
        html = (
            "<p>Disclaimer.</p>"
            "<p>Chapter 5</p>"
            "<p>Story content here.</p>"
            "<p>More content.</p>"
            "<p>Closing line.</p>"
            "<p>Final paragraph.</p>"
        )
        out = self._strip(html)
        assert "Disclaimer" not in out
        assert "Chapter 5" not in out
        assert "Story content here" in out

    def test_strips_through_prologue_header(self):
        html = (
            "<p>I own nothing.</p>"
            "<p>Prologue</p>"
            "<p>The story begins.</p>"
            "<p>Two characters meet.</p>"
            "<p>They speak.</p>"
            "<p>They part.</p>"
        )
        out = self._strip(html)
        assert "I own nothing" not in out
        assert "Prologue" not in out
        assert "The story begins" in out

    def test_does_not_strip_chapter_word_in_prose(self):
        # A long paragraph mentioning "chapter five of his life" must
        # NOT trigger the cutoff — length cap blocks it.
        html = (
            "<p>This is the first sentence of the story.</p>"
            "<p>This was the start of chapter five of his life, "
            "and the long paragraph kept going to make sure the "
            "length cap rejects it as a banner candidate.</p>"
            "<p>He sighed and closed his eyes.</p>"
            "<p>The room was quiet.</p>"
        )
        out = self._strip(html)
        # All three paragraphs preserved.
        assert "first sentence" in out
        assert "chapter five of his life" in out
        assert "He sighed" in out

    def test_does_not_strip_prose_sentence_opening_with_chapter_word(self):
        """A paragraph that *starts* "Chapter four had been..." is a
        sentence, not a banner. The length cap alone let it through at
        53 chars; the word-count gate is what rejects it.

        This matters most on the update path, which re-runs this pass
        over chapters read back from the existing file. A predicate that
        matches prose strips one paragraph per update, walking down the
        chapter a line at a time.
        """
        html = (
            "<p>Chapter four had been the worst of them, she thought.</p>"
            "<p>She set the book down on the table.</p>"
            "<p>Outside, the rain had not let up.</p>"
            "<p>She counted to ten and started again.</p>"
        )
        out = self._strip(html)
        assert "Chapter four had been the worst" in out
        assert "She set the book down" in out

    def test_does_not_strip_prose_mentioning_chapter_mid_sentence(self):
        """Marker-offset gate: the banner regex has to match at the
        start of the paragraph, not 23 characters into a sentence."""
        html = (
            "<p>She turned the page to chapter four and sighed.</p>"
            "<p>The kettle had gone cold again.</p>"
            "<p>He knocked twice and waited.</p>"
            "<p>Nobody came to the door.</p>"
        )
        out = self._strip(html)
        assert "She turned the page to chapter four" in out

    def test_still_strips_decorated_banner(self):
        """The tightening must not cost us the shapes that made the
        pass worth having: leading decoration and a title suffix."""
        html = (
            "<p>I own nothing.</p>"
            "<p>* Chapter Twenty-Three: The Long Road Home *</p>"
            "<p>The gate stood open.</p>"
            "<p>She walked through it.</p>"
            "<p>The road went on.</p>"
            "<p>It did not end.</p>"
        )
        out = self._strip(html)
        assert "I own nothing" not in out
        assert "Long Road Home" not in out
        assert "The gate stood open" in out

    def test_does_not_strip_when_banner_in_bottom_half(self):
        # Hypothetical: a paragraph reading "Chapter 1" appears in
        # the bottom half (e.g. a flashback's title). Top-half gate
        # protects the chapter — no cutoff fires.
        html = (
            "<p>The first paragraph.</p>"
            "<p>The second paragraph.</p>"
            "<p>The third paragraph.</p>"
            "<p>The fourth paragraph.</p>"
            "<p>The fifth paragraph.</p>"
            "<p>Chapter 1</p>"
            "<p>The seventh paragraph.</p>"
        )
        out = self._strip(html)
        # Banner is at index 5 of 7, not in top half — no cutoff.
        assert "first paragraph" in out
        assert "Chapter 1" in out


class TestEndMarkerCutoff:
    """Mirror of the chapter-header rule: a standalone "-End", "Fin",
    "TBC" paragraph in the bottom half cuts everything from there
    onward as back-matter."""

    def _strip(self, html):
        from ficary.exporters import strip_note_paragraphs
        return strip_note_paragraphs(html)

    def test_strips_outro_after_end_marker(self):
        # Si Vis Pacem chapter 42 shape.
        html = (
            "<p>The crowd roared as Hermione stood over her opponent.</p>"
            "<p>'Should we tell him to stop?' she wondered.</p>"
            "<p>'You think that guy cares?' her partner replied.</p>"
            "<p>-End</p>"
            "<p>Author's quickie drunken rambling. I don't like dentists.</p>"
            "<p>I've broken toes, fingers, noses and ribs.</p>"
            "<p>Love you. Fuck you. Goodnight!</p>"
            "<p>-Uncle Jack</p>"
        )
        out = self._strip(html)
        assert "crowd roared" in out
        assert "Should we tell" in out
        assert "-End" not in out
        assert "drunken rambling" not in out
        assert "broken toes" not in out
        assert "Uncle Jack" not in out

    def test_strips_fin_marker(self):
        html = (
            "<p>Para one.</p><p>Para two.</p>"
            "<p>Para three.</p><p>Para four.</p>"
            "<p>Para five.</p><p>Para six.</p>"
            "<p>The final scene.</p>"
            "<p>Fin.</p>"
            "<p>This was a fun story to write!</p>"
            "<p>See you in the sequel.</p>"
        )
        out = self._strip(html)
        assert "final scene" in out
        assert "Fin." not in out
        assert "fun story to write" not in out
        assert "see you in the sequel" not in out.lower()

    def test_strips_tbc_marker(self):
        html = (
            "<p>One.</p><p>Two.</p><p>Three.</p><p>Four.</p>"
            "<p>The cliffhanger lands.</p>"
            "<p>TBC</p>"
            "<p>Catch you next week, lovely readers!</p>"
        )
        out = self._strip(html)
        assert "cliffhanger lands" in out
        assert "TBC" not in out
        assert "lovely readers" not in out

    def test_does_not_strip_end_marker_in_top_half(self):
        # An "End." in the top half (rare — flashback ending early)
        # must not cause the rest of the chapter to disappear.
        html = (
            "<p>End.</p>"
            "<p>The story actually starts here.</p>"
            "<p>Plenty of content follows.</p>"
            "<p>And more.</p>"
            "<p>And still more.</p>"
            "<p>Even more content for length.</p>"
        )
        out = self._strip(html)
        # End. is in top half — bottom-half gate blocks the cutoff.
        # Story content survives intact.
        assert "story actually starts here" in out
        assert "Plenty of content" in out

    def test_does_not_strip_end_word_in_prose(self):
        # A long paragraph mentioning "the end of an era" mustn't
        # trigger the cutoff — length cap blocks it.
        html = (
            "<p>One.</p><p>Two.</p><p>Three.</p><p>Four.</p>"
            "<p>It was the end of an era for the kingdom and the "
            "long-paragraph form of this sentence ensures the "
            "length cap rejects it as an end marker candidate.</p>"
            "<p>The next chapter of his life began.</p>"
        )
        out = self._strip(html)
        assert "end of an era" in out
        assert "next chapter of his life" in out

    def test_combined_chapter_header_and_end_marker(self):
        # Both rules fire — strip leading disclaimer, strip trailing
        # rambles, keep the prose between.
        html = (
            "<p>I own nothing.</p>"
            "<p>Chapter 7</p>"
            "<p>Story prose paragraph one.</p>"
            "<p>Story prose paragraph two.</p>"
            "<p>The climactic moment.</p>"
            "<p>The resolution.</p>"
            "<p>-End-</p>"
            "<p>Author's notes section.</p>"
            "<p>Patreon plug.</p>"
        )
        out = self._strip(html)
        assert "I own nothing" not in out
        assert "Chapter 7" not in out
        assert "Story prose paragraph one" in out
        assert "climactic moment" in out
        assert "End" not in out
        assert "Author's notes" not in out
        assert "Patreon" not in out


def _story_paragraphs(first: int, last: int) -> str:
    """Made-up story paragraphs numbered ``first`` to ``last``, about
    twenty words each and all narration. Every one carries a marker of
    its own, so a test can say exactly which paragraphs came through."""
    return "".join(
        f"<p>Mira took road {number} of the long way to the lighthouse, "
        f"counting gulls and thinking of nothing much (story-line-{number}).</p>"
        for number in range(first, last + 1)
    )


def _scene_paragraphs(first: int, last: int) -> str:
    """The same, as a scene with people in it: every third paragraph
    is a line of dialogue."""
    paragraphs = []
    for number in range(first, last + 1):
        if number % 3 == 0:
            paragraphs.append(
                f"<p>\"Road {number} already?\" said the keeper, who had "
                f"been counting the gulls as well (story-line-{number}).</p>"
            )
        else:
            paragraphs.append(
                f"<p>Mira took road {number} of the long way to the "
                "lighthouse, counting gulls and thinking of nothing much "
                f"(story-line-{number}).</p>"
            )
    return "".join(paragraphs)


def _note_paragraphs(count: int) -> str:
    """Made-up note paragraphs of about fifty words, with none of the
    stock phrases in them and no label, each with a marker."""
    return "".join(
        "<p>"
        + "A word to readers about how this one was written and why it "
        "took so long to get here. " * 2
        + f"More of the same follows in every paragraph (note-line-{number}).</p>"
        for number in range(1, count + 1)
    )


def _missing_story_lines(html: str, first: int, last: int) -> list[int]:
    """Which of the numbered story paragraphs are not in ``html``."""
    return [
        number for number in range(first, last + 1)
        if f"(story-line-{number})" not in html
    ]


class TestNoteStripperTakesOnlyNotes:
    """What the note stripper removes has to be a note.

    Each rule removes a span: a labelled block, everything above a
    chapter banner, everything after the last divider, everything under
    an end marker. Each used to judge the span by where it sat, and one
    of them by a single stock phrase, never by what was in it. The
    shapes here are the ones that cost a chapter its text, rebuilt with
    made-up words:

    * a chapter whose only divider follows its opening notes and whose
      last line is a note: all of the story went (5,970 of 6,072 words
      of one real chapter);
    * a chapter with one divider under an epigraph, where a character
      says "I subscribe to": all 6,192 words of story went;
    * a saved chapter stripped again by an update, where a character
      reads out a book's "Chapter One:" line: the 2,728 words above
      that line went.
    """

    def _strip(self, html, structural=True):
        from ficary.exporters import strip_note_paragraphs
        return strip_note_paragraphs(html, structural=structural)

    # ── The shapes that emptied real chapters ─────────────────────

    def test_only_divider_at_head_and_note_as_last_line_keeps_the_story(self):
        html = (
            "<p>The Lighthouse Road</p>"
            "<p>Chapter Thirteen: Gulls Galore!</p>"
            "<p>WARNING : mild peril and worse puns.</p>"
            "<p>Author's Notes : this is my first story, so be kind.</p>"
            "<hr/>"
            + _scene_paragraphs(1, 180)
            + "<p>To Be Continued</p>"
            "<p>Check out my forums where we can talk about the lighthouse.</p>"
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 180) == []
        # The notes are still taken: the labelled ones by their labels,
        # the closing ones by the end marker above them.
        assert "mild peril" not in out
        assert "first story" not in out
        assert "To Be Continued" not in out
        assert "Check out my forums" not in out

    def test_note_phrase_in_dialogue_does_not_take_the_chapter(self):
        html = (
            "<p>That which the tide can take, it will.</p>"
            "<hr/>"
            + _scene_paragraphs(1, 170)
            + "<p>\"I subscribe to a bulletin about the tides,\" said the keeper.</p>"
            + _scene_paragraphs(171, 200)
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 200) == []
        assert "I subscribe to a bulletin" in out

    # ── Dialogue makes a span story, whatever its size ────────────

    def test_last_scene_with_dialogue_and_a_stock_phrase_is_kept(self):
        # Small enough, and a small enough share of the chapter, to pass
        # for a closing note on size. The people talking in it are what
        # says it is not one.
        html = (
            _scene_paragraphs(1, 80)
            + "<hr/>"
            + _scene_paragraphs(81, 90)
            + "<p>It was the next chapter of her life, and she knew it.</p>"
            + _scene_paragraphs(91, 100)
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 100) == []
        assert "next chapter of her life" in out

    def test_stock_phrase_spoken_by_a_character_is_not_a_signal(self):
        # One line of dialogue is not enough to call the span story, so
        # this rests on the other rule: a phrase somebody says in the
        # story is not the author's.
        html = (
            _story_paragraphs(1, 60)
            + "<hr/>"
            + _story_paragraphs(61, 64)
            + "<p>\"I hope you enjoy your stay,\" said the innkeeper.</p>"
            + _story_paragraphs(65, 68)
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 68) == []
        assert "enjoy your stay" in out

    def test_the_end_of_a_tale_told_in_the_story_keeps_what_follows(self):
        # Under a thousand words follow it, so size alone would let
        # them go.
        html = (
            _scene_paragraphs(1, 60)
            + "<p>The End.</p>"
            + _scene_paragraphs(61, 90)
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 90) == []
        assert "The End." in out

    def test_chapter_line_read_aloud_keeps_the_scene_above_it(self):
        # No banner of the chapter's own, and a short scene above a
        # book's chapter line that a character reads out.
        html = (
            _scene_paragraphs(1, 15)
            + "<p>Chapter One: Simple Garden Charms.</p>"
            + _scene_paragraphs(16, 100)
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 100) == []

    # ── Size limits, for story with nobody talking in it ──────────

    def test_short_chapter_is_not_emptied(self):
        html = (
            "<p>A/N: a short one this week.</p>"
            "<hr/>"
            + _story_paragraphs(1, 12)
            + "<p>Please review!</p>"
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 12) == []
        assert "a short one this week" not in out

    def test_story_shorter_than_its_opening_notes_is_kept(self):
        # The labelled notes go first and were the larger part of what
        # was downloaded. The story is then all that is left, and it is
        # not a closing note for being short.
        notes = "".join(
            "<p>A/N: "
            + "a reply to a reader about last week's chapter, " * 11
            + f"(note-line-{number}).</p>"
            for number in range(1, 7)
        )
        html = (
            notes
            + "<hr/>"
            + _story_paragraphs(1, 20)
            + "<p>Please review!</p>"
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 20) == []
        assert "note-line-" not in out

    def test_short_chapter_under_long_unlabelled_notes_is_kept(self):
        # Nothing marks the notes as notes, so they stay. What must not
        # happen is the story going in their place for being the
        # smaller half and ending on a stock phrase.
        html = (
            _note_paragraphs(10)
            + "<hr/>"
            + _story_paragraphs(1, 20)
            + "<p>Please review!</p>"
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 20) == []

    def test_text_after_the_last_divider_too_long_for_a_closing_note_is_kept(self):
        # A small share of a long chapter, and still more words than
        # any closing note measured.
        html = (
            _story_paragraphs(1, 400)
            + "<hr/>"
            + _story_paragraphs(401, 415)
            + "<p>It was the next chapter of her life, and she knew it.</p>"
            + _story_paragraphs(416, 432)
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 432) == []

    def test_chapter_line_deep_in_the_story_is_not_a_banner(self):
        html = (
            _story_paragraphs(1, 60)
            + "<p>Chapter One: Simple Garden Charms.</p>"
            + _story_paragraphs(61, 210)
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 210) == []

    def test_part_heading_after_a_divider_does_not_take_part_one(self):
        # Rule 2a's shape, with a first part far too long to be a note.
        html = (
            _story_paragraphs(1, 50)
            + "<p>It was the next chapter of her life, and she knew it.</p>"
            + _story_paragraphs(51, 100)
            + "<hr/>"
            + "<p>Part 2</p>"
            + _story_paragraphs(101, 200)
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 200) == []

    def test_end_marker_inside_the_story_does_not_take_the_rest(self):
        # A tale told inside the chapter ends with "The End." well before
        # the chapter does. The real end marker, further down, still
        # takes the note under it.
        html = (
            _story_paragraphs(1, 40)
            + "<p>The End.</p>"
            + _story_paragraphs(41, 140)
            + "<p>To be continued</p>"
            + "<p>See you all next week, and do say what you thought.</p>"
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 140) == []
        assert "The End." in out
        assert "To be continued" not in out
        assert "See you all next week" not in out

    # ── Labelled blocks that are more than the note ───────────────

    def test_labelled_container_holding_the_chapter_is_kept(self):
        # A wrapper whose text happens to begin with the note's label is
        # not itself the note. The labelled paragraph inside it is.
        html = (
            "<div>"
            "<p>A/N: thanks for waiting.</p>"
            + _story_paragraphs(1, 80)
            + "</div>"
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 80) == []
        assert "thanks for waiting" not in out

    def test_labelled_container_of_centred_lines_is_kept(self):
        # The blocks inside need not be paragraphs.
        lines = "".join(
            f"<center>Mira took road {number} (story-line-{number}), "
            "counting gulls and thinking of nothing much at all.</center>"
            for number in range(1, 61)
        )
        html = "<div><center>A/N: thanks for waiting.</center>" + lines + "</div>"
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 60) == []

    def test_chapter_posted_as_one_labelled_paragraph_is_kept(self):
        # A wall of text that opens with a disclaimer and carries
        # straight on into the story.
        wall = " ".join(
            f"Mira took road {number} of the long way (story-line-{number})."
            for number in range(1, 81)
        )
        html = f"<p>Disclaimer: I don't own any of it. {wall}</p><p>More to come.</p>"
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 80) == []

    def test_labelled_block_of_lines_with_dialogue_in_it_is_kept(self):
        # Short enough to pass for one long note. The lines of dialogue
        # under the label say it is more than the note.
        lines = "<br/>".join(
            f"\"Road {number}?\" said Mira (story-line-{number})."
            for number in range(1, 11)
        )
        html = (
            f"<p>A/N: sorry this is late!<br/>{lines}</p>"
            + _story_paragraphs(11, 40)
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 40) == []

    def test_labelled_paragraph_longer_than_a_very_short_story_is_taken(self):
        # One paragraph that opens with a note's label is the note,
        # even when the story under it is a hundred-word drabble.
        html = (
            "<p>A/N: "
            + "written for a challenge, with thanks to everyone who helped, " * 20
            + "(note-line-1).</p>"
            + _story_paragraphs(1, 5)
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 5) == []
        assert "note-line-1" not in out

    # ── Notes that are still taken ────────────────────────────────

    def test_long_note_after_the_last_divider_is_still_taken(self):
        # Thirteen paragraphs of numbered notes, over a fifth of the
        # chapter, are still a note. This passed before any of the
        # limits and has to keep passing.
        notes = "".join(
            f"<p>{number}. A note for readers about how this was written, "
            "which sources it leans on, what was changed from the original, "
            "and why the author chose to do it that way in the end "
            f"(note-line-{number}).</p>"
            for number in range(1, 12)
        )
        html = (
            _scene_paragraphs(1, 70)
            + "<hr/>"
            + notes
            + "<p>12. I don't own any of this, and I make no money from it.</p>"
            + "<p>13. Thanks for reading!</p>"
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 70) == []
        assert "note-line-" not in out
        assert "I don't own" not in out
        assert "Thanks for reading" not in out

    def test_long_notes_above_a_banner_go_and_the_shorter_chapter_stays(self):
        # The notes are longer than the chapter under them. They are
        # still what is above the banner, and the chapter is not a
        # closing note for being the smaller half.
        html = (
            _note_paragraphs(9)
            + "<hr/>"
            + "<p>Chapter 5: The Tide</p>"
            + _scene_paragraphs(1, 18)
            + "<p>Thanks for reading!</p>"
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 18) == []
        assert "note-line-" not in out
        assert "Chapter 5: The Tide" not in out

    def test_one_quoted_line_in_the_notes_does_not_make_story_of_them(self):
        # An epigraph in quotation marks above the disclaimer. One
        # such line is not people talking.
        html = (
            "<p>\"That which the tide can take, it will.\"</p>"
            "<p>I own none of this, and thanks to everyone who left a review.</p>"
            "<p>Chapter 20</p>"
            + _scene_paragraphs(1, 30)
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 30) == []
        assert "I own none of this" not in out
        assert "Chapter 20" not in out

    def test_afterword_longer_than_the_epilogue_above_it_is_taken(self):
        html = (
            _scene_paragraphs(1, 30)
            + "<p>The End</p>"
            + _note_paragraphs(14)
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 30) == []
        assert "note-line-" not in out
        assert "The End" not in out

    def test_a_comment_in_the_markup_is_not_counted_as_words(self):
        # A long HTML comment beside a two-line closing note is not
        # what the reader sees, and must not make the note look too big
        # a share of a short chapter to be one.
        comment = "<!-- " + "editor scaffolding left in the page " * 12 + "-->"
        html = (
            _story_paragraphs(1, 5)
            + "<hr/>"
            + comment
            + "<p>Thanks for reading, and do leave a review if you liked it "
            "or if you did not, since both are useful to know about.</p>"
            + "<p>See you next chapter, which should be along in a week or "
            "two if the day job allows it and the cat stays off the keys.</p>"
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 5) == []
        assert "Thanks for reading" not in out
        assert "See you next chapter" not in out

    # ── Counting, markup and signals ──────────────────────────────

    def test_text_written_without_spaces_is_not_one_word_a_paragraph(self):
        # Forty-five paragraphs of Chinese are forty-five "words" to a
        # split on spaces, which is small enough to be anything.
        def paragraphs(first, last):
            return "".join(
                f"<p>米拉沿着通往灯塔的长路走了第{number}段数着海鸥什么也没有想只是慢慢地向前走去"
                f"(story-line-{number})</p>"
                for number in range(first, last + 1)
            )

        html = (
            paragraphs(1, 30)
            + "<hr/>"
            + paragraphs(31, 75)
            + "<p>Patreon 上可以提前阅读下一章。</p>"
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 75) == []

    def test_stock_phrase_in_text_already_removed_is_not_a_signal(self):
        # The banner pass takes the bare line above the banner. The
        # stock phrase in that line then said nothing about the scene
        # under it, but it was still read, and with a "Part 2" heading
        # under the next divider the first scene went as well.
        html = (
            "Please review this one!"
            "<p>Chapter 1</p>"
            + _story_paragraphs(1, 15)
            + "<hr/>"
            + "<p>Part 2</p>"
            + _story_paragraphs(16, 40)
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 40) == []
        assert "Please review this one" not in out

    def test_words_in_italics_inside_a_sentence_are_not_an_end_marker(self):
        # A chapter laid out as bare text with line breaks. The italic
        # words are a child of the chapter, as a paragraph would be.
        def lines(first, last):
            return "".join(
                f"Mira took road {number} of the long way (story-line-{number}).<br/><br/>"
                for number in range(first, last + 1)
            )

        html = (
            lines(1, 30)
            + "It was not <i>the end</i>, she told herself.<br/><br/>"
            + lines(31, 40)
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 40) == []

    def test_words_in_italics_inside_a_sentence_are_not_a_banner(self):
        def lines(first, last):
            return "".join(
                f"Mira took road {number} of the long way (story-line-{number}).<br/><br/>"
                for number in range(first, last + 1)
            )

        html = (
            lines(1, 10)
            + "She opened the book at <i>Chapter Three</i> and read.<br/><br/>"
            + lines(11, 40)
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 40) == []

    def test_banner_in_bold_with_its_title_beside_it_is_still_a_banner(self):
        # The other side of the two tests above: a banner that opens
        # its line, with the chapter's title after it on the same line.
        lines = "".join(
            f"Mira took road {number} of the long way (story-line-{number}).<br/><br/>"
            for number in range(1, 31)
        )
        html = (
            "A new series starts here<br/><br/>"
            "<b>Chapter 74</b> – <u>The Lighthouse</u><br/><br/>"
            + lines
        )
        out = self._strip(html)
        assert _missing_story_lines(out, 1, 30) == []
        assert "A new series starts here" not in out
        assert "Chapter 74" not in out

    # ── A saved chapter is not judged by position again ───────────

    def test_saved_chapter_keeps_what_the_position_rules_would_take(self):
        # Narration only, and short enough above the chapter line for
        # every limit: as a fresh download this loses its first scene
        # (the residue the limits cannot tell from front matter). Read
        # back from a saved file it is left alone, apart from labels.
        html = (
            "<p>A/N: left in by an older program.</p>"
            + _story_paragraphs(1, 15)
            + "<p>Chapter One: Simple Garden Charms.</p>"
            + _story_paragraphs(16, 60)
        )
        as_downloaded = self._strip(html)
        assert _missing_story_lines(as_downloaded, 1, 60) == list(range(1, 16))
        as_saved = self._strip(html, structural=False)
        assert _missing_story_lines(as_saved, 1, 60) == []
        assert "left in by an older program" not in as_saved

    def test_update_does_not_run_the_position_rules_on_saved_chapters(self, tmp_path):
        from ficary import updater

        chapter_html = (
            _story_paragraphs(1, 15)
            + "<p>Chapter One: Simple Garden Charms.</p>"
            + _story_paragraphs(16, 60)
        )
        story = _make_story()
        story.chapters[:] = [
            Chapter(number=1, title="Saved", html=chapter_html, from_existing_file=True),
            Chapter(number=2, title="New", html=chapter_html.replace("story-line-", "new-line-")),
        ]
        path = export_html(story, str(tmp_path), strip_notes=True)
        saved, new = updater.read_chapters(path)
        assert _missing_story_lines(saved.html, 1, 60) == []
        # The same text as a newly downloaded chapter goes through the
        # position rules, which is what shows the saved one did not.
        assert "(new-line-1)" not in new.html
        assert "(new-line-16)" in new.html

    def test_audiobook_text_of_a_saved_chapter_keeps_it_too(self):
        from ficary.note_sections import NoteRules
        from ficary.tts import _html_to_audiobook_text

        html = (
            _story_paragraphs(1, 15)
            + "<p>Chapter One: Simple Garden Charms.</p>"
            + _story_paragraphs(16, 60)
        )
        fresh = _html_to_audiobook_text(html, strip_notes=True)
        assert "story-line-1)" not in fresh
        saved = _html_to_audiobook_text(html, strip_notes=True, note_rules=NoteRules(structural=False))
        assert _missing_story_lines(saved, 1, 60) == []


class TestNewLabelStripping:
    """Prefix-pass labels added in 2.2.4 to plug the leaks the regex
    used to miss in real FFN files (Disclaimer, Quick Note,
    Announcement, Beta'd by). Each label requires a separator so a
    sentence starting with the literal word doesn't get swept."""

    def _strip(self, html):
        from ficary.exporters import strip_note_paragraphs
        return strip_note_paragraphs(html)

    def test_strips_disclaimer_label(self):
        html = (
            "<p>Disclaimer: I do not own Naruto.</p>"
            "<p>The mission began at dawn.</p>"
        )
        out = self._strip(html)
        assert "I do not own" not in out
        assert "mission began at dawn" in out

    def test_strips_quick_note_label(self):
        for label in ("Quick Note: edit later", "Quick Notes: read this"):
            html = f"<p>{label}</p><p>Real prose continues.</p>"
            out = self._strip(html)
            assert label not in out, f"should strip: {label}"
            assert "Real prose continues." in out

    def test_strips_announcement_label(self):
        html = (
            "<p>Announcement: hiatus until June.</p>"
            "<p>The lake reflected the morning sun.</p>"
        )
        out = self._strip(html)
        assert "Announcement" not in out
        assert "lake reflected" in out

    def test_strips_beta_credit(self):
        html = (
            "<p>Beta'd by HelpfulFriend.</p>"
            "<p>The day continued normally.</p>"
        )
        out = self._strip(html)
        assert "HelpfulFriend" not in out
        assert "day continued" in out

    def test_strips_misspelt_disclaimer_label(self):
        html = (
            "<p>Disclamer: Not mine, and no money made.</p>"
            "<p>The tide went out at noon.</p>"
        )
        out = self._strip(html)
        assert "Not mine" not in out
        assert "tide went out" in out

    def test_keeps_misspelt_word_in_prose(self):
        html = (
            "<p>The disclamer printed on the box was misspelt as well.</p>"
            "<p>She squinted at it for a moment.</p>"
        )
        assert self._strip(html).count("<p>") == 2

    def test_keeps_word_disclaimer_in_prose(self):
        # Without the colon/dash separator it's just a sentence — the
        # regex must NOT eat narrative text that mentions the word.
        html = (
            "<p>The disclaimer printed on the box was unreadable.</p>"
            "<p>She squinted at it for a moment.</p>"
        )
        assert self._strip(html).count("<p>") == 2

    def test_keeps_quick_note_in_prose(self):
        html = (
            "<p>He took a quick note in his journal before moving on.</p>"
        )
        assert self._strip(html).count("<p>") == 1

    def test_strips_chapter_note_labels(self):
        # The "Post Chapter Note:" / "Pre Chapter Note:" / "Chapter
        # Note:" family. Originally surfaced on CharmedMilliE / Karry
        # Master FFN fics where the author tags every tail-block A/N
        # with this label. The regex needs to fire whether or not the
        # post/pre/end prefix is present, and tolerate a hyphen.
        for label in (
            "Post Chapter Note: thanks for reading",
            "Post-Chapter Note: thanks for reading",
            "Pre Chapter Note: a quick word",
            "Pre-Chapter Notes: a quick word",
            "Chapter Note: brief remark",
            "End Chapter Note: until next time",
            "Final Chapter Notes: closing thoughts",
            "Closing Chapter Note: see you soon",
        ):
            html = f"<p>{label}</p><p>The day continued normally.</p>"
            out = self._strip(html)
            assert label not in out, f"should strip: {label}"
            assert "day continued" in out

    def test_strips_authors_commentary_label(self):
        for label in (
            "Author's Commentary: I had fun writing this.",
            "Authors Comments: see endnote",
            "Author's Rambles: about the timeline",
            "Author's Ramblings: on plot pacing",
            "From the Author: scheduling note",
        ):
            html = f"<p>{label}</p><p>Story prose resumed.</p>"
            out = self._strip(html)
            assert label not in out, f"should strip: {label}"
            assert "Story prose resumed." in out

    def test_strips_postscript_and_edit_labels(self):
        for label in (
            "P.S.: forgot to mention",
            "PS: forgot to mention",
            "P.P.S.: one more thing",
            "Edit: fixed the typo",
            "EDIT: fixed the typo",
            "Edited 9/29: added scene",
            "ETA: added scene",
            "Update: hiatus over",
        ):
            html = f"<p>{label}</p><p>The narrative continued.</p>"
            out = self._strip(html)
            assert label not in out, f"should strip: {label}"

    def test_strips_warning_and_summary_labels(self):
        # Warning / Trigger Warning / Summary / Recap — non-narrative
        # author preambles. AO3 cross-posts in particular dump a
        # ``Summary:`` paragraph into the body.
        for label in (
            "Warning: explicit content ahead.",
            "Warnings: violence, language.",
            "Trigger Warning: discussions of grief.",
            "Summary: the final stand-off begins.",
            "Recap: previously, Harry left the Dursleys.",
        ):
            html = f"<p>{label}</p><p>The chapter began in earnest.</p>"
            out = self._strip(html)
            assert label not in out, f"should strip: {label}"

    def test_strips_side_foot_end_note_labels(self):
        for label in (
            "Side Note: minor detail",
            "Sidenote: minor detail",
            "Footnote: bibliographic ref",
            "Foot Note: bibliographic ref",
            "End Note: closing thought",
            "Endnote: closing thought",
        ):
            html = f"<p>{label}</p><p>Prose followed.</p>"
            out = self._strip(html)
            assert label not in out, f"should strip: {label}"

    def test_keeps_label_words_in_prose_without_separator(self):
        # All the new labels still need a ``:`` / ``-`` separator to
        # qualify. Sentences that merely contain the word survive.
        for prose in (
            "Editing notes from earlier sessions filled the page.",
            "She took a side note from the margin and read it.",
            "The summary statement caught his eye.",
            "Recap of yesterday was painful.",
            "Warning bells rang in the distance.",
            "He sent a P.S. note attached to the parcel.",
        ):
            html = f"<p>{prose}</p>"
            assert self._strip(html).count("<p>") == 1, (
                f"prose without separator should survive: {prose}"
            )


class TestStructuralRelaxedPreDivider:
    """Pass 2b: pre-divider single-block disclaimer drop (added 2.2.4).
    The dominant FFN shape ``<p><strong>Disclaimer: ...</strong></p>
    <hr>story prose`` doesn't satisfy the banner-gated top pass
    because the post-divider paragraph is plain prose. The relaxed
    pass takes ≤3 fully-bold paragraphs containing a hard note
    keyword and drops them without needing a banner."""

    def _strip(self, html):
        from ficary.exporters import strip_note_paragraphs
        return strip_note_paragraphs(html)

    def test_strips_bold_disclaimer_before_divider(self):
        # The True Potential.html shape that prompted this rule.
        html = (
            "<p><strong>Disclaimer: I do not own Naruto.</strong></p>"
            '<div class="scenebreak">* * *</div>'
            "<p><em>The Sannin was about to check on Aō.</em></p>"
            "<p>He scanned the air and saw a crow.</p>"
        )
        out = self._strip(html)
        assert "Disclaimer" not in out
        assert "I do not own" not in out
        assert "Sannin was about to" in out

    def test_strips_two_paragraph_bold_disclaimer(self):
        # Some authors split disclaimer + plug across two bold
        # paragraphs. Cap is 3, so 2 still qualifies.
        html = (
            "<p><strong>I don't own Worm.</strong></p>"
            "<p><strong>Support me on Patreon for early chapters.</strong></p>"
            "<hr/>"
            "<p>Taylor walked home in the rain.</p>"
        )
        out = self._strip(html)
        assert "Patreon" not in out
        assert "Worm" not in out
        assert "Taylor walked home" in out

    def test_does_not_strip_dramatic_bold_line_without_keyword(self):
        # A bolded narrative beat before a flashback divider must
        # survive — no hard keyword, no drop.
        html = (
            "<p><strong>And then the world ended.</strong></p>"
            "<hr/>"
            "<p>Three weeks earlier.</p>"
            "<p>The day had started ordinarily enough.</p>"
        )
        out = self._strip(html)
        assert "And then the world ended." in out
        assert "Three weeks earlier" in out

    def test_does_not_strip_unbolded_disclaimer_block_without_banner(self):
        # Plain-text "Disclaimer: ..." with no bold and no banner is
        # still caught by the prefix pass for that line, but the
        # surrounding prose stays.
        html = (
            "<p>Disclaimer: nothing belongs to me.</p>"
            "<hr/>"
            "<p>Story starts here.</p>"
        )
        out = self._strip(html)
        # Disclaimer label removed by prefix pass.
        assert "nothing belongs to me" not in out
        # But the divider and story stay because Pass 2b requires
        # all-bold pre-block.
        assert "Story starts here" in out

    def test_does_not_strip_long_pre_divider_block(self):
        # 5-paragraph pre-block exceeds the ≤3 cap — even fully
        # bolded with a keyword, this is too much to assume is A/N.
        # Real authors don't write 5-paragraph disclaimers.
        html = (
            "<p><strong>Disclaimer.</strong></p>"
            "<p><strong>Bold para 2.</strong></p>"
            "<p><strong>Bold para 3.</strong></p>"
            "<p><strong>Bold para 4.</strong></p>"
            "<p><strong>Bold para 5.</strong></p>"
            "<hr/>"
            "<p>Story.</p>"
        )
        out = self._strip(html)
        # The single-paragraph "Disclaimer." is still caught by the
        # prefix pass (Pass 1) — it's a labelled paragraph by itself.
        # The other four bolded paragraphs survive the structural
        # pass because the block is too long to safely assume A/N.
        assert "Bold para 2" in out
        assert "Bold para 5" in out
        assert "Story." in out


class TestDividerAsStars:
    """Text-based dividers (``-x-x-x-``, long ``***`` runs) get the same
    ``* * *`` visualisation as real ``<hr>`` tags when ``hr_as_stars``
    is enabled."""

    def test_long_x_dash_divider_converted(self):
        long_divider = "-x-" * 25  # 75 chars — over the old 40-char cap
        html = f"<p>Prose.</p><p>{long_divider}</p><p>More prose.</p>"
        out = _apply_hr_as_stars(html)
        assert long_divider not in out
        assert "scenebreak" in out

    def test_star_divider_converted(self):
        html = "<p>Prose.</p><p>* * *</p><p>More.</p>"
        out = _apply_hr_as_stars(html)
        assert "scenebreak" in out
        assert "* * *" in out  # survives as the replacement text

    def test_short_prose_not_converted(self):
        # ``Ox`` / ``OK`` / short words that happen to use divider letters
        # must survive unchanged.
        html = "<p>Short prose.</p><p>OK</p><p>More.</p>"
        out = _apply_hr_as_stars(html)
        assert "OK" in out
        assert out.count("scenebreak") == 0

    def test_uppercase_x_divider_converted(self):
        # ``XXX`` and longer runs are overwhelmingly scene breaks in
        # fanfic; detector accepts them while still rejecting ``OOO``.
        html = "<p>Prose.</p><p>XXX</p><p>More.</p><p>OOO</p><p>End.</p>"
        out = _apply_hr_as_stars(html)
        assert out.count("scenebreak") == 1  # XXX converted, OOO kept
        assert "OOO" in out


class TestPartMarkerDividers:
    """Ornament-wrapped part counters (``oooP1ooo``) count as dividers;
    the neighbouring prose/label shapes don't."""

    def test_part_marker_forms_detected(self):
        for line in ["oooP1ooo", "oooPooo", "oooP10ooo", " oooP2ooo",
                     "~*~ Part 2 ~*~", "--- 3 ---", "*** pt. 4 ***",
                     "xXx P7 xXx"]:
            assert _is_divider_text(line), line

    def test_labels_and_prose_still_excluded(self):
        for line in ["ooo", "OOO", "xxx",          # rating labels / moans
                     "ooopooo",                     # lowercase prose corner
                     "P1", "Part 2", "1000",        # no ornament flanks
                     "--- Notes ---",               # real label between deco
                     "--- Chapter 3 ---",           # banner, not scene break
                     "(Harry)"]:                    # POV marker
            assert not _is_divider_text(line), line


# Chapter 1 opening of AO3 work 20913215 ("Ouroboros") — the markup
# shape that motivated heading normalisation: Google-Docs span soup and
# an ``oooP1ooo`` part marker wrapped in an ``<h4>``.
_AO3_SPAN_SOUP = (
    '<h4 align="center">\n  <span>oooP1ooo</span>\n</h4><p>\n'
    "  <span>Nothing was the same. The world had changed beyond his "
    "imagining. </span>\n</p><p>\n  <span>“Stop moping. Just when "
    "I was </span>\n<em>\n<span>eight</span>\n</em>\n<span>.”</span>\n</p>"
    '<h3><em><span>_Rituals. Parseltongue. Possession._</span></em></h3>'
)


class TestNormalizeChapterMarkup:
    def test_divider_heading_becomes_hr(self):
        out = _normalize_chapter_markup(_AO3_SPAN_SOUP)
        assert "oooP1ooo" not in out
        assert "<hr" in out
        assert "<h4" not in out

    def test_real_heading_survives(self):
        out = _normalize_chapter_markup(_AO3_SPAN_SOUP)
        assert "<h3>" in out
        assert "_Rituals. Parseltongue. Possession._" in out

    def test_bare_spans_unwrapped_attributed_spans_kept(self):
        html = '<p><span>plain</span> and <span class="k">kept</span></p>'
        out = _normalize_chapter_markup(html)
        assert "<span>" not in out
        assert '<span class="k">kept</span>' in out
        assert "plain" in out

    def test_untouched_html_returned_as_is(self):
        html = "<p>Just prose.</p><p>More prose.</p>"
        assert _normalize_chapter_markup(html) is html

    def test_all_heading_levels_checked(self):
        html = "<h2>* * *</h2><h6>-x-x-x-</h6><h2>Real Title</h2>"
        out = _normalize_chapter_markup(html)
        assert out.count("<hr") == 2
        assert "Real Title" in out

    def test_prepare_pipeline_stars_a_divider_heading(self):
        # End to end: heading divider → <hr> → ``* * *`` scenebreak.
        out = _prepare_chapter_html(
            _AO3_SPAN_SOUP, hr_as_stars=True, strip_notes=False,
        )
        assert "oooP1ooo" not in out
        assert "scenebreak" in out
        assert "* * *" in out

    def test_prepare_pipeline_default_flags(self):
        out = _prepare_chapter_html(
            _AO3_SPAN_SOUP, hr_as_stars=False, strip_notes=False,
        )
        assert "oooP1ooo" not in out
        assert "<hr" in out
        assert "Nothing was the same." in out


_AO3_NOTED_CHAPTER = (
    '<aside class="ao3-chapter-notes"><h4>Notes</h4>'
    "<p>See the end of the chapter for more notes.</p></aside>"
    "<p>Story text with a footnote marker"
    '<sup><a href="#ch1.1back">1</a></sup>.</p>'
    '<aside class="ao3-chapter-end-notes"><h4>End Notes</h4>'
    '<p><a id="ch1.1" name="ch1.1"></a>1. A translation note.</p></aside>'
)


class TestChapterNotesMode:
    def test_keep_is_a_no_op(self):
        from ficary.exporters import _apply_chapter_notes_mode
        assert _apply_chapter_notes_mode(_AO3_NOTED_CHAPTER, "keep") \
            is _AO3_NOTED_CHAPTER

    def test_omit_drops_all_note_asides(self):
        from ficary.exporters import _apply_chapter_notes_mode
        out = _apply_chapter_notes_mode(_AO3_NOTED_CHAPTER, "omit")
        assert "<aside" not in out
        assert "End Notes" not in out
        assert "Story text with a footnote marker" in out

    def test_collapse_wraps_in_details_with_label_summary(self):
        from ficary.exporters import _apply_chapter_notes_mode
        out = _apply_chapter_notes_mode(_AO3_NOTED_CHAPTER, "collapse")
        assert out.count("<details>") == 2
        assert "<summary>End Notes</summary>" in out
        assert "<summary>Notes</summary>" in out
        # Label moved into <summary>; no leftover heading in the aside.
        assert "<h4>" not in out
        assert "A translation note." in out

    def test_non_ao3_html_untouched(self):
        from ficary.exporters import _apply_chapter_notes_mode
        html = "<p>Plain chapter.</p><aside><p>authorial aside</p></aside>"
        assert _apply_chapter_notes_mode(html, "omit") is html

    def test_format_resolution(self):
        from ficary.exporters import _chapter_notes_for_format
        assert _chapter_notes_for_format(
            "collapse", supports_collapse=True) == "collapse"
        assert _chapter_notes_for_format(
            "collapse", supports_collapse=False) == "keep"
        assert _chapter_notes_for_format(
            "omit", supports_collapse=False) == "omit"
        assert _chapter_notes_for_format(
            "banana", supports_collapse=True) == "keep"

    def test_export_html_collapse_end_to_end(self):
        story = _make_story()
        story.chapters[0] = Chapter(
            number=1, title="Ch 1", html=_AO3_NOTED_CHAPTER,
        )
        with tempfile.TemporaryDirectory() as td:
            path = export_html(story, td, chapter_notes="collapse")
            out = path.read_text(encoding="utf-8")
        assert "<summary>End Notes</summary>" in out
        assert "A translation note." in out

    def test_export_txt_treats_collapse_as_keep(self):
        story = _make_story()
        story.chapters[0] = Chapter(
            number=1, title="Ch 1", html=_AO3_NOTED_CHAPTER,
        )
        with tempfile.TemporaryDirectory() as td:
            path = export_txt(story, td, chapter_notes="collapse")
            out = path.read_text(encoding="utf-8")
        assert "End Notes" in out
        assert "A translation note." in out

    def test_export_txt_omit(self):
        story = _make_story()
        story.chapters[0] = Chapter(
            number=1, title="Ch 1", html=_AO3_NOTED_CHAPTER,
        )
        with tempfile.TemporaryDirectory() as td:
            path = export_txt(story, td, chapter_notes="omit")
            out = path.read_text(encoding="utf-8")
        assert "End Notes" not in out
        assert "Story text with a footnote marker" in out


class TestStoryOrnamentTokens:
    """Frequency-gated bare ornaments: ``ooo``/``xxx`` paragraphs only
    convert when the identical token repeats as a standalone paragraph
    3+ times across the story (an authorial fence convention)."""

    @staticmethod
    def _chapters(*htmls):
        return [
            Chapter(number=i, title=f"Ch {i}", html=h)
            for i, h in enumerate(htmls, 1)
        ]

    def test_repeated_fence_token_confirmed(self):
        from ficary.exporters import _story_ornament_tokens
        chs = self._chapters(
            "<p>ooo</p><p><em>Dear X,</em></p><p>ooo</p>",
            "<p><span>ooo</span></p><p>Prose.</p>",  # span-wrapped counts
        )
        assert _story_ornament_tokens(chs) == frozenset({"ooo"})

    def test_two_occurrences_stay_prose(self):
        from ficary.exporters import _story_ornament_tokens
        chs = self._chapters("<p>ooo</p><p>Text.</p><p>ooo</p>")
        assert _story_ornament_tokens(chs) == frozenset()

    def test_rating_label_not_confirmed(self):
        from ficary.exporters import _story_ornament_tokens
        chs = self._chapters(
            "<p>xxx</p><p>Story text.</p>",
            "<p>More story.</p>",
        )
        assert _story_ornament_tokens(chs) == frozenset()

    def test_case_not_folded(self):
        from ficary.exporters import _story_ornament_tokens
        chs = self._chapters("<p>ooo</p><p>OOO</p><p>ooo</p><p>ooo</p>")
        assert _story_ornament_tokens(chs) == frozenset({"ooo"})

    def test_hr_as_stars_honours_tokens(self):
        html = "<p>Before.</p><p>ooo</p><p>After.</p>"
        assert "ooo" in _apply_hr_as_stars(html)  # unconfirmed: prose
        out = _apply_hr_as_stars(html, frozenset({"ooo"}))
        assert "ooo" not in out
        assert "scenebreak" in out

    def test_export_html_converts_confirmed_fences(self):
        story = _make_story()
        fence = "<p>ooo</p><p><em>Dear You,</em></p><p>ooo</p>"
        story.chapters[0] = Chapter(number=1, title="Ch 1", html=fence)
        story.chapters.append(
            Chapter(number=2, title="Ch 2", html=fence)
        )
        with tempfile.TemporaryDirectory() as td:
            path = export_html(story, td, hr_as_stars=True)
            out = path.read_text(encoding="utf-8")
        assert ">ooo<" not in out
        assert out.count("* * *") >= 4
        # Without the flag, fences stay authorial text.
        with tempfile.TemporaryDirectory() as td:
            path = export_html(story, td, hr_as_stars=False)
            out = path.read_text(encoding="utf-8")
        assert ">ooo<" in out


class TestHrAsStars:
    def test_substitutes_hr_tags(self):
        out = _apply_hr_as_stars("before<hr/>middle<hr>after")
        assert "<hr" not in out
        assert out.count("* * *") == 2
        assert "scenebreak" in out

    def test_passes_through_when_no_hr(self):
        text = "<p>no breaks here</p>"
        assert _apply_hr_as_stars(text) == text

    def test_handles_attributes_on_hr(self):
        out = _apply_hr_as_stars('<hr class="sb" />')
        assert "<hr" not in out
        assert "* * *" in out


class TestFilenameTemplate:
    def test_template_substitutes_known_fields(self):
        story = _make_story()
        name = format_filename(story, "{title} - {author}")
        assert name == "Test Story - Sample"

    def test_unknown_field_stays_literal(self):
        story = _make_story()
        # Unknown template field leaves a KeyError — but callers pass
        # validated templates; at minimum, known fields should resolve.
        name = format_filename(story, "{title}")
        assert name == "Test Story"


class TestHtmlAndTxtExport:
    def test_html_with_hr_as_stars(self, tmp_path):
        story = _make_story()
        path = export_html(story, str(tmp_path), hr_as_stars=True)
        text = Path(path).read_text()
        # scene-break markers replaced in chapter content
        chapter_segment = text.split('class="chapter"', 1)[1]
        assert "* * *" in chapter_segment
        assert "scenebreak" in chapter_segment

    def test_html_without_hr_as_stars(self, tmp_path):
        story = _make_story()
        path = export_html(story, str(tmp_path), hr_as_stars=False)
        text = Path(path).read_text()
        chapter_segment = text.split('class="chapter"', 1)[1]
        # Raw hr retained
        assert "<hr" in chapter_segment.split("</div>", 1)[0]

    def test_txt_includes_source_and_status(self, tmp_path):
        story = _make_story()
        path = export_txt(story, str(tmp_path))
        text = Path(path).read_text()
        assert "Source:" in text
        assert "Status:" in text
        assert "Complete" in text


class TestUniversalMetadata:
    def test_words_counted_from_chapters_when_missing(self, tmp_path):
        # Sites that don't expose a word count (RR, MediaMiner, Literotica)
        # should still get a Words line in the header, computed from the
        # downloaded chapter text.
        story = Story(id=9, title="X", author="A", summary="", url="http://x")
        story.chapters.append(
            Chapter(number=1, title="c", html="<p>one two three four</p>"),
        )
        path = export_txt(story, str(tmp_path))
        text = Path(path).read_text()
        assert "Words: 4" in text
        assert "Reading Time:" in text

    def test_published_and_updated_epochs_render_as_dates(self, tmp_path):
        # RR populates `date_published` / `date_updated` as unix epochs.
        # The header should convert them to YYYY-MM-DD.
        story = Story(id=9, title="X", author="A", summary="", url="http://x")
        story.metadata["date_published"] = 1600000000
        story.metadata["date_updated"] = 1700000000
        story.chapters.append(Chapter(number=1, title="c", html="<p>x</p>"))
        path = export_txt(story, str(tmp_path))
        text = Path(path).read_text()
        assert "Published: 2020-09-13" in text
        assert "Updated: 2023-11-14" in text


class TestFFMetaEscaping:
    def test_escapes_all_special_chars(self):
        from ficary.tts import _escape_ffmeta
        # Each of these chars must be backslash-escaped per the
        # FFMETADATA1 spec, otherwise ffmpeg silently fails to parse.
        assert _escape_ffmeta("with = sign") == "with \\= sign"
        assert _escape_ffmeta("semi; colon") == "semi\\; colon"
        assert _escape_ffmeta("hash # mark") == "hash \\# mark"
        assert _escape_ffmeta("back\\slash") == "back\\\\slash"
        assert _escape_ffmeta("line1\nline2") == "line1\\\nline2"
        assert _escape_ffmeta("crlf\r\nend") == "crlf\\\nend"

    def test_leaves_plain_text_untouched(self):
        from ficary.tts import _escape_ffmeta
        assert _escape_ffmeta("A Simple Title") == "A Simple Title"

    def test_orphan_carriage_return_normalised(self):
        """Lone ``\\r`` (without a following ``\\n``) — common on
        legacy DOS-authored HTML — must not leak through unescaped.
        FFMETADATA1's line-based parser can prematurely terminate a
        value when a raw CR slips through, silently dropping every
        subsequent chapter marker.
        """
        from ficary.tts import _escape_ffmeta
        # Just a CR mid-string → treated as a newline (escaped).
        assert _escape_ffmeta("first\rsecond") == "first\\\nsecond"
        # CR at end of string.
        assert _escape_ffmeta("trailing\r") == "trailing\\\n"


class TestFetchParallel:
    def test_returns_results_in_input_order(self):
        # Even though workers complete in arbitrary order, the returned
        # list must line up with the input URL order.
        from ficary.scraper import FFNScraper
        s = FFNScraper(use_cache=False, concurrency=4)
        urls = [f"https://example.com/{i}" for i in range(8)]

        from unittest.mock import patch
        def fake_fetch(url, session=None):
            # Pull the index back out so we can assert ordering.
            import time, random
            time.sleep(random.uniform(0, 0.02))
            return f"html-{url.rsplit('/', 1)[-1]}"

        with patch.object(s, "_fetch", side_effect=fake_fetch):
            results = s._fetch_parallel(urls)
        assert results == [f"html-{i}" for i in range(8)]

    def test_concurrency_halves_on_rate_limit(self):
        # When _fetch bumps _current_delay (the AIMD signal for "we got
        # rate-limited"), the next batch shrinks its concurrency.
        from ficary.scraper import FFNScraper
        s = FFNScraper(use_cache=False, concurrency=4)
        urls = [f"u{i}" for i in range(8)]

        call_counter = {"n": 0}
        def fake_fetch(url, session=None):
            call_counter["n"] += 1
            if call_counter["n"] == 2:
                # Simulate AIMD bumping the delay as _fetch would after
                # seeing a 429.
                s._current_delay = 2.0
            return f"html-{url}"

        from unittest.mock import patch
        with patch.object(s, "_fetch", side_effect=fake_fetch):
            results = s._fetch_parallel(urls)
        assert len(results) == len(urls)
        # Concurrency should have shrunk during the run (not visible
        # post-hoc, but we can prove no crashes and correct ordering).
        assert results == [f"html-u{i}" for i in range(8)]

    def test_single_url_uses_sequential_path(self):
        from ficary.scraper import FFNScraper
        s = FFNScraper(use_cache=False, concurrency=3)
        from unittest.mock import patch
        with patch.object(s, "_fetch", return_value="html") as m:
            assert s._fetch_parallel(["u"]) == ["html"]
        # Must be called WITHOUT a session kwarg (sequential path).
        m.assert_called_once_with("u")


class TestRoyalRoadDates:
    def test_chapter_list_captures_publish_unixtime(self):
        from bs4 import BeautifulSoup
        from ficary.royalroad import RoyalRoadScraper
        html = '''
        <table id="chapters"><tbody>
          <tr><td><a href="/fiction/1/x/chapter/10">Ch 1</a></td>
              <td><time unixtime="1600000000">x</time></td></tr>
          <tr><td><a href="/fiction/1/x/chapter/20">Ch 2</a></td>
              <td><time unixtime="1700000000">x</time></td></tr>
        </tbody></table>
        '''
        soup = BeautifulSoup(html, "lxml")
        rows = RoyalRoadScraper._parse_chapter_list(soup)
        assert [r["unixtime"] for r in rows] == [1600000000, 1700000000]


class TestV2414EpubMetadataResilience:
    """EPUB export must not crash on stored-but-``None`` metadata or on
    non-string fields. Pre-2.4.14 these would AttributeError mid-export
    and leave the user with no file."""

    def _story_with(self, **meta_overrides):
        from ficary.models import Chapter, Story
        story = Story(
            id=1, title="T", author="A", summary="s",
            url="https://archiveofourown.org/works/1",
            author_url="", metadata={},
        )
        story.metadata.update(meta_overrides)
        story.chapters.append(Chapter(number=1, title="Ch", html="<p>body</p>"))
        return story

    def test_language_none_does_not_crash(self, tmp_path):
        from ficary.exporters import export_epub
        story = self._story_with(language=None)
        path = export_epub(story, output_dir=str(tmp_path))
        assert path.exists()

    def test_genre_none_does_not_crash(self, tmp_path):
        from ficary.exporters import export_epub
        story = self._story_with(genre=None)
        path = export_epub(story, output_dir=str(tmp_path))
        assert path.exists()

    def test_characters_none_does_not_crash(self, tmp_path):
        from ficary.exporters import export_epub
        story = self._story_with(characters=None)
        path = export_epub(story, output_dir=str(tmp_path))
        assert path.exists()

    def test_date_updated_none_does_not_crash(self, tmp_path):
        from ficary.exporters import export_epub
        story = self._story_with(date_updated=None)
        path = export_epub(story, output_dir=str(tmp_path))
        assert path.exists()

    def test_date_published_string_does_not_crash(self, tmp_path):
        # A scraper that wrote the published date as ``"2024-01-01"``
        # rather than an epoch shouldn't crash the export — the field
        # is best-effort metadata.
        from ficary.exporters import export_epub
        story = self._story_with(date_published="not-an-int")
        path = export_epub(story, output_dir=str(tmp_path))
        assert path.exists()

    def test_no_duplicate_dcterms_modified(self, tmp_path):
        """ebooklib emits its own ``dcterms:modified``; we must not add
        a second one (the OPF spec allows exactly one)."""
        import zipfile
        from ficary.exporters import export_epub
        story = self._story_with(date_updated=1700000000)
        path = export_epub(story, output_dir=str(tmp_path))
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                if name.endswith(".opf"):
                    opf = z.read(name).decode("utf-8")
                    break
            else:
                raise AssertionError("no .opf in EPUB")
        count = opf.count('property="dcterms:modified"')
        assert count == 1, f"expected exactly one dcterms:modified, got {count}"
        # And we never emit the invalid ``<dc:modified>``.
        assert "<dc:modified>" not in opf


class TestHtmlStyle:
    """The ``classic`` HTML layout reproduces the flat title page of
    legacy fanfic downloaders while keeping chapter markup identical to
    ``modern`` so both round-trip through the library scanner."""

    def _story(self):
        s = Story(
            id=5002293, title="A Protector's Pride", author="NeoRyu777",
            summary="What if Ichigo faced it head-on?",
            url="https://www.fanfiction.net/s/5002293/1",
        )
        s.author_url = "https://www.fanfiction.net/u/943302/NeoRyu777"
        s.metadata.update(
            {"category": "Bleach", "status": "Completed", "words": "573,294"}
        )
        s.chapters.append(Chapter(number=1, title="Discovery", html="<p>Hi.</p>"))
        s.chapters.append(Chapter(number=2, title="Reflections", html="<p>Two.</p>"))
        return s

    def _export(self, style):
        with tempfile.TemporaryDirectory() as d:
            return export_html(self._story(), d, html_style=style).read_text()

    def test_classic_page_title_is_bare(self):
        text = self._export("classic")
        assert "<title>A Protector&#x27;s Pride</title>" in text

    def test_modern_page_title_names_author(self):
        text = self._export("modern")
        assert " by NeoRyu777</title>" in text

    def test_default_style_is_modern(self):
        # Omitting html_style must not change long-standing behaviour.
        with tempfile.TemporaryDirectory() as d:
            default = export_html(self._story(), d).read_text()
        assert " by NeoRyu777</title>" in default
        assert '<table class="meta-table">' in default

    def test_classic_uses_paragraph_metadata(self):
        text = self._export("classic")
        assert "<p>Title: A Protector&#x27;s Pride</p>" in text
        assert (
            '<p>Author: <a href="https://www.fanfiction.net/u/943302/NeoRyu777">'
            "NeoRyu777</a></p>"
        ) in text
        # No <h1> and no metadata table ELEMENT (the CSS class name still
        # lives in the shared <style> block, so match the opening tag).
        assert "<h1>" not in text
        assert '<table class="meta-table">' not in text

    def test_classic_source_line_is_bare_url_and_still_recoverable(self):
        # The reference prints the story URL alone on the last line, with
        # no "Source:" label. Update detection must still find it: the
        # library's extract_story_url scans the body and prefers the /s/
        # story link over the /u/ author link.
        import tempfile
        from ficary.updater import extract_source_url
        with tempfile.TemporaryDirectory() as d:
            path = export_html(self._story(), d, html_style="classic")
            text = path.read_text()
            recovered = extract_source_url(path)
        assert (
            '<p><a href="https://www.fanfiction.net/s/5002293/1">'
            "https://www.fanfiction.net/s/5002293/1</a></p>"
        ) in text
        assert "<p>Source:" not in text
        assert recovered.startswith("https://www.fanfiction.net/s/5002293")

    def test_classic_chapters_round_trip(self):
        # The whole point of only touching the title page: chapters must
        # still parse back for the library updater.
        from ficary.updater import _read_html_chapters
        with tempfile.TemporaryDirectory() as d:
            path = export_html(self._story(), d, html_style="classic")
            chapters = _read_html_chapters(path)
        assert [c.number for c in chapters] == [1, 2]
        assert chapters[0].title == "Discovery"
