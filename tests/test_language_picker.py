"""Preferences' Language box, the main window starting in the language saved there, and the restart a change offers.

A language only shows from a start, as in NVDA: the main window chooses it as it is built, and changing it offers Restart now, which closes the window the usual way (so a running download is asked about first) and starts Ficary again once it has closed.
"""

from __future__ import annotations

import os
import sys

import pytest

wx = pytest.importorskip("wx")

if not os.environ.get("DISPLAY"):
    pytest.skip("builds real windows (run under xvfb-run -a)", allow_module_level=True)

from ficary import gui  # noqa: E402
from ficary import prefs as prefs_module  # noqa: E402
from ficary import self_update  # noqa: E402
from ficary import translation  # noqa: E402
from ficary.preferences import PreferencesDialog  # noqa: E402

HEADER = """msgid ""
msgstr ""
"Language: {code}\\n"
"MIME-Version: 1.0\\n"
"Content-Type: text/plain; charset=UTF-8\\n"
"Content-Transfer-Encoding: 8bit\\n"
"Plural-Forms: nplurals=2; plural=(n > 1);\\n"

"""


def language_file(code: str, entries: dict[str, str]) -> None:
    """Put a language file for ``code`` in the languages folder, translating each English string in ``entries``."""
    folder = translation.user_folder()
    folder.mkdir(parents=True, exist_ok=True)
    body = HEADER.format(code=code)
    for english, translated in entries.items():
        body += f'msgid "{english}"\nmsgstr "{translated}"\n\n'
    (folder / f"{code}.po").write_text(body, encoding="utf-8")


@pytest.fixture
def computer_in(monkeypatch):
    """Set the computer's language for the test: ``computer_in("fr_CA")``, or ``computer_in()`` for a computer whose language can't be told."""

    def set_language(*codes):
        monkeypatch.setattr(translation, "computer_languages", lambda: list(codes))

    set_language()
    return set_language


@pytest.fixture
def preferences(wx_app):
    """Open Preferences on the test's own settings, as Edit > Preferences does; closed after the test."""
    opened = []

    def open_it():
        dialog = PreferencesDialog(None, prefs_module.Prefs())
        opened.append(dialog)
        return dialog

    yield open_it
    for dialog in opened:
        dialog.Destroy()


def entries(dialog) -> list[str]:
    return [dialog.language_ctrl.GetString(number) for number in range(dialog.language_ctrl.GetCount())]


def choose(dialog, text: str) -> None:
    dialog.language_ctrl.SetSelection(entries(dialog).index(text))


def press(dialog, button_id) -> None:
    """Press the dialog's OK or Cancel button, as a click does."""
    button = dialog.FindWindow(button_id)
    button.Command(wx.CommandEvent(wx.wxEVT_BUTTON, button_id))


def saved_language() -> str:
    return prefs_module.Prefs().get(prefs_module.KEY_INTERFACE_LANGUAGE) or ""


def test_the_box_lists_the_computers_language_first_then_every_language_by_its_own_name(preferences, computer_in):
    language_file("fr", {"Library": "Bibliothèque"})
    language_file("de", {"Library": "Bibliothek"})
    computer_in("fr_CA")

    dialog = preferences()

    assert entries(dialog) == ["The computer's language (Français)", "Deutsch, de", "English, en", "Français, fr"]
    assert dialog.language_ctrl.GetSelection() == 0
    assert dialog.language_ctrl.GetName() == "Language"


def test_the_computers_language_says_english_when_there_is_no_file_for_it(preferences, computer_in):
    computer_in("ja_JP")

    dialog = preferences()

    assert entries(dialog) == ["The computer's language (English)", "English, en"]


def test_choosing_another_language_saves_it_and_asks_for_a_restart(preferences, computer_in):
    language_file("fr", {"Library": "Bibliothèque"})
    dialog = preferences()

    choose(dialog, "Français, fr")
    press(dialog, wx.ID_OK)

    assert saved_language() == "fr"
    assert dialog.new_language == "fr"


def test_cancel_saves_nothing_and_asks_nothing(preferences, computer_in):
    language_file("fr", {"Library": "Bibliothèque"})
    dialog = preferences()

    choose(dialog, "Français, fr")
    press(dialog, wx.ID_CANCEL)

    assert saved_language() == ""
    assert dialog.new_language is None


def test_a_choice_that_leaves_the_same_language_showing_is_saved_without_a_restart(preferences, computer_in):
    """Ficary is in French because the computer is: choosing French by name changes the setting and nothing on screen."""
    language_file("fr", {"Library": "Bibliothèque"})
    computer_in("fr")
    translation.use_language("")
    dialog = preferences()

    choose(dialog, "Français, fr")
    press(dialog, wx.ID_OK)

    assert saved_language() == "fr"
    assert dialog.new_language is None


def test_ok_with_nothing_changed_asks_nothing_even_when_the_file_did_not_load(preferences, computer_in):
    """French was chosen, but its file couldn't be read at the start, so Ficary is in English: pressing OK on Preferences for something else isn't a language change."""
    language_file("fr", {"Library": "Bibliothèque"})
    prefs_module.Prefs().set(prefs_module.KEY_INTERFACE_LANGUAGE, "fr")
    translation.use_english()
    dialog = preferences()

    press(dialog, wx.ID_OK)

    assert saved_language() == "fr"
    assert dialog.new_language is None


def test_a_saved_language_whose_file_has_gone_stays_chosen(preferences, computer_in):
    prefs_module.Prefs().set(prefs_module.KEY_INTERFACE_LANGUAGE, "de")

    dialog = preferences()

    assert "Deutsch, de: its file is missing" in entries(dialog)
    assert dialog.language_ctrl.GetStringSelection() == "Deutsch, de: its file is missing"
    press(dialog, wx.ID_OK)
    assert saved_language() == "de"
    assert dialog.new_language is None


def test_the_help_says_where_language_files_go(preferences, computer_in):
    dialog = preferences()

    texts = []

    def walk(window):
        for child in window.GetChildren():
            if isinstance(child, wx.StaticText):
                texts.append(child.GetLabel())
            walk(child)

    walk(dialog.notebook.GetPage(0))
    assert any(str(translation.user_folder()) in text.replace("\n", "") for text in texts)


# ── Starting in the saved language ───────────────────────────────


def status_pane_text(frame) -> str:
    for _round in range(20):
        wx.SafeYield()
    # The pane's timer may already have moved the lines out of the queue and into the pane itself.
    with frame._log_lock:
        return frame.log_ctrl.GetValue() + "".join(frame._log_queue)


def test_the_main_window_starts_in_the_saved_language(wx_app, computer_in):
    language_file("fr", {"Library": "Bibliothèque", "Ficary {version} - Fanfiction Downloader & Reader": "Ficary {version} - Téléchargeur et lecteur"})
    prefs_module.Prefs().set(prefs_module.KEY_INTERFACE_LANGUAGE, "fr")

    frame = gui.MainFrame()
    try:
        assert translation.current_language() == "fr"
        assert frame.notebook.GetPageText(0) == "Bibliothèque"
        assert frame.GetTitle().endswith(" - Téléchargeur et lecteur")
    finally:
        frame.stop_timers()
        frame.Destroy()
        wx.SafeYield()


def test_a_translation_that_would_break_is_left_in_english_and_the_status_pane_says_so(wx_app, computer_in):
    """The title's translation names a field the program doesn't fill in, so showing it would fail: the title stays English, the rest is French, and the status pane points at the check command."""
    language_file("fr", {"Library": "Bibliothèque", "Ficary {version} - Fanfiction Downloader & Reader": "Ficary {versoin} - Téléchargeur et lecteur"})
    prefs_module.Prefs().set(prefs_module.KEY_INTERFACE_LANGUAGE, "fr")

    frame = gui.MainFrame()
    try:
        assert frame.notebook.GetPageText(0) == "Bibliothèque"
        assert frame.GetTitle().endswith(" - Fanfiction Downloader & Reader")
        text = status_pane_text(frame)
        assert "1 string is shown in English because its translation in" in text
        assert "ficary --check-translation fr" in text
    finally:
        frame.stop_timers()
        frame.Destroy()
        wx.SafeYield()


def test_a_window_built_quiet_keeps_the_language_in_use(wx_app, computer_in):
    """The check command builds the windows quiet, in the translator's file: the saved setting mustn't replace it."""
    language_file("fr", {"Library": "Bibliothèque"})
    prefs_module.Prefs().set(prefs_module.KEY_INTERFACE_LANGUAGE, "fr")

    frame = gui.MainFrame(quiet=True)
    try:
        assert translation.current_language() == "en"
        assert frame.notebook.GetPageText(0) == "Library"
    finally:
        frame.stop_timers()
        frame.Destroy()
        wx.SafeYield()


# ── Restart now ──────────────────────────────────────────────────


class AnsweredQuestion:
    """Stands in for wx.MessageDialog: notes what it was asked and gives ``answer``."""

    asked: list[dict] = []
    answer = wx.ID_YES

    def __init__(self, parent, message, caption, style=0):
        self.question = {"message": message, "caption": caption}
        AnsweredQuestion.asked.append(self.question)

    def SetYesNoLabels(self, yes, no):
        self.question["buttons"] = (yes, no)
        return True

    def ShowModal(self):
        return AnsweredQuestion.answer

    def Destroy(self):
        pass


@pytest.fixture
def question(monkeypatch):
    AnsweredQuestion.asked = []
    AnsweredQuestion.answer = wx.ID_YES
    monkeypatch.setattr(wx, "MessageDialog", AnsweredQuestion)
    monkeypatch.setattr(gui, "_start_again_after_close", False)
    return AnsweredQuestion


@pytest.fixture
def window(wx_app):
    frame = gui.MainFrame(quiet=True)
    yield frame
    if frame:
        frame.stop_timers()
        frame.Destroy()
    wx.SafeYield()


def test_restart_now_closes_the_window_and_ficary_starts_again(window, question, computer_in):
    language_file("fr", {"Library": "Bibliothèque"})

    window._offer_restart_for_language("fr")
    wx.SafeYield()

    [asked] = question.asked
    assert asked["message"] == "Ficary will be in Français from the next time it starts. Restart it now?"
    assert asked["buttons"] == ("&Restart now", "&Later")
    assert gui._start_again_after_close is True
    assert not window


def test_later_leaves_ficary_running(window, question, computer_in):
    question.answer = wx.ID_NO

    window._offer_restart_for_language("fr")
    wx.SafeYield()

    assert gui._start_again_after_close is False
    assert window and window.IsBeingDeleted() is False


def test_keeping_a_running_download_keeps_ficary_running(window, question, computer_in, monkeypatch):
    """Restart now asks about a running download as closing does; Keep running leaves the window open and Ficary running."""
    asked_about_the_download = []
    monkeypatch.setattr(type(window), "_downloading", property(lambda frame: True))

    def keep_running():
        asked_about_the_download.append(True)
        return False

    monkeypatch.setattr(window, "_confirm_close_during_busy", keep_running)

    window._offer_restart_for_language("fr")
    wx.SafeYield()

    assert asked_about_the_download == [True]
    assert gui._start_again_after_close is False
    assert window and window.IsBeingDeleted() is False


class FakeApp:
    def __init__(self):
        pass

    def MainLoop(self):
        pass


class FakeWindow:
    def Show(self):
        pass


@pytest.mark.parametrize("wanted", [True, False])
def test_ficary_starts_again_once_its_window_has_closed_only_when_asked(monkeypatch, wanted):
    started = []
    monkeypatch.setattr(gui.wx, "App", FakeApp)
    monkeypatch.setattr(gui, "MainFrame", lambda: FakeWindow())
    monkeypatch.setattr(gui, "_start_again_after_close", wanted)
    monkeypatch.setattr(self_update, "restart", lambda command=None: started.append(command))

    gui.main()

    assert started == ([self_update.command_that_started_ficary()] if wanted else [])


def test_from_source_the_same_python_starts_the_same_way(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.setattr(sys, "orig_argv", ["python3", "-X", "dev", "-m", "ficary"])

    assert self_update.command_that_started_ficary() == [sys.executable, "-X", "dev", "-m", "ficary"]


def test_a_built_ficary_starts_its_own_program(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", "/Applications/Ficary.app/Contents/MacOS/ficary")
    monkeypatch.setattr(sys, "argv", ["/Applications/Ficary.app/Contents/MacOS/ficary"])

    assert self_update.command_that_started_ficary() == ["/Applications/Ficary.app/Contents/MacOS/ficary"]


def test_restart_runs_the_command_it_is_given(monkeypatch):
    ran = []
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(self_update.os, "execv", lambda program, arguments: ran.append((program, arguments)))

    self_update.restart(["/usr/bin/python3", "-m", "ficary"])

    assert ran == [("/usr/bin/python3", ["/usr/bin/python3", "-m", "ficary"])]


def test_restart_on_windows_starts_the_command_given_on_its_own(monkeypatch):
    started = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(self_update.subprocess, "Popen", lambda arguments, **options: started.append(arguments))

    with pytest.raises(SystemExit):
        self_update.restart(["C:\\Python\\python.exe", "-m", "ficary"])

    assert started == [["C:\\Python\\python.exe", "-m", "ficary"]]
