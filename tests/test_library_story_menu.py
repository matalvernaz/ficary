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

    ``plain_text`` names a story whose file is a ``.txt``. ``twin`` puts a
    second copy of Charlie, by another author, in the adult folder under
    the same address as the first.
    """

    def __init__(self, monkeypatch, tmp_path, *, plain_text: str = "", twin: bool = False):
        from ficary.library.browser import LibraryBrowserFrame

        self.main_root = tmp_path / "lib"
        self.adult_root = tmp_path / "adult"
        self.main_root.mkdir()
        self.adult_root.mkdir()
        stories = {}
        for title in _TITLES:
            extension = "txt" if title == plain_text else "epub"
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
        self.opened_in_reader: list[str] = []
        self.updates_asked_for: list[str] = []
        self.update_problem: str | None = None
        self.main = wx.Frame(None)
        self.main._log = self.logged.append
        self.main._announce = self.spoken.append
        self.main._open_reader_for_file = (
            lambda path, **details: self.opened_in_reader.append(path)
        )

        def begin_update(path, **options):
            self.updates_asked_for.append(path)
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

    def add_story_that_sorts_first(self) -> None:
        """A download finishing in the background: a new story at the top
        of the list, so every other story moves down a row."""
        (self.main_root / "Aardvark - Someone.epub").write_text("a story", encoding="utf-8")
        self.index._library(self.main_root)["stories"]["https://www.fanfiction.net/s/99/"] = {
            "relpath": "Aardvark - Someone.epub", "title": "Aardvark", "author": "Someone",
            "fandoms": ["Original"], "format": "epub", "adapter": "ffn",
        }
        self.panel.reload()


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
        "Check for &Updates",
        "Re-&export...",
        None,
        "Copy &Path",
        None,
        "Mark &Adult",
        "Mark A&bandoned",
        None,
        "&Delete...",
    ]


def test_a_plain_text_story_is_offered_neither_the_reader_nor_re_export(
    wx_app, monkeypatch, tmp_path,
):
    """The reader and Re-export both need chapters, which a .txt has not
    got. Its menu leaves them out instead of offering what cannot work."""
    library = _Library(monkeypatch, tmp_path, plain_text="Bravo")
    try:
        assert _menu_labels(library.panel, library.row("Bravo")) == [
            "Check for &Updates",
            None,
            "Copy &Path",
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

    assert [text for text, _ in library.boxes] == [
        "That story is no longer in the library, so nothing was done.",
    ]
    for title in _TITLES:
        assert (library.main_root / f"{title} - Someone.epub").exists(), title


def test_an_action_that_stopped_applying_while_the_menu_was_open_is_not_run(library):
    """Re-export was offered, and another re-export started before it was
    chosen. The choice is refused with the reason, not started alongside."""
    library.put_cursor_on("Charlie")
    library.choose = "Re-&export..."
    library.while_menu_is_open = lambda: setattr(library.panel, "_reexport_running", True)

    library.context_menu_request()

    assert [text for text, _ in library.boxes] == [
        "Another story is still being re-exported. Try again when it has finished.",
    ]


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

    copied = wx.TextDataObject()
    assert wx.TheClipboard.Open()
    try:
        assert wx.TheClipboard.GetData(copied)
    finally:
        wx.TheClipboard.Close()
    assert copied.GetText() == row.abs_path
    assert library.logged == [f"Copied path: {row.abs_path}"]
    assert library.spoken == ["Path copied."], "a path is too long to have read out"


def test_a_clipboard_in_use_is_said_and_nothing_is_claimed(library, monkeypatch):
    """It used to do nothing and say nothing."""
    monkeypatch.setattr(wx.TheClipboard, "Open", lambda: False)

    library.panel._copy_story_path(library.put_cursor_on("Bravo"))

    assert len(library.boxes) == 1
    assert "the path was not copied" in library.boxes[0][0]
    assert library.spoken == [] and library.logged == []


def test_an_update_that_was_queued_is_said_and_needs_no_box_dismissed(library):
    row = library.put_cursor_on("Bravo")

    library.panel._update_story(row)

    assert library.updates_asked_for == [row.abs_path]
    assert library.boxes == []
    assert library.spoken == ["Update check queued for Bravo."]
    assert library.logged == [], "the update writes its own lines in the log"


def test_an_update_that_could_not_start_says_why_and_claims_nothing(library):
    """It used to say "Update started" whether or not one had."""
    library.update_problem = "No source address is recorded in this file."

    library.panel._update_story(library.put_cursor_on("Bravo"))

    assert library.boxes == [
        ("Could not start the update:\n\nNo source address is recorded in this file.", "Library Browser"),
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
    assert "nothing was deleted" in library.boxes[-1][0]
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
    library.panel._on_rescan(None)
    assert workers.asked_for == 1

    monkeypatch.setattr(library.panel, "reload", lambda: None)
    library.panel._rescan_done(None)
    library.panel._on_rescan(None)
    assert workers.asked_for == 2


# ── Enter ──────────────────────────────────────────────────────────────


def test_enter_opens_the_story_it_was_pressed_on(library):
    library.put_cursor_on("Alpha")

    library.press_enter_on(library.index_of("Delta"))

    assert library.opened_in_reader == [library.row("Delta").abs_path]


def test_enter_on_a_plain_text_story_explains_and_does_nothing_else(
    wx_app, monkeypatch, tmp_path,
):
    """Leaving Open in Reader out of a .txt story's menu must not make
    Enter do the next thing in the menu instead."""
    library = _Library(monkeypatch, tmp_path, plain_text="Bravo")
    try:
        library.press_enter_on(library.index_of("Bravo"))

        assert library.opened_in_reader == []
        assert library.updates_asked_for == []
        assert library.boxes == [
            ("The reader opens EPUB and HTML stories; this is a .txt.", "Library Browser"),
        ]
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
