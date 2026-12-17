"""Headless tests for the library browser and the separate adult-root
routing on the GUI side.

Skips (like test_gui_smoke) when wxPython isn't installed or no display is
available — run under ``xvfb-run pytest`` on Linux CI.
"""

from __future__ import annotations

import os
from dataclasses import replace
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

_LIT = "https://www.literotica.com/s/spicy"
_FFN = "https://www.fanfiction.net/s/1/"
_AO3 = "https://archiveofourown.org/works/2"


class _StubPrefs:
    """Minimal prefs stand-in: only the adult-path key matters to the
    browser's row loading and filtering."""

    def __init__(self, adult_root: str = ""):
        self._adult = adult_root

    def get(self, key, default=None):
        if key == _p.KEY_LIBRARY_ADULT_PATH:
            return self._adult
        return "" if default is None else default

    def get_bool(self, key, default=False):
        return default

    def set(self, *args):
        pass


def _install_index(monkeypatch, main_root: Path, adult_root: Path) -> None:
    """Point LibraryIndex.load at a hand-built two-root index."""
    data = {
        "version": SCHEMA_VERSION,
        "libraries": {
            str(main_root): {
                "stories": {
                    _FFN: {
                        "relpath": "HP/One - A.epub", "title": "One",
                        "author": "A", "fandoms": ["Harry Potter"],
                        "format": "epub", "adapter": "ffn",
                        "added_at": "2026-07-01T00:00:00Z",
                        "story_updated": "2026-06-01",
                    },
                    _AO3: {
                        "relpath": "Naruto/Two - B.epub", "title": "Two",
                        "author": "B", "fandoms": ["Naruto"],
                        "format": "epub", "adapter": "ao3",
                        "added_at": "2026-07-05T00:00:00Z",
                        "story_updated": "2026-07-10",
                    },
                },
                "untrackable": [],
            },
            str(adult_root): {
                "stories": {
                    _LIT: {
                        "relpath": "Spicy - C.epub", "title": "Spicy",
                        "author": "C", "fandoms": ["Adult"],
                        "format": "epub", "adapter": "literotica",
                        "added_at": "2026-07-09T00:00:00Z",
                    },
                },
                "untrackable": [],
            },
        },
    }
    fake = LibraryIndex(main_root / "idx.json", data)
    monkeypatch.setattr(
        LibraryIndex, "load", classmethod(lambda cls, path=None: fake),
    )


def test_browser_hides_adult_until_toggled(wx_app, monkeypatch, tmp_path):
    from ficary.library.browser import LibraryBrowserFrame

    main_root = tmp_path / "lib"
    adult_root = tmp_path / "adult"
    main_root.mkdir()
    adult_root.mkdir()
    _install_index(monkeypatch, main_root, adult_root)

    parent = wx.Frame(None)
    frame = LibraryBrowserFrame(parent, _StubPrefs(str(adult_root)))
    try:
        assert len(frame._rows) == 3
        # Adult hidden by default: the Literotica story is out.
        visible = {r.title for r in frame._visible}
        assert visible == {"One", "Two"}
        assert frame._adult_hidden == 1

        # Toggle reveals it.
        frame.adult_chk.SetValue(True)
        frame._apply_filter()
        assert {r.title for r in frame._visible} == {"One", "Two", "Spicy"}

        # Search filters (case-insensitive, across title/author/fandom).
        frame.search_ctrl.SetValue("naruto")
        frame._apply_filter()
        assert [r.title for r in frame._visible] == ["Two"]

        # The adult row is flagged and labelled from the separate root.
        frame.search_ctrl.SetValue("")
        frame._apply_filter()
        spicy = next(r for r in frame._rows if r.title == "Spicy")
        assert spicy.is_adult is True
        assert spicy.library_label == "Adult"
    finally:
        frame.Destroy()
        parent.Destroy()


def _select_by_title(frame, title):
    """Select the visible row with ``title`` and return it, so the
    per-story action handlers (which read the list selection) operate on
    a known story."""
    for i, row in enumerate(frame._visible):
        if row.title == title:
            frame.list_ctrl.Select(i)
            frame.list_ctrl.Focus(i)
            return row
    raise AssertionError(f"{title!r} not in the visible rows")


def _menu_labels(frame, row):
    """The items of ``row``'s own menu, top to bottom, without the
    separators."""
    return [action.label for action in frame._story_actions(row) if action is not None]


def _entry(root, url):
    """Fetch an index entry the way the browser reads it — by exact
    stored key from ``stories_in`` — rather than ``lookup_by_url``, which
    canonicalises the URL and so wouldn't match the raw keys this test's
    hand-built fixture uses."""
    for stored_url, entry in LibraryIndex.load().stories_in(root):
        if stored_url == url:
            return entry
    return None


def test_browser_adult_override_toggles(wx_app, monkeypatch, tmp_path):
    """Mark Adult / Mark Not Adult writes an explicit override onto the
    index entry that wins over the site/folder-derived guess, both ways."""
    from ficary.library.browser import LibraryBrowserFrame

    main_root = tmp_path / "lib"
    adult_root = tmp_path / "adult"
    main_root.mkdir()
    adult_root.mkdir()
    _install_index(monkeypatch, main_root, adult_root)
    monkeypatch.setattr(LibraryIndex, "save", lambda self: None)

    parent = wx.Frame(None)
    frame = LibraryBrowserFrame(parent, _StubPrefs(str(adult_root)))
    try:
        # "One" is a plain FFN story — derived non-adult.
        one = _select_by_title(frame, "One")
        assert one.is_adult is False and one.adult_overridden is False

        frame._toggle_story_adult(one)  # mark adult
        entry = _entry(main_root, _FFN)
        assert entry["adult"] is True
        # With Show adult off, it drops out of the view.
        assert "One" not in {r.title for r in frame._visible}

        # Reveal it, confirm the override is reflected, then clear it.
        frame.adult_chk.SetValue(True)
        frame._apply_filter()
        one = _select_by_title(frame, "One")
        assert one.is_adult is True and one.adult_overridden is True

        frame._toggle_story_adult(one)  # mark not adult
        entry = _entry(main_root, _FFN)
        assert entry["adult"] is False
        one = _select_by_title(frame, "One")
        assert one.is_adult is False and one.adult_overridden is True
    finally:
        frame.Destroy()
        parent.Destroy()


def test_browser_adult_override_beats_adult_site(wx_app, monkeypatch, tmp_path):
    """A false positive can be corrected: an override of False hides the
    [adult] flag even on a story the site-based rule would call adult."""
    from ficary.library.browser import LibraryBrowserFrame

    main_root = tmp_path / "lib"
    adult_root = tmp_path / "adult"
    main_root.mkdir()
    adult_root.mkdir()
    _install_index(monkeypatch, main_root, adult_root)
    monkeypatch.setattr(LibraryIndex, "save", lambda self: None)

    parent = wx.Frame(None)
    frame = LibraryBrowserFrame(parent, _StubPrefs(str(adult_root)))
    try:
        frame.adult_chk.SetValue(True)
        frame._apply_filter()
        spicy = _select_by_title(frame, "Spicy")  # Literotica → derived adult
        assert spicy.is_adult is True

        frame._toggle_story_adult(spicy)  # override to not-adult
        entry = _entry(adult_root, _LIT)
        assert entry["adult"] is False
        spicy = _select_by_title(frame, "Spicy")
        assert spicy.is_adult is False and spicy.adult_overridden is True
    finally:
        frame.Destroy()
        parent.Destroy()


def test_browser_abandoned_toggle(wx_app, monkeypatch, tmp_path):
    """Mark Abandoned / Revive flips the index abandoned_at flag on the
    selected story and the row reflects it."""
    from ficary.library.browser import LibraryBrowserFrame

    main_root = tmp_path / "lib"
    adult_root = tmp_path / "adult"
    main_root.mkdir()
    adult_root.mkdir()
    _install_index(monkeypatch, main_root, adult_root)
    monkeypatch.setattr(LibraryIndex, "save", lambda self: None)

    parent = wx.Frame(None)
    frame = LibraryBrowserFrame(parent, _StubPrefs(str(adult_root)))
    try:
        two = _select_by_title(frame, "Two")
        assert two.is_abandoned is False

        frame._toggle_story_abandoned(two)  # mark abandoned
        entry = _entry(main_root, _AO3)
        assert entry.get("abandoned_at")
        two = _select_by_title(frame, "Two")
        assert two.is_abandoned is True
        # The story's menu now offers the reverse.
        assert "&Revive Story" in _menu_labels(frame, two)
        assert "Mark A&bandoned" not in _menu_labels(frame, two)

        frame._toggle_story_abandoned(two)  # revive
        entry = _entry(main_root, _AO3)
        assert "abandoned_at" not in entry
        two = _select_by_title(frame, "Two")
        assert two.is_abandoned is False
        assert "Mark A&bandoned" in _menu_labels(frame, two)
    finally:
        frame.Destroy()
        parent.Destroy()


class _PrefsShowingAbandonedAfter(_StubPrefs):
    """Prefs with "Show unfinished stories as abandoned after" set."""

    def __init__(self, adult_root: str, days: str):
        super().__init__(adult_root)
        self._days = days

    def get(self, key, default=None):
        if key == _p.KEY_LIBRARY_ABANDONED_AFTER_DAYS:
            return self._days
        return super().get(key, default)


def _status_line(frame, title):
    """The Status line of the Details box for the story called ``title``."""
    row = _select_by_title(frame, title)
    lines = [line for line in frame._details_text(row).splitlines() if line.startswith("Status:")]
    assert len(lines) == 1
    return lines[0]


def test_the_details_box_gives_every_story_a_status(wx_app, monkeypatch, tmp_path):
    """Matt (2026-12-17): "If a story is complete that should be shown.
    If it isn't complete or abandoned, then the status is in progress."
    The Details box had no status at all, only whether Ficary had marked
    the story abandoned."""
    from ficary.library.browser import LibraryBrowserFrame

    main_root = tmp_path / "lib"
    adult_root = tmp_path / "adult"
    main_root.mkdir()
    adult_root.mkdir()
    _install_index(monkeypatch, main_root, adult_root)
    monkeypatch.setattr(LibraryIndex, "save", lambda self: None)
    # One is a FanFiction.net story with no status, as every unfinished
    # one downloaded before this was; Two says it is finished.
    _entry(main_root, _AO3)["status"] = "Completed"

    parent = wx.Frame(None)
    frame = LibraryBrowserFrame(parent, _StubPrefs(str(adult_root)))
    try:
        frame.reload()
        assert _status_line(frame, "One") == "Status: In progress"
        assert _status_line(frame, "Two") == "Status: Complete"
        assert not any(line.startswith("Abandoned:") for line in frame._details_text(_select_by_title(frame, "One")).splitlines())

        frame._toggle_story_abandoned(_select_by_title(frame, "One"))
        marked_on = _entry(main_root, _FFN)["abandoned_at"][:10]
        assert _status_line(frame, "One") == f"Status: Abandoned (marked {marked_on}, so update checks skip it)"

        frame._toggle_story_abandoned(_select_by_title(frame, "One"))
        assert _status_line(frame, "One") == "Status: In progress"
    finally:
        frame.Destroy()
        parent.Destroy()


def test_a_story_quiet_past_the_setting_shows_abandoned_and_stays_unmarked(wx_app, monkeypatch, tmp_path):
    """Matt chose (2026-12-17) to have old quiet stories shown as
    abandoned but still checked for new chapters, so being quiet never
    marks the story: its menu still offers Mark Abandoned."""
    from ficary.library.browser import LibraryBrowserFrame

    main_root = tmp_path / "lib"
    adult_root = tmp_path / "adult"
    main_root.mkdir()
    adult_root.mkdir()
    _install_index(monkeypatch, main_root, adult_root)
    _entry(main_root, _FFN)["story_updated"] = "2019-06-02"

    parent = wx.Frame(None)
    frame = LibraryBrowserFrame(parent, _PrefsShowingAbandonedAfter(str(adult_root), "730"))
    try:
        frame.reload()
        assert _status_line(frame, "One") == "Status: Abandoned (no update on its site since 2019-06-02)"
        one = _select_by_title(frame, "One")
        assert one.is_abandoned is False
        assert "Mark A&bandoned" in _menu_labels(frame, one)
        assert "abandoned_at" not in _entry(main_root, _FFN)
    finally:
        frame.Destroy()
        parent.Destroy()


def test_browser_sorting(wx_app, monkeypatch, tmp_path):
    """The Sort-by dropdown and column-header clicks reorder the list;
    the Details box carries the index's added_at date."""
    from ficary.library.browser import LibraryBrowserFrame, _SORT_CHOICES

    main_root = tmp_path / "lib"
    adult_root = tmp_path / "adult"
    main_root.mkdir()
    adult_root.mkdir()
    _install_index(monkeypatch, main_root, adult_root)

    parent = wx.Frame(None)
    frame = LibraryBrowserFrame(parent, _StubPrefs(str(adult_root)))
    try:
        frame.adult_chk.SetValue(True)
        frame._apply_filter()
        # Default: title ascending.
        assert [r.title for r in frame._visible] == ["One", "Spicy", "Two"]

        # Dropdown: date added, newest first (Spicy 07-09 > Two 07-05 > One).
        newest_i = next(
            i for i, (label, _) in enumerate(_SORT_CHOICES)
            if "newest" in label.lower()
        )
        frame.sort_ctrl.SetSelection(newest_i)
        frame._on_sort_choice(None)
        assert [r.title for r in frame._visible] == ["Spicy", "Two", "One"]
        # Details show the date part of when the story was added. It
        # is no longer a column of the list.
        assert "Added: 2026-07-09" in frame._details_text(frame._visible[0])

        # Header click on Author sorts ascending by author (A, B, C).
        class _FakeColEvent:
            def __init__(self, col): self._col = col
            def GetColumn(self): return self._col
        frame._on_col_click(_FakeColEvent(1))
        assert [r.author for r in frame._visible] == ["A", "B", "C"]
        # Second click on the same column reverses it.
        frame._on_col_click(_FakeColEvent(1))
        assert [r.author for r in frame._visible] == ["C", "B", "A"]
        # The count line names the active sort.
        assert "sorted by" in frame.count_ctrl.GetLabel().lower()
    finally:
        frame.Destroy()
        parent.Destroy()


def test_browser_sort_by_story_updated(wx_app, monkeypatch, tmp_path):
    """'Story updated' sorts by the story's own last-updated date from
    the source site (story_updated in the index). Entries with no date
    (Spicy — older file, no metadata) sort last under newest-first."""
    from ficary.library.browser import LibraryBrowserFrame, _SORT_CHOICES

    main_root = tmp_path / "lib"
    adult_root = tmp_path / "adult"
    main_root.mkdir()
    adult_root.mkdir()
    _install_index(monkeypatch, main_root, adult_root)

    parent = wx.Frame(None)
    frame = LibraryBrowserFrame(parent, _StubPrefs(str(adult_root)))
    try:
        frame.adult_chk.SetValue(True)
        frame._apply_filter()
        i = next(
            i for i, (label, _) in enumerate(_SORT_CHOICES)
            if label == "Story updated (newest first)"
        )
        frame.sort_ctrl.SetSelection(i)
        frame._on_sort_choice(None)
        # Two (07-10) > One (06-01) > Spicy (no date, sorts last).
        assert [r.title for r in frame._visible] == ["Two", "One", "Spicy"]
        # The Story updated column shows the date part; blank when unknown.
        assert frame.list_ctrl.GetItemText(0, 3) == "2026-07-10"
        assert frame.list_ctrl.GetItemText(2, 3) == ""
        # Header click on Story updated defaults to newest-first too.
        class _FakeColEvent:
            def __init__(self, col): self._col = col
            def GetColumn(self): return self._col
        frame._on_col_click(_FakeColEvent(0))  # move off (title)
        frame._on_col_click(_FakeColEvent(3))  # Story updated column
        assert [r.title for r in frame._visible] == ["Two", "One", "Spicy"]
    finally:
        frame.Destroy()
        parent.Destroy()


def test_browser_rows_missing_added_at_sort_last_on_newest(wx_app, monkeypatch, tmp_path):
    """Entries indexed before added_at existed (no stamp) must not
    float to the top of "newest first" — they sort after dated rows."""
    from ficary.library.browser import LibraryBrowserFrame, _SORT_CHOICES
    from ficary.library.index import SCHEMA_VERSION, LibraryIndex

    main_root = tmp_path / "lib"
    main_root.mkdir()
    data = {
        "version": SCHEMA_VERSION,
        "libraries": {
            str(main_root): {
                "stories": {
                    "https://www.fanfiction.net/s/1/": {
                        "relpath": "a.epub", "title": "Dated", "author": "A",
                        "fandoms": [], "format": "epub", "adapter": "ffn",
                        "added_at": "2026-07-01T00:00:00Z",
                    },
                    "https://www.fanfiction.net/s/2/": {
                        "relpath": "b.epub", "title": "Undated", "author": "B",
                        "fandoms": [], "format": "epub", "adapter": "ffn",
                    },
                },
                "untrackable": [],
            },
        },
    }
    fake = LibraryIndex(main_root / "idx.json", data)
    monkeypatch.setattr(
        LibraryIndex, "load", classmethod(lambda cls, path=None: fake),
    )

    parent = wx.Frame(None)
    frame = LibraryBrowserFrame(parent, _StubPrefs())
    try:
        newest_i = next(
            i for i, (label, _) in enumerate(_SORT_CHOICES)
            if "newest" in label.lower()
        )
        frame.sort_ctrl.SetSelection(newest_i)
        frame._on_sort_choice(None)
        assert [r.title for r in frame._visible] == ["Dated", "Undated"]
        # An undated story's Details say so, with no made-up date.
        assert "Added: (unknown)" in frame._details_text(frame._visible[1])
    finally:
        frame.Destroy()
        parent.Destroy()


def test_browser_reexport_roundtrip(wx_app, tmp_path):
    from ficary.exporters import export_epub
    from ficary.library.browser import _reexport_file
    from ficary.models import Chapter, Story

    story = Story(
        id=0, title="RT", author="Auth", summary="", url="https://x/y",
        chapters=[Chapter(number=1, title="Ch1", html="<p>Hello.</p>")],
    )
    epub_path = Path(export_epub(story, str(tmp_path)))
    assert epub_path.exists()

    for fmt in ("txt", "html"):
        out = Path(_reexport_file(epub_path, fmt, str(tmp_path)))
        assert out.exists() and out.stat().st_size > 0
        assert out.suffix == f".{fmt}"


def test_main_frame_embeds_library_panel(wx_app):
    """Library-first: the list lives in the main window as
    ``library_panel``. Browse Library, which had only put the cursor back
    on the list since then, is gone from the Library menu, and Rescan
    Library Folders is there in place of the button the list had."""
    from ficary.gui import MainFrame
    from ficary.library.browser import LibraryPanel

    frame = MainFrame()
    try:
        assert isinstance(frame.library_panel, LibraryPanel)
        # Nothing opens the list as a window of its own any more, so the
        # main window keeps no track of one.
        assert not hasattr(frame, "_browser_frame")
        assert not hasattr(frame, "_notify_browser_frame_closed")
        menu_bar = frame.GetMenuBar()
        library_menu = menu_bar.GetMenu(menu_bar.FindMenu("Library"))
        labels = [item.GetItemLabelText() for item in library_menu.GetMenuItems()]
        assert "Browse Library..." not in labels
        assert "Rescan Library Folders" in labels
        assert not hasattr(frame, "_open_library_browser")
        # The refresh hook a download fires is safe to call directly.
        frame._refresh_library_panel()
    finally:
        frame.Destroy()


def test_gui_resolve_output_dir_routes_adult_to_separate_root(
    wx_app, monkeypatch, tmp_path,
):
    """The crux of the separate-adult-root feature on the GUI download
    path: an inside-library save of a Literotica story lands in the
    configured adult root, not <library>/Adult."""
    from ficary.gui import MainFrame
    from ficary.models import Story

    lib = tmp_path / "lib"
    adult = tmp_path / "adult"
    lib.mkdir()
    adult.mkdir()

    frame = MainFrame()
    try:
        real_get = frame.prefs.get

        def fake_get(key, default=None):
            if key == _p.KEY_LIBRARY_PATH:
                return str(lib)
            if key == _p.KEY_LIBRARY_ADULT_PATH:
                return str(adult)
            return real_get(key, default)

        monkeypatch.setattr(frame.prefs, "get", fake_get)

        params = replace(
            frame._snapshot_download_params(),
            raw_output_dir=str(lib),  # saving into the library root
            fmt="epub",
        )
        lit_story = Story(
            id=1, title="S", author="C", summary="", url=_LIT,
        )
        dest = frame._resolve_output_dir(lit_story, params)
        assert Path(dest).resolve() == adult.resolve()
        # (The FFN-not-hijacked case is covered without a GUI in
        # test_adult_library_root.py — exercising it here would trip the
        # first-time-fandom-folder modal, which can't be answered headless.)
    finally:
        frame.Destroy()


# ── Background refreshes must not move the user's cursor ───────────────
#
# Every reload used to rebuild the whole list and then select and focus
# row 0. With a screen reader that is a focus announcement per reload,
# and during a library update a reload arrived every time a story
# finished — the user was yanked to the top of the list mid-read.


def test_reload_keeps_the_selected_row_and_edits_cells_in_place(
    wx_app, monkeypatch, tmp_path,
):
    from ficary.library.browser import LibraryBrowserFrame

    main_root = tmp_path / "lib"
    adult_root = tmp_path / "adult"
    main_root.mkdir()
    adult_root.mkdir()
    _install_index(monkeypatch, main_root, adult_root)

    parent = wx.Frame(None)
    frame = LibraryBrowserFrame(parent, _StubPrefs(str(adult_root)))
    try:
        row = _select_by_title(frame, "Two")
        idx_two = frame._visible.index(row)
        rebuilt = []
        monkeypatch.setattr(
            frame.list_ctrl, "DeleteAllItems",
            lambda: rebuilt.append("rebuild"),
        )

        _entry(main_root, _AO3)["story_updated"] = "2026-09-16"
        frame.reload()

        assert rebuilt == [], "same rows in the same order: no rebuild"
        assert frame.list_ctrl.GetFirstSelected() == idx_two
        assert frame.list_ctrl.GetFocusedItem() == idx_two
        assert frame.list_ctrl.GetItemText(idx_two, 3) == "2026-09-16"
        assert "Story updated: 2026-09-16" in frame.details_ctrl.GetValue()
    finally:
        frame.Destroy()
        parent.Destroy()


def test_reload_that_changes_the_rows_still_keeps_the_selection(
    wx_app, monkeypatch, tmp_path,
):
    from ficary.library.browser import LibraryBrowserFrame

    main_root = tmp_path / "lib"
    adult_root = tmp_path / "adult"
    main_root.mkdir()
    adult_root.mkdir()
    _install_index(monkeypatch, main_root, adult_root)

    parent = wx.Frame(None)
    frame = LibraryBrowserFrame(parent, _StubPrefs(str(adult_root)))
    try:
        _select_by_title(frame, "Two")
        # A new story that sorts first, so "Two" moves down a row.
        LibraryIndex.load()._library(main_root)["stories"][
            "https://www.fanfiction.net/s/3/"
        ] = {
            "relpath": "HP/Alpha - D.epub", "title": "Alpha", "author": "D",
            "fandoms": ["Harry Potter"], "format": "epub", "adapter": "ffn",
        }
        frame.reload()

        assert [r.title for r in frame._visible] == ["Alpha", "One", "Two"]
        selected = frame.list_ctrl.GetFirstSelected()
        assert frame._visible[selected].title == "Two"
        assert frame.list_ctrl.GetFocusedItem() == selected
        assert "Title: Two" in frame.details_ctrl.GetValue()
    finally:
        frame.Destroy()
        parent.Destroy()


def test_refresh_soon_coalesces_a_burst_into_one_reload(
    wx_app, monkeypatch, tmp_path,
):
    from ficary.library.browser import LibraryBrowserFrame

    main_root = tmp_path / "lib"
    adult_root = tmp_path / "adult"
    main_root.mkdir()
    adult_root.mkdir()
    _install_index(monkeypatch, main_root, adult_root)

    parent = wx.Frame(None)
    frame = LibraryBrowserFrame(parent, _StubPrefs(str(adult_root)))
    try:
        reloads = []
        monkeypatch.setattr(frame.panel, "reload", lambda keep_order=False: reloads.append(keep_order))
        for _ in range(3):
            frame.refresh_soon()
        assert reloads == [], "debounced: nothing runs synchronously"
        assert frame.flush_pending_refresh() is True
        assert reloads == [False]
        assert frame.flush_pending_refresh() is False
    finally:
        frame.Destroy()
        parent.Destroy()


def test_a_refresh_keeps_the_order_only_when_every_request_asked_it_to(
    wx_app, monkeypatch, tmp_path,
):
    """A story a running update saved asks for the list's order to be kept (LibraryPanel.refresh_soon); a download finishing at the same moment asks for it sorted, and gets that."""
    from ficary.library.browser import LibraryBrowserFrame

    main_root = tmp_path / "lib"
    adult_root = tmp_path / "adult"
    main_root.mkdir()
    adult_root.mkdir()
    _install_index(monkeypatch, main_root, adult_root)

    parent = wx.Frame(None)
    frame = LibraryBrowserFrame(parent, _StubPrefs(str(adult_root)))
    try:
        reloads = []
        monkeypatch.setattr(frame.panel, "reload", lambda keep_order=False: reloads.append(keep_order))
        frame.refresh_soon(keep_order=True)
        frame.refresh_soon(keep_order=True)
        frame.flush_pending_refresh()
        for asked in (True, False, True):
            frame.refresh_soon(keep_order=asked)
        frame.flush_pending_refresh()
        frame.refresh_soon(keep_order=True)
        frame.flush_pending_refresh()
        assert reloads == [True, False, True]
        # And when the timer runs it, rather than a flush. On Windows a
        # timer goes off only while an event loop runs (tests/test_tabs.py's
        # run_event_loop).
        import time

        frame.refresh_soon(keep_order=True)
        loop = wx.GUIEventLoop()
        running = wx.EventLoopActivator(loop)
        try:
            end = time.monotonic() + 5
            while len(reloads) < 4 and time.monotonic() < end:
                while loop.Pending() and time.monotonic() < end:
                    loop.Dispatch()
                loop.ProcessIdle()
                time.sleep(0.02)
        finally:
            del running
        assert reloads == [True, False, True, True]
    finally:
        frame.Destroy()
        parent.Destroy()


def test_search_typing_is_debounced(wx_app, monkeypatch, tmp_path):
    from ficary.library.browser import LibraryBrowserFrame

    main_root = tmp_path / "lib"
    adult_root = tmp_path / "adult"
    main_root.mkdir()
    adult_root.mkdir()
    _install_index(monkeypatch, main_root, adult_root)

    parent = wx.Frame(None)
    frame = LibraryBrowserFrame(parent, _StubPrefs(str(adult_root)))
    try:
        frame.search_ctrl.SetValue("naruto")
        frame._on_search(None)
        # The keystroke schedules the filter; it has not run yet.
        assert [r.title for r in frame._visible] == ["One", "Two"]
        assert frame.flush_pending_filter() is True
        assert [r.title for r in frame._visible] == ["Two"]
        assert frame.flush_pending_filter() is False
    finally:
        frame.Destroy()
        parent.Destroy()


def test_details_are_only_rewritten_when_they_change(
    wx_app, monkeypatch, tmp_path,
):
    """Arrowing raises the focused and the selected event for the same
    row; each used to rewrite the details pane, and every rewrite is an
    event the screen reader has to process. The second pass over an
    unchanged row must be a no-op."""
    from ficary.library.browser import LibraryBrowserFrame

    main_root = tmp_path / "lib"
    adult_root = tmp_path / "adult"
    main_root.mkdir()
    adult_root.mkdir()
    _install_index(monkeypatch, main_root, adult_root)

    parent = wx.Frame(None)
    frame = LibraryBrowserFrame(parent, _StubPrefs(str(adult_root)))
    try:
        row = _select_by_title(frame, "Two")
        frame._update_details(row)
        writes = []
        monkeypatch.setattr(
            frame.details_ctrl, "SetValue", lambda text: writes.append(text),
        )
        frame._update_details(row)
        assert writes == []
    finally:
        frame.Destroy()
        parent.Destroy()
