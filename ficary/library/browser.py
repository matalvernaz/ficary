"""Library browser — a screen-reader-navigable list of every story in the
indexed library, with actions to read, update, re-export, remove, or locate
one.

Reads the JSON :class:`~ficary.library.index.LibraryIndex` (populated by Scan
Library), so the list reflects the last scan; a Rescan button refreshes it.
Adult rows — a story in the separate adult-library root, or from an adult-site
adapter — are hidden until the user ticks "Show adult", keeping that content
off-screen by default. A per-story Mark Adult / Mark Not Adult button writes an
explicit ``adult`` override onto the index entry that wins over the derived
guess, so a mis-classified story (a false positive, or an explicit work the
site-based rule missed) can be corrected. A Mark Abandoned / Revive button
does the same for the abandoned-WIP flag, so a dead work-in-progress can be
retired from update checks right from the browser.

Accessibility: the story list is a ``wx.ListCtrl`` in report mode with column
headers, and a read-only Summary pane below it updates on every arrow-key
focus change so a keyboard-only user hears the full details (path, URL,
library) without leaving the list. Enter (or double-click) opens the selected
story in the reader.

Each story has its own menu of what can be done to it: a right click on the
story, or Shift+F10 or the Applications key with the story focused. The list
itself stays a list. The menu is built from :meth:`LibraryPanel._story_actions`
for the story it was opened on, and holds only what applies to that story.

Structure: all of the above lives in :class:`LibraryPanel`, a plain
``wx.Panel`` so it can be hosted standalone (:class:`LibraryBrowserFrame`,
the Library window) *or* embedded directly in the main window as the
library-first central view. Cross-window actions (open in the reader, start
an update) are delegated to a ``main_frame`` handle rather than done here.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import wx
from ..gui_layout import fit_to_contents

from .. import prefs as _prefs
from ..gui_help import is_own_destroy, set_help
from .scanner import IMPORT_EXISTING_FOLDER

logger = logging.getLogger(__name__)

# (heading, initial width). Title gets the lion's share; Library is the
# short root label / "Adult" bucket marker.
_COLUMNS: tuple[tuple[str, int], ...] = (
    ("Title", 300),
    ("Author", 150),
    ("Fandom", 140),
    ("Format", 70),
    ("Library", 90),
    ("Added", 100),
    ("Updated", 100),
)

# Sort-by dropdown options: label → (row attribute, descending). Kept as
# an explicit control rather than column-header clicks alone because
# header clicks are mouse-only — invisible to a keyboard/screen-reader
# user. Header clicks still work and drive the same state.
_SORT_CHOICES: tuple[tuple[str, tuple[str, bool]], ...] = (
    ("Title", ("title", False)),
    ("Author", ("author", False)),
    ("Fandom", ("fandom", False)),
    ("Format", ("fmt", False)),
    ("Library", ("library_label", False)),
    ("Date added (newest first)", ("added_at", True)),
    ("Date added (oldest first)", ("added_at", False)),
    ("Story updated (newest first)", ("story_updated", True)),
    ("Story updated (oldest first)", ("story_updated", False)),
)

# Column index → row attribute, for header-click sorting.
_COLUMN_SORT_ATTRS = ("title", "author", "fandom", "fmt", "library_label",
                      "added_at", "story_updated")

_REEXPORT_FORMATS = ("epub", "html", "txt")

REFRESH_DEBOUNCE_MS = 400
"""How long a background refresh request waits before the list reloads.
Downloads finish in bursts — one per site queue, plus the library
update's own refresh — and each asked for a reload of its own. Within
this window they collapse into one index read and one list update."""

FILTER_DEBOUNCE_MS = 150
"""How long after the last keystroke in the search box the filter is
applied. Filtering rebuilds the list; a person typing a word does not
need one rebuild per letter, and with a screen reader attached each
rebuild is work the reader has to observe too."""


READER_SUFFIXES = (".epub", ".html", ".htm")
"""The file types the reader opens and Re-export can read back. A
plain-text file has no chapters for either to work from."""

MENU_INDENT_PX = 24
"""How far in from a row's left edge its menu opens when it was asked
for from the keyboard: under the title, clear of the edge of the list."""

BOX_TITLE = "Library Browser"
"""The title of every message box the story list shows."""

StoryKey = tuple[str, str]
"""What tells one story from every other: its library folder and the
address it is stored under. The address alone is not enough, since the
same story can be in the main library and in the adult one."""


def _added_display(added_at: str) -> str:
    """Human column value for an ISO ``added_at`` stamp: just the date
    part; empty for entries indexed before the field existed (their
    true add date is unknown — showing scan time would be a lie)."""
    return added_at[:10] if added_at else ""


@dataclass
class _Row:
    """One story as shown in the browser. ``abs_path`` is the file on disk;
    ``is_adult`` drives the hidden-by-default filter; ``library_label`` is the
    short per-root column value ("Adult" for the separate adult root).

    ``adult_overridden`` records whether ``is_adult`` came from an explicit
    per-story override rather than the site/folder-derived guess, so the
    details pane can say so. ``is_abandoned`` reflects the ``abandoned_at``
    index flag that drops a WIP from update probes."""

    url: str
    title: str
    author: str
    fandom: str
    fmt: str
    root: Path
    abs_path: str
    is_adult: bool
    library_label: str
    adult_overridden: bool = False
    is_abandoned: bool = False
    added_at: str = ""
    """ISO first-seen stamp from the index; empty on entries indexed
    before the field existed. Empty values sort to the end under
    "newest first" (and the start under oldest-first)."""
    story_updated: str = ""
    """The story's last-updated date on the source site (YYYY-MM-DD),
    read from the file's metadata block at scan time. Empty when the
    file carries no recognisable date — rescan after upgrading to
    populate older entries."""


@dataclass(frozen=True)
class StoryAction:
    """One thing that can be done to a story, as its menu offers it.

    ``key`` is the action's fixed name. A choice made in the menu is
    turned back into a key, and the key is looked up again for the story
    as it is when the menu closes, so nothing runs on what the list
    showed when the menu opened. ``unavailable`` says why the action
    cannot run just now (a job of its kind is still running); the menu
    then shows it greyed instead of leaving it out, so the menu keeps its
    shape from one minute to the next. An action that can never apply to
    a story is not in that story's list at all."""

    key: str
    label: str
    run: Callable[["_Row"], None]
    unavailable: str = ""


class LibraryPanel(wx.Panel):
    """Browse the indexed library and act on individual stories.

    Hosted standalone by :class:`LibraryBrowserFrame` and mountable
    directly in the main window. Cross-window actions go through
    ``main_frame`` (``_open_reader_for_file``, ``_begin_update_for_path``,
    ``_global_busy``). ``on_close``, when given, adds a Close button wired
    to it — the standalone frame passes its own ``Close``; the embedded
    main-window view passes nothing (there's nothing to close)."""

    def __init__(self, parent, main_frame, prefs, *, on_close=None):
        super().__init__(parent)
        self._main = main_frame
        self._prefs = prefs
        self._on_close = on_close         # callable → adds a Close button
        self._rows: list[_Row] = []       # everything loaded from the index
        self._visible: list[_Row] = []    # current filtered view (parallel to list rows)
        self._adult_hidden = 0            # count hidden by the adult filter, for the status line
        self._sort_attr = "title"         # current sort field (row attribute)
        self._sort_desc = False
        # Pending debounce timers (wx.CallLater) for background refreshes
        # and search-as-you-type; None when nothing is scheduled.
        self._refresh_later = None
        self._filter_later = None
        # The search text and the Show adult tick at the last filter pass.
        # When neither has changed and the story the cursor was on has
        # gone, the cursor goes to its neighbour instead of the top.
        self._last_filter: Optional[tuple[str, bool]] = None
        # One re-export and one rescan at a time. Each runs on a worker
        # thread, and a story's menu can ask for another while the
        # buttons that used to be the only way in are greyed.
        self._reexport_running = False
        self._rescan_running = False
        # A story's menu is open. A second request while it is cannot
        # open another on top of it.
        self._story_menu_open = False
        self._own_window_id = self.GetId()
        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)
        self._build_ui()
        self.reload()

    # ── UI ─────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        sizer = wx.BoxSizer(wx.VERTICAL)

        # Search + adult toggle row.
        top = wx.BoxSizer(wx.HORIZONTAL)
        top.Add(
            wx.StaticText(self, label="&Search:"),
            0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6,
        )
        self.search_ctrl = wx.TextCtrl(self, style=wx.TE_PROCESS_ENTER)
        self.search_ctrl.SetName("Search stories")
        self.search_ctrl.SetHint("title, author, or fandom")
        set_help(
            self.search_ctrl,
            "Filter the list as you type — matches story title, author, "
            "or fandom. Clear the box to show everything again.",
        )
        self.search_ctrl.Bind(wx.EVT_TEXT, self._on_search)
        top.Add(self.search_ctrl, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 12)

        top.Add(
            wx.StaticText(self, label="S&ort by:"),
            0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6,
        )
        self.sort_ctrl = wx.Choice(
            self, choices=[label for label, _ in _SORT_CHOICES],
        )
        self.sort_ctrl.SetSelection(0)
        self.sort_ctrl.SetName("Sort stories by")
        set_help(
            self.sort_ctrl,
            "Order the story list — by title, author, fandom, format, "
            "library, or the date each story was added. Clicking a column "
            "header sorts by that column too (click again to reverse).",
        )
        self.sort_ctrl.Bind(wx.EVT_CHOICE, self._on_sort_choice)
        top.Add(self.sort_ctrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 12)

        self.adult_chk = wx.CheckBox(self, label="Show &adult")
        self.adult_chk.SetName("Show adult stories")
        self.adult_chk.SetValue(False)
        set_help(
            self.adult_chk,
            "Adult stories are hidden by default. Tick to include them in "
            "the list; untick to hide them again.",
        )
        self.adult_chk.Bind(wx.EVT_CHECKBOX, self._on_toggle_adult)
        top.Add(self.adult_chk, 0, wx.ALIGN_CENTER_VERTICAL)
        sizer.Add(top, 0, wx.EXPAND | wx.ALL, 8)

        # Story list.
        self.list_ctrl = wx.ListCtrl(
            self, style=wx.LC_REPORT | wx.LC_SINGLE_SEL,
        )
        self.list_ctrl.SetName("Library stories")
        set_help(
            self.list_ctrl,
            "Every story the last scan indexed. Arrow through the list to "
            "hear each story's details below; press Enter to open the "
            "selected story in the reader. For everything else that can be "
            "done to a story, right-click it, or press Shift+F10 or the "
            "Applications key on it.",
        )
        for col, (heading, width) in enumerate(_COLUMNS):
            self.list_ctrl.InsertColumn(col, heading, width=width)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_select)
        # FOCUSED fires on arrow-key movement even when selection state
        # doesn't visibly change, so the summary tracks the NVDA cursor.
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_FOCUSED, self._on_select)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_DESELECTED, self._on_deselect)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_activate)
        self.list_ctrl.Bind(wx.EVT_LIST_COL_CLICK, self._on_col_click)
        # A story's own menu. The mouse and the keyboard ask for it
        # through different events: see the two handlers.
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_RIGHT_CLICK, self._on_item_right_click)
        self.list_ctrl.Bind(wx.EVT_CONTEXT_MENU, self._on_context_menu)
        sizer.Add(self.list_ctrl, 3, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        self.count_ctrl = wx.StaticText(self, label="")
        sizer.Add(self.count_ctrl, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)

        # Read-only detail pane — mirrors the picker-dialog convention so
        # keyboard users get the full record without leaving the list.
        sizer.Add(
            wx.StaticText(self, label="&Details:"),
            0, wx.LEFT | wx.RIGHT | wx.TOP, 8,
        )
        self.summary_ctrl = wx.TextCtrl(
            self, style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 130),
        )
        self.summary_ctrl.SetName("Story details")
        set_help(
            self.summary_ctrl,
            "Full details of the story highlighted in the list above — "
            "title, author, fandom, format, adult and abandoned status, "
            "file path, and source link.",
        )
        sizer.Add(self.summary_ctrl, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        # Action buttons. They wrap onto a second row where the window is
        # too narrow for all of them; one row ran past the right-hand
        # edge on Linux, Rescan and Close with it. Tab order follows the
        # order they are made in, not where they land.
        # Not EXTEND_LAST_ON_EACH_LINE, the default: it stretches the last
        # button on each line to the end of it.
        btns = wx.WrapSizer(wx.HORIZONTAL, wx.REMOVE_LEADING_SPACES)
        self.open_btn = wx.Button(self, label="&Open in Reader")
        self.open_btn.Bind(wx.EVT_BUTTON, self._on_open)
        set_help(
            self.open_btn,
            "Open the selected story in the built-in reader "
            "(EPUB and HTML stories).",
        )
        btns.Add(self.open_btn, 0, wx.RIGHT | wx.BOTTOM, 6)

        self.update_btn = wx.Button(self, label="Check for &Updates")
        self.update_btn.Bind(wx.EVT_BUTTON, self._on_update)
        set_help(
            self.update_btn,
            "Check the selected story's source site for new chapters and "
            "merge any into the existing file.",
        )
        btns.Add(self.update_btn, 0, wx.RIGHT | wx.BOTTOM, 6)

        self.reexport_btn = wx.Button(self, label="Re-&export...")
        self.reexport_btn.Bind(wx.EVT_BUTTON, self._on_reexport)
        set_help(
            self.reexport_btn,
            "Write the selected story out again in another format "
            "(EPUB, HTML, or plain text).",
        )
        btns.Add(self.reexport_btn, 0, wx.RIGHT | wx.BOTTOM, 6)

        self.path_btn = wx.Button(self, label="Copy &Path")
        self.path_btn.Bind(wx.EVT_BUTTON, self._on_copy_path)
        set_help(
            self.path_btn,
            "Copy the selected story's file path on disk to the clipboard.",
        )
        btns.Add(self.path_btn, 0, wx.RIGHT | wx.BOTTOM, 6)

        # Per-story management: adult classification and abandoned flag.
        # Labels are set per selection in _update_summary so the button
        # states the exact action it will take on the current story.
        self.adult_btn = wx.Button(self, label="Mark Ad&ult")
        self.adult_btn.Bind(wx.EVT_BUTTON, self._on_toggle_adult_flag)
        set_help(
            self.adult_btn,
            "Mark the selected story as adult, or clear that mark. This "
            "override wins over ficary's automatic guess, so you can fix a "
            "story that was filed wrong. Adult stories are hidden until "
            "Show adult is ticked.",
        )
        btns.Add(self.adult_btn, 0, wx.RIGHT | wx.BOTTOM, 6)

        self.abandon_btn = wx.Button(self, label="Mark A&bandoned")
        self.abandon_btn.Bind(wx.EVT_BUTTON, self._on_toggle_abandoned)
        set_help(
            self.abandon_btn,
            "Mark the selected work-in-progress as abandoned so update "
            "checks skip it, or revive it so it's checked again. Use this "
            "for a WIP you know the author has walked away from.",
        )
        btns.Add(self.abandon_btn, 0, wx.RIGHT | wx.BOTTOM, 6)

        self.delete_btn = wx.Button(self, label="&Delete...")
        self.delete_btn.Bind(wx.EVT_BUTTON, self._on_delete)
        set_help(
            self.delete_btn,
            "Delete the selected story's file from disk and drop it from "
            "the library index. Cannot be undone.",
        )
        btns.Add(self.delete_btn, 0, wx.RIGHT | wx.BOTTOM, 6)

        self.rescan_btn = wx.Button(self, label="Re&scan")
        self.rescan_btn.Bind(wx.EVT_BUTTON, self._on_rescan)
        set_help(
            self.rescan_btn,
            "Re-read every configured library folder from disk and refresh "
            "this list.",
        )
        btns.Add(self.rescan_btn, 0, wx.RIGHT | wx.BOTTOM, 6)

        # Close only exists when a host asked for it (the standalone
        # window). The embedded main-window view has nothing to close.
        if self._on_close is not None:
            close_btn = wx.Button(self, id=wx.ID_CLOSE, label="&Close")
            close_btn.Bind(wx.EVT_BUTTON, lambda e: self._on_close())
            set_help(close_btn, "Close the library browser (Escape).")
            btns.Add(close_btn, 0, wx.BOTTOM, 6)
        sizer.Add(btns, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)

        self.SetSizer(sizer)
        self._enable_actions(False)

    # ── Data loading / filtering ───────────────────────────────

    def reload(self) -> None:
        """(Re)load rows from the on-disk index and refresh the view.

        Public so a host can refresh the list after an external change —
        e.g. the main window re-reading it once a download has been
        auto-indexed."""
        from .index import LibraryIndex
        from .template import ADULT_FICTION_ADAPTERS

        self._rows = []
        try:
            idx = LibraryIndex.load()
        except Exception as exc:  # index missing/corrupt — surface, don't crash
            logger.debug("library index load failed", exc_info=True)
            self._set_summary(f"Could not load the library index: {exc}")
            self._apply_filter()
            return

        adult_root = self._configured_adult_root()
        for root_str in idx.library_roots():
            root = Path(root_str)
            try:
                root_resolved = root.expanduser().resolve()
            except OSError:
                root_resolved = root
            root_is_adult = (
                adult_root is not None and root_resolved == adult_root
            )
            for url, entry in idx.stories_in(root):
                adapter = entry.get("adapter") or ""
                fandoms = entry.get("fandoms") or []
                rel = entry.get("relpath") or ""
                # An explicit per-story ``adult`` override (True/False)
                # wins over the site/folder-derived guess; only fall back
                # to the guess when no override has been set.
                override = entry.get("adult")
                derived_adult = (
                    root_is_adult or adapter in ADULT_FICTION_ADAPTERS
                )
                is_adult = (
                    bool(override) if override is not None else derived_adult
                )
                self._rows.append(_Row(
                    url=url,
                    title=entry.get("title") or "(untitled)",
                    author=entry.get("author") or "",
                    fandom=", ".join(fandoms),
                    fmt=entry.get("format") or "",
                    root=root,
                    abs_path=str(root / rel) if rel else "",
                    is_adult=is_adult,
                    library_label="Adult" if root_is_adult else (root.name or root_str),
                    adult_overridden=override is not None,
                    is_abandoned=bool(entry.get("abandoned_at")),
                    added_at=str(entry.get("added_at") or ""),
                    story_updated=str(entry.get("story_updated") or ""),
                ))
        self._apply_sort()
        self._apply_filter()

    # ── Deferred refreshes ─────────────────────────────────────

    def refresh_soon(self) -> None:
        """Reload from the index shortly, coalescing bursts of requests.

        The main window calls this when a download has been indexed and
        when the Library window finishes a scan or an update. Several
        such requests inside :data:`REFRESH_DEBOUNCE_MS` produce one
        :meth:`reload`."""
        self._refresh_later = self._schedule(
            self._refresh_later, REFRESH_DEBOUNCE_MS, self._run_pending_refresh,
        )

    def flush_pending_refresh(self) -> bool:
        """Run a scheduled refresh now. Returns whether one was pending."""
        later, self._refresh_later = self._refresh_later, None
        if later is None or not later.IsRunning():
            return False
        later.Stop()
        self.reload()
        return True

    def flush_pending_filter(self) -> bool:
        """Apply a scheduled search filter now. Returns whether one was
        pending."""
        later, self._filter_later = self._filter_later, None
        if later is None or not later.IsRunning():
            return False
        later.Stop()
        self._apply_filter()
        return True

    @staticmethod
    def _schedule(existing, delay_ms: int, fn):
        """Arm (or re-arm) a one-shot timer for ``fn``."""
        if existing is not None and existing.IsRunning():
            existing.Restart(delay_ms)
            return existing
        return wx.CallLater(delay_ms, fn)

    def _run_pending_refresh(self) -> None:
        self._refresh_later = None
        if not self:
            return
        self.reload()

    def _run_pending_filter(self) -> None:
        self._filter_later = None
        if not self:
            return
        self._apply_filter()

    def _on_destroy(self, event: wx.Event) -> None:
        if is_own_destroy(self._own_window_id, event):
            for later in (self._refresh_later, self._filter_later):
                if later is not None:
                    later.Stop()
            self._refresh_later = self._filter_later = None
        event.Skip()

    def _apply_sort(self) -> None:
        """Sort ``self._rows`` by the current field/direction. Strings
        compare case-insensitively; the ISO ``added_at`` stamps compare
        lexicographically (which is chronological); rows missing the
        stamp (indexed before it existed) sort after dated rows under
        "newest first". Title breaks ties so equal keys stay stable and
        predictable."""
        attr = self._sort_attr
        desc = self._sort_desc

        def key(row: _Row):
            value = getattr(row, attr, "") or ""
            return (str(value).lower(), row.title.lower(), row.author.lower())

        self._rows.sort(key=key, reverse=desc)

    def _sort_description(self) -> str:
        for label, (attr, desc) in _SORT_CHOICES:
            if attr == self._sort_attr and desc == self._sort_desc:
                return label
        heading = dict(zip(_COLUMN_SORT_ATTRS, (c[0] for c in _COLUMNS))).get(
            self._sort_attr, self._sort_attr,
        )
        return f"{heading} ({'descending' if self._sort_desc else 'ascending'})"

    def _resort(self) -> None:
        """Re-sort, refresh the view, and reflect the order in the count
        line so the active sort is visible (and readable) at a glance."""
        self._apply_sort()
        self._apply_filter()
        self.count_ctrl.SetLabel(
            f"{self.count_ctrl.GetLabel()} — sorted by {self._sort_description()}"
        )

    def _on_sort_choice(self, event: wx.Event) -> None:
        i = self.sort_ctrl.GetSelection()
        if not (0 <= i < len(_SORT_CHOICES)):
            return
        self._sort_attr, self._sort_desc = _SORT_CHOICES[i][1]
        self._resort()

    def _on_col_click(self, event: wx.Event) -> None:
        col = event.GetColumn()
        if not (0 <= col < len(_COLUMN_SORT_ATTRS)):
            return
        attr = _COLUMN_SORT_ATTRS[col]
        if attr == self._sort_attr:
            self._sort_desc = not self._sort_desc
        else:
            self._sort_attr = attr
            # Dates default to newest-first — the useful order; text
            # columns default ascending.
            self._sort_desc = attr in ("added_at", "story_updated")
        # Mirror into the dropdown when an option matches, so the
        # accessible control always reflects reality.
        for i, (_label, (a, d)) in enumerate(_SORT_CHOICES):
            if a == self._sort_attr and d == self._sort_desc:
                self.sort_ctrl.SetSelection(i)
                break
        self._resort()

    def _configured_adult_root(self) -> Optional[Path]:
        raw = (self._prefs.get(_prefs.KEY_LIBRARY_ADULT_PATH, "") or "").strip()
        if not raw:
            return None
        try:
            return Path(raw).expanduser().resolve()
        except OSError:
            return None

    def _apply_filter(self) -> None:
        query = (self.search_ctrl.GetValue() or "").strip().lower()
        show_adult = self.adult_chk.GetValue()

        def matches(row: _Row) -> bool:
            if row.is_adult and not show_adult:
                return False
            if not query:
                return True
            return (
                query in row.title.lower()
                or query in row.author.lower()
                or query in row.fandom.lower()
            )

        self._adult_hidden = sum(
            1 for r in self._rows if r.is_adult and not show_adult
        )
        # What the list shows right now, and which row the user is on,
        # captured before either changes.
        previous = self._visible
        previous_index = self.list_ctrl.GetFirstSelected()
        on_a_row = 0 <= previous_index < len(previous)
        keep = self._story_key(previous[previous_index]) if on_a_row else None
        filter_now = (query, show_adult)
        filter_changed = filter_now != self._last_filter
        self._last_filter = filter_now
        visible = [r for r in self._rows if matches(r)]
        self._visible = visible

        # Same rows in the same order: rewrite only the cells whose text
        # changed. A full rebuild fires a create event per row at the
        # screen reader and drops the user's place in the list; a story
        # finishing its update in the background deserves neither.
        if (
            [self._story_key(r) for r in visible] == [self._story_key(r) for r in previous]
            and self.list_ctrl.GetItemCount() == len(previous)
        ):
            self._refresh_cells(visible)
        else:
            self._rebuild_list(visible)

        self._update_count()
        if visible:
            target = self._row_to_land_on(
                visible, previous, previous_index, keep, filter_changed,
            )
            self._restore_selection(target)
            self._enable_actions(True)
        else:
            self._enable_actions(False)
            if not self._rows:
                self._set_summary(
                    "The library index is empty. Set a library folder in the "
                    f"Library window and use {IMPORT_EXISTING_FOLDER}, then "
                    "Rescan here."
                )
            else:
                self._set_summary("No stories match the current filter.")

    @staticmethod
    def _cells(row: _Row) -> tuple[str, ...]:
        """Column texts for ``row``, in ``_COLUMNS`` order."""
        return (
            row.title,
            row.author,
            row.fandom,
            row.fmt,
            row.library_label,
            _added_display(row.added_at),
            _added_display(row.story_updated),
        )

    def _rebuild_list(self, visible: list[_Row]) -> None:
        """Replace every list item. Frozen so the control repaints once."""
        self.list_ctrl.Freeze()
        try:
            self.list_ctrl.DeleteAllItems()
            for i, row in enumerate(visible):
                cells = self._cells(row)
                self.list_ctrl.InsertItem(i, cells[0])
                for col, text in enumerate(cells[1:], start=1):
                    self.list_ctrl.SetItem(i, col, text)
        finally:
            self.list_ctrl.Thaw()

    def _refresh_cells(self, visible: list[_Row]) -> None:
        """Update the existing items in place, touching only changed cells."""
        for i, row in enumerate(visible):
            for col, text in enumerate(self._cells(row)):
                if self.list_ctrl.GetItemText(i, col) != text:
                    self.list_ctrl.SetItem(i, col, text)

    def _row_to_land_on(
        self,
        visible: list[_Row],
        previous: list[_Row],
        previous_index: int,
        keep: Optional[StoryKey],
        filter_changed: bool,
    ) -> int:
        """Which row of ``visible`` the cursor belongs on, now that the
        list has changed from ``previous``.

        The story it was on, wherever that has moved to. When that story
        has left the list while the search and the Show adult tick stayed
        as they were (it was deleted, marked adult while those are
        hidden, or dropped by a rescan), the nearest story after it that
        is still listed, or failing that the nearest before it: the
        reader keeps their place. Deleting the two-hundredth story used
        to send the cursor to the first. A new search starts from the
        top, as before."""
        position = {self._story_key(row): index for index, row in enumerate(visible)}
        if keep in position:
            return position[keep]
        if keep is None or filter_changed:
            return 0
        for row in previous[previous_index + 1:]:
            if self._story_key(row) in position:
                return position[self._story_key(row)]
        for row in reversed(previous[:previous_index]):
            if self._story_key(row) in position:
                return position[self._story_key(row)]
        return 0

    def _restore_selection(self, target: int) -> None:
        """Put the cursor on row ``target`` of the list.

        Select and Focus are skipped when the row is already current:
        each is a focus event to a screen reader, and re-announcing the
        row the user is already on is exactly the interruption a
        background refresh must not cause."""
        if self.list_ctrl.GetFirstSelected() != target:
            self.list_ctrl.Select(target)
        if self.list_ctrl.GetFocusedItem() != target:
            self.list_ctrl.Focus(target)
        self._update_summary(self._visible[target])

    def _update_count(self) -> None:
        total = len(self._rows)
        shown = len(self._visible)
        msg = f"Showing {shown} of {total} stor{'y' if total == 1 else 'ies'}"
        if self._adult_hidden:
            msg += f" ({self._adult_hidden} adult hidden — tick Show adult to include)"
        self.count_ctrl.SetLabel(msg)

    # ── Selection / summary ────────────────────────────────────

    def _selected_row(self) -> Optional[_Row]:
        i = self.list_ctrl.GetFirstSelected()
        if 0 <= i < len(self._visible):
            return self._visible[i]
        return None

    def _on_select(self, event: wx.Event) -> None:
        i = event.GetIndex()
        if 0 <= i < len(self._visible):
            self._update_summary(self._visible[i])
            self._enable_actions(True)
        event.Skip()

    def _on_deselect(self, event: wx.Event) -> None:
        if self.list_ctrl.GetSelectedItemCount() == 0:
            self._enable_actions(False)
        event.Skip()

    def _on_activate(self, event: wx.ListEvent) -> None:
        # Enter / double-click on a row reads it — the natural default.
        # The row is the one the event names. A story the reader cannot
        # open (plain text) gets the reader's own explanation rather
        # than some other action standing in for it.
        index = event.GetIndex()
        if 0 <= index < len(self._visible):
            self._open_story(self._visible[index])

    def _update_summary(self, row: _Row) -> None:
        text = self._summary_text(row)
        # Only rewrite what changed. Arrowing through the list raises both
        # the focused and the selected event for one row, and the update
        # after a background reload lands on the row the user is already
        # reading; a rewrite is a value-change event to the screen reader
        # either way.
        if self.summary_ctrl.GetValue() != text:
            self._set_summary(text)
        # Each toggle button states the action it will take on this story.
        self._set_label_if_changed(
            self.adult_btn,
            "Mark Not Ad&ult" if row.is_adult else "Mark Ad&ult",
        )
        self._set_label_if_changed(
            self.abandon_btn,
            "&Revive Story" if row.is_abandoned else "Mark A&bandoned",
        )

    @staticmethod
    def _set_label_if_changed(button: wx.Button, label: str) -> None:
        if button.GetLabel() != label:
            button.SetLabel(label)

    @staticmethod
    def _summary_text(row: _Row) -> str:
        if row.is_adult:
            adult_state = (
                "yes (you set this)" if row.adult_overridden
                else "yes (detected)"
            )
        else:
            adult_state = (
                "no (you set this)" if row.adult_overridden
                else "no"
            )
        return "\n".join([
            f"Title: {row.title}",
            f"Author: {row.author or '(unknown)'}",
            f"Fandom: {row.fandom or '(none)'}",
            f"Format: {row.fmt or '(unknown)'}",
            f"Library: {row.library_label}",
            f"Adult: {adult_state}",
            f"Abandoned: {'yes' if row.is_abandoned else 'no'}",
            f"Added: {_added_display(row.added_at) or '(unknown)'}",
            f"Story updated: {_added_display(row.story_updated) or '(unknown)'}",
            f"File: {row.abs_path or '(missing path)'}",
            f"Source: {row.url}",
        ])

    def _set_summary(self, text: str) -> None:
        self.summary_ctrl.SetValue(text)

    def _enable_actions(self, enabled: bool) -> None:
        for btn in (
            self.open_btn, self.update_btn, self.reexport_btn,
            self.path_btn, self.adult_btn, self.abandon_btn, self.delete_btn,
        ):
            btn.Enable(enabled)

    # ── A story's own menu ─────────────────────────────────────

    @staticmethod
    def _story_key(row: _Row) -> StoryKey:
        """The key that tells ``row``'s story from every other."""
        return (str(row.root), row.url)

    def _row_for_key(self, key: StoryKey) -> Optional[_Row]:
        """The story with this key as the library has it now, or None
        when it is no longer in the library."""
        for row in self._rows:
            if self._story_key(row) == key:
                return row
        return None

    def _story_actions(self, row: _Row) -> list[Optional[StoryAction]]:
        """What can be done to ``row``, in the order its menu shows it.
        None stands for a separator line.

        The order is the usual one for the menu of a thing: opening it
        first, since that is what Enter does, then the other things done
        with the story, then copying, then its settings, with Delete
        last. The reader and Re-export need a file with chapters in it,
        so a plain-text story is offered neither."""
        has_chapters = Path(row.abs_path).suffix.lower() in READER_SUFFIXES
        actions: list[Optional[StoryAction]] = []
        if has_chapters:
            actions.append(StoryAction("open", "&Open in Reader", self._open_story))
        actions.append(StoryAction("update", "Check for &Updates", self._update_story))
        if has_chapters:
            still_exporting = (
                "Another story is still being re-exported. Try again when it has finished."
                if self._reexport_running else ""
            )
            actions.append(StoryAction(
                "reexport", "Re-&export...", self._reexport_story,
                unavailable=still_exporting,
            ))
        actions.append(None)
        actions.append(StoryAction("copy_path", "Copy &Path", self._copy_story_path))
        actions.append(None)
        actions.append(StoryAction(
            "adult",
            "Mark &Not Adult" if row.is_adult else "Mark &Adult",
            self._toggle_story_adult,
        ))
        actions.append(StoryAction(
            "abandoned",
            "&Revive Story" if row.is_abandoned else "Mark A&bandoned",
            self._toggle_story_abandoned,
        ))
        actions.append(None)
        actions.append(StoryAction("delete", "&Delete...", self._delete_story))
        return actions

    def _build_story_menu(
        self, actions: list[Optional[StoryAction]],
    ) -> tuple[wx.Menu, dict[int, str]]:
        """A popup menu holding ``actions``, and which action each of its
        items stands for (item id to action key)."""
        menu = wx.Menu()
        key_for_item: dict[int, str] = {}
        for action in actions:
            if action is None:
                menu.AppendSeparator()
                continue
            item = menu.Append(wx.ID_ANY, action.label)
            if action.unavailable:
                item.Enable(False)
            key_for_item[item.GetId()] = action.key
        return menu, key_for_item

    def _ask_menu(self, menu: wx.Menu, position: Optional[wx.Point]) -> int:
        """Show ``menu`` over the list and wait for a choice. Returns the
        chosen item's id, or ``wx.ID_NONE`` when it was closed without
        one. ``position`` is in the list's own coordinates; None means
        where the mouse pointer is.

        The only place a popup menu is really shown. It does not return
        until the menu closes, so the tests put a stand-in here."""
        if position is None:
            return self.list_ctrl.GetPopupMenuSelectionFromUser(menu)
        return self.list_ctrl.GetPopupMenuSelectionFromUser(menu, position)

    def _show_story_menu(self, row: _Row, position: Optional[wx.Point]) -> None:
        """Open ``row``'s menu and do what is chosen from it."""
        if self._story_menu_open:
            return
        story = self._story_key(row)
        menu, key_for_item = self._build_story_menu(self._story_actions(row))
        self._story_menu_open = True
        try:
            chosen = self._ask_menu(menu, position)
        finally:
            self._story_menu_open = False
            menu.Destroy()
        action_key = key_for_item.get(chosen)
        if action_key is not None:
            self.run_story_action(action_key, story)

    def run_story_action(self, action_key: str, story: StoryKey) -> bool:
        """Do the action named ``action_key`` to the story with the key
        ``story``. Returns whether it was started.

        Both are looked up afresh. While a menu is open the list goes on
        being reloaded behind it (a download finishing, a rescan), so the
        row the menu was opened on may by now describe a file that has
        moved or a story that has gone, and an action offered then may no
        longer be possible."""
        row = self._row_for_key(story)
        if row is None:
            wx.MessageBox(
                "That story is no longer in the library, so nothing was done.",
                BOX_TITLE, wx.OK | wx.ICON_INFORMATION, self,
            )
            return False
        for action in self._story_actions(row):
            if action is None or action.key != action_key:
                continue
            if action.unavailable:
                wx.MessageBox(
                    action.unavailable,
                    BOX_TITLE, wx.OK | wx.ICON_INFORMATION, self,
                )
                return False
            action.run(row)
            return True
        wx.MessageBox(
            "That can no longer be done to this story, so nothing was done.",
            BOX_TITLE, wx.OK | wx.ICON_INFORMATION, self,
        )
        return False

    def _on_item_right_click(self, event: wx.ListEvent) -> None:
        """A right click on a story: open that story's menu at the mouse.

        The native list on Windows and the generic one elsewhere both
        select the row and report it here, and neither reports a click
        on blank space or on the column headers as a row, so those open
        nothing. (The generic list reports a right click in an empty
        list as row -1.)"""
        index = event.GetIndex()
        if not 0 <= index < len(self._visible):
            return
        self._put_cursor_on(index)
        self._show_story_menu(self._visible[index], None)

    def _on_context_menu(self, event: wx.ContextMenuEvent) -> None:
        """Shift+F10 or the Applications key: open the focused story's
        menu, under its row.

        The keyboard's request carries no position, (-1, -1), on every
        platform. One that does carry a position was made by the mouse:
        a right click on a story has been answered as a right click
        already, and anywhere else there is no story for a menu to be
        about, so it is left alone."""
        if event.GetPosition() != wx.DefaultPosition:
            return
        index = self.list_ctrl.GetFocusedItem()
        if not 0 <= index < len(self._visible):
            return
        self._put_cursor_on(index)
        self.list_ctrl.EnsureVisible(index)
        row_rect = self.list_ctrl.GetItemRect(index)
        # Under the row and a little in from its left edge. That edge is
        # off to the left of the list once it has been scrolled sideways.
        under_the_row = wx.Point(
            max(row_rect.x, 0) + self.FromDIP(MENU_INDENT_PX),
            row_rect.y + row_rect.height,
        )
        self._show_story_menu(self._visible[index], under_the_row)

    def _put_cursor_on(self, index: int) -> None:
        """Select and focus row ``index`` unless it is so already, so the
        highlight and the screen reader's place are both on the story a
        menu is about."""
        if self.list_ctrl.GetFirstSelected() != index:
            self.list_ctrl.Select(index)
        if self.list_ctrl.GetFocusedItem() != index:
            self.list_ctrl.Focus(index)

    # ── Saying what an action did ──────────────────────────────

    def _report(self, shown: str, spoken: str = "", *, log: bool = True) -> None:
        """Say what a story action did, in three places: the line under
        the list, the main window's status log, and the screen reader.

        Setting the line's text is silent in a screen reader, so the
        line alone told a blind user nothing. ``spoken`` is the short
        form for the screen reader, which should not have a file path
        read out to it; it defaults to ``shown``. ``log`` is False when
        whatever did the work has put a line of its own in the log."""
        self.count_ctrl.SetLabel(shown)
        write_to_log = getattr(self._main, "_log", None)
        if log and callable(write_to_log):
            write_to_log(shown)
        announce = getattr(self._main, "_announce", None)
        if callable(announce):
            announce(spoken or shown)

    def _select_story(self, story: StoryKey) -> bool:
        """Put the cursor on the story with this key, if the list is
        showing it. Returns whether it is."""
        for index, row in enumerate(self._visible):
            if self._story_key(row) == story:
                self._restore_selection(index)
                self._enable_actions(True)
                return True
        return False

    # ── Actions ────────────────────────────────────────────────
    #
    # Each action is a method that takes the story's row. The buttons
    # call it with the selected row; a story's menu calls it, through
    # run_story_action, with the row of the story it was opened on.

    def _require_file(self, row: _Row) -> Optional[Path]:
        """Return the story's existing Path, or warn and return None."""
        if not row.abs_path:
            wx.MessageBox(
                "This entry has no file path on record (index-only).",
                BOX_TITLE, wx.OK | wx.ICON_WARNING, self,
            )
            return None
        path = Path(row.abs_path)
        if not path.exists():
            wx.MessageBox(
                f"The file is no longer on disk:\n\n{path}\n\n"
                "Rescan to refresh the list.",
                BOX_TITLE, wx.OK | wx.ICON_WARNING, self,
            )
            return None
        return path

    def _on_open(self, event: wx.Event) -> None:
        row = self._selected_row()
        if row is not None:
            self._open_story(row)

    def _open_story(self, row: _Row) -> None:
        """Open ``row`` in the built-in reader, or say why it can't be."""
        path = self._require_file(row)
        if path is None:
            return
        # The reader understands EPUB/HTML; TXT has no chapter structure
        # to navigate, so it isn't a reader source.
        if path.suffix.lower() not in READER_SUFFIXES:
            wx.MessageBox(
                f"The reader opens EPUB and HTML stories; this is a "
                f"{path.suffix or 'file'}.",
                BOX_TITLE, wx.OK | wx.ICON_INFORMATION, self,
            )
            return
        self._main._open_reader_for_file(
            str(path), url=row.url, title=row.title, author=row.author,
        )

    def _on_update(self, event: wx.Event) -> None:
        row = self._selected_row()
        if row is not None:
            self._update_story(row)

    def _update_story(self, row: _Row) -> None:
        """Ask the story's site for new chapters and merge any in."""
        path = self._require_file(row)
        if path is None:
            return
        if getattr(self._main, "_global_busy", False):
            wx.MessageBox(
                "The main window is busy with another job. Wait for it to "
                "finish, then try again.",
                BOX_TITLE, wx.OK | wx.ICON_INFORMATION, self,
            )
            return
        # Reuse the main window's single-file update pipeline so progress,
        # merge-in-place, and per-site queueing all behave identically to
        # the File → Update flow. It hands back what stopped it, if
        # anything did: it used to return the same way whether or not the
        # update had been queued, and "Update started" was said either way.
        try:
            problem = self._main._begin_update_for_path(str(path))
        except Exception as exc:
            problem = str(exc) or type(exc).__name__
        if problem:
            wx.MessageBox(
                f"Could not start the update:\n\n{problem}",
                BOX_TITLE, wx.OK | wx.ICON_ERROR, self,
            )
            return
        # No message box to dismiss: the update's own lines are in the
        # status log, and the screen reader says this one.
        self._report(
            f"Update check queued for “{row.title}”. Its progress is in the status log.",
            f"Update check queued for {row.title}.",
            log=False,
        )

    def _on_copy_path(self, event: wx.Event) -> None:
        row = self._selected_row()
        if row is not None:
            self._copy_story_path(row)

    def _copy_story_path(self, row: _Row) -> None:
        """Put the path of the story's file on the clipboard."""
        if not row.abs_path:
            wx.MessageBox(
                "This entry has no file path on record (index-only).",
                BOX_TITLE, wx.OK | wx.ICON_WARNING, self,
            )
            return
        if not wx.TheClipboard.Open():
            wx.MessageBox(
                "Another program is using the clipboard, so the path was "
                "not copied. Try again in a moment.",
                BOX_TITLE, wx.OK | wx.ICON_WARNING, self,
            )
            return
        try:
            wx.TheClipboard.SetData(wx.TextDataObject(row.abs_path))
        finally:
            wx.TheClipboard.Close()
        self._report(f"Copied path: {row.abs_path}", "Path copied.")

    def _entry_for_row(self, idx, row: _Row):
        """Return the mutable index entry dict for ``row``, or None.

        ``row.url`` is whatever key ``stories_in`` yielded. Try the
        canonicalising lookup first (the normal path), then fall back to
        an exact stored-key match so a row whose key isn't canonical —
        the same case ``LibraryIndex.remove`` guards against — can still
        be mutated instead of silently missed."""
        entry = idx.lookup_by_url(row.root, row.url)
        if entry is not None:
            return entry
        for url, candidate in idx.stories_in(row.root):
            if url == row.url:
                return candidate
        return None

    def _on_toggle_adult_flag(self, event: wx.Event) -> None:
        row = self._selected_row()
        if row is not None:
            self._toggle_story_adult(row)

    def _toggle_story_adult(self, row: _Row) -> None:
        """Mark the story adult, or clear that mark."""
        new_adult = not row.is_adult
        story = self._story_key(row)
        try:
            from .index import LibraryIndex
            idx = LibraryIndex.load()
            entry = self._entry_for_row(idx, row)
            if entry is None:
                wx.MessageBox(
                    "This story is no longer in the index. Rescan and try "
                    "again.",
                    BOX_TITLE, wx.OK | wx.ICON_WARNING, self,
                )
                return
            entry["adult"] = new_adult
            idx.save()
        except Exception as exc:
            wx.MessageBox(
                f"Could not update the story:\n\n{exc}",
                BOX_TITLE, wx.OK | wx.ICON_ERROR, self,
            )
            return
        self.reload()
        still_listed = self._select_story(story)
        if not new_adult:
            self._report(
                f"Marked “{row.title}” as not adult.",
                "Marked as not adult.",
            )
            return
        shown = f"Marked “{row.title}” as adult."
        spoken = "Marked as adult."
        if not still_listed and not self.adult_chk.GetValue():
            # Say why the story has just gone from under the cursor.
            shown += " It's now hidden — tick Show adult to see it."
            spoken += " It is hidden now, because Show adult is not ticked."
        self._report(shown, spoken)

    def _on_toggle_abandoned(self, event: wx.Event) -> None:
        row = self._selected_row()
        if row is not None:
            self._toggle_story_abandoned(row)

    def _toggle_story_abandoned(self, row: _Row) -> None:
        """Mark the story abandoned, so update checks skip it, or revive it."""
        reviving = row.is_abandoned
        story = self._story_key(row)
        try:
            from .index import LibraryIndex
            from .abandoned import mark_abandoned_urls, revive_abandoned
            idx = LibraryIndex.load()
            if reviving:
                report = revive_abandoned(idx, urls=[row.url], roots=[row.root])
                changed = bool(report.revived)
            else:
                report = mark_abandoned_urls(idx, [row.url], roots=[row.root])
                changed = bool(report.newly_marked)
            if changed:
                idx.save()
        except Exception as exc:
            wx.MessageBox(
                f"Could not update the story:\n\n{exc}",
                BOX_TITLE, wx.OK | wx.ICON_ERROR, self,
            )
            return
        self.reload()
        self._select_story(story)
        if not changed:
            # The index did not hold the story as the list showed it.
            # Saying "Marked abandoned" here, as this used to, would be
            # reporting a change that was not made.
            if self._row_for_key(story) is None:
                self._report(f"“{row.title}” is no longer in the library, so nothing was changed.")
            elif reviving:
                self._report(f"“{row.title}” was not marked abandoned, so nothing was changed.")
            else:
                self._report(f"“{row.title}” was already marked abandoned, so nothing was changed.")
            return
        if reviving:
            self._report(
                f"Revived “{row.title}” — it will be checked for updates again.",
                "Revived. It will be checked for updates again.",
            )
        else:
            self._report(
                f"Marked “{row.title}” abandoned — update checks will skip it until you revive it.",
                "Marked abandoned. Update checks will skip it.",
            )

    def _on_delete(self, event: wx.Event) -> None:
        row = self._selected_row()
        if row is not None:
            self._delete_story(row)

    def _delete_story(self, row: _Row) -> None:
        """Delete the story's file, after asking, and drop it from the index."""
        path = self._require_file(row)
        if path is None:
            return
        story = self._story_key(row)
        # The question names the story: the path alone does not say which
        # one it is to someone listening to it.
        if wx.MessageBox(
            f"Delete “{row.title}” from disk?\n\n{path}\n\n"
            "This cannot be undone.",
            "Delete story",
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
            self,
        ) != wx.YES:
            return
        # The list can have been reloaded while the question was up. Only
        # delete the file the question was about.
        current = self._row_for_key(story)
        if current is None or current.abs_path != row.abs_path:
            wx.MessageBox(
                "The story changed in the library while you were being "
                "asked, so nothing was deleted. Find it in the list and "
                "try again.",
                BOX_TITLE, wx.OK | wx.ICON_INFORMATION, self,
            )
            return
        try:
            path.unlink()
        except OSError as exc:
            wx.MessageBox(
                f"Could not delete the file:\n\n{exc}",
                BOX_TITLE, wx.OK | wx.ICON_ERROR, self,
            )
            return
        # Drop it from the index too, so it doesn't reappear until a
        # rescan and so the count stays honest.
        try:
            from .index import LibraryIndex
            idx = LibraryIndex.load()
            if idx.remove(row.root, row.url):
                idx.save()
        except Exception:
            logger.debug("index remove after delete failed", exc_info=True)
        # Reload, then report. The reload rewrites the line under the
        # list, and used to wipe "Deleted" off it as soon as it was written.
        # The cursor lands on the story after the deleted one.
        self.reload()
        shown = f"Deleted “{row.title}” ({path.name})."
        spoken = f"Deleted {row.title}."
        if not self._visible:
            shown += " No stories are listed now."
            spoken += " No stories are listed now."
        self._report(shown, spoken)

    def _on_reexport(self, event: wx.Event) -> None:
        row = self._selected_row()
        if row is not None:
            self._reexport_story(row)

    def _reexport_story(self, row: _Row) -> None:
        """Ask for a format and write the story out again in it."""
        path = self._require_file(row)
        if path is None:
            return
        if self._reexport_running:
            wx.MessageBox(
                "Another story is still being re-exported. Try again when "
                "it has finished.",
                BOX_TITLE, wx.OK | wx.ICON_INFORMATION, self,
            )
            return
        with wx.SingleChoiceDialog(
            self, "Re-export this story to which format?", "Re-export",
            [f.upper() for f in _REEXPORT_FORMATS],
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            fmt = _REEXPORT_FORMATS[dlg.GetSelection()]
        self._run_reexport(row, path, fmt)

    def _run_reexport(self, row: _Row, path: Path, fmt: str) -> None:
        # One at a time, and the check is here rather than only on the
        # buttons: moving to another row lights the buttons up again, and
        # a story's menu never looked at them.
        if self._reexport_running:
            return
        self._reexport_running = True
        self.count_ctrl.SetLabel(f"Re-exporting {row.title} to {fmt.upper()}...")
        self._enable_actions(False)
        out_dir = str(path.parent)
        title = row.title

        def worker():
            try:
                result = _reexport_file(path, fmt, out_dir)
            except Exception as exc:  # surface any read/export failure
                wx.CallAfter(self._reexport_done, None, str(exc), title, fmt)
                return
            wx.CallAfter(self._reexport_done, result, None, title, fmt)

        threading.Thread(target=worker, daemon=True).start()

    def _reexport_done(
        self, result: Optional[str], error: Optional[str],
        title: str = "", fmt: str = "",
    ) -> None:
        if not self:
            return
        self._reexport_running = False
        self._enable_actions(self._selected_row() is not None)
        if error:
            wx.MessageBox(
                f"Re-export failed:\n\n{error}",
                BOX_TITLE, wx.OK | wx.ICON_ERROR, self,
            )
            self.count_ctrl.SetLabel("Re-export failed.")
            return
        # Said aloud: it finishes some time after it was asked for, with
        # nothing on screen moving when it does.
        self._report(
            f"Re-exported “{title}” to: {result}",
            f"Re-exported {title} to {fmt.upper()}.",
        )

    def _on_rescan(self, event: wx.Event) -> None:
        # Rescan every configured root (main + separate adult), then reload.
        from .scanner import scan

        # One at a time, whatever asked for it: two scans of the same
        # folders at once would each rewrite the index under the other.
        if self._rescan_running:
            return

        roots: list[Path] = []
        for key in (_prefs.KEY_LIBRARY_PATH, _prefs.KEY_LIBRARY_ADULT_PATH):
            raw = (self._prefs.get(key, "") or "").strip()
            if not raw:
                continue
            root = Path(raw).expanduser()
            if root.is_dir() and root not in roots:
                roots.append(root)
        if not roots:
            wx.MessageBox(
                "No library folder is configured. Set one in the Library "
                "window first.",
                BOX_TITLE, wx.OK | wx.ICON_INFORMATION, self,
            )
            return
        self._rescan_running = True
        self.count_ctrl.SetLabel("Rescanning...")
        self.rescan_btn.Enable(False)

        def worker():
            try:
                for root in roots:
                    # Explicit Rescan prunes orphans (files deleted off
                    # disk) instead of merging, so a deleted story stops
                    # lingering in the list. The scanner re-injects any
                    # file whose metadata fails to parse this pass, so
                    # clearing can't drop a present-but-unreadable file
                    # (audit #6).
                    scan(root, recursive=True, clear_existing=True)
            except Exception as exc:
                wx.CallAfter(self._rescan_done, str(exc))
                return
            wx.CallAfter(self._rescan_done, None)

        threading.Thread(target=worker, daemon=True).start()

    def _rescan_done(self, error: Optional[str]) -> None:
        if not self:
            return
        self._rescan_running = False
        self.rescan_btn.Enable(True)
        if error:
            wx.MessageBox(
                f"Rescan failed:\n\n{error}",
                BOX_TITLE, wx.OK | wx.ICON_ERROR, self,
            )
            return
        self.reload()

    def _on_search(self, event: wx.Event) -> None:
        # Debounced: see FILTER_DEBOUNCE_MS.
        self._filter_later = self._schedule(
            self._filter_later, FILTER_DEBOUNCE_MS, self._run_pending_filter,
        )

    def _on_toggle_adult(self, event: wx.Event) -> None:
        self._apply_filter()


class LibraryBrowserFrame(wx.Frame):
    """Standalone Library window hosting a :class:`LibraryPanel`.

    Thin wrapper: the panel holds all the list logic and actions; this
    frame adds the window chrome (title, size), the Escape-to-close
    accelerator, and the close notification back to the main window.
    Attribute access falls through to the panel, so existing callers and
    tests that reach ``frame.list_ctrl`` / ``frame._rows`` / ``frame._on_*``
    keep working after the panel extraction."""

    def __init__(self, main_frame: wx.Window, prefs):
        super().__init__(
            main_frame, title="Library Browser", size=(900, 620),
        )
        self._main = main_frame
        self.panel = LibraryPanel(self, main_frame, prefs, on_close=self.Close)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.panel, 1, wx.EXPAND)
        self.SetSizer(sizer)
        self._install_escape_accel()
        self.Bind(wx.EVT_CLOSE, self._on_close)
        fit_to_contents(self, (900, 620))

    def __getattr__(self, name):
        # Only reached when normal attribute lookup fails — i.e. for the
        # panel's Python attributes, never for wx's own methods (those
        # resolve on the class). Lets frame.<x> mean panel.<x> without
        # enumerating every attribute the panel exposes.
        panel = self.__dict__.get("panel")
        if panel is not None:
            return getattr(panel, name)
        raise AttributeError(name)

    def _install_escape_accel(self) -> None:
        close_id = wx.NewIdRef()
        self.Bind(wx.EVT_MENU, lambda e: self.Close(), id=int(close_id))
        self.SetAcceleratorTable(wx.AcceleratorTable([
            (wx.ACCEL_NORMAL, wx.WXK_ESCAPE, int(close_id)),
        ]))

    def _on_close(self, event: wx.Event) -> None:
        # Let the main window drop its reference if it tracks one.
        notify = getattr(self._main, "_notify_browser_frame_closed", None)
        if callable(notify):
            try:
                notify()
            except Exception:
                pass
        event.Skip()


def _reexport_file(path: Path, fmt: str, out_dir: str) -> str:
    """Reconstruct a Story from a downloaded file and re-export it as
    ``fmt``. Returns the written path. Runs off the UI thread."""
    from ..exporters import EXPORTERS
    from ..models import Story
    from ..updater import extract_metadata, read_chapters

    chapters = read_chapters(path)  # raises for TXT / unsupported
    md = extract_metadata(path)
    story = Story(
        id=0,
        title=md.title or path.stem,
        author=md.author or "Unknown Author",
        summary="",
        url=md.source_url or "",
        chapters=chapters,
        metadata={
            "rating": md.rating,
            "status": md.status,
            "fandoms": list(md.fandoms),
        },
    )
    exporter = EXPORTERS[fmt]
    return str(exporter(story, out_dir))
