"""On Windows, the menu bar's Alt letters work from the main window's tabs, and the controls' own letters still work.

A control's Alt letter on the tab showing beats the menu bar's: Windows' dialog manager sees the key first. Found here with real key presses on the Windows runner (2026-12-01): with the cursor in FFN's query box, Alt+S opened the Search menu (nothing on the form used S), Alt+G went to the Genre box, and Alt+R went to the Rating box with the Reader menu left shut. With the search form a tab of the main window, Alt+E pressed Search instead of opening the Edit menu.

Matt was asked which way to go; the recommended answer, taken while he was away: buttons and check boxes get letters no menu uses, labels keep theirs (tests/test_alt_letters.py holds every tab to it). So here: Alt+E opens a menu from FFN's form and presses nothing, Alt+A presses Search, Alt+R still goes to Rating, Alt+S opens a menu from AO3's form and leaves Single-chapter only as it was, and Alt+F opens a menu from the Watchlist tab without refreshing it. A press is caught before it does anything, so no search is made and nothing is read from disk.

Two first tries (posting the window the messages for Alt and a letter, then pressing the keys) did nothing at all: a plain yield on Windows hands out no key press while no event loop is running, as the visual walk found. The keys are pressed as the walk presses them, with an event loop running while it waits.
"""

from __future__ import annotations

import ctypes
import os
import sys
import time

import pytest

wx = pytest.importorskip("wx")

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows' own dialog manager is the question")

GUI_INMENUMODE = 0x4


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32), ("flags", ctypes.c_uint32),
        ("hwndActive", ctypes.c_void_p), ("hwndFocus", ctypes.c_void_p),
        ("hwndCapture", ctypes.c_void_p), ("hwndMenuOwner", ctypes.c_void_p),
        ("hwndMoveSize", ctypes.c_void_p), ("hwndCaret", ctypes.c_void_p),
        ("rcCaret", ctypes.c_long * 4),
    ]


def in_a_menu() -> bool:
    info = GUITHREADINFO()
    info.cbSize = ctypes.sizeof(GUITHREADINFO)
    ctypes.windll.user32.GetGUIThreadInfo(0, ctypes.byref(info))
    return bool(info.flags & GUI_INMENUMODE) or bool(info.hwndMenuOwner)


def pump(seconds: float) -> None:
    """Run an event loop for ``seconds``, so key presses and timers are handed out (tools/visual_walk.py's wait_for_input says why a yield won't do)."""
    loop = wx.GUIEventLoop()
    running = wx.EventLoopActivator(loop)
    try:
        ends = time.monotonic() + seconds
        while time.monotonic() < ends:
            while loop.Pending() and time.monotonic() < ends:
                loop.Dispatch()
            loop.ProcessIdle()
            wx.GetApp().ProcessPendingEvents()
            time.sleep(0.02)
    finally:
        del running


def press_alt_and(letter: str) -> dict:
    """Press Alt and ``letter`` on the keyboard, and say what came of it: whether a menu opened (closed again straight away), and where the cursor is after."""
    seen = {"menu": False}

    def look_and_close_any_menu():
        if in_a_menu():
            seen["menu"] = True
            ctypes.windll.user32.EndMenu()

    wx.UIActionSimulator().Char(ord(letter.upper()), wx.MOD_ALT)
    # A menu opened by it runs its own loop until it closes: look from a
    # timer inside that loop, and close it.
    for delay in (300, 700, 1200):
        wx.CallLater(delay, look_and_close_any_menu)
    pump(2.0)
    look_and_close_any_menu()
    pump(0.3)
    seen["focus"] = wx.Window.FindFocus()
    return seen


def check_boxes_in(window) -> list:
    found = []
    for child in window.GetChildren():
        if isinstance(child, wx.CheckBox):
            found.append(child)
        found.extend(check_boxes_in(child))
    return found


def catch_presses(button, pressed: list, name: str) -> None:
    """Note a press of ``button`` in ``pressed`` instead of doing what it does: bound last, this handler runs first, and it lets the event go no further."""
    button.Bind(wx.EVT_BUTTON, lambda event: pressed.append(name))


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a desktop")
def test_menu_letters_open_menus_from_the_tabs_and_control_letters_still_work(wx_app):
    from ficary import gui

    frame = gui.MainFrame()
    try:
        frame.Show()
        frame.Raise()
        ctypes.windll.user32.SetForegroundWindow(frame.GetHandle())
        pressed = []

        def from_(control, letter):
            control.SetFocus()
            pump(0.3)
            if wx.Window.FindFocus() is not control:
                pytest.skip("the test machine's window could not take the cursor")
            seen = press_alt_and(letter)
            focused = seen["focus"]
            print(f"Alt+{letter.upper()} from {control.GetName()!r}: menu opened={seen['menu']}, cursor on {type(focused).__name__} {focused.GetName() if focused else None!r}, pressed so far {pressed}")
            return seen

        ffn = frame._open_search("ffn").panel_for("ffn")
        catch_presses(ffn.search_btn, pressed, "Search")
        pump(0.5)
        print()

        seen = from_(ffn.query_ctrl, "e")
        assert seen["menu"], "Alt+E did not open the Edit menu from FFN's form"
        assert pressed == []

        seen = from_(ffn.query_ctrl, "a")
        assert pressed == ["Search"], "Alt+A did not press Search"
        assert not seen["menu"]

        seen = from_(ffn.query_ctrl, "r")
        assert isinstance(seen["focus"], wx.Choice) and seen["focus"].GetName() == "Rating", "Alt+R no longer goes to FFN's Rating box"
        assert not seen["menu"]

        ao3 = frame._open_search("ao3").panel_for("ao3")
        pump(0.5)
        boxes = check_boxes_in(ao3)
        assert boxes, "AO3's form has no check box to watch"
        before = [box.GetValue() for box in boxes]
        seen = from_(ao3.query_ctrl, "s")
        assert seen["menu"], "Alt+S did not open the Search menu from AO3's form"
        assert [box.GetValue() for box in boxes] == before

        watchlist = frame._show_watchlist_tab()
        frame._select_tab(frame._watchlist_holder)
        catch_presses(watchlist.refresh_btn, pressed, "Refresh")
        pump(0.5)
        seen = from_(watchlist.list_ctrl, "f")
        assert seen["menu"], "Alt+F did not open the File menu from the Watchlist tab"
        assert pressed == ["Search"]
    finally:
        frame._clip_timer.Stop()
        frame.Destroy()


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a desktop")
def test_a_preferences_tab_names_alt_letter_does_nothing(wx_app):
    """Alt and the letter of another Preferences tab's name ("L&ibrary") leaves the tab and the cursor where they were, and a letter a tab's name shares with a field on the page goes to the field. Found on the Windows runner (2026-12-04), so ficary/alt_letters.py leaves the tab names out of a page's clashes; if this starts failing, they count."""
    from ficary.preferences import PreferencesDialog
    from ficary.prefs import Prefs

    dialog = PreferencesDialog(None, Prefs())
    try:
        dialog.Show()
        dialog.Raise()
        ctypes.windll.user32.SetForegroundWindow(dialog.GetHandle())
        pump(0.5)
        notebook = dialog.notebook
        field = dialog.name_template_ctrl
        field.SetFocus()
        pump(0.3)
        if wx.Window.FindFocus() is not field:
            pytest.skip("the test machine's window could not take the cursor")
        print()
        print(f"page names as Windows has them: {[notebook.GetPageText(number) for number in range(notebook.GetPageCount())]}")

        seen = press_alt_and("i")
        focused = seen["focus"]
        print(f"Alt+I from the General tab's first field: tab {notebook.GetSelection()}, cursor on {type(focused).__name__} {focused.GetName() if focused else None!r}")
        assert notebook.GetSelection() == 0, "Alt+I switched to the Library tab: tab names' letters work now, so count them in ficary/alt_letters.py"
        assert focused is field

        seen = press_alt_and("w")
        focused = seen["focus"]
        print(f"Alt+W (&Warn before closing on the page, &Watchlist a tab): tab {notebook.GetSelection()}, cursor on {type(focused).__name__} {focused.GetName() if focused else None!r}")
        assert notebook.GetSelection() == 0
        assert focused is dialog.confirm_close_ctrl
    finally:
        dialog.Destroy()
