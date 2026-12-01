"""No button or check box on any tab of the main window uses a menu bar letter.

On Windows, a control's Alt letter on the tab showing beats the menu bar's: with the search form a tab of the main window (2026-12-01), Alt+E pressed Search instead of opening the Edit menu, Alt+S on AO3 ticked Single-chapter only, and on the Watchlist tab Alt+R pressed Remove Selected and Alt+F Refresh (tests/test_alt_letters_on_windows.py proves which wins, on the Windows runner). Matt was asked which way to go; the recommended answer, taken while he was away: buttons and check boxes get letters of their own, so a menu letter never does anything on a tab, and labels keep theirs, since they only move the cursor, as they did when the search and the watchlist were windows of their own.

Every control of every tab and every search site is checked, shown or not: a site's form shows different controls for its different searches.
"""

from __future__ import annotations

import os

import pytest

wx = pytest.importorskip("wx")

if not os.environ.get("DISPLAY"):
    pytest.skip("builds real windows (run under xvfb-run -a)", allow_module_level=True)

from ficary import gui  # noqa: E402
from ficary.gui_search import SEARCH_SITES  # noqa: E402

ACTING = (wx.Button, wx.CheckBox, wx.RadioButton, wx.ToggleButton)


def alt_letter(label: str):
    """The letter after the single "&" in ``label``, lower case, or None."""
    label = label.replace("&&", "")
    at = label.find("&")
    if at < 0 or at == len(label) - 1:
        return None
    return label[at + 1].lower()


def acting_controls(window) -> list:
    """Every button, check box and radio button inside ``window``, shown or not."""
    found = []
    for child in window.GetChildren():
        if isinstance(child, ACTING):
            found.append(child)
        found.extend(acting_controls(child))
    return found


@pytest.fixture
def main(wx_app):
    frame = gui.MainFrame()
    frame.Show()
    yield frame
    frame._clip_timer.Stop()
    frame.Destroy()


def test_no_button_or_check_box_on_a_tab_uses_a_menu_bar_letter(main):
    bar = main.GetMenuBar()
    menu_letters = {alt_letter(bar.GetMenuLabel(number)) for number in range(bar.GetMenuCount())} - {None}
    assert menu_letters == set("feslrwvh"), "the menu bar changed: check the letters below against it"

    places = {"the Library tab": main.library_panel}
    for site_key, label, _spec in SEARCH_SITES:
        places[f"the Search tab's {label}"] = main.search_area.panel_for(site_key)
    places["the Watchlist tab"] = main._show_watchlist_tab()

    clashes = []
    for place, window in places.items():
        for control in acting_controls(window):
            letter = alt_letter(control.GetLabel())
            if letter in menu_letters:
                clashes.append(f"{place}: {control.GetLabel()!r} uses {letter.upper()}")
    assert clashes == []


def test_stop_search_has_search_s_letter_so_the_same_key_stops_it():
    """The Search button's label while its search runs, which the controls at rest don't show."""
    from ficary.gui_search import SEARCH_BUTTON_LABEL, STOP_SEARCH_BUTTON_LABEL

    assert alt_letter(STOP_SEARCH_BUTTON_LABEL) == alt_letter(SEARCH_BUTTON_LABEL) == "a"


def test_the_letters_that_moved(main):
    """The new letters, each free on its tab, so Alt and it presses the control (one shared with another control would only move the cursor between them)."""
    ffn = main.search_area.panel_for("ffn")
    ao3 = main.search_area.panel_for("ao3")
    watchlist = main._show_watchlist_tab()
    assert alt_letter(ffn.search_btn.GetLabel()) == "a"
    assert alt_letter(ffn.search_dl_btn.GetLabel()) == "d"
    single_chapter = [box for box in acting_controls(ao3) if isinstance(box, wx.CheckBox) and "Single-chapter" in box.GetLabel().replace("&", "")]
    assert [alt_letter(box.GetLabel()) for box in single_chapter] == ["n"]
    assert {name: alt_letter(getattr(watchlist, name).GetLabel()) for name in ("add_story_btn", "add_search_btn", "remove_btn", "run_selected_btn", "refresh_btn")} == {
        "add_story_btn": "o",
        "add_search_btn": "c",
        "remove_btn": "m",
        "run_selected_btn": "u",
        "refresh_btn": None,
    }
