"""The one way Ficary matches a search (ficary/text_find.py): Paperback's three options, matches in order and never empty, and a time limit that stops a regular expression that runs away.

Matt asked for Find in the reader, modelled on Paperback's (2026-12-09), and then for the same finding everywhere in Ficary, so the matching is shared and tested here without any window.
"""

from __future__ import annotations

import threading
import time

import pytest

from ficary import text_find
from ficary.text_find import (
    BadPattern,
    FindOptions,
    Matcher,
    TimeBudget,
    TookTooLong,
    is_empty_query,
    pattern_for,
)


def spans(query, text, **options):
    return list(Matcher(query, FindOptions(**options)).iter_spans(text, TimeBudget()))


# The three options


def test_plain_text_is_found_as_typed_whatever_its_case_unless_case_must_match():
    assert spans("the cat", "The Cat sat. the cat ran.") == [(0, 7), (13, 20)]
    assert spans("the cat", "The Cat sat. the cat ran.", match_case=True) == [(13, 20)]


def test_plain_text_takes_regular_expression_characters_literally():
    assert spans("a.b", "axb a.b") == [(4, 7)]
    assert spans("(1)", "list (1) and 1") == [(5, 8)]


def test_a_whole_word_has_no_letter_digit_or_underscore_on_either_side():
    assert spans("cat", "cat cats concat cat_ cat.", whole_word=True) == [(0, 3), (21, 24)]


def test_a_whole_word_can_start_or_end_with_punctuation_unlike_a_plain_word_boundary():
    # \bMr\.\b, as Paperback writes whole words, finds nothing in "Mr. Smith": there is no word boundary after the full stop.
    assert spans("Mr.", "Ask Mr. Smith.", whole_word=True) == [(4, 7)]


def test_a_regular_expression_is_used_as_written():
    assert spans(r"\d+", "page 12 of 345", regular_expression=True) == [(5, 7), (11, 14)]


def test_a_regular_expressions_anchors_match_at_every_paragraph():
    text = "Part 1\n\nShe ran.\nHe ran too."
    assert spans(r"^\w+", text, regular_expression=True) == [(0, 4), (8, 11), (17, 19)]
    assert spans(r"ran\.?$", text, regular_expression=True) == [(12, 16)]


def test_whole_word_wraps_a_regular_expression_too():
    assert spans("ca[tr]", "cat cart car", regular_expression=True, whole_word=True) == [(0, 3), (9, 12)]


def test_pattern_for_says_what_is_matched():
    assert pattern_for("a.b", FindOptions()) == r"a\.b"
    assert pattern_for("a.b", FindOptions(regular_expression=True)) == "a.b"
    assert pattern_for("cat", FindOptions(whole_word=True)) == r"(?<!\w)(?:cat)(?!\w)"


# What counts as a match


def test_a_match_of_no_characters_is_never_a_find():
    assert spans("a*", "baab", regular_expression=True) == [(1, 3)]
    assert spans("x?", "abc", regular_expression=True) == []


def test_nothing_or_only_spaces_is_nothing_to_find():
    assert is_empty_query("")
    assert is_empty_query("   ")
    assert is_empty_query(None)
    assert not is_empty_query(" a ")


# Where a search starts and stops


def test_a_search_from_the_middle_of_a_word_doesnt_find_its_end_as_a_whole_word():
    matcher = Matcher("cat", FindOptions(whole_word=True))
    assert matcher.first_in("concat cat", TimeBudget(), 3) == (7, 10)


def test_first_in_finds_the_first_match_at_or_after_where_it_starts():
    matcher = Matcher("ab", FindOptions())
    assert matcher.first_in("ab ab ab", TimeBudget(), 1) == (3, 5)
    assert matcher.first_in("ab ab ab", TimeBudget(), 3) == (3, 5)
    assert matcher.first_in("ab ab ab", TimeBudget(), 8) is None


def test_last_in_finds_the_last_match_that_ends_by_where_it_stops():
    matcher = Matcher("ab", FindOptions())
    assert matcher.last_in("ab ab ab", TimeBudget(), 5) == (3, 5)
    assert matcher.last_in("ab ab ab", TimeBudget(), 4) == (0, 2)
    assert matcher.last_in("ab ab ab", TimeBudget(), 1) is None
    assert matcher.last_in("ab ab ab", TimeBudget()) == (6, 8)


def test_going_back_from_the_middle_of_a_word_doesnt_find_its_start_as_a_whole_word():
    # Cut off after its "t", "cats" would end in the whole word "cat".
    matcher = Matcher("cat", FindOptions(whole_word=True))
    assert matcher.last_in("a cat, cats", TimeBudget(), 10) == (2, 5)


def test_a_count_is_every_match():
    assert Matcher("a", FindOptions()).count_in("banana", TimeBudget()) == 3


# Patterns Find can't use


def test_a_broken_regular_expression_says_it_is_broken():
    with pytest.raises(BadPattern, match="isn't a regular expression"):
        Matcher("a(b", FindOptions(regular_expression=True))


def test_broken_regular_expression_characters_are_fine_as_plain_text():
    assert spans("a(b", "xa(b") == [(1, 4)]


@pytest.mark.parametrize("pattern", ["(?r)cat", "cat(?r)", "(?r:cat)", "(?i)(?r)cat", "(?V1r)cat"])
def test_a_regular_expression_that_searches_backwards_is_refused(pattern):
    # The regex library hands (?r)'s matches back from the end of the text, which would have F3 skip to the last match in a chapter.
    with pytest.raises(BadPattern, match="searches backwards"):
        Matcher(pattern, FindOptions(regular_expression=True))
    with pytest.raises(BadPattern, match="searches backwards"):
        Matcher(pattern, FindOptions(regular_expression=True, whole_word=True))


# The time limit


# The regex library sees through the textbook "(a+)+b"; this one it doesn't. Each two more a's take it about two and a half times as long: 22 take a few hundredths of a second on the homelab, 40 would take hours.
RUNAWAY = r"(a|aa)+$"


def test_a_regular_expression_that_runs_away_is_stopped_and_says_why():
    matcher = Matcher(RUNAWAY, FindOptions(regular_expression=True))
    with pytest.raises(TookTooLong, match="stopped after 0.2 seconds"):
        matcher.first_in("a" * 40 + "!", TimeBudget(0.2))


def test_one_search_shares_its_time_across_every_text_it_looks_through():
    matcher = Matcher(RUNAWAY, FindOptions(regular_expression=True))
    budget = TimeBudget(0.3)
    # Each well inside the time on its own; two hundred of them aren't.
    texts = ["a" * 22 + "!"] * 200
    with pytest.raises(TookTooLong):
        for text in texts:
            matcher.first_in(text, budget)
    assert budget.seconds_left <= 0


def test_a_search_that_stops_early_spends_only_the_time_it_took():
    budget = TimeBudget(5.0)
    Matcher("a", FindOptions()).first_in("a" * 1_000_000, budget)
    assert budget.seconds_left > 4.5


def test_matching_lets_the_other_threads_go_on_meanwhile():
    # The reader's "Searching" is said from a timer thread while the search runs; the regex library holds Python's lock for the whole of a match unless it is told it may let go.
    matcher = Matcher(RUNAWAY, FindOptions(regular_expression=True))
    ran_at = []
    timer = threading.Timer(0.05, lambda: ran_at.append(time.monotonic()))
    timer.start()
    try:
        with pytest.raises(TookTooLong):
            matcher.first_in("a" * 40 + "!", TimeBudget(1.0))
        given_up_at = time.monotonic()
    finally:
        timer.join()
    assert given_up_at - ran_at[0] > 0.5


class Clock:
    """time.monotonic, stood in for, so a test says how long the caller takes."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now


def test_the_time_the_caller_takes_with_the_last_match_counts_and_stops_the_search(monkeypatch):
    # The regex library would find no more matches in what is left of the text without looking at its clock, and the search would end as if in time.
    clock = Clock()
    monkeypatch.setattr(text_find, "time", clock)
    budget = TimeBudget(5.0)
    matches = Matcher("cat", FindOptions()).iter_spans("a cat", budget)
    assert next(matches) == (2, 5)
    clock.now += 6
    with pytest.raises(TookTooLong, match="stopped after 5 seconds"):
        next(matches)
    assert budget.seconds_left == -1


def test_the_time_the_caller_takes_between_matches_counts_while_there_is_some_left(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(text_find, "time", clock)
    budget = TimeBudget(5.0)
    matches = Matcher("cat", FindOptions()).iter_spans("a cat, a cat", budget)
    assert next(matches) == (2, 5)
    clock.now += 4
    assert next(matches) == (9, 12)
    assert next(matches, None) is None
    assert budget.seconds_left == 1
