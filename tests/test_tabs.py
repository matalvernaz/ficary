"""The main window's three tabs: Library, Search and Watchlist.

The search (a window per site until 2.20.38, one window after) and the watchlist were windows of their own until the main window took them in as tabs (2026-12-01), the last of the three steps Matt approved when he asked whether Ficary should really open so many windows. Ctrl+L, Ctrl+1 to 5 and Ctrl+W go to their tab from anywhere; View > Next Tab and Previous Tab (Ctrl+Page Down and Up) work from anywhere in the window, the status pane included; each tab puts the cursor back where it last was. The Watchlist tab is made the first time it shows and read from disk again each time after, Run All Watches Now (Ctrl+Shift+W) polls from any tab, and Add Story puts the cursor back where it was opened from.
"""

from __future__ import annotations

import os
import sys
import time

import pytest

wx = pytest.importorskip("wx")

if not os.environ.get("DISPLAY"):
    pytest.skip("builds real windows (run under xvfb-run -a)", allow_module_level=True)

from ficary import gui  # noqa: E402


def pump(rounds: int = 10) -> None:
    for _ in range(rounds):
        wx.Yield()


@pytest.fixture
def main(wx_app, monkeypatch):
    """The main window, shown, with its status pane lines in ``main.said``, finished-job announcements in ``main.announced`` and replies in ``main.replied``."""
    frame = gui.MainFrame()
    frame.said = []
    monkeypatch.setattr(frame, "_log", frame.said.append)
    frame.announced = []
    monkeypatch.setattr(frame, "_announce", frame.announced.append)
    frame.replied = []
    monkeypatch.setattr("ficary.announce.announce", frame.replied.append)
    frame.Show()
    pump(5)
    yield frame
    frame._clip_timer.Stop()
    frame.Destroy()
    pump(3)


def showing(main):
    return main.notebook.GetPageText(main.notebook.GetSelection())


def watch_focus(monkeypatch, *controls):
    """Record ``SetFocus`` on each of ``controls`` in ``moves``, by the attribute's name, in order."""
    moves = []
    for name, control in controls:
        monkeypatch.setattr(control, "SetFocus", lambda name=name: moves.append(name))
    return moves


# The tabs and their commands

def test_the_main_window_has_three_tabs_and_opens_on_the_library(main):
    assert [main.notebook.GetPageText(number) for number in range(main.notebook.GetPageCount())] == ["Library", "Search", "Watchlist"]
    assert showing(main) == "Library"
    # No window of its own for any of them.
    assert [window for window in wx.GetTopLevelWindows() if window.IsShown() and window is not main] == []


def opened_with_the_cursor_on_the_tab_strip():
    """A main window shown the way Windows shows it: with the cursor on the first control in it that takes the cursor, the tab strip (seen in the Windows walk, 2026-12-01). GTK puts it in the story list's search box by itself, so without this a test here would pass whether Ficary moved the cursor or not."""
    frame = gui.MainFrame()
    frame.notebook.SetFocus()
    frame.Show()
    pump(5)
    return frame


def close(frame):
    frame._clip_timer.Stop()
    frame.Destroy()
    pump(3)


def test_ficary_opens_with_the_cursor_in_the_story_lists_search_box(wx_app):
    """Where it opened before the tabs, not on the tab strip, which comes first in the window now."""
    frame = opened_with_the_cursor_on_the_tab_strip()
    try:
        assert wx.Window.FindFocus() is frame.library_panel.search_ctrl
    finally:
        close(frame)


def test_a_library_question_at_launch_comes_up_with_the_cursor_already_in_the_search_box(wx_app, monkeypatch):
    """So the cursor goes back there when the question closes. Put there after the question came up, it would be taken out from under the question while it was open."""
    seen = []
    monkeypatch.setattr(gui.MainFrame, "_library_questions_at_start", lambda frame: seen.append(wx.Window.FindFocus()))
    frame = opened_with_the_cursor_on_the_tab_strip()
    try:
        assert seen == [frame.library_panel.search_ctrl]
    finally:
        close(frame)


def test_the_watchlist_is_not_read_until_its_tab_shows(main, monkeypatch):
    """Its first reading can end in a message box, which at launch would stand in front of the window; and as a tab it would go stale."""
    from ficary import gui_watchlist

    assert main.watchlist_panel is None
    reads = []
    real_reload = gui_watchlist.WatchlistPanel._reload
    monkeypatch.setattr(gui_watchlist.WatchlistPanel, "_reload", lambda panel: (reads.append(True), real_reload(panel)))
    main._on_watchlist_menu(None)
    assert showing(main) == "Watchlist"
    assert main.watchlist_panel is not None
    main._on_go_to_story_list(None)
    main._on_watchlist_menu(None)
    # Made once, read from disk each time it showed.
    assert len(reads) == 2


@pytest.mark.parametrize("command, tab, lands_on", [
    ("_on_go_to_story_list", "Library", "story list"),
    ("_on_watchlist_menu", "Watchlist", "watch list"),
])
def test_each_tab_command_shows_its_tab_with_the_cursor_in_it(main, monkeypatch, command, tab, lands_on):
    main._open_search("ao3")
    main._show_watchlist_tab()
    moves = watch_focus(monkeypatch, ("story list", main.library_panel.list_ctrl), ("watch list", main.watchlist_panel.list_ctrl))
    main._select_tab(main.search_area, focus=False)
    getattr(main, command)(None)
    assert showing(main) == tab
    assert moves[-1:] == [lands_on]


def test_ctrl_1_to_5_show_the_search_tab_on_their_site_with_the_cursor_in_its_query(main, monkeypatch):
    from ficary.gui_search import SearchPanel

    focused = []
    monkeypatch.setattr(SearchPanel, "focus_query", lambda panel: focused.append(panel.site_key))
    main._on_watchlist_menu(None)
    main._open_search("royalroad")
    assert showing(main) == "Search"
    assert main.search_area.current_site() == "royalroad"
    assert focused[-1] == "royalroad"


def test_ctrl_2_to_5_used_first_make_only_their_own_sites_form(main):
    """The tab shown with no site chosen showed FFN first, which built FFN's form and widened the window for it (found in review, 2026-12-01)."""
    main._open_search("wattpad")
    assert main.search_area.current_site() == "wattpad"
    assert main.search_area.panel_for("ffn", make=False) is None


def test_the_search_tab_reached_another_way_shows_the_first_site(main):
    """Ctrl+Tab or Next Tab, not Ctrl+1 to 5: the Search in box would otherwise have nothing chosen and the tab nothing in it."""
    assert main.search_area.current_site() is None
    main._on_next_tab()
    assert showing(main) == "Search"
    assert main.search_area.current_site() == "ffn"


def test_a_short_window_scrolls_a_sites_form_and_keeps_its_results_in_sight(main):
    """Seen on the Windows runner's 768-pixel screen (2026-12-01): FFN's form took the whole height of the tab and squeezed its results list to nothing. The form scrolls up and down instead, and the list keeps room for five results at least."""
    ffn = main._open_search("ffn").panel_for("ffn")
    pump(10)
    main.SetSize(main.GetSize().width, 520)
    for _ in range(10):
        pump(5)
        time.sleep(0.02)
    print(f"window {main.GetSize()}, form's room {ffn.GetClientSize()}, form {ffn.GetVirtualSize()}, results {ffn.results_ctrl.GetSize()}")
    assert ffn.GetVirtualSize().height > ffn.GetClientSize().height
    # Five rows and the column headings, at any text size.
    assert ffn.results_ctrl.GetSize().height >= 6 * ffn.results_ctrl.GetCharHeight()


def test_a_sites_form_with_its_scroll_bar_showing_is_not_cut_off_on_the_right(main):
    """The scroll bar takes its width from the form, so the window has to be widened for it too: at the width the Search tab asks for, and short enough to scroll, nothing on the form is past the right-hand edge."""
    from ficary.gui_layout import _shortfall

    ffn = main._open_search("ffn").panel_for("ffn")
    pump(10)
    main.SetSize(main._search_sites_width(), 520)
    for _ in range(10):
        pump(5)
        time.sleep(0.02)
    print(f"window {main.GetSize()}, form's room {ffn.GetClientSize()}, form {ffn.GetVirtualSize()}, form's least width {ffn.GetSizer().GetMinSize().width}, its best width {ffn.GetBestSize().width}, scroll bar {wx.SystemSettings.GetMetric(wx.SYS_VSCROLL_X, ffn)}")
    assert ffn.GetVirtualSize().height > ffn.GetClientSize().height
    # The form is laid out no wider than its room, which hides nothing:
    # wider, its right-hand edge is out of reach, with nothing to scroll
    # across to it.
    assert ffn.GetClientSize().width >= ffn.GetSizer().GetMinSize().width
    assert _shortfall(main)[0] == 0


def settle_at(main, width, height):
    main.SetSize(width, height)
    for _ in range(10):
        pump(5)
        time.sleep(0.02)


def test_on_a_1024_pixel_screen_a_sites_form_fits_and_its_results_scroll_across(main):
    """The results list's columns add up to about 970 pixels, and asked for whole they made every site's form that wide: on the Windows runner's 1024-pixel screen, with the form's scroll bar showing, its right-hand edge was cut off (2026-12-01). The list scrolls across its own columns there instead."""
    from ficary.gui_layout import _shortfall

    ffn = main._open_search("ffn").panel_for("ffn")
    pump(10)
    main.SetMinSize(wx.DefaultSize)
    settle_at(main, 1024, 520)
    print(f"window {main.GetSize()}, form's room {ffn.GetClientSize()}, form's least width {ffn.GetSizer().GetMinSize().width}")
    assert ffn.GetVirtualSize().height > ffn.GetClientSize().height
    assert ffn.GetClientSize().width >= ffn.GetSizer().GetMinSize().width
    assert _shortfall(main)[0] == 0


def test_the_width_the_search_tab_asks_for_shows_every_results_column(main):
    """The list asks only for a little width of its own, but the window is still widened, where the screen allows, until every column shows. (Measured at the width asked for rather than through the fitting itself: on GTK the fitting's last step measures before the toolkit has resized the window, and widened it to the whole screen here.)"""
    ffn = main._open_search("ffn").panel_for("ffn")
    pump(10)
    main.SetMinSize(wx.DefaultSize)
    settle_at(main, main._search_sites_width(), 600)
    results = ffn.results_ctrl
    columns = sum(results.GetColumnWidth(column) for column in range(results.GetColumnCount()))
    print(f"window {main.GetSize()}, results list {results.GetClientSize()}, its columns {columns}")
    assert results.GetClientSize().width >= columns


def test_next_and_previous_tab_go_round(main):
    main._on_next_tab()
    main._on_next_tab()
    assert showing(main) == "Watchlist"
    main._on_next_tab()
    assert showing(main) == "Library"
    main._on_previous_tab()
    assert showing(main) == "Watchlist"


def test_next_and_previous_tab_are_on_the_view_menu_with_their_keys(main):
    bar = main.GetMenuBar()
    labels = [item.GetItemLabel() for item in bar.GetMenu(bar.FindMenu("View")).GetMenuItems() if not item.IsSeparator()]
    assert labels[:2] == ["&Next Tab\tCtrl+PgDn", "&Previous Tab\tCtrl+PgUp"]


# Where the cursor goes

def test_a_tab_remembers_where_the_cursor_was_in_it(main, monkeypatch):
    area = main._open_search("ffn")
    ffn = area.panel_for("ffn")
    monkeypatch.setattr(wx.Window, "FindFocus", staticmethod(lambda: ffn.results_ctrl))
    event = wx.ChildFocusEvent(ffn.results_ctrl)
    main._remember_tab_focus(event, area)
    assert main._tab_focus[area] is ffn.results_ctrl


def test_a_tab_puts_the_cursor_back_where_it_last_was(main, monkeypatch):
    area = main._open_search("ffn")
    ffn = area.panel_for("ffn")
    # Only what this test sets: the real cursor's moves would be recorded too.
    monkeypatch.setattr(main, "_remember_tab_focus", lambda event, page: None)
    main._tab_focus[area] = ffn.results_ctrl
    monkeypatch.setattr(main, "_usable", lambda window: True)
    moves = watch_focus(monkeypatch, ("results", ffn.results_ctrl), ("story list", main.library_panel.list_ctrl))
    main._on_go_to_story_list(None)
    main._on_next_tab()
    assert showing(main) == "Search"
    assert moves[-1] == "results"


def test_a_remembered_place_that_has_gone_falls_back_to_the_tabs_usual_one(main, monkeypatch):
    """A control switched off, or on a site no longer showing, can't take the cursor: the tab's usual place does."""
    area = main._open_search("ffn")
    ffn = area.panel_for("ffn")
    monkeypatch.setattr(main, "_remember_tab_focus", lambda event, page: None)
    ffn.load_more_btn.Disable()
    main._tab_focus[area] = ffn.load_more_btn
    moves = watch_focus(monkeypatch, ("load more", ffn.load_more_btn))
    focused = []
    monkeypatch.setattr(type(ffn), "focus_query", lambda panel: focused.append(panel.site_key))
    main._on_go_to_story_list(None)
    main._on_next_tab()
    assert moves == []
    assert focused == ["ffn"]


def test_arrowing_along_the_tab_strip_leaves_the_cursor_on_it(main, monkeypatch):
    monkeypatch.setattr(wx.Window, "FindFocus", staticmethod(lambda: main.notebook))
    focused = []
    monkeypatch.setattr(main, "_focus_tab", lambda page: focused.append(page))
    main.notebook.SetSelection(1)
    pump(5)
    assert showing(main) == "Search"
    assert focused == []


def test_ctrl_tab_from_inside_a_tab_puts_the_cursor_in_the_new_one(main, monkeypatch):
    monkeypatch.setattr(wx.Window, "FindFocus", staticmethod(lambda: main.library_panel.list_ctrl))
    focused = []
    monkeypatch.setattr(main, "_focus_tab", lambda page: focused.append(page))
    main.notebook.SetSelection(1)
    pump(5)
    assert focused == [main.search_area]


# The watchlist on its tab

def test_run_all_watches_now_polls_from_any_tab_without_moving(main, monkeypatch):
    from ficary import gui_watchlist

    polled = []
    monkeypatch.setattr(gui_watchlist.WatchlistPanel, "_on_run_all", lambda panel: polled.append(True))
    assert main.watchlist_panel is None
    main._on_run_all_watches()
    assert polled == [True]
    assert showing(main) == "Library"
    main.watchlist_panel._polling = True
    main._on_run_all_watches()
    assert polled == [True]
    assert main.replied == ["The watchlist is already being polled."]
    main.watchlist_panel._polling = False


def test_run_all_watches_now_is_on_the_watchlist_menu_with_its_key(main):
    bar = main.GetMenuBar()
    labels = [item.GetItemLabel() for item in bar.GetMenu(bar.FindMenu("Watchlist")).GetMenuItems() if not item.IsSeparator()]
    assert labels == ["&Manage Watchlist\tCtrl+W", "&Run All Watches Now\tCtrl+Shift+W"]


def test_a_polls_outcome_is_said_beyond_its_tab(main):
    panel = main._show_watchlist_tab()
    panel._polling = True
    panel._on_poll_done([], "", "all enabled watches")
    line = "Poll complete (all enabled watches): no changes."
    assert panel.status_ctrl.GetLabel() == line
    assert main.said[-1] == line
    assert main.announced[-1] == line


def key_event(key, *, control=False):
    event = wx.KeyEvent(wx.wxEVT_CHAR_HOOK)
    event.SetKeyCode(key)
    event.SetControlDown(control)
    return event


def test_f5_refreshes_from_anywhere_on_the_watchlist_tab_and_delete_only_from_the_list(main, monkeypatch):
    panel = main._show_watchlist_tab()
    reloads, removes = [], []
    monkeypatch.setattr(panel, "_reload", lambda: reloads.append(True))
    monkeypatch.setattr(panel, "_on_remove", lambda event=None: removes.append(True))
    panel._on_key(key_event(wx.WXK_F5))
    assert reloads == [True]
    monkeypatch.setattr(wx.Window, "FindFocus", staticmethod(lambda: panel.refresh_btn))
    panel._on_key(key_event(wx.WXK_DELETE))
    assert removes == []
    monkeypatch.setattr(wx.Window, "FindFocus", staticmethod(lambda: panel.list_ctrl))
    panel._on_key(key_event(wx.WXK_DELETE))
    assert removes == [True]


def test_the_watchlist_tab_keeps_the_chosen_watch_when_it_shows_again(main):
    """The tab reads the watchlist again each time it shows; the selection went with it, and Remove, Pause and Run Selected went off (found in review, 2026-12-01)."""
    from ficary.watchlist import Watch, WatchlistStore

    store = WatchlistStore.load_default()
    first, second = Watch(target="https://www.fanfiction.net/s/1/", site="ffn"), Watch(target="https://www.fanfiction.net/s/2/", site="ffn")
    store.add(first)
    store.add(second)
    main._on_watchlist_menu(None)
    panel = main.watchlist_panel
    row = panel._painted_ids.index(second.id)
    panel.list_ctrl.Select(row)
    panel.list_ctrl.Focus(row)
    pump(3)
    main._on_go_to_story_list(None)
    main._on_watchlist_menu(None)
    pump(3)
    chosen = panel.list_ctrl.GetFirstSelected()
    assert panel._painted_ids[chosen] == second.id
    assert panel.list_ctrl.GetFocusedItem() == chosen
    assert panel.remove_btn.IsEnabled()


def test_a_watchlist_that_cant_be_read_is_a_box_once_then_a_line(main, monkeypatch):
    """The tab reads the file each time it shows: a box on every visit was too many. Later visits say it, and the status line keeps it instead of "the watchlist is empty"."""
    from ficary import gui_watchlist

    def unreadable(cls):
        raise ValueError("bad JSON at line 3")

    monkeypatch.setattr(gui_watchlist.WatchlistStore, "load_default", classmethod(unreadable))
    boxes = []
    monkeypatch.setattr(wx, "MessageBox", lambda message, *args, **kwargs: boxes.append(message))
    main._on_watchlist_menu(None)
    main._on_go_to_story_list(None)
    main._on_watchlist_menu(None)
    assert len(boxes) == 1
    said = "Could not load the watchlist: bad JSON at line 3"
    assert main.watchlist_panel.status_ctrl.GetLabel() == said
    assert main.replied == [said]


def test_a_watchlist_button_with_the_cursor_hands_it_to_the_list_before_going_off(main, monkeypatch):
    panel = main._show_watchlist_tab()
    events = []
    monkeypatch.setattr(wx.Window, "FindFocus", staticmethod(lambda: panel.run_all_btn))
    monkeypatch.setattr(panel.list_ctrl, "SetFocus", lambda: events.append("list"))
    real_enable = panel.run_all_btn.Enable
    monkeypatch.setattr(panel.run_all_btn, "Enable", lambda on=True: (events.append(f"run all {'on' if on else 'off'}"), real_enable(on)))
    panel._set_poll_busy(True)
    assert events[:2] == ["list", "run all off"]
    panel._set_poll_busy(False)


# Add Story

def test_add_story_puts_the_cursor_back_where_it_was_opened_from(main, monkeypatch):
    """It went to the story list, which with tabs may not be showing."""
    area = main._open_search("ffn")
    query = area.panel_for("ffn").query_ctrl
    monkeypatch.setattr(wx.Window, "FindFocus", staticmethod(lambda: query))
    monkeypatch.setattr(main, "_usable", lambda window: window is query)
    moves = watch_focus(monkeypatch, ("query", query), ("story list", main.library_panel.list_ctrl))
    main._on_add_story()
    main._dismiss_add_story()
    assert moves == ["query"]
    assert showing(main) == "Search"


def test_a_download_without_the_add_story_window_leaves_the_cursor_alone(main, monkeypatch):
    """A clipboard-watch download, or a batch from a story's list: the window wasn't open, so nothing was left to come back from."""
    moves = watch_focus(monkeypatch, ("story list", main.library_panel.list_ctrl))
    assert not main.add_story_frame.IsShown()
    main._dismiss_add_story()
    assert moves == []


# On the screen, where the cursor really goes

@pytest.mark.skipif(sys.platform != "win32", reason="where the cursor really is needs a desktop that hands it out: the Windows checks")
def test_on_windows_each_tab_command_puts_the_real_cursor_on_the_screen_in_its_tab(main):
    main.Raise()
    main.library_panel.list_ctrl.SetFocus()
    pump(10)
    if wx.Window.FindFocus() is not main.library_panel.list_ctrl:
        pytest.skip("the test machine's window could not take the cursor")
    results = {}
    for name, command in (
        ("Ctrl+2", lambda: main._open_search("ao3")),
        ("Ctrl+W", lambda: main._on_watchlist_menu(None)),
        ("Ctrl+L", lambda: main._on_go_to_story_list(None)),
        ("Ctrl+Page Down", main._on_next_tab),
        ("Ctrl+Page Up", main._on_previous_tab),
    ):
        command()
        pump(10)
        time.sleep(0.05)
        pump(5)
        focused = wx.Window.FindFocus()
        results[name] = (showing(main), type(focused).__name__, focused.GetName() if focused else None, bool(focused) and focused.IsShownOnScreen())
    print("\n" + "\n".join(f"{name}: tab {tab}, cursor on {kind} {label!r}, on screen {seen}" for name, (tab, kind, label, seen) in results.items()))
    assert results["Ctrl+2"][0] == "Search" and results["Ctrl+2"][3]
    assert results["Ctrl+W"][0] == "Watchlist" and results["Ctrl+W"][3]
    assert results["Ctrl+L"][0] == "Library" and results["Ctrl+L"][2] == main.library_panel.list_ctrl.GetName()
    assert all(seen for _tab, _kind, _label, seen in results.values())


def test_a_window_widened_for_a_site_is_moved_back_onto_the_screen(main, monkeypatch):
    """Widened from where it stood, its right-hand edge could pass the screen's, with the filters there out of reach (found in review, 2026-12-01)."""
    main._open_search("ffn")
    pump(10)
    main.SetMinSize(wx.DefaultSize)
    settle_at(main, 600, 600)
    assert main.GetSize().width < main._search_sites_width()
    moved = []
    monkeypatch.setattr(gui, "fit_on_screen", lambda window: moved.append(window))
    main._fit_search_sites()
    assert moved == [main]


def test_a_maximized_window_is_left_as_it_is(main, monkeypatch):
    """Windows reports a maximized window a little wider than the screen, so the widening rule would have narrowed it and un-maximized it."""
    main._open_search("ffn")
    pump(10)
    monkeypatch.setattr(main, "IsMaximized", lambda: True)
    monkeypatch.setattr(main, "SetSize", lambda *args: pytest.fail("a maximized window was resized"))
    monkeypatch.setattr("ficary.gui_layout.grow_to_fit", lambda window: pytest.fail("a maximized window was grown"))
    main._fit_search_sites()


def run_event_loop(seconds: float) -> None:
    """Run an event loop for ``seconds``: on Windows a plain yield hands out no key press while no loop is running (tools/visual_walk.py's wait_for_input)."""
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


@pytest.mark.skipif(sys.platform != "win32", reason="a real Ctrl+Tab through Windows' own keyboard handling: the Windows checks")
def test_on_windows_ctrl_tab_changes_the_main_tab_from_anywhere_in_it(main):
    """A site's form sits in a book of its own inside the Search tab, and a panel hands Ctrl+Tab only to its parent: the review thought it would stop at that inner book and move the cursor as Tab does (2026-12-01)."""
    import ctypes

    main.Raise()
    ctypes.windll.user32.SetForegroundWindow(main.GetHandle())
    ffn = main._open_search("ffn").panel_for("ffn")
    run_event_loop(0.5)
    results = {}
    for name, tab, control in (
        ("FFN's query box", main.search_area, ffn.query_ctrl),
        ("the Search in box", main.search_area, main.search_area.site_choice),
        ("the story list", main.library_panel, main.library_panel.list_ctrl),
    ):
        main._select_tab(tab, focus=False)
        control.SetFocus()
        run_event_loop(0.3)
        if wx.Window.FindFocus() is not control:
            pytest.skip("the test machine's window could not take the cursor")
        before = showing(main)
        wx.UIActionSimulator().Char(wx.WXK_TAB, wx.MOD_CONTROL)
        run_event_loop(1.0)
        focused = wx.Window.FindFocus()
        results[name] = (before, showing(main), main.search_area.current_site(), f"{type(focused).__name__} {focused.GetName() if focused else None!r}")
    print("\n" + "\n".join(f"Ctrl+Tab from {name}: tab {before} -> {after}, site {site}, cursor on {cursor}" for name, (before, after, site, cursor) in results.items()))
    assert results["FFN's query box"][1] == "Watchlist"
    assert results["the Search in box"][1] == "Watchlist"
    assert results["the story list"][1] == "Search"
    assert {site for _before, _after, site, _cursor in results.values()} == {"ffn"}


def test_the_window_widens_for_a_site_but_never_narrows_or_passes_the_screen():
    """The rule the Search tab's fitting uses: a window widened by hand stays that wide, and none gets wider than the screen."""
    assert gui._widened(current=900, wanted=996, screen=1280) == 996
    assert gui._widened(current=1056, wanted=996, screen=1280) == 1056
    assert gui._widened(current=900, wanted=1500, screen=1280) == 1280
