"""Tests for the one status the library shows for a story (ficary/library/story_status.py).

Matt's rule (2026-12-17): "If a story is complete that should be shown. If it isn't complete or abandoned, then the status is in progress." The words below are the ones found in the status fields of Matt's library on 2026-12-17, junk included.
"""

from __future__ import annotations

from datetime import date

import pytest

from ficary.library.story_status import (
    ABANDONED,
    COMPLETE,
    IN_PROGRESS,
    quiet_after_days_from,
    story_status,
)

TODAY = date(2026, 12, 17)


def _status(entry, quiet_after_days=0):
    return story_status(entry, quiet_after_days=quiet_after_days, today=TODAY)


@pytest.mark.parametrize("word", ["Complete", "Completed", "complete", "COMPLETED", " Complete "])
def test_every_spelling_of_complete_is_complete(word):
    assert _status({"status": word}).word == COMPLETE


@pytest.mark.parametrize("word", ["Abandoned", "abandoned", "Dropped", "Cancelled", "Discontinued"])
def test_a_status_that_says_given_up_is_abandoned(word):
    status = _status({"status": word})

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

    assert _status(entry).word == IN_PROGRESS
    assert str(_status(entry)) == "In progress"


def test_a_story_ficary_marked_is_abandoned_with_the_day_it_was_marked():
    status = _status({"status": "In-Progress", "abandoned_at": "2026-12-03T10:15:00+00:00"})

    assert status.word == ABANDONED
    assert str(status) == "Abandoned (marked 2026-12-03, so update checks skip it)"


def test_a_mark_with_an_unreadable_date_still_counts():
    status = _status({"abandoned_at": "sometime"})

    assert str(status) == "Abandoned (marked, so update checks skip it)"


def test_complete_beats_a_mark():
    """Matt's rule puts complete first: a finished story shows as finished even when someone marked it abandoned."""
    assert _status({"status": "Complete", "abandoned_at": "2026-12-03T10:15:00+00:00"}).word == COMPLETE


def test_a_story_quiet_for_longer_than_the_setting_is_abandoned():
    status = _status({"status": "In-Progress", "story_updated": "2019-06-02"}, quiet_after_days=730)

    assert status.word == ABANDONED
    assert str(status) == "Abandoned (no update on its site since 2019-06-02)"


def test_a_story_quiet_for_less_than_the_setting_is_in_progress():
    assert _status({"story_updated": "2025-12-18"}, quiet_after_days=730).word == IN_PROGRESS


def test_a_story_quiet_for_exactly_the_setting_is_still_in_progress():
    """More than the setting's days counts, as the setting's help says, not the day it is reached."""
    assert _status({"story_updated": "2026-12-07"}, quiet_after_days=10).word == IN_PROGRESS
    assert _status({"story_updated": "2026-12-06"}, quiet_after_days=10).word == ABANDONED


def test_with_the_setting_off_a_quiet_story_is_in_progress():
    assert _status({"story_updated": "2011-06-05"}, quiet_after_days=0).word == IN_PROGRESS


def test_a_story_with_no_date_is_never_abandoned_for_being_quiet():
    assert _status({"story_updated": None}, quiet_after_days=1).word == IN_PROGRESS
    assert _status({"story_updated": "unknown"}, quiet_after_days=1).word == IN_PROGRESS


def test_a_quiet_complete_story_is_complete():
    assert _status({"status": "Completed", "story_updated": "2011-06-05"}, quiet_after_days=30).word == COMPLETE


@pytest.mark.parametrize(
    "entry",
    [
        {"story_updated": "2019-06-02"},
        {"abandoned_at": "2026-12-03T10:15:00+00:00"},
        {"status": "Abandoned"},
    ],
)
def test_new_chapters_found_and_not_downloaded_make_a_story_in_progress(entry):
    """The update check found chapters the file doesn't have: the author is writing again. The file's date is still the old one until they are downloaded, and saying "no update on its site since 2019" then would be wrong. Matt chose to keep quiet stories checked for exactly this."""
    waiting = dict(entry, chapter_count=12, remote_chapter_count=14)

    assert _status(entry, quiet_after_days=730).word == ABANDONED
    assert _status(waiting, quiet_after_days=730).word == IN_PROGRESS


@pytest.mark.parametrize(
    ("in_file", "on_site"),
    [(12, 12), (12, 11), (12, None), (None, 14), (12, "14"), (True, 14)],
)
def test_no_chapters_waiting_leaves_a_quiet_story_abandoned(in_file, on_site):
    entry = {"story_updated": "2019-06-02", "chapter_count": in_file, "remote_chapter_count": on_site}

    assert _status(entry, quiet_after_days=730).word == ABANDONED


def test_chapters_waiting_do_not_undo_complete():
    entry = {"status": "Complete", "chapter_count": 12, "remote_chapter_count": 13}

    assert _status(entry).word == COMPLETE


def test_the_setting_is_two_years_until_changed():
    """It was off unless set, while it marked stories and so stopped their update checks. Showing them as abandoned stops nothing."""
    from ficary.prefs import Prefs

    unsaved = Prefs.__new__(Prefs)
    unsaved._cfg = None

    assert quiet_after_days_from(unsaved) == 730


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
    assert quiet_after_days_from(_Prefs(stored)) == days
