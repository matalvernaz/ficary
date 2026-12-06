"""The reader shows a story as one continuous text, so a screen reader's say-all reads from one chapter straight into the next.

Matt, 2026-12-04: "every chapter opens in a separate panel, so once say all has finished one chapter I'd manually have to switch to the next one. Look at things like paperback for examples of how I want this to work." Paperback shows a book as one text and loads a long one a stretch at a time, adding to the end as the reader nears it; the reader now does the same (ficary/reader/document.py says how and why).

These open the story on the Reader tab of the real main window, as Ficary does, on Linux under xvfb and on the Windows runner (.github/workflows/windows-checks.yml), where the text box counts an emoji as two positions and is the one NVDA reads. A say-all is stood in for by moving the caret the way one does, and the follow timer by calling it.
"""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="builds real windows (run under xvfb-run -a)")

EMOJI = "\U0001F600"
FILLER = "The road went on, and the travellers went on along it. "


def a_story(count, body_of, *, key="test:the-long-road", unreadable=()):
    """A story of ``count`` chapters, each titled "Part N", with ``body_of(N)`` as its text: a paragraph for each stretch between blank lines."""
    from ficary.models import Chapter
    from ficary.reader.source import ReaderSourceError, StorySource

    def loader(number):
        if number in unreadable:
            raise ReaderSourceError(f"Chapter {number} is missing from the file")
        paragraphs = body_of(number).split("\n\n")
        return Chapter(number=number, title=f"Part {number}", html="".join(f"<p>{paragraph}</p>" for paragraph in paragraphs))

    return StorySource(
        title="The Long Road", author="Someone Writes", story_key=key,
        chapter_count=count, loader=loader,
        titles={number: f"Part {number}" for number in range(1, count + 1)},
    )


def short(number):
    return f"The text of part {number}, which is short."


def fifty_thousand(number):
    """About 50,000 characters, in paragraphs of about a thousand: forty chapters of it is well past what loads at once. (One paragraph of 50,000 makes GTK's text box take seconds over every move of the caret, which no real chapter does.)"""
    return f"Part {number} begins.\n\n" + "\n\n".join([FILLER * 20] * 45)


def run_the_event_loop(until, seconds=10.0):
    """Run a real event loop, idle time included (a destroyed window is only deleted when the program is next idle), until ``until()`` is true or ``seconds`` have gone. Returns whether it came true.

    What ``wx.CallAfter`` queued runs too, as the program's own idle time runs it: the reader queues its look at the caret after a key is let go that way, and the loop's own idle step doesn't run those.
    """
    import time

    import wx

    loop = wx.GUIEventLoop()
    running = wx.EventLoopActivator(loop)
    try:
        ends = time.monotonic() + seconds
        while time.monotonic() < ends:
            while loop.Pending():
                loop.Dispatch()
            wx.GetApp().ProcessPendingEvents()
            loop.ProcessIdle()
            if until():
                return True
            time.sleep(0.02)
        return until()
    finally:
        del running


@pytest.fixture
def open_reader(wx_app):
    """Opens a story on the Reader tab of a real main window, as the story list's Enter and Open reader do (MainFrame._show_reader), and gives back the tab's reader. One main window per test; opening another story puts away the one before, as Ficary does."""
    from ficary import gui

    main = gui.MainFrame()
    main.Show()
    opened = []

    def open_(source):
        main._show_reader(source)
        reader = main.reader_panel
        opened.append(reader)
        return reader

    yield open_
    # A test may have destroyed the main window itself.
    if main:
        if main.reader_panel is not None:
            main.reader_panel.close()
        main._clip_timer.Stop()
        main.Destroy()
    # Deleted for real, so the next test doesn't share the program with
    # readers whose timers are still going.
    run_the_event_loop(lambda: not main and not any(opened), seconds=5.0)


def close_story(reader):
    """Reader > Close story, as Ctrl+F4 on the Reader tab does."""
    reader._main._on_close_story()


def status_bar_text(reader):
    """What the main window's status bar says, which on the Reader tab starts with the chapter being read."""
    return reader._main.status_bar.GetStatusText()


def measure(reader, text):
    return reader.loaded.measure(text)


def text_at(reader, position, length):
    return reader.text.GetRange(position, position + length)


def place_of_caret(reader):
    return reader.loaded.locate(reader.text.GetInsertionPoint())


def press_char(reader, character):
    import wx

    event = wx.KeyEvent(wx.wxEVT_CHAR)
    event.SetUnicodeKey(ord(character))
    event.SetKeyCode(ord(character))
    event.SetEventObject(reader.text)
    reader.text.GetEventHandler().ProcessEvent(event)


def press_control_and(reader, key_code):
    import wx

    event = wx.KeyEvent(wx.wxEVT_KEY_DOWN)
    event.SetKeyCode(key_code)
    event.SetControlDown(True)
    event.SetEventObject(reader.text)
    reader.text.GetEventHandler().ProcessEvent(event)


def read_on_to_the_end(reader, rounds=200):
    """Move the caret near the end of what is loaded and let the follow timer run, as a say-all does, until the story's last chapter is in."""
    for _ in range(rounds):
        if reader.loaded.last == reader.source.chapter_count():
            return
        reader.text.SetInsertionPoint(reader.loaded.end - 100)
        reader._on_follow_timer(None)
    raise AssertionError("the last chapter never loaded")


@pytest.fixture
def spoken(monkeypatch):
    from ficary import announce

    said = []
    monkeypatch.setattr(announce, "announce", said.append)
    return said


# ── One text ─────────────────────────────────────────────────────


def test_the_whole_story_is_one_text_so_a_say_all_reads_on_into_the_next_chapter(open_reader):
    story = a_story(3, short)
    reader = open_reader(story)
    value = reader.text.GetValue()
    end_of_part_one = value.index(short(1)) + len(short(1))
    assert value.index(story.chapter_heading(2)) > end_of_part_one
    assert value.index(short(3)) > value.index(story.chapter_heading(3))


def test_every_chapter_is_where_the_reader_says_it_is(open_reader):
    """The reader's positions and the box's agree, past an emoji (two positions on Windows), a broken character (which Windows' box drops) and a Windows line break."""
    bodies = {
        1: f"Smile {EMOJI} and a broken � character.",
        2: "Line one.\r\nLine two.",
        3: "Plain to the end.",
    }
    reader = open_reader(a_story(3, bodies.get))
    assert reader.text.GetLastPosition() == reader.loaded.end
    for block in reader.loaded.blocks:
        assert text_at(reader, block.start, measure(reader, block.heading)) == block.heading
    last = reader.loaded.blocks[-1]
    tail = "to the end."
    assert text_at(reader, last.end - measure(reader, tail), measure(reader, tail)) == tail


def test_the_chapter_list_and_jump_to_follow_the_caret_as_a_say_all_moves_it(open_reader):
    story = a_story(4, short)
    reader = open_reader(story)
    reader.text.SetInsertionPoint(reader.loaded.position_of(3, 5))
    reader._on_follow_timer(None)
    assert reader.chapter_list.GetFirstSelected() == 2
    assert reader.jump.GetSelection() == 2
    assert story.chapter_heading(3) in status_bar_text(reader)
    assert reader.btn_prev.IsEnabled() and reader.btn_next.IsEnabled()
    reader.text.SetInsertionPoint(0)
    reader._on_follow_timer(None)
    assert not reader.btn_prev.IsEnabled() and reader.btn_next.IsEnabled()
    reader.text.SetInsertionPoint(reader.loaded.position_of(4, 5))
    reader._on_follow_timer(None)
    assert reader.btn_prev.IsEnabled() and not reader.btn_next.IsEnabled()


# ── A long story ─────────────────────────────────────────────────


def test_a_long_story_loads_a_stretch_and_adds_the_next_chapters_as_the_caret_nears_its_end(open_reader):
    reader = open_reader(a_story(40, fifty_thousand))
    loaded = reader.loaded
    assert loaded.first == 1
    assert loaded.last < 40
    starts = {block.number: block.start for block in loaded.blocks}
    last_before = loaded.last
    near_the_end = loaded.end - 1000
    reader.text.SetInsertionPoint(near_the_end)
    reader._on_follow_timer(None)
    assert loaded.last > last_before
    assert reader.text.GetInsertionPoint() == near_the_end
    assert reader.text.GetLastPosition() == loaded.end
    assert {block.number: block.start for block in loaded.blocks if block.number in starts} == starts
    added = loaded.block(last_before + 1)
    assert text_at(reader, added.start, measure(reader, added.heading)) == added.heading


def test_reading_on_reaches_the_last_chapter_without_loading_anything_again(open_reader):
    """Loading again moves every position, which would throw a say-all back to the top; reading forward only ever adds."""
    reader = open_reader(a_story(40, fifty_thousand))
    read_on_to_the_end(reader)
    assert reader.loaded.first == 1
    assert reader.text.GetLastPosition() == reader.loaded.end


def test_moving_back_near_the_start_of_what_is_loaded_loads_the_chapters_before(open_reader):
    reader = open_reader(a_story(40, fifty_thousand))
    reader._go_to(30)
    first = reader.loaded.first
    assert first > 1
    reader.text.SetInsertionPoint(reader.loaded.position_of(first, 40))
    reader._reload_if_behind()
    assert reader.loaded.first < first
    assert place_of_caret(reader) == (first, 40)


def test_ctrl_home_and_ctrl_end_go_to_the_ends_of_the_story_not_of_what_is_loaded(open_reader):
    import wx

    reader = open_reader(a_story(40, fifty_thousand))
    reader._go_to(20, 10)
    assert reader.loaded.first > 1 and reader.loaded.last < 40
    press_control_and(reader, wx.WXK_END)
    last = reader.loaded.block(40)
    assert place_of_caret(reader) == (40, last.length)
    press_control_and(reader, wx.WXK_HOME)
    assert place_of_caret(reader) == (1, 0)


def test_a_font_change_after_a_long_read_first_cuts_what_is_loaded_back(open_reader):
    """Laying out millions of characters again takes Windows' box tens of seconds; reading on costs it nothing."""
    reader = open_reader(a_story(40, fifty_thousand))
    read_on_to_the_end(reader)
    assert reader.loaded.has_grown()
    reader.text.SetInsertionPoint(reader.loaded.position_of(35, 77))
    reader._bump_font(1)
    assert not reader.loaded.has_grown()
    assert place_of_caret(reader) == (35, 77)


# ── Places ───────────────────────────────────────────────────────


def test_the_place_survives_closing_and_opening_again(open_reader):
    reader = open_reader(a_story(8, short, key="test:reopen"))
    reader.text.SetInsertionPoint(reader.loaded.position_of(5, 30))
    close_story(reader)
    reopened = open_reader(a_story(8, short, key="test:reopen"))
    assert place_of_caret(reopened) == (5, 30)


def test_a_place_saved_when_each_chapter_was_a_page_of_its_own_lands_on_the_same_words(open_reader):
    from ficary.reader.state import ReaderStateDB

    story = a_story(4, short, key="test:old-place")
    page_of_chapter_two = f"{story.chapter_heading(2)}\n\n{short(2)}"
    state = ReaderStateDB()
    state.save_position("test:old-place", 2, page_of_chapter_two.index("which"), title="The Long Road")
    state.close()
    reader = open_reader(story)
    assert text_at(reader, reader.text.GetInsertionPoint(), 5) == "which"


def test_a_bookmark_is_a_chapter_and_a_place_in_it_and_takes_you_back_there(open_reader, monkeypatch):
    import wx

    from ficary.reader.state import ReaderStateDB

    reader = open_reader(a_story(4, short, key="test:bookmark"))
    position = reader.loaded.position_of(3, measure(reader, reader.loaded.block(3).heading) + 9)
    reader.text.SetInsertionPoint(position)

    class NamedIt:
        def __init__(self, *args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def ShowModal(self):
            return wx.ID_OK

        def GetValue(self):
            return "Here"

    monkeypatch.setattr(wx, "TextEntryDialog", NamedIt)
    reader._on_add_bookmark(None)
    state = ReaderStateDB()
    marks = state.list_bookmarks("test:bookmark")
    state.close()
    assert [(mark.name, mark.chapter_number) for mark in marks] == [("Here", 3)]
    assert "part 3" in marks[0].excerpt
    reader._go_to(1)
    reader._go_to(marks[0].chapter_number, marks[0].char_offset)
    assert reader.text.GetInsertionPoint() == position


def test_a_bookmark_next_to_an_emoji_saves_whole_characters(open_reader, monkeypatch):
    """On Windows an emoji takes two positions, so an excerpt's ends can fall inside one. The excerpt is cut from the chapter's text by character, and is whole characters that can be saved. (Cut from the box by position it was too, on the Windows runner, 2026-12-04: this guards the cut, it didn't catch a bug.)"""
    import wx

    from ficary.reader.state import ReaderStateDB

    smiles = EMOJI * 60
    reader = open_reader(a_story(2, lambda number: f"{smiles} middle {smiles}", key="test:emoji-bookmark"))
    block = reader.loaded.block(1)
    middle = block.body_start + reader.loaded.measure(f"{smiles} mid")
    for nudge in range(4):
        reader.text.SetInsertionPoint(block.start + middle + nudge)

        class NamedIt:
            def __init__(self, *args):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def ShowModal(self):
                return wx.ID_OK

            def GetValue(self):
                return f"Mark {nudge}"

        monkeypatch.setattr(wx, "TextEntryDialog", NamedIt)
        reader._on_add_bookmark(None)
    state = ReaderStateDB()
    marks = state.list_bookmarks("test:emoji-bookmark")
    state.close()
    assert len(marks) == 4
    for mark in marks:
        assert "middle" in mark.excerpt
        mark.excerpt.encode("utf-8")


def test_a_chapter_that_cannot_be_read_says_so_and_the_story_reads_on_past_it(open_reader):
    from ficary.reader.state import ReaderStateDB

    reader = open_reader(a_story(3, short, key="test:unreadable", unreadable={2}))
    value = reader.text.GetValue()
    assert "couldn't read this chapter" in value
    assert short(3) in value
    reader._go_to(1, 7)
    reader._go_to(2, 5)
    # A place in the line saying so is not saved over the real one.
    state = ReaderStateDB()
    assert state.load_position("test:unreadable") == (1, 7)
    state.close()


# ── [ and ] ──────────────────────────────────────────────────────


def test_brackets_go_from_chapter_to_chapter_and_say_where_they_landed(open_reader, spoken):
    story = a_story(3, short)
    reader = open_reader(story)
    reader.text.SetInsertionPoint(reader.loaded.position_of(2, 15))
    press_char(reader, "]")
    assert place_of_caret(reader) == (3, 0)
    assert spoken[-1] == story.chapter_heading(3)
    press_char(reader, "[")
    assert place_of_caret(reader) == (2, 0)
    assert spoken[-1] == story.chapter_heading(2)


def test_back_from_the_middle_of_a_chapter_goes_to_its_own_start_first(open_reader, spoken):
    reader = open_reader(a_story(3, short))
    reader.text.SetInsertionPoint(reader.loaded.position_of(2, 15))
    press_char(reader, "[")
    assert place_of_caret(reader) == (2, 0)


def test_at_either_end_of_the_story_the_brackets_say_there_is_nothing_further(open_reader, spoken):
    reader = open_reader(a_story(2, short))
    reader.text.SetInsertionPoint(0)
    press_char(reader, "[")
    assert spoken[-1] == "No previous chapter."
    assert reader.text.GetInsertionPoint() == 0
    reader.text.SetInsertionPoint(reader.loaded.position_of(2, 3))
    press_char(reader, "]")
    assert spoken[-1] == "No next chapter."


def test_next_past_what_is_loaded_adds_it_rather_than_loading_everything_again(open_reader, spoken):
    reader = open_reader(a_story(40, fifty_thousand))
    last = reader.loaded.last
    reader.text.SetInsertionPoint(reader.loaded.position_of(last, 10))
    press_char(reader, "]")
    assert reader.loaded.first == 1
    assert place_of_caret(reader) == (last + 1, 0)


def test_the_chapter_keys_are_the_brackets_and_ctrl_left_and_right_move_by_word_again(open_reader):
    import wx

    reader = open_reader(a_story(2, short))
    items = reader._main.story_menu_items
    previous = items["previous_chapter"].GetAccel()
    following = items["next_chapter"].GetAccel()
    assert (previous.GetKeyCode(), previous.GetFlags()) == (ord("["), wx.ACCEL_NORMAL)
    assert (following.GetKeyCode(), following.GetFlags()) == (ord("]"), wx.ACCEL_NORMAL)
    for menu, _ in reader._main.GetMenuBar().GetMenus():
        for item in menu.GetMenuItems():
            accel = item.GetAccel()
            if accel is not None and accel.GetFlags() & wx.ACCEL_CTRL:
                assert accel.GetKeyCode() not in (wx.WXK_LEFT, wx.WXK_RIGHT), item.GetItemLabelText()


def test_the_text_box_is_named_for_the_whole_story(open_reader):
    reader = open_reader(a_story(2, short))
    assert reader.text.GetName() == "Story text"


# ── Ctrl+T, the chapter list ─────────────────────────────────────


def menu_items_with_shortcut(reader, key_code, flags):
    found = []
    for menu, _ in reader._main.GetMenuBar().GetMenus():
        for item in menu.GetMenuItems():
            accel = item.GetAccel()
            if accel is not None and (accel.GetKeyCode(), accel.GetFlags()) == (key_code, flags):
                found.append(item)
    return found


def test_ctrl_t_puts_the_chapter_list_on_the_chapter_being_read(open_reader):
    """Ctrl+T, which is Paperback's table of contents: Matt asked for it on 2026-12-04. It finds the chapter being read even when the list was left on another one (arrowed to and left without pressing Enter)."""
    import wx

    from ficary.prefs import KEY_READER_THEME

    reader = open_reader(a_story(6, short))
    reader.text.SetInsertionPoint(reader.loaded.position_of(4, 5))
    reader._on_follow_timer(None)
    reader.chapter_list.Select(0)
    reader.chapter_list.Focus(0)
    theme = reader.prefs.get(KEY_READER_THEME)
    [item] = menu_items_with_shortcut(reader, ord("T"), wx.ACCEL_CTRL)
    reader._main.ProcessCommand(item.GetId())
    assert reader.chapter_list.GetFirstSelected() == 3
    assert reader.chapter_list.GetFocusedItem() == 3
    assert reader.prefs.get(KEY_READER_THEME) == theme
    assert place_of_caret(reader) == (4, 5)


def test_cycle_theme_keeps_its_menu_item_and_gives_ctrl_t_up(open_reader):
    import wx

    reader = open_reader(a_story(2, short))
    assert reader._main.story_menu_items["cycle_theme"].GetAccel() is None
    [item] = menu_items_with_shortcut(reader, ord("T"), wx.ACCEL_CTRL)
    assert item.GetItemLabelText() == "Go to chapter list"


# ── Select all and copy ──────────────────────────────────────────


def key_up(reader, key_code, *, control=False, shift=False):
    """The release of a key in the text box, after the box has done what the key does."""
    import wx

    event = wx.KeyEvent(wx.wxEVT_KEY_UP)
    event.SetKeyCode(key_code)
    event.SetControlDown(control)
    event.SetShiftDown(shift)
    event.SetEventObject(reader.text)
    reader.text.GetEventHandler().ProcessEvent(event)


def put_on_clipboard(text):
    import wx

    assert wx.TheClipboard.Open()
    try:
        assert wx.TheClipboard.SetData(wx.TextDataObject(text))
    finally:
        wx.TheClipboard.Close()


def clipboard_text():
    import wx

    assert wx.TheClipboard.Open()
    try:
        data = wx.TextDataObject()
        if not wx.TheClipboard.GetData(data):
            return None
        return data.GetText()
    finally:
        wx.TheClipboard.Close()


def copy_as_the_keys_do(reader):
    """Ctrl+C or Ctrl+Insert in the text box, as far as the reader sees them: the copy event, sent the way wx sends it on each platform (GTK's own copy signal, Windows' copy message). True when the reader did the copying, False when it left it to the box. (wx's own Copy() can't be used: on GTK it only works on a one-line box.)"""
    import wx

    event = wx.ClipboardTextEvent(wx.wxEVT_TEXT_COPY, reader.text.GetId())
    event.SetEventObject(reader.text)
    return reader.text.GetEventHandler().ProcessEvent(event)


def fingerprint(text):
    """A long text's length and hash, so a failure doesn't print megabytes of story."""
    import hashlib

    if text is None:
        return None
    return len(text), hashlib.sha256(text.encode("utf-8")).hexdigest()


def the_whole_story(source):
    """Every chapter as the box shows it, from the story itself rather than from what the reader has loaded."""
    from ficary.reader.document import CHAPTER_SEPARATOR, make_block

    texts = []
    for number in range(1, source.chapter_count() + 1):
        chapter = source.load_chapter(number)
        texts.append(make_block(number, chapter.heading, chapter.text).text)
    return CHAPTER_SEPARATOR.join(texts)


def test_select_all_and_copy_in_a_long_story_copies_the_whole_story_and_keeps_the_place(open_reader):
    """Ctrl+A selects only what is loaded, so Copy with all of that selected puts the whole story on the clipboard, as Paperback does.

    It also used to lose the selection: Ctrl+A leaves the caret at the very start of what is loaded, so letting go of the key loaded the chapters before it, which threw the selection away and saved the place as the start of what had been loaded.
    """
    story = a_story(40, fifty_thousand, key="test:copy-all")
    reader = open_reader(story)
    reader._go_to(20, 10)
    first = reader.loaded.first
    assert first > 1 and reader.loaded.last < 40
    reader.text.SelectAll()
    key_up(reader, ord("A"), control=True)
    run_the_event_loop(lambda: False, seconds=1.0)
    assert reader.loaded.first == first
    start, end = reader.text.GetSelection()
    # Windows' box puts the end of select-all one past its last position.
    assert start == 0 and end >= reader.text.GetLastPosition()
    assert reader._place_now() == (20, 10)
    put_on_clipboard("Not copied yet.")
    assert copy_as_the_keys_do(reader)
    copied = clipboard_text()
    assert copied is not None and copied != "Not copied yet."
    from_the_start = copied.startswith(story.chapter_heading(1))
    to_the_end = story.chapter_heading(40) in copied
    assert from_the_start and to_the_end, f"copied {len(copied):,} characters, not the whole story"
    assert fingerprint(copied) == fingerprint(the_whole_story(story))
    close_story(reader)
    reopened = open_reader(a_story(40, fifty_thousand, key="test:copy-all"))
    assert place_of_caret(reopened) == (20, 10)


def test_selecting_back_to_the_start_of_what_is_loaded_keeps_the_selection(open_reader):
    """Shift+Ctrl+Home, or Shift and an arrow most of the way back: the caret is at the very start of what is loaded, which used to load the chapters before it and lose the selection."""
    import wx

    reader = open_reader(a_story(40, fifty_thousand))
    reader._go_to(20, 10)
    first = reader.loaded.first
    caret = reader.text.GetInsertionPoint()
    reader.text.SetSelection(0, caret)
    key_up(reader, wx.WXK_HOME, control=True, shift=True)
    run_the_event_loop(lambda: False, seconds=1.0)
    assert reader.loaded.first == first
    assert reader.text.GetSelection() == (0, caret)
    assert reader._place_now() == (20, 10)
    assert reader.chapter_list.GetFirstSelected() == 19


def test_copying_part_of_the_text_or_all_of_a_short_story_is_left_to_the_box(open_reader):
    """The box copies those itself (on Windows, tests/test_reader_keys_on_windows.py presses the keys and reads what lands on the clipboard)."""
    story = a_story(3, short)
    reader = open_reader(story)
    start = reader.loaded.position_of(2, 0)
    reader.text.SetSelection(start, start + measure(reader, story.chapter_heading(2)))
    assert not copy_as_the_keys_do(reader)
    reader.text.SelectAll()
    assert not copy_as_the_keys_do(reader)


# ── The app voice ────────────────────────────────────────────────


@pytest.fixture
def recorded_voice(monkeypatch):
    """The app voice, stood in for: what it was asked to read, and the reader's callbacks."""
    import wx

    from ficary.reader import gui as reader_gui

    started = []

    class RecordingController:
        def __init__(self, audio, **options):
            self.options = options
            self.active = True

        def start(self, text, chapter_number, start_offset=0):
            started.append((chapter_number, text, start_offset))

        def is_active(self):
            return self.active

        def pause(self):
            pass

        def resume(self):
            pass

        def stop(self):
            self.active = False

    monkeypatch.setattr(reader_gui, "LiveTTSController", RecordingController)
    monkeypatch.setattr(wx, "CallAfter", lambda function, *args: function(*args))
    return started


def start_the_voice(reader):
    reader.mode.SetSelection(1)
    reader._begin_playback("edge:test")


def test_the_app_voice_reads_from_the_caret_and_highlights_in_whichever_chapter_it_is(open_reader, recorded_voice):
    import wx

    from ficary.reader import theme

    reader = open_reader(a_story(3, short))
    second = reader.loaded.block(2)
    reader.text.SetInsertionPoint(second.start + second.body_start + 4)
    start_the_voice(reader)
    assert recorded_voice[-1] == (2, second.body, 4)
    reader._highlight_chunk(SimpleNamespace(start=4, end=12, index=0), reader._playback_gen)
    start = reader.loaded.body_position(2, 4)
    end = reader.loaded.body_position(2, 12)
    assert reader._highlighted == (start, end)
    style = wx.TextAttr()
    reader.text.GetStyle(start + 1, style)
    assert style.GetBackgroundColour() == wx.Colour(theme.palette(reader.prefs.get("reader_theme"))["hl_bg"])
    reader._clear_highlight()
    style = wx.TextAttr()
    reader.text.GetStyle(start + 1, style)
    assert style.GetBackgroundColour() == wx.Colour(theme.palette(reader.prefs.get("reader_theme"))["bg"])


def test_stop_leaves_the_caret_where_the_voice_got_to(open_reader, recorded_voice):
    reader = open_reader(a_story(3, short))
    reader.text.SetInsertionPoint(0)
    start_the_voice(reader)
    reader._highlight_chunk(SimpleNamespace(start=9, end=20, index=1), reader._playback_gen)
    reader._on_stop_tts(None)
    assert reader.text.GetInsertionPoint() == reader.loaded.body_position(1, 9)


def test_at_the_end_of_a_chapter_the_voice_reads_on_into_the_next_in_the_same_text(open_reader, recorded_voice):
    reader = open_reader(a_story(3, short))
    reader.prefs.set("reader_autoadvance", True)
    reader.text.SetInsertionPoint(0)
    start_the_voice(reader)
    whole = reader.text.GetValue()
    reader._on_tts_complete(0, reader._playback_gen)
    assert recorded_voice[-1] == (2, reader.loaded.block(2).body, 0)
    assert place_of_caret(reader) == (2, 0)
    assert reader.text.GetValue() == whole


def test_while_the_voice_reads_the_place_saved_is_the_voices(open_reader, recorded_voice):
    reader = open_reader(a_story(3, short, key="test:voice-place"))
    reader.text.SetInsertionPoint(0)
    start_the_voice(reader)
    reader._highlight_chunk(SimpleNamespace(start=9, end=20, index=1), reader._playback_gen)
    first = reader.loaded.block(1)
    assert reader._place_now() == (1, first.body_start + 9)


def test_text_selected_while_the_voice_reads_doesnt_stop_it_reading_on(open_reader, recorded_voice):
    """The app voice never moves the caret, so text selected before or during Play stays selected all the while it reads. Nothing is added to the text while text is selected, except ahead of the voice, and the place saved is still the voice's."""
    reader = open_reader(a_story(40, fifty_thousand, key="test:voice-selected"))
    last = reader.loaded.last
    reader.text.SetInsertionPoint(reader.loaded.position_of(last, 0))
    start_the_voice(reader)
    reader.text.SetSelection(0, 50)
    reader._highlight_chunk(SimpleNamespace(start=9, end=20, index=1), reader._playback_gen)
    reader._on_follow_timer(None)
    assert reader.loaded.last > last
    block = reader.loaded.block(last)
    assert reader._place_now() == (last, block.body_start + 9)
    assert reader.chapter_list.GetFirstSelected() == last - 1


def test_a_reader_destroyed_without_being_closed_stops_its_timer(open_reader):
    """The follow timer once outlived a window destroyed without being closed, and its next tick went to freed memory: the whole test run died of a bus error. The Reader tab goes that way with the main window destroyed without being closed."""
    reader = open_reader(a_story(2, short))
    timer = reader._follow_timer
    assert timer.IsRunning()
    main = reader._main
    main._clip_timer.Stop()
    main.Destroy()
    assert run_the_event_loop(lambda: not reader)
    # Its next tick finds the window gone and stops it.
    assert run_the_event_loop(lambda: not timer.IsRunning(), seconds=3.0)
