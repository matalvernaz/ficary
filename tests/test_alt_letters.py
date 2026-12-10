"""No button or check box on any tab of the main window uses a menu bar letter.

On Windows, a control's Alt letter on the tab showing beats the menu bar's: with the search form a tab of the main window (2026-12-01), Alt+E pressed Search instead of opening the Edit menu, Alt+S on AO3 ticked Single-chapter only, and on the Watchlist tab Alt+R pressed Remove Selected and Alt+F Refresh (tests/test_alt_letters_on_windows.py proves which wins, on the Windows runner). Matt was asked which way to go; the recommended answer, taken while he was away: buttons and check boxes get letters of their own, so a menu letter never does anything on a tab, and labels keep theirs, since they only move the cursor, as they did when the search and the watchlist were windows of their own.

Every control of every tab and every search site is checked, shown or not: a site's form shows different controls for its different searches.

And for 2.22.0 (Matt, 2026-12-04): English has no two labels sharing a letter on any screen the translation check walks, the Preferences tab names have no letter, and the reader window's letters are all different, its menu's title included. The reader became a tab of the main window (2026-12-05), and its letters are held to the same: all different, the status pane's below it included, and its buttons off the menu bar like every tab's.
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


def all_controls(window) -> list:
    """Every control inside ``window``, shown or not."""
    found = []
    for child in window.GetChildren():
        found.append(child)
        found.extend(all_controls(child))
    return found


@pytest.fixture
def main(wx_app):
    frame = gui.MainFrame()
    frame.Show()
    yield frame
    frame._clip_timer.Stop()
    frame.Destroy()


@pytest.fixture
def main_with_a_story(main):
    """The main window with a story open on its Reader tab."""
    from .test_reader_continuous import a_story, short

    main._show_reader(a_story(3, short))
    yield main
    if main.reader_panel is not None:
        main._on_close_story()


def said(found) -> list[str]:
    """Each clash in ``found`` as a line a person can read."""
    return [f"{clash.screen}: Alt+{clash.letter.upper()} is in " + " and ".join(repr(label.text) for label in clash.labels) for clash in found]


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


def test_english_has_no_two_labels_sharing_a_letter_on_any_screen(main):
    """Every screen the translation check walks: the main window, its menus, the Add Story window and each Preferences tab. Two labels with one letter only move the cursor between them, and English had nine such clashes until 2.22.0 (Matt, 2026-12-04: the control people most likely use kept its letter)."""
    from ficary import alt_letters
    from ficary.preferences import PreferencesDialog

    screens = alt_letters.main_window_screens(main)
    dialog = PreferencesDialog(main, main.prefs, main)
    try:
        screens.extend(alt_letters.preferences_screens(dialog))
    finally:
        dialog.Destroy()
    assert len(screens) > 20, "the screens weren't all found"
    assert said(clash for screen in screens for clash in alt_letters.clashes(screen)) == []


def test_the_letters_that_moved_for_2_22_0(main):
    """Each clash English had until 2.22.0, and the letters it has now: the control people most likely use kept its letter, and Attribution, which had none free, took Filename template's N, which took M."""
    from ficary.preferences import PreferencesDialog

    add_story = main.add_story_frame
    labels = {control.GetLabel() for control in all_controls(add_story)}
    assert {
        "Mark s&cene breaks clearly (* * * in text, a silence pause in audiobooks)",
        "Filename te&mplate:",
        "Attributio&n:",
        "AI s&ettings...",
        "Send to Audioboo&kshelf",
        "Strip &author's notes (A/N paragraphs)",
        "&Save to:",
        "&Browse...",
    } <= labels
    file_menu = main.GetMenuBar().GetMenu(0)
    file_labels = [item.GetItemLabel().split("\t", 1)[0] for item in file_menu.GetMenuItems() if not item.IsSeparator()]
    assert "Add from URL &list..." in file_labels
    assert "&Update File..." in file_labels
    dialog = PreferencesDialog(main, main.prefs, main)
    try:
        labels = {control.GetLabel() for control in all_controls(dialog)}
    finally:
        dialog.Destroy()
    assert {
        "Co&mbine a series into one book (instead of one file per part)",
        "Fast fanfiction.net &download via FicHub (may lag latest chapters)",
        "&AO3 cookie:",
        "Fol&der:",
        "&Browse...",
        "Default &HTML layout:",
        "Mark scene &breaks clearly by default (* * * in text, a silence pause in audiobooks)",
    } <= labels


def test_the_preferences_tab_names_have_no_letter(main, monkeypatch):
    """Matt, 2026-12-04: on Windows a tab name's letter did nothing (tests/test_alt_letters_on_windows.py), so the names have none, and Ctrl+Tab moves between the tabs. Caught as the tabs are added, since wx drops a tab name's "&" on GTK."""
    from ficary.preferences import PreferencesDialog

    names = []
    add_page = wx.Notebook.AddPage

    def note_the_name(notebook, page, text, *more, **named):
        names.append(text)
        return add_page(notebook, page, text, *more, **named)

    monkeypatch.setattr(wx.Notebook, "AddPage", note_the_name)
    dialog = PreferencesDialog(main, main.prefs, main)
    dialog.Destroy()
    assert names == ["General", "Library", "Downloads", "Audiobook", "Audiobookshelf", "Notifications", "Watchlist", "Logging"]


def test_the_reader_tabs_letters_are_all_different_and_its_buttons_keep_off_the_menu_bar(main_with_a_story):
    """Its labels with the status pane's below it, its buttons against the menu bar, and its Bookmarks window. Until 2.22.0 Previous and Play / Pause shared P, Stop and Story text shared T, and Reading mode had the Reader menu's R, which on Windows wins over the menu (tests/test_reader_keys_on_windows.py presses them). On the tab, Previous's V and Stop's S would have pressed them instead of opening the View and Search menus, and Story text's T is the Status label's below every tab. (On Windows, Alt+T goes to the status pane from the tab strip but does nothing from inside the Library or Reader tab: tests/test_reader_keys_on_windows.py, 2026-12-05.)"""
    from ficary import alt_letters

    screens = alt_letters.reader_tab_screens(main_with_a_story)
    assert [screen.name for screen in screens] == ["the Reader tab", "the Reader tab, against the menu bar", "the reader's Bookmarks window", "the reader's Find window", "the reader's Find All window"]
    assert all(screen.labels for screen in screens)
    assert said(clash for screen in screens for clash in alt_letters.clashes(screen)) == []
    letters = {alt_letters.alt_letter(label.text): label.text for label in screens[0].labels}
    assert letters["i"] == "Prev&ious"
    assert letters["o"] == "St&op"
    assert letters["y"] == "Stor&y text"
    assert letters["m"] == "Reading &mode"
    assert letters["t"] == "S&tatus:"
    find_letters = {alt_letters.alt_letter(label.text): label.text for label in screens[3].labels if alt_letters.alt_letter(label.text)}
    assert find_letters == {
        "n": "Fi&nd what:",
        "c": "Match &case",
        "w": "Match &whole word",
        "r": "Use &regular expressions",
        "u": "&Up",
        "d": "&Down",
        "p": "Wra&p around",
        "f": "&Find Next",
        "a": "Find &All",
    }


def test_the_reader_menu_with_the_stories_commands_has_no_two_items_sharing_a_letter(main_with_a_story):
    """The reader's own menu moved onto the main window's Reader menu, after Open reader (O) and before the Soundscape editor, which took E for Smaller text's S; Soundscape for this story took D for Open reader's O."""
    from ficary import alt_letters

    bar = main_with_a_story.GetMenuBar()
    titles = alt_letters._menu_titles(bar)
    reader_menu = next(screen for screen in alt_letters._menu_screens(bar, titles) if screen.name == "the Reader menu")
    assert alt_letters.clashes(reader_menu) == []
    assert [label.text for label in reader_menu.labels] == [
        "&Open reader...",
        "&Previous chapter",
        "&Next chapter",
        "&Go to chapter list",
        "&Find...",
        "Find ne&xt",
        "Find previous",
        "&Add bookmark",
        "&Bookmarks...",
        "&Larger text",
        "&Smaller text",
        "Cycle &theme",
        "Play/Pause (app &voice)",
        "Stop &reading",
        "Soun&dscape for this story...",
        "Set sleep t&imer...",
        "Sleep timer stat&us",
        "&Close story",
        "Soundscape &editor...",
    ]

