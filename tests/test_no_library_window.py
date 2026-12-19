"""The Library window is gone: its settings are Preferences' Library tab, and its jobs run from the Library menu.

Matt asked whether Ficary should really open so many windows (2026-11-30), and the Library window (Ctrl+L) dated from before the story list was the main window. Its jobs run in ``LibraryJobs``, owned by the main window, one at a time, reporting in the main window's status pane and status bar. Stop Library Update stops an update and nothing else, as its Cancel Update button did; quitting during a job asks first, as closing the window did.
"""

from __future__ import annotations

import os
import threading
import time
import types

import pytest

wx = pytest.importorskip("wx")

if not os.environ.get("DISPLAY"):
    pytest.skip("builds real windows (run under xvfb-run -a)", allow_module_level=True)

from ficary import gui  # noqa: E402
from ficary import prefs as prefs_module  # noqa: E402
from ficary.library import jobs as library_jobs  # noqa: E402
from ficary.library.gui import UpdateOptionsDialog  # noqa: E402


def pump(rounds: int = 10) -> None:
    for _ in range(rounds):
        wx.Yield()


@pytest.fixture
def main(wx_app, monkeypatch):
    """The main window, with its status pane lines in ``main.said`` and what is said at once, whatever the setting, in ``main.replied``."""
    frame = gui.MainFrame()
    frame.said = []
    monkeypatch.setattr(frame, "_log", frame.said.append)
    monkeypatch.setattr(frame, "_log_as_is", frame.said.append)
    frame.replied = []
    monkeypatch.setattr("ficary.announce.announce", frame.replied.append)
    # A question no one answers would hold the test until it is killed:
    # a test that expects one puts its own answer in.
    monkeypatch.setattr(frame, "_ask_for_library_folder", lambda message: pytest.fail(f"asked for a library folder: {message}"))
    monkeypatch.setattr(wx, "MessageBox", lambda message, *args, **kwargs: pytest.fail(f"a box popped up: {message}"))
    yield frame
    frame.library_jobs._running = None
    frame._clip_timer.Stop()
    frame.Destroy()
    pump(3)


def library_menu(frame):
    bar = frame.GetMenuBar()
    return bar.GetMenu(bar.FindMenu("Library"))


def menu_item(frame, label_start):
    for item in library_menu(frame).GetMenuItems():
        if item.GetItemLabelText().startswith(label_start):
            return item
    raise AssertionError(f"no Library menu item starting {label_start!r}")


def choose(frame, label_start):
    frame.GetEventHandler().ProcessEvent(wx.CommandEvent(wx.wxEVT_MENU, menu_item(frame, label_start).GetId()))


# The menu

def test_the_library_menu_has_the_windows_commands_each_with_its_own_letter(main):
    labels = [item.GetItemLabel() for item in library_menu(main).GetMenuItems() if not item.IsSeparator()]
    assert labels == [
        "Go to Story &List\tCtrl+L",
        # Ctrl+F is Find in Stories while the Library tab shows (tests/test_library_find_window.py).
        "&Find in Stories...\tCtrl+F",
        "&Import Existing Folder...",
        "&Rescan Library Folders",
        "Download &New Chapters\tCtrl+Shift+N",
        "Check All Stories for &Updates\tCtrl+U",
        "Check for Updates with &Options...",
        "Sto&p Library Update",
        "Reor&ganize Library...",
        "Re&view Ambiguous Files...",
        "Manage &Abandoned Stories...\tCtrl+Shift+A",
        "&Check Abandoned Stories for Updates...",
        "Library &Settings...",
    ]
    letters = [label[label.index("&") + 1].lower() for label in labels]
    assert len(letters) == len(set(letters))
    # Nothing on the main window is a Library window any more.
    assert not hasattr(main, "_library_frame")
    assert not [child for child in main.GetChildren() if isinstance(child, wx.Frame) and child.GetTitle() == "Library"]


def test_ctrl_l_puts_the_cursor_on_the_story_list(main, monkeypatch):
    focused = []
    monkeypatch.setattr(main.library_panel.list_ctrl, "SetFocus", lambda: focused.append(True))
    # From another tab: the list must be showing, not only asked to take the cursor.
    main._open_search("ffn")
    choose(main, "Go to Story List")
    assert focused[-1:] == [True]
    assert main.notebook.GetCurrentPage() is main.library_panel


@pytest.mark.parametrize("label, job", [
    ("Import Existing Folder", "import_folder"),
    ("Download New Chapters", "download_new_chapters"),
    ("Check All Stories for Updates", "check_updates"),
    ("Reorganize Library", "reorganize"),
    ("Review Ambiguous Files", "review_ambiguous"),
])
def test_each_command_runs_its_job_with_no_window(main, monkeypatch, label, job):
    asked = []
    monkeypatch.setattr(main.library_jobs, job, lambda **options: asked.append(options))
    choose(main, label)
    assert asked == [{}]
    assert [window for window in wx.GetTopLevelWindows() if window.GetTitle() == "Library"] == []


def test_library_settings_opens_preferences_on_its_library_tab(main, monkeypatch):
    opened = []

    class Preferences:
        def __init__(self, parent, prefs, main_frame=None, *, page=None):
            opened.append(page)
            # As the real dialog has it: the language OK changed to, none here.
            self.new_language = None

        def ShowModal(self):
            return wx.ID_CANCEL

        def Destroy(self):
            pass

    monkeypatch.setattr("ficary.preferences.PreferencesDialog", Preferences)
    choose(main, "Library Settings")
    assert opened == ["library"]


# Check for Updates with Options

def answer_the_options(monkeypatch, *, force, refetch_all, answer=wx.ID_OK):
    def show(dialog):
        dialog.force_recheck_chk.SetValue(force)
        dialog.refetch_all_chk.SetValue(refetch_all)
        return answer

    monkeypatch.setattr(UpdateOptionsDialog, "ShowModal", show)


def test_the_options_are_passed_to_the_update(main, monkeypatch):
    asked = []
    monkeypatch.setattr(main.library_jobs, "check_updates", lambda **options: asked.append(options))
    answer_the_options(monkeypatch, force=True, refetch_all=False)
    choose(main, "Check for Updates with Options")
    answer_the_options(monkeypatch, force=False, refetch_all=True)
    choose(main, "Check for Updates with Options")
    assert asked == [{"force": True, "refetch_all": False}, {"force": False, "refetch_all": True}]


def test_cancelling_the_options_checks_nothing(main, monkeypatch):
    asked = []
    monkeypatch.setattr(main.library_jobs, "check_updates", lambda **options: asked.append(options))
    answer_the_options(monkeypatch, force=True, refetch_all=True, answer=wx.ID_CANCEL)
    choose(main, "Check for Updates with Options")
    assert asked == []


def test_the_options_are_never_kept(main):
    """Fresh copies of every chapter is slow; a tick kept from last time would be a silent trap."""
    first = UpdateOptionsDialog(main)
    first.force_recheck_chk.SetValue(True)
    first.refetch_all_chk.SetValue(True)
    first.Destroy()
    second = UpdateOptionsDialog(main)
    try:
        assert (second.force_recheck, second.refetch_all) == (False, False)
    finally:
        second.Destroy()


# Stop Library Update

def an_update_running(main):
    cancel_event = threading.Event()
    main.library_jobs._update_cancel_event = cancel_event
    main.library_jobs._running = library_jobs.UPDATE
    return cancel_event


def test_stop_library_update_stops_the_update_and_nothing_else(main, monkeypatch):
    cancel_event = an_update_running(main)
    stopped_everything = []
    monkeypatch.setattr(main, "_on_stop", lambda event=None: stopped_everything.append(True))
    choose(main, "Stop Library Update")
    assert cancel_event.is_set()
    assert stopped_everything == []
    # Said too: it was a status pane line only.
    assert main.said[-1] == library_jobs.UPDATE_STOPPING_MESSAGE
    assert main.replied == [library_jobs.UPDATE_STOPPING_MESSAGE]


def test_stop_library_update_pressed_again_while_it_stops_says_so(main):
    """The update runs on to the end of its step after the first press; the second said no update was running (found in review, 2026-12-01)."""
    an_update_running(main)
    choose(main, "Stop Library Update")
    choose(main, "Stop Library Update")
    assert main.replied == [library_jobs.UPDATE_STOPPING_MESSAGE, library_jobs.UPDATE_ALREADY_STOPPING_MESSAGE]


def test_stop_library_update_says_when_there_is_nothing_to_stop(main):
    choose(main, "Stop Library Update")
    assert main.said[-1] == library_jobs.NO_UPDATE_RUNNING_MESSAGE
    assert main.replied == [library_jobs.NO_UPDATE_RUNNING_MESSAGE]


def test_stop_library_update_is_on_only_while_an_update_runs(main):
    class UpdateEvent:
        enabled = None

        def Enable(self, on):
            self.enabled = on

    event = UpdateEvent()
    main._on_update_stop_library_update(event)
    assert event.enabled is False
    an_update_running(main)
    main._on_update_stop_library_update(event)
    assert event.enabled is True


# One job at a time, and not beside a rescan

@pytest.mark.parametrize("job", ["import_folder", "check_updates", "download_new_chapters", "reorganize", "review_ambiguous"])
def test_nothing_starts_while_a_job_runs(main, monkeypatch, job):
    an_update_running(main)
    asked_for_a_folder = []
    monkeypatch.setattr(main.library_jobs, "_library_root", lambda: asked_for_a_folder.append(True))
    getattr(main.library_jobs, job)()
    assert asked_for_a_folder == []
    assert main.said[-1] == "A library update is still running. Try again when it has finished."


def test_nothing_starts_while_a_rescan_runs(main, monkeypatch):
    main.library_panel._rescan_running = True
    try:
        monkeypatch.setattr(main.library_jobs, "_library_root", lambda: pytest.fail("a job started beside a rescan"))
        assert main.library_jobs.import_folder() is False
        assert main.said[-1] == library_jobs.RESCAN_RUNNING_MESSAGE
    finally:
        main.library_panel._rescan_running = False


def test_a_rescan_does_not_start_beside_a_job(main, monkeypatch):
    """A rescan while files are being moved takes off the list the stories whose files are on their way. Why it waits is said, and put on the line under the story list: it was a box until 2026-12-01."""
    main.library_jobs._running = library_jobs.REORGANIZE
    main.library_panel._on_rescan(None)
    waits = library_jobs.busy_message(library_jobs.REORGANIZE)
    assert main.replied == [waits]
    assert main.library_panel.count_ctrl.GetLabel() == waits
    assert not main.library_panel._rescan_running


# Where the library is

def test_with_no_library_folder_it_asks_for_one(main, monkeypatch):
    monkeypatch.setattr(main.prefs, "get", lambda key, default=None: "" if key == prefs_module.KEY_LIBRARY_PATH else default)
    asked = []
    monkeypatch.setattr(main, "_ask_for_library_folder", lambda message: asked.append(message) or False)
    assert main.library_jobs.import_folder() is False
    assert asked == ["Nothing was done: no library folder was chosen."]
    assert main.library_jobs.running is None


def test_a_library_folder_that_is_gone_says_where_it_is_set(main, monkeypatch, tmp_path):
    gone = tmp_path / "gone"
    monkeypatch.setattr(main.prefs, "get", lambda key, default=None: str(gone) if key == prefs_module.KEY_LIBRARY_PATH else default)
    boxes = []
    monkeypatch.setattr(wx, "MessageBox", lambda message, *args, **kwargs: boxes.append(message))
    assert main.library_jobs.check_updates() is False
    assert len(boxes) == 1
    assert str(gone) in boxes[0] and "Library > Library Settings" in boxes[0]
    assert main.library_jobs.running is None


# Reorganize and Review

def test_reorganize_shows_the_moves_backs_up_the_index_and_refreshes_the_list(main, monkeypatch, tmp_path):
    from ficary.library import gui as library_gui
    from ficary.library.reorganizer import MoveOp

    moves = [MoveOp(source=tmp_path / "a.epub", target=tmp_path / "Fandom" / "a.epub", source_url="https://www.fanfiction.net/s/1/1/")]
    monkeypatch.setattr(main.library_jobs, "_library_root", lambda: tmp_path)
    monkeypatch.setattr(library_jobs, "plan", lambda root, template, misc_folder: moves)

    class Preview:
        def __init__(self, parent, root, moves):
            pass

        def ShowModal(self):
            return wx.ID_OK

        def selected_indices(self):
            return {0}

        def Destroy(self):
            pass

    monkeypatch.setattr(library_gui, "ReorganizePreviewDialog", Preview)
    backed_up = []
    monkeypatch.setattr("ficary.library.backup.snapshot_before", lambda reason, path: backed_up.append(reason) or None)
    applied = []
    result = types.SimpleNamespace(applied=1, skipped=0, errors=0, messages=[])
    monkeypatch.setattr(library_jobs, "apply_moves", lambda root, moves, selected_indices: applied.append(selected_indices) or result)
    refreshed = []
    monkeypatch.setattr(main, "_refresh_library_panel", lambda: refreshed.append(True))
    main.library_jobs.reorganize()
    for _ in range(100):
        pump(2)
        if main.library_jobs.running is None and applied:
            break
        time.sleep(0.02)
    assert backed_up and applied == [{0}]
    assert "Applied 1, skipped 0, errors 0." in main.said
    assert refreshed == [True]


# Quitting during a job

class CloseEvent:
    def __init__(self):
        self.vetoed = False
        self.skipped = False

    def CanVeto(self):
        return True

    def Veto(self):
        self.vetoed = True

    def Skip(self):
        self.skipped = True


def test_quitting_during_an_update_asks_and_no_keeps_it_running(main, monkeypatch):
    cancel_event = an_update_running(main)
    asked = []
    monkeypatch.setattr(main, "_confirm_close_during_library_job", lambda job: asked.append(job) or False)
    event = CloseEvent()
    main._on_close(event)
    assert asked == [library_jobs.UPDATE]
    assert event.vetoed
    assert not cancel_event.is_set()
    assert main.library_jobs._alive


def test_staying_open_at_a_later_question_keeps_the_job_too(main, monkeypatch):
    """The jobs were stopped above the Ollama question, so answering it with stay open left the window with its update stopped and every later job silent."""
    from ficary import ollama_install

    cancel_event = an_update_running(main)
    monkeypatch.setattr(main, "_confirm_close_during_library_job", lambda job: True)
    monkeypatch.setattr(ollama_install, "has_active_pulls", lambda: True)
    monkeypatch.setattr(wx, "MessageBox", lambda *args, **kwargs: wx.NO)
    event = CloseEvent()
    main._on_close(event)
    assert event.vetoed
    assert not cancel_event.is_set()
    assert main.library_jobs._alive
    main.library_jobs._say("still heard")
    assert main.said[-1] == "still heard"


def test_quitting_during_a_job_with_downloads_beside_it_asks_about_both(main, monkeypatch):
    """The job's question names only the job; Close anyway also stopped downloads, renders and searches running beside it without a word (found in review, 2026-12-01)."""
    an_update_running(main)
    asked = []
    monkeypatch.setattr(main, "_confirm_close_during_library_job", lambda job: asked.append("job") or True)
    monkeypatch.setattr(main, "_confirm_close_during_busy", lambda: asked.append("downloads") or False)
    monkeypatch.setattr(type(main), "_downloading", property(lambda self: True))
    event = CloseEvent()
    main._on_close(event)
    assert asked == ["job", "downloads"]
    assert event.vetoed
    assert main.library_jobs._alive


def test_closing_anyway_stops_the_update(main, monkeypatch):
    cancel_event = an_update_running(main)
    monkeypatch.setattr(main, "_confirm_close_during_library_job", lambda job: True)
    event = CloseEvent()
    main._on_close(event)
    assert not event.vetoed
    assert cancel_event.is_set()
    assert not main.library_jobs._alive


# The Library tab of Preferences

def test_the_library_tab_shows_and_saves_the_library_settings(main, tmp_path):
    from ficary.preferences import PreferencesDialog

    folder = tmp_path / "Stories"
    folder.mkdir()
    main.prefs.set(prefs_module.KEY_LIBRARY_PATH, str(folder))
    main.prefs.set(prefs_module.KEY_LIBRARY_PATH_TEMPLATE, "{fandom}/{title}.{ext}")
    main.prefs.set(prefs_module.KEY_LIBRARY_ABANDONED_AFTER_DAYS, "730")
    dialog = PreferencesDialog(main, main.prefs, main_frame=main, page="library")
    try:
        # Windows gives the tab's name with its Alt letter marked, GTK without.
        assert dialog.notebook.GetPageText(dialog.notebook.GetSelection()).replace("&", "") == "Library"
        assert dialog.library_path_ctrl.GetValue() == str(folder)
        assert dialog.library_template_ctrl.GetValue() == "{fandom}/{title}.{ext}"
        assert dialog.library_abandoned_ctrl.GetValue() == 730
        dialog.library_adult_path_ctrl.SetValue(str(tmp_path / "Adult"))
        dialog.library_misc_ctrl.SetValue("Odds")
        dialog.library_abandoned_ctrl.SetValue(365)
        dialog._save()
    finally:
        dialog.Destroy()
    assert main.prefs.get(prefs_module.KEY_LIBRARY_ADULT_PATH) == str(tmp_path / "Adult")
    assert main.prefs.get(prefs_module.KEY_LIBRARY_MISC_FOLDER) == "Odds"
    assert main.prefs.get(prefs_module.KEY_LIBRARY_ABANDONED_AFTER_DAYS) == "365"


def test_a_library_folder_changed_in_preferences_refreshes_the_story_list(main, monkeypatch, tmp_path):
    refreshed = []
    monkeypatch.setattr(main, "_refresh_library_panel", lambda: refreshed.append(True))

    class Preferences:
        def __init__(self, parent, prefs, main_frame=None, *, page=None):
            self.prefs = prefs
            # As the real dialog has it: the language OK changed to, none here.
            self.new_language = None

        def ShowModal(self):
            self.prefs.set(prefs_module.KEY_LIBRARY_PATH, str(tmp_path / "Elsewhere"))
            return wx.ID_OK

        def Destroy(self):
            pass

    monkeypatch.setattr("ficary.preferences.PreferencesDialog", Preferences)
    main._on_preferences_menu(None, page="library")
    assert refreshed == [True]
    # Nothing changed: no reload.
    main._on_preferences_menu(None)
    assert refreshed == [True]


def _change_in_preferences(main, monkeypatch, key, before, after):
    """Open Preferences, with ``key`` going from ``before`` to ``after`` in it."""
    main.prefs.set(key, before)

    class Preferences:
        def __init__(self, parent, prefs, main_frame=None, *, page=None):
            self.prefs = prefs
            self.new_language = None

        def ShowModal(self):
            self.prefs.set(key, after)
            return wx.ID_OK

        def Destroy(self):
            pass

    monkeypatch.setattr("ficary.preferences.PreferencesDialog", Preferences)
    main._on_preferences_menu(None, page="library")


def test_a_shorter_wait_before_stories_are_marked_abandoned_marks_them_now(main, monkeypatch):
    """Not at the next check or update, which may be an hour away."""
    swept = []
    monkeypatch.setattr(main, "_mark_quiet_stories_soon", lambda: swept.append(True))

    _change_in_preferences(main, monkeypatch, prefs_module.KEY_LIBRARY_ABANDONED_AFTER_DAYS, "730", "365")

    assert swept == [True]


def test_preferences_left_as_they_were_mark_nothing(main, monkeypatch):
    swept = []
    monkeypatch.setattr(main, "_mark_quiet_stories_soon", lambda: swept.append(True))

    _change_in_preferences(main, monkeypatch, prefs_module.KEY_LIBRARY_ABANDONED_AFTER_DAYS, "730", "730")

    assert swept == []


def test_the_sweep_after_preferences_runs_on_a_thread_of_its_own(main, monkeypatch, tmp_path):
    """It reads every quiet story's book before marking it: not on the window's thread."""
    main.prefs.set(prefs_module.KEY_LIBRARY_PATH, str(tmp_path))
    ran_on = []
    done = threading.Event()

    def sweep(roots):
        ran_on.append((threading.current_thread().name, roots))
        done.set()

    monkeypatch.setattr(main.library_jobs, "_mark_quiet_stories", sweep)

    main._mark_quiet_stories_soon()

    assert done.wait(5)
    assert ran_on == [("library-abandoned-sweep", [tmp_path])]


# The question before closing says what the job is busy with

class _QuestionBox:
    """Stands in for the close question's dialog: keeps what it was asked and answers Keep running."""

    asked: list = []

    def __init__(self, parent, body, title, style=0):
        _QuestionBox.asked.append((title, body))

    def SetYesNoLabels(self, *labels):
        pass

    def ShowCheckBox(self, label):
        pass

    def ShowModal(self):
        return wx.ID_NO

    def IsCheckBoxChecked(self):
        return False

    def Destroy(self):
        pass


def test_the_close_question_names_what_the_update_is_busy_with(main, monkeypatch):
    """Every story but Shadow Slave had finished, and the update went on for most of an hour with that one: the question said only that an update was running (Matt, 2026-12-04)."""
    from ficary import activity

    activity.reset()
    an_update_running(main)
    _QuestionBox.asked = []
    monkeypatch.setattr(wx, "RichMessageDialog", _QuestionBox)
    with activity.Job('Updating 3 of 3: "Shadow Slave".') as story:
        story.say('Updating 3 of 3: "Shadow Slave", chapter 1,234 of 3,241.')
        assert main._confirm_close_during_library_job(library_jobs.UPDATE) is False
    title, body = _QuestionBox.asked[-1]
    assert title == "Library update in progress"
    assert body.startswith("A library update is still running.\n\n")
    assert '\n\nUpdating 3 of 3: "Shadow Slave", chapter 1,234 of 3,241.\n\n' in body
    assert body.endswith("chapters already fetched are kept.")


def test_the_close_question_never_offers_an_old_result_as_what_is_running(main, monkeypatch):
    from ficary import activity

    activity.reset()
    activity.finished("Library update complete: 3 updated.")
    _QuestionBox.asked = []
    monkeypatch.setattr(wx, "RichMessageDialog", _QuestionBox)
    main._confirm_close_during_library_job(library_jobs.UPDATE)
    title, body = _QuestionBox.asked[-1]
    assert "Library update complete" not in body
    assert body == (
        "A library update is still running.\n\n"
        "Close Ficary and stop it? Stories already updated stay "
        "updated, and chapters already fetched are kept."
    )
    activity.reset()


# The story list during an update

def test_each_story_an_update_saves_shows_in_the_list_before_the_update_ends(main, monkeypatch, tmp_path):
    """Matt asked (2026-12-04) whether the list shows a story's new chapters and date without restarting. It did, once the whole update had ended, and an update that ran 45 minutes left every story it had finished as it was all that time. Each story saved now asks for the list to be refreshed, keeping its order."""
    from ficary import cli

    refreshed = []
    monkeypatch.setattr(main, "_refresh_library_panel", lambda **options: refreshed.append(options))
    story = {"url": "https://www.fanfiction.net/s/1/", "rel": "One.epub", "title": "One"}
    monkeypatch.setattr(library_jobs, "build_refresh_queue", lambda root, **options: ([story], []))
    monkeypatch.setattr("ficary.library.scanner.record_downloaded_file", lambda path, library_root=None: True)
    seen_while_running = []

    def run_update_queue(queue, args, workers, *, on_download_complete=None, **options):
        on_download_complete(story["url"], tmp_path / "One.epub")
        pump(3)
        seen_while_running.extend(refreshed)

    monkeypatch.setattr(cli, "_run_update_queue", run_update_queue)

    main.library_jobs._update_one_root(
        tmp_path, force=False, refetch_all=False, recheck_interval=0, cancel_event=threading.Event(),
    )

    assert seen_while_running == [{"keep_order": True}]


def test_a_story_saved_after_the_window_has_gone_refreshes_nothing(main, monkeypatch):
    refreshed = []
    monkeypatch.setattr(main, "_refresh_library_panel", lambda **options: refreshed.append(options))
    main.library_jobs.shutdown()

    main.library_jobs._story_saved()

    assert refreshed == []
