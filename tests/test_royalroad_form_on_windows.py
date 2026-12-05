"""On Windows, Royal Road's search form with real key presses: its letters, Enter in the Browse box, and what a list switches off.

Three things here are Windows' own and can't be seen on Linux.

A label's Alt letter moves the cursor to whatever comes after the label, not to the box the label names. With a box switched off and its label left on, that is the next box along, so a list switches the labels off with their boxes. Whether that is enough to make the letter do nothing is the dialog manager's to say.

A closed drop-down box changes with the arrow keys and tells the form at once, which is what switches the other boxes off while the cursor stays where it is.

Enter in a drop-down box does nothing by itself when the box is closed, and picks from the list when it is open. The form makes Enter search from the Browse and Genre boxes, since a list switches the query box off, and must leave the open list alone.

Every check is written down and the test fails at the end, so one run on the Windows runner shows them all.
"""

from __future__ import annotations

import ctypes
import os
import sys

import pytest

wx = pytest.importorskip("wx")

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows' own dialog manager and drop-down box are the question")


def described(window) -> str:
    if window is None:
        return "nothing"
    return f"{type(window).__name__} {window.GetName()!r}"


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a desktop")
def test_the_royal_road_form_with_real_keys(wx_app, monkeypatch):
    from ficary import gui, gui_royalroad_form, gui_search
    from ficary.gui_royalroad_form import SAID_WHEN_A_LIST_IS_CHOSEN, SAID_WHEN_THE_SEARCH_IS_CHOSEN
    from tests.test_alt_letters_on_windows import catch_presses, press_alt_and, pump

    frame = gui.MainFrame()
    said = []
    monkeypatch.setattr("ficary.announce.announce", said.append)
    problems = []

    def expect(right: bool, what: str) -> None:
        print(("ok     " if right else "WRONG  ") + what)
        if not right:
            problems.append(what)

    def key(key_code: int, modifiers: int = wx.MOD_NONE) -> None:
        wx.UIActionSimulator().Char(key_code, modifiers)
        pump(0.5)

    try:
        frame.Show()
        frame.Raise()
        ctypes.windll.user32.SetForegroundWindow(frame.GetHandle())
        form = frame._open_search("royalroad").panel_for("royalroad")
        pump(0.5)
        query = form.query_ctrl
        browse = form.filter_ctrls["list"]
        genre = form.filter_ctrls["genre"]
        results = form.results_ctrl

        # A press is noted, and does nothing: no search is made and no window opens.
        pressed = []
        catch_presses(form.search_btn, pressed, "Search")
        catch_presses(form.picker_buttons["tags_picked"], pressed, "Pick tags")
        catch_presses(form.picker_buttons["warnings"], pressed, "Pick warnings")
        searched = []
        monkeypatch.setattr(form, "_on_search", lambda: searched.append("searched"))

        # No Pick button on any site's form can open its window either: a window that waits for an answer would hold the test until the runner gave up.
        windows_opened = []

        class NoPicker:
            def __init__(self, parent, title, options, initial=()):
                windows_opened.append(title)

            def ShowModal(self):
                return wx.ID_CANCEL

            def Destroy(self):
                pass

        monkeypatch.setattr(gui_search, "MultiPickerDialog", NoPicker)

        def put_the_cursor_on(control) -> None:
            control.SetFocus()
            pump(0.3)
            if wx.Window.FindFocus() is not control:
                pytest.skip("the test machine's window could not take the cursor")

        def alt(letter: str, start) -> dict:
            """Press Alt and ``letter`` with the cursor on ``start``. Returns what came of it: where the cursor is after ("focus"), and whether a menu opened ("menu")."""
            put_the_cursor_on(start)
            seen = press_alt_and(letter)
            print(f"       Alt+{letter.upper()} from {described(start)}: cursor on {described(seen['focus'])}, menu opened={seen['menu']}, pressed {pressed}")
            return seen

        # Whatever was said while the window opened is not the question.
        said.clear()
        print()
        print("-- Searching: the form as it opens --")
        put_the_cursor_on(query)
        key(wx.WXK_TAB)
        expect(wx.Window.FindFocus() is form.search_btn, f"Tab from the query box goes to Search (went to {described(wx.Window.FindFocus())})")
        key(wx.WXK_TAB)
        expect(wx.Window.FindFocus() is browse, f"Tab from Search goes to Browse (went to {described(wx.Window.FindFocus())})")
        key(wx.WXK_TAB)
        expect(wx.Window.FindFocus() is genre, f"Tab from Browse goes to Genre (went to {described(wx.Window.FindFocus())})")
        key(wx.WXK_TAB)
        expect(wx.Window.FindFocus() is form.filter_ctrls["status"], f"Tab from Genre goes to Status (went to {described(wx.Window.FindFocus())})")

        expect(alt("b", query)["focus"] is browse, "Alt+B goes to Browse")
        expect(alt("g", query)["focus"] is genre, "Alt+G goes to Genre")
        expect(pressed == [], f"neither pressed anything ({pressed})")

        print()
        print("-- Down in the Browse box: a list --")
        put_the_cursor_on(browse)
        key(wx.WXK_DOWN)
        expect(browse.GetStringSelection() == "Best Rated", f"Down in the closed Browse box chooses the first list (it is on {browse.GetStringSelection()!r})")
        expect(not query.IsThisEnabled(), "the query box is switched off at once")
        expect(not form.filter_ctrls["status"].IsThisEnabled(), "the Status box is switched off at once")
        expect(wx.Window.FindFocus() is browse, f"the cursor stays on Browse (it is on {described(wx.Window.FindFocus())})")
        expect(said == [SAID_WHEN_A_LIST_IS_CHOSEN], f"the change is spoken once ({said})")
        key(wx.WXK_DOWN)
        expect(browse.GetStringSelection() == "Trending", f"Down again chooses the next list (it is on {browse.GetStringSelection()!r})")
        expect(said == [SAID_WHEN_A_LIST_IS_CHOSEN], f"one list to another says nothing more ({said})")

        print()
        print("-- On a list --")
        key(wx.WXK_TAB)
        expect(wx.Window.FindFocus() is genre, f"Tab from Browse goes to Genre (went to {described(wx.Window.FindFocus())})")
        key(wx.WXK_TAB)
        expect(wx.Window.FindFocus() is results, f"Tab from Genre passes everything switched off and goes to the results (went to {described(wx.Window.FindFocus())})")
        put_the_cursor_on(browse)
        key(wx.WXK_TAB, wx.MOD_SHIFT)
        expect(wx.Window.FindFocus() is form.search_btn, f"Shift+Tab from Browse goes to Search (went to {described(wx.Window.FindFocus())})")

        seen = alt("q", browse)
        expect(seen["focus"] is browse, f"Alt+Q, the query box's letter, leaves the cursor where it is (it went to {described(seen['focus'])})")
        expect(not seen["menu"], "and opens no menu")
        landed = alt("t", browse)["focus"]
        # The main window's own status pane is S&tatus too, below the tabs. With the form's Status off, that is the only one left.
        expect(
            landed is browse or (landed is not None and landed.GetName() == "Status log"),
            f"Alt+T, the Status box's letter, goes nowhere on the form (it went to {described(landed)})",
        )
        for letter, name in (("y", "Type"), ("o", "Sort by"), ("w", "Min words"), ("x", "Max words"), ("i", "Min rating"), ("n", "Warnings")):
            landed = alt(letter, browse)["focus"]
            on_the_form = landed is not None and landed is not browse and form.IsDescendant(landed)
            expect(not on_the_form, f"Alt+{letter.upper()}, the {name} box's letter, moves the cursor to nothing on the form (it went to {described(landed)})")
        alt("k", browse)
        alt("c", browse)
        expect(pressed == [], f"Alt+K and Alt+C press neither Pick button ({pressed})")
        alt("a", browse)
        expect(pressed == ["Search"], f"Alt+A presses Search ({pressed})")
        expect(alt("g", browse)["focus"] is genre, "Alt+G goes to Genre")
        expect(alt("b", genre)["focus"] is browse, "Alt+B goes back to Browse")
        landed = alt("r", browse)["focus"]
        expect(landed is results, f"Alt+R goes to the results (it went to {described(landed)})")

        print()
        print("-- Enter --")
        put_the_cursor_on(browse)
        key(wx.WXK_RETURN)
        expect(searched == ["searched"], f"Enter in the closed Browse box searches ({searched})")
        put_the_cursor_on(genre)
        key(wx.WXK_RETURN)
        expect(searched == ["searched", "searched"], f"Enter in the closed Genre box searches ({searched})")

        put_the_cursor_on(browse)
        was_on = browse.GetSelection()
        key(wx.WXK_DOWN, wx.MOD_ALT)
        is_open = gui_royalroad_form._its_list_is_open(browse)
        expect(is_open, "Alt+Down opens the Browse box's list")
        key(wx.WXK_DOWN)
        key(wx.WXK_RETURN)
        expect(not gui_royalroad_form._its_list_is_open(browse), "Enter with the list open closes it")
        expect(browse.GetSelection() == was_on + 1, f"and picks the entry arrowed to (was entry {was_on}, is entry {browse.GetSelection()}: {browse.GetStringSelection()!r})")
        expect(searched == ["searched", "searched"], f"and does not search ({searched})")
        expect(wx.Window.FindFocus() is browse, f"and the cursor is still on Browse (it is on {described(wx.Window.FindFocus())})")
        key(wx.WXK_DOWN, wx.MOD_ALT)
        key(wx.WXK_ESCAPE)
        expect(not gui_royalroad_form._its_list_is_open(browse), "Escape with the list open closes it")
        expect(searched == ["searched", "searched"], f"and does not search ({searched})")

        print()
        print("-- Home in the Browse box: searching again --")
        put_the_cursor_on(browse)
        key(wx.WXK_HOME)
        expect(browse.GetSelection() == 0, f"Home chooses All stories (it is on {browse.GetStringSelection()!r})")
        expect(query.IsThisEnabled(), "the query box is switched on again")
        expect(said == [SAID_WHEN_A_LIST_IS_CHOSEN, SAID_WHEN_THE_SEARCH_IS_CHOSEN], f"and that is spoken ({said})")
        expect(wx.Window.FindFocus() is browse, f"the cursor stays on Browse (it is on {described(wx.Window.FindFocus())})")

        pressed.clear()
        expect(alt("q", browse)["focus"] is query, "Alt+Q goes to the query box")
        for letter, box, name in (
            ("t", form.filter_ctrls["status"], "Status"), ("y", form.filter_ctrls["type"], "Type"), ("o", form.filter_ctrls["order_by"], "Sort by"),
            ("w", form.text_ctrls["min_words"], "Min words"), ("x", form.text_ctrls["max_words"], "Max words"), ("i", form.text_ctrls["min_rating"], "Min rating"),
            ("n", form.text_ctrls["warnings"], "Warnings"), ("r", results, "the results"), ("u", form.summary_ctrl, "the summary"),
        ):
            landed = alt(letter, query)["focus"]
            expect(landed is box, f"Alt+{letter.upper()} goes to {name} (it went to {described(landed)})")
        expect(pressed == [], f"none of those pressed anything ({pressed})")
        alt("k", query)
        expect(pressed == ["Pick tags"], f"Alt+K presses Pick tags ({pressed})")
        alt("c", query)
        expect(pressed == ["Pick tags", "Pick warnings"], f"Alt+C presses Pick warnings ({pressed})")
        alt("a", query)
        expect(pressed == ["Pick tags", "Pick warnings", "Search"], f"Alt+A presses Search ({pressed})")
        expect(windows_opened == [], f"no Pick button on another site's form was pressed ({windows_opened})")

        assert problems == []
    finally:
        frame._clip_timer.Stop()
        frame.Destroy()
