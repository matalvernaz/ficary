"""A story an update can't update is left out until its book changes.

Matt, 2026-12-04: Ficary "keeps telling me to update stories that I can't
due to either paywalls or errors". A webnovel.com book whose new chapters
are all paid, and four Literotica series saved by another program, were
counted as having new chapters at every launch, and every Download New
Chapters failed on them again. An update that fails in a way that repeats
while the book is unchanged now notes it in the library index; the launch
count, Download New Chapters and Check All Stories for Updates leave the
story out, with a line saying why, until its book changes or a forced
recheck asks for it. A failure that may pass (a site blocking or
rate-limiting the request) is not noted.
"""

from __future__ import annotations

import os
import threading
import types
from pathlib import Path

import pytest

from ficary import cli
from ficary.jobs import DownloadJob
from ficary.library import launch_check
from ficary.library.index import LibraryIndex, cannot_update_reason
from ficary.library.refresh import build_refresh_queue
from ficary.library.scanner import scan
from ficary.library.stats import compute_stats
from ficary.scraper import CloudflareBlockError, RateLimitError
from ficary.wattpad import WattpadPaidStoryError
from ficary.webnovel import WebnovelLockedStoryError

from .test_download_new_chapters import run_update, scanned_library, set_index  # noqa: F401 - fixtures
from .test_library_update_cancel_stops_the_story import wait_until_idle
from .test_new_chapters_at_launch import FakeSite, check, library, url_of  # noqa: F401 - fixtures
from .test_new_chapters_at_launch import plug_in as plug_in_counts
from . import test_which_story_is_updating as updating
from .test_which_story_is_updating import (  # noqa: F401 - fixtures
    SERIES_URL,
    TitledSite,
    made_up_series,
    saving,
    stories,
)
from .test_which_story_is_updating import plug_in as plug_in_site

PAYWALL = (
    "All 3,191 requested chapters are locked behind webnovel.com's paywall. "
    "webnovel.com showed the book to this download as it does to someone "
    "signed out, so the saved Webnovel sign-in may have run out."
)
NOTE_FOR_A_BOOK = "its parts could not be read from the book"


def story_in(index: LibraryIndex, root: Path, number: int) -> tuple[str, dict]:
    return next((url, entry) for url, entry in index.stories_in(root) if f"/s/{number}" in url)


def note(index_path, root: Path, number: int, why: str = NOTE_FOR_A_BOOK) -> Path:
    """Note story ``number`` as an update that failed for good, as the update runner does; returns its book."""
    index = LibraryIndex.load(index_path)
    url, entry = story_in(index, root, number)
    book = root / entry["relpath"]
    assert index.mark_cannot_update(root, url, why, book)
    return book


def waiting(root: Path, index_path) -> int:
    return launch_check.stories_waiting(root, index_path=index_path)


# ── The note, and what leaves a story out ────────────────────────


class TestTheNote:
    def test_a_story_noted_is_no_longer_counted_as_waiting(self, library):
        root, index_path = library
        set_index(index_path, root, {101: {"remote_chapter_count": 9}, 102: {"remote_chapter_count": 5}})
        assert waiting(root, index_path) == 2
        note(index_path, root, 101)
        assert waiting(root, index_path) == 1

    def test_updates_leave_it_out_and_say_why(self, library):
        root, index_path = library
        set_index(index_path, root, {101: {"remote_chapter_count": 9}})
        note(index_path, root, 101)
        said: list[tuple[str, str]] = []
        queue, skipped = build_refresh_queue(root, index_path=index_path, cannot_check=said)
        assert not any("/s/101" in entry["url"] for entry in queue)
        assert len(skipped) == 1
        assert said == [(
            "Story 101",
            f"its last update failed and would fail again ({NOTE_FOR_A_BOOK}); "
            "a forced recheck tries it again",
        )]

    def test_a_forced_recheck_tries_it_again(self, library):
        root, index_path = library
        set_index(index_path, root, {101: {"remote_chapter_count": 9}})
        note(index_path, root, 101)
        queue, _skipped = build_refresh_queue(root, index_path=index_path, retry_cannot_update=True)
        entry = next(entry for entry in queue if "/s/101" in entry["url"])
        assert entry["remote"] == 9

    def test_once_its_book_changes_it_is_offered_again(self, library):
        root, index_path = library
        set_index(index_path, root, {101: {"remote_chapter_count": 9}})
        book = note(index_path, root, 101)
        assert waiting(root, index_path) == 0
        changed = book.stat().st_mtime + 60
        os.utime(book, (changed, changed))
        assert waiting(root, index_path) == 1

    def test_a_rescan_keeps_the_note(self, library):
        root, index_path = library
        set_index(index_path, root, {101: {"remote_chapter_count": 9}})
        note(index_path, root, 101)
        scan(root, index_path=index_path)
        _url, entry = story_in(LibraryIndex.load(index_path), root, 101)
        assert entry["cannot_update"]["why"] == NOTE_FOR_A_BOOK
        assert waiting(root, index_path) == 0

    def test_the_launch_check_does_not_ask_its_site_about_it(self, library, monkeypatch):
        root, index_path = library
        note(index_path, root, 101)
        site = FakeSite({url_of(101): 9, url_of(102): 2, url_of(103): 4})
        plug_in_counts(monkeypatch, site)
        assert check(root, index_path) == 0
        assert url_of(101) not in site.asked
        assert url_of(102) in site.asked

    def test_the_library_report_leaves_it_out_of_the_pending_updates(self, library):
        root, index_path = library
        set_index(index_path, root, {101: {"remote_chapter_count": 9}, 102: {"remote_chapter_count": 5}})
        assert compute_stats(root, LibraryIndex.load(index_path)).pending_updates == 2
        note(index_path, root, 101)
        assert compute_stats(root, LibraryIndex.load(index_path)).pending_updates == 1

    def test_a_note_about_a_book_that_is_gone_does_not_count(self, tmp_path):
        entry = {"cannot_update": {"why": "paywalled", "file": [1.0, 10]}}
        assert cannot_update_reason(entry, tmp_path / "gone.epub") is None
        assert cannot_update_reason({}, tmp_path / "gone.epub") is None


# ── Which failures are noted ─────────────────────────────────────


def run(queue, site) -> tuple[list[tuple], list[str]]:
    """A library update of ``queue``; returns what it noted as failed for good, and its status lines."""
    noted: list[tuple] = []
    lines: list[str] = []
    cli._run_update_queue(
        queue, DownloadJob(skip_complete=False), workers=1, skipped_count=0,
        label="Library update", progress=lines.append, cancel_event=threading.Event(),
        chapters_in_status_bar=True,
        on_cannot_update=lambda url, path, why: noted.append((url, path, why)),
    )
    wait_until_idle(site.site_name)
    return noted, lines


class TestWhichFailuresAreNoted:
    @pytest.mark.parametrize("paywall", [WebnovelLockedStoryError(PAYWALL), WattpadPaidStoryError(PAYWALL)])
    def test_a_paywall_over_every_new_chapter(self, tmp_path, monkeypatch, saving, paywall):
        site = TitledSite(fail_with=paywall)
        plug_in_site(monkeypatch, site)
        queue = stories(tmp_path, "Shadow Slave", local=51, remote=3242)
        noted, lines = run(queue, site)
        assert noted == [(
            queue[0]["url"], queue[0]["path"],
            "All 3,191 requested chapters are locked behind webnovel.com's paywall",
        )]
        assert any(line.startswith('Could not update "Shadow Slave". Paywalled:') for line in lines)

    @pytest.mark.parametrize(
        "failure",
        [
            CloudflareBlockError("the site is behind a challenge"),
            RateLimitError("too many requests"),
            ValueError("Literotica answered 503"),
            OSError("[WinError 6] The handle is invalid"),
        ],
        ids=["blocked", "rate limited", "a failed request", "a Windows error"],
    )
    def test_a_failure_that_may_pass_is_not(self, tmp_path, monkeypatch, saving, failure):
        site = TitledSite(fail_with=failure)
        plug_in_site(monkeypatch, site)
        noted, lines = run(stories(tmp_path, "Story"), site)
        assert noted == []
        assert any(line.startswith('Could not update "Story"') for line in lines)

    def test_a_series_book_that_does_not_say_which_parts_it_has(self, tmp_path, monkeypatch):
        site = made_up_series(3)
        book = updating.TestAMergedLiteroticaSeries.a_merged_book(tmp_path, links=False)
        plug_in_site(monkeypatch, site)
        noted, _lines = run([{"path": book, "rel": book.name, "url": SERIES_URL, "local": 4, "title": "Ruth"}], site)
        assert noted == [(
            SERIES_URL, book,
            "the book doesn't say which parts it has; download the series again to have the new parts",
        )]

    def test_a_series_book_saved_by_another_program(self, tmp_path, monkeypatch):
        """As three in Matt's library: "No ficary chapter blocks found in Ruth.html"."""
        site = made_up_series(3)
        book = tmp_path / "Ruth.html"
        book.write_text("<html><body><h1>Ruth</h1><p>Saved by another program.</p></body></html>", encoding="utf-8")
        plug_in_site(monkeypatch, site)
        noted, _lines = run([{"path": book, "rel": book.name, "url": SERIES_URL, "local": 4, "title": "Ruth"}], site)
        assert noted == [(
            SERIES_URL, book,
            "its parts could not be read from the book; download the series again to have the new parts",
        )]
        assert site.downloaded == []


# ── The library update ───────────────────────────────────────────


class TestTheLibraryUpdate:
    def test_it_notes_the_story_and_the_next_run_leaves_it_out(self, scanned_library, monkeypatch):
        from ficary.library.jobs import LibraryJobs

        set_index(None, scanned_library, {101: {"remote_chapter_count": 5}})

        def fails_for_good(queue, *args, on_cannot_update=None, **kwargs):
            entry = next(entry for entry in queue if "/s/101" in entry["url"])
            on_cannot_update(entry["url"], entry["path"], "All 2 requested chapters are locked")

        monkeypatch.setattr(cli, "_run_update_queue", fails_for_good)
        jobs = LibraryJobs(types.SimpleNamespace(_log_as_is=lambda line: None), prefs=None)
        jobs._update_one_root(
            scanned_library, force=False, refetch_all=False, recheck_interval=6 * 60 * 60,
            cancel_event=threading.Event(), only_waiting=True,
        )
        _url, entry = story_in(LibraryIndex.load(), scanned_library, 101)
        assert cannot_update_reason(entry, scanned_library / entry["relpath"]) == "All 2 requested chapters are locked"

        queued, posted = run_update(monkeypatch, scanned_library, only_waiting=True)
        assert queued == []
        assert any(
            line.startswith('  "Story 101": its last update failed and would fail again (All 2 requested chapters are locked)')
            for line in posted
        )

    def test_force_recheck_tries_it_again(self, scanned_library, monkeypatch):
        from ficary.library.jobs import LibraryJobs

        set_index(None, scanned_library, {101: {"remote_chapter_count": 5}})
        note(None, scanned_library, 101)
        queued: list[dict] = []
        monkeypatch.setattr(cli, "_run_update_queue", lambda queue, *args, **kwargs: queued.extend(queue))
        jobs = LibraryJobs(types.SimpleNamespace(_log_as_is=lambda line: None), prefs=None)
        jobs._update_one_root(
            scanned_library, force=True, refetch_all=False, recheck_interval=0,
            cancel_event=threading.Event(),
        )
        assert any("/s/101" in entry["url"] and entry.get("remote") == 5 for entry in queued)
