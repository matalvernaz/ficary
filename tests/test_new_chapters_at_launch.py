"""Checking the library for new chapters while Ficary is open.

The maintainer chose this for the library-first main window: Ficary quietly asks each site how many chapters the stories it has not checked lately now have, and says in one line how many stories have new chapters. Nothing is downloaded; Library > Download New Chapters (Ctrl+Shift+N) does that, and finds what the check found without asking the sites again. It takes turns with downloads for each site, a round in progress stops for Stop and the library's jobs, the check ends for good when Ficary closes or installs an update, and it can be switched off in Preferences.

It ran only as Ficary opened, and said its line once it had asked every story that was due, two minutes later on Matt's library. Since 2026-12-09 the window says the stored answer at once and the check runs in rounds while the window is open: tests/test_checking_while_open.py.
"""

from __future__ import annotations

import os
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from ficary import cli
from ficary import prefs as prefs_module
from ficary.download_queue import site_slot
from ficary.library import launch_check
from ficary.library.index import LibraryIndex
from ficary.library.refresh import DEFAULT_GUI_RECHECK_INTERVAL_S, build_refresh_queue
from ficary.library.scanner import scan
from ficary.scraper import CloudflareChallengeError

from .library_fixtures import ficary_epub

SITE = "launchcheck-test-site"


class FakeSiteClass:
    site_name = SITE


class FakeSite:
    """Answers chapter counts from a table, and writes down every question."""

    site_name = SITE
    concurrency = 1

    def __init__(self, counts: dict):
        self.counts = counts
        self.asked: list[str] = []
        self.lock = threading.Lock()

    def probe_chapter_count(self, url):
        with self.lock:
            self.asked.append(url)
        answer = self.counts[url]
        if isinstance(answer, Exception):
            raise answer
        return answer

    get_chapter_count = probe_chapter_count


def url_of(number: int) -> str:
    return f"https://www.fanfiction.net/s/{number}"


def hours_ago(hours: float) -> str:
    """An index timestamp for ``hours`` ago."""
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def library(tmp_path, monkeypatch):
    """A library of three unfinished stories with 3, 2 and 4 chapters, scanned into its own index."""
    root = tmp_path / "library"
    root.mkdir()
    for number, chapters in ((101, 3), (102, 2), (103, 4)):
        ficary_epub(root, title=f"Story {number}", url=f"{url_of(number)}/1/", chapters=chapters, story_id=number)
    index_path = tmp_path / "library-index.json"
    scan(root, index_path=index_path)
    monkeypatch.setattr(cli, "_detect_site", lambda url: FakeSiteClass)
    downloads.clear()
    # Recorded, not raised: a download would run on a queue worker, where an exception is caught and reported as a failed story.
    monkeypatch.setattr(cli, "_download_one", lambda url, *a, **k: downloads.append(url) or True)
    return root.resolve(), index_path


downloads: list[str] = []


def plug_in(monkeypatch, site: FakeSite) -> None:
    monkeypatch.setattr(cli, "_build_scraper", lambda url, args: site)


def stories(index_path: Path, root: Path) -> dict:
    return dict(LibraryIndex.load(index_path).stories_in(root))


def check_round(root, index_path, **options):
    """One round of the check over ``root``: its CheckResult, or None."""
    cancel = options.pop("cancel_event", threading.Event())
    return launch_check.check_for_new_chapters([root], cancel_event=cancel, index_path=index_path, **options)


def check(root, index_path, **options):
    """How many stories have new chapters after a round of the check over ``root``, or None."""
    result = check_round(root, index_path, **options)
    return None if result is None else result.waiting


class TestTheCheck:
    def test_it_counts_the_stories_with_new_chapters(self, library, monkeypatch):
        root, index_path = library
        plug_in(monkeypatch, FakeSite({url_of(101): 5, url_of(102): 2, url_of(103): 6}))
        assert check(root, index_path) == 2

    def test_the_answers_go_into_the_index(self, library, monkeypatch):
        root, index_path = library
        plug_in(monkeypatch, FakeSite({url_of(101): 5, url_of(102): 2, url_of(103): 4}))
        check(root, index_path)
        recorded = stories(index_path, root)
        assert recorded[url_of(101)]["remote_chapter_count"] == 5
        assert recorded[url_of(102)]["remote_chapter_count"] == 2
        assert all(entry.get("last_probed") for entry in recorded.values())

    def test_ctrl_u_then_downloads_them_without_asking_again(self, library, monkeypatch):
        """What the check found is what an update downloads: the stories come back with their new count already known."""
        root, index_path = library
        plug_in(monkeypatch, FakeSite({url_of(101): 5, url_of(102): 2, url_of(103): 4}))
        check(root, index_path)
        queue, _skipped = build_refresh_queue(
            root, index_path=index_path, skip_complete=True,
            recheck_interval_s=DEFAULT_GUI_RECHECK_INTERVAL_S, progress=lambda line: None,
        )
        assert [(entry["url"], entry.get("remote")) for entry in queue] == [(url_of(101), 5)]

    def test_stories_checked_in_the_last_six_hours_are_not_asked_about(self, library, monkeypatch):
        """These stories have no date, so they are asked about as often as those updated in the last 30 days: every six hours unless Preferences say otherwise, where it was once a day (2026-12-09)."""
        root, index_path = library
        index = LibraryIndex.load(index_path)
        index.mark_probed(root, {url_of(102): 2}, timestamp=hours_ago(5))
        index = LibraryIndex.load(index_path)
        index.mark_probed(root, {url_of(103): 4}, timestamp=hours_ago(7))
        site = FakeSite({url_of(101): 3, url_of(103): 4})
        plug_in(monkeypatch, site)
        check(root, index_path)
        assert sorted(site.asked) == [url_of(101), url_of(103)]

    def test_a_story_already_known_to_be_waiting_is_counted_without_asking(self, library, monkeypatch):
        root, index_path = library
        index = LibraryIndex.load(index_path)
        index.mark_probed(root, {url_of(101): 9})
        site = FakeSite({url_of(102): 2, url_of(103): 4})
        plug_in(monkeypatch, site)
        assert check(root, index_path) == 1
        assert url_of(101) not in site.asked

    def test_it_never_downloads(self, library, monkeypatch):
        from ficary.download_queue import DownloadQueues

        root, index_path = library
        plug_in(monkeypatch, FakeSite({url_of(101): 5, url_of(102): 2, url_of(103): 6}))
        check(root, index_path)
        # Give anything that was queued a moment to run.
        for _ in range(50):
            if SITE not in DownloadQueues.snapshot():
                break
            time.sleep(0.05)
        assert downloads == []

    def test_nothing_waiting_is_a_count_of_nought(self, library, monkeypatch):
        root, index_path = library
        plug_in(monkeypatch, FakeSite({url_of(101): 3, url_of(102): 2, url_of(103): 4}))
        assert check(root, index_path) == 0

    def test_the_cloudflare_breaker_still_applies(self, library, monkeypatch):
        """Same loop as Ctrl+U: a site challenging every request stops being asked."""
        root, index_path = library
        challenged = CloudflareChallengeError("https://www.fanfiction.net is challenged")
        site = FakeSite({url_of(101): challenged, url_of(102): challenged, url_of(103): challenged})
        plug_in(monkeypatch, site)
        monkeypatch.setattr(cli, "_CF_BREAKER_THRESHOLD", 2)
        check(root, index_path)
        assert len(site.asked) == 2


class TestNothingToCheck:
    def test_no_library_folders(self, tmp_path):
        assert launch_check.check_for_new_chapters([], cancel_event=threading.Event(), index_path=tmp_path / "index.json") is None

    def test_an_empty_index(self, tmp_path):
        root = tmp_path / "library"
        root.mkdir()
        assert check(root, tmp_path / "index.json") is None


class TestTakingTurns:
    def test_each_check_waits_for_a_download_from_the_same_site(self, library, monkeypatch):
        root, index_path = library
        site = FakeSite({url_of(101): 3, url_of(102): 2, url_of(103): 4})
        plug_in(monkeypatch, site)
        holding = threading.Event()
        release = threading.Event()

        def a_download():
            with site_slot(SITE):
                holding.set()
                release.wait(10)

        downloader = threading.Thread(target=a_download, daemon=True)
        downloader.start()
        assert holding.wait(5)
        result = {}
        checker = threading.Thread(target=lambda: result.setdefault("count", check(root, index_path)), daemon=True)
        checker.start()
        time.sleep(0.5)
        try:
            assert site.asked == [], "the check asked the site while a download had its turn"
        finally:
            release.set()
        checker.join(10)
        downloader.join(5)
        assert result["count"] == 0
        assert len(site.asked) == 3

    def test_stopping_while_waiting_ends_the_check_at_once(self, library, monkeypatch):
        """Parked behind somebody's long download, the check must not hold up Stop or closing Ficary."""
        root, index_path = library
        site = FakeSite({url_of(101): 3, url_of(102): 2, url_of(103): 4})
        plug_in(monkeypatch, site)
        holding = threading.Event()
        release = threading.Event()

        def a_long_download():
            with site_slot(SITE):
                holding.set()
                release.wait(30)

        downloader = threading.Thread(target=a_long_download, daemon=True)
        downloader.start()
        assert holding.wait(5)
        cancel = threading.Event()
        result = {}
        checker = threading.Thread(target=lambda: result.setdefault("count", check(root, index_path, cancel_event=cancel)), daemon=True)
        checker.start()
        time.sleep(0.3)
        started = time.monotonic()
        cancel.set()
        checker.join(5)
        stopped_after = time.monotonic() - started
        release.set()
        downloader.join(5)
        assert not checker.is_alive()
        assert stopped_after < 2
        assert result["count"] is None
        assert site.asked == []

    def test_a_slot_wait_without_a_cancel_event_still_just_waits(self):
        """Every other caller of the slot is unchanged."""
        name = "launchcheck-plain-slot"
        holding = threading.Event()
        release = threading.Event()
        got_it = threading.Event()

        def holder():
            with site_slot(name):
                holding.set()
                release.wait(5)

        def waiter():
            with site_slot(name):
                got_it.set()

        first = threading.Thread(target=holder, daemon=True)
        first.start()
        assert holding.wait(5)
        second = threading.Thread(target=waiter, daemon=True)
        second.start()
        time.sleep(0.3)
        assert not got_it.is_set()
        release.set()
        assert got_it.wait(5)

    def test_a_cancel_before_it_starts_asks_nothing(self, library, monkeypatch):
        root, index_path = library
        site = FakeSite({url_of(101): 3, url_of(102): 2, url_of(103): 4})
        plug_in(monkeypatch, site)
        cancel = threading.Event()
        cancel.set()
        assert check(root, index_path, cancel_event=cancel) is None
        assert site.asked == []


class TestWhereItLooks:
    def test_the_library_and_the_separate_adult_folder(self, tmp_path):
        main = tmp_path / "main"
        adult = tmp_path / "adult"
        main.mkdir()
        adult.mkdir()
        values = {prefs_module.KEY_LIBRARY_PATH: str(main), prefs_module.KEY_LIBRARY_ADULT_PATH: str(adult)}

        class Prefs:
            def get(self, key, default=None):
                return values.get(key, default)

        assert launch_check.library_roots(Prefs()) == [main.resolve(), adult.resolve()]

    def test_missing_and_repeated_folders_are_left_out(self, tmp_path):
        main = tmp_path / "main"
        main.mkdir()
        values = {prefs_module.KEY_LIBRARY_PATH: str(main), prefs_module.KEY_LIBRARY_ADULT_PATH: str(main)}

        class Prefs:
            def get(self, key, default=None):
                return values.get(key, default)

        assert launch_check.library_roots(Prefs()) == [main.resolve()]
        values[prefs_module.KEY_LIBRARY_PATH] = str(tmp_path / "gone")
        values[prefs_module.KEY_LIBRARY_ADULT_PATH] = ""
        assert launch_check.library_roots(Prefs()) == []


class TestTheLine:
    @pytest.mark.parametrize(
        "waiting, line",
        [
            (0, "No stories in your library have new chapters."),
            # It points at the command that fetches exactly these, without
            # asking the sites again (Matt, 2026-11-24).
            (1, "1 story in your library has new chapters. Library > Download New Chapters (Ctrl+Shift+N) gets it."),
            (4, "4 stories in your library have new chapters. Library > Download New Chapters (Ctrl+Shift+N) gets them."),
        ],
    )
    def test_what_the_status_pane_says(self, waiting, line):
        assert launch_check.waiting_summary(waiting) == line

    def test_it_is_on_unless_switched_off(self):
        assert prefs_module.DEFAULTS[prefs_module.KEY_CHECK_STORIES_AT_LAUNCH] is True

    def test_it_waits_six_hours_before_asking_again_about_a_recently_updated_story(self):
        """Once a day until 2026-12-09; Preferences can make it anything from two hours to a day."""
        assert launch_check.DEFAULT_ACTIVE_RECHECK_S == 6 * 60 * 60
        assert prefs_module.DEFAULTS[prefs_module.KEY_ACTIVE_STORY_RECHECK_S] == launch_check.DEFAULT_ACTIVE_RECHECK_S
        assert launch_check.recheck_interval_for(None, today=date(2026, 12, 9)) == 6 * 60 * 60


# ── In the window ────────────────────────────────────────────────

needs_display = pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="builds real windows (run under xvfb-run -a)")


@pytest.fixture
def window(monkeypatch):
    wx = pytest.importorskip("wx")
    from ficary.gui import MainFrame

    app = wx.GetApp() or wx.App()
    frame = MainFrame()
    values = {}

    def get(key, default=None):
        return values.get(key, default)

    def get_bool(key, default=False):
        return bool(values.get(key, prefs_module.DEFAULTS.get(key, default)))

    monkeypatch.setattr(frame.prefs, "get", get)
    monkeypatch.setattr(frame.prefs, "get_bool", get_bool)
    frame.values = values
    with frame._log_lock:
        frame._log_queue.clear()
    yield frame
    frame._clip_timer.Stop()
    frame.Destroy()
    del app


def logged(frame) -> str:
    with frame._log_lock:
        return "".join(frame._log_queue)


class RoundInProgress:
    """A round of the check that runs until it is stopped."""

    def __init__(self):
        self.began = threading.Event()
        self.cancel = None

    def __call__(self, cancel_event):
        self.cancel = cancel_event
        self.began.set()
        cancel_event.wait(10)


def checks_with_a_round_in_progress():
    """A BackgroundCheck in the middle of a round, and the round, and the thread running it."""
    from ficary.library.background_check import BackgroundCheck

    a_round = RoundInProgress()
    checks = BackgroundCheck(a_round, library_busy=lambda: False)
    runner = threading.Thread(target=checks._step, daemon=True)
    runner.start()
    assert a_round.began.wait(5)
    return checks, a_round, runner


@needs_display
class TestTheWindow:
    def started(self, frame, monkeypatch):
        from ficary.library.background_check import BackgroundCheck

        started = []
        monkeypatch.setattr(BackgroundCheck, "start", lambda checks: started.append(checks))
        frame.original_story_check()
        return started

    def test_it_starts_at_launch_when_there_is_a_library(self, window, monkeypatch, tmp_path):
        window.values[prefs_module.KEY_LIBRARY_PATH] = str(tmp_path)
        started = self.started(window, monkeypatch)
        assert started == [window._story_checks]

    def test_not_when_switched_off(self, window, monkeypatch, tmp_path):
        window.values[prefs_module.KEY_LIBRARY_PATH] = str(tmp_path)
        window.values[prefs_module.KEY_CHECK_STORIES_AT_LAUNCH] = False
        assert self.started(window, monkeypatch) == []

    def test_not_without_a_library(self, window, monkeypatch):
        assert self.started(window, monkeypatch) == []

    def test_the_window_starts_it_when_it_opens(self, monkeypatch):
        """The suite holds it back; check the window asks for it."""
        wx = pytest.importorskip("wx")
        from ficary import gui

        asked = []
        monkeypatch.setattr(gui.MainFrame, "_start_story_check_at_launch", lambda self: asked.append(True))
        app = wx.GetApp() or wx.App()
        frame = gui.MainFrame()
        try:
            assert asked == [True]
        finally:
            frame._clip_timer.Stop()
            frame.Destroy()
            del app

    # ── What a round says ──

    def a_round(self, window, monkeypatch, result, *, told=None):
        """Run one round of the window's check with ``result`` as its outcome; returns the window's "told" flag."""
        monkeypatch.setattr(launch_check, "check_for_new_chapters", lambda roots, **options: result)
        told = told or threading.Event()
        window._run_story_check(threading.Event(), told)
        return told

    def announced(self, monkeypatch):
        from ficary import announce

        said = []
        monkeypatch.setattr(announce, "announce", lambda text: said.append(text))
        return said

    def test_the_result_is_one_line(self, window, monkeypatch):
        self.a_round(window, monkeypatch, launch_check.CheckResult(asked=3, found=3, waiting=3))
        assert logged(window).strip() == launch_check.waiting_summary(3)

    def test_the_result_stays_in_the_status_bar(self, window, monkeypatch):
        """For NVDA+End, once the line in the status pane has scrolled away."""
        from ficary import activity

        self.a_round(window, monkeypatch, launch_check.CheckResult(asked=3, found=3, waiting=3))
        assert activity.current() == launch_check.waiting_summary(3)

    def test_new_chapters_are_said_by_the_screen_reader_too(self, window, monkeypatch):
        """A line in the status pane is easy to miss."""
        said = self.announced(monkeypatch)
        self.a_round(window, monkeypatch, launch_check.CheckResult(asked=3, found=3, waiting=3))
        assert said == [launch_check.waiting_summary(3)]

    def test_nothing_waiting_is_not_said(self, window, monkeypatch):
        said = self.announced(monkeypatch)
        self.a_round(window, monkeypatch, launch_check.CheckResult(asked=3, found=0, waiting=0))
        assert said == []
        assert logged(window).strip() == launch_check.waiting_summary(0)

    def test_not_said_when_announcements_are_switched_off(self, window, monkeypatch):
        said = self.announced(monkeypatch)
        window.values[prefs_module.KEY_ANNOUNCE_FINISHED] = False
        self.a_round(window, monkeypatch, launch_check.CheckResult(asked=3, found=3, waiting=3))
        assert said == []

    def test_a_check_with_nothing_to_report_says_nothing(self, window, monkeypatch):
        self.a_round(window, monkeypatch, None)
        assert logged(window) == ""

    def test_a_check_that_fails_says_nothing_in_the_status_pane(self, window, monkeypatch, caplog):
        def broken(roots, **options):
            raise RuntimeError("the index is unreadable")

        monkeypatch.setattr(launch_check, "check_for_new_chapters", broken)
        window._run_story_check(threading.Event(), threading.Event())
        assert logged(window) == ""
        assert "Checking the library for new chapters failed" in caplog.text

    def test_after_the_first_answer_a_round_speaks_up_only_when_it_finds_new_chapters(self, window, monkeypatch):
        """Rounds run every hour while Ficary is open: the same line in the status pane, and said, every hour would bury everything else."""
        said = self.announced(monkeypatch)
        told = threading.Event()
        told.set()
        self.a_round(window, monkeypatch, launch_check.CheckResult(asked=4, found=0, waiting=2), told=told)
        assert logged(window) == ""
        assert said == []
        self.a_round(window, monkeypatch, launch_check.CheckResult(asked=4, found=1, waiting=3), told=told)
        assert logged(window).strip() == launch_check.waiting_summary(3)
        assert said == [launch_check.waiting_summary(3)]

    def test_a_round_that_found_nothing_new_still_puts_its_answer_in_the_status_bar(self, window, monkeypatch):
        """Its own progress took the status bar while it asked."""
        from ficary import activity

        told = threading.Event()
        told.set()
        self.a_round(window, monkeypatch, launch_check.CheckResult(asked=4, found=0, waiting=2), told=told)
        assert activity.current() == launch_check.waiting_summary(2)

    def test_a_round_that_asked_nothing_leaves_the_status_bar_alone(self, window, monkeypatch):
        from ficary import activity

        activity.finished("Downloaded The Sample Fic.")
        told = threading.Event()
        told.set()
        self.a_round(window, monkeypatch, launch_check.CheckResult(asked=0, found=0, waiting=2), told=told)
        assert activity.current() == "Downloaded The Sample Fic."

    def test_a_round_asks_as_often_as_preferences_say(self, window, monkeypatch):
        asked_with = {}
        monkeypatch.setattr(
            launch_check, "check_for_new_chapters",
            lambda roots, **options: asked_with.update(options),
        )
        window.values[prefs_module.KEY_ACTIVE_STORY_RECHECK_S] = str(3 * 60 * 60)
        window._run_story_check(threading.Event(), threading.Event())
        assert asked_with["active_s"] == 3 * 60 * 60
        assert asked_with["may_record"] == window._story_check_may_record

    # ── The stored answer, at launch ──

    def stored(self, monkeypatch, answer):
        monkeypatch.setattr(launch_check, "stored_answer", lambda roots, **options: answer)

    def test_the_stored_answer_is_said_at_once_with_how_long_ago_it_was_checked(self, window, monkeypatch):
        from ficary import activity, gui

        said = self.announced(monkeypatch)
        monkeypatch.setattr(gui, "STORED_ANSWER_SPEECH_DELAY_S", 0)
        answer = launch_check.StoredAnswer(waiting=3, checked_at=datetime.now(timezone.utc) - timedelta(hours=5, minutes=30))
        self.stored(monkeypatch, answer)
        told = threading.Event()
        window._say_stored_answer(threading.Event(), told, time.monotonic())
        line = launch_check.stored_answer_line(answer)
        assert line.endswith("Last checked 5 hours ago.")
        assert logged(window).strip() == line
        assert activity.current() == line
        assert said == [line]
        assert told.is_set()

    def test_the_stored_answer_waits_for_the_window_to_be_read_before_it_is_said(self, window, monkeypatch):
        """The screen reader reads the window as it comes up, which would cut the answer short."""
        from ficary import gui

        said = self.announced(monkeypatch)
        self.stored(monkeypatch, launch_check.StoredAnswer(waiting=3, checked_at=datetime.now(timezone.utc)))
        waited = []

        class Cancel:
            def is_set(self):
                return False

            def wait(self, timeout=None):
                waited.append(timeout)
                return False

        window._say_stored_answer(Cancel(), threading.Event(), time.monotonic())
        assert len(waited) == 1
        assert gui.STORED_ANSWER_SPEECH_DELAY_S - 1 < waited[0] <= gui.STORED_ANSWER_SPEECH_DELAY_S
        assert len(said) == 1

    def test_a_stored_answer_of_nothing_waiting_goes_in_the_status_pane_but_is_not_said(self, window, monkeypatch):
        said = self.announced(monkeypatch)
        answer = launch_check.StoredAnswer(waiting=0, checked_at=datetime.now(timezone.utc) - timedelta(hours=2, minutes=5))
        self.stored(monkeypatch, answer)
        window._say_stored_answer(threading.Event(), threading.Event(), time.monotonic())
        assert logged(window).strip() == "No stories in your library have new chapters. Last checked 2 hours ago."
        assert said == []

    def test_the_stored_answer_goes_in_the_log_file(self, window, monkeypatch, caplog):
        """So a log can show it was said: the line at launch never reached the log file before (2026-12-09)."""
        import logging

        self.stored(monkeypatch, launch_check.StoredAnswer(waiting=0, checked_at=datetime.now(timezone.utc)))
        with caplog.at_level(logging.INFO, logger="ficary.gui"):
            window._say_stored_answer(threading.Event(), threading.Event(), time.monotonic())
        assert "As Ficary opened, from the last check: No stories in your library have new chapters. Last checked just now." in caplog.text

    def test_a_library_never_checked_waits_for_the_first_round_to_answer(self, window, monkeypatch):
        """With no answer stored, the first round gives its line whatever it found, as the check at launch always did."""
        self.stored(monkeypatch, None)
        told = threading.Event()
        window._say_stored_answer(threading.Event(), told, time.monotonic())
        assert logged(window) == ""
        assert not told.is_set()
        self.a_round(window, monkeypatch, launch_check.CheckResult(asked=3, found=0, waiting=0), told=told)
        assert logged(window).strip() == launch_check.waiting_summary(0)

    def test_after_the_stored_answer_a_first_round_with_nothing_new_says_nothing_more(self, window, monkeypatch):
        said = self.announced(monkeypatch)
        monkeypatch.setattr(launch_check, "stored_answer", lambda roots, **options: launch_check.StoredAnswer(waiting=2, checked_at=datetime.now(timezone.utc)))
        from ficary import gui

        monkeypatch.setattr(gui, "STORED_ANSWER_SPEECH_DELAY_S", 0)
        told = threading.Event()
        window._say_stored_answer(threading.Event(), told, time.monotonic())
        self.a_round(window, monkeypatch, launch_check.CheckResult(asked=18, found=0, waiting=2), told=told)
        assert len(logged(window).strip().splitlines()) == 1
        assert len(said) == 1

    def test_stopped_before_it_is_said_the_stored_answer_is_not_said(self, window, monkeypatch):
        said = self.announced(monkeypatch)
        self.stored(monkeypatch, launch_check.StoredAnswer(waiting=3, checked_at=datetime.now(timezone.utc)))
        stopped = threading.Event()
        stopped.set()
        window._say_stored_answer(stopped, threading.Event(), time.monotonic())
        assert said == []

    # ── What stops it ──

    def test_stop_ends_the_round_in_progress_and_the_next_comes_on_schedule(self, window):
        """Stop is for downloads; the checking goes on, at its usual time. Preferences switch it off."""
        from ficary.library.background_check import ROUND_EVERY_S

        before = time.time()
        checks, a_round, runner = checks_with_a_round_in_progress()
        window._story_checks = checks
        window._on_stop()
        runner.join(5)
        assert a_round.cancel.is_set()
        assert not checks.closed
        assert before + ROUND_EVERY_S <= checks.next_round_at <= time.time() + ROUND_EVERY_S

    def test_the_library_update_stops_it(self, window, monkeypatch, tmp_path):
        """It was the Library window's update; it runs from the Library menu now (2026-12-01). The next round comes once the update is over."""
        from ficary.library import jobs as library_jobs
        from ficary.library.background_check import AFTER_A_JOB_S

        # The round first: what follows stops every new thread starting.
        checks, a_round, runner = checks_with_a_round_in_progress()
        window._story_checks = checks
        monkeypatch.setattr(library_jobs.threading, "Thread", lambda *a, **k: type("NotStarted", (), {"start": lambda self: None})())
        library = window.library_jobs
        try:
            monkeypatch.setattr(library, "_library_root", lambda: tmp_path)
            started = time.time()
            library.check_updates()
            runner.join(5)
            assert a_round.cancel.is_set()
            assert not checks.closed
            assert started + AFTER_A_JOB_S <= checks.next_round_at <= time.time() + AFTER_A_JOB_S
            assert window._library_busy(), "and no round starts until it is over"
        finally:
            library._running = None

    def test_an_import_stops_it_too(self, window, monkeypatch, tmp_path):
        """One sweep of the library at a time."""
        from ficary.library import jobs as library_jobs

        checks, a_round, runner = checks_with_a_round_in_progress()
        window._story_checks = checks
        monkeypatch.setattr(library_jobs.threading, "Thread", lambda *a, **k: type("NotStarted", (), {"start": lambda self: None})())
        library = window.library_jobs
        try:
            monkeypatch.setattr(library, "_library_root", lambda: tmp_path)
            library.import_folder()
            runner.join(5)
            assert a_round.cancel.is_set()
            assert not checks.closed
        finally:
            library._running = None

    def test_a_rescan_stops_it_too(self, window, monkeypatch, tmp_path):
        from ficary.library import browser

        window.values[prefs_module.KEY_LIBRARY_PATH] = str(tmp_path)
        checks, a_round, runner = checks_with_a_round_in_progress()
        window._story_checks = checks
        monkeypatch.setattr(browser.threading, "Thread", lambda *a, **k: type("NotStarted", (), {"start": lambda self: None})())
        story_list = window.library_panel
        try:
            story_list._on_rescan(None)
            runner.join(5)
            assert a_round.cancel.is_set()
            assert not checks.closed
        finally:
            story_list._rescan_running = False

    def test_no_round_starts_beside_a_library_job_or_a_rescan(self, window):
        from ficary.library import jobs as library_jobs

        assert not window._library_busy()
        for job in (library_jobs.UPDATE, library_jobs.IMPORT, library_jobs.REORGANIZE):
            window.library_jobs._running = job
            assert window._library_busy(), job
        window.library_jobs._running = None
        window.library_panel._rescan_running = True
        try:
            assert window._library_busy()
        finally:
            window.library_panel._rescan_running = False

    def test_a_round_writes_no_answers_while_an_import_a_reorganize_or_a_rescan_runs(self, window):
        """Each writes the whole index when it ends, and fails if anything else wrote it meanwhile. An update reads the index afresh for each batch it writes."""
        from ficary.library import jobs as library_jobs

        assert window._story_check_may_record()
        window.library_jobs._running = library_jobs.UPDATE
        assert window._story_check_may_record()
        for job in (library_jobs.IMPORT, library_jobs.REORGANIZE):
            window.library_jobs._running = job
            assert not window._story_check_may_record(), job
        window.library_jobs._running = None
        window.library_panel._rescan_running = True
        try:
            assert not window._story_check_may_record()
        finally:
            window.library_panel._rescan_running = False

    def test_switching_it_off_in_preferences_ends_it_and_on_starts_it_again(self, window, monkeypatch, tmp_path):
        from ficary.library.background_check import BackgroundCheck

        started = []
        monkeypatch.setattr(BackgroundCheck, "start", lambda checks: started.append(checks))
        window.values[prefs_module.KEY_LIBRARY_PATH] = str(tmp_path)
        checks, a_round, runner = checks_with_a_round_in_progress()
        window._story_checks = checks
        window.values[prefs_module.KEY_CHECK_STORIES_AT_LAUNCH] = False
        window._story_checks_follow_the_setting()
        runner.join(5)
        assert checks.closed
        assert a_round.cancel.is_set()
        window.values[prefs_module.KEY_CHECK_STORIES_AT_LAUNCH] = True
        window._story_checks_follow_the_setting()
        assert started == [window._story_checks]
        # A round at once, without the stored answer: that is for launch.
        assert window._story_checks._before_first_round is None

    def test_preferences_leave_a_running_check_alone(self, window, monkeypatch, tmp_path):
        from ficary.library.background_check import BackgroundCheck

        started = []
        monkeypatch.setattr(BackgroundCheck, "start", lambda checks: started.append(checks))
        window.values[prefs_module.KEY_LIBRARY_PATH] = str(tmp_path)
        checks = BackgroundCheck(lambda cancel_event: None, library_busy=lambda: False)
        window._story_checks = checks
        window._story_checks_follow_the_setting()
        assert started == []
        assert window._story_checks is checks
        assert not checks.closed

    def test_closing_the_window_stops_it(self, monkeypatch):
        wx = pytest.importorskip("wx")
        from ficary.gui import MainFrame
        from ficary.library.background_check import BackgroundCheck

        app = wx.GetApp() or wx.App()
        frame = MainFrame()
        checks = BackgroundCheck(lambda cancel_event: None, library_busy=lambda: False)
        frame._story_checks = checks
        frame._clip_timer.Stop()
        frame.Destroy()
        for _ in range(3):
            wx.SafeYield()
        assert checks.closed
        del app

    def test_ended_for_good_it_never_starts_again_in_that_window(self, window, monkeypatch, tmp_path):
        from ficary.library.background_check import BackgroundCheck

        started = []
        monkeypatch.setattr(BackgroundCheck, "start", lambda checks: started.append(checks))
        window.values[prefs_module.KEY_LIBRARY_PATH] = str(tmp_path)
        window._end_story_checks()
        window.original_story_check()
        window._story_checks_follow_the_setting()
        assert started == []

    def test_ok_in_preferences_brings_the_check_into_line_with_the_setting(self, window, monkeypatch):
        asked = []
        monkeypatch.setattr(window, "_story_checks_follow_the_setting", lambda: asked.append(True))
        window.apply_preferences()
        assert asked == [True]


class TestInstallingAnUpdate:
    """The app has to end before the update helper can install. A check
    still asking FFN about its queued stories, one every few seconds,
    kept it running and the update waiting for up to two minutes
    (2026-12-01). The check runs in rounds while the window is open
    since 2026-12-09, so installing ends it for good: no round may start
    again. These call the window's methods on a stand-in, so they need
    no display."""

    def stand_in(self, gui):
        checks, a_round, runner = checks_with_a_round_in_progress()
        frame = SimpleNamespace(_story_checks=checks, _story_checks_ended=False, round=a_round, runner=runner)
        frame._end_story_checks = lambda: gui.MainFrame._end_story_checks(frame)
        return frame

    def ended_for_good(self, gui, frame) -> None:
        frame.runner.join(5)
        assert frame.round.cancel.is_set()
        assert frame._story_checks.closed
        assert frame._story_checks_ended
        # Asked to start again, it doesn't: it looks no further than that.
        gui.MainFrame._start_story_checks(frame)
        assert frame._story_checks.closed

    def test_accepting_an_update_stops_it(self, monkeypatch):
        pytest.importorskip("wx")
        from ficary import gui

        class Dialog:
            def __init__(self, *args):
                pass

            def Show(self):
                pass

        monkeypatch.setattr(gui, "_UpdateProgressDialog", Dialog)
        frame = self.stand_in(gui)
        # The download thread is not started. Only gui's own name for the
        # threading module is replaced, so no other thread is affected.
        monkeypatch.setattr(
            gui, "threading",
            SimpleNamespace(Event=threading.Event, Thread=lambda *a, **k: SimpleNamespace(start=lambda: None)),
        )
        frame._has_active_background_work = lambda: False
        frame._save_prefs = lambda: None
        frame.Disable = lambda: None
        gui.MainFrame._perform_update(frame, {"tag": "v9.9.9"})
        self.ended_for_good(gui, frame)

    def test_closing_to_install_stops_it_and_the_watchlist_poll(self, monkeypatch):
        pytest.importorskip("wx")
        from ficary import gui, self_update

        ended = []
        monkeypatch.setattr(self_update, "exit_for_helper", lambda: ended.append("exit"))
        monkeypatch.setattr(self_update, "restart", lambda: ended.append("restart"))
        polls_stopped = []
        frame = self.stand_in(gui)
        frame._save_prefs = lambda: None
        frame.prefs = SimpleNamespace(flush=lambda: None)
        frame.Hide = lambda: None
        frame._detach_log_handlers = lambda: None
        frame._watchlist_poller = SimpleNamespace(stop=lambda: polls_stopped.append(True))
        gui.MainFrame._exit_to_apply(frame, "v9.9.9")
        self.ended_for_good(gui, frame)
        assert polls_stopped == [True]
        # Windows waits on exit_for_helper; macOS restarts first (a
        # no-op here) and would never reach it for real.
        assert ended[-1] == "exit"


@needs_display
class TestPreferences:
    def dialog_values(self, values):
        class Prefs:
            def get(self, key, default=None):
                return values.get(key, default)

            def get_bool(self, key, default=False):
                return bool(values.get(key, prefs_module.DEFAULTS.get(key, default)))

            def set(self, key, value):
                values[key] = value

            def set_bool(self, key, value):
                values[key] = bool(value)

            def get_int(self, key, default=0):
                return int(values.get(key, default) or 0)

            def set_int(self, key, value):
                values[key] = int(value)

        return Prefs()

    def test_the_setting_is_on_the_general_page_and_saved(self, monkeypatch):
        wx = pytest.importorskip("wx")
        from ficary.preferences import PreferencesDialog

        app = wx.GetApp() or wx.App()
        values = {prefs_module.KEY_CHECK_STORIES_AT_LAUNCH: True}
        frame = wx.Frame(None)
        try:
            dialog = PreferencesDialog(frame, self.dialog_values(values))
            assert dialog.check_stories_ctrl.GetLabel() == "Check the library for new c&hapters while Ficary is open"
            assert dialog.check_stories_ctrl.GetValue() is True
            dialog.check_stories_ctrl.SetValue(False)
            dialog._save()
            assert values[prefs_module.KEY_CHECK_STORIES_AT_LAUNCH] is False
            dialog.Destroy()
        finally:
            frame.Destroy()
            del app

    def test_how_often_is_beside_it_and_saved(self, monkeypatch):
        wx = pytest.importorskip("wx")
        from ficary.preferences import PreferencesDialog

        app = wx.GetApp() or wx.App()
        values = {}
        frame = wx.Frame(None)
        try:
            dialog = PreferencesDialog(frame, self.dialog_values(values))
            choice = dialog.active_recheck_ctrl
            assert choice.GetName() == "Check stories updated in the last 30 days every"
            assert [choice.GetString(i) for i in range(choice.GetCount())] == ["2 hours", "3 hours", "6 hours", "12 hours", "24 hours"]
            assert choice.GetStringSelection() == "6 hours"
            choice.SetStringSelection("12 hours")
            dialog._save()
            assert values[prefs_module.KEY_ACTIVE_STORY_RECHECK_S] == str(12 * 60 * 60)
            dialog.Destroy()
            values[prefs_module.KEY_ACTIVE_STORY_RECHECK_S] = str(3 * 60 * 60)
            dialog = PreferencesDialog(frame, self.dialog_values(values))
            assert dialog.active_recheck_ctrl.GetStringSelection() == "3 hours"
            dialog.Destroy()
            # A value written by hand that isn't a choice shows the default.
            values[prefs_module.KEY_ACTIVE_STORY_RECHECK_S] = "999"
            dialog = PreferencesDialog(frame, self.dialog_values(values))
            assert dialog.active_recheck_ctrl.GetStringSelection() == "6 hours"
            dialog.Destroy()
        finally:
            frame.Destroy()
            del app

    def test_the_choices_are_the_checks_own(self):
        pytest.importorskip("wx")
        from ficary import preferences

        assert tuple(seconds for seconds, _label in preferences._ACTIVE_RECHECK_PRESETS) == launch_check.ACTIVE_RECHECK_CHOICES_S
