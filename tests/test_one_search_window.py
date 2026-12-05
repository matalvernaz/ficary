"""One Search tab for every site, instead of a window for each.

Matt asked whether Ficary should really open so many windows (2026-11-30). The Search menu opened a window for each of its five sites; 2.20.38 made that one window, and since 2026-12-01 it is a tab of the main window. It shows one site at a time, chosen by its Search in box or by Ctrl+1 to Ctrl+5 from anywhere in the main window. Each site keeps its filters and results while another is showing, and its filters are saved when the main window closes. A search that hangs can be stopped with its Search button, which says Stop Search while it runs, or with the main window's Stop: closing the site's window used to be the only way to give up on one.
"""

from __future__ import annotations

import json
import os
import sys
import threading

import pytest

wx = pytest.importorskip("wx")

if not os.environ.get("DISPLAY"):
    pytest.skip(
        "search window tests need a display (run under xvfb-run -a)",
        allow_module_level=True,
    )

from ficary import gui, gui_search  # noqa: E402
from ficary.gui_search import (  # noqa: E402
    SEARCH_BUTTON_LABEL,
    SEARCH_SITES,
    SEARCH_WAITS_MESSAGE,
    STOP_SEARCH_BUTTON_LABEL,
    SearchPanel,
)

SITE_KEYS = [site_key for site_key, _label, _spec in SEARCH_SITES]
SITE_NAMES = {site_key: label for site_key, label, _spec in SEARCH_SITES}
STORY = {"title": "A Story", "url": "https://www.fanfiction.net/s/1/1/", "author": "Someone"}


def pump(rounds: int = 20) -> None:
    for _ in range(rounds):
        wx.Yield()


@pytest.fixture
def main(wx_app, monkeypatch):
    """The main window, with what it writes to its status pane kept in ``main.said``, what the screen reader is told as a finished job in ``main.announced``, and what it is told at once, whatever the setting, in ``main.replied``."""
    frame = gui.MainFrame()
    frame.said = []
    frame._log = frame.said.append
    frame.announced = []
    frame._announce = frame.announced.append
    frame.replied = []
    monkeypatch.setattr("ficary.announce.announce", frame.replied.append)
    yield frame
    if frame:
        frame.Destroy()
    pump(5)


class HangingSearch:
    """Stands in for a site's search: answers with one story, but only once let go of, as a site that has stopped answering does."""

    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.finished = threading.Event()

    def __call__(self, search_function, query, **filters):
        self.started.set()
        self.release.wait(5)
        self.finished.set()
        return [dict(STORY)], 2


def start_a_hanging_search(main, monkeypatch, site_key="ffn"):
    hanging = HangingSearch()
    monkeypatch.setattr("ficary.search.fetch_until_limit", hanging)
    window = main._open_search(site_key)
    panel = window.panel_for(site_key)
    panel.query_ctrl.SetValue("dragons")
    panel._on_search_button()
    assert hanging.started.wait(2)
    pump()
    return window, panel, hanging


def let_the_late_answer_come(panel, hanging):
    hanging.release.set()
    assert hanging.finished.wait(2)
    for _ in range(10):
        pump(5)
        threading.Event().wait(0.02)


# One window

def test_every_search_menu_item_shows_its_site_on_the_search_tab(main):
    bar = main.GetMenuBar()
    search_menu = bar.GetMenu(bar.FindMenu("Search"))
    items = [item for item in search_menu.GetMenuItems() if not item.IsSeparator()]
    assert len(items) == len(SITE_KEYS)
    windows = []
    for item, site_key in zip(items, SITE_KEYS):
        main.GetEventHandler().ProcessEvent(wx.CommandEvent(wx.wxEVT_MENU, item.GetId()))
        pump(3)
        window = main.search_area
        windows.append(window)
        assert main.notebook.GetCurrentPage() is window
        assert window.current_site() == site_key
        assert window.site_choice.GetStringSelection() == SITE_NAMES[site_key]
    assert all(window is windows[0] for window in windows)
    # No window of its own opened for any of them.
    assert [window for window in wx.GetTopLevelWindows() if window.IsShown() and window is not main] == []


def test_a_site_keeps_its_filters_and_results_while_another_shows(main, monkeypatch):
    monkeypatch.setattr("ficary.search.fetch_until_limit", lambda search_function, query, **filters: ([dict(STORY)], 2))
    window = main._open_search("royalroad")
    royal_road = window.panel_for("royalroad")
    royal_road.filter_ctrls["status"].SetStringSelection("ongoing")
    royal_road.query_ctrl.SetValue("dragons")
    royal_road._on_search()
    for _ in range(20):
        pump(5)
        if royal_road.results_ctrl.GetItemCount():
            break
        threading.Event().wait(0.02)
    assert royal_road.results_ctrl.GetItemCount() == 1
    window.show_site("ao3")
    assert window.current_site() == "ao3"
    assert window.show_site("royalroad") is royal_road
    assert royal_road.query_ctrl.GetValue() == "dragons"
    assert royal_road.filter_ctrls["status"].GetStringSelection() == "ongoing"
    assert royal_road.results_ctrl.GetItemCount() == 1


def test_ctrl_1_to_5_reach_the_search_tab_from_any_tab(main, monkeypatch):
    """They are the Search menu's keys, so they work from every tab of the main window: the search window needed keys of its own, which the menu couldn't hear."""
    focused = []
    monkeypatch.setattr(SearchPanel, "focus_query", lambda panel: focused.append(panel.site_key))
    bar = main.GetMenuBar()
    items = [item for item in bar.GetMenu(bar.FindMenu("Search")).GetMenuItems() if not item.IsSeparator()]
    assert [item.GetItemLabel().split("\t")[1] for item in items] == [f"Ctrl+{number}" for number in range(1, len(SITE_KEYS) + 1)]
    for item, site_key in zip(items, SITE_KEYS):
        main._on_watchlist_menu(None)
        main.GetEventHandler().ProcessEvent(wx.CommandEvent(wx.wxEVT_MENU, item.GetId()))
        assert main.notebook.GetCurrentPage() is main.search_area
        assert main.search_area.current_site() == site_key
        assert focused[-1] == site_key


def test_choosing_a_site_in_the_box_leaves_the_cursor_there(main, monkeypatch):
    focused = []
    monkeypatch.setattr(SearchPanel, "focus_query", lambda panel: focused.append(panel.site_key))
    window = main._open_search("ffn")
    focused.clear()
    choice = window.site_choice
    choice.SetSelection(SITE_KEYS.index("wattpad"))
    event = wx.CommandEvent(wx.wxEVT_CHOICE, choice.GetId())
    event.SetEventObject(choice)
    event.SetInt(SITE_KEYS.index("wattpad"))
    choice.GetEventHandler().ProcessEvent(event)
    assert window.current_site() == "wattpad"
    assert focused == []


def described(window) -> str:
    if window is None:
        return "nothing"
    return f"{type(window).__name__} {window.GetName()!r}"


def choose_in_the_box(choice, site_key) -> None:
    """What an arrow key in the closed Search in box does: the box changes, and tells the tab at once."""
    number = SITE_KEYS.index(site_key)
    choice.SetSelection(number)
    event = wx.CommandEvent(wx.wxEVT_CHOICE, choice.GetId())
    event.SetEventObject(choice)
    event.SetInt(number)
    choice.GetEventHandler().ProcessEvent(event)


# Down through the sites from FFN, each shown for the first time, and back
# up, each shown again: the window grows only for a site shown for the
# first time, and the cursor was lost both ways.
SITES_DOWN_AND_BACK_UP = SITE_KEYS[1:] + SITE_KEYS[-2::-1]


def test_arrowing_through_the_search_in_box_keeps_the_cursor_in_it(main):
    """Showing a site's form put the cursor in it, so each arrow key in the Search in box sent the cursor into the site it chose, and the next was typed into that site's query box (Matt, 2026-12-05). The test above stood in for the cursor: it only saw that the tab never put it there itself."""
    main.Show()
    window = main._open_search("ffn")
    pump()
    choice = window.site_choice
    choice.SetFocus()
    pump()
    if wx.Window.FindFocus() is not choice:
        pytest.skip("the test machine's window could not take the cursor")
    landed = []
    for site_key in SITES_DOWN_AND_BACK_UP:
        choose_in_the_box(choice, site_key)
        # The window grows for a site shown for the first time once the
        # change is over, which flips through the main window's tabs.
        pump(40)
        landed.append((site_key, window.current_site(), described(wx.Window.FindFocus())))
    assert landed == [(site_key, site_key, described(choice)) for site_key in SITES_DOWN_AND_BACK_UP]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own drop-down box, changed by real arrow keys: the Windows checks")
def test_on_windows_the_arrow_keys_go_through_the_search_in_box(main):
    """The same with real key presses: Down and Up in the closed box change the site at once, and the cursor stays in the box for the next press."""
    import ctypes

    from tests.test_tabs import run_event_loop

    main.Show()
    main.Raise()
    ctypes.windll.user32.SetForegroundWindow(main.GetHandle())
    window = main._open_search("ffn")
    run_event_loop(0.5)
    choice = window.site_choice
    choice.SetFocus()
    run_event_loop(0.3)
    if wx.Window.FindFocus() is not choice:
        pytest.skip("the test machine's window could not take the cursor")
    presses = [wx.WXK_DOWN] * (len(SITE_KEYS) - 1) + [wx.WXK_UP] * (len(SITE_KEYS) - 1)
    landed = []
    for key_code in presses:
        wx.UIActionSimulator().Char(key_code)
        run_event_loop(0.8)
        landed.append((window.current_site(), described(wx.Window.FindFocus())))
    print()
    for (site, cursor), wanted in zip(landed, SITES_DOWN_AND_BACK_UP):
        print(("ok     " if (site, cursor) == (wanted, described(choice)) else "WRONG  ") + f"site {site} (wanted {wanted}), cursor on {cursor}")
    assert landed == [(site_key, described(choice)) for site_key in SITES_DOWN_AND_BACK_UP]


def test_the_window_widens_to_the_widest_site_and_never_narrows(main):
    """A site's filters are a fixed number of columns: the main window widens to the widest site the Search tab has shown, as the search window did for itself."""
    main.Show()
    screen = wx.Display(max(0, wx.Display.GetFromWindow(main))).GetClientArea()
    widths = []
    for site_key in SITE_KEYS:
        panel = main._open_search(site_key).panel_for(site_key)
        pump(10)
        needed = panel.GetSizer().GetMinSize().width
        assert panel.GetSize().width >= min(needed, screen.width - 50), site_key
        widths.append(main.GetSize().width)
    assert widths == sorted(widths)

    # A window made wider by hand stays that wide when another site is shown.
    wider = min(main.GetSize().width + 60, screen.width)
    main.SetSize(wider, main.GetSize().height)
    main.search_area.show_site("wattpad")
    main.search_area.show_site("ffn")
    pump(10)
    assert main.GetSize().width == wider


def test_a_site_first_shown_while_the_app_is_busy_starts_busy(main):
    window = main._open_search("ffn")
    main._set_busy(True, kind="download")
    pump()
    ao3 = window.show_site("ao3")
    assert not ao3.search_btn.IsEnabled()
    main._set_busy(False)
    pump()
    assert ao3.search_btn.IsEnabled()


def test_a_search_asked_for_while_busy_says_why_it_waits(main):
    window = main._open_search("ffn")
    panel = window.panel_for("ffn")
    main._set_busy(True, kind="download")
    panel.query_ctrl.SetValue("dragons")
    panel._on_search()
    assert SEARCH_WAITS_MESSAGE in main.said
    assert not panel.searching
    # Said in the window being used: the log is the main window's.
    assert panel.summary_ctrl.GetValue() == SEARCH_WAITS_MESSAGE
    assert main.replied == [SEARCH_WAITS_MESSAGE]


# Stopping a search

def test_the_search_button_stops_its_own_search(main, monkeypatch):
    window, panel, hanging = start_a_hanging_search(main, monkeypatch)
    assert panel.searching
    assert panel.search_btn.GetLabel() == STOP_SEARCH_BUTTON_LABEL
    assert panel.search_btn.IsEnabled()
    # Another site can't search meanwhile, as before: one search at a time.
    other = window.show_site("ao3")
    assert other.search_btn.GetLabel() == SEARCH_BUTTON_LABEL
    assert not other.search_btn.IsEnabled()

    panel._on_search_button()
    pump()
    assert not panel.searching
    assert not main._global_busy
    assert panel.search_btn.GetLabel() == SEARCH_BUTTON_LABEL
    assert other.search_btn.IsEnabled()
    assert "Stopped the FFN search." in main.said
    assert main.replied == ["Stopped the FFN search."]

    # What the site sends back afterwards is dropped, and there is nothing to load more of.
    let_the_late_answer_come(panel, hanging)
    assert panel.results_ctrl.GetItemCount() == 0
    assert not panel.load_more_btn.IsEnabled()
    assert not main._global_busy


def test_the_main_windows_stop_stops_a_search(main, monkeypatch):
    window, panel, hanging = start_a_hanging_search(main, monkeypatch, "royalroad")
    main._on_stop()
    pump()
    assert not panel.searching
    assert not main._global_busy
    assert main.said[-1] == "\nStopped the Royal Road search. Nothing is downloading right now."
    # The main window's Stop says it there, once.
    assert main.replied == []
    let_the_late_answer_come(panel, hanging)
    assert panel.results_ctrl.GetItemCount() == 0


def test_stop_names_a_search_beside_the_downloads_it_stops():
    text = gui._stop_summary(running=1, batch_running=False, dropped=0, renders=0, library_update=False, searches=["FFN"])
    assert "The FFN search stops too." in text
    assert text.startswith("\nStopping downloads.")
    assert gui._stop_summary(running=0, batch_running=False, dropped=0, renders=0, library_update=False) == "\nNothing is downloading right now."


# Closing

def test_closing_the_main_window_saves_the_search_windows_sites(wx_app):
    main = gui.MainFrame()
    prefs = main.prefs
    window = main._open_search("royalroad")
    window.panel_for("royalroad").filter_ctrls["status"].SetStringSelection("ongoing")
    main.Close()
    pump()
    assert json.loads(prefs.get("search_state_royalroad"))["filters"]["status"] == "ongoing"
    assert not window


def test_the_save_before_an_app_update_keeps_the_search_windows_filters(main):
    """Installing an app update saves the settings and starts the new version without closing any window, so the search window's sites are saved with the main window's own settings."""
    window = main._open_search("royalroad")
    window.panel_for("royalroad").filter_ctrls["status"].SetStringSelection("ongoing")
    main._save_prefs()
    assert json.loads(main.prefs.get("search_state_royalroad"))["filters"]["status"] == "ongoing"


# A search finishing while something else is in use

class FailingSearch(HangingSearch):
    """A site's search that fails once let go of."""

    def __call__(self, search_function, query, **filters):
        super().__call__(search_function, query, **filters)
        raise RuntimeError("the site is down")


def test_results_for_a_site_out_of_sight_leave_the_cursor_where_it_is(main, monkeypatch):
    """The window holds every site, so moving the cursor to a site out of sight dropped it where a screen reader says nothing and typing goes nowhere."""
    announced = []
    monkeypatch.setattr(main, "_announce", announced.append)
    window, panel, hanging = start_a_hanging_search(main, monkeypatch, "ffn")
    window.show_site("ao3")
    focused = []
    monkeypatch.setattr(panel.results_ctrl, "SetFocus", lambda: focused.append(True))
    let_the_late_answer_come(panel, hanging)
    assert panel.results_ctrl.GetItemCount() == 1
    assert panel.results_ctrl.GetFirstSelected() == 0
    assert focused == []
    assert announced == ["FFN: found 1 result."]


def test_results_where_the_search_is_in_use_get_the_cursor(main, monkeypatch):
    announced = []
    monkeypatch.setattr(main, "_announce", announced.append)
    window, panel, hanging = start_a_hanging_search(main, monkeypatch, "ffn")
    monkeypatch.setattr(SearchPanel, "_in_use", lambda self: True)
    focused = []
    monkeypatch.setattr(panel.results_ctrl, "SetFocus", lambda: focused.append(True))
    let_the_late_answer_come(panel, hanging)
    assert focused == [True]
    assert panel.results_ctrl.GetFirstSelected() == 0
    assert announced == []


def test_a_site_is_in_use_only_when_showing_active_and_holding_the_cursor(main, monkeypatch):
    main.Show()
    window = main._open_search("ffn")
    ffn = window.panel_for("ffn")
    focus = {"on": ffn.query_ctrl}
    monkeypatch.setattr(wx.Window, "FindFocus", staticmethod(lambda: focus["on"]))
    active = {"yes": True}
    monkeypatch.setattr(main, "IsActive", lambda: active["yes"])
    assert ffn.GetTopLevelParent() is main
    assert ffn._in_use()
    # Out of sight.
    window.show_site("ao3", focus_query=False)
    assert not ffn._in_use()
    window.show_site("ffn", focus_query=False)
    assert ffn._in_use()
    # The cursor outside the site's form, in the Search in box.
    focus["on"] = window.site_choice
    assert not ffn._in_use()
    # A cursor this window lost, while it is active: put back in the results.
    focus["on"] = None
    assert ffn._in_use()
    # Another window in use.
    focus["on"] = ffn.query_ctrl
    active["yes"] = False
    assert not ffn._in_use()


def test_a_search_failing_out_of_sight_says_why_without_a_box(main, monkeypatch):
    boxes = []
    monkeypatch.setattr(wx, "MessageBox", lambda *args, **kwargs: boxes.append(args))
    announced = []
    monkeypatch.setattr(main, "_announce", announced.append)
    failing = FailingSearch()
    monkeypatch.setattr("ficary.search.fetch_until_limit", failing)
    window = main._open_search("ffn")
    panel = window.panel_for("ffn")
    panel.query_ctrl.SetValue("dragons")
    panel._on_search_button()
    assert failing.started.wait(2)
    window.show_site("ao3")
    let_the_late_answer_come(panel, failing)
    assert boxes == []
    assert panel.summary_ctrl.GetValue() == "Search failed: the site is down"
    assert announced == ["The FFN search failed: the site is down"]
    assert not main._global_busy


def test_a_search_failing_where_it_is_used_still_says_so_in_a_box(main, monkeypatch):
    boxes = []
    monkeypatch.setattr(wx, "MessageBox", lambda *args, **kwargs: boxes.append(args))
    monkeypatch.setattr(SearchPanel, "_in_use", lambda self: True)
    failing = FailingSearch()
    monkeypatch.setattr("ficary.search.fetch_until_limit", failing)
    window = main._open_search("ffn")
    panel = window.panel_for("ffn")
    panel.query_ctrl.SetValue("dragons")
    panel._on_search_button()
    assert failing.started.wait(2)
    let_the_late_answer_come(panel, failing)
    assert len(boxes) == 1
    assert "the site is down" in boxes[0][0]


# Waiting

def test_a_site_first_shown_during_an_ordinary_download_starts_free(main):
    """Only a batch or a search holds the search buttons off, as for the sites made before; nothing would turn them back on when an ordinary download ended."""
    window = main._open_search("ffn")
    main._active_sites["fanfiction.net"] = (1, 0)
    try:
        ao3 = window.show_site("ao3")
        assert ao3.search_btn.IsEnabled()
        ao3.query_ctrl.SetValue("dragons")
        ao3._on_search()
        assert SEARCH_WAITS_MESSAGE in main.said
        assert not ao3.searching
    finally:
        main._active_sites.clear()


def test_a_search_waiting_for_another_sites_search_names_it(main, monkeypatch):
    window, panel, hanging = start_a_hanging_search(main, monkeypatch, "ffn")
    ao3 = window.show_site("ao3")
    ao3.query_ctrl.SetValue("dragons")
    ao3._on_search()
    waiting = "Can't search yet: the FFN search is still running. Its Stop Search button stops it."
    assert waiting in main.said
    assert ao3.summary_ctrl.GetValue() == waiting
    assert main.replied == [waiting]
    panel.stop_search()
    let_the_late_answer_come(panel, hanging)


# Finding nothing, and Load More

def search_returning(main, monkeypatch, pages, site_key="ffn"):
    """The search window on ``site_key`` with each search answering with the next of ``pages`` (lists of stories), once let go of."""
    answers = iter(pages)
    hanging = HangingSearch()

    def answer(search_function, query, start_page=1, **filters):
        hanging.started.set()
        hanging.release.wait(5)
        hanging.finished.set()
        return list(next(answers)), start_page + 1

    monkeypatch.setattr("ficary.search.fetch_until_limit", answer)
    window = main._open_search(site_key)
    return window, window.panel_for(site_key), hanging


def run_it(panel, hanging, start):
    hanging.started.clear()
    hanging.finished.clear()
    hanging.release.clear()
    start()
    assert hanging.started.wait(2)
    pump()
    let_the_late_answer_come(panel, hanging)


def test_finding_nothing_out_of_sight_is_said_as_a_finished_job(main, monkeypatch):
    window, panel, hanging = search_returning(main, monkeypatch, [[]])
    panel.query_ctrl.SetValue("dragons")

    def start():
        panel._on_search_button()
        window.show_site("ao3")

    run_it(panel, hanging, start)
    assert panel.summary_ctrl.GetValue() == "No results found."
    assert main.announced == ["FFN: no results found."]
    assert main.replied == []


def test_finding_nothing_where_the_search_is_used_is_said_at_once(main, monkeypatch):
    window, panel, hanging = search_returning(main, monkeypatch, [[]])
    monkeypatch.setattr(SearchPanel, "_in_use", lambda self: True)
    panel.query_ctrl.SetValue("dragons")
    run_it(panel, hanging, panel._on_search_button)
    assert panel.summary_ctrl.GetValue() == "No results found."
    assert main.replied == ["FFN: no results found."]
    assert main.announced == []


def test_load_more_out_of_sight_says_what_it_added(main, monkeypatch):
    second = dict(STORY, title="Another Story", url="https://www.fanfiction.net/s/2/1/")
    window, panel, hanging = search_returning(main, monkeypatch, [[dict(STORY)], [second]])
    panel.query_ctrl.SetValue("dragons")
    run_it(panel, hanging, panel._on_search_button)
    main.announced.clear()

    def start():
        panel._on_load_more()
        window.show_site("ao3")

    run_it(panel, hanging, start)
    assert panel.results_ctrl.GetItemCount() == 2
    assert main.announced == ["FFN: loaded 1 more, 2 in all."]


def test_load_more_finding_nothing_new_where_it_is_used_says_so(main, monkeypatch):
    window, panel, hanging = search_returning(main, monkeypatch, [[dict(STORY)], []])
    monkeypatch.setattr(SearchPanel, "_in_use", lambda self: True)
    panel.query_ctrl.SetValue("dragons")
    run_it(panel, hanging, panel._on_search_button)
    run_it(panel, hanging, panel._on_load_more)
    assert panel.results_ctrl.GetItemCount() == 1
    assert main.replied == ["FFN: no more results."]
    assert main.announced == []


# Buttons switched off with the cursor on them

def watch_the_cursor(monkeypatch, panel, starts_on):
    """Pretend the cursor is on ``starts_on``, and keep in ``events`` where it is moved to and which buttons are switched off, in order."""
    events = []
    focus = {"on": starts_on}
    monkeypatch.setattr(wx.Window, "FindFocus", staticmethod(lambda: focus["on"]))
    for name in ("results_ctrl", "query_ctrl"):
        ctrl = getattr(panel, name)

        def moved_here(ctrl=ctrl, name=name):
            events.append(f"cursor to {name}")
            focus["on"] = ctrl

        monkeypatch.setattr(ctrl, "SetFocus", moved_here)
    for name in ("load_more_btn", "search_dl_btn", "search_btn", "ffn_mode_ctrl"):
        button = getattr(panel, name, None)
        if button is None:
            continue
        real_enable = button.Enable

        def enable(on=True, button=button, name=name, real_enable=real_enable):
            if not on and button.IsEnabled():
                events.append(f"{name} off")
            return real_enable(on)

        monkeypatch.setattr(button, "Enable", enable)
    return events


def assert_moved_before_off(events, moved_to, button):
    """The cursor was moved once, to ``moved_to``, just before ``button`` (which had it) went off. (A search finishing may move it again afterwards, to its results.)"""
    off = events.index(f"{button} off")
    moves = [event for event in events[:off] if event.startswith("cursor to ")]
    assert moves == [f"cursor to {moved_to}"], events
    assert events[off - 1] == f"cursor to {moved_to}", events


def test_load_more_puts_the_cursor_in_the_results_before_its_button_goes_off(main, monkeypatch):
    """Windows moves the cursor off a button switched off as if Tab were pressed. From Load More, the last button in a site's form, that was the Search in box (2.20.38), where an arrow key meant to read the new rows changes the site."""
    second = dict(STORY, title="Another Story", url="https://www.fanfiction.net/s/2/1/")
    window, panel, hanging = search_returning(main, monkeypatch, [[dict(STORY)], [second]])
    panel.query_ctrl.SetValue("dragons")
    run_it(panel, hanging, panel._on_search_button)
    assert panel.load_more_btn.IsEnabled()
    events = watch_the_cursor(monkeypatch, panel, panel.load_more_btn)
    run_it(panel, hanging, panel._on_load_more)
    assert_moved_before_off(events, "results_ctrl", "load_more_btn")


def test_a_batch_download_keeps_the_cursor_in_the_sites_form(main, monkeypatch):
    window, panel, hanging = search_returning(main, monkeypatch, [[dict(STORY)]])
    panel.query_ctrl.SetValue("dragons")
    run_it(panel, hanging, panel._on_search_button)
    panel.apply_busy(False)
    assert panel.search_dl_btn.IsEnabled()
    events = watch_the_cursor(monkeypatch, panel, panel.search_dl_btn)
    main._set_busy(True, kind="download")
    pump()
    assert_moved_before_off(events, "results_ctrl", "search_dl_btn")
    main._set_busy(False)
    pump()


def test_with_no_results_the_cursor_goes_to_the_query_box(main, monkeypatch):
    window = main._open_search("ffn")
    panel = window.panel_for("ffn")
    panel.apply_busy(False)
    assert panel.results_ctrl.GetItemCount() == 0
    events = watch_the_cursor(monkeypatch, panel, panel.search_btn)
    main._set_busy(True, kind="download")
    pump()
    assert_moved_before_off(events, "query_ctrl", "search_btn")
    main._set_busy(False)
    pump()


def test_a_button_that_stays_on_keeps_the_cursor(main, monkeypatch):
    """The Search button becomes Stop Search for its own search, and stays on: the cursor stays on it."""
    window = main._open_search("ffn")
    panel = window.panel_for("ffn")
    events = watch_the_cursor(monkeypatch, panel, panel.search_btn)
    hanging = HangingSearch()
    monkeypatch.setattr("ficary.search.fetch_until_limit", hanging)
    panel.query_ctrl.SetValue("dragons")
    panel._on_search_button()
    assert hanging.started.wait(2)
    pump()
    assert panel.search_btn.GetLabel() == STOP_SEARCH_BUTTON_LABEL
    assert [event for event in events if event.startswith("cursor to ")] == []
    panel.stop_search()
    let_the_late_answer_come(panel, hanging)


def test_ffns_look_for_box_hands_the_cursor_on_before_it_goes_off(main, monkeypatch):
    window = main._open_search("ffn")
    panel = window.panel_for("ffn")
    panel.apply_busy(False)
    assert panel.ffn_mode_ctrl.IsEnabled()
    events = watch_the_cursor(monkeypatch, panel, panel.ffn_mode_ctrl)
    main._set_busy(True, kind="download")
    pump()
    assert_moved_before_off(events, "query_ctrl", "ffn_mode_ctrl")
    main._set_busy(False)
    pump()


# On Windows itself: the cursor really moves

def a_search_window_holding_the_cursor_on_load_more(main, monkeypatch):
    second = dict(STORY, title="Another Story", url="https://www.fanfiction.net/s/2/1/")
    window, panel, hanging = search_returning(main, monkeypatch, [[dict(STORY)], [second]])
    panel.query_ctrl.SetValue("dragons")
    run_it(panel, hanging, panel._on_search_button)
    main.Raise()
    pump()
    panel.load_more_btn.SetFocus()
    pump()
    if wx.Window.FindFocus() is not panel.load_more_btn:
        pytest.skip("the test machine's window could not take the cursor")
    return window, panel, hanging


@pytest.mark.skipif(sys.platform != "win32", reason="Windows moves the cursor off a control switched off; GTK leaves it there")
def test_on_windows_a_focused_button_switched_off_sends_the_cursor_on(main, monkeypatch):
    """What the fix is for: the plain switch-off, on Windows, moves the cursor on as Tab would, out of the site's form."""
    window, panel, hanging = a_search_window_holding_the_cursor_on_load_more(main, monkeypatch)
    panel.load_more_btn.Enable(False)
    pump()
    moved_to = wx.Window.FindFocus()
    print(f"\nThe cursor went to: {type(moved_to).__name__} {moved_to.GetName() if moved_to else None!r}")
    assert moved_to is not panel.load_more_btn


@pytest.mark.skipif(sys.platform != "win32", reason="Windows moves the cursor off a control switched off; GTK leaves it there")
def test_on_windows_load_more_leaves_the_cursor_in_the_results(main, monkeypatch):
    window, panel, hanging = a_search_window_holding_the_cursor_on_load_more(main, monkeypatch)
    hanging.started.clear()
    hanging.finished.clear()
    hanging.release.clear()
    panel._on_load_more()
    assert hanging.started.wait(2)
    pump()
    assert wx.Window.FindFocus() is panel.results_ctrl
    assert wx.Window.FindFocus() is not window.site_choice
    let_the_late_answer_come(panel, hanging)
    assert panel.results_ctrl.GetItemCount() == 2


def test_a_site_on_a_tab_out_of_sight_is_not_in_use(main, monkeypatch):
    """With the Library tab showing, the Search tab's sites are out of sight: a search finishing there leaves the cursor alone."""
    main.Show()
    ffn = main._open_search("ffn").panel_for("ffn")
    monkeypatch.setattr(wx.Window, "FindFocus", staticmethod(lambda: ffn.query_ctrl))
    monkeypatch.setattr(main, "IsActive", lambda: True)
    pump(5)
    assert ffn._in_use()
    main._on_go_to_story_list(None)
    pump(5)
    assert not ffn._in_use()
