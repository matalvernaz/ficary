"""Find in the reader through the whole story (ficary/reader/find.py), and what Find remembers (ficary/find_settings.py), without any window.

Matt, 2026-12-09: "In ficary, there is no find in the reader at all. Remember when I said to model the reader after paperback". Paperback's Find, with Notepad's Direction and Wrap around, which he asked for: F3 goes the way Direction says and Shift+F3 the other way; going round an end of the story says so, and with Wrap around off it says there are no more matches that way, which is not the same as no match at all. Find All lists every paragraph with a match, from the reading place on.
"""

from __future__ import annotations

import pytest

from ficary.find_settings import (
    FindSettings,
    load_find_history,
    load_find_settings,
    remember_search,
    save_find_settings,
)
from ficary.prefs import KEY_FIND_HISTORY, Prefs
from ficary.reader.find import (
    ELLIPSIS,
    ROW_CHARACTERS,
    Found,
    FoundLine,
    Place,
    find_all_in_story,
    find_in_story,
    owning_line,
    paragraph_to_say,
    row_label,
    snippet,
)
from ficary.text_find import FindOptions, Matcher, TimeBudget

# Each chapter as the reader lays it out: its heading, a blank line, then its text.
STORY = {
    1: "Part 1\n\nThe cat sat on the mat.\nNothing else.",
    2: "Part 2\n\nNo animals here.",
    3: "Part 3\n\nA cat and a cat.\n\nThe end.",
}


def find(query, origin, *, forward=True, story=STORY, **options):
    return find_in_story(
        Matcher(query, FindOptions(**options)), TimeBudget(),
        chapter_count=len(story), text_of=story.__getitem__, origin=origin, forward=forward)


def find_all(query, origin=Place(1, 0), *, story=STORY, **options):
    return find_all_in_story(
        Matcher(query, FindOptions(**options)), TimeBudget(),
        chapter_count=len(story), text_of=story.__getitem__, origin=origin)


def at(chapter, text, occurrence=1):
    """Where the ``occurrence``th ``text`` starts in ``chapter`` of STORY, and where it ends."""
    start = -1
    for _ in range(occurrence):
        start = STORY[chapter].index(text, start + 1)
    return start, start + len(text)


# Finding the next match


def test_going_down_finds_the_next_match_in_the_same_chapter_or_a_later_one():
    first = at(1, "cat")
    assert find("cat", Place(1, 0)) == Found(1, *first)
    assert find("cat", Place(1, first[1])) == Found(3, *at(3, "cat"))


def test_going_up_finds_the_match_before_in_the_same_chapter_or_an_earlier_one():
    second = at(3, "cat", 2)
    assert find("cat", Place(3, len(STORY[3])), forward=False) == Found(3, *second)
    assert find("cat", Place(3, second[0]), forward=False) == Found(3, *at(3, "cat"))
    assert find("cat", Place(3, at(3, "cat")[0]), forward=False) == Found(1, *at(1, "cat"))


def test_with_a_match_selected_neither_way_finds_it_again():
    # F3 starts from the selection's end, Shift+F3 from its start.
    first, second = at(3, "cat"), at(3, "cat", 2)
    assert find("cat", Place(3, first[1])) == Found(3, *second)
    assert find("cat", Place(3, second[0]), forward=False) == Found(3, *first)


def test_past_the_last_match_going_down_goes_round_to_the_first_and_says_it_went_round():
    assert find("cat", Place(3, at(3, "cat", 2)[1])) == Found(1, *at(1, "cat"), wrapped=True)


def test_before_the_first_match_going_up_goes_round_to_the_last_and_says_it_went_round():
    assert find("cat", Place(1, 0), forward=False) == Found(3, *at(3, "cat", 2), wrapped=True)


def test_going_round_comes_back_to_the_chapter_it_started_in():
    # The only match is before the starting place in its own chapter.
    story = {1: "Part 1\n\nA dog.", 2: "Part 2\n\nNothing."}
    start = story[1].index("dog")
    assert find("dog", Place(1, start + 3), story=story) == Found(1, start, start + 3, wrapped=True)
    assert find("dog", Place(1, start), forward=False, story=story) == Found(1, start, start + 3, wrapped=True)


def test_the_only_match_selected_is_found_again_by_going_round():
    # As Paperback and Notepad do: there is nothing else to go to.
    story = {1: "Part 1\n\nA dog.", 2: "Part 2\n\nNothing."}
    start = story[1].index("dog")
    assert find("dog", Place(1, start + 3), story=story).wrapped
    assert find("dog", Place(1, start), forward=False, story=story).wrapped


def test_a_story_without_the_text_finds_nothing_either_way():
    assert find("horse", Place(2, 3)) is None
    assert find("horse", Place(2, 3), forward=False) is None


def test_a_match_in_a_heading_is_found():
    assert find("Part 2", Place(1, 5)) == Found(2, 0, 6)


def test_a_chapter_past_either_end_of_the_story_counts_as_the_end_it_is_past():
    assert find("cat", Place(99, 10**9), forward=False) == Found(3, *at(3, "cat", 2))
    assert find("cat", Place(0, 0)) == Found(1, *at(1, "cat"))


def test_an_empty_story_finds_nothing():
    assert find("cat", Place(1, 0), story={}) is None


def test_only_the_chapters_needed_are_read():
    read = []

    def text_of(number):
        read.append(number)
        return STORY[number]

    find_in_story(Matcher("cat", FindOptions()), TimeBudget(), chapter_count=3, text_of=text_of, origin=Place(1, 0), forward=True)
    assert read == [1]


# Find All


def test_find_all_has_a_row_for_each_paragraph_with_a_match():
    found = find_all("cat")
    rows = [(line.chapter, STORY[line.chapter][line.line_start:line.line_end]) for line in found.lines]
    assert rows == [(1, "The cat sat on the mat."), (3, "A cat and a cat.")]
    assert found.first_row == 0


def test_find_all_starts_on_the_first_row_at_or_after_the_reading_place():
    assert find_all("cat", Place(2, 0)).first_row == 1
    # Past the last match: the first row.
    assert find_all("cat", Place(3, len(STORY[3]))).first_row == 0


def test_in_the_chapter_being_read_go_goes_to_the_first_match_at_or_after_the_reading_place():
    second = at(3, "cat", 2)
    found = find_all("cat", Place(3, second[0]))
    row = found.lines[found.first_row]
    assert (row.match_start, row.match_end) == second
    # Elsewhere, and in a row before the place, the paragraph's first.
    assert (found.lines[0].match_start, found.lines[0].match_end) == at(1, "cat")


def test_find_all_lists_the_matches_f3_stops_at():
    # One scan of each chapter from its start: "a\\nb" swallows the second line's "b", so that line has no row of its own.
    story = {1: "aa\nb"}
    found = find_all("a\nb|a|b", story=story, regular_expression=True)
    assert [(line.line_start, line.line_end) for line in found.lines] == [(0, 2)]


def test_go_never_lands_on_a_match_f3_would_not_stop_at():
    # From index 1 a search would find "aa" at 1, overlapping the "aa" at 0 that the scan found.
    story = {1: "aaa"}
    found = find_all("aa", Place(1, 1), story=story)
    assert [(line.match_start, line.match_end) for line in found.lines] == [(0, 2)]


def test_find_all_finds_nothing_in_a_story_without_the_text():
    assert find_all("horse").lines == []


def test_find_all_keeps_one_row_per_paragraph_however_many_matches():
    story = {1: "Part 1\n\n" + "a" * 50_000}
    found = find_all(".", story=story, regular_expression=True)
    assert len(found.lines) == 2


# Which paragraph a match is in


def test_a_line_break_belongs_to_the_line_it_ends():
    text = "Heading\n\ncat"
    assert owning_line(text, 7, 9) == (0, 7)


def test_a_match_that_starts_on_a_blank_line_is_in_the_paragraph_it_runs_into():
    text = "Heading\n\ncat"
    assert owning_line(text, 8, 12) == (9, 12)
    assert paragraph_to_say(text, 8, 12) == "cat"


def test_a_match_of_nothing_but_blank_lines_is_in_no_paragraph():
    assert owning_line("A\n\n\n\nB", 2, 3) is None
    assert paragraph_to_say("A\n\n\n\nB", 2, 3) is None


def test_find_all_lists_a_match_by_the_paragraph_it_runs_into_and_leaves_out_blank_ones():
    story = {1: "Heading\n\ncat"}
    found = find_all(r"^\ncat", story=story, regular_expression=True)
    assert [(line.line_start, line.line_end) for line in found.lines] == [(9, 12)]
    blank = {1: "A\n\n\n\nB"}
    assert find_all(r"^\n", story=blank, regular_expression=True).lines == []


def test_the_paragraph_said_is_tidied_to_one_line():
    assert paragraph_to_say("x\n  Some   words  here \ny", 5, 10) == "Some words here"


# Find All's rows


def test_a_short_paragraph_shows_whole_after_its_heading():
    line = FoundLine(1, 8, 31, 12, 15)
    assert row_label("Part 1", STORY[1], line) == "Part 1: The cat sat on the mat."


def test_a_match_in_the_heading_is_the_heading_alone():
    assert row_label("Part 2", STORY[2], FoundLine(2, 0, 6, 0, 6)) == "Part 2"


def test_a_long_paragraph_shows_the_words_around_its_match_cut_at_spaces():
    words = " ".join(f"word{number}" for number in range(200))
    start = words.index("word100")
    shown = snippet(words, FoundLine(1, 0, len(words), start, start + 7))
    assert shown.startswith(ELLIPSIS + "word")
    assert shown.endswith(ELLIPSIS)
    assert "word100" in shown
    assert len(shown) <= ROW_CHARACTERS + 2
    # Whole words only.
    assert all(piece.startswith("word") for piece in shown.strip(ELLIPSIS).split(" "))


def test_however_long_the_match_the_row_stays_short():
    paragraph = "x" * 6000
    shown = snippet(paragraph, FoundLine(1, 0, 6000, 0, 5000))
    assert len(shown) <= ROW_CHARACTERS + 2
    assert shown.startswith("x")
    middle = snippet(paragraph, FoundLine(1, 0, 6000, 500, 5500))
    assert len(middle) <= ROW_CHARACTERS + 2
    to_the_end = snippet(paragraph, FoundLine(1, 0, 6000, 5990, 7000))
    assert len(to_the_end) <= ROW_CHARACTERS + 2


def test_a_match_that_began_on_a_blank_line_is_shown_from_its_paragraph():
    text = "Heading\n\n" + "word " * 100
    shown = snippet(text, FoundLine(1, 9, len(text), 8, 14))
    assert shown.startswith("word")


# What Find remembers


@pytest.fixture
def prefs():
    return Prefs()


def test_before_any_search_find_goes_down_and_wraps_round_with_every_option_off(prefs):
    assert load_find_settings(prefs) == FindSettings(FindOptions(), up=False, wrap=True)


def test_the_choices_made_are_kept(prefs):
    chosen = FindSettings(FindOptions(match_case=True, whole_word=True, regular_expression=True), up=True, wrap=False)
    save_find_settings(prefs, chosen)
    assert load_find_settings(Prefs()) == chosen


def test_the_history_keeps_the_last_ten_searches_newest_first_without_repeats(prefs):
    for number in range(12):
        remember_search(prefs, f"search {number}")
    remember_search(prefs, "search 5")
    history = load_find_history(Prefs())
    # Ten, as Matt chose (2026-12-09).
    assert history == ["search 5", "search 11", "search 10", "search 9", "search 8", "search 7", "search 6", "search 4", "search 3", "search 2"]


def test_a_history_that_cant_be_read_is_no_history(prefs):
    prefs.set(KEY_FIND_HISTORY, "not a list")
    assert load_find_history(prefs) == []
    prefs.set(KEY_FIND_HISTORY, '{"a": 1}')
    assert load_find_history(prefs) == []
