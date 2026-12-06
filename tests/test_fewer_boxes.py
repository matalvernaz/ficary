"""Boxes that only said a command found nothing to do, or couldn't be done just now, are a line and a sentence instead.

Matt approved it on 2026-11-30, the last of the changes that followed his question about Ficary opening so many windows: a box that needs no answer still has to be found and closed. Each of these answers a command, so it is said by the screen reader whatever the setting for finished jobs, and written where it can be seen by someone without one: the status pane, or the line of the tab or window it came from. The reader, the soundscape editor, the TTS providers dialog and Abandoned Stories got a line of their own for it (2026-12-01); the reader has answered in the status pane since it became a tab of the main window (2026-12-05). A question, or a failure that needs something done about it, is still a box.

The story list's own replies are tested with its other tests, in test_library_story_menu.py.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

wx = pytest.importorskip("wx")

if not os.environ.get("DISPLAY"):
    pytest.skip("builds real windows (run under xvfb-run -a)", allow_module_level=True)

from ficary import gui  # noqa: E402
from ficary import prefs as prefs_module  # noqa: E402
from ficary.library import jobs as library_jobs  # noqa: E402


def pump(rounds: int = 10) -> None:
    for _ in range(rounds):
        wx.Yield()


@pytest.fixture
def main(wx_app, monkeypatch):
    """The main window with the setting for finished jobs off, so whatever reaches the screen reader in ``main.heard`` was said as a reply; its status pane lines are in ``main.said``. A box fails the test."""
    frame = gui.MainFrame()
    frame.prefs.set_bool(prefs_module.KEY_ANNOUNCE_FINISHED, False)
    frame.said = []
    monkeypatch.setattr(frame, "_log", frame.said.append)
    monkeypatch.setattr(frame, "_log_as_is", frame.said.append)
    frame.heard = []
    monkeypatch.setattr("ficary.announce.announce", frame.heard.append)
    monkeypatch.setattr(wx, "MessageBox", lambda message, *args, **kwargs: pytest.fail(f"a box popped up: {message}"))
    monkeypatch.setattr(frame, "_ask_for_library_folder", lambda message: pytest.fail(f"asked for a library folder: {message}"))
    yield frame
    frame.library_jobs._running = None
    frame._clip_timer.Stop()
    frame.Destroy()
    pump(3)


def replied(main, message: str) -> None:
    assert main.heard == [message]
    assert main.said[-1] == message


# The main window

def test_check_for_updates_with_nothing_newer_says_so(main, monkeypatch):
    from ficary import self_update

    monkeypatch.setattr(self_update, "check_for_update", lambda: None)
    main._on_check_updates_menu(None)
    ends = time.monotonic() + 5
    while not main.heard and time.monotonic() < ends:
        pump(5)
        time.sleep(0.02)
    replied(main, "You have the latest version of Ficary.")


def test_preview_voices_that_finds_nobody_speaking_says_so(main):
    main._open_voice_dialog([], None, None)
    assert main.heard[0].startswith("No speaking characters detected in chapter 1.")
    assert main.said[-1] == main.heard[0]


# The library's jobs

def test_review_ambiguous_files_with_none_to_review_says_so(main, monkeypatch, tmp_path):
    monkeypatch.setattr(main.library_jobs, "_library_root", lambda: tmp_path)
    monkeypatch.setattr(library_jobs, "untrackable_for_root", lambda index, root: [])
    main.library_jobs.review_ambiguous()
    assert main.heard[0].startswith("No untrackable files in this library.")
    assert main.said[-1] == main.heard[0]


def test_reorganize_with_nothing_to_move_says_so(main, monkeypatch, tmp_path):
    monkeypatch.setattr(main.library_jobs, "_library_root", lambda: tmp_path)
    monkeypatch.setattr(library_jobs, "plan", lambda root, template, misc_folder: [])
    main.library_jobs.reorganize()
    replied(main, "This library is already organized — no moves needed.")


@pytest.mark.parametrize("job", ["import_folder", "check_updates", "reorganize", "review_ambiguous"])
def test_a_library_job_that_has_to_wait_says_why(main, monkeypatch, job):
    """It was a status pane line only, so a blind user heard nothing; the story list's Rescan already said its reason."""
    main.library_jobs._running = library_jobs.UPDATE
    monkeypatch.setattr(main.library_jobs, "_library_root", lambda: pytest.fail("a job started beside another"))
    getattr(main.library_jobs, job)()
    replied(main, library_jobs.busy_message(library_jobs.UPDATE))


# The Search tab

def test_show_parts_for_a_series_with_none_loaded_says_so_in_the_summary(main):
    panel = main._open_search("ao3").panel_for("ao3")
    panel.results = [{"title": "A series", "url": "https://archiveofourown.org/series/1", "is_series": True, "series_parts": []}]
    panel.results_ctrl.InsertItem(0, "A series")
    panel.results_ctrl.Select(0)
    panel._on_show_parts()
    message = "No parts have been loaded for this series yet."
    assert panel.summary_ctrl.GetValue() == message
    assert main.heard == [message]
    assert any(line.endswith(message) for line in main.said)


# The Watchlist tab

def watchlist_with_one(main, monkeypatch, *, enabled=True):
    main._show_watchlist_tab()
    panel = main.watchlist_panel
    watch = SimpleNamespace(id="w1", enabled=enabled, display_label=lambda: "A story")
    panel._watches = [watch]
    monkeypatch.setattr(panel, "_selected_index", lambda: 0)
    return panel


def test_running_a_paused_watch_says_why_on_its_tab(main, monkeypatch):
    panel = watchlist_with_one(main, monkeypatch, enabled=False)
    monkeypatch.setattr(panel, "_run_poll", lambda **kwargs: pytest.fail("a paused watch was polled"))
    panel._on_run_selected()
    message = "That watch is paused. Resume it before running a poll."
    assert panel.status_ctrl.GetLabel() == message
    replied(main, message)


def test_removing_a_watch_already_gone_says_so_after_reading_the_list_again(main, monkeypatch):
    """The list is read again first, and that rewrites the tab's status line: the reason goes on it after."""
    panel = watchlist_with_one(main, monkeypatch)
    panel._store = SimpleNamespace(remove=lambda watch_id: False)
    reads = []

    def read_again():
        reads.append(True)
        panel.status_ctrl.SetLabel("1 watch(es), 1 active.")

    monkeypatch.setattr(panel, "_reload", read_again)

    class AnsweredYes:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def ShowModal(self):
            return wx.ID_YES

    monkeypatch.setattr(wx, "MessageDialog", AnsweredYes)
    monkeypatch.setattr(panel, "_require_store", lambda: True)
    panel._on_remove()
    message = "That watch is no longer on disk — someone else may have removed it. The watchlist has been read again."
    assert reads == [True]
    assert panel.status_ctrl.GetLabel() == message
    replied(main, message)


# The Review Ambiguous Files dialog

def test_the_last_file_promoted_in_review_is_said_on_its_status_line(wx_app, monkeypatch, tmp_path):
    from ficary.library import gui as library_gui
    from ficary.library.index import LibraryIndex

    heard = []
    monkeypatch.setattr("ficary.announce.announce", heard.append)
    monkeypatch.setattr(wx, "MessageBox", lambda message, *args, **kwargs: pytest.fail(f"a box popped up: {message}"))
    monkeypatch.setattr(library_gui, "promote_untrackable", lambda *args, **kwargs: SimpleNamespace(ok=True, adapter="ffn", message=""))
    index = LibraryIndex(tmp_path / "idx.json", {"libraries": {}})
    dialog = library_gui.ReviewDialog(None, idx=index, root=tmp_path, untrackable=[{"relpath": "A story.epub"}])
    try:
        dialog.list_ctrl.Select(0)
        dialog.url_ctrl.SetValue("https://www.fanfiction.net/s/1/")
        dialog._on_promote(None)
        message = "Promoted to ffn. No more untrackable files."
        assert dialog.status_ctrl.GetLabel() == message
        assert heard == [message]
    finally:
        dialog.Destroy()
        pump(3)


# The Reader tab: it was a window with a status bar of its own until it became a tab (2026-12-05), and answers in the status pane like the other tabs now

def test_the_reader_tab_answers_in_the_status_pane_what_used_to_pop_up(main, monkeypatch, tmp_path):
    from ficary.exporters import export_epub
    from ficary.models import Chapter, Story
    from ficary.reader.source import StorySource

    story = Story(id=1, title="Lanterns", author="Someone", summary="", url="https://www.fanfiction.net/s/1/1/")
    story.chapters = [Chapter(number=1, title="The Gate", html="<p>One.</p>")]
    main._show_reader(StorySource.from_file(Path(export_epub(story, str(tmp_path)))))
    reader = main.reader_panel
    try:
        def answered(message):
            assert main.said[-1] == message
            assert main.heard[-1] == message

        def choose(command):
            main.ProcessCommand(main.story_menu_items[command].GetId())

        choose("show_bookmarks")
        answered("No bookmarks yet.")

        reader.mode.SetSelection(0)
        choose("play_pause")
        answered("Switch reading mode to 'App voice' to have Ficary read aloud. In 'Screen reader' mode your own screen reader reads the text.")

        choose("say_sleep_timer_status")
        answered("No sleep timer set.")

        class AskedForTenMinutes:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def ShowModal(self):
                return wx.ID_OK

            def GetValue(self):
                return 10

        monkeypatch.setattr(wx, "NumberEntryDialog", AskedForTenMinutes)
        choose("set_sleep_timer")
        answered("Sleep timer set for 10 minutes.")
        reader._sleep_timer.cancel()

        reader._on_sleep_expire()
        answered("Sleep timer expired. Reading stopped.")
    finally:
        reader._sleep_timer.cancel()
        main._on_close_story()
        pump(3)


# Windows that got a line of their own for it


def test_the_soundscape_editor_says_what_it_saved(main):
    from ficary.soundscape.editor import SoundscapeEditorDialog
    from ficary.soundscape.model import Soundscape

    editor = SoundscapeEditorDialog(main)
    try:
        editor._current = Soundscape("Rain")
        editor._load_into_form()
        editor._on_save(None)
        assert editor.status_line.unwrapped_label() == "Saved Rain."
        assert main.heard == ["Saved Rain."]
    finally:
        editor.Destroy()
        pump(3)


def test_the_tts_providers_dialog_says_what_its_piper_buttons_did(main, monkeypatch):
    from ficary import gui_dialogs
    from ficary.tts_providers import piper

    dialog = gui_dialogs.TtsProvidersDialog(main, main.prefs)
    try:
        def said_on_the_line(message):
            assert dialog.status_line.unwrapped_label() == message
            assert main.heard[-1] == message

        dialog._after_install_piper(True)
        said_on_the_line("Piper binary installed.")

        monkeypatch.setattr(dialog._tts_providers, "get_provider", lambda name: SimpleNamespace(list_voices=lambda: [SimpleNamespace(short_name="en_GB-alan")]))
        monkeypatch.setattr(piper, "voice_is_downloaded", lambda short_name: True)
        dialog._on_download_voices(None)
        said_on_the_line("Every Piper voice is already downloaded.")

        # Nothing said a download had ended before: the buttons came back on.
        dialog._after_download_voices(3, 3)
        said_on_the_line("Downloaded all 3 Piper voices.")
        dialog._after_download_voices(2, 3)
        said_on_the_line("Downloaded 2 of 3 Piper voices. The status log says why the others failed.")
    finally:
        dialog.Destroy()
        pump(3)


def test_the_piper_download_counts_the_voices_that_came(main, monkeypatch):
    """The worker passes on how many of the voices it asked for really downloaded."""
    from ficary import gui_dialogs
    from ficary.tts_providers import piper

    dialog = gui_dialogs.TtsProvidersDialog(main, main.prefs)
    try:
        voices = [SimpleNamespace(short_name=name) for name in ("a", "b", "c")]
        monkeypatch.setattr(dialog._tts_providers, "get_provider", lambda name: SimpleNamespace(list_voices=lambda: voices))
        monkeypatch.setattr(piper, "voice_is_downloaded", lambda short_name: False)
        monkeypatch.setattr(piper, "download_voice", lambda short_name, log_callback=None: short_name != "b")
        monkeypatch.setattr(wx, "MessageBox", lambda message, *args, **kwargs: wx.YES)
        finished = []
        monkeypatch.setattr(dialog, "_after_download_voices", lambda downloaded, asked: finished.append((downloaded, asked)))
        dialog._on_download_voices(None)
        ends = time.monotonic() + 5
        while not finished and time.monotonic() < ends:
            pump(5)
            time.sleep(0.02)
        assert finished == [(2, 3)]
    finally:
        dialog.Destroy()
        pump(3)


def test_abandoned_stories_says_what_revive_did(main, monkeypatch, tmp_path):
    from ficary.library import abandoned
    from ficary.library import gui as library_gui

    dialog = library_gui.AbandonedStoriesDialog(main, tmp_path)
    try:
        dialog._on_revive_selected(None)
        assert dialog.status_line.unwrapped_label() == "Select one or more rows first."
        assert main.heard[-1] == "Select one or more rows first."

        report = SimpleNamespace(revived=[], summary=lambda: "Revived 2 stories.\n1 URL(s) had no abandoned entry in any indexed library.")
        monkeypatch.setattr(abandoned, "revive_abandoned", lambda index, **kwargs: report)
        dialog._do_revive(["https://www.fanfiction.net/s/1/"])
        said = "Revived 2 stories. 1 URL(s) had no abandoned entry in any indexed library."
        assert dialog.status_line.unwrapped_label() == said
        assert main.heard[-1] == said
    finally:
        dialog.Destroy()
        pump(3)


def test_add_from_url_list_says_why_it_did_nothing(main):
    from ficary import gui_dialogs

    dialog = gui_dialogs.AddFromUrlListDialog(main)
    try:
        dialog._on_extract(None)
        assert dialog.status_ctrl.GetLabel() == "Paste a URL first."
        assert main.heard[-1] == "Paste a URL first."
        dialog._on_ok(None)
        assert dialog.status_ctrl.GetLabel() == "Tick at least one fic to enqueue."
        assert main.heard[-1] == "Tick at least one fic to enqueue."
    finally:
        dialog.Destroy()
        pump(3)
