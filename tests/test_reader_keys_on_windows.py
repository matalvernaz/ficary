"""On Windows, with real key presses: [ and ] move between chapters, Ctrl+Home and Ctrl+End reach the ends of a long story, Ctrl+Left and Right move by word, Ctrl+T goes to the chapter list, Ctrl+A then Ctrl+C copies the whole of a long story, a long story loads and grows in good time, and the reader's Alt letters reach what they say.

Windows' rich text box is the one NVDA reads, and it is the one that counts an emoji as two positions and takes seconds to lay out a long text (Paperback measured about 2 seconds a half million characters). Menu shortcuts on a bare key, as [ and ] are, go through Windows' own accelerator table, which the Linux run never sees. The keys are pressed as tests/test_alt_letters_on_windows.py presses them, with an event loop running while it waits. The timings are printed (pytest -rP shows them); what is asserted is that positions agree and nothing is lost.
"""

from __future__ import annotations

import sys
import time

import pytest

wx = pytest.importorskip("wx")

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows' own text box and accelerator table are the question")

from .test_alt_letters_on_windows import catch_presses, press_alt_and, pump  # noqa: E402
from .test_reader_continuous import (  # noqa: E402
    EMOJI,
    a_story,
    fifty_thousand,
    fingerprint,
    place_of_caret,
    put_on_clipboard,
    short,
    the_whole_story,
)


@pytest.fixture
def shown_reader(wx_app):
    from ficary.prefs import Prefs
    from ficary.reader.gui import ReaderFrame

    made = []

    def open_(source):
        reader = ReaderFrame(None, Prefs(), source)
        made.append(reader)
        reader.Show()
        reader.Raise()
        bring_to_front(reader)
        reader.text.SetFocus()
        pump(0.5)
        # Both: the focus wx reports is only this program's own, which a
        # window behind another program's still has.
        if not in_front(reader) or wx.Window.FindFocus() is not reader.text:
            pytest.skip("the reader's window could not come to the front, so key presses would go elsewhere")
        return reader

    yield open_
    for reader in made:
        if reader:
            reader.Destroy()
    pump(0.2)


def in_front(frame):
    """Whether ``frame`` is the window Windows sends key presses to."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    return (user32.GetForegroundWindow() or 0) == frame.GetHandle()


def bring_to_front(frame):
    """Make ``frame`` the window Windows sends key presses to. Raise alone isn't enough: after the earlier steps of the Windows checks had shown windows of their own, the first reader window opened behind and its first key press went elsewhere (the [ and ] test failed only in the full run). The other key tests call SetForegroundWindow; when Windows refuses that to a program not in front, joining the input of the window that is lets it through."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.AttachThreadInput.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.restype = wintypes.BOOL
    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    window = wintypes.HWND(frame.GetHandle())
    user32.SetForegroundWindow(window)
    pump(0.2)
    if in_front(frame):
        return
    ours = kernel32.GetCurrentThreadId()
    theirs = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
    joined = bool(theirs) and theirs != ours and user32.AttachThreadInput(ours, theirs, True)
    try:
        user32.BringWindowToTop(window)
        user32.SetForegroundWindow(window)
    finally:
        if joined:
            user32.AttachThreadInput(ours, theirs, False)
    pump(0.2)


def press(key, modifiers=wx.MOD_NONE):
    """Press a special key (Home, End, an arrow), with ``modifiers`` held."""
    wx.UIActionSimulator().Char(key, modifiers)
    pump(0.8)


def press_character(character):
    """Press the key that types ``character`` on this keyboard, found as Windows finds it, so [ is the key for [ and not virtual key 0x5B, which is the Windows key."""
    import ctypes

    user32 = ctypes.windll.user32
    found = user32.VkKeyScanW(ord(character))
    virtual_key = found & 0xFF
    assert virtual_key != 0xFF, f"no key types {character!r} here"
    assert (found >> 8) & 0xFF == 0, f"{character!r} needs Shift or AltGr on this keyboard"
    key_up = 0x2
    user32.keybd_event(virtual_key, 0, 0, 0)
    user32.keybd_event(virtual_key, 0, key_up, 0)
    pump(0.8)


def clipboard_text():
    """What is on the clipboard in Windows' own text format, line breaks as they are there (wx's own reading turns them into Linux ones)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    unicode_text = 13
    for _ in range(50):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise AssertionError("the clipboard stayed busy")
    try:
        handle = user32.GetClipboardData(unicode_text)
        if not handle:
            return None
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return None
        try:
            return ctypes.wstring_at(pointer)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def test_brackets_move_between_chapters_from_the_keyboard(shown_reader, monkeypatch):
    from ficary import announce

    said = []
    monkeypatch.setattr(announce, "announce", said.append)
    story = a_story(3, short, key="windows:brackets")
    reader = shown_reader(story)
    reader.text.SetInsertionPoint(reader.loaded.position_of(2, 15))
    press_character("]")
    assert place_of_caret(reader) == (3, 0)
    assert said and said[-1] == story.chapter_heading(3)
    press_character("[")
    assert place_of_caret(reader) == (2, 0)


def test_ctrl_left_and_right_move_by_word_again(shown_reader):
    reader = shown_reader(a_story(3, short, key="windows:words"))
    start = reader.loaded.position_of(2, 0) + reader.loaded.block(2).body_start
    reader.text.SetInsertionPoint(start)
    press(wx.WXK_RIGHT, wx.MOD_CONTROL)
    moved = reader.text.GetInsertionPoint()
    assert start < moved < start + 10
    # Still in chapter 2: the chapter didn't change.
    assert place_of_caret(reader)[0] == 2


def test_ctrl_home_and_end_reach_the_ends_of_a_long_story(shown_reader):
    reader = shown_reader(a_story(40, fifty_thousand, key="windows:ends"))
    reader._go_to(20, 10)
    pump(0.3)
    assert reader.loaded.first > 1 and reader.loaded.last < 40
    press(wx.WXK_END, wx.MOD_CONTROL)
    assert place_of_caret(reader) == (40, reader.loaded.block(40).length)
    press(wx.WXK_HOME, wx.MOD_CONTROL)
    assert place_of_caret(reader) == (1, 0)


def test_ctrl_t_goes_to_the_chapter_list_and_enter_goes_to_the_chapter_picked(shown_reader):
    reader = shown_reader(a_story(5, short, key="windows:chapter-list"))
    reader.text.SetInsertionPoint(reader.loaded.position_of(3, 5))
    pump(0.5)
    press(ord("T"), wx.MOD_CONTROL)
    assert wx.Window.FindFocus() is reader.chapter_list
    assert reader.chapter_list.GetFocusedItem() == 2
    assert reader.chapter_list.GetFirstSelected() == 2
    press(wx.WXK_DOWN)
    press(wx.WXK_RETURN)
    assert wx.Window.FindFocus() is reader.text
    assert place_of_caret(reader) == (4, 0)
    press(ord("T"), wx.MOD_CONTROL)
    assert reader.chapter_list.GetFocusedItem() == 3
    # Tab goes back to the text, with nothing selected and the caret where it was.
    press(wx.WXK_TAB)
    assert wx.Window.FindFocus() is reader.text
    start, end = reader.text.GetSelection()
    assert start == end
    assert place_of_caret(reader) == (4, 0)


def test_the_readers_alt_letters_open_its_menu_and_reach_its_controls(shown_reader):
    """From the story text, Alt+R opens the Reader menu and presses nothing, Alt+M goes to Reading mode, Alt+V presses Previous and Alt+S presses Stop. Until 2.22.0 Reading mode had R, and a label's letter wins over the menu bar's (tests/test_alt_letters_on_windows.py), so Alt+R went to Reading mode with the menu left shut; Previous shared P with Play / Pause and Stop shared T with Story text, so those letters only moved between the two."""
    reader = shown_reader(a_story(3, short, key="windows:alt-letters"))
    # Into chapter 2: at the very start of the story Previous is greyed out, and Windows passes over a greyed-out button's letter.
    reader.text.SetInsertionPoint(reader.loaded.position_of(2, 5))
    # Long enough for the follow timer to see the caret's chapter and ungrey Previous.
    pump(1.0)
    assert reader.btn_prev.IsEnabled() and reader.btn_stop.IsEnabled()
    pressed = []
    catch_presses(reader.btn_prev, pressed, "Previous")
    catch_presses(reader.btn_stop, pressed, "Stop")
    print()

    def from_the_text(letter):
        reader.text.SetFocus()
        pump(0.3)
        seen = press_alt_and(letter)
        focused = seen["focus"]
        print(f"Alt+{letter.upper()} from the story text: menu opened={seen['menu']}, cursor on {type(focused).__name__} {focused.GetName() if focused else None!r}, pressed so far {pressed}")
        return seen

    seen = from_the_text("r")
    assert seen["menu"], "Alt+R did not open the Reader menu"
    assert seen["focus"] is not reader.mode
    assert pressed == []

    seen = from_the_text("m")
    assert seen["focus"] is reader.mode
    assert not seen["menu"]

    seen = from_the_text("v")
    assert pressed == ["Previous"]
    assert not seen["menu"]

    seen = from_the_text("s")
    assert pressed == ["Previous", "Stop"]
    assert not seen["menu"]


def test_select_all_and_copy_copy_the_whole_of_a_long_story(shown_reader):
    """Ctrl+A selects only what is loaded, so Ctrl+C or Ctrl+Insert with all of it selected copies the whole story, as Paperback does, with the line breaks the box's own copy has. Letting go of Ctrl+A used to load the chapters before and throw the selection away."""
    story = a_story(40, fifty_thousand, key="windows:copy-all")
    reader = shown_reader(story)
    reader._go_to(20, 10)
    pump(0.3)
    first = reader.loaded.first
    assert first > 1 and reader.loaded.last < 40
    whole = the_whole_story(story).replace("\n", "\r\n")
    for copy_key in (ord("C"), wx.WXK_INSERT):
        put_on_clipboard("Not copied yet.")
        press(ord("A"), wx.MOD_CONTROL)
        assert reader.loaded.first == first
        start, end = reader.text.GetSelection()
        assert start == 0 and end >= reader.text.GetLastPosition()
        press(copy_key, wx.MOD_CONTROL)
        copied = clipboard_text()
        assert copied is not None and copied != "Not copied yet."
        assert fingerprint(copied) == fingerprint(whole)
    assert reader._place_now() == (20, 10)
    # Part of it is the box's own copy.
    heading = story.chapter_heading(20)
    start = reader.loaded.position_of(20, 0)
    reader.text.SetSelection(start, start + len(heading) + 2 + len("Part"))
    press(ord("C"), wx.MOD_CONTROL)
    assert clipboard_text() == f"{heading}\r\n\r\nPart"
    assert reader.loaded.first == first


def test_a_long_story_with_emoji_in_it_loads_grows_and_keeps_its_positions(shown_reader):
    """About a million words, with an emoji in every chapter: every position after one is two further on in Windows' box than Python counts."""

    def body(number):
        return f"Part {number} {EMOJI} begins.\n\n" + fifty_thousand(number) + "\n\n" + fifty_thousand(number)

    began = time.perf_counter()
    reader = shown_reader(a_story(60, body, key="windows:big"))
    opened = time.perf_counter() - began
    loaded = reader.loaded
    opened_size = loaded.end
    assert reader.text.GetLastPosition() == loaded.end
    for block in loaded.blocks:
        heading = block.heading
        assert reader.text.GetRange(block.start, block.start + loaded.measure(heading)) == heading

    near_the_end = loaded.end - 1000
    reader.text.SetInsertionPoint(near_the_end)
    began = time.perf_counter()
    reader._on_follow_timer(None)
    grew = time.perf_counter() - began
    assert reader.text.GetInsertionPoint() == near_the_end
    assert reader.text.GetLastPosition() == loaded.end
    added = loaded.blocks[-1]
    assert reader.text.GetRange(added.start, added.start + loaded.measure(added.heading)) == added.heading

    # The word just after chapter 55's emoji, counted the way the box
    # counts: two for the emoji. (A place between its two halves isn't
    # one Windows will put the caret on; it goes back to before it.)
    offset = loaded.measure(f"{reader.source.chapter_heading(55)}\n\nPart 55 {EMOJI} ")
    began = time.perf_counter()
    reader._go_to(55, offset)
    reloaded = time.perf_counter() - began
    assert place_of_caret(reader) == (55, offset)
    caret = reader.text.GetInsertionPoint()
    assert reader.text.GetRange(caret, caret + 6) == "begins"

    # What Ctrl+A then Ctrl+C does here: the whole story onto the clipboard.
    from ficary.reader import gui

    began = time.perf_counter()
    story_text = reader._whole_story_text()
    gathered = time.perf_counter() - began
    began = time.perf_counter()
    assert gui._put_on_clipboard(story_text)
    put = time.perf_counter() - began
    assert fingerprint(clipboard_text()) == fingerprint(story_text.replace("\n", "\r\n"))

    began = time.perf_counter()
    reader._bump_font(1)
    restyled = time.perf_counter() - began
    print(
        f"\nOpening (loading {opened_size:,} positions at first): {opened:.2f}s; "
        f"adding the next chapters: {grew:.2f}s; loading again around chapter 55: {reloaded:.2f}s; "
        f"a font change: {restyled:.2f}s; copying the whole story ({len(story_text):,} characters): "
        f"{gathered:.2f}s to gather, {put:.2f}s onto the clipboard"
    )
