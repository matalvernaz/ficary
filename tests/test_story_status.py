"""Tests for the one status the library shows for a story (ficary/library/story_status.py).

Matt's rule (2026-12-17): "If a story is complete that should be shown. If it isn't complete or abandoned, then the status is in progress." The words below are the ones found in the status fields of Matt's library on 2026-12-17, junk included. A story is abandoned when it is on the abandoned list (marked by hand, or by the sweep once it went quiet; see test_library_abandoned.py) or its own status says so.
"""

from __future__ import annotations

import pytest

from ficary.library.story_status import (
    ABANDONED,
    COMPLETE,
    IN_PROGRESS,
    abandon_after_days,
    story_status,
)


@pytest.mark.parametrize("word", ["Complete", "Completed", "complete", "COMPLETED", " Complete "])
def test_every_spelling_of_complete_is_complete(word):
    assert story_status({"status": word}).word == COMPLETE


@pytest.mark.parametrize("word", ["Abandoned", "abandoned", "Dropped", "Cancelled", "Discontinued"])
def test_a_status_that_says_given_up_is_abandoned(word):
    status = story_status({"status": word})

    assert status.word == ABANDONED
    assert str(status) == "Abandoned (the story's own status says so)"


@pytest.mark.parametrize(
    "word",
    [
        None,
        "",
        "In-Progress",
        "In Progress",
        "Ongoing",
        "ongoing",
        "Hiatus",
        "Stub",
        "Inactive",
        # Lines from inside stories, read as a status by the metadata
        # reader when the file had no status of its own.
        "desperate.",
        'Deceased"',
        "[Mild Poisoning] x 120",
    ],
)
def test_anything_else_is_in_progress(word):
    entry = {} if word is None else {"status": word}

    assert story_status(entry).word == IN_PROGRESS
    assert str(story_status(entry)) == "In progress"


def test_a_story_on_the_abandoned_list_says_when_it_last_updated():
    """When it last updated says more than when it was marked, which for most of the list is the day the sweep first ran."""
    status = story_status({"status": "In-Progress", "story_updated": "2019-06-02", "abandoned_at": "2026-12-03T10:15:00+00:00"})

    assert status.word == ABANDONED
    assert str(status) == "Abandoned (last updated on its site 2019-06-02; update checks skip it)"


def test_a_story_on_the_list_with_no_date_says_when_it_was_marked():
    status = story_status({"status": "In-Progress", "abandoned_at": "2026-12-03T10:15:00+00:00"})

    assert str(status) == "Abandoned (marked 2026-12-03; update checks skip it)"


def test_a_mark_with_an_unreadable_date_still_counts():
    status = story_status({"abandoned_at": "sometime"})

    assert str(status) == "Abandoned (marked; update checks skip it)"


def test_complete_beats_a_mark():
    """Matt's rule puts complete first: a finished story shows as finished even when someone marked it abandoned."""
    assert story_status({"status": "Complete", "abandoned_at": "2026-12-03T10:15:00+00:00"}).word == COMPLETE


def test_a_quiet_story_off_the_list_is_in_progress():
    """Being quiet puts a story on the list (the sweep); the status goes by the list, so a story revived by hand reads as in progress however long it has been quiet."""
    assert story_status({"status": "In-Progress", "story_updated": "2011-06-05", "revived_at": "2026-12-17T00:00:00Z"}).word == IN_PROGRESS


@pytest.mark.parametrize(
    "entry",
    [
        {"abandoned_at": "2026-12-03T10:15:00+00:00", "story_updated": "2019-06-02"},
        {"status": "Abandoned"},
    ],
)
def test_new_chapters_found_and_not_downloaded_make_a_story_in_progress(entry):
    """The check found chapters the file doesn't have: the author is writing again. The file's date is still the old one until they are downloaded, and saying "no update on its site since 2019" then would be wrong."""
    waiting = dict(entry, chapter_count=12, remote_chapter_count=14)

    assert story_status(entry).word == ABANDONED
    assert story_status(waiting).word == IN_PROGRESS


@pytest.mark.parametrize(
    ("in_file", "on_site"),
    [(12, 12), (12, 11), (12, None), (None, 14), (12, "14"), (True, 14)],
)
def test_no_chapters_waiting_leaves_a_marked_story_abandoned(in_file, on_site):
    entry = {"abandoned_at": "2026-12-03T10:15:00+00:00", "chapter_count": in_file, "remote_chapter_count": on_site}

    assert story_status(entry).word == ABANDONED


def test_chapters_waiting_do_not_undo_complete():
    entry = {"status": "Complete", "chapter_count": 12, "remote_chapter_count": 13}

    assert story_status(entry).word == COMPLETE


def test_the_setting_is_two_years_until_changed():
    """It was off unless set while the sweep went by the file's modified time, which got it wrong both ways."""
    from ficary.prefs import Prefs

    unsaved = Prefs.__new__(Prefs)
    unsaved._cfg = None

    assert abandon_after_days(unsaved) == 730


class _Prefs:
    def __init__(self, value):
        self._value = value

    def get(self, key, default=None):
        return self._value


@pytest.mark.parametrize(
    ("stored", "days"),
    [("730", 730), ("0", 0), ("", 0), (None, 0), ("-5", 0), ("lots", 0)],
)
def test_the_setting_is_read_as_a_whole_number_of_days(stored, days):
    assert abandon_after_days(_Prefs(stored)) == days
