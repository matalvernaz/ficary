"""Which wins on Windows when a control on a tab and the menu bar have the same Alt letter.

wxWidgets' source says a panel's Alt letter is tried before the menu bar's (Windows' dialog manager sees it first), so a control's letter would hide a menu's while that control is on the screen. The Search tab (2026-12-01) puts the search forms, which use most of the menu bar's letters, beside it. This presses real keys on FFN's form, with the cursor in its query box: Alt+S, which only the Search menu has, shows what a menu's letter does; Alt+G, which only the form's Genre box has, shows what a control's letter does; Alt+R, which both the Rating box and the Reader menu have, is the question.

Two first tries (posting the window the messages for Alt and a letter, then pressing the keys) did nothing at all, not even open a menu for a letter only the menu bar had: a plain yield on Windows hands out no key press while no event loop is running, as the visual walk found, so the presses sat unread. This presses the keys as the walk does, with an event loop running while it waits.

It reports what happened rather than requiring an answer, since either answer is the fact being looked for.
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
    focused = wx.Window.FindFocus()
    seen["focus"] = f"{type(focused).__name__} {focused.GetName() if focused else None!r}"
    return seen


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a desktop")
def test_which_wins_a_controls_alt_letter_or_the_menu_bars(wx_app):
    from ficary import gui

    frame = gui.MainFrame()
    try:
        frame.Show()
        frame.Raise()
        ctypes.windll.user32.SetForegroundWindow(frame.GetHandle())
        ffn = frame._open_search("ffn").panel_for("ffn")
        pump(0.5)
        results = {}
        for letter, what in (
            ("s", "the Search menu only"),
            ("g", "FFN's Genre box only"),
            ("r", "FFN's Rating box and the Reader menu"),
        ):
            ffn.query_ctrl.SetFocus()
            pump(0.3)
            if wx.Window.FindFocus() is not ffn.query_ctrl:
                pytest.skip("the test machine's window could not take the cursor")
            results[letter] = (what, press_alt_and(letter))
        print()
        for letter, (what, seen) in results.items():
            print(f"Alt+{letter.upper()} ({what}): menu opened={seen['menu']}, cursor on {seen['focus']}")
    finally:
        frame._clip_timer.Stop()
        frame.Destroy()
