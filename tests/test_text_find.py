"""The one way Ficary matches a search (ficary/text_find.py): Paperback's three options, matches in order and never empty, a time limit that stops a regular expression that runs away, and long searches cut into pieces the regex library sets up at once.

Matt asked for Find in the reader, modelled on Paperback's (2026-12-09), and then for the same finding everywhere in Ficary, so the matching is shared and tested here without any window.
"""

from __future__ import annotations

import json
import os
import random
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import regex

from ficary import text_find
from ficary.text_find import (
    LONGEST_REGULAR_EXPRESSION,
    LONGEST_SEARCH,
    PIECE_LENGTH,
    BadPattern,
    FindOptions,
    Matcher,
    SearchTooLong,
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
    with pytest.raises(TookTooLong, match=re.escape("stopped after 0.2 seconds without finishing. A regular expression that matches almost everything")):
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


@pytest.mark.parametrize("regular_expression, advice", [
    (False, "Try a shorter or more specific search."),
    (True, "A regular expression that matches almost everything, or that tries many ways to match the same text, does this; try a narrower one."),
])
def test_what_a_search_that_runs_out_of_time_says_to_try_depends_on_whether_it_is_a_regular_expression(monkeypatch, regular_expression, advice):
    options = FindOptions(regular_expression=regular_expression)
    # Out of time before it starts.
    with pytest.raises(TookTooLong, match=re.escape(f"The search stopped after 0 seconds without finishing. {advice}")):
        Matcher("cat", options).first_in("a cat", TimeBudget(0))
    # Out of time between one match and the next.
    clock = Clock()
    monkeypatch.setattr(text_find, "time", clock)
    matches = Matcher("cat", options).iter_spans("a cat", TimeBudget(5.0))
    assert next(matches) == (2, 5)
    clock.now += 6
    with pytest.raises(TookTooLong, match=re.escape(advice)):
        next(matches)


# Long searches


REPOSITORY = Path(__file__).resolve().parent.parent

WATCHDOG_SECONDS = 30
"""How long the Python running LONG_SEARCHES may take before it is stopped. The regex library holds Python's lock while it sets plain text up, so nothing in the Python doing it could stop it, or even say what was happening."""

LONG_SEARCHES = """
import json
import time

from ficary.text_find import FindOptions, Matcher, TimeBudget

query = "a" * 4000
text = " " + query + " " + query + " "
results = []
for match_case in (False, True):
    for whole_word in (False, True):
        matcher = Matcher(query, FindOptions(match_case=match_case, whole_word=whole_word))
        started = time.monotonic()
        found = list(matcher.iter_spans(text, TimeBudget()))
        results.append([time.monotonic() - started, found])
print(json.dumps(results))
"""


def test_a_long_search_of_one_letter_over_and_over_is_ready_at_once():
    # Whole, as one piece, the regex library took 34 seconds to set each of these up on the homelab, holding every other thread up; in pieces, a hundredth of a second.
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join(part for part in (str(REPOSITORY), environment.get("PYTHONPATH")) if part)
    try:
        finished = subprocess.run(
            [sys.executable, "-c", LONG_SEARCHES],
            capture_output=True, text=True, timeout=WATCHDOG_SECONDS, env=environment, cwd=REPOSITORY,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"Four searches for 4,000 of one letter took more than {WATCHDOG_SECONDS} seconds: the regex library is setting plain text up whole again (text_find.PIECE_LENGTH).")
    assert finished.returncode == 0, finished.stderr
    results = json.loads(finished.stdout)
    assert [found for _took, found in results] == [[[1, 4001], [4002, 8002]]] * 4
    assert max(took for took, _found in results) < 2


# The characters most likely to tell plain text in pieces from plain text whole: letters whose other case is two characters, or another one again (ß and ẞ, ſ, the Kelvin sign, the three sigmas, the dotted and dotless i's), a ligature, an accent written as a character of its own, the line break ^ and $ look at, word and non-word characters for whole words, and every character a regular expression gives a meaning to.
AWKWARD = "aAbB ßẞsSſkK\u212a\u03a3\u03c3\u03c2\u0130i\u0131I\u00e9E\u0301\ufb00f_-\n.*()[]\\$^|?+{}"


def whole_literal_spans(query, text, options):
    """What ``query`` finds as one piece of plain text: the pattern from before searches were cut into pieces."""
    core = regex.escape(query)
    if options.whole_word:
        core = rf"(?<!\w)(?:{core})(?!\w)"
    flags = regex.MULTILINE | regex.VERSION0
    if not options.match_case:
        flags |= regex.IGNORECASE
    return [match.span() for match in regex.finditer(core, text, flags)]


@pytest.mark.parametrize("piece_length", [1, 2, 3])
def test_plain_text_in_pieces_finds_just_what_it_finds_whole(monkeypatch, piece_length):
    monkeypatch.setattr(text_find, "PIECE_LENGTH", piece_length)
    generator = random.Random(20261210 + piece_length)
    differences = []
    for _trial in range(400):
        text = "".join(generator.choice(AWKWARD) for _ in range(generator.randint(0, 40)))
        if text and generator.random() < 0.5:
            start = generator.randrange(len(text))
            query = text[start:start + generator.randint(1, 8)]
        else:
            query = "".join(generator.choice(AWKWARD) for _ in range(generator.randint(1, 8)))
        for match_case in (False, True):
            for whole_word in (False, True):
                options = FindOptions(match_case=match_case, whole_word=whole_word)
                found = list(Matcher(query, options).iter_spans(text, TimeBudget()))
                expected = whole_literal_spans(query, text, options)
                if found != expected:
                    differences.append((query, text, options, found, expected))
    assert differences == []


@pytest.mark.parametrize("query, text, expected", [
    ("ss", "ß", []),
    ("ß", "ss", []),
    ("ff", "\ufb00", []),
    ("\ufb00", "ff", []),
    ("ß", "ẞ", [(0, 1)]),
])
def test_plain_text_folds_one_character_to_one_even_with_the_regex_library_set_to_fold_fully(monkeypatch, query, text, expected):
    # regex.DEFAULT_VERSION is the library's own setting for every pattern that doesn't say which version it is. At version 1, ignoring case folds "ß" to "ss", and "ss" whole would match "ß", where "s" and then "s", in pieces of one, couldn't.
    monkeypatch.setattr(regex, "DEFAULT_VERSION", regex.VERSION1)
    for piece_length in (1, PIECE_LENGTH):
        monkeypatch.setattr(text_find, "PIECE_LENGTH", piece_length)
        assert spans(query, text) == expected


def test_plain_text_longer_than_a_piece_is_cut_up_with_a_check_between_the_pieces_that_always_holds():
    assert pattern_for("a" * 600, FindOptions()) == r"(?=[\s\S])".join(["a" * PIECE_LENGTH, "a" * PIECE_LENGTH, "a" * (600 - 2 * PIECE_LENGTH)])
    assert spans("a." * 200, "x" + "a." * 200 + "x") == [(1, 401)]


def test_a_search_can_be_as_long_as_find_takes_and_no_longer():
    assert spans("a" * LONGEST_SEARCH, " " + "a" * LONGEST_SEARCH) == [(1, LONGEST_SEARCH + 1)]
    with pytest.raises(SearchTooLong, match=re.escape("That search is 20,001 characters long, and Find takes up to 20,000.")):
        Matcher("a" * (LONGEST_SEARCH + 1), FindOptions())


def test_a_regular_expression_can_be_as_long_as_find_takes_one_and_no_longer():
    pattern = "[ab]" * (LONGEST_REGULAR_EXPRESSION // 4)
    assert len(pattern) == LONGEST_REGULAR_EXPRESSION
    assert spans(pattern, "ab" * 125, regular_expression=True) == [(0, 250)]
    with pytest.raises(SearchTooLong, match=re.escape("That regular expression is 1,001 characters long, and Find takes regular expressions of up to 1,000 (plain text, up to 20,000).")):
        Matcher(pattern + "a", FindOptions(regular_expression=True))
    # The same 1,001 characters are fine as plain text.
    assert spans(pattern + "a", pattern + "a") == [(0, LONGEST_REGULAR_EXPRESSION + 1)]
