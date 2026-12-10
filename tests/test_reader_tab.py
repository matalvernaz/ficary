"""The reader is a tab of the main window while a story is open, instead of a window of its own.

Matt, 2026-12-05: "the reader acts weird. It doesn't have a menu bar, and somehow acts like part of the program and a different one at the same time. Shouldn't it be more integrated into the program as a whole?" He chose a Reader tab after the Watchlist, there while a story is open, with the reader's commands on the main window's Reader menu, Ctrl+F4 to close the story, and the app voice's controls working from any tab. Opening a story goes to the tab with the cursor in the text where it was left, and closing it goes back to the tab it was opened from, the cursor where it was. One story at a time: opening another puts the first away, its place saved.

[ and ], and keys the other tabs use (Ctrl+. stops downloads, Ctrl+Shift+A is Manage Abandoned Stories), are the Reader menu's only while the Reader tab shows. Left on the menu, a bracket pressed in the story list would turn the chapter of a story on a tab that doesn't show, and Windows gives Ctrl+. and Ctrl+Shift+A to whichever menu item has them; a bracket typed in a text box goes into the box either way. tests/test_reader_keys_on_windows.py presses them for real on the Windows runner.
"""

from __future__ import annotations

import os
import sys

import pytest

wx = pytest.importorskip("wx")

if not os.environ.get("DISPLAY"):
    pytest.skip("builds real windows (run under xvfb-run -a)", allow_module_level=True)

from ficary import activity  # noqa: E402
from ficary import gui  # noqa: E402

from .test_reader_continuous import a_story, place_of_caret, run_the_event_loop, short  # noqa: E402


@pytest.fixture
def main(wx_app, monkeypatch):
    """The main window, shown; its replies are in ``main.said`` and what reached the screen reader in ``main.heard``."""
    frame = gui.MainFrame()
    frame.Show()
    # Settled: just after it opens, the window puts the cursor in the story list's search box.
    run_the_event_loop(lambda: wx.Window.FindFocus() is frame.library_panel.search_ctrl, seconds=3.0)
    frame.said = []
    monkeypatch.setattr(frame, "_log_as_is", frame.said.append)
    frame.heard = []
    monkeypatch.setattr("ficary.announce.announce", frame.heard.append)
    yield frame
    if frame:
        if frame.reader_panel is not None:
            frame._on_close_story()
        frame._clip_timer.Stop()
        frame.Destroy()
    run_the_event_loop(lambda: not frame, seconds=5.0)


def tabs(main) -> list[str]:
    return [main.notebook.GetPageText(number) for number in range(main.notebook.GetPageCount())]


def showing(main) -> str:
    return main.notebook.GetPageText(main.notebook.GetSelection())


def cursor_on(window) -> bool:
    """Whether the cursor gets to ``window``, given the event loop a moment (GTK moves it a little later)."""
    return run_the_event_loop(lambda: wx.Window.FindFocus() is window, seconds=2.0)


def item_labelled(main, text):
    """The menu bar's item whose label reads ``text``, without its "&" and shortcut."""
    for menu, _title in main.GetMenuBar().GetMenus():
        for item in menu.GetMenuItems():
            if not item.IsSeparator() and item.GetItemLabelText() == text:
                return item
    raise AssertionError(f"no menu item {text!r}")


def shortcut(item) -> str:
    return item.GetItemLabel().partition("\t")[2]


def choose(main, item) -> None:
    main.ProcessCommand(item.GetId())


# The tab comes and goes with the story


def test_the_reader_tab_is_there_while_a_story_is_open(main):
    assert tabs(main) == ["Library", "Search", "Watchlist"]
    main._show_reader(a_story(3, short, key="tab:there"))
    assert tabs(main) == ["Library", "Search", "Watchlist", "Reader"]
    assert showing(main) == "Reader"
    assert cursor_on(main.reader_panel.text)
    main._on_close_story()
    assert tabs(main) == ["Library", "Search", "Watchlist"]
    assert main.reader_panel is None


def test_closing_the_story_goes_back_to_the_tab_it_came_from_with_the_cursor_where_it_was(main):
    ffn = main._open_search("ffn").panel_for("ffn")
    ffn.query_ctrl.SetFocus()
    assert cursor_on(ffn.query_ctrl)
    # Reader > Open reader works from any tab.
    main._show_reader(a_story(3, short, key="tab:back"))
    assert showing(main) == "Reader"
    choose(main, main.story_menu_items["close_story"])
    assert showing(main) == "Search"
    assert cursor_on(ffn.query_ctrl)


def test_closing_the_story_after_moving_between_tabs_still_goes_back_where_it_came_from(main, monkeypatch):
    """The tab it was opened from, not the last one shown before the Reader tab, with the cursor on the place remembered there. GTK's story list doesn't say reliably when it has the cursor, so the remembered place is set here, as tests/test_tabs.py sets it; the Windows checks move the real cursor."""
    story_list = main.library_panel.list_ctrl
    monkeypatch.setattr(main, "_remember_tab_focus", lambda event, page: None)
    main._tab_focus[main.library_panel] = story_list
    moves = []
    monkeypatch.setattr(story_list, "SetFocus", lambda: moves.append("story list"))
    main._show_reader(a_story(3, short, key="tab:came-from"))
    main._select_tab(main._watchlist_holder)
    main._select_tab(main.reader_panel)
    moves.clear()
    main._on_close_story()
    assert showing(main) == "Library"
    assert moves == ["story list"]


def test_closing_the_story_from_another_tab_leaves_that_tab_showing(main):
    """Close story from the menu while the Watchlist shows: the Reader tab goes, and the Watchlist and its cursor stay."""
    main._show_reader(a_story(3, short, key="tab:close-elsewhere"))
    main._on_watchlist_menu(None)
    watchlist = main.watchlist_panel.list_ctrl
    assert cursor_on(watchlist)
    main._on_close_story()
    assert tabs(main) == ["Library", "Search", "Watchlist"]
    assert showing(main) == "Watchlist"
    assert cursor_on(watchlist)


def test_opening_another_story_puts_the_first_away_with_its_place_saved(main):
    main._show_reader(a_story(6, short, key="tab:first"))
    first = main.reader_panel
    first.text.SetInsertionPoint(first.loaded.position_of(4, 10))
    main._show_reader(a_story(3, short, key="tab:second"))
    second = main.reader_panel
    assert second is not first
    assert not first
    assert tabs(main).count("Reader") == 1
    assert second.source.story_key == "tab:second"
    assert cursor_on(second.text)
    # The second came from the first's tab: closing it goes back where the first came from.
    main._on_close_story()
    assert showing(main) == "Library"
    main._show_reader(a_story(6, short, key="tab:first"))
    assert place_of_caret(main.reader_panel) == (4, 10)


def test_opening_the_open_story_again_keeps_its_place(main):
    """Enter on the story already open: the place it was read to, not the one it opened at."""
    main._show_reader(a_story(6, short, key="tab:again"))
    reader = main.reader_panel
    reader.text.SetInsertionPoint(reader.loaded.position_of(4, 10))
    main._show_reader(a_story(6, short, key="tab:again"))
    assert tabs(main).count("Reader") == 1
    assert place_of_caret(main.reader_panel) == (4, 10)


def test_closing_ficary_saves_the_place(wx_app):
    first = gui.MainFrame()
    first.Show()
    first._show_reader(a_story(6, short, key="tab:quit"))
    first.reader_panel.text.SetInsertionPoint(first.reader_panel.loaded.position_of(3, 7))
    first.Close()
    assert run_the_event_loop(lambda: not first, seconds=5.0)
    second = gui.MainFrame()
    try:
        second._show_reader(a_story(6, short, key="tab:quit"))
        assert place_of_caret(second.reader_panel) == (3, 7)
    finally:
        second._on_close_story()
        second._clip_timer.Stop()
        second.Destroy()
        run_the_event_loop(lambda: not second, seconds=5.0)


def test_a_story_that_cannot_be_opened_says_why_and_leaves_no_tab(main, monkeypatch):
    from ficary.reader import gui as reader_gui

    def broken(self):
        raise OSError("the file has gone")

    monkeypatch.setattr(reader_gui.ReaderPanel, "_populate_chapter_list", broken)
    main._show_reader(a_story(3, short, key="tab:broken"))
    assert main.reader_panel is None
    assert tabs(main) == ["Library", "Search", "Watchlist"]
    assert not [child for child in main.notebook.GetChildren() if isinstance(child, reader_gui.ReaderPanel)]
    assert main.said[-1] == "The reader couldn't open this story: the file has gone"
    assert main.heard[-1] == main.said[-1]


def test_a_story_that_cannot_be_opened_puts_the_open_one_away(main, monkeypatch):
    """The open story was put away before the new one was tried, so its tab goes too, not left there with a reader that has stopped."""
    from ficary.reader import gui as reader_gui

    main._show_reader(a_story(3, short, key="tab:put-away"))

    def broken(self):
        raise OSError("the file has gone")

    monkeypatch.setattr(reader_gui.ReaderPanel, "_populate_chapter_list", broken)
    main._show_reader(a_story(3, short, key="tab:broken-second"))
    assert main.reader_panel is None
    assert tabs(main) == ["Library", "Search", "Watchlist"]
    assert showing(main) == "Library"


@pytest.mark.parametrize("failing", ["get_engine", "_populate_chapter_list", "_restore_position"])
def test_a_story_that_fails_partway_to_open_lets_go_of_what_it_had_taken(main, monkeypatch, failing):
    """Whichever step fails, the audio engine before anything is opened or a step after: a reading-state database it opened is closed and a sleep timer it made is stopped before the main window says why, and nothing is saved over the place stored, as the story never got as far as showing it."""
    from ficary.reader import gui as reader_gui

    taken = []

    class State(reader_gui.ReaderStateDB):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.saved = []
            self.closed = False
            taken.append(self)

        def save_position(self, *args, **kwargs):
            self.saved.append(args)
            super().save_position(*args, **kwargs)

        def close(self):
            self.closed = True
            super().close()

    class Timer(reader_gui.SleepTimer):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.cancelled = False
            taken.append(self)

        def cancel(self):
            self.cancelled = True
            super().cancel()

    def broken(*args, **kwargs):
        raise OSError("the file has gone")

    monkeypatch.setattr(reader_gui, "ReaderStateDB", State)
    monkeypatch.setattr(reader_gui, "SleepTimer", Timer)
    if failing == "get_engine":
        monkeypatch.setattr(reader_gui, "get_engine", broken)
    else:
        monkeypatch.setattr(reader_gui.ReaderPanel, failing, broken)
    main._show_reader(a_story(3, short, key="tab:half-open"))
    assert main.said[-1] == "The reader couldn't open this story: the file has gone"
    states = [thing for thing in taken if isinstance(thing, State)]
    timers = [thing for thing in taken if isinstance(thing, Timer)]
    assert [state.closed for state in states] == [True] * len(states)
    assert [state.saved for state in states] == [[]] * len(states)
    assert [timer.cancelled for timer in timers] == [True] * len(timers)
    if failing != "get_engine":
        # Both were made before these steps, so the checks above weren't of nothing.
        assert len(states) == len(timers) == 1


def test_a_story_that_fails_after_its_soundscape_was_made_stops_it(main, monkeypatch):
    """The soundscape is made just before the reader says it has opened, which starts it playing; a failure there stops it again."""
    from ficary.reader import gui as reader_gui

    made = []

    class Soundscape:
        closed = False

        def close(self):
            self.closed = True

    def make(self):
        made.append(Soundscape())
        return made[-1]

    engine = reader_gui.get_engine()
    sent = []

    class Engine:
        """The audio engine, failing as the reader says it has opened."""

        def __getattr__(self, name):
            return getattr(engine, name)

        def emit(self, event):
            sent.append(event.kind)
            if event.kind is reader_gui.ReaderEvent.READER_OPENED:
                raise RuntimeError("no sound card")
            engine.emit(event)

    monkeypatch.setattr(reader_gui.ReaderPanel, "_make_soundscape_session", make)
    monkeypatch.setattr(reader_gui, "get_engine", Engine)
    main._show_reader(a_story(3, short, key="tab:half-open-soundscape"))
    assert main.said[-1] == "The reader couldn't open this story: no sound card"
    assert [soundscape.closed for soundscape in made] == [True]
    # It never said it had opened, so it doesn't say it has closed.
    assert reader_gui.ReaderEvent.READER_CLOSED not in sent


# A place that can't be saved


def a_full_disk(*args, **kwargs):
    import sqlite3

    raise sqlite3.OperationalError("database or disk is full")


def record_letting_go(monkeypatch, state) -> list:
    """Notes "the reading-state database" in the list returned when ``state`` is closed."""
    let_go = []
    close = state.close

    def closing():
        let_go.append("the reading-state database")
        close()

    monkeypatch.setattr(state, "close", closing)
    return let_go


UNSAVED = "The reader couldn't save your place in this story: database or disk is full"


def test_a_place_that_cannot_be_saved_is_said_and_the_storys_tab_still_goes(main, monkeypatch):
    """A full disk or a locked database as Close story saves the place: the rest of putting the story away is still done and its tab still goes, so Ficary never shows a story it says isn't open, and the status pane says the place wasn't saved."""
    main._show_reader(a_story(3, short, key="tab:unsaved"))
    state = main.reader_panel._state
    let_go = record_letting_go(monkeypatch, state)
    monkeypatch.setattr(state, "save_position", a_full_disk)
    main._on_close_story()
    assert main.reader_panel is None
    assert tabs(main) == ["Library", "Search", "Watchlist"]
    assert showing(main) == "Library"
    assert keys_now(main) == {**{text: "" for text in READER_TAB_KEYS}, **LENT_KEYS}
    assert let_go == ["the reading-state database"]
    assert main.said[-1] == UNSAVED


@pytest.mark.parametrize("failing_saves", [{1}, {2}], ids=["the first save fails", "the second save fails"])
def test_a_place_saved_by_one_of_the_two_saves_as_a_story_closes_is_not_said_to_be_lost(main, monkeypatch, failing_saves):
    """Close story saves the place twice, before the voice and the soundscape stop and after. One of the two failing (a database locked for a moment) still leaves the place saved, so nothing is said about it, and the story opens there again."""
    import sqlite3

    main._show_reader(a_story(6, short, key="tab:saved-once"))
    reader = main.reader_panel
    reader.text.SetInsertionPoint(reader.loaded.position_of(4, 10))
    state = reader._state
    save_position = state.save_position
    calls = []

    def save(*args, **kwargs):
        calls.append(args)
        if len(calls) in failing_saves:
            raise sqlite3.OperationalError("database is locked")
        return save_position(*args, **kwargs)

    monkeypatch.setattr(state, "save_position", save)
    main._on_close_story()
    assert len(calls) == 2
    assert [line for line in main.said if "couldn't save your place" in line] == []
    main._show_reader(a_story(6, short, key="tab:saved-once"))
    assert place_of_caret(main.reader_panel) == (4, 10)


def test_a_place_that_cannot_be_saved_still_lets_another_story_open(main, monkeypatch):
    main._show_reader(a_story(3, short, key="tab:unsaved-first"))
    monkeypatch.setattr(main.reader_panel._state, "save_position", a_full_disk)
    main._show_reader(a_story(3, short, key="tab:unsaved-second"))
    assert main.reader_panel.source.story_key == "tab:unsaved-second"
    assert tabs(main) == ["Library", "Search", "Watchlist", "Reader"]
    assert cursor_on(main.reader_panel.text)
    assert UNSAVED in main.said


def test_closing_ficary_with_a_place_that_cannot_be_saved_still_closes_it(wx_app, monkeypatch):
    monkeypatch.setattr("ficary.announce.announce", lambda text: None)
    frame = gui.MainFrame()
    try:
        frame.Show()
        frame._show_reader(a_story(3, short, key="tab:unsaved-quit"))
        state = frame.reader_panel._state
        let_go = record_letting_go(monkeypatch, state)
        monkeypatch.setattr(state, "save_position", a_full_disk)
        frame.Close()
        assert run_the_event_loop(lambda: not frame, seconds=5.0)
        assert let_go == ["the reading-state database"]
    finally:
        if frame:
            frame._clip_timer.Stop()
            frame.Destroy()
            run_the_event_loop(lambda: not frame, seconds=5.0)


def test_a_story_whose_soundscape_cannot_be_told_it_closed_is_still_put_away(main, monkeypatch):
    """The audio engine failing as Close story tells the soundscape (a sound card unplugged, say): the reading-state database is still let go of."""
    from ficary.reader import gui as reader_gui

    main._show_reader(a_story(3, short, key="tab:no-sound-card"))
    reader = main.reader_panel
    let_go = record_letting_go(monkeypatch, reader._state)
    engine = reader._engine

    class Engine:
        def __getattr__(self, name):
            return getattr(engine, name)

        def emit(self, event):
            if event.kind is reader_gui.ReaderEvent.READER_CLOSED:
                raise RuntimeError("no sound card")
            engine.emit(event)

    reader._engine = Engine()
    main._on_close_story()
    assert let_go == ["the reading-state database"]
    assert tabs(main) == ["Library", "Search", "Watchlist"]


def test_whatever_goes_wrong_putting_a_story_away_its_tab_goes(main, monkeypatch):
    """Whatever fails as a story is put away, opening another still opens it and Close story still takes the tab away with its keys: a tab left there would be a story Ficary says isn't open."""
    from ficary.reader import gui as reader_gui

    def failing(self):
        raise OSError("the voice's folder is still in use")

    main._show_reader(a_story(3, short, key="tab:failing-first"))
    monkeypatch.setattr(reader_gui.ReaderPanel, "close", failing)
    main._show_reader(a_story(3, short, key="tab:failing-second"))
    assert main.reader_panel.source.story_key == "tab:failing-second"
    assert tabs(main) == ["Library", "Search", "Watchlist", "Reader"]
    main._on_close_story()
    assert main.reader_panel is None
    assert tabs(main) == ["Library", "Search", "Watchlist"]
    assert keys_now(main) == {**{text: "" for text in READER_TAB_KEYS}, **LENT_KEYS}


def test_closing_ficary_when_putting_the_story_away_fails_still_closes_it(wx_app, monkeypatch):
    from ficary.reader import gui as reader_gui

    monkeypatch.setattr("ficary.announce.announce", lambda text: None)
    frame = gui.MainFrame()
    try:
        frame.Show()
        frame._show_reader(a_story(3, short, key="tab:failing-quit"))

        def failing(self):
            raise OSError("the voice's folder is still in use")

        monkeypatch.setattr(reader_gui.ReaderPanel, "close", failing)
        frame.Close()
        assert run_the_event_loop(lambda: not frame, seconds=5.0)
    finally:
        if frame:
            frame._clip_timer.Stop()
            frame.Destroy()
            run_the_event_loop(lambda: not frame, seconds=5.0)


# Its commands on the Reader menu


def test_with_no_story_open_the_storys_commands_say_how_to_open_one(main):
    for command in ("next_chapter", "add_bookmark", "play_pause", "set_sleep_timer", "close_story"):
        choose(main, main.story_menu_items[command])
        assert main.said[-1] == "No story is open in the reader. Press Enter on a story in the story list, or choose Open reader (Ctrl+R) on the Reader menu.", command
    assert tabs(main) == ["Library", "Search", "Watchlist"]
    assert showing(main) == "Library"


def test_a_reading_command_from_another_tab_shows_the_reader_tab(main):
    """Next chapter moves the cursor in the story, so the story shows."""
    main._show_reader(a_story(3, short, key="tab:next-from-library"))
    reader = main.reader_panel
    main._select_tab(main.library_panel)
    choose(main, main.story_menu_items["next_chapter"])
    assert showing(main) == "Reader"
    assert place_of_caret(reader) == (2, 0)


def test_the_app_voice_and_sleep_timer_work_from_any_tab_without_moving_the_cursor(main, monkeypatch):
    """Play/Pause, Stop reading and the sleep timer are for listening while doing something else."""
    main._show_reader(a_story(3, short, key="tab:voice-elsewhere"))
    reader = main.reader_panel
    started = []
    monkeypatch.setattr(reader, "_on_play_pause", lambda event: started.append("play"))
    main._select_tab(main.library_panel)
    story_list = main.library_panel.list_ctrl
    story_list.SetFocus()
    assert cursor_on(story_list)
    choose(main, main.story_menu_items["play_pause"])
    choose(main, main.story_menu_items["say_sleep_timer_status"])
    assert started == ["play"]
    assert main.said[-1] == "No sleep timer set."
    assert showing(main) == "Library"
    assert cursor_on(story_list)


def test_ctrl_w_is_still_the_watchlist_on_the_reader_tab(main):
    main._show_reader(a_story(3, short, key="tab:ctrl-w"))
    with_ctrl_w = [item for menu, _title in main.GetMenuBar().GetMenus() for item in menu.GetMenuItems() if shortcut(item) == "Ctrl+W"]
    assert [item.GetItemLabelText() for item in with_ctrl_w] == ["Manage Watchlist"]


# Keys that are the Reader tab's only while it shows


READER_TAB_KEYS = {
    "Previous chapter": "[",
    "Next chapter": "]",
    # The Library tab is to have its own Ctrl+F, for finding in its stories. Cmd+G and Cmd+Shift+G find again on a Mac, where wx writes Cmd as Ctrl.
    "Find...": "Ctrl+F",
    "Find next": "Ctrl+G" if sys.platform == "darwin" else "F3",
    "Find previous": "Ctrl+Shift+G" if sys.platform == "darwin" else "Shift+F3",
    "Stop reading": "Ctrl+.",
    "Soundscape for this story...": "Ctrl+Shift+A",
    "Close story": "Ctrl+F4",
}

LENT_KEYS = {
    "Stop downloads": "Ctrl+.",
    "Manage Abandoned Stories...": "Ctrl+Shift+A",
}


def keys_now(main) -> dict[str, str]:
    return {text: shortcut(item_labelled(main, text)) for text in [*READER_TAB_KEYS, *LENT_KEYS]}


def test_the_reader_tabs_keys_are_on_only_while_it_shows(main):
    off = {**{text: "" for text in READER_TAB_KEYS}, **LENT_KEYS}
    on = {**READER_TAB_KEYS, **{text: "" for text in LENT_KEYS}}
    assert keys_now(main) == off
    main._show_reader(a_story(3, short, key="tab:keys"))
    assert keys_now(main) == on
    # By the menu, as Ctrl+1 to 5 and Next Tab go.
    main._select_tab(main.search_area)
    assert keys_now(main) == off
    main._select_tab(main.reader_panel)
    assert keys_now(main) == on
    main._on_close_story()
    assert keys_now(main) == off


def test_the_keys_follow_a_tab_changed_from_the_tab_strip(main):
    """Ctrl+Tab and the tab strip's arrows change the tab through the notebook's own event, not _select_tab."""
    main._show_reader(a_story(3, short, key="tab:strip"))
    main.notebook.SetSelection(0)
    run_the_event_loop(lambda: showing(main) == "Library", seconds=2.0)
    assert keys_now(main)["Previous chapter"] == ""
    assert keys_now(main)["Stop downloads"] == "Ctrl+."
    main.notebook.SetSelection(3)
    run_the_event_loop(lambda: showing(main) == "Reader", seconds=2.0)
    assert keys_now(main)["Previous chapter"] == "["
    assert keys_now(main)["Stop downloads"] == ""


def items_by_key(main) -> dict[tuple[int, int], list[str]]:
    """Every menu item with a key, submenus' too, by the key (its modifiers and key code)."""
    found = {}
    menus = [menu for menu, _title in main.GetMenuBar().GetMenus()]
    while menus:
        menu = menus.pop()
        for item in menu.GetMenuItems():
            if item.GetSubMenu() is not None:
                menus.append(item.GetSubMenu())
            accel = item.GetAccel()
            if accel is not None and accel.GetKeyCode():
                found.setdefault((accel.GetFlags(), accel.GetKeyCode()), []).append(item.GetItemLabelText())
    return found


def test_no_two_menu_items_share_a_key_on_the_reader_tab_or_off_it(main):
    """The reader's own window had keys the main window uses: Ctrl+W (the Watchlist), Ctrl+. (Stop downloads) and Ctrl+Shift+A (Manage Abandoned Stories). A key two items share does only one of them."""
    main._show_reader(a_story(3, short, key="tab:shared-keys"))
    for page in (main.reader_panel, main.library_panel):
        main._select_tab(page)
        shared = {key: labels for key, labels in items_by_key(main).items() if len(labels) > 1}
        assert shared == {}, showing(main)


def test_off_the_reader_tab_a_bracket_is_left_to_the_box_with_the_cursor(main):
    """The accelerator wx makes from a menu label: with "[" off the Reader menu, nothing in the menu bar answers it."""
    main._show_reader(a_story(3, short, key="tab:bracket-left-alone"))
    main._select_tab(main.library_panel)
    for menu, _title in main.GetMenuBar().GetMenus():
        for item in menu.GetMenuItems():
            accel = item.GetAccel()
            if accel is not None:
                assert (accel.GetKeyCode(), accel.GetFlags()) not in ((ord("["), wx.ACCEL_NORMAL), (ord("]"), wx.ACCEL_NORMAL)), item.GetItemLabelText()


# The title and the status bar


def test_the_title_names_the_story_while_the_reader_tab_shows(main):
    usual = main.GetTitle()
    assert usual.startswith("Ficary ") and usual.endswith(" - Fanfiction Downloader & Reader")
    main._show_reader(a_story(3, short, key="tab:title"))
    from ficary import __version__

    assert main.GetTitle() == f"The Long Road - Ficary {__version__}"
    main._select_tab(main.library_panel)
    assert main.GetTitle() == usual
    main._select_tab(main.reader_panel)
    main._on_close_story()
    assert main.GetTitle() == usual


def test_the_status_bar_starts_with_the_chapter_while_the_reader_tab_shows(main):
    main._show_reader(a_story(3, short, key="tab:status"))
    reader = main.reader_panel
    reader.text.SetInsertionPoint(reader.loaded.position_of(2, 3))
    reader._on_follow_timer(None)
    heading = reader.source.chapter_heading(2)
    assert main.status_bar.GetStatusText() == f"{heading} (2 of 3)"
    with activity.Job("Updating 1 of 4: \"Lanterns\", chapter 2 of 9."):
        main._refresh_status_bar()
        assert main.status_bar.GetStatusText() == f"{heading} (2 of 3). Updating 1 of 4: \"Lanterns\", chapter 2 of 9."
        main._select_tab(main.library_panel)
        assert main.status_bar.GetStatusText() == "Updating 1 of 4: \"Lanterns\", chapter 2 of 9."
    activity.finished("Updated 4 stories.")
    main._refresh_status_bar()
    assert main.status_bar.GetStatusText() == "Updated 4 stories."
    # How the last job went is old news after the chapter.
    main._select_tab(main.reader_panel)
    assert main.status_bar.GetStatusText() == f"{heading} (2 of 3)"
    main._on_close_story()
    assert main.status_bar.GetStatusText() == "Updated 4 stories."
