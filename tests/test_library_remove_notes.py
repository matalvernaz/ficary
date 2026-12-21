"""The library's "Remove Author's Notes with AI" story action
(:class:`ficary.library.note_removal.NoteRemovalFlow`): the no-model warning,
the confirm-first, one-at-a-time, the progress line and the done report.

The AI itself is never run here (``test_note_strip`` covers the removal); the
worker thread is stubbed so these stay on the UI thread.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
import wx

from tests.test_library_story_menu import _Library, _ThreadsNotStarted


_MODEL_CONFIG = {
    "provider": "anthropic", "model": "claude-sonnet-5-5",
    "api_key": "k", "endpoint": "",
}


@pytest.fixture
def library(wx_app, monkeypatch, tmp_path):
    made = _Library(monkeypatch, tmp_path)
    yield made
    made.close()


def _with_a_model(monkeypatch):
    """Make the panel believe an AI model is set up."""
    from ficary import llm_settings

    monkeypatch.setattr(
        llm_settings, "config_from_prefs", lambda prefs, **kw: dict(_MODEL_CONFIG),
    )


def test_remove_notes_warns_when_no_ai_model_is_set(library):
    """The item is still offered with no model, but choosing it says to set
    one up rather than rewriting the file for nothing."""
    library.panel._note_removal.start(library.row("Charlie"))
    assert any("No AI model is set" in text for text, _cap in library.boxes)
    assert library.panel._note_removal.running is False


def test_remove_notes_asks_first_then_launches(library, monkeypatch):
    _with_a_model(monkeypatch)
    launched = []
    monkeypatch.setattr(
        library.panel._note_removal, "_run",
        lambda row, path, cfg: launched.append((row.title, Path(path), cfg)),
    )
    library.answers["rewrite the file"] = wx.YES

    charlie = library.row("Charlie")
    library.panel._note_removal.start(charlie)

    assert launched == [("Charlie", Path(charlie.abs_path), _MODEL_CONFIG)]


def test_remove_notes_declined_launches_nothing(library, monkeypatch):
    _with_a_model(monkeypatch)
    launched = []
    monkeypatch.setattr(
        library.panel._note_removal, "_run",
        lambda *a: launched.append(a),
    )
    library.answers["rewrite the file"] = wx.NO

    library.panel._note_removal.start(library.row("Charlie"))

    assert launched == []


def test_a_second_note_removal_does_not_start_while_one_is_running(library, monkeypatch):
    from ficary.library import note_removal

    workers = _ThreadsNotStarted()
    monkeypatch.setattr(note_removal, "threading", SimpleNamespace(Thread=workers))
    bravo = library.row("Bravo")
    charlie = library.row("Charlie")

    library.panel._note_removal._run(bravo, Path(bravo.abs_path), dict(_MODEL_CONFIG))
    library.panel._note_removal._run(charlie, Path(charlie.abs_path), dict(_MODEL_CONFIG))
    assert workers.asked_for == 1

    menu, _ = library.panel._build_story_menu(library.panel._story_actions(charlie))
    greyed = [item.GetItemLabel() for item in menu.GetMenuItems() if not item.IsEnabled()]
    menu.Destroy()
    assert greyed == ["Remove Author's Notes with A&I..."]

    library.panel._note_removal._done(
        SimpleNamespace(summary=None, backup=None), None, "Bravo",
    )
    library.panel._note_removal._run(charlie, Path(charlie.abs_path), dict(_MODEL_CONFIG))
    assert workers.asked_for == 2


def test_note_removal_done_reports_what_happened(library):
    library.panel._note_removal._running = True
    result = SimpleNamespace(
        summary="AI note check: 3 chapters checked, notes removed from 2.",
        backup=Path("Charlie - Someone.epub.bak"),
    )
    library.panel._note_removal._done(result, None, "Charlie")

    assert library.panel._note_removal.running is False
    shown = library.panel.count_ctrl.GetLabel()
    assert "Removed author's notes from “Charlie”." in shown
    assert "notes removed from 2" in shown
    assert "Charlie - Someone.epub.bak" in shown
    assert library.spoken == ["Removed author's notes from Charlie."]


def test_note_removal_progress_names_the_chapter(library):
    library.panel._note_removal._progress(12, 35, "Charlie")
    assert library.panel.count_ctrl.GetLabel() == (
        "Removing author's notes from Charlie: checking chapter 12 of 35..."
    )
    library.panel._note_removal._progress(None, 35, "Charlie")
    assert library.panel.count_ctrl.GetLabel() == (
        "Removing author's notes from Charlie: saving..."
    )


def test_removal_says_it_has_started_and_is_a_long_job(library, monkeypatch):
    """A screen-reader user hears nothing while the AI grinds through the
    chapters, so without this the start reads as a freeze."""
    from ficary.library import note_removal

    _with_a_model(monkeypatch)
    monkeypatch.setattr(
        note_removal, "threading", SimpleNamespace(Thread=_ThreadsNotStarted()),
    )
    library.answers["rewrite the file"] = wx.YES

    library.panel._note_removal.start(library.row("Charlie"))

    assert any("can take a few minutes" in said for said in library.replied)
    assert any("Removing author's notes from Charlie" in line for line in library.logged)


def test_progress_reaches_the_status_pane_now_and_then_not_every_chapter(library):
    flow = library.panel._note_removal
    for chapter in (1, 2, 3, 25):
        flow._progress(chapter, 60, "Charlie")
    flow._progress(None, 60, "Charlie")  # the saving phase

    pane = [line for line in library.logged if "Charlie" in line]
    assert any("checking chapter 1 of 60" in line for line in pane)
    assert any("checking chapter 25 of 60" in line for line in pane)
    assert any("saving" in line for line in pane)
    # The in-between chapters tick the line under the list, not the pane.
    assert not any("checking chapter 2 of 60" in line for line in pane)
    assert not any("checking chapter 3 of 60" in line for line in pane)
