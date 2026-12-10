"""The Alt letters of the main window, its menus, the Add Story window, Preferences and the Reader tab, and the ones two labels on one screen share.

A label's Alt letter is the one after its "&". Two on one screen with the same letter don't work as anyone expects: in a menu, or for two fields, the letter only moves between them and presses nothing, and on a tab of the main window a button's letter beats the menu bar's, so Alt+F could press a button instead of opening the File menu (tests/test_alt_letters_on_windows.py proved which wins). A translation picks its own letters, so ``ficary --check-translation`` builds these windows in the translator's language and looks for clashes here (ficary/translation_check.py). Every control counts, shown or not, as tests/test_alt_letters.py does: some only show for one format or one search.
"""

from __future__ import annotations

import collections
from dataclasses import dataclass

# Two rules for a screen: every label's letter different from every other's, or (a main-window tab) the tab's buttons and check boxes kept apart from the menu bar's letters.
DIFFERENT = "different"
APART_FROM_MENU_BAR = "apart from the menu bar"

# The end of a main-window tab's screen name, which says its rule.
AGAINST_MENU_BAR_SUFFIX = ", against the menu bar"


def alt_letter(label: str) -> str | None:
    """The letter after the single "&" in ``label``, lower case, or None. "&&" is an ampersand, and an "&" before a space or at the end gives no letter."""
    letters = alt_letters(label)
    return letters[0] if letters else None


def alt_letters(label: str) -> list[str]:
    """Every letter ``label`` marks with a single "&", lower case, in order. More than one is a mistake: only one can work."""
    found = []
    position = 0
    while position < len(label):
        character = label[position]
        if character == "&":
            following = label[position + 1:position + 2]
            if following == "&":
                position += 2
                continue
            if following and not following.isspace():
                found.append(following.lower())
        position += 1
    return found


@dataclass(frozen=True)
class Label:
    """One label on a screen: ``key`` says which control it is, the same in every language, so a clash can be compared with English's."""

    key: str
    text: str


@dataclass
class Screen:
    """The labels that show together, and the rule they keep."""

    name: str
    labels: list[Label]
    rule: str = DIFFERENT
    # For APART_FROM_MENU_BAR, the menu bar's titles.
    menu_bar: list[Label] | None = None


@dataclass(frozen=True)
class Clash:
    """Labels on one screen that share an Alt letter."""

    screen: str
    letter: str
    labels: tuple[Label, ...]

    @property
    def keys(self) -> frozenset[str]:
        """Which controls clash, whatever their labels say."""
        return frozenset(label.key for label in self.labels)


def clashes(screen: Screen) -> list[Clash]:
    """The clashes on ``screen`` under its rule."""
    if screen.rule == APART_FROM_MENU_BAR:
        menu_letters = collections.defaultdict(list)
        for title in screen.menu_bar or []:
            letter = alt_letter(title.text)
            if letter:
                menu_letters[letter].append(title)
        found = []
        for label in screen.labels:
            letter = alt_letter(label.text)
            if letter and letter in menu_letters:
                found.append(Clash(screen.name, letter, (label, *menu_letters[letter])))
        return found
    by_letter = collections.defaultdict(list)
    for label in screen.labels:
        letter = alt_letter(label.text)
        if letter:
            by_letter[letter].append(label)
    return [Clash(screen.name, letter, tuple(labels)) for letter, labels in sorted(by_letter.items()) if len(labels) > 1]


def _labelled_controls(window, path: str, acting_only: bool = False) -> list[Label]:
    """Every control inside ``window`` whose label has an Alt letter, shown or not, keyed by its place among its parent's children."""
    import wx

    acting = (wx.Button, wx.CheckBox, wx.RadioButton, wx.ToggleButton)
    found = []
    for number, child in enumerate(window.GetChildren()):
        child_path = f"{path}/{number}"
        if isinstance(child, wx.TopLevelWindow):
            # A window of its own (the Add Story window is a child of the main window) is a screen of its own.
            continue
        if not acting_only or isinstance(child, acting):
            label = child.GetLabel() if not isinstance(child, wx.Notebook) else ""
            if alt_letter(label):
                found.append(Label(child_path, label))
        found.extend(_labelled_controls(child, child_path, acting_only))
    return found


def _menu_labels(menu, path: str) -> tuple[list[Label], list[tuple[str, object, str]]]:
    """A menu's item labels without their shortcut keys, and its submenus as (name, menu, path)."""
    labels = []
    submenus = []
    for number, item in enumerate(menu.GetMenuItems()):
        if item.IsSeparator():
            continue
        item_path = f"{path}/{number}"
        text = item.GetItemLabel().split("\t", 1)[0]
        labels.append(Label(item_path, text))
        if item.GetSubMenu() is not None:
            submenus.append((text, item.GetSubMenu(), item_path))
    return labels, submenus


def _menu_titles(bar) -> list[Label]:
    """The menu bar's titles."""
    return [Label(f"menu bar/{number}", bar.GetMenuLabel(number)) for number in range(bar.GetMenuCount())]


def _menu_screens(bar, titles: list[Label]) -> list[Screen]:
    """A screen for each menu on ``bar`` and each submenu in them, named "the File menu"."""
    screens = []
    for number in range(bar.GetMenuCount()):
        labels, submenus = _menu_labels(bar.GetMenu(number), f"menu {number}")
        screens.append(Screen(f"the {_plain(titles[number].text)} menu", labels))
        while submenus:
            name, submenu, path = submenus.pop(0)
            sub_labels, deeper = _menu_labels(submenu, path)
            screens.append(Screen(f"the {_plain(name)} submenu", sub_labels))
            submenus.extend(deeper)
    return screens


def _plain(label: str) -> str:
    """``label`` as it reads, without its "&"."""
    return label.replace("&&", "\0").replace("&", "").replace("\0", "&")


def main_window_screens(frame) -> list[Screen]:
    """The screens of the main window: the menu bar, each menu, the Add Story window, and each tab's buttons against the menu bar."""
    from .gui_search import SEARCH_SITES

    screens = []
    bar = frame.GetMenuBar()
    titles = _menu_titles(bar)
    screens.append(Screen("the menu bar", titles))
    screens.extend(_menu_screens(bar, titles))

    screens.append(Screen("the Add Story window", _labelled_controls(frame.add_story_frame, "add story")))

    tabs = {"the Library tab": frame.library_panel}
    for site_key, label, _spec in SEARCH_SITES:
        tabs[f"the Search tab's {label} form"] = frame.search_area.panel_for(site_key)
    tabs["the Watchlist tab"] = frame._show_watchlist_tab()
    for name, panel in tabs.items():
        screens.append(Screen(f"{name}{AGAINST_MENU_BAR_SUFFIX}", _labelled_controls(panel, name, acting_only=True), APART_FROM_MENU_BAR, titles))
    return screens


def preferences_screens(dialog) -> list[Screen]:
    """One screen per Preferences tab: its own labels and the OK and Cancel buttons, which show with every tab.

    The tab names are left out: they have no Alt letters. On Windows a tab name's letter did nothing: Alt and the letter of another tab's name left the tab and the cursor where they were, and Alt+W went to the General tab's Warn before closing, not the Watchlist tab (tests/test_alt_letters_on_windows.py, 2026-12-04). So the letters came off the names (Matt, 2026-12-04), and Ctrl+Tab moves between the tabs. wx drops a tab name's "&" on GTK anyway.
    """
    notebook = dialog.notebook
    outside = [label for label in _labelled_controls(dialog, "preferences") if not _inside(dialog, label.key, notebook)]
    screens = []
    for number in range(notebook.GetPageCount()):
        page = notebook.GetPage(number)
        labels = _labelled_controls(page, f"page {number}") + outside
        screens.append(Screen(f"Preferences, {_plain(notebook.GetPageText(number))} tab", labels))
    return screens


def _inside(dialog, key: str, notebook) -> bool:
    """Whether the control at ``key`` (a path of child numbers from ``dialog``) is inside ``notebook``."""
    window = dialog
    for part in key.split("/")[1:]:
        window = window.GetChildren()[int(part)]
        if window is notebook:
            return True
    return False


def reader_tab_screens(frame) -> list[Screen]:
    """The Reader tab's screens, while a story is open on it: its labels together with what shows below every tab (the status pane's), its buttons against the menu bar, and its Bookmarks, Find and Find All windows. Its commands are on the main window's Reader menu, which main_window_screens covers.

    Its labels have always been kept apart from each other, as the reader window's were until it became a tab (2026-12-05), and its buttons keep off the menu bar's letters as every tab's do. The reader isn't translated, and the translation check opens no story, so it doesn't build this; tests/test_alt_letters.py holds it to this in English.
    """
    from .find_settings import FindSettings
    from .reader.find_dialog import FindAllDialog, FindDialog
    from .reader.gui import _BookmarksDialog

    reader = frame.reader_panel
    titles = _menu_titles(frame.GetMenuBar())
    below_every_tab = [label for label in _labelled_controls(frame, "main window") if not _inside(frame, label.key, frame.notebook)]
    screens = [
        Screen("the Reader tab", _labelled_controls(reader, "reader") + below_every_tab),
        Screen(f"the Reader tab{AGAINST_MENU_BAR_SUFFIX}", _labelled_controls(reader, "reader", acting_only=True), APART_FROM_MENU_BAR, titles),
    ]
    bookmarks = _BookmarksDialog(frame, [])
    try:
        screens.append(Screen("the reader's Bookmarks window", _labelled_controls(bookmarks, "bookmarks")))
    finally:
        bookmarks.Destroy()
    find = FindDialog(frame, query="", history=[], settings=FindSettings(), on_find_next=lambda query, settings: None, on_find_all=lambda query, settings: None)
    try:
        screens.append(Screen("the reader's Find window", _labelled_controls(find, "find")))
    finally:
        find.Destroy()
    find_all = FindAllDialog(frame, count=0, first_row=0, label_of=lambda row: "")
    try:
        screens.append(Screen("the reader's Find All window", _labelled_controls(find_all, "find all")))
    finally:
        find_all.Destroy()
    return screens
