"""While Show adult is unticked, what goes wrong for an adult story is logged and not shown.

Matt, 2026-12-18, of a library update whose adult folder filled the status pane with eight stories that can't be checked and a refused site: "if I don't have show adult checked, the errors for them shouldn't show either. They should be logged but not shown in the status window."

An adult story is one the library counts as adult: the story list's own rule, which the story's own mark, the adult library folder and the adult sites decide. Its line when it could not be checked, is gone from its site, could not be updated, can't be checked at all or has a book that is missing or can't be read goes to the log file. So does what the site's code logs as a warning meanwhile, and a line about a whole site when every story of that site in the update is such a story. The pane gets one line saying how many there were and where they went, and its counts still include them. A story that is checked or updated without trouble is reported as ever. With Show adult ticked, nothing changes.
"""

from __future__ import annotations

import logging
import os
import threading
import time
import types
from pathlib import Path

import pytest

from ficary import cli
from ficary.jobs import DownloadJob
from ficary.logging_utils import is_problem_for_the_log_only, problems_for_the_log_only
from ficary.scraper import BaseScraper, CloudflareChallengeError, RateLimitError, StoryNotFoundError

from .test_library_update_cancel_stops_the_story import wait_until_idle
from .test_which_story_is_updating import TitledSite, plug_in, saving, stories  # noqa: F401 - saving is a fixture

needs_display = pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="builds real windows (run under xvfb-run -a)")


def update(queue, site, *, hide=(), in_status_bar=True, **job) -> tuple[list[str], list[str]]:
    """Run a library update of ``queue`` with the problems of the stories titled in ``hide`` held back. Returns the status pane's lines and the names something was held back for."""
    lines: list[str] = []
    held: list[str] = []
    cli._run_update_queue(
        queue, DownloadJob(skip_complete=False, **job), workers=1,
        skipped_count=0, label="Library update",
        progress=lines.append, cancel_event=threading.Event(),
        chapters_in_status_bar=in_status_bar,
        hide_problems_of=lambda entry: entry["title"] in hide, hidden_problems=held,
    )
    wait_until_idle(site.site_name)
    return lines, held


def logged(caplog, text: str) -> list[logging.LogRecord]:
    return [record for record in caplog.records if text in record.getMessage()]


def only_in_the_log_file(records) -> bool:
    """Marked as shown already, which the status pane's handler leaves out and the log file takes."""
    return bool(records) and all(getattr(record, "ui_already_emitted", False) for record in records)


# ── Checking ─────────────────────────────────────────────────────


class TestAStoryThatCouldNotBeChecked:
    def run(self, tmp_path, monkeypatch, answer, hide):
        site = TitledSite()
        plug_in(monkeypatch, site)
        queue = stories(tmp_path, "Quiet One", "Other One", remote=None)
        site.counts = {queue[0]["url"]: answer, queue[1]["url"]: 1}
        return update(queue, site, hide=hide)

    def test_its_line_goes_to_the_log_file_and_not_the_pane(self, tmp_path, monkeypatch, caplog):
        with caplog.at_level(logging.INFO, logger="ficary.cli"):
            lines, held = self.run(tmp_path, monkeypatch, RateLimitError("Failed after 5 retries"), {"Quiet One"})
        assert not any("Quiet One" in line or "story-1" in line for line in lines)
        said = logged(caplog, '1 of 2: "Quiet One", could not be checked: Failed after 5 retries')
        assert only_in_the_log_file(said)
        assert held == ["Quiet One"]

    def test_the_other_stories_are_reported_as_ever(self, tmp_path, monkeypatch):
        lines, _held = self.run(tmp_path, monkeypatch, RateLimitError("Failed after 5 retries"), {"Quiet One"})
        assert any(line.startswith('  2 of 2: "Other One", up to date') for line in lines)

    def test_the_count_still_includes_it_and_the_list_of_names_does_not(self, tmp_path, monkeypatch, caplog):
        """A closing line that said "0 failed" would be untrue. The names are what is held back."""
        with caplog.at_level(logging.INFO, logger="ficary.cli"):
            lines, _held = self.run(tmp_path, monkeypatch, RateLimitError("Failed after 5 retries"), {"Quiet One"})
        assert "Library update complete — 0 updated, 1 up to date, 1 failed, 0 skipped." in lines
        assert "Failed:" not in lines
        assert only_in_the_log_file(logged(caplog, "story-1.epub failed: could not be checked: Failed after 5 retries"))

    def test_a_story_gone_from_its_site_is_held_back_the_same_way(self, tmp_path, monkeypatch, caplog):
        with caplog.at_level(logging.INFO, logger="ficary.cli"):
            lines, held = self.run(tmp_path, monkeypatch, StoryNotFoundError("Story does not exist or has been removed."), {"Quiet One"})
        assert not any("Quiet One" in line for line in lines)
        assert not any(line.startswith("Not found on the site.") for line in lines)
        assert any("1 not found on the site" in line for line in lines), "counted all the same"
        assert only_in_the_log_file(logged(caplog, '"Quiet One", gone from the site'))
        assert only_in_the_log_file(logged(caplog, "story-1.epub is not on the site any more"))
        assert held == ["Quiet One"]

    def test_a_story_whose_problems_are_shown_is_listed_as_ever(self, tmp_path, monkeypatch, caplog):
        """Only the stories the caller names are held back: here it names the other one."""
        with caplog.at_level(logging.INFO, logger="ficary.cli"):
            lines, held = self.run(tmp_path, monkeypatch, RateLimitError("Failed after 5 retries"), {"Other One"})
        assert '  1 of 2: "Quiet One", could not be checked: Failed after 5 retries' in lines
        assert lines[lines.index("Failed:") + 1] == "  Quiet One"
        assert held == []
        (in_the_log,) = logged(caplog, "story-1.epub failed")
        assert not getattr(in_the_log, "ui_already_emitted", False), "shown in the pane as it always was"

    def test_a_story_checked_without_trouble_is_reported_though_its_problems_would_be_held_back(self, tmp_path, monkeypatch):
        lines, held = self.run(tmp_path, monkeypatch, 1, {"Quiet One"})
        assert any(line.startswith('  1 of 2: "Quiet One", up to date') for line in lines)
        assert held == []

    def test_an_error_of_no_expected_kind_is_held_back_too(self, tmp_path, monkeypatch, caplog):
        with caplog.at_level(logging.INFO, logger="ficary.cli"):
            lines, held = self.run(tmp_path, monkeypatch, LookupError("no posts"), {"Quiet One"})
        assert not any("Quiet One" in line or "no posts" in line for line in lines)
        assert only_in_the_log_file(logged(caplog, '"Quiet One", could not be checked: LookupError: no posts'))
        assert held == ["Quiet One"]


# ── A whole site in trouble ──────────────────────────────────────


class TestASiteThatChallengesEveryRequest:
    """Three challenges in a row and an update stops asking the site, and says so, with how many stories it skipped."""

    def run(self, tmp_path, monkeypatch, hide):
        site = TitledSite()
        plug_in(monkeypatch, site)
        titles = [f"Story {number}" for number in range(1, 6)]
        queue = stories(tmp_path, *titles, remote=None)
        site.counts = {entry["url"]: CloudflareChallengeError("the site asked for a browser check") for entry in queue}
        return update(queue, site, hide=hide), titles

    def test_what_is_said_of_the_site_is_held_back_when_all_its_stories_are(self, tmp_path, monkeypatch, caplog):
        with caplog.at_level(logging.INFO, logger="ficary.cli"):
            (lines, held), titles = self.run(tmp_path, monkeypatch, {f"Story {number}" for number in range(1, 6)})
        assert not any("Cloudflare" in line or "skipped" in line.replace("0 skipped", "") for line in lines)
        assert only_in_the_log_file(logged(caplog, "Cloudflare interactive challenge on 3 consecutive probes"))
        assert only_in_the_log_file(logged(caplog, "skipped 2 remaining probe(s) without contacting the site"))
        assert sorted(held) == titles, "the two it never asked about were not checked either"
        assert "Library update complete — 0 updated, 0 up to date, 3 failed, 0 skipped." in lines

    def test_it_is_said_when_any_of_the_sites_stories_is_shown(self, tmp_path, monkeypatch):
        (lines, held), _titles = self.run(tmp_path, monkeypatch, {"Story 1", "Story 2"})
        assert any("Cloudflare interactive challenge on 3 consecutive probes" in line for line in lines)
        assert any("skipped 2 remaining probe(s) without contacting the site" in line for line in lines)
        assert '  3 of 5: "Story 3", could not be checked: the site asked for a browser check' in lines
        assert not any("Story 1" in line or "Story 2" in line for line in lines)
        assert sorted(held) == ["Story 1", "Story 2"]


# ── Downloading ──────────────────────────────────────────────────


class TestAStoryThatCouldNotBeUpdated:
    def run(self, tmp_path, monkeypatch, error, hide):
        site = TitledSite(fail_with=error)
        plug_in(monkeypatch, site)
        return update(stories(tmp_path, "Quiet One"), site, hide=hide)

    def test_why_goes_to_the_log_file_and_not_the_pane(self, tmp_path, monkeypatch, saving, caplog):
        with caplog.at_level(logging.INFO, logger="ficary.cli"):
            lines, held = self.run(tmp_path, monkeypatch, RateLimitError("the site said no"), {"Quiet One"})
        assert not any("Could not update" in line or "the site said no" in line for line in lines)
        assert only_in_the_log_file(logged(caplog, 'Could not update "Quiet One". Rate limited: the site said no'))
        assert held == ["Quiet One"]

    def test_that_it_started_is_still_said_and_it_is_counted(self, tmp_path, monkeypatch, saving):
        """Starting to update a story is not a problem with it, and the closing count stays true."""
        lines, _held = self.run(tmp_path, monkeypatch, RateLimitError("the site said no"), {"Quiet One"})
        assert 'Updating 1 of 1: "Quiet One", 3 new chapters.' in lines
        assert "Library update complete — 0 updated, 0 up to date, 1 failed, 0 skipped." in lines
        assert "Failed:" not in lines

    def test_an_error_of_no_expected_kind_is_held_back_too(self, tmp_path, monkeypatch, saving, caplog):
        with caplog.at_level(logging.INFO, logger="ficary.cli"):
            lines, held = self.run(tmp_path, monkeypatch, LookupError("no posts"), {"Quiet One"})
        assert not any("Could not update" in line or "no posts" in line for line in lines)
        assert only_in_the_log_file(logged(caplog, 'Could not update "Quiet One": no posts'))
        assert held == ["Quiet One"]

    def test_shown_as_ever_when_it_is_not_held_back(self, tmp_path, monkeypatch, saving):
        lines, held = self.run(tmp_path, monkeypatch, RateLimitError("the site said no"), set())
        assert 'Could not update "Quiet One". Rate limited: the site said no' in lines
        assert lines[lines.index("Failed:") + 1] == "  Quiet One"
        assert held == []

    def test_a_story_updated_without_trouble_is_reported_though_its_problems_would_be_held_back(self, tmp_path, monkeypatch, saving):
        site = TitledSite()
        plug_in(monkeypatch, site)
        lines, held = update(stories(tmp_path, "Quiet One"), site, hide={"Quiet One"})
        assert 'Updated "Quiet One": 4 chapters, 3 new.' in lines
        assert held == []


# ── What the site's code logs meanwhile ──────────────────────────


class Pane(logging.Handler):
    """Takes what the status pane's handler would: it leaves out a record that is a problem for the log file only, asked as the record is logged, on the thread logging it."""

    def __init__(self):
        super().__init__(level=logging.INFO)
        self.shown: list[str] = []

    def emit(self, record):
        if not is_problem_for_the_log_only(record):
            self.shown.append(record.getMessage())


@pytest.fixture
def pane():
    handler = Pane()
    logger = logging.getLogger("ficary.scraper")
    before = logger.level
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    yield handler
    logger.removeHandler(handler)
    logger.setLevel(before)


class NoisySite(TitledSite):
    """A site whose code logs as a real site's does: a warning on a refused request, a note that it is fetching."""

    def probe_chapter_count(self, url):
        logging.getLogger("ficary.scraper").warning("Forbidden (HTTP 403) checking %s", url)
        return super().probe_chapter_count(url)

    def download(self, url, **options):
        logging.getLogger("ficary.scraper").info("Fetching %s", url)
        logging.getLogger("ficary.scraper").warning("Rate limited (HTTP 429) on %s", url)
        return super().download(url, **options)


class TestWhatTheSitesCodeLogs:
    def test_its_warnings_for_such_a_story_stay_out_of_the_pane_while_it_is_checked(self, tmp_path, monkeypatch, pane):
        site = NoisySite()
        plug_in(monkeypatch, site)
        queue = stories(tmp_path, "Quiet One", "Other One", remote=None)
        site.counts = {entry["url"]: 1 for entry in queue}
        update(queue, site, hide={"Quiet One"})
        assert pane.shown == [f"Forbidden (HTTP 403) checking {queue[1]['url']}"]

    def test_and_while_it_is_updated(self, tmp_path, monkeypatch, saving, pane):
        site = NoisySite()
        plug_in(monkeypatch, site)
        queue = stories(tmp_path, "Quiet One", "Other One")
        update(queue, site, hide={"Quiet One"})
        assert f"Rate limited (HTTP 429) on {queue[0]['url']}" not in pane.shown
        assert f"Rate limited (HTTP 429) on {queue[1]['url']}" in pane.shown
        # What it logs that is no problem is shown, as for any story.
        assert f"Fetching {queue[0]['url']}" in pane.shown

    def test_the_chapter_fetches_a_site_runs_side_by_side_are_covered(self):
        """They run on their own threads, which start with an empty context unless given a copy of the caller's."""

        class Site(BaseScraper):
            site_name = "side-by-side"

            def _fetch(self, url, session=None):
                record = logging.LogRecord("ficary.scraper", logging.WARNING, __file__, 1, "refused", None, None)
                return f"{threading.current_thread() is not caller}:{is_problem_for_the_log_only(record)}"

        caller = threading.current_thread()
        site = Site(use_cache=False, concurrency=3)
        with problems_for_the_log_only():
            held_back = site._fetch_parallel(["https://example.invalid/1", "https://example.invalid/2", "https://example.invalid/3"])
        shown = site._fetch_parallel(["https://example.invalid/4", "https://example.invalid/5"])
        assert held_back == ["True:True"] * 3
        assert shown == ["True:False"] * 2

    def test_the_block_ends_when_it_is_left_however_it_is_left(self):
        warning = logging.LogRecord("ficary.scraper", logging.WARNING, __file__, 1, "refused", None, None)
        note = logging.LogRecord("ficary.scraper", logging.INFO, __file__, 1, "fetching", None, None)
        with pytest.raises(ValueError):
            with problems_for_the_log_only():
                assert is_problem_for_the_log_only(warning)
                assert not is_problem_for_the_log_only(note), "only what is a problem is held back"
                raise ValueError("the site broke")
        assert not is_problem_for_the_log_only(warning)
        with problems_for_the_log_only(False):
            assert not is_problem_for_the_log_only(warning)

    def test_the_status_panes_handler_leaves_such_a_record_out(self, monkeypatch):
        wx = pytest.importorskip("wx")
        from ficary.gui import _WxLogHandler

        passed_on: list[str] = []
        monkeypatch.setattr(wx, "CallAfter", lambda target, message: passed_on.append(message))
        handler = _WxLogHandler(lambda message: None)
        handler.setFormatter(logging.Formatter("%(message)s"))

        def record(level, message):
            return logging.LogRecord("ficary.scraper", level, __file__, 1, message, None, None)

        handler.emit(record(logging.WARNING, "before"))
        with problems_for_the_log_only():
            handler.emit(record(logging.WARNING, "a warning meanwhile"))
            handler.emit(record(logging.ERROR, "an error meanwhile"))
            handler.emit(record(logging.INFO, "a note meanwhile"))
        handler.emit(record(logging.WARNING, "after"))
        assert passed_on == ["before", "a note meanwhile", "after"]


# ── The library's update ─────────────────────────────────────────


def a_window(story_list=None, **more):
    """The least of a main window a library update needs: its status pane's lines land in ``posted``."""
    posted: list[str] = []
    window = types.SimpleNamespace(_log_as_is=posted.append, **more)
    if story_list is not None:
        window.library_panel = story_list
    window.posted = posted
    return window


def a_library(tmp_path, adult=()):
    """A library folder of three FanFiction.net stories, 101 to 103, of which 102 and 103 can't be checked for updates: they carry an address updates can't read. Those numbered in ``adult`` are marked adult. Returns the folder."""
    from ficary.library.index import LibraryIndex
    from ficary.library.scanner import scan

    from .library_fixtures import ficary_epub

    root = tmp_path / "library"
    root.mkdir()
    for number in (101, 102, 103):
        ficary_epub(root, title=f"Story {number}", url=f"https://www.fanfiction.net/s/{number}/1/", chapters=3, story_id=number)
    scan(root)
    root = root.resolve()
    index = LibraryIndex.load()
    in_index = index.library_state(root)["stories"]
    for number in (102, 103):
        old = next(url for url in in_index if f"/s/{number}" in url)
        in_index[f"https://subscribestar.adult/creator-{number}"] = in_index.pop(old)
    for url, entry in in_index.items():
        if any(str(number) in entry["title"] for number in adult):
            entry["adult"] = True
    index.save()
    return root


class TestBooksThatCannotBeChecked:
    """The list an update ends with: eight of the nine lines in Matt's adult folder."""

    def update(self, tmp_path, monkeypatch, *, adult, hide_adult, **window):
        pytest.importorskip("wx")
        from ficary.library.jobs import LibraryJobs

        root = a_library(tmp_path, adult=adult)
        monkeypatch.setattr(cli, "_run_update_queue", lambda queue, *args, **options: 0)
        main = a_window(**window)
        LibraryJobs(main, prefs=None)._update_one_root(
            root, force=False, refetch_all=False, recheck_interval=6 * 60 * 60,
            cancel_event=threading.Event(), hide_adult=hide_adult,
        )
        return main.posted

    def test_the_adult_ones_are_counted_and_the_others_listed(self, tmp_path, monkeypatch, caplog):
        with caplog.at_level(logging.INFO, logger="ficary.library.jobs"):
            posted = self.update(tmp_path, monkeypatch, adult=(103,), hide_adult=True, _log_to_file_enabled=True)
        heading = posted.index("Can't be checked for updates:")
        assert posted[heading + 1].startswith('  "Story 102": saved from the creator\'s page')
        assert posted[heading + 2] == (
            "1 adult story can't be checked for updates. It is not listed here because "
            "Show adult is not ticked; the log file has it."
        )
        assert len(posted) == heading + 3
        assert not any("Story 103" in line for line in posted)
        assert only_in_the_log_file(logged(caplog, 'Can\'t be checked for updates: "Story 103": saved from the creator\'s page'))

    def test_with_only_adult_ones_there_is_no_heading_over_nothing(self, tmp_path, monkeypatch):
        posted = self.update(tmp_path, monkeypatch, adult=(102, 103), hide_adult=True, _log_to_file_enabled=True)
        assert "Can't be checked for updates:" not in posted
        assert posted[-1] == (
            "2 adult stories can't be checked for updates. They are not listed here because "
            "Show adult is not ticked; the log file has them."
        )

    def test_with_no_log_file_the_line_says_how_to_see_them(self, tmp_path, monkeypatch):
        """Save log to file is off unless switched on. The line must not send anyone to a file that isn't written."""
        posted = self.update(tmp_path, monkeypatch, adult=(102, 103), hide_adult=True)
        assert posted[-1] == (
            "2 adult stories can't be checked for updates. They are not listed here because "
            "Show adult is not ticked. To see them, tick Show adult on the Library tab and run the update again."
        )

    def test_with_show_adult_ticked_all_are_listed_as_ever(self, tmp_path, monkeypatch):
        posted = self.update(tmp_path, monkeypatch, adult=(102, 103), hide_adult=False)
        heading = posted.index("Can't be checked for updates:")
        assert [line.split(":")[0] for line in posted[heading + 1:]] == ['  "Story 102"', '  "Story 103"']

    def test_the_update_runner_is_told_which_stories_to_hold_back(self, tmp_path, monkeypatch):
        pytest.importorskip("wx")
        from ficary.library.jobs import LibraryJobs

        root = a_library(tmp_path, adult=(101,))
        given: dict = {}

        def run_update_queue(queue, *args, **options):
            given.update(options)
            given["hidden"] = [entry["title"] for entry in queue if options["hide_problems_of"](entry)]
            options["hidden_problems"].append("Story 101")
            return 1

        monkeypatch.setattr(cli, "_run_update_queue", run_update_queue)
        main = a_window(_log_to_file_enabled=True)
        LibraryJobs(main, prefs=None)._update_one_root(
            root, force=False, refetch_all=False, recheck_interval=0, cancel_event=threading.Event(), hide_adult=True,
        )
        assert given["hidden"] == ["Story 101"]
        assert main.posted[-1] == (
            "1 adult story had a problem in this update. It is not listed here because "
            "Show adult is not ticked; the log file has it."
        )

    def test_nothing_is_passed_while_nothing_is_hidden(self, tmp_path, monkeypatch):
        """Every other update calls the runner exactly as it did."""
        pytest.importorskip("wx")
        from ficary.library.jobs import LibraryJobs

        root = a_library(tmp_path, adult=(101,))
        given: dict = {}
        monkeypatch.setattr(cli, "_run_update_queue", lambda queue, *args, **options: given.update(options) or 0)
        LibraryJobs(a_window(), prefs=None)._update_one_root(
            root, force=False, refetch_all=False, recheck_interval=0, cancel_event=threading.Event(),
        )
        assert "hide_problems_of" not in given and "hidden_problems" not in given


class TestTheLineInTheirPlace:
    def note(self, problems, cannot_check, log_file=True):
        pytest.importorskip("wx")
        from ficary.library.jobs import adult_problems_note

        return adult_problems_note(problems, cannot_check, log_file=log_file)

    def test_both_kinds_in_one_line(self):
        assert self.note(2, 8) == (
            "2 adult stories had problems in this update and 8 adult stories can't be checked for updates. "
            "They are not listed here because Show adult is not ticked; the log file has them."
        )

    def test_one_of_each(self):
        assert self.note(1, 1) == (
            "1 adult story had a problem in this update and 1 adult story can't be checked for updates. "
            "They are not listed here because Show adult is not ticked; the log file has them."
        )

    def test_a_single_story(self):
        assert self.note(1, 0, log_file=False) == (
            "1 adult story had a problem in this update. It is not listed here because Show adult is not ticked. "
            "To see it, tick Show adult on the Library tab and run the update again."
        )

    def test_the_check_of_abandoned_stories_is_called_a_check(self):
        from ficary.library.jobs import adult_problems_note

        assert adult_problems_note(2, 0, log_file=True, run="check") == (
            "2 adult stories had problems in this check. They are not listed here because Show adult is not ticked; "
            "the log file has them."
        )
        assert adult_problems_note(0, 1, log_file=False, run="check") == (
            "1 adult story can't be checked for updates. It is not listed here because Show adult is not ticked. "
            "To see it, tick Show adult on the Library tab and run the check again."
        )


class TestABookThatIsMissing:
    """The update's own line for a story it has to leave out because its book is gone from the folder, which names the book."""

    def update(self, tmp_path, monkeypatch, *, adult, hide_adult, missing=(101,), **options):
        pytest.importorskip("wx")
        from ficary.library.jobs import LibraryJobs

        root = a_library(tmp_path, adult=adult)
        for book in root.iterdir():
            if any(f"Story {number}" in book.name for number in missing):
                book.unlink()
        monkeypatch.setattr(cli, "_run_update_queue", lambda queue, *args, **given: 0)
        main = a_window(_log_to_file_enabled=True)
        LibraryJobs(main, prefs=None)._update_one_root(
            root, force=False, refetch_all=False, recheck_interval=0,
            cancel_event=threading.Event(), hide_adult=hide_adult, **options,
        )
        return main.posted

    def test_an_adult_storys_line_goes_to_the_log_file_and_it_is_counted(self, tmp_path, monkeypatch, caplog):
        with caplog.at_level(logging.INFO, logger="ficary.library.jobs"):
            posted = self.update(tmp_path, monkeypatch, adult=(101,), hide_adult=True)
        assert not any("Story 101" in line for line in posted)
        (record,) = logged(caplog, "file missing on disk")
        assert "Story 101" in record.getMessage() and only_in_the_log_file([record])
        assert record.levelno == logging.WARNING, "the log file leaves notes out at the Warning level, and this must be in it"
        assert posted[-1] == (
            "1 adult story had a problem in this update. It is not listed here because "
            "Show adult is not ticked; the log file has it."
        )

    def test_any_other_storys_line_is_shown_as_ever(self, tmp_path, monkeypatch):
        posted = self.update(tmp_path, monkeypatch, adult=(102,), hide_adult=True)
        assert any(line.startswith("  [skip] Story 101") and line.endswith("file missing on disk") for line in posted)
        assert not any("had a problem" in line for line in posted)

    def test_and_an_adult_storys_too_while_show_adult_is_ticked(self, tmp_path, monkeypatch):
        posted = self.update(tmp_path, monkeypatch, adult=(101,), hide_adult=False)
        assert any(line.startswith("  [skip] Story 101") and line.endswith("file missing on disk") for line in posted)
        assert not any("adult stor" in line for line in posted)

    def test_download_new_chapters_says_nothing_of_it_and_counts_nothing(self, tmp_path, monkeypatch, caplog):
        """It says nothing about the stories it doesn't fetch, adult or not, so there is nothing held back to count."""
        with caplog.at_level(logging.INFO, logger="ficary.library.jobs"):
            posted = self.update(tmp_path, monkeypatch, adult=(101,), hide_adult=True, only_waiting=True)
        assert not any("Story 101" in line or "adult stor" in line for line in posted)
        assert not logged(caplog, "file missing on disk")


class TestTheCheckOfAbandonedStories:
    """It says why for each story it chose that it can't ask about, by the story's book. An adult story's line goes to the log file, and nothing left in the pane points at it."""

    def check(self, tmp_path, monkeypatch, *, adult, hide_adult, unanswered=()):
        """Check the three stories of the library as abandoned ones. Story 101 can be asked about, and its site answers with nothing new unless it is in ``unanswered``; 102 and 103 can't be checked at all."""
        pytest.importorskip("wx")
        from ficary.library.index import LibraryIndex
        from ficary.library.jobs import LibraryJobs

        root = a_library(tmp_path, adult=adult)
        chosen = {url for url, _entry in LibraryIndex.load().stories_in(root)}

        def run_update_queue(queue, args, workers, *, on_probe_complete=None, **options):
            for entry in queue:
                if entry["title"] in unanswered:
                    if "hide_problems_of" in options and options["hide_problems_of"](entry):
                        options["hidden_problems"].append(entry["title"])
                    else:
                        options["progress"](f'  1 of 1: "{entry["title"]}", could not be checked: timed out')
                else:
                    on_probe_complete(entry["url"], entry["local"])
            return 0

        monkeypatch.setattr(cli, "_run_update_queue", run_update_queue)
        main = a_window(_log_to_file_enabled=True)
        LibraryJobs(main, prefs=None)._update_one_root(
            root, force=False, refetch_all=False, recheck_interval=0,
            cancel_event=threading.Event(), abandoned_urls=chosen, hide_adult=hide_adult,
        )
        return main.posted

    def test_an_adult_storys_line_goes_to_the_log_file(self, tmp_path, monkeypatch, caplog):
        with caplog.at_level(logging.INFO, logger="ficary.library.jobs"):
            posted = self.check(tmp_path, monkeypatch, adult=(103,), hide_adult=True)
        assert any(line.startswith("  [skip] Story 102") for line in posted)
        assert not any("Story 103" in line for line in posted)
        (record,) = [record for record in caplog.records if record.getMessage().startswith("[skip] Story 103")]
        assert only_in_the_log_file([record])
        assert "1 to check; 2 can't be checked, so they stay abandoned." in posted, "no '(said above)': one of the two lines is not above"
        assert posted[-1] == (
            "1 adult story had a problem in this check. It is not listed here because "
            "Show adult is not ticked; the log file has it."
        )

    def test_with_show_adult_ticked_every_line_is_shown_and_pointed_at(self, tmp_path, monkeypatch):
        posted = self.check(tmp_path, monkeypatch, adult=(103,), hide_adult=False)
        assert any(line.startswith("  [skip] Story 102") for line in posted)
        assert any(line.startswith("  [skip] Story 103") for line in posted)
        assert "1 to check; 2 can't be checked (said above), so they stay abandoned." in posted
        assert not any("adult stor" in line for line in posted)

    def test_a_story_that_got_no_answer_is_not_pointed_at_when_its_line_was_held_back(self, tmp_path, monkeypatch):
        posted = self.check(tmp_path, monkeypatch, adult=(101,), hide_adult=True, unanswered={"Story 101"})
        assert "1 couldn't be checked this time, so it stays abandoned." in posted
        assert not any("Story 101" in line for line in posted)
        assert posted[-1].startswith("1 adult story had a problem in this check.")

    def test_and_is_pointed_at_when_its_line_is_there(self, tmp_path, monkeypatch):
        posted = self.check(tmp_path, monkeypatch, adult=(), hide_adult=True, unanswered={"Story 101"})
        assert '  1 of 1: "Story 101", could not be checked: timed out' in posted
        assert "1 couldn't be checked this time (its line above says why), so it stays abandoned." in posted


class TestWhereTheLineSendsYou:
    """"The log file has them" is said only when it does."""

    def jobs(self, **window):
        pytest.importorskip("wx")
        from ficary.library.jobs import LibraryJobs

        return LibraryJobs(a_window(**window), prefs=None)

    def test_not_while_save_log_to_file_is_off(self):
        assert not self.jobs()._log_file_takes(logging.WARNING)
        assert not self.jobs(_log_to_file_enabled=False)._log_file_takes(logging.WARNING)

    def test_not_while_the_log_level_leaves_warnings_out(self):
        """Log level Error: the file is written, and these lines are not in it."""
        jobs = self.jobs(_log_to_file_enabled=True)
        own = logging.getLogger("ficary.library.jobs")
        before = own.level
        try:
            own.setLevel(logging.ERROR)
            assert not jobs._log_file_takes(logging.WARNING)
            assert jobs._log_file_takes(logging.ERROR)
            own.setLevel(logging.INFO)
            assert jobs._log_file_takes(logging.WARNING)
        finally:
            own.setLevel(before)


class TestWhichStoriesAreAdult:
    """The story list's own rule (``story_is_adult``), so the pane hides what the list hides."""

    def jobs(self, story_list, adult_folder: Path | None = None):
        pytest.importorskip("wx")
        from ficary import prefs as prefs_module
        from ficary.library.jobs import LibraryJobs

        settings = {prefs_module.KEY_LIBRARY_ADULT_PATH: str(adult_folder) if adult_folder else ""}
        return LibraryJobs(a_window(story_list), prefs=types.SimpleNamespace(get=lambda key, default=None: settings.get(key, default)))

    def hiding(self, hides: bool = True):
        return types.SimpleNamespace(hides_adult=lambda: hides)

    def mark(self, root, marks: dict):
        from ficary.library.index import LibraryIndex

        index = LibraryIndex.load()
        for _url, entry in index.stories_in(root):
            for title, fields in marks.items():
                if entry["title"] == title:
                    entry.update(fields)
        index.save()

    def titles(self, root, urls):
        from ficary.library.index import LibraryIndex

        return sorted(entry["title"] for url, entry in LibraryIndex.load().stories_in(root) if url in urls)

    def test_a_story_marked_adult_and_a_story_from_an_adult_site(self, tmp_path):
        root = a_library(tmp_path)
        self.mark(root, {"Story 101": {"adult": True}, "Story 102": {"adapter": "literotica"}})
        hidden = self.jobs(self.hiding()).hidden_adult_stories([root])
        assert self.titles(root, hidden) == ["Story 101", "Story 102"]

    def test_every_story_in_the_adult_library_folder_but_one_marked_not_adult(self, tmp_path):
        root = a_library(tmp_path)
        self.mark(root, {"Story 103": {"adult": False}})
        hidden = self.jobs(self.hiding(), adult_folder=root).hidden_adult_stories([root])
        assert self.titles(root, hidden) == ["Story 101", "Story 102"]

    def test_none_while_show_adult_is_ticked(self, tmp_path):
        root = a_library(tmp_path, adult=(101, 102, 103))
        assert self.jobs(self.hiding(False)).hidden_adult_stories([root]) == set()

    def test_none_for_a_window_with_no_story_list(self, tmp_path):
        root = a_library(tmp_path, adult=(101, 102, 103))
        assert self.jobs(None).hidden_adult_stories([root]) == set()

    def test_none_when_the_story_list_cannot_say(self, tmp_path):
        def broken():
            raise RuntimeError("wrapped C/C++ object of type LibraryPanel has been deleted")

        root = a_library(tmp_path, adult=(101,))
        assert self.jobs(types.SimpleNamespace(hides_adult=broken)).hidden_adult_stories([root]) == set()


class TestAnUpdateThatStops:
    def failed(self, tmp_path, *, hide_adult, in_adult_folder, log_file=True, what="Update failed", **more):
        pytest.importorskip("wx")
        from ficary import prefs as prefs_module
        from ficary.library.jobs import LibraryJobs

        adult = tmp_path / "adult"
        adult.mkdir()
        settings = {prefs_module.KEY_LIBRARY_ADULT_PATH: str(adult)}
        main = a_window(_log_to_file_enabled=log_file)
        jobs = LibraryJobs(main, prefs=types.SimpleNamespace(get=lambda key, default=None: settings.get(key, default)))
        root = adult if in_adult_folder else tmp_path
        jobs._say_the_update_failed(what, OSError("could not open themousepad's story"), root=root, hide_adult=hide_adult, **more)
        return main.posted

    def test_in_the_adult_folder_the_reason_goes_to_the_log_file(self, tmp_path, caplog):
        """The update did fail, and that is said. Why names what is hidden."""
        with caplog.at_level(logging.ERROR, logger="ficary.library.jobs"):
            posted = self.failed(tmp_path, hide_adult=True, in_adult_folder=True)
        assert posted == [
            "Update failed in the adult library folder. The reason is not shown here because "
            "Show adult is not ticked; the log file has it."
        ]
        assert only_in_the_log_file(logged(caplog, "Update failed: could not open themousepad's story"))

    def test_and_with_no_log_file_the_line_says_how_to_see_it(self, tmp_path):
        assert self.failed(tmp_path, hide_adult=True, in_adult_folder=True, log_file=False) == [
            "Update failed in the adult library folder. The reason is not shown here because "
            "Show adult is not ticked. To see it, tick Show adult on the Library tab and run the update again."
        ]

    def test_a_check_of_abandoned_stories_is_called_a_check(self, tmp_path):
        said = self.failed(
            tmp_path, hide_adult=True, in_adult_folder=True, log_file=False,
            what="Check of abandoned stories failed", run="check",
        )
        assert said == [
            "Check of abandoned stories failed in the adult library folder. The reason is not shown here because "
            "Show adult is not ticked. To see it, tick Show adult on the Library tab and run the check again."
        ]

    def test_in_the_main_folder_the_reason_is_shown(self, tmp_path):
        assert self.failed(tmp_path, hide_adult=True, in_adult_folder=False) == ["Update failed: could not open themousepad's story"]

    def test_with_show_adult_ticked_the_reason_is_shown(self, tmp_path):
        assert self.failed(tmp_path, hide_adult=False, in_adult_folder=True) == ["Update failed: could not open themousepad's story"]


# ── The check for new chapters while Ficary is open ──────────────


def test_the_check_for_new_chapters_passes_the_choice_on_to_the_update_runner(tmp_path):
    """It asks the sites on its own, every hour, and what their code logs as a warning for an adult story is held back as in an update."""
    from ficary.library import launch_check

    root = a_library(tmp_path)
    given: dict = {}

    def run(queue, args, workers, **options):
        given.update(options)
        given["asked"] = [entry["title"] for entry in queue]

    def hide(entry):
        return True

    launch_check.check_for_new_chapters([root], cancel_event=threading.Event(), run_update_queue=run, hide_problems_of=hide)
    assert given["asked"] == ["Story 101"]
    assert given["hide_problems_of"] is hide
    given.clear()
    launch_check.check_for_new_chapters([root], cancel_event=threading.Event(), run_update_queue=run)
    assert given["asked"] == ["Story 101"]
    assert "hide_problems_of" not in given, "every other check calls the runner exactly as it did"


# ── In the window ────────────────────────────────────────────────


@needs_display
class TestInTheWindow:
    @pytest.fixture
    def main(self, wx_app, monkeypatch):
        import wx

        from ficary import gui

        frame = gui.MainFrame()
        frame.said = []
        monkeypatch.setattr(frame, "_log", frame.said.append)
        monkeypatch.setattr(frame, "_log_as_is", frame.said.append)
        monkeypatch.setattr("ficary.announce.announce", lambda text: None)
        monkeypatch.setattr(wx, "MessageBox", lambda message, *args, **kwargs: pytest.fail(f"a box popped up: {message}"))
        yield frame
        frame.library_jobs._running = None
        frame._clip_timer.Stop()
        frame.Destroy()
        for _ in range(3):
            wx.Yield()

    def wait_for_the_job(self, main, seconds: float = 15.0) -> None:
        import wx

        deadline = time.monotonic() + seconds
        while main.library_jobs.running is not None:
            assert time.monotonic() < deadline, f"the library job was still running after {seconds} seconds"
            wx.Yield()
            time.sleep(0.02)
        for _ in range(3):
            wx.Yield()

    def test_the_story_list_says_whether_it_hides_adult_stories(self, main):
        """Asked from an update's own thread, which may not read the tick box."""
        import wx

        panel = main.library_panel
        assert panel.hides_adult(), "Show adult starts unticked unless Preferences is told to remember it"
        panel.set_show_adult(True)
        assert not panel.hides_adult()
        # Unticked as a person does it, so the tick box tells the list.
        panel.adult_chk.SetValue(False)
        event = wx.CommandEvent(wx.wxEVT_CHECKBOX, panel.adult_chk.GetId())
        event.SetEventObject(panel.adult_chk)
        event.SetInt(0)
        panel.adult_chk.GetEventHandler().ProcessEvent(event)
        assert panel.hides_adult()

    def test_a_tick_remembered_from_the_last_session_counts_from_the_start(self, wx_app, monkeypatch, tmp_path):
        """Preferences can keep the Show adult tick between sessions. The list then starts with the adult stories shown, and says so before anyone touches the tick box; Reset Story List Sort and Filters hides them again."""
        import wx

        from ficary import prefs as prefs_module
        from ficary.library.browser import LibraryBrowserFrame

        from .test_library_list_filters import _a_library, _MemoryPrefs

        _a_library(monkeypatch, tmp_path)
        frame = LibraryBrowserFrame(wx.Frame(None), _MemoryPrefs({
            prefs_module.KEY_LIBRARY_REMEMBER_SHOW_ADULT: True,
            prefs_module.KEY_LIBRARY_LIST_SHOW_ADULT: True,
        }))
        try:
            assert frame.panel.adult_chk.GetValue()
            assert not frame.panel.hides_adult()
            frame.panel.reset_view()
            assert frame.panel.hides_adult()
        finally:
            parent = frame.GetParent()
            frame.Destroy()
            parent.Destroy()

    def run_an_update(self, main, monkeypatch, tmp_path, *, show_adult):
        """A library update of one folder whose "Story 101" is marked adult and can't be checked, with the update runner stood in for: it reports that story as failed, to whoever it was told holds its problems back."""
        from ficary import prefs as prefs_module

        root = a_library(tmp_path, adult=(101, 102, 103))
        main.prefs.set(prefs_module.KEY_LIBRARY_PATH, str(root))
        main._refresh_library_panel()
        main.library_panel.set_show_adult(show_adult)
        given: dict = {}

        def run_update_queue(queue, args, workers, *, progress, **options):
            given.update(options)
            for entry in queue:
                line = f'  1 of 1: "{entry["title"]}", could not be checked: the site said no'
                if "hide_problems_of" in options and options["hide_problems_of"](entry):
                    options["hidden_problems"].append(entry["title"])
                else:
                    progress(line)
            return 1

        monkeypatch.setattr(cli, "_run_update_queue", run_update_queue)
        assert main.library_jobs.check_updates(force=True)
        self.wait_for_the_job(main)
        return given

    def test_an_update_holds_the_adult_stories_problems_back_while_show_adult_is_unticked(self, main, monkeypatch, tmp_path):
        self.run_an_update(main, monkeypatch, tmp_path, show_adult=False)
        said = "\n".join(main.said)
        assert "Story 101" not in said and "Story 102" not in said and "Story 103" not in said
        assert "1 adult story had a problem in this update and 2 adult stories can't be checked for updates." in said

    def test_and_shows_them_while_it_is_ticked(self, main, monkeypatch, tmp_path):
        given = self.run_an_update(main, monkeypatch, tmp_path, show_adult=True)
        said = "\n".join(main.said)
        assert '"Story 101", could not be checked: the site said no' in said
        assert "Can't be checked for updates:" in said and '"Story 102"' in said and '"Story 103"' in said
        assert "adult stor" not in said
        assert "hide_problems_of" not in given

    def test_an_update_that_stops_on_an_error_says_so_and_ends(self, main, monkeypatch, tmp_path, caplog):
        """Matt's log ended with the pane's "Update failed" line and nothing in the log file."""
        from ficary import prefs as prefs_module

        root = a_library(tmp_path)
        main.prefs.set(prefs_module.KEY_LIBRARY_PATH, str(root))

        def broken(root, **options):
            raise RuntimeError("the index is locked")

        monkeypatch.setattr(main.library_jobs, "_update_one_root", broken)
        with caplog.at_level(logging.ERROR, logger="ficary.library.jobs"):
            assert main.library_jobs.check_updates()
            self.wait_for_the_job(main)
        assert "Update failed: the index is locked" in main.said
        (record,) = logged(caplog, "Update failed: the index is locked")
        assert record.exc_info[0] is RuntimeError

    def test_so_does_a_check_of_abandoned_stories(self, main, monkeypatch, tmp_path, caplog):
        from ficary import prefs as prefs_module
        from ficary.library.abandoned import mark_abandoned_urls
        from ficary.library.index import LibraryIndex

        root = a_library(tmp_path)
        index = LibraryIndex.load()
        assert mark_abandoned_urls(index, [url for url, _entry in index.stories_in(root)], roots=[root]).newly_marked
        index.save()
        main.prefs.set(prefs_module.KEY_LIBRARY_PATH, str(root))

        def broken(root, **options):
            raise RuntimeError("the index is locked")

        monkeypatch.setattr(main.library_jobs, "_update_one_root", broken)
        with caplog.at_level(logging.ERROR, logger="ficary.library.jobs"):
            assert main.library_jobs.check_abandoned(None)
            self.wait_for_the_job(main)
        assert "Check of abandoned stories failed: the index is locked" in main.said
        (record,) = logged(caplog, "Check of abandoned stories failed: the index is locked")
        assert record.exc_info[0] is RuntimeError
