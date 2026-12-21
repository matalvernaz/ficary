"""Each story in the library list has its own menu, opened by a right
click on it, or by Shift+F10 or the Applications key with it focused.

These tests cover what the menu holds for a given story, which story it
is about, that what is chosen is done to that story even when the list
has been reloaded behind the open menu, what is said afterwards, and
where the cursor goes when a story leaves the list.

No test shows a real popup menu: showing one does not return until it is
closed. ``LibraryPanel._ask_menu`` is the one place that does, and each
test puts a stand-in there.

Skips when wxPython isn't installed or there is no display (run under
``xvfb-run``).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

wx = pytest.importorskip("wx")

if not os.environ.get("DISPLAY"):
    pytest.skip(
        "GUI tests need a display server (run under xvfb-run).",
        allow_module_level=True,
    )

from ficary import prefs as _p
from ficary.library.index import SCHEMA_VERSION, LibraryIndex

_TITLES = ("Alpha", "Bravo", "Charlie", "Delta", "Echo")
_SPICY = "https://www.literotica.com/s/spicy"


def _url(title: str) -> str:
    """The address the made-up story called ``title`` is stored under."""
    return f"https://www.fanfiction.net/s/{_TITLES.index(title) + 1}/"


class _Prefs:
    """Settings stand-in: the two library folders and nothing else."""

    def __init__(self, main_root: Path, adult_root: Path):
        self._paths = {
            _p.KEY_LIBRARY_PATH: str(main_root),
            _p.KEY_LIBRARY_ADULT_PATH: str(adult_root),
        }

    def get(self, key, default=None):
        if key in self._paths:
            return self._paths[key]
        return "" if default is None else default

    def get_bool(self, key, default=False):
        return default

    def set(self, *args):
        pass


class _Library:
    """A made-up library of five stories with real files, a list showing
    it, and a record of every message box, log line and spoken sentence.

    ``plain_text`` names a story whose file is a ``.txt``, and ``odd_file``
    one whose file is a ``.pdf``, a kind the library doesn't list but its
    list can still hold. ``twin`` puts a second copy of Charlie, by
    another author, in the adult folder under the same address as the
    first.
    """

    def __init__(self, monkeypatch, tmp_path, *, plain_text: str = "", odd_file: str = "", twin: bool = False):
        from ficary.library.browser import LibraryBrowserFrame

        self.main_root = tmp_path / "lib"
        self.adult_root = tmp_path / "adult"
        self.main_root.mkdir()
        self.adult_root.mkdir()
        stories = {}
        for title in _TITLES:
            extension = "txt" if title == plain_text else "pdf" if title == odd_file else "epub"
            relpath = f"{title} - Someone.{extension}"
            (self.main_root / relpath).write_text("a story", encoding="utf-8")
            stories[_url(title)] = {
                "relpath": relpath, "title": title, "author": "Someone",
                "fandoms": ["Original"], "format": extension, "adapter": "ffn",
            }
        (self.adult_root / "Spicy - C.epub").write_text("a story", encoding="utf-8")
        adult_stories = {
            _SPICY: {
                "relpath": "Spicy - C.epub", "title": "Spicy", "author": "C",
                "fandoms": ["Adult"], "format": "epub", "adapter": "literotica",
            },
        }
        if twin:
            (self.adult_root / "Charlie - Twin.epub").write_text("a story", encoding="utf-8")
            adult_stories[_url("Charlie")] = {
                "relpath": "Charlie - Twin.epub", "title": "Charlie", "author": "Twin",
                "fandoms": ["Original"], "format": "epub", "adapter": "ffn",
            }
        data = {
            "version": SCHEMA_VERSION,
            "libraries": {
                str(self.main_root): {"stories": stories, "untrackable": []},
                str(self.adult_root): {"stories": adult_stories, "untrackable": []},
            },
        }
        self.index = LibraryIndex(self.main_root / "idx.json", data)
        monkeypatch.setattr(
            LibraryIndex, "load", classmethod(lambda cls, path=None: self.index),
        )
        monkeypatch.setattr(LibraryIndex, "save", lambda index: None)

        # Every message box, as (text, title). ``answers`` maps a piece of
        # a box's text to what the box returns; a box nothing matches
        # returns OK.
        self.boxes: list[tuple[str, str]] = []
        self.answers: dict[str, int] = {}
        # Something to run when a box whose text holds the key comes up,
        # before it is answered: what happens while the user reads it.
        self.while_box_is_up: dict[str, object] = {}

        def message_box(message, caption="", style=0, parent=None):
            self.boxes.append((message, caption))
            for piece, happens in list(self.while_box_is_up.items()):
                if piece in message:
                    del self.while_box_is_up[piece]
                    happens()
            for piece, answer in self.answers.items():
                if piece in message:
                    return answer
            return wx.OK

        monkeypatch.setattr(wx, "MessageBox", message_box)

        # The main window, as far as the list uses it.
        self.logged: list[str] = []
        self.spoken: list[str] = []
        # Said whatever the setting for finished jobs: the answer to a
        # command that did nothing.
        self.replied: list[str] = []
        self.opened_in_reader: list[str] = []
        self.updates_asked_for: list[str] = []
        self.update_options: list[dict] = []
        self.update_problem: str | None = None
        self.main = wx.Frame(None)
        self.main._log = self.logged.append
        self.main._announce = self.spoken.append
        self.main._announce_now = self.replied.append
        self.main._open_reader_for_file = (
            lambda path, **details: self.opened_in_reader.append(path)
        )

        def begin_update(path, **options):
            self.updates_asked_for.append(path)
            self.update_options.append(options)
            return self.update_problem

        self.main._begin_update_for_path = begin_update
        self.frame = LibraryBrowserFrame(self.main, _Prefs(self.main_root, self.adult_root))
        self.panel = self.frame.panel
        self.list = self.panel.list_ctrl

        # Every menu that would have been shown, as (item labels with
        # None for a separator, position). ``choose`` is the label of the
        # item the stand-in picks; ``while_menu_is_open`` runs first.
        self.menus: list[tuple[list, object]] = []
        self.choose: str | None = None
        self.while_menu_is_open = None

        def ask_menu(menu, position):
            labels = [
                None if item.IsSeparator() else item.GetItemLabel()
                for item in menu.GetMenuItems()
            ]
            self.menus.append((labels, position))
            if self.while_menu_is_open is not None:
                self.while_menu_is_open()
            for item in menu.GetMenuItems():
                if not item.IsSeparator() and item.GetItemLabel() == self.choose:
                    return item.GetId()
            return wx.ID_NONE

        monkeypatch.setattr(self.panel, "_ask_menu", ask_menu)

    def close(self):
        self.frame.Destroy()
        self.main.Destroy()

    # What the tests do to the list and read from it.

    def row(self, title: str, author: str = ""):
        """The listed row of the story called ``title``."""
        for row in self.panel._visible:
            if row.title == title and (not author or row.author == author):
                return row
        raise AssertionError(f"{title!r} is not in the list")

    def index_of(self, title: str, author: str = "") -> int:
        return self.panel._visible.index(self.row(title, author))

    def put_cursor_on(self, title: str, author: str = ""):
        index = self.index_of(title, author)
        self.list.Select(index)
        self.list.Focus(index)
        return self.panel._visible[index]

    def cursor_is_on(self) -> str:
        """The title of the selected story, checking the focus is on it too."""
        selected = self.list.GetFirstSelected()
        assert selected == self.list.GetFocusedItem(), "selection and focus are on different rows"
        return self.panel._visible[selected].title

    def entry(self, title: str, root: Path | None = None) -> dict:
        """The index's own record of the story."""
        for url, entry in self.index.stories_in(root or self.main_root):
            if url == _url(title):
                return entry
        raise AssertionError(f"{title!r} is not in the index")

    def right_click(self, index: int) -> None:
        """What the list raises when a story is right-clicked."""
        event = wx.ListEvent(wx.wxEVT_LIST_ITEM_RIGHT_CLICK, self.list.GetId())
        event.SetEventObject(self.list)
        event.SetIndex(index)
        self.list.GetEventHandler().ProcessEvent(event)

    def context_menu_request(self, position=None) -> None:
        """What the list raises for Shift+F10 or the Applications key
        (no position), or after a mouse click (a position on screen)."""
        event = wx.ContextMenuEvent(
            wx.wxEVT_CONTEXT_MENU, self.list.GetId(),
            wx.DefaultPosition if position is None else position,
        )
        event.SetEventObject(self.list)
        self.list.GetEventHandler().ProcessEvent(event)

    def press_enter_on(self, index: int) -> None:
        """What the list raises for Enter or a double click on a row."""
        event = wx.ListEvent(wx.wxEVT_LIST_ITEM_ACTIVATED, self.list.GetId())
        event.SetEventObject(self.list)
        event.SetIndex(index)
        self.list.GetEventHandler().ProcessEvent(event)

    def press_key(self, key_code: int, *, shift: bool = False, control: bool = False, alt: bool = False) -> bool:
        """What a key pressed on a story sends, with whatever was held at
        the time. Returns whether nothing in Ficary took the key.

        Every platform sends the key hook first (EVT_CHAR_HOOK), and the
        key itself only if nothing took the hook. Modelled on Windows,
        the strictest: there the list keeps Enter for itself only when
        nothing is held with it, so Enter with Shift or Ctrl held never
        reaches the list's own key handler (the window's dialog keys
        take it). GTK sends it on, so a handler waiting for it there
        passed here, and did nothing on Windows, until the Windows
        checks pressed Shift+Enter for real (2026-12-04).

        Before wxPython 4.3 an event made here says whatever was in
        memory when asked whether it is a held key repeating. The list
        asks on Windows only (KEY_REPEATS_ARE_MARKED), and the Windows
        checks install 4.3 or later."""
        is_enter = key_code in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER)
        for event_type in (wx.wxEVT_CHAR_HOOK, wx.wxEVT_KEY_DOWN):
            if event_type == wx.wxEVT_KEY_DOWN and is_enter and (shift or control):
                return True
            event = wx.KeyEvent(event_type)
            event.SetEventObject(self.list)
            event.SetId(self.list.GetId())
            event.SetKeyCode(key_code)
            event.SetShiftDown(shift)
            event.SetControlDown(control)
            event.SetAltDown(alt)
            if self.list.GetEventHandler().ProcessEvent(event):
                return False
        return True

    def press_story_actions(self) -> None:
        """What the Story Actions button raises when it is pressed."""
        button = self.panel.actions_btn
        event = wx.CommandEvent(wx.wxEVT_BUTTON, button.GetId())
        event.SetEventObject(button)
        button.GetEventHandler().ProcessEvent(event)

    def clipboard_text(self) -> str:
        copied = wx.TextDataObject()
        assert wx.TheClipboard.Open()
        try:
            assert wx.TheClipboard.GetData(copied)
        finally:
            wx.TheClipboard.Close()
        return copied.GetText()

    def add_story_that_sorts_first(self) -> None:
        """A download finishing in the background: a new story at the top
        of the list, so every other story moves down a row."""
        (self.main_root / "Aardvark - Someone.epub").write_text("a story", encoding="utf-8")
        self.index._library(self.main_root)["stories"]["https://www.fanfiction.net/s/99/"] = {
            "relpath": "Aardvark - Someone.epub", "title": "Aardvark", "author": "Someone",
            "fandoms": ["Original"], "format": "epub", "adapter": "ffn",
        }
        self.panel.reload()


def answered_without_a_box(library, message: str) -> None:
    """The story list answered with ``message`` the way it answers a command that did nothing (a box until 2026-12-01, when Matt asked for fewer): on the line under the list and in the status log, and said by the screen reader whatever the setting for finished jobs, so through the main window's way of saying things at once, not its way of announcing finished jobs."""
    assert library.boxes == []
    assert library.panel.count_ctrl.GetLabel() == message
    assert library.logged[-1] == message
    assert library.replied == [message]
    assert message not in library.spoken


@pytest.fixture
def library(wx_app, monkeypatch, tmp_path):
    made = _Library(monkeypatch, tmp_path)
    yield made
    made.close()


def _menu_labels(panel, row) -> list:
    """The labels of ``row``'s menu, top to bottom, None for a separator."""
    menu, _ = panel._build_story_menu(panel._story_actions(row))
    try:
        return [
            None if item.IsSeparator() else item.GetItemLabel()
            for item in menu.GetMenuItems()
        ]
    finally:
        menu.Destroy()


# ── What a story's menu holds ──────────────────────────────────────────


def test_a_storys_menu_holds_what_can_be_done_to_it_in_order(library):
    assert _menu_labels(library.panel, library.row("Charlie")) == [
        "&Open in Reader",
        "Speak &Summary\tAlt+Enter",
        "Check for &Updates",
        "Update with Fres&h Copy",
        "Re-&export...",
        "Remove Author's Notes with A&I...",
        None,
        "Open Containing &Folder",
        "Open in Default Progra&m\tShift+Enter",
        "Open Story Page in Bro&wser",
        "Author's Fa&vourites...",
        None,
        "Copy &Path",
        "Copy Story &Link",
        None,
        "Mark &Adult",
        "Mark A&bandoned",
        None,
        "&Delete...",
    ]


def test_a_plain_text_story_opens_in_the_reader_but_is_not_offered_re_export(
    wx_app, monkeypatch, tmp_path,
):
    """The reader works out a text file's chapters from its lines, so a
    .txt story is offered the reader. Re-export reads back only the
    chapters of a book Ficary made as an EPUB or web page, so its menu
    leaves that out instead of offering what cannot work."""
    library = _Library(monkeypatch, tmp_path, plain_text="Bravo")
    try:
        assert _menu_labels(library.panel, library.row("Bravo")) == [
            "&Open in Reader",
            "Speak &Summary\tAlt+Enter",
            "Check for &Updates",
            "Update with Fres&h Copy",
            None,
            "Open Containing &Folder",
            "Open in Default Progra&m\tShift+Enter",
            "Open Story Page in Bro&wser",
            "Author's Fa&vourites...",
            None,
            "Copy &Path",
            "Copy Story &Link",
            None,
            "Mark &Adult",
            "Mark A&bandoned",
            None,
            "&Delete...",
        ]
    finally:
        library.close()


def test_the_menu_names_what_each_mark_would_do_to_this_story(library):
    library.entry("Delta")["adult"] = True
    library.entry("Delta")["abandoned_at"] = "2026-11-01T00:00:00Z"
    library.panel.adult_chk.SetValue(True)
    library.panel.reload()

    labels = _menu_labels(library.panel, library.row("Delta"))

    assert "Mark &Not Adult" in labels and "Mark &Adult" not in labels
    assert "&Revive Story" in labels and "Mark A&bandoned" not in labels


def test_no_two_items_of_a_menu_share_an_access_key(library):
    """Two items with one underlined letter leave that letter moving
    between them instead of choosing either."""
    library.entry("Delta")["adult"] = True
    library.entry("Echo")["abandoned_at"] = "2026-11-01T00:00:00Z"
    library.entry("Alpha")["adult"] = True
    library.entry("Alpha")["abandoned_at"] = "2026-11-01T00:00:00Z"
    library.panel.adult_chk.SetValue(True)
    library.panel.reload()

    for title in ("Alpha", "Charlie", "Delta", "Echo"):
        labels = [label for label in _menu_labels(library.panel, library.row(title)) if label]
        keys = [label[label.index("&") + 1].lower() for label in labels]
        assert len(keys) == len(labels), f"{title}: an item has no access key"
        assert len(set(keys)) == len(keys), f"{title}: {labels} share an access key"


# ── Which story a menu is about ────────────────────────────────────────


def test_a_right_click_on_a_story_opens_that_storys_menu_at_the_mouse(library):
    library.put_cursor_on("Alpha")
    library.choose = "Mark A&bandoned"

    library.right_click(library.index_of("Delta"))

    assert len(library.menus) == 1
    labels, position = library.menus[0]
    assert labels[0] == "&Open in Reader"
    assert position is None, "at the mouse pointer, not at a worked-out place"
    assert library.cursor_is_on() == "Delta"
    assert library.entry("Delta").get("abandoned_at")
    assert not library.entry("Alpha").get("abandoned_at")


def test_a_right_click_puts_the_cursor_on_the_story_whatever_is_chosen(library):
    """The highlight and the screen reader's place both say which story
    the menu is about, and stay there when it is closed with no choice."""
    library.put_cursor_on("Alpha")
    library.choose = None

    library.right_click(library.index_of("Delta"))

    assert len(library.menus) == 1
    assert library.cursor_is_on() == "Delta"


class _RightClickOn:
    """A right-click event that names a row, for calling the handler
    directly: an error raised inside a handler the list calls is printed
    and dropped, and a test could not tell it from the click being
    ignored."""

    def __init__(self, index: int):
        self._index = index

    def GetIndex(self) -> int:
        return self._index


def test_a_right_click_that_is_on_no_story_opens_nothing(library):
    """The generic list reports a right click in an empty list as row -1.
    Row -1 must not be taken for the last story, nor handed to the list
    as a row to select: to Windows' own list, -1 means every row."""
    library.put_cursor_on("Bravo")
    selections = []
    library.list.Bind(wx.EVT_LIST_ITEM_SELECTED, lambda event: selections.append(event.GetIndex()))

    library.right_click(-1)
    library.right_click(len(library.panel._visible))
    library.panel._on_item_right_click(_RightClickOn(-1))
    library.panel._on_item_right_click(_RightClickOn(len(library.panel._visible)))

    assert library.menus == []
    assert selections == []
    assert library.cursor_is_on() == "Bravo"


def test_a_right_click_moves_the_screen_readers_place_on_a_list_that_does_not(
    library, monkeypatch,
):
    """Windows' own list keeps selection and focus apart: selecting a
    row leaves the focus, which is where a screen reader is, on the old
    one (wxWidgets src/msw/listctrl.cpp, SetItemState). The generic list
    these tests run on moves both together, so here the focus is made to
    stay put unless it is asked to move, as it does there."""
    alpha = library.index_of("Alpha")
    delta = library.index_of("Delta")
    library.put_cursor_on("Alpha")
    focus = [alpha]
    monkeypatch.setattr(library.list, "GetFocusedItem", lambda: focus[0])
    monkeypatch.setattr(library.list, "Focus", lambda index: focus.__setitem__(0, index))
    library.choose = None

    library.right_click(delta)

    assert library.list.GetFirstSelected() == delta
    assert focus == [delta]


def test_the_keyboard_opens_the_focused_storys_menu_under_its_row(library):
    library.put_cursor_on("Bravo")
    library.choose = "Mark A&bandoned"

    library.context_menu_request()

    assert len(library.menus) == 1
    _, position = library.menus[0]
    row_rect = library.list.GetItemRect(library.index_of("Bravo"))
    assert position is not None, "not at the mouse pointer, which can be anywhere"
    assert position.y == row_rect.y + row_rect.height
    assert row_rect.x < position.x < row_rect.x + row_rect.width
    assert library.entry("Bravo").get("abandoned_at")


def test_a_menu_request_made_by_the_mouse_is_left_to_the_right_click(library):
    """A right click raises this event as well, after the right-click one,
    and raises it alone on blank space. Answering it would open a second
    menu on a story, and a menu about nothing on blank space."""
    library.put_cursor_on("Bravo")
    library.context_menu_request(wx.Point(300, 200))
    assert library.menus == []


def test_the_keyboard_request_opens_nothing_when_no_story_is_listed(library):
    library.panel.search_ctrl.SetValue("no story is called this")
    library.panel._apply_filter()
    assert library.panel._visible == []

    library.context_menu_request()

    assert library.menus == []


def test_closing_the_menu_without_choosing_does_nothing(library):
    library.put_cursor_on("Bravo")
    library.choose = None

    library.context_menu_request()

    assert len(library.menus) == 1
    assert library.boxes == [] and library.spoken == [] and library.logged == []
    assert not library.entry("Bravo").get("abandoned_at")


def test_a_second_request_while_a_menu_is_open_opens_no_second_menu(library):
    library.put_cursor_on("Bravo")
    library.while_menu_is_open = lambda: library.right_click(library.index_of("Delta"))

    library.context_menu_request()

    assert len(library.menus) == 1


# ── What is chosen is done to the story the menu was opened on ─────────


def test_the_choice_is_done_to_the_menus_story_after_the_list_moved_under_it(library):
    """A download finishes while the menu is open: the list is reloaded,
    every story moves down a row, and the selection ends up elsewhere.
    The choice still belongs to the story the menu was opened on."""
    library.put_cursor_on("Charlie")
    library.choose = "Mark A&bandoned"

    def a_download_finishes_and_the_cursor_moves():
        library.add_story_that_sorts_first()
        library.put_cursor_on("Alpha")

    library.while_menu_is_open = a_download_finishes_and_the_cursor_moves

    library.context_menu_request()

    assert library.entry("Charlie").get("abandoned_at")
    for other in ("Alpha", "Bravo", "Delta", "Echo"):
        assert not library.entry(other).get("abandoned_at"), other
    assert library.cursor_is_on() == "Charlie", "back on the story the menu was about"


def test_a_story_that_went_while_its_menu_was_open_is_left_alone(library):
    library.put_cursor_on("Charlie")
    library.choose = "&Delete..."

    def the_story_is_dropped_by_a_rescan():
        del library.index._library(library.main_root)["stories"][_url("Charlie")]
        library.panel.reload()

    library.while_menu_is_open = the_story_is_dropped_by_a_rescan

    library.context_menu_request()

    answered_without_a_box(library, "That story is no longer in the library, so nothing was done.")
    for title in _TITLES:
        assert (library.main_root / f"{title} - Someone.epub").exists(), title


def test_an_action_that_stopped_applying_while_the_menu_was_open_is_not_run(library):
    """Re-export was offered, and another re-export started before it was
    chosen. The choice is refused with the reason, not started alongside."""
    library.put_cursor_on("Charlie")
    library.choose = "Re-&export..."
    library.while_menu_is_open = lambda: setattr(library.panel, "_reexport_running", True)

    library.context_menu_request()

    answered_without_a_box(library, "Another story is still being re-exported. Try again when it has finished.")


def test_an_action_the_story_no_longer_offers_is_not_run(library):
    """The menu was made, then the story changed so the chosen command is no longer in its menu at all."""
    row = library.put_cursor_on("Charlie")
    assert library.panel.run_story_action("no-such-command", library.panel._story_key(row)) is False
    answered_without_a_box(library, "That can no longer be done to this story, so nothing was done.")


def test_re_export_reached_while_one_runs_says_why_without_asking_for_a_format(library):
    """The menu offers Re-export greyed while one runs, so this is the check behind it, for any other way the command is reached."""
    library.panel._reexport_running = True
    library.panel._reexport_story(library.put_cursor_on("Charlie"))
    answered_without_a_box(library, "Another story is still being re-exported. Try again when it has finished.")


def test_an_update_asked_for_while_the_main_window_is_busy_says_why_it_waits(library):
    library.main._global_busy = True
    library.panel._update_story(library.put_cursor_on("Charlie"))
    assert library.updates_asked_for == []
    answered_without_a_box(library, "The main window is busy with another job. Wait for it to finish, then try again.")


def test_two_copies_under_one_address_are_told_apart_by_their_folder(
    wx_app, monkeypatch, tmp_path,
):
    """The same story can be in the main library and the adult one. The
    menu opened on the adult folder's copy acts on that copy."""
    library = _Library(monkeypatch, tmp_path, twin=True)
    try:
        library.panel.adult_chk.SetValue(True)
        library.panel._apply_filter()
        library.put_cursor_on("Charlie", author="Twin")
        library.choose = "Mark A&bandoned"

        library.context_menu_request()

        assert library.entry("Charlie", library.adult_root).get("abandoned_at")
        assert not library.entry("Charlie", library.main_root).get("abandoned_at")
        assert library.panel._visible[library.list.GetFirstSelected()].author == "Twin"
    finally:
        library.close()


# ── Where the cursor goes when a story leaves the list ─────────────────


def test_deleting_a_story_leaves_the_cursor_on_the_one_after_it(library):
    """It used to go to the first story in the list, however far down
    the deleted one was."""
    library.answers["from disk?"] = wx.YES

    library.panel._delete_story(library.put_cursor_on("Charlie"))

    assert not (library.main_root / "Charlie - Someone.epub").exists()
    assert [row.title for row in library.panel._visible] == ["Alpha", "Bravo", "Delta", "Echo"]
    assert library.cursor_is_on() == "Delta"


def test_deleting_the_last_story_leaves_the_cursor_on_the_one_before_it(library):
    library.answers["from disk?"] = wx.YES

    library.panel._delete_story(library.put_cursor_on("Echo"))

    assert library.cursor_is_on() == "Delta"


def test_marking_a_story_adult_while_those_are_hidden_moves_to_the_next(library):
    library.panel._toggle_story_adult(library.put_cursor_on("Bravo"))

    assert "Bravo" not in [row.title for row in library.panel._visible]
    assert library.cursor_is_on() == "Charlie"


def test_a_new_search_still_starts_from_the_top(library):
    """Typing a search that leaves the story out is not the story leaving
    the list: the first match is where a search has always put the cursor."""
    library.put_cursor_on("Delta")
    library.panel.search_ctrl.SetValue("ch")
    library.panel._apply_filter()

    assert [row.title for row in library.panel._visible] == ["Charlie", "Echo"]
    assert library.cursor_is_on() == "Charlie", "the first match, not Echo, which was Delta's neighbour"


def test_a_search_that_still_lists_the_story_leaves_the_cursor_on_it(library):
    library.put_cursor_on("Echo")
    library.panel.search_ctrl.SetValue("ch")
    library.panel._apply_filter()

    assert library.cursor_is_on() == "Echo"


# ── What is said afterwards ────────────────────────────────────────────


def test_copy_path_copies_it_logs_it_and_says_so_in_two_words(library):
    row = library.put_cursor_on("Bravo")

    library.panel._copy_story_path(row)

    assert library.clipboard_text() == row.abs_path
    assert library.logged == [f"Copied path: {row.abs_path}"]
    assert library.spoken == ["Path copied."], "a path is too long to have read out"


def test_a_clipboard_in_use_is_said_and_nothing_is_claimed(library, monkeypatch):
    """It used to do nothing and say nothing."""
    monkeypatch.setattr(wx.TheClipboard, "Open", lambda: False)

    library.panel._copy_story_path(library.put_cursor_on("Bravo"))

    assert len(library.boxes) == 1
    assert "the path was not copied" in library.boxes[0][0]
    assert library.spoken == [] and library.logged == []


@pytest.mark.parametrize(("copy", "what"), [("_copy_story_path", "path"), ("_copy_story_link", "link")])
def test_a_clipboard_that_refuses_the_text_is_said_and_nothing_is_claimed(library, monkeypatch, copy, what):
    """Getting the clipboard open is not the text getting onto it."""
    monkeypatch.setattr(wx.TheClipboard, "SetData", lambda data: False)

    getattr(library.panel, copy)(library.put_cursor_on("Bravo"))

    assert len(library.boxes) == 1
    assert f"the {what} was not copied" in library.boxes[0][0]
    assert library.spoken == [] and library.logged == []


def test_an_update_that_was_queued_is_said_and_needs_no_box_dismissed(library):
    row = library.put_cursor_on("Bravo")

    library.panel._update_story(row)

    assert library.updates_asked_for == [row.abs_path]
    assert library.update_options == [{"refetch_all": False}]
    assert library.boxes == []
    assert library.spoken == ["Update check queued for Bravo."]
    assert library.logged == [], "the update writes its own lines in the log"


def test_an_update_that_could_not_start_says_why_and_claims_nothing(library):
    """It used to say "Update started" whether or not one had."""
    library.update_problem = "No source address is recorded in this file."

    library.panel._update_story(library.put_cursor_on("Bravo"))

    assert library.boxes == [
        ("Could not start the update:\n\nNo source address is recorded in this file.", "Library"),
    ]
    assert library.spoken == []
    assert "queued" not in library.panel.count_ctrl.GetLabel()


def test_marking_adult_says_why_the_story_has_gone(library):
    library.panel._toggle_story_adult(library.put_cursor_on("Bravo"))

    assert library.entry("Bravo")["adult"] is True
    assert library.spoken == ["Marked as adult. It is hidden now, because Show adult is not ticked."]
    assert library.logged == ["Marked “Bravo” as adult. It's now hidden — tick Show adult to see it."]


def test_marking_adult_while_adult_stories_show_says_only_that(library):
    library.panel.adult_chk.SetValue(True)
    library.panel._apply_filter()

    library.panel._toggle_story_adult(library.put_cursor_on("Bravo"))

    assert library.spoken == ["Marked as adult."]
    assert library.cursor_is_on() == "Bravo"


def test_abandoned_and_revived_are_each_said(library):
    library.panel._toggle_story_abandoned(library.put_cursor_on("Bravo"))
    assert library.entry("Bravo").get("abandoned_at")

    library.panel._toggle_story_abandoned(library.put_cursor_on("Bravo"))
    assert "abandoned_at" not in library.entry("Bravo")

    assert library.spoken == [
        "Marked abandoned. Update checks will skip it.",
        "Revived. It will be checked for updates again.",
    ]


def test_a_mark_that_changed_nothing_is_not_reported_as_made(library):
    """The list showed the story as not abandoned, but the index already
    had it marked. It used to say "Marked abandoned" all the same."""
    stale_row = library.put_cursor_on("Bravo")
    library.entry("Bravo")["abandoned_at"] = "2026-11-01T00:00:00Z"

    library.panel._toggle_story_abandoned(stale_row)

    assert library.spoken == ["“Bravo” was already marked abandoned, so nothing was changed."]


def test_deleted_is_said_and_stays_on_the_line_under_the_list(library):
    """The line was rewritten by the reload that followed, so "Deleted"
    was gone as soon as it was written."""
    library.answers["from disk?"] = wx.YES

    library.panel._delete_story(library.put_cursor_on("Charlie"))

    assert library.panel.count_ctrl.GetLabel() == "Deleted “Charlie” (Charlie - Someone.epub)."
    assert library.spoken == ["Deleted Charlie."]
    assert library.logged == ["Deleted “Charlie” (Charlie - Someone.epub)."]


def test_the_delete_question_names_the_story_and_no_is_the_end_of_it(library):
    library.answers["from disk?"] = wx.NO

    library.panel._delete_story(library.put_cursor_on("Charlie"))

    question, title = library.boxes[0]
    assert "“Charlie”" in question and "cannot be undone" in question
    assert title == "Delete story"
    assert (library.main_root / "Charlie - Someone.epub").exists()
    assert library.spoken == [] and library.logged == []


def test_nothing_is_deleted_when_the_story_changed_while_the_question_was_up(library):
    """The file the question named is the only one that may be deleted.
    Here the story's file was moved by the time the answer came."""
    library.answers["from disk?"] = wx.YES

    def the_file_is_moved():
        (library.main_root / "Charlie - Someone.epub").rename(library.main_root / "Charlie moved.epub")
        library.entry("Charlie")["relpath"] = "Charlie moved.epub"
        library.panel.reload()

    library.while_box_is_up["from disk?"] = the_file_is_moved

    library.panel._delete_story(library.put_cursor_on("Charlie"))

    assert (library.main_root / "Charlie moved.epub").exists()
    # The question was the only box; why nothing happened is the answer.
    assert [text for text, _ in library.boxes if "nothing was deleted" in text] == []
    assert len(library.replied) == 1 and "nothing was deleted" in library.replied[0]
    assert library.panel.count_ctrl.GetLabel() == library.replied[0]
    assert "Charlie" in [row.title for row in library.panel._visible]
    assert library.spoken == []


def test_deleting_the_only_story_listed_says_the_list_is_empty(library):
    library.answers["from disk?"] = wx.YES
    library.panel.search_ctrl.SetValue("charlie")
    library.panel._apply_filter()

    library.panel._delete_story(library.put_cursor_on("Charlie"))

    assert library.spoken == ["Deleted Charlie. No stories are listed now."]


# ── One job of a kind at a time ────────────────────────────────────────


class _ThreadsNotStarted:
    """Stands in for ``threading.Thread`` in the list's module: counts the
    workers asked for and starts none."""

    def __init__(self):
        self.asked_for = 0

    def __call__(self, *args, **kwargs):
        self.asked_for += 1
        return self

    def start(self):
        pass


def test_a_second_re_export_does_not_start_while_one_is_running(library, monkeypatch):
    """The buttons were greyed while one ran, but moving to another row
    lit them up again, and a story's menu never looked at them."""
    from types import SimpleNamespace

    from ficary.library import browser

    # Only the list's own module sees the stand-in, not every thread
    # anything else starts during the test.
    workers = _ThreadsNotStarted()
    monkeypatch.setattr(browser, "threading", SimpleNamespace(Thread=workers))
    bravo = library.row("Bravo")
    charlie = library.row("Charlie")

    library.panel._run_reexport(bravo, Path(bravo.abs_path), "html")
    library.panel._run_reexport(charlie, Path(charlie.abs_path), "html")
    assert workers.asked_for == 1

    labels = _menu_labels(library.panel, charlie)
    assert "Re-&export..." in labels, "greyed, not gone: the menu keeps its shape"
    menu, _ = library.panel._build_story_menu(library.panel._story_actions(charlie))
    greyed = [item.GetItemLabel() for item in menu.GetMenuItems() if not item.IsEnabled()]
    menu.Destroy()
    assert greyed == ["Re-&export..."]

    library.panel._reexport_done("/somewhere/Bravo.html", None, "Bravo", "html")
    assert library.spoken == ["Re-exported Bravo to HTML."]
    library.panel._run_reexport(charlie, Path(charlie.abs_path), "html")
    assert workers.asked_for == 2


def test_a_second_rescan_does_not_start_while_one_is_running(library, monkeypatch):
    from types import SimpleNamespace

    from ficary.library import browser

    workers = _ThreadsNotStarted()
    monkeypatch.setattr(browser, "threading", SimpleNamespace(Thread=workers))

    library.panel._on_rescan(None)
    assert library.spoken == ["Rescan started."]
    library.panel._on_rescan(None)
    assert workers.asked_for == 1
    assert library.boxes == []
    assert library.panel.count_ctrl.GetLabel() == "The library folders are still being read from the last time this was asked for."
    assert library.replied == ["The library folders are still being read from the last time this was asked for."]

    monkeypatch.setattr(library.panel, "reload", lambda: None)
    library.panel._rescan_done(None)
    # Five in the main library and one in the adult one.
    assert library.spoken[-1] == "Rescan finished: 6 stories in the library."
    library.panel._on_rescan(None)
    assert workers.asked_for == 2


def test_a_rescan_that_fails_does_not_leave_the_list_saying_it_is_still_reading(library, monkeypatch):
    from types import SimpleNamespace

    from ficary.library import browser

    monkeypatch.setattr(browser, "threading", SimpleNamespace(Thread=_ThreadsNotStarted()))
    library.panel._on_rescan(None)
    assert library.panel.count_ctrl.GetLabel() == "Reading the library folders again..."

    library.panel._rescan_done("the disk went away")

    assert library.panel.count_ctrl.GetLabel() == "Rescan failed: the disk went away"
    assert library.logged[-1] == "Rescan failed: the disk went away"
    assert [text for text, _ in library.boxes] == ["Rescan failed:\n\nthe disk went away"]
    assert library.spoken == ["Rescan started."], "the box is what is read out"
    # And another can be asked for.
    library.panel._on_rescan(None)
    assert library.panel.count_ctrl.GetLabel() == "Reading the library folders again..."


def test_a_rescan_says_how_many_files_it_could_not_read_and_the_log_names_them(library, monkeypatch):
    """A file that cannot be read keeps the entry it had, or is left out
    if it had none. "Rescan finished" alone said nothing of either."""
    monkeypatch.setattr(library.panel, "reload", lambda: None)
    unread = [(Path("/lib/Broken One.epub"), "not a zip file"), (Path("/lib/Broken Two.html"), "no title")]

    library.panel._rescan_done(None, unread)

    finished = "Rescan finished: 6 stories in the library. 2 files or folders could not be read; the Status log names them."
    assert library.panel.count_ctrl.GetLabel() == finished
    assert library.spoken == [finished]
    assert library.logged == [
        finished,
        f"  Could not read {Path('/lib/Broken One.epub')}: not a zip file",
        f"  Could not read {Path('/lib/Broken Two.html')}: no title",
    ]


def test_a_rescan_that_read_everything_says_nothing_of_unread_files(library, monkeypatch):
    monkeypatch.setattr(library.panel, "reload", lambda: None)

    library.panel._rescan_done(None, [])

    assert library.logged == ["Rescan finished: 6 stories in the library."]


def test_a_long_run_of_unread_files_is_cut_short_in_the_log(library, monkeypatch):
    from ficary.library import browser

    monkeypatch.setattr(library.panel, "reload", lambda: None)
    unread = [(Path(f"/lib/Broken {number}.epub"), "not a zip file") for number in range(browser.UNREAD_FILES_LOGGED + 3)]

    library.panel._rescan_done(None, unread)

    assert len(library.logged) == 1 + browser.UNREAD_FILES_LOGGED + 1
    assert library.logged[-1] == "  ... and 3 more"


class _ThreadsRunAtOnce:
    """Stands in for ``threading.Thread``: the work is done where it is
    started, so a test sees what the worker did."""

    def __init__(self, target=None, args=(), daemon=None):
        self._target = target
        self._args = args

    def start(self):
        self._target(*self._args)


def test_the_files_each_folders_scan_could_not_read_reach_the_end_of_the_rescan(library, monkeypatch):
    """The scans' results were thrown away, so nothing they said got as
    far as the line that says the rescan has finished."""
    from types import SimpleNamespace

    from ficary.library import browser, scanner

    def scan(root, **options):
        return SimpleNamespace(error_files=[(Path(root) / "Broken.epub", "not a zip file")])

    monkeypatch.setattr(scanner, "scan", scan)
    monkeypatch.setattr(browser, "threading", SimpleNamespace(Thread=_ThreadsRunAtOnce))
    monkeypatch.setattr(wx, "CallAfter", lambda function, *arguments: function(*arguments))
    monkeypatch.setattr(library.panel, "reload", lambda: None)

    library.panel._on_rescan(None)

    # One from the main library's folder and one from the adult one's.
    assert "2 files or folders could not be read" in library.panel.count_ctrl.GetLabel()
    assert f"  Could not read {library.main_root / 'Broken.epub'}: not a zip file" in library.logged
    assert f"  Could not read {library.adult_root / 'Broken.epub'}: not a zip file" in library.logged


def test_a_rescan_that_fails_part_way_still_names_the_files_it_could_not_read(library, monkeypatch):
    """The main library's folder is read, with a file it could not read,
    and then the adult one's fails. What was found in the first was
    thrown away with the failure."""
    from types import SimpleNamespace

    from ficary.library import browser, scanner

    def scan(root, **options):
        if Path(root) == library.adult_root:
            raise OSError("the drive went away")
        return SimpleNamespace(error_files=[(Path(root) / "Broken.epub", "not a zip file")])

    monkeypatch.setattr(scanner, "scan", scan)
    monkeypatch.setattr(browser, "threading", SimpleNamespace(Thread=_ThreadsRunAtOnce))
    monkeypatch.setattr(wx, "CallAfter", lambda function, *arguments: function(*arguments))
    monkeypatch.setattr(library.panel, "reload", lambda: None)

    library.panel._on_rescan(None)

    assert library.panel.count_ctrl.GetLabel() == "Rescan failed: the drive went away"
    assert f"  Could not read {library.main_root / 'Broken.epub'}: not a zip file" in library.logged
    assert [text for text, _ in library.boxes] == ["Rescan failed:\n\nthe drive went away"]


def _list_cannot_be_shown():
    raise TypeError("can only join an iterable")


def test_a_list_that_cannot_be_shown_again_does_not_hide_a_rescan_that_failed(library, monkeypatch):
    """Showing the list again is the first thing done once a rescan has
    ended. An index with an entry it cannot show stopped everything after
    it: the failure, the files that could not be read, the box."""
    monkeypatch.setattr(library.panel, "reload", _list_cannot_be_shown)
    unread = [(Path("/lib/Broken One.epub"), "not a zip file")]

    library.panel._rescan_done("the drive went away", unread)

    assert library.panel.count_ctrl.GetLabel() == "Rescan failed: the drive went away"
    assert f"  Could not read {Path('/lib/Broken One.epub')}: not a zip file" in library.logged
    assert [text for text, _ in library.boxes] == ["Rescan failed:\n\nthe drive went away"]


def test_a_list_that_cannot_be_shown_again_after_a_rescan_is_said(library, monkeypatch):
    """The rescan itself worked; "Reading the library folders again..."
    stayed under the list for good."""
    monkeypatch.setattr(library.panel, "reload", _list_cannot_be_shown)

    library.panel._rescan_done(None, [])

    said = "Rescan finished, but the story list could not be shown again: can only join an iterable"
    assert library.panel.count_ctrl.GetLabel() == said
    assert library.spoken == [said]


def test_a_rescan_that_fails_with_no_words_is_still_a_failure(library, monkeypatch):
    """An error can carry no message. Its empty text was taken to mean
    nothing had gone wrong, and "Rescan finished" was said."""
    from types import SimpleNamespace

    from ficary.library import browser, scanner

    def scan(root, **options):
        raise OSError()

    monkeypatch.setattr(scanner, "scan", scan)
    monkeypatch.setattr(browser, "threading", SimpleNamespace(Thread=_ThreadsRunAtOnce))
    monkeypatch.setattr(wx, "CallAfter", lambda function, *arguments: function(*arguments))
    monkeypatch.setattr(library.panel, "reload", lambda: None)

    library.panel._on_rescan(None)

    assert library.panel.count_ctrl.GetLabel() == "Rescan failed: OSError"
    assert not any("Rescan finished" in line for line in library.logged)


def test_a_re_export_that_fails_with_no_words_is_still_a_failure(library, monkeypatch):
    """The same for Re-export, which said "Re-exported ... to: None"."""
    from types import SimpleNamespace

    from ficary.library import browser

    def fails(path, fmt, out_dir):
        raise ValueError()

    monkeypatch.setattr(browser, "_reexport_file", fails)
    monkeypatch.setattr(browser, "threading", SimpleNamespace(Thread=_ThreadsRunAtOnce))
    monkeypatch.setattr(wx, "CallAfter", lambda function, *arguments: function(*arguments))
    bravo = library.put_cursor_on("Bravo")

    library.panel._run_reexport(bravo, Path(bravo.abs_path), "html")

    assert [text for text, _ in library.boxes] == ["Re-export failed:\n\nValueError"]
    assert library.spoken == [] and library.logged == []
    assert library.panel.count_ctrl.GetLabel() == "Re-export failed."


# ── Enter ──────────────────────────────────────────────────────────────


def test_enter_opens_the_story_it_was_pressed_on(library):
    library.put_cursor_on("Alpha")

    library.press_enter_on(library.index_of("Delta"))

    assert library.opened_in_reader == [library.row("Delta").abs_path]


def test_enter_on_a_plain_text_story_opens_it_in_the_reader(
    wx_app, monkeypatch, tmp_path,
):
    """A text file is a story the reader opens, so Enter opens it like
    any other."""
    library = _Library(monkeypatch, tmp_path, plain_text="Bravo")
    try:
        library.press_enter_on(library.index_of("Bravo"))

        assert library.opened_in_reader == [library.row("Bravo").abs_path]
    finally:
        library.close()


def test_enter_on_a_file_the_reader_cant_open_explains_and_does_nothing_else(
    wx_app, monkeypatch, tmp_path,
):
    """Leaving Open in Reader out of a story's menu must not make Enter do
    the next thing in the menu instead."""
    library = _Library(monkeypatch, tmp_path, odd_file="Bravo")
    try:
        library.press_enter_on(library.index_of("Bravo"))

        assert library.opened_in_reader == []
        assert library.updates_asked_for == []
        answered_without_a_box(library, "The reader opens EPUB books, web pages and text files; this is a .pdf.")
    finally:
        library.close()


# ── The main window's side ─────────────────────────────────────────────


def test_the_main_window_hands_back_what_stopped_an_update(wx_app, tmp_path):
    """The list asks the main window to update a story's file. It must
    be told when that could not be queued, and why."""
    from ficary.gui import MainFrame

    frame = MainFrame()
    try:
        problem = frame._begin_update_for_path(str(tmp_path / "not there.epub"))
        assert problem, "a file that is not there cannot be updated"
        with frame._log_lock:
            logged = "".join(frame._log_queue)
        assert f"Error: {problem}" in logged
    finally:
        frame.Destroy()


# ── The Story Actions button ───────────────────────────────────────────


def test_the_story_list_has_one_button_for_all_of_it(library):
    """Seven buttons stood under the list, one for each action, and an
    eighth for Rescan. (Close belongs to the window these tests put the
    list in.)"""
    buttons = [child.GetLabel() for child in library.panel.GetChildren() if isinstance(child, wx.Button)]
    assert buttons == ["Story Actio&ns", "&Close"]


def test_story_actions_opens_the_selected_storys_menu_under_the_button(library):
    library.put_cursor_on("Delta")
    library.choose = "Mark A&bandoned"

    library.press_story_actions()

    assert len(library.menus) == 1
    labels, position = library.menus[0]
    assert labels[0] == "&Open in Reader"
    button = library.panel.actions_btn.GetScreenRect()
    assert position == library.list.ScreenToClient(wx.Point(button.x, button.y + button.height))
    assert library.entry("Delta").get("abandoned_at")


def test_story_actions_is_about_the_story_the_screen_reader_is_on(library, monkeypatch):
    """The focus can be on one story while another is selected. The
    Details box follows the focus, so the button's menu must be about
    that story too. It was about the selected one, while Shift+F10 and
    Delete were about the focused one."""
    library.put_cursor_on("Alpha")
    monkeypatch.setattr(library.list, "GetFocusedItem", lambda: library.index_of("Delta"))
    library.choose = "Mark A&bandoned"

    library.press_story_actions()

    assert library.entry("Delta").get("abandoned_at")
    assert not library.entry("Alpha").get("abandoned_at")


def test_with_no_row_focused_the_selected_story_is_the_one(library, monkeypatch):
    """Windows' own list can have a selected row and no focused one:
    selecting a row there does not move the focus to it."""
    library.put_cursor_on("Delta")
    monkeypatch.setattr(library.list, "GetFocusedItem", lambda: -1)
    library.choose = "Mark A&bandoned"

    library.press_story_actions()

    assert library.entry("Delta").get("abandoned_at")


def test_with_no_story_selected_the_button_is_still_about_the_focused_one(library):
    """A click on blank space takes the selection off every story and
    leaves the focus on one. Shift+F10 and Delete went on working there
    and the button went grey."""
    index = library.index_of("Charlie")
    library.put_cursor_on("Charlie")
    library.list.Select(index, 0)
    assert library.list.GetFirstSelected() == -1 and library.list.GetFocusedItem() == index

    assert library.panel.actions_btn.IsEnabled()
    library.press_story_actions()

    assert len(library.menus) == 1
    assert library.cursor_is_on() == "Charlie", "opening the menu selects the story it is about"


def test_story_actions_is_greyed_while_no_story_is_listed(library):
    assert library.panel.actions_btn.IsEnabled()

    library.panel.search_ctrl.SetValue("no story is called this")
    library.panel._apply_filter()
    assert not library.panel.actions_btn.IsEnabled()
    library.press_story_actions()
    # And called directly, where an error would not be swallowed on its
    # way out of the button.
    library.panel._on_story_actions(None)
    assert library.menus == []

    library.panel.search_ctrl.SetValue("")
    library.panel._apply_filter()
    assert library.panel.actions_btn.IsEnabled()


def test_a_re_export_under_way_does_not_grey_the_button(library, monkeypatch):
    """Only Re-export waits for the one that is running."""
    from types import SimpleNamespace

    from ficary.library import browser

    monkeypatch.setattr(browser, "threading", SimpleNamespace(Thread=_ThreadsNotStarted()))
    bravo = library.put_cursor_on("Bravo")

    library.panel._run_reexport(bravo, Path(bravo.abs_path), "html")

    assert library.panel.actions_btn.IsEnabled()


def test_story_actions_has_an_access_key_nothing_else_in_the_main_window_claims(wx_app):
    """Four letters were each claimed twice in this window, and a letter
    claimed twice only moves between its two owners."""
    from ficary.gui import MainFrame

    def access_key(label):
        return label[label.index("&") + 1].lower() if "&" in label else None

    frame = MainFrame()
    try:
        button = frame.library_panel.actions_btn
        claimed = []

        def collect(window):
            for child in window.GetChildren():
                if isinstance(child, wx.TopLevelWindow):
                    continue
                if child is not button and isinstance(child, (wx.StaticText, wx.Button, wx.CheckBox)):
                    claimed.append(access_key(child.GetLabel()))
                collect(child)

        collect(frame)
        menu_bar = frame.GetMenuBar()
        claimed += [access_key(menu_bar.GetMenuLabel(index)) for index in range(menu_bar.GetMenuCount())]
        assert access_key(button.GetLabel()) == "n"
        assert "n" not in claimed
    finally:
        frame.Destroy()


def test_rescan_is_in_the_library_menu_and_runs_the_lists_rescan(wx_app, monkeypatch):
    from ficary.gui import MainFrame

    frame = MainFrame()
    try:
        asked = []
        monkeypatch.setattr(frame.library_panel, "_on_rescan", asked.append)
        menu_bar = frame.GetMenuBar()
        library_menu = menu_bar.GetMenu(menu_bar.FindMenu("Library"))
        rescan = next(item for item in library_menu.GetMenuItems() if item.GetItemLabelText() == "Rescan Library Folders")
        chosen = wx.CommandEvent(wx.wxEVT_MENU, rescan.GetId())
        chosen.SetEventObject(frame)

        frame.GetEventHandler().ProcessEvent(chosen)

        assert len(asked) == 1
    finally:
        frame.Destroy()


# ── The Delete key ─────────────────────────────────────────────────────


def test_delete_on_a_story_asks_before_deleting_it(library):
    library.put_cursor_on("Charlie")
    library.answers["from disk?"] = wx.NO

    library.press_key(wx.WXK_DELETE)

    assert "“Charlie”" in library.boxes[0][0]
    assert (library.main_root / "Charlie - Someone.epub").exists()

    library.answers["from disk?"] = wx.YES
    library.press_key(wx.WXK_NUMPAD_DELETE)

    assert not (library.main_root / "Charlie - Someone.epub").exists()
    assert library.cursor_is_on() == "Delta"


def test_delete_is_about_the_story_the_screen_reader_is_on(library, monkeypatch):
    """On Windows' own list the focus can be on one row while another is
    selected. The key is pressed on the focused one."""
    library.put_cursor_on("Alpha")
    monkeypatch.setattr(library.list, "GetFocusedItem", lambda: library.index_of("Delta"))
    library.answers["from disk?"] = wx.NO

    library.press_key(wx.WXK_DELETE)

    assert "“Delta”" in library.boxes[0][0]


def test_every_other_key_is_left_to_the_list(library):
    """Letters are how a long list is searched by typing a title."""
    library.put_cursor_on("Charlie")

    left_to_the_list = library.press_key(ord("D"))

    assert left_to_the_list
    assert library.boxes == []


@pytest.mark.parametrize("held", ["shift", "control", "alt"])
@pytest.mark.parametrize("key_code", [wx.WXK_DELETE, wx.WXK_NUMPAD_DELETE])
def test_delete_with_another_key_held_is_left_to_the_list(library, held, key_code):
    """Shift+Delete and Ctrl+Delete are other keys."""
    library.put_cursor_on("Charlie")
    library.answers["from disk?"] = wx.NO

    left_to_the_list = library.press_key(key_code, **{held: True})

    assert left_to_the_list
    assert library.boxes == []


class _KeyPressed:
    """A key event for calling the handler directly, where an error is
    not swallowed on its way out of the list."""

    def __init__(self, key_code: int, *, held: int = wx.MOD_NONE, still_held: bool = False):
        self._key_code = key_code
        self._held = held
        self._still_held = still_held
        self.left_to_the_list = False

    def GetKeyCode(self) -> int:
        return self._key_code

    def HasAnyModifiers(self) -> bool:
        return self._held != wx.MOD_NONE

    def GetModifiers(self) -> int:
        return self._held

    def IsAutoRepeat(self) -> bool:
        return self._still_held

    def Skip(self) -> None:
        self.left_to_the_list = True


def test_a_press_is_not_thrown_away_on_the_events_word_that_it_is_a_repeat(library):
    """wx sets a key event's "this is a held key repeating" mark on
    Windows only. On GTK it is always no, and on a Mac it is never set,
    so it holds whatever was in memory. Trusting it would have Delete do
    nothing on a Mac, some of the time. The question is what stops a
    held key: it takes the keyboard while it is up."""
    library.put_cursor_on("Charlie")
    library.answers["from disk?"] = wx.NO
    said_to_be_a_repeat = _KeyPressed(wx.WXK_DELETE, still_held=True)

    library.panel._on_list_key(said_to_be_a_repeat)

    assert not said_to_be_a_repeat.left_to_the_list
    assert "“Charlie”" in library.boxes[0][0]


def test_delete_with_no_story_listed_does_nothing(library):
    library.panel.search_ctrl.SetValue("no story is called this")
    library.panel._apply_filter()

    library.press_key(wx.WXK_DELETE)
    library.panel._on_list_key(_KeyPressed(wx.WXK_DELETE))

    assert library.boxes == []


# ── What was added to a story's menu ───────────────────────────────────


def test_update_with_fresh_copy_asks_for_every_chapter_again(library):
    row = library.put_cursor_on("Bravo")

    library.panel._update_story_with_fresh_copy(row)

    assert library.updates_asked_for == [row.abs_path]
    assert library.update_options == [{"refetch_all": True}]
    assert library.spoken == ["Fresh copy queued for Bravo."]
    assert library.logged == []


def test_open_containing_folder_shows_the_file_and_leaves_the_talking_to_the_file_manager(library, monkeypatch):
    from types import SimpleNamespace

    from ficary.library import browser

    shown = []
    # Nothing handed back, as on Windows: Explorer's answer says nothing.
    monkeypatch.setattr(browser, "show_in_file_manager", shown.append)
    workers = _ThreadsNotStarted()
    monkeypatch.setattr(browser, "threading", SimpleNamespace(Thread=workers))
    row = library.put_cursor_on("Bravo")

    library.panel._open_story_folder(row)

    assert shown == [Path(row.abs_path)]
    assert library.spoken == [], "the file manager's own window is being read out"
    # Asked, not opened: that it was asked is all that is known.
    assert library.logged == [f"Asked the file manager for the folder of “Bravo”: {Path(row.abs_path).parent}"]
    assert workers.asked_for == 0, "nothing to wait for"


class _Launcher:
    """Stands in for the program asked to open a folder. ``in_time`` is
    what it answers if it ends within the wait, None if it is still
    running then; ``later`` is what it answers when it does end."""

    def __init__(self, in_time, later=0):
        self.in_time = in_time
        self.later = later
        self.waits = []

    def wait(self, timeout=None):
        import subprocess

        self.waits.append(timeout)
        if timeout is None:
            return self.later
        if self.in_time is None:
            raise subprocess.TimeoutExpired("xdg-open", timeout)
        return self.in_time


def test_where_the_launchers_answer_means_something_it_is_waited_for_off_the_windows_thread(library, monkeypatch):
    from types import SimpleNamespace

    from ficary.library import browser

    launcher = _Launcher(0)
    monkeypatch.setattr(browser, "show_in_file_manager", lambda path: launcher)
    workers = _ThreadsNotStarted()
    monkeypatch.setattr(browser, "threading", SimpleNamespace(Thread=workers))

    library.panel._open_story_folder(library.put_cursor_on("Bravo"))

    assert workers.asked_for == 1
    assert launcher.waits == [], "not waited for on the window's own thread"


def test_a_file_manager_that_starts_and_then_fails_is_said(library, monkeypatch):
    """xdg-open starts whether or not there is anything to open a folder
    with. "Opened" was reported as soon as it had started, and not said
    aloud, so someone listening got neither a window nor a word."""
    from ficary.library import browser

    monkeypatch.setattr(wx, "CallAfter", lambda function, *arguments: function(*arguments))
    folder = Path(library.put_cursor_on("Bravo").abs_path).parent

    library.panel._wait_for_launcher(_Launcher(4), folder)

    assert len(library.boxes) == 1
    assert "could not open the folder" in library.boxes[0][0]
    assert str(folder) in library.boxes[0][0]
    assert library.logged == [f"The file manager could not open the folder: {folder}"]


def test_a_launcher_that_ends_content_says_nothing_more(library, monkeypatch):
    monkeypatch.setattr(wx, "CallAfter", lambda function, *arguments: function(*arguments))

    library.panel._wait_for_launcher(_Launcher(0), Path("/some/folder"))

    assert library.boxes == [] and library.logged == []


def test_a_launcher_still_running_after_the_wait_is_never_reported_on(library, monkeypatch):
    """xdg-open can stay until the window it opened is closed. Whatever
    it answers then, minutes later, is not news about opening it."""
    from ficary.library import browser

    monkeypatch.setattr(wx, "CallAfter", lambda function, *arguments: function(*arguments))
    launcher = _Launcher(None, later=1)

    library.panel._wait_for_launcher(launcher, Path("/some/folder"))

    assert library.boxes == [] and library.logged == []
    # Waited for a while, then left to end in its own time.
    assert launcher.waits == [browser.LAUNCHER_WAIT_SECONDS, None]


def test_a_file_manager_that_will_not_start_is_said_and_nothing_is_claimed(library, monkeypatch):
    from ficary.library import browser

    def will_not_start(path):
        raise OSError("no file manager here")

    monkeypatch.setattr(browser, "show_in_file_manager", will_not_start)

    library.panel._open_story_folder(library.put_cursor_on("Bravo"))

    assert "Could not open the folder" in library.boxes[0][0]
    assert "no file manager here" in library.boxes[0][0]
    assert library.logged == [] and library.spoken == []


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_the_file_manager_is_asked_in_each_systems_own_way(monkeypatch, tmp_path, platform):
    from types import SimpleNamespace

    from ficary.library import browser

    started = []
    monkeypatch.setattr(browser, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(browser, "subprocess", SimpleNamespace(Popen=lambda command: started.append(command) or "the program started"))
    path = tmp_path / "Fandom Name" / "A Story - Someone.epub"

    handed_back = browser.show_in_file_manager(path)

    expected = {
        # One string: Explorer wants the quotation marks inside the argument.
        "win32": f'explorer /select,"{path}"',
        "darwin": ["open", "-R", str(path)],
        "linux": ["xdg-open", str(path.parent)],
    }
    assert started == [expected[platform]]
    # The program is handed back where what it answers on ending says
    # whether the folder opened. Explorer answers 1 either way.
    assert handed_back == (None if platform == "win32" else "the program started")


def test_open_story_page_opens_its_address_in_the_browser(library, monkeypatch):
    from types import SimpleNamespace

    from ficary.library import browser

    opened = []
    monkeypatch.setattr(browser, "webbrowser", SimpleNamespace(open=lambda address: opened.append(address) or True))

    library.panel._open_story_page(library.put_cursor_on("Bravo"))

    assert opened == [_url("Bravo")]
    assert library.boxes == []
    assert library.spoken == [], "the browser's own window is being read out"
    assert library.logged == [f"Asked the browser for the page of “Bravo”: {_url('Bravo')}"]


def test_with_no_browser_to_open_the_address_is_given_instead(library, monkeypatch):
    from types import SimpleNamespace

    from ficary.library import browser

    monkeypatch.setattr(browser, "webbrowser", SimpleNamespace(open=lambda address: False))

    library.panel._open_story_page(library.put_cursor_on("Bravo"))

    assert _url("Bravo") in library.boxes[0][0]
    assert library.logged == []


def test_copy_story_link_copies_its_address_and_says_so(library):
    library.panel._copy_story_link(library.put_cursor_on("Bravo"))

    assert library.clipboard_text() == _url("Bravo")
    assert library.spoken == ["Link copied."]
    assert library.logged == [f"Copied link: {_url('Bravo')}"]


def test_a_story_stored_under_no_web_address_is_offered_neither_its_page_nor_its_link(library):
    """A story saved before one address was kept per story can be stored
    under something that is not one."""
    (library.main_root / "Old Story - Someone.epub").write_text("a story", encoding="utf-8")
    library.index._library(library.main_root)["stories"]["from-a-creators-page/old-story"] = {
        "relpath": "Old Story - Someone.epub", "title": "Old Story", "author": "Someone",
        "fandoms": ["Original"], "format": "epub", "adapter": "ffn",
    }
    library.panel.reload()

    labels = _menu_labels(library.panel, library.row("Old Story"))

    assert "Open Story Page in Bro&wser" not in labels
    assert "Copy Story &Link" not in labels
    assert "Open Containing &Folder" in labels and "Copy &Path" in labels
    assert None not in (labels[0], labels[-1]), "no separator left at either end"
    assert all(not (first is None and second is None) for first, second in zip(labels, labels[1:])), "no two separators together"


@pytest.mark.parametrize("address", [
    "https://www.fanfiction.net/s/1/",
    "HTTP://Example.com/s/1",
    "http://localhost:8080/story",
    "https://例え.jp/物語",
])
def test_a_whole_web_address_is_one(address):
    from ficary.library.browser import is_web_address

    assert is_web_address(address)


@pytest.mark.parametrize("address", [
    "https://",                        # no site in it
    "https:///story",
    "http://[",                        # makes the address reader raise
    "https://example.com:port/story",
    "https://example.com/a story",     # a space
    'https://example.com/"quoted"',
    "https://example.com/s/1\n",
    "ftp://example.com/story",
    "from-a-creators-page/old-story",
    "",
])
def test_what_is_not_a_whole_web_address_is_not_one_and_raises_nothing(address):
    from ficary.library.browser import is_web_address

    assert not is_web_address(address)


def test_a_story_stored_under_an_address_with_no_site_in_it_is_offered_neither_its_page_nor_its_link(library):
    (library.main_root / "Half Address - Someone.epub").write_text("a story", encoding="utf-8")
    library.index._library(library.main_root)["stories"]["https://"] = {
        "relpath": "Half Address - Someone.epub", "title": "Half Address", "author": "Someone",
        "fandoms": ["Original"], "format": "epub", "adapter": "ffn",
    }
    library.panel.reload()

    labels = _menu_labels(library.panel, library.row("Half Address"))

    assert "Open Story Page in Bro&wser" not in labels
    assert "Copy Story &Link" not in labels


# ── What the list and the Details box show ─────────────────────────────


def test_the_list_has_four_columns(library):
    """Every column is read out on every row. Format, Library and Added
    are in the Details box."""
    headings = [library.list.GetColumn(index).GetText() for index in range(library.list.GetColumnCount())]
    assert headings == ["Title", "Author", "Fandom", "Story updated"]


def test_details_hold_the_word_count_and_what_left_the_columns(library):
    library.entry("Bravo")["word_count"] = 36000
    library.entry("Bravo")["added_at"] = "2026-07-01T00:00:00Z"
    library.panel.reload()

    details = library.panel._details_text(library.row("Bravo")).splitlines()

    assert "Words: 36,000" in details
    assert "Format: epub" in details
    assert "Library: lib" in details
    assert "Added: 2026-07-01" in details


NOT_READ_YET = "Words: (not read yet; Library > Rescan Library Folders reads it from the story's file)"


@pytest.mark.parametrize("on_record", ["36,000", True, -5, 36000.0])
def test_a_word_count_that_is_not_a_number_is_not_shown(library, on_record):
    """An index written by hand, or by something else. A rescan reads the
    count from the file again."""
    library.entry("Bravo")["word_count"] = on_record
    library.panel.reload()

    details = library.panel._details_text(library.row("Bravo")).splitlines()

    assert NOT_READ_YET in details


def test_a_story_indexed_before_counts_were_kept_says_how_to_get_one(library):
    assert "word_count" not in library.entry("Bravo")

    details = library.panel._details_text(library.row("Bravo")).splitlines()

    assert NOT_READ_YET in details


def test_a_story_whose_file_gives_no_count_is_not_sent_to_rescan(library):
    """The file was read and has no Words field. Rescan was offered for
    this too, and a rescan reads the same file and finds the same."""
    library.entry("Bravo")["word_count"] = None
    library.panel.reload()

    details = library.panel._details_text(library.row("Bravo")).splitlines()

    assert "Words: (the story's file does not say)" in details


def test_the_details_box_is_tall_enough_for_ten_lines_of_text(library):
    """It showed seven and a half of eleven lines. Ten lines of text is
    all of a story's but the last three, when its title and fandom each
    fit on one line: the date it was updated, which the list's last
    column shows as well, the path and the address. A longer title or
    fandom runs on to a second line of the box and pushes the rest down
    by one."""
    from ficary.library.browser import DETAILS_LINES, DETAILS_LINES_SHOWN

    lines = library.panel._details_text(library.row("Bravo")).splitlines()
    box = library.panel.details_ctrl

    assert len(lines) == DETAILS_LINES
    assert [line.split(":")[0] for line in lines[DETAILS_LINES_SHOWN:]] == ["Story updated", "File", "Source"]
    assert box.GetMinSize().height >= DETAILS_LINES_SHOWN * box.GetCharHeight()


def test_the_details_box_is_tall_enough_for_its_frame_as_well_as_its_lines(library):
    """Ten times the height of a line was made the height of the whole
    box. Its frame and inner margin come out of that, so Windows cut the
    tenth line through. wx says what they take for a box one line tall."""
    from ficary.library.browser import DETAILS_LINES_SHOWN

    box = library.panel.details_ctrl
    line_height = box.GetCharHeight()
    frame_takes = box.GetSizeFromTextSize(-1, line_height).height - line_height

    assert frame_takes > 0
    assert box.GetMinSize().height >= DETAILS_LINES_SHOWN * line_height + frame_takes


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Only Windows says exactly how much of a text box is inside its frame.",
)
def test_on_windows_the_tenth_details_line_is_whole_at_the_smallest_height(library):
    """Measured in the box itself: at its smallest height, the last of
    the lines it is meant to show ends inside it."""
    from ficary.library.browser import DETAILS_LINES, DETAILS_LINES_SHOWN

    box = library.panel.details_ctrl
    box.SetValue("\n".join(f"Line {number}" for number in range(1, DETAILS_LINES + 1)))
    box.SetSize(wx.Size(400, box.GetMinSize().height))
    line_height = box.GetCharHeight()
    top_of_the_last_shown = box.PositionToCoords(box.XYToPosition(0, DETAILS_LINES_SHOWN - 1)).y

    assert top_of_the_last_shown >= 0
    assert top_of_the_last_shown + line_height <= box.GetClientSize().height


def test_a_short_window_still_shows_the_details_box_under_the_list(library):
    """With larger text on a small screen the Details box had no height
    at all. A list asks for ten lines of height whatever it holds
    (wxListCtrlBase::DoGetBestClientSize, "some arbitrary height"), and
    when a window cannot give every control what it asks for, the list
    is handed its share before the box under it and nothing was left.

    The panel here is tall enough for its fixed parts, the list's
    heading and four stories, and five lines of the Details box."""
    panel = library.panel
    story_list = panel.list_ctrl
    box = panel.details_ctrl
    row_height = story_list.GetItemRect(0).height
    line_height = box.GetCharHeight()
    # Everything in the panel that is as tall as it is whatever the
    # window's height: the search row, the line under the list, the
    # button row. The labels over the Summary and Details boxes are in
    # the part that stretches, so the panel is a little shorter than all
    # that adds up to.
    fixed_parts = sum(
        part.CalcMin().height
        for part in panel.GetSizer().GetChildren()
        if part.GetProportion() == 0
    )

    panel.SetSize(wx.Size(900, fixed_parts + 5 * row_height + 5 * line_height + 8))
    panel.Layout()

    assert box.GetSize().height >= 3 * line_height
    assert story_list.GetSize().height >= 4 * row_height


# ── The chapter count, and a story saved while an update runs ─────────


@pytest.mark.parametrize("on_record, shown", [
    (12, "Chapters: 12"),
    (1200, "Chapters: 1,200"),
    (None, "Chapters: (unknown)"),
    (True, "Chapters: (unknown)"),
    (-1, "Chapters: (unknown)"),
    ("12", "Chapters: (unknown)"),
])
def test_the_details_say_how_many_chapters_the_file_holds(library, on_record, shown):
    """Matt asked (2026-12-04) whether the list has a story's file data right once an update has added chapters; it showed the words and the date, and nowhere the chapters."""
    library.entry("Bravo")["chapter_count"] = on_record
    library.panel.reload()

    details = library.panel._details_text(library.row("Bravo")).splitlines()

    assert details[details.index("Words: (not read yet; Library > Rescan Library Folders reads it from the story's file)") + 1] == shown


def sort_newest_updated_first(panel):
    choices = [panel.sort_ctrl.GetString(index) for index in range(panel.sort_ctrl.GetCount())]
    panel.sort_ctrl.SetSelection(choices.index("Story updated (newest first)"))
    panel._on_sort_choice(None)


def titles_listed(library):
    return [library.list.GetItemText(index) for index in range(library.list.GetItemCount())]


def test_a_story_saved_during_an_update_shows_its_new_data_where_it_is(library, monkeypatch):
    """Sorted by date, the story would jump to the top, the list would be built again, and the screen reader would read out the row under the cursor once for every story the update saved. While the update runs, the list keeps its order; the story's row and the boxes under the list show what is new."""
    for day, title in enumerate(_TITLES, start=1):
        library.entry(title)["story_updated"] = f"2026-11-0{day}"
    library.panel.reload()
    sort_newest_updated_first(library.panel)
    assert titles_listed(library) == ["Echo", "Delta", "Charlie", "Bravo", "Alpha"]
    library.put_cursor_on("Alpha")
    rebuilt = []
    rebuild = library.panel._rebuild_list
    monkeypatch.setattr(library.panel, "_rebuild_list", lambda visible: (rebuilt.append(True), rebuild(visible)))

    library.entry("Alpha")["story_updated"] = "2026-12-04"
    library.entry("Alpha")["chapter_count"] = 31
    library.panel.reload(keep_order=True)

    assert titles_listed(library) == ["Echo", "Delta", "Charlie", "Bravo", "Alpha"]
    assert rebuilt == []
    assert library.list.GetItemText(4, 3) == "2026-12-04"
    assert library.cursor_is_on() == "Alpha"
    details = library.panel.details_ctrl.GetValue().splitlines()
    assert "Chapters: 31" in details
    assert "Story updated: 2026-12-04" in details


def test_once_the_update_ends_the_list_is_sorted_again_and_the_cursor_goes_with_its_story(library):
    for day, title in enumerate(_TITLES, start=1):
        library.entry(title)["story_updated"] = f"2026-11-0{day}"
    library.panel.reload()
    sort_newest_updated_first(library.panel)
    library.put_cursor_on("Charlie")
    library.entry("Alpha")["story_updated"] = "2026-12-04"
    library.panel.reload(keep_order=True)

    library.panel.reload()

    assert titles_listed(library) == ["Alpha", "Echo", "Delta", "Charlie", "Bravo"]
    assert library.cursor_is_on() == "Charlie"


def test_a_story_new_to_the_list_goes_after_the_rest_until_the_update_ends(library):
    """A download finishing beside the update; its own refresh sorts the list, and one that coalesces with the update's has it sorted."""
    library.put_cursor_on("Charlie")
    library.index._library(library.main_root)["stories"]["https://www.fanfiction.net/s/99/"] = {
        "relpath": "Aardvark - Someone.epub", "title": "Aardvark", "author": "Someone",
        "fandoms": ["Original"], "format": "epub", "adapter": "ffn",
    }

    library.panel.reload(keep_order=True)

    assert titles_listed(library) == ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Aardvark"]
    assert library.cursor_is_on() == "Charlie"


# ── The Summary box and Alt+Enter ──────────────────────────────────────


TWO_PARAGRAPHS = "Bravo has a secret.\n\nNobody asks what it is."


def files_read_from(library, paths) -> list[str]:
    """The names of the files of this library among ``paths``. The windows of earlier tests are only destroyed once the program is idle, and their timers can read their own stories' files while a test here waits."""
    return [path.name for path in paths if path.parent == library.main_root]


def run_event_loop_until(done, seconds: float = 5.0) -> None:
    """Run an event loop until ``done()`` or for ``seconds``, so timers go off and calls handed to the main thread are made. On Windows a plain yield does neither while no event loop is running (tests/test_tabs.py's run_event_loop)."""
    import time

    loop = wx.GUIEventLoop()
    running = wx.EventLoopActivator(loop)
    try:
        ends = time.monotonic() + seconds
        while time.monotonic() < ends and not done():
            while loop.Pending() and time.monotonic() < ends:
                loop.Dispatch()
            loop.ProcessIdle()
            wx.GetApp().ProcessPendingEvents()
            time.sleep(0.02)
    finally:
        del running


def wait_for_the_summary_box(library, *, not_showing: str, seconds: float = 5.0) -> str:
    """Let the delayed read and its thread run until the box shows something else."""
    run_event_loop_until(lambda: library.panel.summary_ctrl.GetValue() != not_showing, seconds)
    return library.panel.summary_ctrl.GetValue()


def test_the_summary_box_shows_the_summary_of_the_story_under_the_cursor(library):
    from ficary.library.browser import NO_SUMMARY

    library.entry("Bravo")["summary"] = TWO_PARAGRAPHS
    library.entry("Charlie")["summary"] = ""
    library.panel.reload()

    library.put_cursor_on("Bravo")
    assert library.panel.summary_ctrl.GetValue() == TWO_PARAGRAPHS
    library.put_cursor_on("Charlie")
    assert library.panel.summary_ctrl.GetValue() == NO_SUMMARY


def test_the_summary_box_is_cleared_when_no_story_is_listed(library):
    library.entry("Bravo")["summary"] = TWO_PARAGRAPHS
    library.panel.reload()
    library.put_cursor_on("Bravo")

    library.panel.search_ctrl.SetValue("nothing is called this")
    library.panel.flush_pending_filter()

    assert library.panel.summary_ctrl.GetValue() == ""
    assert library.panel.details_ctrl.GetValue() == "No stories match the search."


def test_a_story_indexed_before_summaries_were_kept_has_its_file_read(library, monkeypatch):
    """No rescan needed: the file is read once the cursor rests on the story, on a thread of its own."""
    from ficary.library.browser import READING_SUMMARY

    read = []

    def extract_summary(path):
        read.append(path)
        return "Read from the file." if path.name.startswith("Delta") else None

    monkeypatch.setattr("ficary.updater.extract_summary", extract_summary)
    assert "summary" not in library.entry("Delta")

    library.put_cursor_on("Delta")

    assert library.panel.summary_ctrl.GetValue() == READING_SUMMARY
    assert wait_for_the_summary_box(library, not_showing=READING_SUMMARY) == "Read from the file."
    assert files_read_from(library, read) == ["Delta - Someone.epub"]


def test_arrowing_past_stories_reads_only_the_one_the_cursor_rests_on(library, monkeypatch):
    from ficary.library.browser import READING_SUMMARY

    read = []
    monkeypatch.setattr("ficary.updater.extract_summary", lambda path: read.append(path) or "A summary.")

    for title in ("Alpha", "Bravo", "Charlie", "Delta"):
        library.put_cursor_on(title)

    assert wait_for_the_summary_box(library, not_showing=READING_SUMMARY) == "A summary."
    assert files_read_from(library, read) == ["Delta - Someone.epub"]


def test_a_summary_read_once_is_not_read_again(library, monkeypatch):
    from ficary.library.browser import READING_SUMMARY

    monkeypatch.setattr("ficary.updater.extract_summary", lambda path: "Read once.")
    library.put_cursor_on("Delta")
    wait_for_the_summary_box(library, not_showing=READING_SUMMARY)
    library.put_cursor_on("Echo")
    read_again = []
    monkeypatch.setattr("ficary.updater.extract_summary", lambda path: read_again.append(path) or "Read twice.")

    library.put_cursor_on("Delta")

    assert library.panel.summary_ctrl.GetValue() == "Read once."
    assert files_read_from(library, read_again) == []


def test_a_summary_that_arrives_after_the_cursor_has_moved_on_is_kept_not_shown(library, monkeypatch):
    library.entry("Echo")["summary"] = "Echo's own."
    library.panel.reload()
    library.put_cursor_on("Echo")
    delta = library.panel._story_key(library.row("Delta"))

    library.panel._summary_read(delta, "Delta's, late.", True)

    assert library.panel.summary_ctrl.GetValue() == "Echo's own."
    read_again = []
    monkeypatch.setattr("ficary.updater.extract_summary", lambda path: read_again.append(path) or "Read twice.")
    library.put_cursor_on("Delta")
    assert library.panel.summary_ctrl.GetValue() == "Delta's, late."
    assert files_read_from(library, read_again) == []


def test_a_file_that_is_not_there_says_so_and_is_tried_again_next_time(library, monkeypatch):
    from ficary.library.browser import NO_FILE_FOR_SUMMARY, READING_SUMMARY

    (library.main_root / "Delta - Someone.epub").unlink()
    library.put_cursor_on("Delta")
    assert wait_for_the_summary_box(library, not_showing=READING_SUMMARY) == NO_FILE_FOR_SUMMARY
    library.put_cursor_on("Echo")
    (library.main_root / "Delta - Someone.epub").write_text("back again", encoding="utf-8")
    monkeypatch.setattr("ficary.updater.extract_summary", lambda path: "Found it.")

    library.put_cursor_on("Delta")

    assert wait_for_the_summary_box(library, not_showing=NO_FILE_FOR_SUMMARY) == "Found it."


def test_a_refresh_leaves_a_failed_reads_words_in_the_box_while_it_reads_again(library, monkeypatch):
    """Each story an update saves refreshes the list. The box went back to "Reading" and then to the same words each time, two changes a refresh, and each moves a screen reader's place in the box."""
    from ficary import updater
    from ficary.library.browser import NO_FILE_FOR_SUMMARY, READING_SUMMARY

    (library.main_root / "Delta - Someone.epub").unlink()
    library.put_cursor_on("Delta")
    assert wait_for_the_summary_box(library, not_showing=READING_SUMMARY) == NO_FILE_FOR_SUMMARY
    read = []
    reading = updater.extract_summary

    def counted(path):
        read.append(path)
        return reading(path)

    monkeypatch.setattr(updater, "extract_summary", counted)
    shown = []
    library.panel.summary_ctrl.Bind(wx.EVT_TEXT, lambda event: shown.append(event.GetString()))

    library.panel.reload(keep_order=True)
    run_event_loop_until(lambda: False, 1.0)

    assert files_read_from(library, read) == ["Delta - Someone.epub"], "read again"
    assert shown == []
    assert library.panel.summary_ctrl.GetValue() == NO_FILE_FOR_SUMMARY


def test_alt_enter_says_the_summary_and_opens_nothing(library):
    library.entry("Bravo")["summary"] = TWO_PARAGRAPHS
    library.panel.reload()
    library.put_cursor_on("Bravo")

    left_to_the_list = library.press_key(wx.WXK_RETURN, alt=True)

    assert not left_to_the_list
    assert library.replied == [TWO_PARAGRAPHS]
    assert library.opened_in_reader == []
    assert library.spoken == []


def test_alt_enter_on_the_number_pad_says_it_too(library):
    library.entry("Bravo")["summary"] = TWO_PARAGRAPHS
    library.panel.reload()
    library.put_cursor_on("Bravo")

    library.press_key(wx.WXK_NUMPAD_ENTER, alt=True)

    assert library.replied == [TWO_PARAGRAPHS]


def test_alt_enter_says_a_story_has_no_summary_rather_than_nothing(library):
    from ficary.library.browser import NO_SUMMARY

    library.entry("Charlie")["summary"] = ""
    library.panel.reload()
    library.put_cursor_on("Charlie")

    library.press_key(wx.WXK_RETURN, alt=True)

    assert library.replied == [NO_SUMMARY]


def test_alt_enter_reads_the_file_at_once_when_the_summary_is_not_on_record(library, monkeypatch):
    """Asked for, so not put off: said straight away, and shown in the box too."""
    monkeypatch.setattr("ficary.updater.extract_summary", lambda path: f"From {path.name}.")
    library.put_cursor_on("Delta")

    library.press_key(wx.WXK_RETURN, alt=True)

    assert library.replied == ["From Delta - Someone.epub."]
    assert library.panel.summary_ctrl.GetValue() == "From Delta - Someone.epub."


@pytest.mark.parametrize("held", [
    {},
    {"control": True, "alt": True},
    {"shift": True, "alt": True},
])
def test_enter_without_alt_alone_is_left_to_the_list(library, held):
    library.entry("Bravo")["summary"] = TWO_PARAGRAPHS
    library.panel.reload()
    library.put_cursor_on("Bravo")

    assert library.press_key(wx.WXK_RETURN, **held)
    assert library.replied == []


def test_the_storys_menu_says_its_summary(library):
    library.entry("Charlie")["summary"] = "Charlie's summary."
    library.panel.reload()
    library.put_cursor_on("Charlie")
    library.choose = "Speak &Summary\tAlt+Enter"

    library.press_story_actions()

    assert library.replied == ["Charlie's summary."]



# ── Shift+Enter ────────────────────────────────────────────────────────


def test_shift_enter_opens_the_story_in_the_default_program_and_not_the_reader(library, monkeypatch):
    """Matt, 2026-12-04: "should we have shift+enter or something like that as a hotkey to open books in the default program? It could be linked to the context menu item." """
    from ficary.library import browser

    handed_over = []
    monkeypatch.setattr(browser, "open_in_default_program", handed_over.append)
    library.put_cursor_on("Charlie")

    left_to_the_list = library.press_key(wx.WXK_RETURN, shift=True)

    assert not left_to_the_list
    assert handed_over == [library.main_root / "Charlie - Someone.epub"]
    assert library.opened_in_reader == []


def test_shift_enter_on_the_number_pad_opens_it_too(library, monkeypatch):
    from ficary.library import browser

    handed_over = []
    monkeypatch.setattr(browser, "open_in_default_program", handed_over.append)
    library.put_cursor_on("Charlie")

    library.press_key(wx.WXK_NUMPAD_ENTER, shift=True)

    assert handed_over == [library.main_root / "Charlie - Someone.epub"]


@pytest.mark.parametrize("held", [
    {"control": True, "shift": True},
    {"shift": True, "alt": True},
])
def test_shift_enter_with_more_held_is_left_to_the_list(library, monkeypatch, held):
    from ficary.library import browser

    handed_over = []
    monkeypatch.setattr(browser, "open_in_default_program", handed_over.append)
    library.put_cursor_on("Charlie")

    assert library.press_key(wx.WXK_RETURN, **held)
    assert handed_over == []
    assert library.replied == []


@pytest.mark.parametrize("held", [wx.MOD_SHIFT, wx.MOD_ALT])
def test_a_held_shift_or_alt_enter_acts_once_where_wx_marks_a_held_key(library, monkeypatch, held):
    """On Windows, the one place wx says truly whether a press is a held key saying itself again, the repeats do nothing: otherwise a held Shift+Enter opens the story again and again, and a held Alt+Enter queues the summary behind itself."""
    from ficary.library import browser

    monkeypatch.setattr(browser, "KEY_REPEATS_ARE_MARKED", True)
    handed_over = []
    monkeypatch.setattr(browser, "open_in_default_program", handed_over.append)
    library.entry("Charlie")["summary"] = "Charlie's summary."
    library.panel.reload()
    library.put_cursor_on("Charlie")

    for still_held in (False, True, True):
        press = _KeyPressed(wx.WXK_RETURN, held=held, still_held=still_held)
        library.panel._on_list_key_hook(press)
        assert not press.left_to_the_list

    assert len(handed_over) + len(library.replied) == 1


def test_where_wx_does_not_mark_a_held_key_every_shift_enter_is_a_press(library, monkeypatch):
    """Elsewhere the mark is not to be trusted (on a Mac it is whatever was in memory), so a press it calls a repeat still opens the story."""
    from ficary.library import browser

    monkeypatch.setattr(browser, "KEY_REPEATS_ARE_MARKED", False)
    handed_over = []
    monkeypatch.setattr(browser, "open_in_default_program", handed_over.append)
    library.put_cursor_on("Charlie")

    library.panel._on_list_key_hook(_KeyPressed(wx.WXK_RETURN, held=wx.MOD_SHIFT, still_held=True))

    assert handed_over == [library.main_root / "Charlie - Someone.epub"]


def test_wx_is_trusted_to_mark_a_held_key_on_windows_alone():
    """Every other test sets this for itself. Where it is wrongly on, the mark on a key event is whatever was in memory, and real presses are thrown away on the strength of it."""
    from ficary.library import browser

    assert browser.KEY_REPEATS_ARE_MARKED is (sys.platform == "win32")


def test_shift_enter_with_no_story_selected_opens_the_focused_one_and_selects_it(library, monkeypatch):
    """A click on blank space takes the selection off every story and leaves the focus on one. Shift+Enter opens that one, and the highlight goes back on it, so coming back from the other program the list shows which story was opened."""
    from ficary.library import browser

    handed_over = []
    monkeypatch.setattr(browser, "open_in_default_program", handed_over.append)
    index = library.index_of("Charlie")
    library.put_cursor_on("Charlie")
    library.list.Select(index, 0)
    assert library.list.GetFirstSelected() == -1 and library.list.GetFocusedItem() == index

    library.press_key(wx.WXK_RETURN, shift=True)

    assert handed_over == [library.main_root / "Charlie - Someone.epub"]
    assert library.cursor_is_on() == "Charlie"


@pytest.mark.parametrize("held", [wx.MOD_SHIFT, wx.MOD_ALT])
def test_shift_or_alt_enter_with_no_story_listed_does_nothing(library, monkeypatch, held):
    from ficary.library import browser

    handed_over = []
    monkeypatch.setattr(browser, "open_in_default_program", handed_over.append)
    library.panel.search_ctrl.SetValue("no story is called this")
    library.panel._apply_filter()

    library.press_key(wx.WXK_RETURN, shift=held == wx.MOD_SHIFT, alt=held == wx.MOD_ALT)
    # And called directly, where an error would not be swallowed on its
    # way out of the list.
    library.panel._on_list_key_hook(_KeyPressed(wx.WXK_RETURN, held=held))

    assert handed_over == []
    assert library.replied == []
    assert library.opened_in_reader == []
