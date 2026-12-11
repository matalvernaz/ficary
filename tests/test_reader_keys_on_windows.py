"""On Windows, with real key presses: [ and ] move between chapters, and on the other tabs turn none and are typed in boxes, Ctrl+Home and Ctrl+End reach the ends of a long story, Ctrl+Left and Right move by word, Ctrl+T goes to the chapter list, Ctrl+A then Ctrl+C copies the whole of a long story, a long story loads and grows in good time, the Reader tab's Alt letters reach what they say and leave the menus theirs, Ctrl+Tab reaches the Reader tab, Ctrl+F4 closes the story, Ctrl+. and Ctrl+Shift+A are the reader's on its tab and the other tabs' elsewhere, and Ctrl+F, F3 and Shift+F3 are the reader's Find on its tab, Ctrl+F is Find in Stories on the Library tab, and they are nothing elsewhere, with Find working from Ctrl+F to the match, past an emoji, and Find All's list, and Find in stories from Ctrl+F on the story list to the story, at its first match, and F3.

The story is open on the Reader tab of the real main window, as it is in Ficary; the reader was a window of its own until 2026-12-05.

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
    """Opens a story on the Reader tab of a main window of its own, brought to the front, with the cursor in the story's text."""
    from ficary import gui

    made = []

    def open_(source):
        main = gui.MainFrame()
        made.append(main)
        main.Show()
        main._show_reader(source)
        reader = main.reader_panel
        main.Raise()
        bring_to_front(main)
        reader.text.SetFocus()
        pump(0.5)
        # Both: the focus wx reports is only this program's own, which a
        # window behind another program's still has.
        if not in_front(main) or wx.Window.FindFocus() is not reader.text:
            pytest.skip("the main window could not come to the front, so key presses would go elsewhere")
        return reader

    yield open_
    for main in made:
        if main:
            if main.reader_panel is not None:
                main._on_close_story()
            main._clip_timer.Stop()
            main.Destroy()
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
    """Make ``frame`` the window Windows sends key presses to. Raise alone isn't enough: after the earlier steps of the Windows checks had shown windows of their own, the first reader window (as the reader was then) opened behind and its first key press went elsewhere (the [ and ] test failed only in the full run). The other key tests call SetForegroundWindow; when Windows refuses that to a program not in front, joining the input of the window that is lets it through."""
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


VK_SHIFT = 0x10
VK_CONTROL = 0x11


def press_character(character, *held):
    """Press the key that types ``character`` on this keyboard, found as Windows finds it, so [ is the key for [ and not virtual key 0x5B, which is the Windows key; with the keys ``held`` (VK_CONTROL, VK_SHIFT) down while it is pressed."""
    send_character(character, *held)
    pump(0.8)


def send_character(character, *held):
    """Press as press_character does, without waiting for the press to be handed out: from inside a window's own wait, which hands it out once the code that pressed it returns."""
    import ctypes

    user32 = ctypes.windll.user32
    found = user32.VkKeyScanW(ord(character))
    virtual_key = found & 0xFF
    assert virtual_key != 0xFF, f"no key types {character!r} here"
    assert (found >> 8) & 0xFF == 0, f"{character!r} needs Shift or AltGr on this keyboard"
    key_up = 0x2
    for key in held:
        user32.keybd_event(key, 0, 0, 0)
    user32.keybd_event(virtual_key, 0, 0, 0)
    user32.keybd_event(virtual_key, 0, key_up, 0)
    for key in reversed(held):
        user32.keybd_event(key, 0, key_up, 0)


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


def test_brackets_on_the_other_tabs_turn_no_chapters(shown_reader):
    """[ and ] are the Reader menu's keys only while the Reader tab shows. Left on the menu, from the story list they would turn the chapter of a story on a tab that doesn't show, and bring that tab up. In a text box Windows types them either way: with the keys left on the menu (a mutant run, 2026-12-05), both search boxes still got "[]", so the boxes are checked as well as the list."""
    story = a_story(3, short, key="windows:brackets-elsewhere")
    reader = shown_reader(story)
    main = reader._main
    reader.text.SetInsertionPoint(reader.loaded.position_of(2, 15))
    pump(0.3)
    ffn = main._open_search("ffn").panel_for("ffn")
    typed = {}
    for name, tab, box in (("the FFN query box", main.search_area, ffn.query_ctrl), ("the story list's search box", main.library_panel, main.library_panel.search_ctrl)):
        main._select_tab(tab, focus=False)
        box.SetValue("")
        box.SetFocus()
        pump(0.5)
        if wx.Window.FindFocus() is not box:
            pytest.skip("the test machine's window could not take the cursor")
        press_character("[")
        press_character("]")
        typed[name] = box.GetValue()
        box.SetValue("")
    print(f"\nTyped: {typed}")
    assert typed == {"the FFN query box": "[]", "the story list's search box": "[]"}
    assert place_of_caret(reader)[0] == 2
    main._select_tab(main.library_panel, focus=False)
    story_list = main.library_panel.list_ctrl
    story_list.SetFocus()
    pump(0.5)
    if wx.Window.FindFocus() is not story_list:
        pytest.skip("the test machine's window could not take the cursor")
    for character in "[]":
        press_character(character)
        print(f"{character} from the story list: tab {main.notebook.GetPageText(main.notebook.GetSelection())}, the story in chapter {place_of_caret(reader)[0]}")
        assert main.notebook.GetCurrentPage() is main.library_panel
        assert place_of_caret(reader)[0] == 2
    # Back on the Reader tab, they turn chapters again.
    main._select_tab(reader)
    pump(0.5)
    assert wx.Window.FindFocus() is reader.text
    press_character("]")
    assert place_of_caret(reader) == (3, 0)


def test_opening_a_story_puts_the_cursor_in_its_text_and_leaves_the_other_tabs_places_alone(wx_app):
    """Opening a story measures the Reader tab only: measuring every tab shows each in turn, and on Windows the cursor goes into each tab shown, which a screen reader can say. With every tab measured (a mutant run, 2026-12-05) it went through the story list, the FFN query box and the tab strip on its way to the story text; each tab's remembered place didn't change, as each was where the cursor went there, so every control the cursor reaches is recorded."""
    from ficary import gui

    main = gui.MainFrame()
    try:
        main.Show()
        main.Raise()
        bring_to_front(main)
        ffn = main._open_search("ffn").panel_for("ffn")
        ffn.query_ctrl.SetFocus()
        pump(0.5)
        if not in_front(main) or wx.Window.FindFocus() is not ffn.query_ctrl:
            pytest.skip("the main window could not come to the front, so key presses would go elsewhere")
        main._select_tab(main.library_panel, focus=False)
        story_list = main.library_panel.list_ctrl
        story_list.SetFocus()
        pump(0.5)
        remembered = {main.notebook.GetPageText(main.notebook.FindPage(page)): window for page, window in main._tab_focus.items()}
        # Every control the cursor goes to while the story opens, however briefly: a screen reader can say each.
        went = []

        def note(event):
            event.Skip()
            went.append(wx.Window.FindFocus())

        main.Bind(wx.EVT_CHILD_FOCUS, note)
        main._show_reader(a_story(3, short, key="windows:open"))
        pump(0.5)
        main.Unbind(wx.EVT_CHILD_FOCUS, handler=note)
        reader = main.reader_panel
        focused = wx.Window.FindFocus()
        now = {main.notebook.GetPageText(main.notebook.FindPage(page)): window for page, window in main._tab_focus.items() if page is not reader}
        other_tabs = [main.notebook.GetPage(number) for number in range(main.notebook.GetPageCount()) if main.notebook.GetPage(number) is not reader]
        on_other_tabs = [window for window in went if window is not None and any(window is page or page.IsDescendant(window) for page in other_tabs)]
        print(f"\nAfter opening: cursor on {type(focused).__name__} {focused.GetName() if focused else None!r}; on the way {[f'{type(window).__name__} {window.GetName()!r}' if window else None for window in went]}; remembered before {sorted(remembered)}, after {sorted(now)}")
        assert focused is reader.text
        assert on_other_tabs == []
        assert now["Search"] is ffn.query_ctrl
        assert now["Library"] is story_list
        assert now == remembered
    finally:
        if main.reader_panel is not None:
            main._on_close_story()
        main._clip_timer.Stop()
        main.Destroy()
        pump(0.2)


def test_ctrl_tab_reaches_the_reader_tab_and_goes_round_from_it(shown_reader):
    """The Reader tab is after the Watchlist while a story is open. Ctrl+Tab from the Watchlist shows it with the cursor back in the story's text, and from the text goes on round to the Library."""
    reader = shown_reader(a_story(3, short, key="windows:ctrl-tab"))
    main = reader._main
    main._on_watchlist_menu(None)
    pump(0.5)
    showing_before = main.notebook.GetPageText(main.notebook.GetSelection())
    wx.UIActionSimulator().Char(wx.WXK_TAB, wx.MOD_CONTROL)
    pump(1.0)
    focused = wx.Window.FindFocus()
    print(f"\nCtrl+Tab from {showing_before}: tab {main.notebook.GetPageText(main.notebook.GetSelection())}, cursor on {type(focused).__name__} {focused.GetName() if focused else None!r}")
    assert main.notebook.GetCurrentPage() is reader
    assert focused is reader.text
    wx.UIActionSimulator().Char(wx.WXK_TAB, wx.MOD_CONTROL)
    pump(1.0)
    focused = wx.Window.FindFocus()
    print(f"Ctrl+Tab from the story text: tab {main.notebook.GetPageText(main.notebook.GetSelection())}, cursor on {type(focused).__name__} {focused.GetName() if focused else None!r}")
    assert main.notebook.GetCurrentPage() is main.library_panel


def test_ctrl_f4_closes_the_story_and_the_cursor_goes_back_to_the_story_list(shown_reader):
    """Ctrl+F4 closes a document in a Windows program, and here closes the story: the Reader tab goes, and the cursor goes back to the tab the story was opened from, the Library here, where it last was there. Alt+F4 still quits Ficary."""
    reader = shown_reader(a_story(3, short, key="windows:ctrl-f4"))
    main = reader._main
    # The cursor's place on the Library tab: the story list. (Just opened, the window has it in the list's search box.)
    main._select_tab(main.library_panel, focus=False)
    main.library_panel.list_ctrl.SetFocus()
    pump(0.3)
    main._select_tab(reader)
    pump(0.3)
    assert wx.Window.FindFocus() is reader.text
    press(wx.WXK_F4, wx.MOD_CONTROL)
    focused = wx.Window.FindFocus()
    print(f"\nCtrl+F4 from the story text: reader open={main.reader_panel is not None}, tabs {[main.notebook.GetPageText(n) for n in range(main.notebook.GetPageCount())]}, cursor on {type(focused).__name__} {focused.GetName() if focused else None!r}")
    assert main.reader_panel is None
    assert main.notebook.GetCurrentPage() is main.library_panel
    assert [main.notebook.GetPageText(n) for n in range(main.notebook.GetPageCount())] == ["Library", "Search", "Watchlist"]
    assert focused is main.library_panel.list_ctrl


def test_ctrl_period_and_ctrl_shift_a_are_the_readers_on_its_tab_and_the_other_tabs_elsewhere(shown_reader):
    """Ctrl+. and Ctrl+Shift+A are Stop reading and Soundscape for this story while the Reader tab shows, as they were in the reader's own window, and Stop downloads and Manage Abandoned Stories on the other tabs. A key moves between the items by relabelling as the tab changes (MainFrame._show_whether_reading), and Windows gives a key to the item whose label has it, so what is asserted is the item each press reached. The items are caught instead of run: two of them open windows of their own."""
    reader = shown_reader(a_story(3, short, key="windows:lent-keys"))
    main = reader._main
    lent = {key: item for item, _label, key in main._keys_lent_to_the_reader_tab}
    items = {
        "Stop reading": main.story_menu_items["stop_reading"],
        "Soundscape for this story": main.story_menu_items["pick_soundscape"],
        "Stop downloads": lent["Ctrl+."],
        "Manage abandoned stories": lent["Ctrl+Shift+A"],
    }
    reached = []
    for name, item in items.items():
        # Bound last, this handler runs first, and it lets the event go no further.
        main.Bind(wx.EVT_MENU, lambda event, name=name: reached.append(name), id=item.GetId())
    keys = {"Ctrl+.": (".", (VK_CONTROL,)), "Ctrl+Shift+A": ("a", (VK_CONTROL, VK_SHIFT))}
    print()

    def press_from(where, control, key):
        control.SetFocus()
        pump(0.3)
        if wx.Window.FindFocus() is not control:
            pytest.skip("the test machine's window could not take the cursor")
        before = len(reached)
        character, held = keys[key]
        press_character(character, *held)
        got = reached[before:]
        print(f"{key} from {where} on the {main.notebook.GetPageText(main.notebook.GetSelection())} tab: reached {got}")
        return got

    assert press_from("the story text", reader.text, "Ctrl+.") == ["Stop reading"]
    assert press_from("the story text", reader.text, "Ctrl+Shift+A") == ["Soundscape for this story"]
    main._select_tab(main.library_panel, focus=False)
    story_list = main.library_panel.list_ctrl
    assert press_from("the story list", story_list, "Ctrl+.") == ["Stop downloads"]
    assert press_from("the story list", story_list, "Ctrl+Shift+A") == ["Manage abandoned stories"]
    # Back on the Reader tab, they are the reader's again.
    main._select_tab(reader)
    pump(0.3)
    assert press_from("the story text", reader.text, "Ctrl+.") == ["Stop reading"]
    assert press_from("the story text", reader.text, "Ctrl+Shift+A") == ["Soundscape for this story"]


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


def test_the_reader_tabs_alt_letters_reach_its_controls_and_leave_the_menus_theirs(shown_reader):
    """From the story text, Alt+R, Alt+V and Alt+S open the Reader, View and Search menus and press nothing, Alt+M goes to Reading mode, Alt+I presses Previous and Alt+O presses Stop, and from the chapter list Alt+Y goes to the story text. A label's letter wins over the menu bar's (tests/test_alt_letters_on_windows.py): until 2.22.0 Reading mode had R, so Alt+R went to Reading mode with the menu left shut, and in the reader's own window Previous had V and Stop had S, which on the tab would have pressed them instead of opening the View and Search menus. Story text took Y, off the T of the Status label below the tabs. From inside the Reader tab, as from inside the Library tab, Alt+T does nothing on Windows; it reaches the status pane only from the tab strip (found 2026-12-05), so it isn't pressed here."""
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

    for letter, menu in (("r", "Reader"), ("v", "View"), ("s", "Search")):
        seen = from_the_text(letter)
        assert seen["menu"], f"Alt+{letter.upper()} did not open the {menu} menu"
        assert pressed == []
    assert seen["focus"] is not reader.mode

    seen = from_the_text("m")
    assert seen["focus"] is reader.mode
    assert not seen["menu"]

    seen = from_the_text("i")
    assert pressed == ["Previous"]
    assert not seen["menu"]

    seen = from_the_text("o")
    assert pressed == ["Previous", "Stop"]
    assert not seen["menu"]

    reader.chapter_list.SetFocus()
    pump(0.3)
    seen = press_alt_and("y")
    assert seen["focus"] is reader.text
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


def test_ctrl_f_f3_and_shift_f3_are_the_readers_find_on_its_tab_ctrl_f_find_in_stories_on_the_library_tab_and_nothing_elsewhere(shown_reader):
    """Ctrl+F, F3 and Shift+F3 are the reader's Find, Find next and Find previous while the Reader tab shows. On the Library tab Ctrl+F is Find in Stories, and F3 and Shift+F3 are nothing; on the Search and Watchlist tabs all three are nothing. They move by relabelling as the tab changes (MainFrame._show_whether_reading), as Ctrl+. does, so what is asserted is the item each press reached. The items are caught instead of run: each opens a window."""
    reader = shown_reader(a_story(3, short, key="windows:find-keys"))
    main = reader._main
    items = {
        "Find": main.story_menu_items["find"],
        "Find next": main.story_menu_items["find_next"],
        "Find previous": main.story_menu_items["find_previous"],
        "Find in Stories": main.find_in_stories_item,
    }
    reached = []
    for name, item in items.items():
        # Bound last, this handler runs first, and it lets the event go no further.
        main.Bind(wx.EVT_MENU, lambda event, name=name: reached.append(name), id=item.GetId())
    keys = {
        "Ctrl+F": lambda: press_character("f", VK_CONTROL),
        "F3": lambda: press(wx.WXK_F3),
        "Shift+F3": lambda: press(wx.WXK_F3, wx.MOD_SHIFT),
    }
    print()

    def press_from(where, control, key):
        control.SetFocus()
        pump(0.3)
        if wx.Window.FindFocus() is not control:
            pytest.skip("the test machine's window could not take the cursor")
        before = len(reached)
        keys[key]()
        got = reached[before:]
        print(f"{key} from {where} on the {main.notebook.GetPageText(main.notebook.GetSelection())} tab: reached {got}")
        return got

    assert press_from("the story text", reader.text, "Ctrl+F") == ["Find"]
    assert press_from("the story text", reader.text, "F3") == ["Find next"]
    assert press_from("the story text", reader.text, "Shift+F3") == ["Find previous"]
    main._select_tab(main.library_panel, focus=False)
    story_list = main.library_panel.list_ctrl
    assert press_from("the story list", story_list, "Ctrl+F") == ["Find in Stories"]
    for key in ("F3", "Shift+F3"):
        assert press_from("the story list", story_list, key) == []
    ffn = main._open_search("ffn").panel_for("ffn")
    for key in keys:
        assert press_from("the search box", ffn.query_ctrl, key) == []
    # Back on the Reader tab, they are the reader's again.
    main._select_tab(reader)
    pump(0.3)
    assert press_from("the story text", reader.text, "F3") == ["Find next"]


FIND_STORY = {
    1: "A dragon slept under the hill.",
    2: "The second dragon was awake.",
    3: f"Smile {EMOJI}{EMOJI} at the dragon.",
}


def test_find_with_real_keys_from_ctrl_f_to_the_match_then_f3_and_find_all(shown_reader, monkeypatch):
    """As Matt will use it, with real key presses: Ctrl+F opens Find with the cursor in Find what, and typing and Enter find (Find Next is the default button). The window closes, and the cursor is back in the story's text with the match selected. F3 and Shift+F3 find on, past two emoji (four positions to Windows' text box, two to Python). Ctrl+F again starts with the last search in Find what, Alt+A is Find All, its list starts on the row after the match selected, and Enter there goes to the row's match. Each step in a window is taken from inside the window's own wait, where the keys arrive; a window still open after a while is closed, and the test fails."""
    from ficary import announce
    from ficary.reader.find_dialog import FindAllDialog, FindDialog

    said = []
    monkeypatch.setattr(announce, "announce", said.append)
    reader = shown_reader(a_story(3, lambda number: FIND_STORY[number], key="windows:find"))
    reader.text.SetInsertionPoint(0)
    pump(0.3)
    seen = {}

    def open_windows(kind):
        return [window for window in wx.GetTopLevelWindows() if isinstance(window, kind) and window.IsModal()]

    def close_what_is_left():
        for window in open_windows((FindDialog, FindAllDialog)):
            seen.setdefault("closed by the test", []).append(window.GetTitle())
            window.EndModal(wx.ID_CANCEL)

    def described(window):
        return f"{type(window).__name__} {window.GetName()!r}" if window else "nothing"

    def span(chapter):
        """Where "dragon" is in chapter ``chapter``, in the text box's positions."""
        index = reader.loaded.block(chapter).body.index("dragon")
        return reader.loaded.body_position(chapter, index), reader.loaded.body_position(chapter, index + len("dragon"))

    # Ctrl+F, "dragon", Enter.
    def type_and_press_enter():
        windows = open_windows(FindDialog)
        seen["find windows"] = len(windows)
        seen["cursor in Find what"] = bool(windows) and wx.Window.FindFocus() is windows[0].query_box
        # A key at a time, as the other tests here type: wxPython's UIActionSimulator.Text takes bytes, not text.
        for letter in "dragon":
            send_character(letter)
        wx.UIActionSimulator().Char(wx.WXK_RETURN)

    wx.CallLater(800, type_and_press_enter)
    guard = wx.CallLater(10000, close_what_is_left)
    press_character("f", VK_CONTROL)
    pump(0.5)
    guard.Stop()
    focused = wx.Window.FindFocus()
    print(f"\nCtrl+F, dragon, Enter: {seen}; selection {reader.text.GetSelection()}, dragon in chapter 1 at {span(1)}; cursor on {described(focused)}; said {said[-1:]}")
    assert seen == {"find windows": 1, "cursor in Find what": True}
    assert reader.text.GetSelection() == span(1)
    assert focused is reader.text
    assert said[-1] == "A dragon slept under the hill."

    for key, modifiers, chapter in ((wx.WXK_F3, wx.MOD_NONE, 2), (wx.WXK_F3, wx.MOD_NONE, 3), (wx.WXK_F3, wx.MOD_SHIFT, 2)):
        press(key, modifiers)
        selection = reader.text.GetSelection()
        print(f"{'Shift+' if modifiers else ''}F3: selection {selection} reads {reader.text.GetRange(*selection)!r}, dragon in chapter {chapter} at {span(chapter)}; said {said[-1:]}")
        assert selection == span(chapter)
        assert reader.text.GetRange(*selection) == "dragon"
        assert wx.Window.FindFocus() is reader.text

    # Ctrl+F, Alt+A, then Enter on the list's row.
    seen.clear()

    def press_enter_on_the_list():
        windows = open_windows(FindAllDialog)
        seen["find all windows"] = len(windows)
        if windows:
            results = windows[0].results
            seen["rows"] = results.GetItemCount()
            seen["on row"] = results.GetFirstSelected()
            seen["cursor on the list"] = wx.Window.FindFocus() is results
        wx.UIActionSimulator().Char(wx.WXK_RETURN)

    def find_all_with_alt_a():
        windows = open_windows(FindDialog)
        seen["filled in"] = windows[0].query_box.GetValue() if windows else None
        wx.UIActionSimulator().Char(ord("A"), wx.MOD_ALT)
        wx.CallLater(1500, press_enter_on_the_list)

    wx.CallLater(800, find_all_with_alt_a)
    guard = wx.CallLater(12000, close_what_is_left)
    press_character("f", VK_CONTROL)
    pump(0.5)
    guard.Stop()
    focused = wx.Window.FindFocus()
    print(f"Ctrl+F, Alt+A, Enter: {seen}; selection {reader.text.GetSelection()}, dragon in chapter 3 at {span(3)}; cursor on {described(focused)}; said {said[-1:]}")
    # On chapter 2's dragon, so the list starts on chapter 3's row.
    assert seen == {"filled in": "dragon", "find all windows": 1, "rows": 3, "on row": 2, "cursor on the list": True}
    assert reader.text.GetSelection() == span(3)
    assert focused is reader.text


def test_find_in_stories_with_real_keys_from_ctrl_f_on_the_story_list_to_the_story_and_f3(wx_app, monkeypatch, tmp_path):
    """As Matt will use it, with real key presses: Ctrl+F on the story list opens Find in stories with the cursor in Find what; typing and Enter search (Find is the default button), and the cursor lands on the first story found; Enter there, which the window takes before its default button can, opens the story on the Reader tab with its first match selected and said; F3 goes on to its next match. Each step in the window is taken from inside the window's own wait, where the keys arrive; a window still open after a while is closed, and the test fails."""
    from ficary import announce, gui
    from ficary.library.find_dialog import FindInStoriesDialog

    from .test_library_text_search import _add, _root, _story_file, _write

    said = []
    monkeypatch.setattr(announce, "announce", said.append)
    root = _root(tmp_path)
    _write(root, "hills.txt", _story_file("A dragon slept under the hill.", "Nobody woke the dragon."))
    _add(root, "https://example.com/s/1", "hills.txt", title="Hills", author="Ann")
    main = gui.MainFrame()
    try:
        main.Show()
        main.library_panel.reload()
        main.Raise()
        bring_to_front(main)
        story_list = main.library_panel.list_ctrl
        story_list.SetFocus()
        pump(0.5)
        if not in_front(main) or wx.Window.FindFocus() is not story_list:
            pytest.skip("the main window could not come to the front, so key presses would go elsewhere")
        seen = {}

        def the_window():
            windows = [window for window in wx.GetTopLevelWindows() if isinstance(window, FindInStoriesDialog) and window.IsModal()]
            return windows[0] if windows else None

        def enter_on_the_first_story(tries):
            window = the_window()
            if window is None:
                return
            if main.find_in_stories.outcome is None or not window.filled():
                if tries:
                    wx.CallLater(250, enter_on_the_first_story, tries - 1)
                return
            seen["rows"] = window.results.GetItemCount()
            seen["on row"] = window.results.GetFirstSelected()
            seen["cursor on the results"] = wx.Window.FindFocus() is window.results
            wx.UIActionSimulator().Char(wx.WXK_RETURN)

        def type_and_press_enter():
            window = the_window()
            seen["windows"] = 0 if window is None else 1
            seen["cursor in Find what"] = window is not None and wx.Window.FindFocus() is window.query_box
            # A key at a time, as the other tests here type.
            for letter in "dragon":
                send_character(letter)
            wx.UIActionSimulator().Char(wx.WXK_RETURN)
            wx.CallLater(500, enter_on_the_first_story, 60)

        def close_what_is_left():
            window = the_window()
            if window is not None:
                seen["closed by the test"] = True
                window.EndModal(wx.ID_CANCEL)

        wx.CallLater(800, type_and_press_enter)
        guard = wx.CallLater(25000, close_what_is_left)
        press_character("f", VK_CONTROL)
        pump(1.0)
        guard.Stop()
        reader = main.reader_panel

        def span(nth):
            body = reader.loaded.block(1).body
            index = -1
            for _ in range(nth + 1):
                index = body.index("dragon", index + 1)
            return reader.loaded.body_position(1, index), reader.loaded.body_position(1, index + len("dragon"))

        focused = wx.Window.FindFocus()
        print(f"\nCtrl+F, dragon, Enter, Enter: {seen}; reader open={reader is not None}; selection {reader.text.GetSelection() if reader else None}; cursor on {type(focused).__name__ if focused else None}; said {said[-2:]}")
        assert seen == {"windows": 1, "cursor in Find what": True, "rows": 1, "on row": 0, "cursor on the results": True}
        assert reader is not None
        assert reader.text.GetSelection() == span(0)
        assert focused is reader.text
        assert said[-1] == "A dragon slept under the hill."
        press(wx.WXK_F3)
        print(f"F3: selection {reader.text.GetSelection()}, the second dragon at {span(1)}; said {said[-1:]}")
        assert reader.text.GetSelection() == span(1)
        assert said[-1] == "Nobody woke the dragon."
    finally:
        if main:
            if main.reader_panel is not None:
                main._on_close_story()
            main._clip_timer.Stop()
            main.Destroy()
        pump(0.2)
