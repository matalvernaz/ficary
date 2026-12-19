"""Library > Check Abandoned Stories for Updates, and the sweep that fills the abandoned list.

Matt (2026-12-17): a story goes on the abandoned list once it hasn't updated on its site for longer than the Library setting, and update checks skip it from then on; a separate check asks the sites about the abandoned stories, as far back as he chooses, and takes the ones with new chapters off the list.
"""

from __future__ import annotations

import os
import threading
import time
from datetime import date, timedelta
from pathlib import Path

import pytest

wx = pytest.importorskip("wx")

if not os.environ.get("DISPLAY"):
    pytest.skip("builds real windows (run under xvfb-run -a)", allow_module_level=True)

from ficary import cli  # noqa: E402
from ficary import prefs as prefs_module  # noqa: E402
from ficary.library import jobs as library_jobs  # noqa: E402
from ficary.library import launch_check  # noqa: E402
from ficary.library.abandoned import mark_abandoned  # noqa: E402
from ficary.library.index import LibraryIndex  # noqa: E402
from ficary.library.scanner import scan  # noqa: E402

from .library_fixtures import ficary_epub  # noqa: E402
from .test_no_library_window import main, pump  # noqa: E402, F401 - main is a fixture


def _days_ago(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


def _library(main, tmp_path: Path) -> dict[str, str]:
    """A library of three unfinished stories: "Gone Quiet", last updated
    about two and a half years ago, and "Long Gone", twenty years ago, both
    on the abandoned list; and "Still Going", updated last week. Returns
    each title's address."""
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(lib, title="Gone Quiet", url="https://www.fanfiction.net/s/301/1/", story_id=301, chapters=3)
    ficary_epub(lib, title="Long Gone", url="https://www.fanfiction.net/s/302/1/", story_id=302, chapters=3)
    ficary_epub(lib, title="Still Going", url="https://www.fanfiction.net/s/303/1/", story_id=303, chapters=3)
    scan(lib, abandoned_after_days=0)
    index = LibraryIndex.load()
    updated = {"Gone Quiet": _days_ago(900), "Long Gone": _days_ago(7300), "Still Going": _days_ago(7)}
    urls = {}
    for url, entry in index.stories_in(lib):
        entry["story_updated"] = updated[entry["title"]]
        urls[entry["title"]] = url
    assert mark_abandoned(index, lib, days=730).newly_marked_count == 2
    index.save()
    main.prefs.set(prefs_module.KEY_LIBRARY_PATH, str(lib))
    main.lib = lib
    return urls


def _entries(main) -> dict[str, dict]:
    return {entry["title"]: entry for _url, entry in LibraryIndex.load().stories_in(main.lib)}


def _wait_for_the_job(main, seconds: float = 15.0) -> None:
    deadline = time.monotonic() + seconds
    while main.library_jobs.running is not None:
        if time.monotonic() > deadline:
            raise AssertionError(f"the library job was still running after {seconds} seconds")
        pump(3)
        time.sleep(0.02)
    pump(3)


def _run_check(main, monkeypatch, within_years, *, new_chapters_for=(), unanswered=(), book_count=None, stop=False):
    """Run the check of abandoned stories with the sites stood in for:
    the stories titled in ``new_chapters_for`` answer with two more
    chapters, those in ``unanswered`` don't answer (a timeout), the
    others answer with what the file has. ``book_count`` maps titles to
    the chapter count the runner's probe finds in the book, which it
    puts in the entry as the real runner does after matching chapters.
    Returns the titles asked about and the options the update runner was
    given."""
    asked: list[str] = []
    given: dict = {}

    def run_update_queue(queue, args, workers, *, on_probe_complete=None, cancel_event=None, **options):
        given.update(options)
        for entry in queue:
            asked.append(entry["title"])
            if "remote" in entry:
                # Known already: downloaded without asking the site.
                continue
            if entry["title"] in unanswered:
                continue
            if book_count and entry["title"] in book_count:
                entry["local"] = book_count[entry["title"]]
            more = 2 if entry["title"] in new_chapters_for else 0
            on_probe_complete(entry["url"], entry["local"] + more)
        if stop:
            cancel_event.set()

    monkeypatch.setattr(cli, "_run_update_queue", run_update_queue)
    started = main.library_jobs.check_abandoned(within_years)
    if started:
        _wait_for_the_job(main)
    return started, sorted(asked), given


def _said(main) -> str:
    return "\n".join(main.said + main.replied)


# What it asks about

def test_it_asks_about_the_abandoned_stories_only(main, monkeypatch, tmp_path):
    _library(main, tmp_path)

    started, asked, given = _run_check(main, monkeypatch, None)

    assert started
    assert asked == ["Gone Quiet", "Long Gone"]
    assert given["label"] == library_jobs.ABANDONED_CHECK_LABEL
    assert "Checking 2 abandoned stories for new chapters..." in main.said


def test_it_asks_only_about_those_that_last_updated_within_the_years_chosen(main, monkeypatch, tmp_path):
    _library(main, tmp_path)

    started, asked, _given = _run_check(main, monkeypatch, 3)

    assert started
    assert asked == ["Gone Quiet"]
    assert "Checking 1 abandoned story that last updated within 3 years for new chapters..." in main.said


def test_with_none_to_check_it_says_so_and_starts_nothing(main, monkeypatch, tmp_path):
    urls = _library(main, tmp_path)
    index = LibraryIndex.load()
    index.lookup_by_url(main.lib, urls["Gone Quiet"])["story_updated"] = _days_ago(5000)
    index.save()

    started, asked, _given = _run_check(main, monkeypatch, 3)

    assert not started
    assert asked == []
    assert "There are no abandoned stories that last updated within 3 years, so nothing was checked." in main.replied


# What it does with what it finds

def test_a_story_with_new_chapters_comes_off_the_list_and_is_named(main, monkeypatch, tmp_path):
    _library(main, tmp_path)

    _run_check(main, monkeypatch, None, new_chapters_for={"Gone Quiet"})

    entries = _entries(main)
    assert not entries["Gone Quiet"].get("abandoned_at")
    assert entries["Long Gone"].get("abandoned_at")
    assert "Back in progress, with new chapters: “Gone Quiet”." in main.said


def test_a_story_the_check_brought_back_is_not_kept_off_the_list_for_good(main, monkeypatch, tmp_path):
    """Only a revive by hand sticks: a story the check found new chapters
    for may go back on the list after another long silence."""
    _library(main, tmp_path)

    _run_check(main, monkeypatch, None, new_chapters_for={"Gone Quiet"})

    assert not _entries(main)["Gone Quiet"].get("revived_at")


def test_several_found_are_counted_and_named(main, monkeypatch, tmp_path):
    _library(main, tmp_path)

    _run_check(main, monkeypatch, None, new_chapters_for={"Gone Quiet", "Long Gone"})

    assert "Back in progress, with new chapters (2): “Gone Quiet”, “Long Gone”." in main.said


def test_a_story_already_known_to_have_new_chapters_counts_as_found(main, monkeypatch, tmp_path):
    """The update runner downloads such a story without asking its site
    again, so no answer about it ever comes back."""
    urls = _library(main, tmp_path)
    index = LibraryIndex.load()
    entry = index.lookup_by_url(main.lib, urls["Gone Quiet"])
    entry["remote_chapter_count"] = entry["chapter_count"] + 1
    index.save()

    _run_check(main, monkeypatch, None)

    assert not _entries(main)["Gone Quiet"].get("abandoned_at")
    assert "Back in progress, with new chapters: “Gone Quiet”." in main.said


def test_a_story_whose_download_found_nothing_new_after_all_stays_abandoned(main, monkeypatch, tmp_path):
    """The count that said new chapters can be wrong (a Royal Road author
    took them down). The download then finds nothing new and reports the
    story checked with no count, and the story stays on the list (the
    review panel, 2026-12-17)."""
    urls = _library(main, tmp_path)
    index = LibraryIndex.load()
    entry = index.lookup_by_url(main.lib, urls["Gone Quiet"])
    entry["remote_chapter_count"] = entry["chapter_count"] + 1
    index.save()
    real_run = cli._run_update_queue

    def download_finds_nothing_new(queue, *args, on_probe_complete=None, **options):
        for queued in queue:
            if queued["title"] == "Gone Quiet":
                # As the runner's download does when nothing is new.
                on_probe_complete(queued["url"], None)
            else:
                on_probe_complete(queued["url"], queued["local"])

    monkeypatch.setattr(cli, "_run_update_queue", download_finds_nothing_new)
    assert main.library_jobs.check_abandoned(None)
    _wait_for_the_job(main)
    monkeypatch.setattr(cli, "_run_update_queue", real_run)

    assert _entries(main)["Gone Quiet"].get("abandoned_at")
    assert "Back in progress" not in _said(main)
    assert "None of them had new chapters, so they all stay abandoned." in main.said


def test_with_nothing_new_they_all_stay_abandoned(main, monkeypatch, tmp_path):
    _library(main, tmp_path)

    _run_check(main, monkeypatch, None)

    entries = _entries(main)
    assert entries["Gone Quiet"].get("abandoned_at")
    assert entries["Long Gone"].get("abandoned_at")
    assert "None of them had new chapters, so they all stay abandoned." in main.said


def test_new_chapters_are_counted_from_the_book_as_the_probe_read_it(main, monkeypatch, tmp_path):
    """Matching the book's chapters with the site's can find more in the
    book than the index said. The site having that many is nothing new,
    and the story stays abandoned (the review panel, 2026-12-17)."""
    _library(main, tmp_path)

    _run_check(main, monkeypatch, None, book_count={"Gone Quiet": 5})

    assert _entries(main)["Gone Quiet"].get("abandoned_at")
    assert "None of them had new chapters, so they all stay abandoned." in main.said


def test_a_story_whose_site_did_not_answer_is_not_said_to_have_nothing_new(main, monkeypatch, tmp_path):
    _library(main, tmp_path)

    _run_check(main, monkeypatch, None, unanswered={"Long Gone"})

    assert "1 couldn't be checked this time (its line above says why), so it stays abandoned." in main.said
    assert "The 1 that answered had no new chapters, so it stays abandoned." in main.said
    assert "None of them had new chapters" not in _said(main)


def test_when_no_site_answered_nothing_is_said_about_new_chapters(main, monkeypatch, tmp_path):
    _library(main, tmp_path)

    _run_check(main, monkeypatch, None, unanswered={"Gone Quiet", "Long Gone"})

    assert "2 couldn't be checked this time (their lines above say why), so they stay abandoned." in main.said
    assert "had new chapters" not in _said(main)


def test_a_story_whose_own_status_says_abandoned_is_asked_about_too(main, monkeypatch, tmp_path):
    """Updates skip a story whose site says it is abandoned or finished,
    but one on the abandoned list was chosen for the check all the same."""
    from ficary.library.abandoned import mark_abandoned_urls

    _library(main, tmp_path)
    ficary_epub(main.lib, title="Says Abandoned", url="https://www.fanfiction.net/s/304/1/", story_id=304, status="Abandoned")
    scan(main.lib, abandoned_after_days=0)
    index = LibraryIndex.load()
    assert mark_abandoned_urls(index, ["https://www.fanfiction.net/s/304"], roots=[main.lib.resolve()]).newly_marked
    index.save()

    _started, asked, _given = _run_check(main, monkeypatch, None)

    assert asked == ["Gone Quiet", "Long Gone", "Says Abandoned"]


def test_a_chosen_story_that_cannot_be_asked_about_is_said_with_why(main, monkeypatch, tmp_path):
    _library(main, tmp_path)
    # One it chose, and one it didn't, whose skip line isn't its business.
    for path in main.lib.iterdir():
        if path.name.startswith(("Long Gone", "Still Going")):
            path.unlink()

    _started, asked, _given = _run_check(main, monkeypatch, None)

    assert asked == ["Gone Quiet"]
    assert any(line.startswith("  [skip] Long Gone") and "file missing" in line for line in main.said)
    assert "1 to check; 1 can't be checked (said above), so it stays abandoned." in main.said
    # Nothing about the stories it didn't choose.
    assert not any("Still Going" in line for line in main.said)


def test_one_story_with_nothing_new_is_spoken_of_as_one(main, monkeypatch, tmp_path):
    _library(main, tmp_path)

    _run_check(main, monkeypatch, 3)

    assert "Checking 1 abandoned story that last updated within 3 years for new chapters..." in main.said
    assert "1 to check." in main.said
    assert "It had no new chapters, so it stays abandoned." in main.said


def test_a_stopped_check_does_not_say_none_had_new_chapters(main, monkeypatch, tmp_path):
    """It didn't finish asking: the closing line says it was stopped."""
    _library(main, tmp_path)

    _run_check(main, monkeypatch, None, stop=True)

    assert "None of them had new chapters" not in _said(main)


def test_its_closing_line_is_kept_for_the_end_like_an_update(main):
    main.library_jobs._update_summaries = []

    main.library_jobs._post_update_line(f"{library_jobs.ABANDONED_CHECK_LABEL} complete — 2 checked, 1 updated.")

    assert main.library_jobs._update_summaries == [f"{library_jobs.ABANDONED_CHECK_LABEL} complete — 2 checked, 1 updated."]


# The sweep

def _one_quiet_story(main, tmp_path: Path) -> Path:
    """A library of one unfinished story, last updated on its site five
    years ago and not on the abandoned list yet."""
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(lib, title="Quiet One", url="https://www.fanfiction.net/s/401/1/", story_id=401)
    scan(lib, abandoned_after_days=0)
    index = LibraryIndex.load()
    for _url, entry in index.stories_in(lib):
        entry["story_updated"] = _days_ago(5 * 365)
    index.save()
    main.prefs.set(prefs_module.KEY_LIBRARY_PATH, str(lib))
    main.lib = lib
    return lib


def test_the_sweep_marks_says_and_reloads_the_story_list(main, monkeypatch, tmp_path):
    lib = _one_quiet_story(main, tmp_path)
    refreshed = []
    monkeypatch.setattr(main, "_refresh_library_panel", lambda **options: refreshed.append(options))
    main.prefs.set(prefs_module.KEY_LIBRARY_ABANDONED_AFTER_DAYS, "730")

    main.library_jobs._mark_quiet_stories([lib])
    pump(3)

    assert _entries(main)["Quiet One"].get("abandoned_at")
    assert any(line.startswith("Marked “Quiet One” abandoned: no update on its site in over 2 years.") for line in main.said)
    assert refreshed


def test_the_sweep_does_nothing_with_the_setting_off(main, tmp_path):
    lib = _one_quiet_story(main, tmp_path)
    main.prefs.set(prefs_module.KEY_LIBRARY_ABANDONED_AFTER_DAYS, "0")

    main.library_jobs._mark_quiet_stories([lib])
    pump(3)

    assert not _entries(main)["Quiet One"].get("abandoned_at")
    assert main.said == []


def _sweeps_and_updates(main, monkeypatch) -> list[str]:
    """What the library jobs do, in order, with the update itself stood in for."""
    done: list[str] = []
    monkeypatch.setattr(main.library_jobs, "_mark_quiet_stories", lambda roots: done.append("sweep"))
    monkeypatch.setattr(main.library_jobs, "_update_one_root", lambda root, **options: done.append("update"))
    return done


def test_an_update_sweeps_before_it_asks_the_sites(main, monkeypatch, tmp_path):
    _one_quiet_story(main, tmp_path)
    done = _sweeps_and_updates(main, monkeypatch)

    assert main.library_jobs.check_updates()
    _wait_for_the_job(main)

    assert done == ["sweep", "update"]


def test_download_new_chapters_does_not_sweep(main, monkeypatch, tmp_path):
    """It asks no site about anything, so there is nothing to save it."""
    _one_quiet_story(main, tmp_path)
    done = _sweeps_and_updates(main, monkeypatch)

    assert main.library_jobs.download_new_chapters()
    _wait_for_the_job(main)

    assert done == ["update"]


def test_each_round_of_the_check_for_new_chapters_sweeps_first(main, monkeypatch, tmp_path):
    """So the round doesn't ask about stories that have just gone quiet for too long."""
    lib = _one_quiet_story(main, tmp_path)
    done: list = []
    monkeypatch.setattr(main.library_jobs, "_mark_quiet_stories", lambda roots: done.append(("sweep", roots)))
    monkeypatch.setattr(launch_check, "check_for_new_chapters", lambda roots, **options: done.append(("check", roots)))

    main._run_story_check(threading.Event(), threading.Event())

    assert done == [("sweep", [lib]), ("check", [lib])]


def test_a_round_does_not_sweep_while_a_library_job_runs(main, monkeypatch, tmp_path):
    """An update swept as it started, and saves what it checks as it
    goes: a sweep saving in between would make those saves fail (the
    review panel, 2026-12-17)."""
    _one_quiet_story(main, tmp_path)
    done: list = []
    monkeypatch.setattr(main.library_jobs, "_mark_quiet_stories", lambda roots: done.append("sweep"))
    monkeypatch.setattr(launch_check, "check_for_new_chapters", lambda roots, **options: done.append("check"))
    monkeypatch.setattr(main.library_jobs, "_running", library_jobs.UPDATE)

    main._run_story_check(threading.Event(), threading.Event())

    assert done == ["check"]


def test_a_round_does_not_sweep_during_a_rescan(main, monkeypatch, tmp_path):
    _one_quiet_story(main, tmp_path)
    done: list = []
    monkeypatch.setattr(main.library_jobs, "_mark_quiet_stories", lambda roots: done.append("sweep"))
    monkeypatch.setattr(launch_check, "check_for_new_chapters", lambda roots, **options: done.append("check"))
    monkeypatch.setattr(main.library_panel, "_rescan_running", True, raising=False)

    main._run_story_check(threading.Event(), threading.Event())

    assert done == ["check"]


def test_preferences_start_no_sweep_while_a_library_job_runs(main, monkeypatch, tmp_path):
    _one_quiet_story(main, tmp_path)
    swept = []
    monkeypatch.setattr(main.library_jobs, "_mark_quiet_stories", lambda roots: swept.append(roots))
    monkeypatch.setattr(main.library_jobs, "_running", library_jobs.UPDATE)

    main._mark_quiet_stories_soon()
    time.sleep(0.2)

    assert swept == []


# The question, and the ways to it

class _ChoiceDialog:
    """Stands in for the question: keeps what it was asked and answers with ``choose``, or cancels when that is None."""

    asked: list = []
    choose: int | None = None

    def __init__(self, parent, message, caption, choices):
        self.choices = list(choices)
        self.selection = None
        _ChoiceDialog.asked.append(self)

    def GetChildren(self):
        return []

    def Fit(self):
        pass

    def SetSelection(self, position):
        self.selection = position

    def GetSelection(self):
        return _ChoiceDialog.choose

    def ShowModal(self):
        return wx.ID_CANCEL if _ChoiceDialog.choose is None else wx.ID_OK

    def Destroy(self):
        pass


@pytest.fixture
def choice_dialog(monkeypatch):
    _ChoiceDialog.asked = []
    _ChoiceDialog.choose = None
    monkeypatch.setattr(wx, "SingleChoiceDialog", _ChoiceDialog)
    return _ChoiceDialog


def test_the_question_says_how_many_stories_each_choice_is(main, tmp_path, choice_dialog):
    from ficary.library.gui import ask_which_abandoned_to_check

    _library(main, tmp_path)
    choice_dialog.choose = 1

    choice = ask_which_abandoned_to_check(main, [main.lib])

    [dialog] = choice_dialog.asked
    assert dialog.choices == [
        "Within 3 years (1 story)",
        "Within 5 years (1 story)",
        "Within 10 years (1 story)",
        "Any time (2 stories)",
    ]
    assert dialog.selection == 0
    assert choice.within_years == 5


def test_the_question_starts_on_the_nearest_choice_with_any_stories(main, tmp_path, choice_dialog):
    from ficary.library.gui import ask_which_abandoned_to_check

    urls = _library(main, tmp_path)
    index = LibraryIndex.load()
    index.lookup_by_url(main.lib, urls["Gone Quiet"])["story_updated"] = _days_ago(7 * 365)
    index.save()
    choice_dialog.choose = 3

    choice = ask_which_abandoned_to_check(main, [main.lib])

    [dialog] = choice_dialog.asked
    assert dialog.choices[:2] == ["Within 3 years (0 stories)", "Within 5 years (0 stories)"]
    assert dialog.selection == 2
    assert choice.within_years is None


def test_cancelling_the_question_checks_nothing(main, monkeypatch, tmp_path, choice_dialog):
    _library(main, tmp_path)
    checked = []
    monkeypatch.setattr(main.library_jobs, "check_abandoned", lambda within_years: checked.append(within_years))

    main._on_check_abandoned_menu(None)

    assert len(choice_dialog.asked) == 1
    assert checked == []


def test_the_answer_is_what_is_checked(main, monkeypatch, tmp_path, choice_dialog):
    _library(main, tmp_path)
    checked = []
    monkeypatch.setattr(main.library_jobs, "check_abandoned", lambda within_years: checked.append(within_years))
    choice_dialog.choose = 2

    main._on_check_abandoned_menu(None)

    assert checked == [10]


def test_with_no_abandoned_stories_nothing_is_asked_and_the_check_says_so(main, monkeypatch, tmp_path, choice_dialog):
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(lib, title="Still Going", url="https://www.fanfiction.net/s/303/1/", story_id=303)
    scan(lib, abandoned_after_days=0)
    main.prefs.set(prefs_module.KEY_LIBRARY_PATH, str(lib))

    main._on_check_abandoned_menu(None)

    assert choice_dialog.asked == []
    assert "There are no abandoned stories, so nothing was checked." in main.replied


def test_with_the_library_folder_missing_it_says_so_before_asking(main, monkeypatch, tmp_path, choice_dialog):
    """The check goes through the library folder and the adult one beside
    it, and stops when the library folder is missing. The question
    counted the adult folder's stories all the same, then the check
    refused (the review panel, 2026-12-17)."""
    _library(main, tmp_path)
    main.prefs.set(prefs_module.KEY_LIBRARY_ADULT_PATH, str(main.lib))
    main.prefs.set(prefs_module.KEY_LIBRARY_PATH, str(tmp_path / "gone"))
    boxes = []
    monkeypatch.setattr(wx, "MessageBox", lambda message, *args, **kwargs: boxes.append(message))
    checked = []
    monkeypatch.setattr(main.library_jobs, "check_abandoned", lambda within_years: checked.append(within_years))

    main._on_check_abandoned_menu(None)

    assert choice_dialog.asked == []
    assert checked == []
    assert len(boxes) == 1 and "The library folder can't be found" in boxes[0]


def test_while_a_job_runs_it_says_so_before_asking(main, monkeypatch, tmp_path, choice_dialog):
    _library(main, tmp_path)
    monkeypatch.setattr(main.library_jobs, "_running", library_jobs.UPDATE)

    main._on_check_abandoned_menu(None)

    assert choice_dialog.asked == []
    assert library_jobs.busy_message(library_jobs.UPDATE) in main.replied


def test_the_manage_dialog_button_leads_to_the_question(main, monkeypatch):
    from ficary.library.gui import AbandonedStoriesDialog

    class Dialog:
        CHECK_FOR_UPDATES = AbandonedStoriesDialog.CHECK_FOR_UPDATES

        def __init__(self, parent, root):
            pass

        def ShowModal(self):
            return AbandonedStoriesDialog.CHECK_FOR_UPDATES

        def Destroy(self):
            pass

    opened = []
    monkeypatch.setattr("ficary.library.gui.AbandonedStoriesDialog", Dialog)
    monkeypatch.setattr(main, "_on_check_abandoned_menu", lambda event: opened.append(True))

    main._on_manage_abandoned_menu(None)

    assert opened == [True]


def test_closing_the_manage_dialog_asks_nothing(main, monkeypatch):
    from ficary.library.gui import AbandonedStoriesDialog

    class Dialog:
        CHECK_FOR_UPDATES = AbandonedStoriesDialog.CHECK_FOR_UPDATES

        def __init__(self, parent, root):
            pass

        def ShowModal(self):
            return wx.ID_CLOSE

        def Destroy(self):
            pass

    opened = []
    monkeypatch.setattr("ficary.library.gui.AbandonedStoriesDialog", Dialog)
    monkeypatch.setattr(main, "_on_check_abandoned_menu", lambda event: opened.append(True))

    main._on_manage_abandoned_menu(None)

    assert opened == []
