"""The reader's story as one continuous text: which chapters are loaded, where each starts, and when to load more (ficary/reader/document.py).

Matt, 2026-12-04: every chapter opened as a page of its own, so a say-all stopped at the end of each one. The reader now holds the story as one text, the way Paperback does, and a long story a stretch of whole chapters at a time. None of this needs a display.
"""

from __future__ import annotations

import pytest

from ficary.reader import document
from ficary.reader.document import (
    CHAPTER_SEPARATOR,
    EXTEND_CHARACTERS,
    MARGIN_CHARACTERS,
    WHOLE_STORY_CHARACTERS,
    WINDOW_CHARACTERS,
    LoadedChapters,
    character_length,
    clean_for_text_box,
    index_for_units,
    make_block,
    measure_for_platform,
    plan_more_after,
    plan_window,
    utf16_length,
)

EMOJI = "\U0001F600"


def blocks(*bodies, first=1):
    return [make_block(first + index, f"Chapter {first + index}", body) for index, body in enumerate(bodies)]


# ── Counting the way the text box counts ─────────────────────────


def test_windows_and_mac_count_an_emoji_as_two_and_linux_as_one():
    assert utf16_length(f"a{EMOJI}b") == 4
    assert character_length(f"a{EMOJI}b") == 3
    assert measure_for_platform("__WXMSW__") is utf16_length
    assert measure_for_platform("__WXOSX__") is utf16_length
    assert measure_for_platform("__WXGTK__") is character_length


def test_what_the_rich_text_box_would_drop_becomes_a_space_and_line_breaks_become_one():
    cleaned = clean_for_text_box("a\r\nb\rc�d\x00e￹f")
    assert cleaned == "a\nb\nc d e f"


def test_a_unit_count_turns_back_into_a_character_index():
    text = f"a{EMOJI}b"
    assert index_for_units(text, 0, utf16_length) == 0
    assert index_for_units(text, 1, utf16_length) == 1
    # Between the emoji's two halves: the character after it, as the box does.
    assert index_for_units(text, 2, utf16_length) == 2
    assert index_for_units(text, 3, utf16_length) == 2
    assert index_for_units(text, 4, utf16_length) == 3
    assert index_for_units(text, 99, utf16_length) == 3
    assert index_for_units(text, 2, character_length) == 2


# ── Where each chapter is ────────────────────────────────────────


def test_chapters_follow_one_another_with_a_blank_line_between():
    loaded = LoadedChapters(character_length)
    text = loaded.replace(blocks("One.", "Two.", "Three."))
    assert text == "Chapter 1\n\nOne.\n\nChapter 2\n\nTwo.\n\nChapter 3\n\nThree."
    assert loaded.end == len(text)
    for block in loaded.blocks:
        assert text[block.start:block.start + len(block.heading)] == block.heading
        assert text[block.start + block.body_start:block.end] == block.body


def test_a_saved_place_means_what_it_meant_when_each_chapter_was_a_page_of_its_own():
    """A place is a chapter and an offset into "heading, blank line, text", counted as the box counts; the old reader stored exactly that."""
    loaded = LoadedChapters(character_length)
    text = loaded.replace(blocks("One.", "Two, the second.", "Three."))
    old_page_of_chapter_two = "Chapter 2\n\nTwo, the second."
    offset = old_page_of_chapter_two.index("second")
    position = loaded.position_of(2, offset)
    assert text[position:position + 6] == "second"
    assert loaded.locate(position) == (2, offset)


def test_the_blank_line_between_two_chapters_belongs_to_the_one_before():
    loaded = LoadedChapters(character_length)
    loaded.replace(blocks("One.", "Two."))
    second = loaded.blocks[1]
    assert loaded.block_at(second.start - 1).number == 1
    assert loaded.block_at(second.start).number == 2
    assert loaded.locate(second.start - 1) == (1, loaded.blocks[0].length)


def test_a_place_past_a_chapters_end_is_kept_inside_it():
    loaded = LoadedChapters(character_length)
    loaded.replace(blocks("One.", "Two."))
    assert loaded.position_of(1, 10_000) == loaded.blocks[0].end
    assert loaded.position_of(1, -5) == 0
    assert loaded.position_of(3, 0) is None


def test_on_windows_an_emoji_moves_everything_after_it_by_two():
    loaded = LoadedChapters(utf16_length)
    loaded.replace(blocks(f"Smile {EMOJI} now.", "Two."))
    first, second = loaded.blocks
    assert first.length == utf16_length(f"Chapter 1\n\nSmile {EMOJI} now.")
    assert second.start == first.length + len(CHAPTER_SEPARATOR)
    # The app voice counts characters in a chapter's text; the box, units.
    now = first.body.index("now")
    assert loaded.body_position(1, now) == first.body_start + now + 1
    assert loaded.body_index(1, first.body_start + now + 1) == now


def test_a_heading_with_a_line_break_in_it_stays_one_line():
    block = make_block(4, "The\r\nEnd", "Text.")
    assert block.heading == "The End"


# ── Adding to the end ────────────────────────────────────────────


def test_chapters_added_to_the_end_move_nothing_already_there():
    loaded = LoadedChapters(character_length)
    text = loaded.replace(blocks("One.", "Two."))
    before = [(block.number, block.start) for block in loaded.blocks]
    text += loaded.append(blocks("Three.", "Four.", first=3))
    assert [(block.number, block.start) for block in loaded.blocks[:2]] == before
    assert text == "Chapter 1\n\nOne.\n\nChapter 2\n\nTwo.\n\nChapter 3\n\nThree.\n\nChapter 4\n\nFour."
    assert loaded.end == len(text)
    assert loaded.first == 1 and loaded.last == 4


def test_chapters_must_follow_on_without_a_gap():
    loaded = LoadedChapters(character_length)
    loaded.replace(blocks("One.", "Two."))
    with pytest.raises(ValueError):
        loaded.append(blocks("Four.", first=4))
    with pytest.raises(ValueError):
        loaded.replace([make_block(1, "Chapter 1", ""), make_block(3, "Chapter 3", "")])


# ── Moving from chapter to chapter ───────────────────────────────


def test_back_from_the_middle_of_a_chapter_goes_to_its_own_start_first():
    loaded = LoadedChapters(character_length)
    loaded.replace(blocks("One.", "Two.", "Three."), )
    second = loaded.blocks[1]
    assert loaded.chapter_start_before(second.start + 3) == 2
    assert loaded.chapter_start_before(second.start) == 1
    assert loaded.chapter_start_after(second.start) == 3
    assert loaded.chapter_start_after(second.start + 3) == 3


def test_there_is_nothing_before_the_first_chapter_or_after_the_last():
    loaded = LoadedChapters(character_length)
    loaded.replace(blocks("One.", "Two."))
    assert loaded.chapter_start_before(0) is None
    assert loaded.chapter_start_after(loaded.blocks[1].start + 1) is None


# ── When to load more ────────────────────────────────────────────


def test_more_is_added_when_the_caret_nears_the_end_and_the_story_goes_on():
    loaded = LoadedChapters(character_length)
    loaded.replace(blocks("x" * 400_000, first=10))
    assert not loaded.needs_more_after(0, chapter_count=40)
    assert loaded.needs_more_after(loaded.end - MARGIN_CHARACTERS + 1, chapter_count=40)
    # The story ends here: nothing to add.
    assert not loaded.needs_more_after(loaded.end, chapter_count=10)


def test_the_chapters_before_are_loaded_only_when_the_story_goes_back_further():
    loaded = LoadedChapters(character_length)
    loaded.replace(blocks("x" * 400_000, first=10))
    assert loaded.needs_reload_behind(MARGIN_CHARACTERS - 1)
    assert not loaded.needs_reload_behind(MARGIN_CHARACTERS + 1)
    loaded.replace(blocks("x" * 400_000, first=1))
    assert not loaded.needs_reload_behind(0)


def test_what_reading_on_has_grown_is_noticed():
    loaded = LoadedChapters(character_length)
    loaded.replace(blocks("x" * 600_000))
    assert not loaded.has_grown()
    loaded.append(blocks("x" * 600_000, first=2))
    assert loaded.has_grown()


# ── How much to load ─────────────────────────────────────────────


def lengths_of(sizes):
    asked = []

    def length_of(number):
        asked.append(number)
        return sizes[number - 1]

    return length_of, asked


def test_a_short_story_is_loaded_whole():
    length_of, _ = lengths_of([100_000] * 7)
    assert plan_window(4, 7, length_of) == (1, 7)


def test_a_long_story_is_loaded_around_the_chapter_with_about_half_a_window_each_side():
    sizes = [50_000] * 200
    length_of, asked = lengths_of(sizes)
    first, last = plan_window(100, 200, length_of)
    before = sum(sizes[first - 1:99])
    after = sum(sizes[100:last])
    assert WINDOW_CHARACTERS // 2 <= before < WINDOW_CHARACTERS // 2 + 50_000
    assert WINDOW_CHARACTERS // 2 <= after < WINDOW_CHARACTERS // 2 + 50_000
    # Only the chapters near it were asked about, not the whole story.
    assert len(set(asked)) < 40


def test_near_the_start_the_window_slides_forward():
    sizes = [50_000] * 200
    length_of, _ = lengths_of(sizes)
    first, last = plan_window(2, 200, length_of)
    assert first == 1
    assert sum(sizes[first - 1:last]) >= WINDOW_CHARACTERS


def test_near_the_end_the_window_slides_back():
    sizes = [50_000] * 200
    length_of, _ = lengths_of(sizes)
    first, last = plan_window(199, 200, length_of)
    assert last == 200
    assert sum(sizes[first - 1:last]) >= WINDOW_CHARACTERS


def test_one_huge_chapter_still_gets_a_neighbour_each_side():
    sizes = [10_000, 10_000, WHOLE_STORY_CHARACTERS * 2, 10_000, 10_000]
    length_of, _ = lengths_of(sizes)
    first, last = plan_window(3, 5, length_of)
    assert first < 3 < last


def test_more_is_added_a_stretch_at_a_time_and_stops_at_the_end():
    sizes = [60_000] * 20
    length_of, _ = lengths_of(sizes)
    first, last = plan_more_after(5, 20, length_of)
    assert first == 6
    assert EXTEND_CHARACTERS <= sum(sizes[first - 1:last]) < EXTEND_CHARACTERS + 60_000
    assert plan_more_after(18, 20, length_of) == (19, 20)
    first, last = plan_more_after(20, 20, length_of)
    assert last < first


def test_the_numbers_are_paperbacks():
    """Paperback's own figures (its text_window.rs), which keep a load to a couple of seconds on Windows."""
    assert WINDOW_CHARACTERS == 500_000
    assert WHOLE_STORY_CHARACTERS == 750_000
    assert MARGIN_CHARACTERS == 125_000
    assert EXTEND_CHARACTERS == 250_000
    assert document.GROWN_CHARACTERS == 1_000_000
