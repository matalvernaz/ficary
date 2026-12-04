"""Every word a person sees or hears in the converted windows goes through translation: the main window's title, menus and tab names, the Add Story window, and Preferences.

The windows are built in a made-up language, every string of the template wrapped in ⟦ ⟧ with its letters accented and its Alt letter and {fields} kept, and then walked: a label, accessible name, tooltip, help text, choice or menu help that comes out without the wrapping was never translated. It is what a translator would find in their language, before they find it. The same made-up language checks the windows still fit with longer words, and that its Alt letters, the English ones kept, clash nowhere English doesn't.
"""

from __future__ import annotations

import os
import re

import pytest

wx = pytest.importorskip("wx")

if not os.environ.get("DISPLAY"):
    pytest.skip("builds real windows (run under xvfb-run -a)", allow_module_level=True)

from ficary import alt_letters  # noqa: E402
from ficary import gui  # noqa: E402
from ficary import translation  # noqa: E402
from ficary.preferences import PreferencesDialog  # noqa: E402

OPEN = "⟦"
CLOSE = "⟧"

# Letters swapped for accented ones in the made-up language, so a string shown untranslated stands out even without its brackets.
ACCENTED = str.maketrans("aeiouyAEIOUYcnCN", "áéíóúýÁÉÍÓÚÝçñÇÑ")

# Words shown in these windows that are not Ficary's to translate: file formats, log levels, the defaults typed into boxes (a file name template), the names of things, and what the program fills in.
NOT_OURS = re.compile(
    r"^(epub|html|txt|audio|DEBUG|INFO|WARNING|ERROR|\{title\} - \{author\}|\{fandom\}/\{title\} - \{author\}\.\{ext\}|Misc|0|% |)$"
)


def pseudo(text: str) -> str:
    """``text`` in the made-up language: accented and bracketed, with its {fields}, its "&" and the letter after it, and any tab and what follows it kept as they are."""
    pieces = re.split(r"(\{[^{}]*\}|&.|\t.*$|\n)", text)
    out = []
    for piece in pieces:
        if piece.startswith("{") or piece.startswith("&") or piece.startswith("\t") or piece == "\n":
            out.append(piece)
        else:
            out.append(piece.translate(ACCENTED))
    return OPEN + "".join(out) + CLOSE


@pytest.fixture
def made_up_language(tmp_path):
    """The made-up language, from the program's own template, in use for the test."""
    import polib

    template = polib.pofile(str(translation.template_path()), encoding="utf-8")
    language = polib.POFile()
    language.metadata = {
        "Language": "qq",
        "MIME-Version": "1.0",
        "Content-Type": "text/plain; charset=UTF-8",
        "Content-Transfer-Encoding": "8bit",
        "Plural-Forms": "nplurals=2; plural=(n != 1);",
    }
    for entry in template:
        made_up = polib.POEntry(msgid=entry.msgid, msgctxt=entry.msgctxt)
        if entry.msgid_plural:
            made_up.msgid_plural = entry.msgid_plural
            made_up.msgstr_plural = {0: pseudo(entry.msgid), 1: pseudo(entry.msgid_plural)}
        else:
            made_up.msgstr = pseudo(entry.msgid)
        language.append(made_up)
    path = tmp_path / "qq.po"
    language.save(str(path))
    loaded = translation.use_file(path)
    assert loaded.left_in_english == []
    return path


def shown_text(window) -> list[tuple[str, str]]:
    """(what, text) for everything a person can see or hear of ``window`` and every control in it, shown or not."""
    found = []

    def take(what, text):
        if text:
            found.append((what, text))

    def walk(control, path):
        kind = type(control).__name__
        where = f"{path} {kind}"
        if not isinstance(control, (wx.TextCtrl, wx.Notebook, wx.Panel, wx.ScrolledWindow)) or isinstance(control, wx.StaticBox):
            take(f"{where} label", control.GetLabel())
        if not isinstance(control, (wx.Panel, wx.ScrolledWindow, wx.Notebook)):
            take(f"{where} name", control.GetName())
        take(f"{where} tooltip", control.GetToolTipText())
        take(f"{where} help", control.GetHelpText())
        if isinstance(control, (wx.Choice, wx.ComboBox, wx.ListBox)):
            for number in range(control.GetCount()):
                take(f"{where} item {number}", control.GetString(number))
        for number, child in enumerate(control.GetChildren()):
            if isinstance(child, wx.TopLevelWindow):
                continue
            walk(child, f"{path}/{number}")

    if isinstance(window, wx.TopLevelWindow):
        take("title", window.GetTitle())
    for number, child in enumerate(window.GetChildren()):
        if not isinstance(child, wx.TopLevelWindow):
            walk(child, str(number))
    return found


# The names wx gives a control nobody named ("staticText", "text", "choice"...): wx's, not Ficary's words.
# wxPython hands these out as bytes.
WX_DEFAULT_NAMES = {
    value.decode() if isinstance(value, bytes) else value
    for value in (getattr(wx, name) for name in dir(wx) if name.endswith("NameStr"))
    if isinstance(value, (bytes, str))
}


def untranslated(found: list[tuple[str, str]]) -> list[str]:
    """The texts in ``found`` that are not in the made-up language and not exempt."""
    return [
        f"{what}: {text!r}"
        for what, text in found
        if OPEN not in text and not NOT_OURS.match(text) and not (what.endswith(" name") and text in WX_DEFAULT_NAMES)
    ]


@pytest.fixture
def main(wx_app, made_up_language):
    frame = gui.MainFrame(quiet=True)
    yield frame
    frame.stop_timers()
    frame.Destroy()


def test_the_menus_and_their_help_are_translated(main):
    bar = main.GetMenuBar()
    found = []
    for number in range(bar.GetMenuCount()):
        found.append((f"menu {number}", bar.GetMenuLabel(number)))
        menus = [bar.GetMenu(number)]
        while menus:
            menu = menus.pop()
            for item in menu.GetMenuItems():
                if item.IsSeparator():
                    continue
                found.append(("item", item.GetItemLabel().split("\t", 1)[0]))
                if item.GetHelp():
                    found.append((f"help of {item.GetItemLabel()!r}", item.GetHelp()))
                if item.GetSubMenu() is not None:
                    menus.append(item.GetSubMenu())

    assert untranslated(found) == []


def test_the_main_windows_title_and_tab_names_are_translated(main):
    notebook = main.notebook
    found = [("title", main.GetTitle())]
    found.extend((f"tab {number}", notebook.GetPageText(number)) for number in range(notebook.GetPageCount()))

    assert untranslated(found) == []


def test_the_add_story_window_is_translated(main):
    assert untranslated(shown_text(main.add_story_frame)) == []


def test_preferences_is_translated(main):
    dialog = PreferencesDialog(main, main.prefs, main)
    try:
        found = shown_text(dialog)
    finally:
        dialog.Destroy()

    assert untranslated(found) == []


def test_the_made_up_language_clashes_only_where_english_does(main):
    """The made-up language keeps every English Alt letter, so any clash it has that English hasn't is a label whose letter got lost or moved on the way through translation."""
    dialog = PreferencesDialog(main, main.prefs, main)
    try:
        screens = alt_letters.main_window_screens(main) + alt_letters.preferences_screens(dialog)
    finally:
        dialog.Destroy()
    made_up = {(number, clash.letter, clash.keys) for number, screen in enumerate(screens) for clash in alt_letters.clashes(screen)}
    translation.use_english()
    english_frame = gui.MainFrame(quiet=True)
    try:
        english_dialog = PreferencesDialog(english_frame, english_frame.prefs, english_frame)
        try:
            english_screens = alt_letters.main_window_screens(english_frame) + alt_letters.preferences_screens(english_dialog)
        finally:
            english_dialog.Destroy()
    finally:
        english_frame.stop_timers()
        english_frame.Destroy()
    english = {(number, clash.letter, clash.keys) for number, screen in enumerate(english_screens) for clash in alt_letters.clashes(screen)}

    assert len(screens) == len(english_screens)
    assert made_up == english
