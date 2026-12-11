"""Find in stories run in the background, and stories read into the search as they download (ficary/library/find_job.py).

Matt approved Find in stories on 2026-12-09: the search builds itself the first time, "in the background with progress in the status pane", and "new downloads and updates go in as they happen". These tests hold a job to saying its phases, stopping where it says it does and keeping what it read, never touching the index once stopped, and showing nothing about a story without the library index's word on whether it is adult; and the refresher to reading only into an index that is there, under the library's own name for its folder.
"""
from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

import pytest

from ficary import activity
from ficary.library import find_job, text_search
from ficary.library.find_job import FAILED, FOUND, READING, SEARCHING, STOPPED, LibraryFindJob, StoryTextRefresher, story_for_file
from ficary.library.index import LibraryIndex
from ficary.library.template import story_is_adult
from ficary.library.text_search import LibraryStory, StoryTextIndex, default_db_path
from ficary.text_find import FindOptions, Search

from .test_library_text_search import _add, _key, _root, _search, _story_file, _write


def _run(search: Search, *, adult_root=None, closing=lambda: False, on_progress=None, start=True):
    """A job for ``search``, run to its end: the job, what it reported, and how it ended."""
    reported = []
    ended = []
    finished = threading.Event()

    def progress(report):
        reported.append(report)
        if on_progress is not None:
            on_progress(job, report)

    def done(outcome):
        ended.append(outcome)
        finished.set()

    job = LibraryFindJob(search, adult_root=adult_root, on_progress=progress, on_done=done, closing=closing, workers=2)
    if start:
        job.start()
        assert finished.wait(60)
        job.join(10)
    return job, reported, ended


def _stories(root: Path, count: int) -> list[str]:
    urls = []
    for number in range(count):
        _write(root, f"s{number}.txt", _story_file(f"A dragon, number {number}."))
        urls.append(f"https://example.com/{number}")
        _add(root, urls[-1], f"s{number}.txt")
    return urls


class _WatchedLock:
    """The lock a job and the refresher hold while they have the index, saying when something starts waiting for it."""

    def __init__(self):
        self._lock = threading.Lock()
        self.waiting = threading.Event()

    def acquire(self, *args, **kwargs):
        return self._lock.acquire(*args, **kwargs)

    def release(self):
        self._lock.release()

    def __enter__(self):
        self.waiting.set()
        self._lock.acquire()
        return self

    def __exit__(self, *exc_info):
        self._lock.release()


@pytest.fixture
def watched_lock(monkeypatch) -> _WatchedLock:
    lock = _WatchedLock()
    monkeypatch.setattr(find_job, "_INDEX_WORK_LOCK", lock)
    return lock


def _rows_kept() -> int:
    with closing(sqlite3.connect(default_db_path())) as connection:
        return connection.execute("SELECT count(*) FROM stories").fetchone()[0]


# ── a job ────────────────────────────────────────────────────────


def test_a_job_says_its_phases_in_order_and_finds_what_the_search_finds(tmp_path):
    root = _root(tmp_path)
    urls = _stories(root, 3)
    job, reported, ended = _run(Search("dragon"))
    phases = [report.phase for report in reported]
    assert phases[0] == READING
    assert SEARCHING in phases
    assert READING not in phases[phases.index(SEARCHING):]
    assert all(report.job == job.number for report in reported)
    [outcome] = ended
    assert outcome.kind == FOUND
    assert outcome.job == job.number
    assert sorted(found.matches.url for found in outcome.stories) == sorted(urls)
    assert outcome.report.read == 3
    assert not job.is_running()


def test_a_job_says_searching_even_when_nothing_is_there_to_match(tmp_path):
    root = _root(tmp_path)
    _stories(root, 1)
    _job, reported, ended = _run(Search("nothing like this"))
    assert [report.phase for report in reported][-1] == SEARCHING
    assert ended[0].kind == FOUND
    assert ended[0].stories == ()


def test_a_job_stopped_while_it_reads_keeps_what_it_read_and_the_next_reads_only_the_rest(tmp_path):
    root = _root(tmp_path)
    _stories(root, 3)

    def stop_once_one_is_read(job, report):
        if report.phase == READING and report.read >= 1:
            job.stop()

    _job, _reported, ended = _run(Search("dragon"), on_progress=stop_once_one_is_read)
    assert ended[0].kind == STOPPED
    # The stop is seen before the next story: the one read when it came, and perhaps the one being started, are kept.
    kept = _rows_kept()
    assert 1 <= kept < 3
    _job, _reported, ended = _run(Search("dragon"))
    assert ended[0].kind == FOUND
    assert ended[0].report.read == 3 - kept


def test_a_job_stopped_as_it_starts_searching_ends_stopped_before_any_story_is_matched(tmp_path, monkeypatch):
    root = _root(tmp_path)
    _stories(root, 2)
    matched = []
    real = text_search._match_story
    monkeypatch.setattr(text_search, "_match_story", lambda matcher, work, stop: matched.append(work.url) or real(matcher, work, stop))

    def stop_when_searching(job, report):
        if report.phase == SEARCHING:
            job.stop()

    _job, reported, ended = _run(Search("dragon"), on_progress=stop_when_searching)
    assert ended[0].kind == STOPPED
    assert matched == []
    assert [report for report in reported if report.phase == SEARCHING and report.total] == []


def test_a_job_stopped_while_it_matches_ends_stopped(tmp_path, monkeypatch):
    root = _root(tmp_path)
    _stories(root, 4)
    jobs = []
    real = text_search._match_story

    def match_then_stop(matcher, work, stop):
        result = real(matcher, work, stop)
        jobs[0].stop()
        return result

    monkeypatch.setattr(text_search, "_match_story", match_then_stop)

    def remember(job, report):
        if not jobs:
            jobs.append(job)

    _job, _reported, ended = _run(Search("dragon"), on_progress=remember)
    assert ended[0].kind == STOPPED


def test_a_job_queued_behind_another_and_stopped_meanwhile_never_opens_the_index(tmp_path, monkeypatch, watched_lock):
    root = _root(tmp_path)
    _stories(root, 1)
    opened = []
    real_init = StoryTextIndex.__init__

    def recording_init(self, *args, **kwargs):
        opened.append(args)
        real_init(self, *args, **kwargs)

    monkeypatch.setattr(StoryTextIndex, "__init__", recording_init)
    monkeypatch.setattr(text_search, "reset_damaged_index", lambda path: opened.append(("reset", path)))
    # Another job has the index: this one waits for it, and is stopped while it does.
    watched_lock.acquire()
    try:
        job, _reported, ended = _run(Search("dragon"), start=False)
        job.start()
        assert watched_lock.waiting.wait(10)
        job.stop()
    finally:
        watched_lock.release()
    job.join(30)
    assert not job.is_running()
    assert [outcome.kind for outcome in ended] == [STOPPED]
    assert opened == []


def test_a_job_started_as_ficary_closes_never_opens_the_index(tmp_path, monkeypatch):
    root = _root(tmp_path)
    _stories(root, 1)
    opened = []
    monkeypatch.setattr(find_job, "using_index", lambda *args, **kwargs: opened.append(args))
    _job, _reported, ended = _run(Search("dragon"), closing=lambda: True)
    assert ended[0].kind == STOPPED
    assert opened == []
    assert not default_db_path().exists()


def test_a_regular_expression_find_cant_use_ends_failed_with_why(tmp_path):
    root = _root(tmp_path)
    _stories(root, 1)
    _job, _reported, ended = _run(Search("(unclosed", FindOptions(regular_expression=True)))
    assert ended[0].kind == FAILED
    assert "regular expression" in ended[0].why.lower()


def test_a_library_whose_folder_isnt_there_is_said_and_not_searched(tmp_path):
    root = _root(tmp_path)
    urls = _stories(root, 1)
    gone = _root(tmp_path, "gone")
    _write(gone, "g.txt", _story_file("A dragon far away."))
    _add(gone, "https://example.com/gone", "g.txt")
    gone_key = _key(gone)
    for path in gone.iterdir():
        path.unlink()
    gone.rmdir()
    _job, _reported, ended = _run(Search("dragon"))
    [outcome] = ended
    assert outcome.report.missing_libraries == [gone_key]
    assert [found.matches.url for found in outcome.stories] == urls


def test_the_status_bar_says_what_the_job_is_doing_and_lets_go_when_it_ends(tmp_path):
    root = _root(tmp_path)
    _stories(root, 2)
    said = []

    def look(job, report):
        said.append(activity.current())

    _run(Search("dragon"), on_progress=look)
    assert any(sentence.startswith('Finding "dragon" in your stories: reading them into the search') for sentence in said)
    assert 'Finding "dragon" in your stories: searching.' in said
    assert "Finding" not in activity.current()


def test_the_status_bar_repeats_only_the_start_of_a_long_search(tmp_path):
    job = LibraryFindJob(Search("x" * 500), adult_root=None, on_progress=lambda report: None, on_done=lambda outcome: None, status_bar=False)
    sentence = job._sentence(SEARCHING, 0, 0, 0)
    assert sentence == f'Finding "{"x" * find_job.LONGEST_QUERY_SAID}…" in your stories: searching.'


# ── adult stories ────────────────────────────────────────────────


@pytest.mark.parametrize("entry, root_is_adult, adult", [
    ({}, False, False),
    ({}, True, True),
    ({"adapter": "literotica"}, False, True),
    ({"adapter": "ao3"}, False, False),
    ({"adult": True}, False, True),
    ({"adult": False}, True, False),
    ({"adult": False, "adapter": "literotica"}, False, False),
], ids=["ordinary", "adult library", "adult site", "ordinary site", "marked adult", "marked not adult in the adult library", "marked not adult from an adult site"])
def test_one_rule_says_which_stories_are_adult(entry, root_is_adult, adult):
    assert story_is_adult(entry, root_is_adult) is adult


def test_each_story_found_is_marked_adult_as_the_story_list_would_mark_it(tmp_path):
    root = _root(tmp_path)
    adult_root = _root(tmp_path, "adult")
    _write(root, "plain.txt", _story_file("A plain dragon."))
    _add(root, "https://example.com/plain", "plain.txt")
    _write(root, "marked.txt", _story_file("A marked dragon."))
    _add(root, "https://example.com/marked", "marked.txt")
    _write(adult_root, "kept.txt", _story_file("An adult dragon."))
    _add(adult_root, "https://example.com/kept", "kept.txt")
    index = LibraryIndex.load()
    index.library_state(root)["stories"]["https://example.com/marked"]["adult"] = True
    index.save()
    _job, _reported, ended = _run(Search("dragon"), adult_root=adult_root.resolve())
    adult = {found.matches.url: found.adult for found in ended[0].stories}
    assert adult == {"https://example.com/plain": False, "https://example.com/marked": True, "https://example.com/kept": True}


def test_a_story_read_into_the_index_after_the_job_read_the_library_index_isnt_shown(tmp_path):
    root = _root(tmp_path)
    _stories(root, 1)
    _search("dragon")
    added = "https://www.literotica.com/s/added"

    def add_an_adult_story_meanwhile(job, report):
        # After the job read the library index, before it searches: another copy of Ficary downloads an adult site's story into this ordinary library and reads it into the index.
        if report.phase == SEARCHING and not report.total and not getattr(job, "_added", False):
            job._added = True
            _write(root, "added.txt", _story_file("An added dragon."))
            _add(root, added, "added.txt")
            entry = LibraryIndex.load().lookup_by_url(root, added)
            entry["adapter"] = "literotica"
            with StoryTextIndex() as other_copy:
                other_copy.refresh_story(LibraryStory(_key(root), added, entry))

    _job, _reported, ended = _run(Search("dragon"), on_progress=add_an_adult_story_meanwhile)
    assert ended[0].kind == FOUND
    assert added not in [found.matches.url for found in ended[0].stories]
    with closing(sqlite3.connect(default_db_path())) as connection:
        assert connection.execute("SELECT count(*) FROM stories WHERE url = ?", (added,)).fetchone()[0] == 1


# ── the refresher ────────────────────────────────────────────────


def test_a_downloaded_story_is_read_into_an_index_that_is_there(tmp_path):
    root = _root(tmp_path)
    _stories(root, 1)
    _search("dragon")
    _write(root, "new.txt", _story_file("A new dragon."))
    _add(root, "https://example.com/new", "new.txt")
    refresher = StoryTextRefresher()
    refresher.add(root / "new.txt")
    assert refresher.wait_until_idle()
    assert refresher.read == 1
    report, found = _search("new dragon")
    assert report.read == 0
    assert [story.url for story in found] == ["https://example.com/new"]


def test_nothing_is_made_for_a_downloaded_story_before_anyone_has_searched(tmp_path):
    root = _root(tmp_path)
    _stories(root, 1)
    refresher = StoryTextRefresher()
    refresher.add(root / "s0.txt")
    assert refresher.wait_until_idle()
    assert refresher.read == 0
    assert not default_db_path().exists()


def test_a_downloaded_story_is_kept_under_the_librarys_own_name_for_its_folder(tmp_path):
    root = _root(tmp_path)
    (root / "sub").mkdir()
    # The library folder as Preferences might give it: another way to the same place.
    other_way = root / "sub" / ".."
    _stories(root, 1)
    _search("dragon")
    _write(root, "new.txt", _story_file("A new dragon."))
    _add(other_way, "https://example.com/new", "new.txt")
    refresher = StoryTextRefresher()
    refresher.add(other_way / "new.txt")
    assert refresher.wait_until_idle()
    assert refresher.read == 1
    with closing(sqlite3.connect(default_db_path())) as connection:
        assert connection.execute("SELECT root FROM stories WHERE url = ?", ("https://example.com/new",)).fetchall() == [(_key(root),)]
    report, _found = _search("dragon")
    assert (report.read, report.removed) == (0, 0)


@pytest.mark.parametrize("listed_in", ["the outer library", "the inner library"])
def test_a_downloaded_story_in_a_library_inside_another_is_found_in_whichever_lists_it(tmp_path, listed_in):
    # The adult library kept inside the main one: a download into it is recorded in the main library (scanner._owning_root), a scan of the adult library lists it there.
    outer = _root(tmp_path)
    inner = _root(outer, "adult")
    _write(inner, "new.txt", _story_file("A new dragon."))
    if listed_in == "the outer library":
        # As Ficary writes a place in a library: with the system's own separator, a backslash on Windows.
        relpath = str(Path("adult") / "new.txt")
        _add(outer, "https://example.com/new", relpath)
        _add(inner, "https://example.com/other", "other.txt")
        key = _key(outer)
    else:
        _add(inner, "https://example.com/new", "new.txt")
        _add(outer, "https://example.com/other", "elsewhere.txt")
        key, relpath = _key(inner), "new.txt"
    story = story_for_file(LibraryIndex.load(), inner / "new.txt")
    assert story is not None
    assert (story.root, story.url, story.entry["relpath"]) == (key, "https://example.com/new", relpath)


def test_a_story_no_library_lists_isnt_read_in(tmp_path):
    root = _root(tmp_path)
    _stories(root, 1)
    _search("dragon")
    _write(tmp_path, "elsewhere.txt", _story_file("A stray dragon."))
    assert story_for_file(LibraryIndex.load(), tmp_path / "elsewhere.txt") is None
    refresher = StoryTextRefresher()
    refresher.add(tmp_path / "elsewhere.txt")
    assert refresher.wait_until_idle()
    assert refresher.read == 0


def test_an_index_deleted_just_before_a_downloaded_story_is_read_in_isnt_made_again(tmp_path, monkeypatch):
    root = _root(tmp_path)
    _stories(root, 1)
    _search("dragon")
    real = find_job.story_for_file

    def delete_the_index_meanwhile(library_index, path):
        story = real(library_index, path)
        for name in ("library-find.db", "library-find.db-wal", "library-find.db-shm"):
            target = default_db_path().with_name(name)
            if target.exists():
                target.unlink()
        return story

    monkeypatch.setattr(find_job, "story_for_file", delete_the_index_meanwhile)
    refresher = StoryTextRefresher()
    refresher.add(root / "s0.txt")
    assert refresher.wait_until_idle()
    assert refresher.read == 0
    assert not os.path.exists(default_db_path())


def test_a_downloaded_story_waiting_for_a_search_isnt_read_in_once_ficary_is_closing(tmp_path, watched_lock):
    root = _root(tmp_path)
    _stories(root, 2)
    _search("dragon")
    closing_now = threading.Event()
    refresher = StoryTextRefresher(closing=closing_now.is_set)
    # Held as a search would hold it: the refresher waits for it, and Ficary begins closing meanwhile.
    watched_lock.acquire()
    try:
        refresher.add(root / "s0.txt")
        assert watched_lock.waiting.wait(10)
        closing_now.set()
        refresher.drop_all()
        refresher.add(root / "s1.txt")
    finally:
        watched_lock.release()
    refresher._thread.join(10)
    assert not refresher._thread.is_alive()
    assert refresher.read == 0


def test_stories_queued_when_ficary_closes_are_dropped(tmp_path):
    root = _root(tmp_path)
    _stories(root, 2)
    _search("dragon")
    closing_now = threading.Event()
    refresher = StoryTextRefresher(closing=closing_now.is_set)
    closing_now.set()
    refresher.add(root / "s0.txt")
    assert refresher._thread is None
    assert refresher.read == 0


def test_a_downloaded_story_waits_while_a_search_has_the_index(tmp_path, watched_lock):
    root = _root(tmp_path)
    _stories(root, 1)
    _search("dragon")
    _write(root, "new.txt", _story_file("A new dragon."))
    _add(root, "https://example.com/new", "new.txt")
    refresher = StoryTextRefresher()
    watched_lock.acquire()
    try:
        refresher.add(root / "new.txt")
        assert watched_lock.waiting.wait(10)
        assert refresher.read == 0
    finally:
        watched_lock.release()
    assert refresher.wait_until_idle()
    assert refresher.read == 1
