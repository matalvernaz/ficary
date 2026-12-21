"""Library browser — a screen-reader-navigable list of every story in the
indexed library, with actions to read, update, re-export, remove, or locate
one.

Reads the JSON :class:`~ficary.library.index.LibraryIndex` (filled in by
downloads and by Import Existing Folder), so the list reflects the last scan;
Library > Rescan Library Folders in the main window reads the folders again.
Adult rows — a story in the separate adult-library root, or from an adult-site
adapter — are hidden until the user ticks "Show adult", keeping that content
off-screen by default. Mark Adult / Mark Not Adult in a story's menu writes an
explicit ``adult`` override onto the index entry that wins over the derived
guess, so a mis-classified story (a false positive, or an explicit work the
site-based rule missed) can be corrected. Mark Abandoned / Revive Story does
the same for the abandoned-WIP flag, so a dead work-in-progress can be retired
from update checks right from the list.

Under the search box, three dropdowns narrow the list down: Story status
(complete, in progress or abandoned), Updated (how recently the story
updated on its site) and Length (in words). Each starts on a first choice
that lets every story through. They, and the sort, start that way every
time unless Preferences' Library tab says to remember them; Show adult is
remembered only by a setting of its own, so adult stories start hidden
unless someone asks otherwise. The same tab can put the list back as it
first comes (:meth:`LibraryPanel.reset_view`).

Accessibility: the story list is a ``wx.ListCtrl`` in report mode with four
columns, and two read-only boxes below it, Summary and Details, update on
every arrow-key focus change so a keyboard-only user has the story's summary
and its full details (word and chapter counts, format, library, path,
address) a Tab or two away from the list. Enter (or double-click) opens the
selected story in the reader; Alt+Enter has the screen reader say its
summary without leaving the list.

Each story has its own menu of what can be done to it: a right click on the
story, Shift+F10 or the Applications key with the story focused, or the Story
Actions button under the list, which is the one control for all of it that a
Tab press or a look at the window finds. The list itself stays a list. The menu
is built from :meth:`LibraryPanel._story_actions` for the story it was opened
on, and holds only what applies to that story.

Structure: all of the above lives in :class:`LibraryPanel`, a plain
``wx.Panel``, which the main window holds as its central view. Cross-window
actions (open in the reader, start an update) are delegated to a
``main_frame`` handle rather than done here. :class:`LibraryBrowserFrame`
puts the panel in a window of its own; nothing in the program opens that
window now, and it is kept for the tests.
"""

from __future__ import annotations

import calendar
import json
import logging
import os
import subprocess
import sys
import threading
import webbrowser
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlsplit

import wx
from ..gui_layout import fit_to_contents

from .. import prefs as _prefs
from ..gui_help import is_own_destroy, set_help
from ..author_favourites import site_of
from ..reader.source import READER_SUFFIXES
from .note_removal import NoteRemovalFlow
from .scanner import IMPORT_EXISTING_FOLDER, LIBRARY_FOLDER_MENU_PATH
from .story_status import ABANDONED, COMPLETE, IN_PROGRESS

logger = logging.getLogger(__name__)

# (heading, initial width). Four columns: what tells one story from
# another, and when it last changed. A screen reader reads out every
# column of a row, so each one fewer is words saved on every row, and
# these four fit the window, where seven ran off its right-hand edge.
# The format, the library and the date added are in the Details box.
_COLUMNS: tuple[tuple[str, int], ...] = (
    ("Title", 320),
    ("Author", 170),
    ("Fandom", 200),
    ("Story updated", 110),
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
_COLUMN_SORT_ATTRS = ("title", "author", "fandom", "story_updated")

# The three filters under the search box. Each starts on its first
# choice, which lets every story through, so someone who never touches
# them sees the list as it always was. Each choice is (what Preferences
# saves for it, what the dropdown says, what it lets through); the saved
# word stays put when a label is reworded or a choice is added.

# Story status filter: the status a story must have (None = any).
_STATUS_FILTERS: tuple[tuple[str, str, Optional[str]], ...] = (
    ("any", "Any status", None),
    ("complete", "Complete", COMPLETE),
    ("in_progress", "In progress", IN_PROGRESS),
    ("abandoned", "Abandoned", ABANDONED),
)

# Updated filter: (how many days back, how many months back). Months go
# by the calendar: "in the last month" on 31 March reaches back to 28
# February (or the 29th), not 30 days.
_UPDATED_FILTERS: tuple[tuple[str, str, Optional[tuple[int, int]]], ...] = (
    ("any", "Any time", None),
    ("week", "In the last week", (7, 0)),
    ("month", "In the last month", (0, 1)),
    ("3_months", "In the last 3 months", (0, 3)),
    ("6_months", "In the last 6 months", (0, 6)),
    ("year", "In the last year", (0, 12)),
)

# Length filter: (fewest words, words it must stay under); None for no
# limit on that side.
_LENGTH_FILTERS: tuple[tuple[str, str, Optional[tuple[Optional[int], Optional[int]]]], ...] = (
    ("any", "Any length", None),
    ("under_10k", "Under 10,000 words", (None, 10_000)),
    ("10k_to_50k", "10,000 to 50,000 words", (10_000, 50_000)),
    ("50k_to_100k", "50,000 to 100,000 words", (50_000, 100_000)),
    ("100k_or_more", "100,000 words or more", (100_000, None)),
)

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


REEXPORT_SUFFIXES = (".epub", ".html", ".htm")
"""The file types Re-export can read back. It rebuilds a story from the
chapters of a book Ficary made, which a plain-text file doesn't keep in a
form it can read."""

MENU_INDENT_PX = 24
"""How far in from a row's left edge its menu opens when it was asked
for from the keyboard: under the title, clear of the edge of the list."""

BOX_TITLE = "Library"
"""The title of every message box the story list shows. It was "Library
Browser", after a window the list has not been in since it moved into
the main one."""

LIST_ROWS_KEPT = 4
"""How many stories the list stays tall enough to show, under its
heading, when the window is too short for everything in it. Left to
itself a list asks for ten lines of height whatever it holds
(wxListCtrlBase::DoGetBestClientSize, "some arbitrary height"), and a
window that cannot give every control what it asks for hands the list
its share before the Details box under it. With larger text on a small
screen that left the Details box no height at all."""

ROW_PADDING_PX = 6
"""About what a row of the list is taller than its text by."""

DETAILS_LINES = 13
"""How many lines the Details box holds for one story (see
``LibraryPanel._details_text``)."""

DETAILS_LINES_SHOWN = 10
"""How many lines of text the box is tall enough to show without
scrolling, whatever size the system draws text at. That is all but the
last three of a story's lines: the date it was updated, which the list
shows in its last column as well, the file's path and the story's
address, the longest and the least looked at. A title or a fandom long
enough to run on to a second line of the box pushes the rest down by
one. It showed seven and a half of eleven. Measured in the main window
at its usual height, before the chapter count made it thirteen lines:
at ten the list keeps the nine rows it had; at all twelve it would be
down to seven, and on a 768-pixel screen to six."""

NO_SUMMARY = "(The story's file has no summary.)"
"""What the Summary box shows for a story whose file has no summary.
In brackets, like every line there that is not the summary itself, so
it can't be taken for one: a summary can say anything."""

READING_SUMMARY = "(Reading the summary from the story's file.)"
"""What the Summary box shows while the story's file is read for one."""

NO_FILE_FOR_SUMMARY = (
    "(The story's file is not where the library has it. "
    "Library > Rescan Library Folders finds it if it has moved.)"
)
"""What the Summary box shows when the story's file isn't there to read."""

SUMMARY_READ_DELAY_MS = 250
"""How long the cursor rests on a story whose summary is not in the
library index before its file is read for one. Stories indexed before
summaries were kept have none on record; reading the file of every
story arrowed past would be a file read per key press, which on a
library on a network drive is slow enough to feel."""

UNREAD_FILES_LOGGED = 20
"""How many of the files a rescan could not read are named in the
status log, before "... and so many more"."""

LAUNCHER_WAIT_SECONDS = 10

# Whether wx says truly if a key press is a held key saying itself
# again (KeyEvent.IsAutoRepeat): on Windows only. On GTK it is always
# "no", and on a Mac it is never set at all, so what comes back is
# whatever was in memory.
KEY_REPEATS_ARE_MARKED = sys.platform == "win32"
"""How long the program asked to open a folder is waited for, to hear
whether it could. One still running after that is taken to be the file
manager itself (see ``LibraryPanel._wait_for_launcher``)."""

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
    word_count: Optional[int] = None
    """How many words the story has, from the "Words" field in its
    file. None when the file gives none (``file_gives_no_word_count``)
    and when the count has not been read yet."""
    file_gives_no_word_count: bool = False
    """The story's file was read for its word count and has none. Apart
    from that, a story with no count is one indexed before counts were
    kept, which a rescan puts right; a rescan of this one reads the same
    file and finds the same."""
    chapter_count: Optional[int] = None
    """How many chapters the story's file holds, as the index recorded
    it when the file was last saved or scanned. None when the index
    holds no count."""
    summary: Optional[str] = None
    """The story's summary from its file, as the index recorded it: an
    empty string when the file has none. None for a story indexed before
    summaries were kept, whose file the Summary box reads when the
    cursor rests on it (``LibraryPanel._read_summary_soon``)."""
    status: str = ""
    """What the Details box says the story's status is: Complete,
    Abandoned with why, or In progress (``story_status.story_status``)."""
    status_word: str = ""
    """The status alone, without the why: ``story_status.COMPLETE``,
    ``ABANDONED`` or ``IN_PROGRESS``. What the Story status filter goes by."""


def _count_on_record(entry: dict, field: str) -> Optional[int]:
    """The count (of words or chapters) an index entry holds under
    ``field``, or None when it holds none or holds something that is not
    a count. The index is a file anyone can have written to: ``true``
    counts as a whole number in Python and is not one here."""
    count = entry.get(field)
    if type(count) is int and count >= 0:
        return count
    return None


def _word_count_on_record(entry: dict) -> Optional[int]:
    """The word count an index entry holds, or None (see ``_count_on_record``)."""
    return _count_on_record(entry, "word_count")


def _summary_on_record(entry: dict) -> Optional[str]:
    """The summary an index entry holds, an empty string for a story
    whose file has none, or None when the entry was recorded before
    summaries were kept (or holds something that is not text)."""
    summary = entry.get("summary")
    return summary if isinstance(summary, str) else None


def _and_list(names: list[str]) -> str:
    """``names`` as a sentence would list them: "A", "A and B", "A, B and C"."""
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def _months_before(day: date, months: int) -> date:
    """The same day of the month ``months`` calendar months before
    ``day``, or the last day of that month when it is shorter (31 March
    less one month is 28 or 29 February)."""
    months_since_year_zero = day.year * 12 + (day.month - 1) - months
    year, month_index = divmod(months_since_year_zero, 12)
    month = month_index + 1
    last_day_of_month = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last_day_of_month))


def _day_of(text: str) -> Optional[date]:
    """The date at the start of ``text`` (YYYY-MM-DD...), or None when
    it doesn't start with one."""
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


@dataclass(frozen=True)
class StoryFilter:
    """What the Story status, Updated and Length filters let through,
    worked out from the choice made in each.

    A story with no date on record can't be said to have updated in the
    last month, and one with no word count can't be said to be under
    10,000 words, so each is left out while that filter is on, and shown
    again when it's back on its first choice."""

    status: Optional[str] = None
    """The status a story must have (``story_status.COMPLETE`` and so
    on), or None for any."""
    updated_since: Optional[date] = None
    """The earliest day a story can have last updated on its site and
    still be shown, or None for any day, or none on record."""
    fewest_words: Optional[int] = None
    """The fewest words a story can have and be shown, or None."""
    words_under: Optional[int] = None
    """A story must have fewer words than this to be shown, or None."""

    @classmethod
    def from_choices(
        cls, status_choice: int, updated_choice: int, length_choice: int, today: date,
    ) -> "StoryFilter":
        """The filter for the position chosen in each of the three
        dropdowns. A position outside a dropdown's choices (wx says -1
        for none chosen) counts as its first choice."""
        status = _choice(_STATUS_FILTERS, status_choice)

        updated_since = None
        window = _choice(_UPDATED_FILTERS, updated_choice)
        if window is not None:
            days_back, months_back = window
            updated_since = _months_before(today - timedelta(days=days_back), months_back)

        fewest_words = words_under = None
        word_range = _choice(_LENGTH_FILTERS, length_choice)
        if word_range is not None:
            fewest_words, words_under = word_range

        return cls(status, updated_since, fewest_words, words_under)

    def passes(self, row: "_Row") -> bool:
        """Whether ``row`` is one of the stories this filter shows."""
        if self.status is not None and row.status_word != self.status:
            return False

        if self.updated_since is not None:
            last_updated = _day_of(row.story_updated)
            if last_updated is None or last_updated < self.updated_since:
                return False

        if self.fewest_words is not None or self.words_under is not None:
            if row.word_count is None:
                return False
            if self.fewest_words is not None and row.word_count < self.fewest_words:
                return False
            if self.words_under is not None and row.word_count >= self.words_under:
                return False

        return True


def _choice(choices: tuple, position: int):
    """What the choice at ``position`` of a filter dropdown stands for;
    the first choice's (let everything through) when ``position`` is not
    one of them."""
    if 0 <= position < len(choices):
        return choices[position][2]
    return choices[0][2]


def _position_of(choices: tuple, saved_name: object) -> int:
    """Where the choice Preferences saved as ``saved_name`` is in a filter
    dropdown; the first choice when no choice goes by that name."""
    for position, (name, _label, _value) in enumerate(choices):
        if name == saved_name:
            return position
    return 0


def _position_of_selection(ctrl: "wx.Choice", choices: tuple) -> int:
    """The position chosen in a filter dropdown; its first choice when
    wx says none is chosen."""
    position = ctrl.GetSelection()
    if 0 <= position < len(choices):
        return position
    return 0


def _sort_choice_position(sort_attr: str, descending: bool) -> int:
    """Where the Sort by dropdown has this sort. A sort it doesn't list
    (Title, newest first, from clicking the heading twice) shows as the
    choice for the same field."""
    for position, (_label, (attr, choice_descending)) in enumerate(_SORT_CHOICES):
        if attr == sort_attr and choice_descending == descending:
            return position
    for position, (_label, (attr, _choice_descending)) in enumerate(_SORT_CHOICES):
        if attr == sort_attr:
            return position
    return 0


_SORTABLE_ATTRS = frozenset(
    [attr for _label, (attr, _descending) in _SORT_CHOICES] + list(_COLUMN_SORT_ATTRS)
)
"""Every field the list can be sorted on, from the Sort by dropdown or a
click on a column heading."""


@dataclass(frozen=True)
class ListView:
    """The story list's sort and filters, as saved between sessions when
    Preferences' "Remember the story list's sort and filters" is on. The
    search box is not part of it: what someone typed to find one story
    isn't a way they want the list to open."""

    sort_attr: str = "title"
    sort_descending: bool = False
    status: str = "any"
    updated: str = "any"
    length: str = "any"

    def to_json(self) -> str:
        """The view as Preferences saves it."""
        return json.dumps({
            "sort": self.sort_attr,
            "descending": self.sort_descending,
            "status": self.status,
            "updated": self.updated,
            "length": self.length,
        })

    @classmethod
    def from_json(cls, text: object) -> "ListView":
        """The view saved as ``text``. A part that is missing or can't be
        read (a settings file from another version, or edited by hand)
        is left as the list starts without one; so is the whole view
        when ``text`` isn't one at all."""
        try:
            saved = json.loads(str(text or ""))
        except ValueError:
            return cls()
        if not isinstance(saved, dict):
            return cls()

        default = cls()
        sort_attr = saved.get("sort")
        if sort_attr not in _SORTABLE_ATTRS:
            sort_attr = default.sort_attr
        sort_descending = saved.get("descending")
        if not isinstance(sort_descending, bool):
            sort_descending = default.sort_descending

        # Through _position_of and back, so a name no choice has falls
        # back to the first choice's.
        status = _STATUS_FILTERS[_position_of(_STATUS_FILTERS, saved.get("status"))][0]
        updated = _UPDATED_FILTERS[_position_of(_UPDATED_FILTERS, saved.get("updated"))][0]
        length = _LENGTH_FILTERS[_position_of(_LENGTH_FILTERS, saved.get("length"))][0]
        return cls(sort_attr, sort_descending, status, updated, length)


def is_web_address(address: str) -> bool:
    """Whether ``address`` is a whole http or https address: it names a
    site, and holds nothing that is not part of an address (a space, a
    quotation mark, a line break).

    Only ever asked about an address, never used to change one: the
    address a story is stored under is half of what tells it from every
    other story. Never raises, since it is asked while a story's menu is
    being built and an error there would be a menu that never opened."""
    if not isinstance(address, str):
        return False
    if any(character.isspace() or not character.isprintable() or character == '"' for character in address):
        return False
    try:
        parts = urlsplit(address)
        # Reading the port is what finds "example.com:port" out.
        parts.port
        return parts.scheme.lower() in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


# What Windows answers ShellExecute with when no program is set for a
# kind of file (ERROR_NO_ASSOCIATION).
_NO_PROGRAM_FOR_THIS_KIND = 1155


def open_in_default_program(path: Path) -> None:
    """Hand ``path`` to the system, which opens it in the program set for its kind of file: a web browser for HTML, an EPUB reader for an EPUB when there is one (Matt, 2026-12-01: "Can it just not hand the thing to windows? What if I had an epub reader."). On Windows, a kind with no program set gets Windows' own Open with question. Raises ``OSError`` when nothing could be started."""
    if sys.platform.startswith("win"):
        try:
            os.startfile(str(path))  # noqa: S606
        except OSError as exc:
            if getattr(exc, "winerror", None) != _NO_PROGRAM_FOR_THIS_KIND:
                raise
            os.startfile(str(path), "openas")  # noqa: S606
        return
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
        return
    subprocess.Popen(["xdg-open", str(path)])


def story_file_or_say_why(parent: wx.Window, abs_path: str) -> Optional[Path]:
    """The story's file at ``abs_path`` when it is on disk; otherwise None, after a box in front of ``parent`` saying why. The story list and Find in stories ask this before opening a story."""
    if not abs_path:
        wx.MessageBox(
            "This entry has no file path on record (index-only).",
            BOX_TITLE, wx.OK | wx.ICON_WARNING, parent,
        )
        return None
    path = Path(abs_path)
    if not path.exists():
        wx.MessageBox(
            f"The file is no longer on disk:\n\n{path}\n\n"
            "Library > Rescan Library Folders takes it off the list.",
            BOX_TITLE, wx.OK | wx.ICON_WARNING, parent,
        )
        return None
    return path


def open_story_in_reader(main, path: Path, *, url: str, title: str, author: str, reply: Callable[[str], None]):
    """Open the story file ``path`` on the main window's Reader tab, with the title and author the story list has for it. Returns the reader's tab, or None after saying why it couldn't be opened (``reply`` for a kind of file the reader doesn't open; the main window says the rest)."""
    # The library lists only kinds the reader opens, so this answers
    # only a file whose name the list doesn't expect.
    if path.suffix.lower() not in READER_SUFFIXES:
        reply(
            f"The reader opens EPUB books, web pages and text files; "
            f"this is a {path.suffix or 'file without a type'}."
        )
        return None
    return main._open_reader_for_file(str(path), url=url, title=title, author=author)


def show_in_file_manager(path: Path) -> "Optional[subprocess.Popen]":
    """Ask the system's file manager for the folder ``path`` is in, with
    the file itself picked out where it can be asked for that. Raises
    ``OSError`` when the program that asks cannot be started.

    Hands back the program that was started where what it answers on
    ending says whether the folder opened, and None on Windows: Explorer
    started this way answers 1 whether or not it opened anything.
    """
    if sys.platform.startswith("win"):
        # Explorer wants the path in quotation marks straight after
        # "/select," and inside the same argument, which is not how an
        # argument list is quoted, so the command is given as one string.
        # A file name cannot hold a quotation mark on Windows. Tried on a
        # Windows machine with a comma, an ampersand, a percent sign and
        # brackets in the name: the folder opened with the file picked
        # out each time (tools/visual_walk.py, the folder probe).
        subprocess.Popen(f'explorer /select,"{path}"')
        return None
    if sys.platform == "darwin":
        return subprocess.Popen(["open", "-R", str(path)])
    return subprocess.Popen(["xdg-open", str(path.parent)])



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

    The main window's central view. Cross-window actions go through
    ``main_frame`` (``_open_reader_for_file``, ``_begin_update_for_path``,
    ``_global_busy``). ``on_close``, when given, adds a Close button wired
    to it: :class:`LibraryBrowserFrame`, the window the tests put the
    panel in, passes its own ``Close``; the main window passes nothing
    (there's nothing to close)."""

    def __init__(self, parent, main_frame, prefs, *, on_close=None):
        super().__init__(parent)
        self._main = main_frame
        self._prefs = prefs
        self._on_close = on_close         # callable → adds a Close button
        self._rows: list[_Row] = []       # everything loaded from the index
        self._visible: list[_Row] = []    # current filtered view (parallel to list rows)
        self._adult_hidden = 0            # count hidden by the adult filter, for the status line
        self._adult_that_would_match = 0  # of those, how many the search and filters let through
        # What the Show adult tick box says, for ``hides_adult``: kept
        # wherever the tick is set or read.
        self._adult_shown = False
        self._sort_attr = "title"         # current sort field (row attribute)
        self._sort_desc = False
        # Pending debounce timers (wx.CallLater) for background refreshes
        # and search-as-you-type; None when nothing is scheduled.
        self._refresh_later = None
        self._filter_later = None
        # Whether the scheduled refresh keeps the list in the order it is
        # in (see refresh_soon).
        self._refresh_keeps_order = False
        # Summaries read from the files of stories indexed before
        # summaries were kept, as the Summary box shows them, by story;
        # and the timer that reads the next one once the cursor rests.
        self._summaries_read: dict[StoryKey, str] = {}
        self._summary_read_later = None
        # What the last read of a story's file said when it failed (the
        # file gone, or unreadable), shown while it is read again.
        self._summary_read_failures: dict[StoryKey, str] = {}
        # The search text, the Show adult tick and the other filters at
        # the last filter pass. When none has changed and the story the
        # cursor was on has gone, the cursor goes to its neighbour instead
        # of the top.
        self._last_filter: Optional[tuple[str, bool, StoryFilter]] = None
        # One re-export and one rescan at a time. Each runs on a worker
        # thread, and a story's menu can ask for another while the
        # buttons that used to be the only way in are greyed.
        self._reexport_running = False
        self._note_removal = NoteRemovalFlow(self)
        self._rescan_running = False
        # A story's menu is open. A second request while it is cannot
        # open another on top of it.
        self._story_menu_open = False
        self._own_window_id = self.GetId()
        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)
        self._build_ui()
        self._restore_saved_view()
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

        # The filters, a row of their own under the search. Each label is
        # made just before its dropdown, which Windows names it after.
        # Every letter of "Status" is an access key already in the main
        # window (the status pane has Alt+T), hence Alt+Y. A row that
        # wraps: with larger system text the three don't fit across the
        # window, and a dropdown squeezed narrower than its choices cuts
        # them off, so the last of them goes on to a line of its own.
        filters = wx.WrapSizer(wx.HORIZONTAL)
        self.status_filter_ctrl = self._add_filter(
            filters, "Stor&y status:", "Story status filter", _STATUS_FILTERS,
            "Show only stories that are complete, in progress or abandoned. "
            "Any status shows them all.",
        )
        self.updated_filter_ctrl = self._add_filter(
            filters, "U&pdated:", "Updated filter", _UPDATED_FILTERS,
            "Show only stories that updated on their site within this "
            "time. A story whose file gives no update date is left out "
            "until this is back on Any time.",
        )
        self.length_filter_ctrl = self._add_filter(
            filters, "Len&gth:", "Length filter", _LENGTH_FILTERS,
            "Show only stories of this many words. A story whose word "
            "count isn't known yet is left out until this is back on Any "
            "length; Library > Rescan Library Folders reads the counts.",
        )
        sizer.Add(filters, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        sizer.AddSpacer(4)

        # Story list.
        self.list_ctrl = wx.ListCtrl(
            self, style=wx.LC_REPORT | wx.LC_SINGLE_SEL,
        )
        self.list_ctrl.SetName("Library stories")
        set_help(
            self.list_ctrl,
            "Every story the last scan indexed. Arrow through the list to "
            "see each story's summary and details below; press Enter to open "
            "the selected story in the reader, Shift+Enter to open it in the "
            "program your computer uses for its kind of file, or Alt+Enter "
            "to hear its summary. For everything else that can be "
            "done to a story, right-click it, press Shift+F10 or the "
            "Applications key on it, or use the Story Actions button. "
            "Delete on a story asks whether to delete it.",
        )
        for col, (heading, width) in enumerate(_COLUMNS):
            self.list_ctrl.InsertColumn(col, heading, width=width)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_select)
        # FOCUSED fires on arrow-key movement even when selection state
        # doesn't visibly change, so the Summary and Details boxes track
        # the NVDA cursor.
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_FOCUSED, self._on_select)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_DESELECTED, self._on_deselect)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_activate)
        self.list_ctrl.Bind(wx.EVT_LIST_COL_CLICK, self._on_col_click)
        # A story's own menu. The mouse and the keyboard ask for it
        # through different events: see the two handlers.
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_RIGHT_CLICK, self._on_item_right_click)
        self.list_ctrl.Bind(wx.EVT_CONTEXT_MENU, self._on_context_menu)
        # Delete on a story. Bound here and not given to a menu item as
        # its shortcut: a menu's shortcut is acted on before the control
        # with the focus sees the key, so Delete would stop deleting a
        # letter in the Search box. The key event and not the list's own
        # (EVT_LIST_KEY_DOWN), which names the key and nothing held with
        # it. Asking the keyboard at that point (wx.GetKeyState) is too
        # late: it answers for the moment it is asked, and Shift can be
        # up again by then.
        self.list_ctrl.Bind(wx.EVT_KEY_DOWN, self._on_list_key)
        # Alt+Enter and Shift+Enter on a story. Taken from the key hook,
        # which every platform sends before the key itself, because on
        # Windows Enter with Shift held never reaches the list: see
        # _on_list_key_hook.
        self.list_ctrl.Bind(wx.EVT_CHAR_HOOK, self._on_list_key_hook)
        # See LIST_ROWS_KEPT. The heading is counted as one more row.
        row_height = self.list_ctrl.GetCharHeight() + self.FromDIP(ROW_PADDING_PX)
        self.list_ctrl.SetMinSize(wx.Size(-1, (LIST_ROWS_KEPT + 1) * row_height))
        sizer.Add(self.list_ctrl, 3, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        self.count_ctrl = wx.StaticText(self, label="")
        sizer.Add(self.count_ctrl, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)

        # The story's summary and its details, side by side under the
        # list, each in a read-only box: the record in full one Tab away
        # from the list, as the search tabs have it. Side by side, so the
        # list keeps the height it had with the Details box alone. Summary
        # first, for Tab and for reading left to right. Each label is made
        # just before its box: a label's access key goes to the control
        # made after it.
        boxes = wx.BoxSizer(wx.HORIZONTAL)
        summary_column = wx.BoxSizer(wx.VERTICAL)
        # Alt+U, as the search tabs' Summary box has it. U is free here
        # and on the menu bar.
        summary_column.Add(wx.StaticText(self, label="S&ummary:"), 0, wx.BOTTOM, 4)
        self.summary_ctrl = wx.TextCtrl(
            self, style=wx.TE_MULTILINE | wx.TE_READONLY,
        )
        self.summary_ctrl.SetName("Story summary")
        set_help(
            self.summary_ctrl,
            "The summary of the story highlighted in the list above, from "
            "its file. Alt+Enter in the list says it without leaving the list.",
        )
        summary_column.Add(self.summary_ctrl, 1, wx.EXPAND)
        boxes.Add(summary_column, 1, wx.EXPAND | wx.RIGHT, 8)

        details_column = wx.BoxSizer(wx.VERTICAL)
        details_column.Add(wx.StaticText(self, label="&Details:"), 0, wx.BOTTOM, 4)
        self.details_ctrl = wx.TextCtrl(
            self, style=wx.TE_MULTILINE | wx.TE_READONLY,
        )
        # See DETAILS_LINES_SHOWN. Counted in lines of text, not pixels,
        # so it holds at any text size. The box's own frame and inner
        # margin come out of its height as well: without them Windows
        # cut the last of the lines through. wx says what they take for
        # a box one line tall, which is all it will say; for a taller
        # box it hands the height of the text straight back.
        line_height = self.details_ctrl.GetCharHeight()
        frame_height = max(
            self.details_ctrl.GetSizeFromTextSize(-1, line_height).height - line_height,
            0,
        )
        self.details_ctrl.SetMinSize(
            wx.Size(-1, DETAILS_LINES_SHOWN * line_height + frame_height)
        )
        self.details_ctrl.SetName("Story details")
        set_help(
            self.details_ctrl,
            "Full details of the story highlighted in the list above — "
            "title, author, fandom, word and chapter counts, format, "
            "library, adult, status (complete, abandoned or in progress), the dates it was added "
            "and last updated, file path, and source link.",
        )
        details_column.Add(self.details_ctrl, 1, wx.EXPAND)
        boxes.Add(details_column, 1, wx.EXPAND)
        sizer.Add(boxes, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)

        # One button for everything that can be done to the selected
        # story. It opens the story's own menu, the one a right click or
        # Shift+F10 on the story opens, so someone using a mouse who has
        # not tried a right click, and someone tabbing through the
        # window, both come across it. Seven buttons stood here, one for
        # each action: seven stops for the Tab key after the list, and
        # four access keys each claimed twice in this window.
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        # Alt+N: no other control and no menu in the main window claims N.
        self.actions_btn = wx.Button(self, label="Story Actio&ns")
        self.actions_btn.Bind(wx.EVT_BUTTON, self._on_story_actions)
        set_help(
            self.actions_btn,
            "Open the menu of what can be done to the selected story: read "
            "it, check it for updates, re-export it, open its folder or its "
            "page on the site, copy its path or link, mark it adult or "
            "abandoned, delete it. The same menu opens when you right-click "
            "a story, or press Shift+F10 or the Applications key on it.",
        )
        buttons.Add(self.actions_btn, 0, wx.RIGHT, 6)

        # Close only exists when a host asked for it (the standalone
        # window). The embedded main-window view has nothing to close.
        if self._on_close is not None:
            close_btn = wx.Button(self, id=wx.ID_CLOSE, label="&Close")
            close_btn.Bind(wx.EVT_BUTTON, lambda e: self._on_close())
            set_help(close_btn, "Close this window (Escape).")
            buttons.Add(close_btn, 0)
        sizer.Add(buttons, 0, wx.EXPAND | wx.ALL, 8)

        self.SetSizer(sizer)
        self._enable_actions(False)

    def _add_filter(
        self, row: wx.Sizer, label: str, name: str, choices: tuple, help_text: str,
    ) -> wx.Choice:
        """Add one filter dropdown and its label to ``row``, on its first
        choice, and return the dropdown. The two go in as one, so a row
        that wraps never leaves a label at the end of one line and its
        dropdown at the start of the next."""
        pair = wx.BoxSizer(wx.HORIZONTAL)
        pair.Add(
            wx.StaticText(self, label=label),
            0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6,
        )
        choice = wx.Choice(self, choices=[choice_label for _name, choice_label, _value in choices])
        choice.SetSelection(0)
        choice.SetName(name)
        set_help(choice, help_text)
        choice.Bind(wx.EVT_CHOICE, self._on_filter_choice)
        pair.Add(choice, 0, wx.ALIGN_CENTER_VERTICAL)
        # The gap to the next pair on the line, and a little under each
        # line for when the row wraps; with the row's own margin that
        # makes the 8 pixels the other rows have under them.
        pair.AddSpacer(12)
        row.Add(pair, 0, wx.ALIGN_CENTER_VERTICAL | wx.BOTTOM, 4)
        return choice

    # ── Remembering the sort and filters ───────────────────────

    def _current_view(self) -> ListView:
        """The sort and filters the list has now, as Preferences saves them."""
        status = _STATUS_FILTERS[_position_of_selection(self.status_filter_ctrl, _STATUS_FILTERS)][0]
        updated = _UPDATED_FILTERS[_position_of_selection(self.updated_filter_ctrl, _UPDATED_FILTERS)][0]
        length = _LENGTH_FILTERS[_position_of_selection(self.length_filter_ctrl, _LENGTH_FILTERS)][0]
        return ListView(self._sort_attr, self._sort_desc, status, updated, length)

    def _show_view(self, view: ListView, show_adult: bool) -> None:
        """Set the sort, the filters and the Show adult tick, and the
        dropdowns to match. The list itself is redrawn by the caller."""
        self._sort_attr = view.sort_attr
        self._sort_desc = view.sort_descending
        self.sort_ctrl.SetSelection(_sort_choice_position(view.sort_attr, view.sort_descending))
        self.status_filter_ctrl.SetSelection(_position_of(_STATUS_FILTERS, view.status))
        self.updated_filter_ctrl.SetSelection(_position_of(_UPDATED_FILTERS, view.updated))
        self.length_filter_ctrl.SetSelection(_position_of(_LENGTH_FILTERS, view.length))
        self.adult_chk.SetValue(show_adult)
        # For ``hides_adult``, which can't read the tick box itself.
        self._adult_shown = show_adult

    def _restore_saved_view(self) -> None:
        """Start the list with the sort and filters it was left with, and
        the Show adult tick, each only when Preferences says to remember
        it. Adult stories start hidden unless that is remembered."""
        view = ListView()
        if self._prefs.get_bool(_prefs.KEY_LIBRARY_REMEMBER_LIST_VIEW, False):
            view = ListView.from_json(self._prefs.get(_prefs.KEY_LIBRARY_LIST_VIEW, ""))
        show_adult = False
        if self._prefs.get_bool(_prefs.KEY_LIBRARY_REMEMBER_SHOW_ADULT, False):
            show_adult = self._prefs.get_bool(_prefs.KEY_LIBRARY_LIST_SHOW_ADULT, False)
        self._show_view(view, show_adult)

    def remember_view(self) -> None:
        """Save the sort and filters, and the Show adult tick, each when
        Preferences says to remember it. Called on every change to them,
        and by the main window after Preferences' OK, so turning
        remembering on keeps the list as it is now."""
        if self._prefs.get_bool(_prefs.KEY_LIBRARY_REMEMBER_LIST_VIEW, False):
            self._prefs.set(_prefs.KEY_LIBRARY_LIST_VIEW, self._current_view().to_json())
        if self._prefs.get_bool(_prefs.KEY_LIBRARY_REMEMBER_SHOW_ADULT, False):
            self._prefs.set_bool(_prefs.KEY_LIBRARY_LIST_SHOW_ADULT, self.adult_chk.GetValue())

    def reset_view(self) -> None:
        """Put the list back as it first comes: sorted by title, no
        search, every filter on its first choice, adult stories hidden.
        What was saved for the next start is reset too, so it opens the
        same way whether or not remembering is on."""
        self.search_ctrl.ChangeValue("")
        later, self._filter_later = self._filter_later, None
        if later is not None:
            later.Stop()
        self._show_view(ListView(), False)
        self._prefs.set(_prefs.KEY_LIBRARY_LIST_VIEW, ListView().to_json())
        self._prefs.set_bool(_prefs.KEY_LIBRARY_LIST_SHOW_ADULT, False)
        self._resort()

    # ── Data loading / filtering ───────────────────────────────

    def reload(self, *, keep_order: bool = False) -> None:
        """(Re)load rows from the on-disk index and refresh the view.

        Public so a host can refresh the list after an external change —
        e.g. the main window re-reading it once a download has been
        auto-indexed.

        ``keep_order`` leaves the stories in the order the list has them,
        instead of sorting them again, for a reload while a library update
        is still running (see ``refresh_soon``)."""
        from .index import LibraryIndex
        from .story_status import story_status
        from .template import story_is_adult

        previous_rows = self._rows
        self._rows = []
        try:
            idx = LibraryIndex.load()
        except Exception as exc:  # index missing/corrupt — surface, don't crash
            logger.debug("library index load failed", exc_info=True)
            self._set_details(f"Could not load the library index: {exc}")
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
                fandoms = entry.get("fandoms") or []
                rel = entry.get("relpath") or ""
                override = entry.get("adult")
                # The story's own mark (True/False) wins over the site and
                # folder; Find in stories goes by the same rule.
                is_adult = story_is_adult(entry, root_is_adult)
                status = story_status(entry)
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
                    word_count=_word_count_on_record(entry),
                    file_gives_no_word_count=(
                        "word_count" in entry and entry["word_count"] is None
                    ),
                    chapter_count=_count_on_record(entry, "chapter_count"),
                    summary=_summary_on_record(entry),
                    status=str(status),
                    status_word=status.word,
                ))
        if keep_order:
            self._keep_order_of(previous_rows)
        else:
            self._apply_sort()
        self._apply_filter()

    def _keep_order_of(self, previous_rows: list[_Row]) -> None:
        """Put the stories in the order ``previous_rows`` had them. A
        story that was not among them goes after the rest, in the order
        of the sort chosen."""
        place = {self._story_key(row): index for index, row in enumerate(previous_rows)}
        known = [row for row in self._rows if self._story_key(row) in place]
        known.sort(key=lambda row: place[self._story_key(row)])
        new = [row for row in self._rows if self._story_key(row) not in place]
        self._rows = known + self._sorted(new)

    # ── Deferred refreshes ─────────────────────────────────────

    def refresh_soon(self, *, keep_order: bool = False) -> None:
        """Reload from the index shortly, coalescing bursts of requests.

        The main window calls this when a download has been indexed and
        when a library job (an import or an update) finishes. Several
        such requests inside :data:`REFRESH_DEBOUNCE_MS` produce one
        :meth:`reload`.

        ``keep_order`` is for a story a running library update has just
        saved: its new chapters, word count and date show at once, and
        the list keeps its order until the update ends. Sorted by date,
        the story would otherwise jump to the top of the list, and the
        screen reader would read out the row under the cursor again, once
        for every story the update saves. A request without it, among
        those that are coalesced, has the list sorted again."""
        pending = self._refresh_later is not None and self._refresh_later.IsRunning()
        self._refresh_keeps_order = keep_order and (self._refresh_keeps_order or not pending)
        self._refresh_later = self._schedule(
            self._refresh_later, REFRESH_DEBOUNCE_MS, self._run_pending_refresh,
        )

    def flush_pending_refresh(self) -> bool:
        """Run a scheduled refresh now. Returns whether one was pending."""
        later, self._refresh_later = self._refresh_later, None
        keep_order, self._refresh_keeps_order = self._refresh_keeps_order, False
        if later is None or not later.IsRunning():
            return False
        later.Stop()
        self.reload(keep_order=keep_order)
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
        keep_order, self._refresh_keeps_order = self._refresh_keeps_order, False
        if not self:
            return
        self.reload(keep_order=keep_order)

    def _run_pending_filter(self) -> None:
        self._filter_later = None
        if not self:
            return
        self._apply_filter()

    def _on_destroy(self, event: wx.Event) -> None:
        if is_own_destroy(self._own_window_id, event):
            for later in (self._refresh_later, self._filter_later, self._summary_read_later):
                if later is not None:
                    later.Stop()
            self._refresh_later = self._filter_later = self._summary_read_later = None
        event.Skip()

    def _apply_sort(self) -> None:
        """Sort ``self._rows`` by the current field/direction. Strings
        compare case-insensitively; the ISO ``added_at`` stamps compare
        lexicographically (which is chronological); rows missing the
        stamp (indexed before it existed) sort after dated rows under
        "newest first". Title breaks ties so equal keys stay stable and
        predictable."""
        self._rows = self._sorted(self._rows)

    def _sorted(self, rows: list[_Row]) -> list[_Row]:
        """``rows`` in the order of the sort chosen (see ``_apply_sort``)."""
        attr = self._sort_attr

        def key(row: _Row):
            value = getattr(row, attr, "") or ""
            return (str(value).lower(), row.title.lower(), row.author.lower())

        return sorted(rows, key=key, reverse=self._sort_desc)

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
        self.remember_view()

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
        self.remember_view()

    def _configured_adult_root(self) -> Optional[Path]:
        raw = (self._prefs.get(_prefs.KEY_LIBRARY_ADULT_PATH, "") or "").strip()
        if not raw:
            return None
        try:
            return Path(raw).expanduser().resolve()
        except OSError:
            return None

    def _story_filter(self) -> StoryFilter:
        """What the Story status, Updated and Length filters let through today."""
        return StoryFilter.from_choices(
            self.status_filter_ctrl.GetSelection(),
            self.updated_filter_ctrl.GetSelection(),
            self.length_filter_ctrl.GetSelection(),
            date.today(),
        )

    def _apply_filter(self) -> None:
        query = (self.search_ctrl.GetValue() or "").strip().lower()
        show_adult = self.adult_chk.GetValue()
        story_filter = self._story_filter()
        self._adult_shown = show_adult

        def matches_all_but_adult(row: _Row) -> bool:
            if not story_filter.passes(row):
                return False
            if not query:
                return True
            return (
                query in row.title.lower()
                or query in row.author.lower()
                or query in row.fandom.lower()
            )

        def matches(row: _Row) -> bool:
            if row.is_adult and not show_adult:
                return False
            return matches_all_but_adult(row)

        self._adult_hidden = sum(
            1 for r in self._rows if r.is_adult and not show_adult
        )
        # The adult stories that ticking Show adult would bring into the
        # list as it is searched and filtered now.
        self._adult_that_would_match = sum(
            1 for r in self._rows
            if r.is_adult and not show_adult and matches_all_but_adult(r)
        )
        # What the list shows right now, and which row the user is on,
        # captured before either changes.
        previous = self._visible
        previous_index = self.list_ctrl.GetFirstSelected()
        on_a_row = 0 <= previous_index < len(previous)
        keep = self._story_key(previous[previous_index]) if on_a_row else None
        filter_now = (query, show_adult, story_filter)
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
            self._set_summary_box("")
            if not self._rows:
                self._set_details(
                    "The library is empty. Set a library folder in "
                    f"{LIBRARY_FOLDER_MENU_PATH} and use {IMPORT_EXISTING_FOLDER} "
                    "on the Library menu, or add a story with File > Add Story."
                )
            else:
                self._set_details(self._nothing_matches_text())

    @staticmethod
    def _cells(row: _Row) -> tuple[str, ...]:
        """Column texts for ``row``, in ``_COLUMNS`` order."""
        return (
            row.title,
            row.author,
            row.fandom,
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
        self._describe(self._visible[target])

    def _nothing_matches_text(self) -> str:
        """What the Details box says when the library has stories and the
        search and filters leave none of them: which of those is narrowing
        the list, and how many adult stories Show adult would bring in,
        when it would bring in any."""
        narrowing = []
        if (self.search_ctrl.GetValue() or "").strip():
            narrowing.append("the search")
        for name, ctrl in (
            ("Story status", self.status_filter_ctrl),
            ("Updated", self.updated_filter_ctrl),
            ("Length", self.length_filter_ctrl),
        ):
            if ctrl.GetSelection() > 0:
                narrowing.append(f"the {name} filter")

        if narrowing:
            text = f"No stories match {_and_list(narrowing)}."
        else:
            text = "No stories match the current filter."
        adult = self._adult_that_would_match
        if adult:
            text += f" {adult} adult stor{'y' if adult == 1 else 'ies'} would, with Show adult ticked."
        return text

    def _filters_on(self) -> list[str]:
        """The filters that are narrowing the list, in words, for the
        line under it ("complete", "updated in the last month")."""
        described = []
        status_position = _position_of_selection(self.status_filter_ctrl, _STATUS_FILTERS)
        if status_position > 0:
            described.append(_STATUS_FILTERS[status_position][1].lower())
        updated_position = _position_of_selection(self.updated_filter_ctrl, _UPDATED_FILTERS)
        if updated_position > 0:
            described.append("updated " + _UPDATED_FILTERS[updated_position][1].lower())
        length_position = _position_of_selection(self.length_filter_ctrl, _LENGTH_FILTERS)
        if length_position > 0:
            described.append(_LENGTH_FILTERS[length_position][1].lower())
        return described

    def _update_count(self) -> None:
        total = len(self._rows)
        shown = len(self._visible)
        msg = f"Showing {shown} of {total} stor{'y' if total == 1 else 'ies'}"
        filters_on = self._filters_on()
        if filters_on:
            msg += f", only {', '.join(filters_on)}"
        if self._adult_hidden:
            msg += f" ({self._adult_hidden} adult hidden — tick Show adult to include)"
        self.count_ctrl.SetLabel(msg)

    # ── Selection / summary ────────────────────────────────────

    def _selected_row(self) -> Optional[_Row]:
        i = self.list_ctrl.GetFirstSelected()
        if 0 <= i < len(self._visible):
            return self._visible[i]
        return None

    def _index_for_actions(self) -> int:
        """The row a key press or the Story Actions button is about, or
        -1 when there is none: the row with the focus, which is where a
        screen reader is and the one the Details box describes, and
        failing that the selected row.

        The two can be on different rows: a click on blank space takes
        the selection off every story and leaves the focus where it was,
        on Windows' own list and on the generic one alike."""
        for index in (self.list_ctrl.GetFocusedItem(), self.list_ctrl.GetFirstSelected()):
            if 0 <= index < len(self._visible):
                return index
        return -1

    def _on_select(self, event: wx.Event) -> None:
        i = event.GetIndex()
        if 0 <= i < len(self._visible):
            self._describe(self._visible[i])
            self._enable_actions(True)
        event.Skip()

    def _on_deselect(self, event: wx.Event) -> None:
        # With nothing selected the button is still about the focused
        # story, as Shift+F10 and Delete are.
        self._enable_actions(self._index_for_actions() >= 0)
        event.Skip()

    def _on_activate(self, event: wx.ListEvent) -> None:
        # Enter / double-click on a row reads it — the natural default.
        # The row is the one the event names. A story the reader cannot
        # open gets the reader's own explanation rather than some other
        # action standing in for it.
        index = event.GetIndex()
        if 0 <= index < len(self._visible):
            self._open_story(self._visible[index])

    def _describe(self, row: _Row) -> None:
        """Show ``row``'s summary and details in the boxes under the list."""
        self._update_summary_box(row)
        self._update_details(row)

    # The Summary box

    def _summary_shown_for(self, row: _Row) -> Optional[str]:
        """What the Summary box shows for ``row``: its summary, or a line
        in brackets saying why there is none. None while the summary is
        neither on record nor read from the story's file yet."""
        if row.summary is not None:
            return row.summary or NO_SUMMARY
        return self._summaries_read.get(self._story_key(row))

    def _update_summary_box(self, row: _Row) -> None:
        shown = self._summary_shown_for(row)
        if shown is None:
            # A read that failed is tried again whenever the story is
            # described, and what it said stays in the box meanwhile. Put
            # back to "Reading" at every refresh of the list, the box
            # changed twice for each story an update saved, and each
            # change moves a screen reader's place in it.
            shown = self._summary_read_failures.get(self._story_key(row), READING_SUMMARY)
            self._read_summary_soon()
        self._set_summary_box(shown)

    def _set_summary_box(self, text: str) -> None:
        # Only rewrite what changed, as for the Details box: a rewrite is
        # a value-change event to the screen reader, and it puts the
        # caret back at the start of a box someone may be reading.
        if self.summary_ctrl.GetValue() != text:
            self.summary_ctrl.SetValue(text)

    @staticmethod
    def _read_summary(path: str) -> tuple[str, bool]:
        """Read a story's summary from its file at ``path``. Returns what
        the Summary box shows, and whether that is the file's own answer,
        to keep, rather than a failure to read it, to try again next
        time. Runs on any thread."""
        from ..updater import extract_summary

        if not path:
            return NO_FILE_FOR_SUMMARY, False
        try:
            summary = extract_summary(Path(path))
        except FileNotFoundError:
            return NO_FILE_FOR_SUMMARY, False
        except Exception as exc:  # noqa: BLE001 - said in the box, never raised
            logger.debug("summary read failed for %s", path, exc_info=True)
            reason = getattr(exc, "strerror", None) or str(exc) or type(exc).__name__
            return f"(Could not read the story's file: {reason})", False
        return (summary or NO_SUMMARY), True

    def _read_summary_soon(self) -> None:
        """Read the summary of the story under the cursor from its file
        once the cursor has rested on it (``SUMMARY_READ_DELAY_MS``)."""
        self._summary_read_later = self._schedule(
            self._summary_read_later, SUMMARY_READ_DELAY_MS, self._read_summary_under_cursor,
        )

    def _read_summary_under_cursor(self) -> None:
        self._summary_read_later = None
        if not self:
            return
        index = self._index_for_actions()
        if index < 0:
            return
        row = self._visible[index]
        if self._summary_shown_for(row) is not None:
            return
        story = self._story_key(row)
        path = row.abs_path

        def worker() -> None:
            shown, keep = self._read_summary(path)
            wx.CallAfter(self._summary_read, story, shown, keep)

        threading.Thread(target=worker, name="ficary-story-summary", daemon=True).start()

    def _summary_read(self, story: StoryKey, shown: str, keep: bool) -> None:
        """A summary has been read from a story's file: shown, if the
        cursor is still on that story."""
        if not self:
            return
        self._remember_summary_read(story, shown, keep)
        index = self._index_for_actions()
        if index >= 0 and self._story_key(self._visible[index]) == story:
            self._set_summary_box(shown)

    def _remember_summary_read(self, story: StoryKey, shown: str, keep: bool) -> None:
        """Keep what a read of a story's file gave: the file's own answer
        for good, or what a failed read said, to show while it is tried
        again."""
        if keep:
            self._summaries_read[story] = shown
            self._summary_read_failures.pop(story, None)
            return
        self._summary_read_failures[story] = shown

    def _speak_summary(self, row: _Row) -> None:
        """Have the screen reader say ``row``'s summary, read from its file
        first when it is not on record and has not been read yet. Asked
        for by a key press, so the read is not put off."""
        shown = self._summary_shown_for(row)
        if shown is None:
            shown, keep = self._read_summary(row.abs_path)
            self._remember_summary_read(self._story_key(row), shown, keep)
        index = self._index_for_actions()
        if index >= 0 and self._visible[index] is row:
            self._set_summary_box(shown)
        say = getattr(self._main, "_announce_now", None)
        if callable(say):
            say(shown)

    # The Details box

    def _update_details(self, row: _Row) -> None:
        text = self._details_text(row)
        # Only rewrite what changed. Arrowing through the list raises both
        # the focused and the selected event for one row, and the update
        # after a background reload lands on the row the user is already
        # reading; a rewrite is a value-change event to the screen reader
        # either way.
        if self.details_ctrl.GetValue() != text:
            self._set_details(text)

    @staticmethod
    def _details_text(row: _Row) -> str:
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
        if row.word_count is not None:
            words = f"{row.word_count:,}"
        elif row.file_gives_no_word_count:
            words = "(the story's file does not say)"
        else:
            words = "(not read yet; Library > Rescan Library Folders reads it from the story's file)"
        # DETAILS_LINES is how many lines this makes.
        return "\n".join([
            f"Title: {row.title}",
            f"Author: {row.author or '(unknown)'}",
            f"Fandom: {row.fandom or '(none)'}",
            f"Words: {words}",
            f"Chapters: {'(unknown)' if row.chapter_count is None else f'{row.chapter_count:,}'}",
            f"Format: {row.fmt or '(unknown)'}",
            f"Library: {row.library_label}",
            f"Adult: {adult_state}",
            f"Status: {row.status or '(unknown)'}",
            f"Added: {_added_display(row.added_at) or '(unknown)'}",
            f"Story updated: {_added_display(row.story_updated) or '(unknown)'}",
            f"File: {row.abs_path or '(missing path)'}",
            f"Source: {row.url}",
        ])

    def _set_details(self, text: str) -> None:
        self.details_ctrl.SetValue(text)

    def _enable_actions(self, enabled: bool) -> None:
        """Whether there is a story for Story Actions to act on."""
        self.actions_btn.Enable(enabled)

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
        last. Re-export needs a book whose chapters it can read back, so
        a plain-text story isn't offered it."""
        suffix = Path(row.abs_path).suffix.lower()
        opens_in_reader = suffix in READER_SUFFIXES
        can_reexport = suffix in REEXPORT_SUFFIXES
        # A story saved before Ficary kept one address per story can be
        # stored under something that is not a web address.
        has_web_address = is_web_address(row.url)
        actions: list[Optional[StoryAction]] = []
        if opens_in_reader:
            actions.append(StoryAction("open", "&Open in Reader", self._open_story))
        # The keys shown in this menu are there so it is where they can
        # be found. A popup menu's keys work only while it is open, so
        # the list's own key hook is what answers them (_on_list_key_hook).
        actions.append(StoryAction("summary", "Speak &Summary\tAlt+Enter", self._speak_summary))
        actions.append(StoryAction("update", "Check for &Updates", self._update_story))
        actions.append(StoryAction("fresh_copy", "Update with Fres&h Copy", self._update_story_with_fresh_copy))
        if can_reexport:
            still_exporting = (
                "Another story is still being re-exported. Try again when it has finished."
                if self._reexport_running else ""
            )
            actions.append(StoryAction(
                "reexport", "Re-&export...", self._reexport_story,
                unavailable=still_exporting,
            ))
            # Same formats as re-export: a book whose chapters can be read
            # back. Removing author's notes after the fact reads them,
            # runs the AI over them, and writes the book again in place.
            actions.append(StoryAction(
                "strip_notes", "Remove Author's Notes with A&I...",
                self._note_removal.start,
                unavailable=self._note_removal.busy_message(),
            ))
        actions.append(None)
        actions.append(StoryAction("open_folder", "Open Containing &Folder", self._open_story_folder))
        actions.append(StoryAction("open_default", "Open in Default Progra&m\tShift+Enter", self._open_story_in_default_program))
        if has_web_address:
            actions.append(StoryAction("open_page", "Open Story Page in Bro&wser", self._open_story_page))
            if site_of(row.url) is not None:
                actions.append(StoryAction("favourites", "Author's Fa&vourites...", self._show_authors_favourites))
        actions.append(None)
        actions.append(StoryAction("copy_path", "Copy &Path", self._copy_story_path))
        if has_web_address:
            actions.append(StoryAction("copy_link", "Copy Story &Link", self._copy_story_link))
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
            self._reply("That story is no longer in the library, so nothing was done.")
            return False
        for action in self._story_actions(row):
            if action is None or action.key != action_key:
                continue
            if action.unavailable:
                self._reply(action.unavailable)
                return False
            action.run(row)
            return True
        self._reply("That can no longer be done to this story, so nothing was done.")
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
        index = self._index_for_actions()
        if index < 0:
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

    def _on_story_actions(self, event: wx.Event) -> None:
        """The Story Actions button: open the menu of the story the
        cursor is on (see ``_index_for_actions``), under the button."""
        index = self._index_for_actions()
        if index < 0:
            return
        self._put_cursor_on(index)
        row = self._visible[index]
        button = self.actions_btn.GetScreenRect()
        # The menu belongs to the list, so its place is given in the
        # list's own coordinates.
        under_the_button = self.list_ctrl.ScreenToClient(
            wx.Point(button.x, button.y + button.height),
        )
        self._show_story_menu(row, under_the_button)

    def _on_list_key_hook(self, event: wx.KeyEvent) -> None:
        """Alt+Enter says the story's summary (Matt, 2026-12-04: "an easy
        way to read summaries of stories in your library while browsing
        through"); it is Windows' key for an item's properties, the
        nearest there is to "tell me more about this one". Shift+Enter
        opens the story in the program the system has for its kind of
        file, as the menu's Open in Default Program does (Matt, the same
        day: "should we have shift+enter or something like that as a
        hotkey to open books in the default program?"). Enter alone opens
        the story in the reader, and is the list's own. Every other key
        goes on to the list, Enter with other keys held among them.

        Taken here, before the key is sent, and not with Delete in
        _on_list_key. On Windows the list keeps Enter for itself only
        when nothing is held with it (wxListCtrl's
        MSWShouldPreProcessMessage). With Shift held, the key went to the
        window's dialog keys instead, which took it and did nothing with
        it, so Shift+Enter did nothing at all: found pressing the keys
        for real on the Windows checks, 2026-12-04. Alt+Enter got through
        only because Windows sends it as another kind of message.

        A held key would say the summary again and again behind itself
        (the screen reader is asked to finish what it is saying first),
        or open the story again and again. Where wx marks a key that is
        held (KEY_REPEATS_ARE_MARKED), the repeats do nothing."""
        key = event.GetKeyCode()
        held = event.GetModifiers()
        is_enter = key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER)
        if not is_enter or held not in (wx.MOD_ALT, wx.MOD_SHIFT):
            event.Skip()
            return
        if KEY_REPEATS_ARE_MARKED and event.IsAutoRepeat():
            return
        index = self._index_for_actions()
        if index < 0:
            return
        story = self._visible[index]
        if held == wx.MOD_ALT:
            self._speak_summary(story)
            return
        self._put_cursor_on(index)
        self._open_story_in_default_program(story)

    def _on_list_key(self, event: wx.KeyEvent) -> None:
        """Delete on a story, pressed on its own, asks whether to delete
        it, as the menu's Delete does. Every other key is left to the
        list, Delete with Shift, Ctrl or Alt held among them: the arrow
        keys, and the letters that jump to a title, come through here
        first.

        A key held down says itself again and again, and each time is
        taken as a press: the question takes the keyboard while it is
        up, so a held key cannot answer it, and at worst asks once more,
        about the next story and by name. The event's own word on
        whether it is a repeat (``IsAutoRepeat``) is not asked for. wx
        sets it on Windows only: on GTK it is always "no", and on a Mac
        it is never set at all, so what comes back is whatever was in
        memory, and real presses would be thrown away on the strength of
        it."""
        is_delete = event.GetKeyCode() in (wx.WXK_DELETE, wx.WXK_NUMPAD_DELETE)
        if not is_delete or event.HasAnyModifiers():
            event.Skip()
            return
        index = self._index_for_actions()
        if index < 0:
            return
        self._put_cursor_on(index)
        self._delete_story(self._visible[index])

    def _put_cursor_on(self, index: int) -> None:
        """Select and focus row ``index`` unless it is so already, so the
        highlight and the screen reader's place are both on the story a
        menu is about."""
        if self.list_ctrl.GetFirstSelected() != index:
            self.list_ctrl.Select(index)
        if self.list_ctrl.GetFocusedItem() != index:
            self.list_ctrl.Focus(index)

    # ── Saying what an action did ──────────────────────────────

    def _report(
        self, shown: str, spoken: str = "", *,
        log: bool = True, speak: bool = True,
    ) -> None:
        """Say what a story action did, in three places: the line under
        the list, the main window's status log, and the screen reader.

        Setting the line's text is silent in a screen reader, so the
        line alone told a blind user nothing. ``spoken`` is the short
        form for the screen reader, which should not have a file path
        read out to it; it defaults to ``shown``. ``log`` is False when
        whatever did the work has put a line of its own in the log.
        ``speak`` is False when the action has opened another program's
        window, which the screen reader is reading out already."""
        self.count_ctrl.SetLabel(shown)
        write_to_log = getattr(self._main, "_log", None)
        if log and callable(write_to_log):
            write_to_log(shown)
        announce = getattr(self._main, "_announce", None)
        if speak and callable(announce):
            announce(spoken or shown)

    def _reply(self, text: str) -> None:
        """Answer a command that did nothing, with why: in the line under the list and the status log, as ``_report`` does, and said by the screen reader whatever the setting for finished jobs. These were boxes to close until Matt asked for fewer (2026-11-30)."""
        self._report(text, speak=False)
        say = getattr(self._main, "_announce_now", None)
        if callable(say):
            say(text)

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
        return story_file_or_say_why(self, row.abs_path)

    def _open_story(self, row: _Row):
        """Open ``row`` in the built-in reader, or say why it can't be. Returns the reader's tab, or None."""
        path = self._require_file(row)
        if path is None:
            return None
        return open_story_in_reader(
            self._main, path, url=row.url, title=row.title, author=row.author, reply=self._reply,
        )

    def _update_story_with_fresh_copy(self, row: _Row) -> None:
        """Download every chapter of the story again and rebuild its file."""
        self._update_story(row, fresh_copy=True)

    def _update_story(self, row: _Row, *, fresh_copy: bool = False) -> None:
        """Ask the story's site for new chapters and merge any in. With
        ``fresh_copy``, every chapter is downloaded again instead, which
        is what picks up an author's quiet edits to old chapters."""
        path = self._require_file(row)
        if path is None:
            return
        if getattr(self._main, "_global_busy", False):
            self._reply(
                "The main window is busy with another job. Wait for it to "
                "finish, then try again."
            )
            return
        # Reuse the main window's single-file update pipeline so progress,
        # merge-in-place, and per-site queueing all behave identically to
        # the File → Update flow. It hands back what stopped it, if
        # anything did: it used to return the same way whether or not the
        # update had been queued, and "Update started" was said either way.
        try:
            problem = self._main._begin_update_for_path(
                str(path), refetch_all=fresh_copy,
            )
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
        if fresh_copy:
            self._report(
                f"Fresh copy queued for “{row.title}”: every chapter is downloaded again. Its progress is in the status log.",
                f"Fresh copy queued for {row.title}.",
                log=False,
            )
            return
        self._report(
            f"Update check queued for “{row.title}”. Its progress is in the status log.",
            f"Update check queued for {row.title}.",
            log=False,
        )

    def _open_story_folder(self, row: _Row) -> None:
        """Show the story's file in the system's file manager."""
        path = self._require_file(row)
        if path is None:
            return
        try:
            launcher = show_in_file_manager(path)
        except OSError as exc:
            wx.MessageBox(
                f"Could not open the folder:\n\n{path.parent}\n\n{exc}",
                BOX_TITLE, wx.OK | wx.ICON_WARNING, self,
            )
            return
        # "Asked", not "opened": that the file manager was asked is all
        # that is known yet. Not said aloud: its own window is about to
        # be read out.
        self._report(f"Asked the file manager for the folder of “{row.title}”: {path.parent}", speak=False)
        if launcher is not None:
            threading.Thread(
                target=self._wait_for_launcher, args=(launcher, path.parent), daemon=True,
            ).start()

    def _wait_for_launcher(self, launcher, folder: Path) -> None:
        """Off the window's thread: wait a short while for the program
        that was asked to open ``folder``, and if it ends saying it could
        not, say so. xdg-open starts whether or not there is anything to
        open a folder with.

        One still running after the wait is taken to be the file manager
        itself (xdg-open can stay until the window it opened is closed).
        It is then only waited for so that it does not linger as a dead
        program, and nothing is said about how it ends."""
        try:
            status = launcher.wait(timeout=LAUNCHER_WAIT_SECONDS)
        except subprocess.TimeoutExpired:
            launcher.wait()
            return
        if status != 0:
            wx.CallAfter(self._folder_not_opened, folder, status)

    def _folder_not_opened(self, folder: Path, status: int) -> None:
        if not self:
            return
        # The line and the log for the record; the box is what is read out.
        self._report(f"The file manager could not open the folder: {folder}", speak=False)
        wx.MessageBox(
            "The file manager could not open the folder (it ended with "
            f"status {status}):\n\n{folder}",
            BOX_TITLE, wx.OK | wx.ICON_WARNING, self,
        )

    def _open_story_in_default_program(self, row: _Row) -> None:
        """Hand the story's file to the system, to open in the program set for its kind of file."""
        path = self._require_file(row)
        if path is None:
            return
        try:
            open_in_default_program(path)
        except OSError as exc:
            wx.MessageBox(
                f"Could not open the story:\n\n{path}\n\n{exc}",
                BOX_TITLE, wx.OK | wx.ICON_WARNING, self,
            )
            return
        # Not said aloud: the program's own window is about to be read out.
        self._report(f"Asked the system to open “{row.title}” in its program for {path.suffix} files.", speak=False)

    def _show_authors_favourites(self, row: _Row) -> None:
        """The stories this story's author favourited, as the site keeps them: the main window looks them up and shows the usual list to tick and download."""
        show = getattr(self._main, "_show_authors_favourites", None)
        if callable(show):
            show(row.url, row.abs_path, row.title)

    def _open_story_page(self, row: _Row) -> None:
        """Open the story's page on its site in the web browser."""
        try:
            opened = webbrowser.open(row.url)
        except Exception as exc:  # webbrowser raises its own Error for a browser that fails to start
            logger.debug("Could not open %s in a browser", row.url, exc_info=True)
            opened = False
        if not opened:
            wx.MessageBox(
                "Could not open a web browser. The story's address is:"
                f"\n\n{row.url}",
                BOX_TITLE, wx.OK | wx.ICON_WARNING, self,
            )
            return
        # "Asked", not "opened", as for a folder. Not said aloud: the
        # browser's own window is about to be read out.
        self._report(f"Asked the browser for the page of “{row.title}”: {row.url}", speak=False)

    def _copy_to_clipboard(self, text: str, what: str) -> bool:
        """Put ``text`` on the clipboard. Returns whether it got there;
        when it did not, a message says the ``what`` was not copied."""
        if not wx.TheClipboard.Open():
            wx.MessageBox(
                f"Another program is using the clipboard, so the {what} was "
                "not copied. Try again in a moment.",
                BOX_TITLE, wx.OK | wx.ICON_WARNING, self,
            )
            return False
        try:
            taken = wx.TheClipboard.SetData(wx.TextDataObject(text))
            if taken:
                # Hands the text over now: otherwise wx on Windows takes it
                # back as Ficary closes, and a path or link copied to paste
                # after closing it is gone
                # (tests/test_copies_outlast_ficary_on_windows.py).
                wx.TheClipboard.Flush()
        finally:
            wx.TheClipboard.Close()
        if not taken:
            # Open and then refused: "copied" must not be said for it.
            wx.MessageBox(
                f"The clipboard would not take the text, so the {what} was "
                "not copied. Try again in a moment.",
                BOX_TITLE, wx.OK | wx.ICON_WARNING, self,
            )
            return False
        return True

    def _copy_story_path(self, row: _Row) -> None:
        """Put the path of the story's file on the clipboard."""
        if not row.abs_path:
            wx.MessageBox(
                "This entry has no file path on record (index-only).",
                BOX_TITLE, wx.OK | wx.ICON_WARNING, self,
            )
            return
        if self._copy_to_clipboard(row.abs_path, "path"):
            self._report(f"Copied path: {row.abs_path}", "Path copied.")

    def _copy_story_link(self, row: _Row) -> None:
        """Put the address of the story's page on the clipboard."""
        if self._copy_to_clipboard(row.url, "link"):
            self._report(f"Copied link: {row.url}", "Link copied.")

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
                    "This story is no longer in the index. Use Library > "
                    "Rescan Library Folders and try again.",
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
            self._reply(
                "The story changed in the library while you were being "
                "asked, so nothing was deleted. Find it in the list and "
                "try again."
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

    def _reexport_story(self, row: _Row) -> None:
        """Ask for a format and write the story out again in it."""
        path = self._require_file(row)
        if path is None:
            return
        if self._reexport_running:
            self._reply(
                "Another story is still being re-exported. Try again when "
                "it has finished."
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
        # One at a time. The story's menu shows Re-export greyed while
        # this runs; the check here is what holds if it is asked for
        # anyway.
        if self._reexport_running:
            return
        self._reexport_running = True
        self.count_ctrl.SetLabel(f"Re-exporting {row.title} to {fmt.upper()}...")
        out_dir = str(path.parent)
        title = row.title

        def worker():
            try:
                result = _reexport_file(path, fmt, out_dir)
            except Exception as exc:  # surface any read/export failure
                # An error can carry no message; its empty text was taken
                # for success, and "Re-exported ... to: None" was said.
                wx.CallAfter(self._reexport_done, None, str(exc) or type(exc).__name__, title, fmt)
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
            self._reply(
                "The library folders are still being read from the last "
                "time this was asked for."
            )
            return
        # Nor beside a library job: a rescan while files are being moved
        # (Reorganize) takes off the list the stories whose files are on
        # their way, and one beside an import or update rewrites the
        # index under it.
        library_job = getattr(getattr(self._main, "library_jobs", None), "running", None)
        if library_job is not None:
            from .jobs import busy_message
            self._reply(busy_message(library_job))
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
                "No library folder is configured. Set one in "
                f"{LIBRARY_FOLDER_MENU_PATH} first.",
                BOX_TITLE, wx.OK | wx.ICON_INFORMATION, self,
            )
            return
        self._rescan_running = True
        # Nor beside the check for new chapters: its round in progress
        # stops, and the next comes once the rescan is done.
        stop_the_check = getattr(self._main, "_cancel_story_check", None)
        if callable(stop_the_check):
            stop_the_check(again_when_free=True)
        self._report("Reading the library folders again...", "Rescan started.")

        def worker():
            unread: list[tuple[Path, str]] = []
            try:
                for root in roots:
                    # Explicit Rescan prunes orphans (files deleted off
                    # disk) instead of merging, so a deleted story stops
                    # lingering in the list. The scanner re-injects any
                    # file whose metadata fails to parse this pass, so
                    # clearing can't drop a present-but-unreadable file
                    # (audit #6).
                    result = scan(root, recursive=True, clear_existing=True)
                    unread.extend(result.error_files)
            except Exception as exc:
                # What the folders read before this one found is kept.
                # An error can carry no message; its empty text was taken
                # for success, and "Rescan finished" was said.
                wx.CallAfter(self._rescan_done, str(exc) or type(exc).__name__, unread)
                return
            wx.CallAfter(self._rescan_done, None, unread)

        threading.Thread(target=worker, daemon=True).start()

    def _rescan_done(
        self, error: Optional[str], unread: "Optional[list[tuple[Path, str]]]" = None,
    ) -> None:
        """Back on the window's thread when a rescan ends. ``error`` is
        what stopped it, if anything did; ``unread`` is every file, and
        every folder with stories in it, that a scan could not read, with
        why."""
        if not self:
            return
        self._rescan_running = False
        # Show what the index holds now, some of which may be from before
        # a failure stopped it. Whatever showing it runs into, how the
        # rescan went is still said below: an entry the list could not
        # show stopped everything after it.
        not_shown = self._reload_after_rescan()
        if error:
            # This also takes "Reading the library folders again..." off
            # the line under the list: it stayed there, as if the rescan
            # were still going. The box is what is read out.
            self._report(f"Rescan failed: {error}", speak=False)
            self._log_unread_files(unread or [])
            wx.MessageBox(
                f"Rescan failed:\n\n{error}",
                BOX_TITLE, wx.OK | wx.ICON_ERROR, self,
            )
            return
        if not_shown:
            finished = f"Rescan finished, but the story list could not be shown again: {not_shown}"
        else:
            count = len(self._rows)
            stories = "story" if count == 1 else "stories"
            finished = f"Rescan finished: {count} {stories} in the library."
        unread = unread or []
        if unread:
            # A file that could not be read keeps the entry it had, or is
            # left out if it had none; a folder that could not be listed
            # keeps the stories it had. Either way the list is not what
            # the folders hold, and "finished" alone said nothing of it.
            things = "file or folder" if len(unread) == 1 else "files or folders"
            finished += f" {len(unread)} {things} could not be read; the Status log names them."
        self._report(finished)
        self._log_unread_files(unread)

    def _reload_after_rescan(self) -> str:
        """Show the list again after a rescan. Returns what stopped it,
        or "" when it was shown."""
        try:
            self.reload()
        except Exception as exc:
            logger.warning("Could not show the story list again after a rescan", exc_info=True)
            return str(exc) or type(exc).__name__
        return ""

    def _log_unread_files(self, unread: "list[tuple[Path, str]]") -> None:
        """Name, in the status log, the files a rescan could not read, up
        to ``UNREAD_FILES_LOGGED`` of them."""
        write_to_log = getattr(self._main, "_log", None)
        if unread and callable(write_to_log):
            for path, problem in unread[:UNREAD_FILES_LOGGED]:
                write_to_log(f"  Could not read {path}: {problem}")
            if len(unread) > UNREAD_FILES_LOGGED:
                write_to_log(f"  ... and {len(unread) - UNREAD_FILES_LOGGED} more")

    def _on_search(self, event: wx.Event) -> None:
        # Debounced: see FILTER_DEBOUNCE_MS.
        self._filter_later = self._schedule(
            self._filter_later, FILTER_DEBOUNCE_MS, self._run_pending_filter,
        )

    def _on_toggle_adult(self, event: wx.Event) -> None:
        self._apply_filter()
        self.remember_view()

    def _on_filter_choice(self, event: wx.Event) -> None:
        self._apply_filter()
        self.remember_view()

    # ── For Find in stories, which follows this list ─────────────

    def shows_adult(self) -> bool:
        """Whether Show adult is ticked. Find in stories lists adult stories only while it is (Matt chose this, 2026-12-10)."""
        return self.adult_chk.GetValue()

    def hides_adult(self) -> bool:
        """Whether the list is hiding adult stories just now: Show adult is unticked, whether left so, remembered from the last session or reset. Safe from any thread, which reading the tick box is not: a library update and the check for new chapters ask from their own threads, to keep those stories' problems out of the status pane while they are hidden (Matt, 2026-12-18)."""
        return not self._adult_shown

    def set_show_adult(self, show: bool) -> None:
        """Tick or untick Show adult, and show or hide the adult stories: Find in stories' "Show adult stories" is the same tick."""
        if self.adult_chk.GetValue() == show:
            return
        self.adult_chk.SetValue(show)
        self._apply_filter()
        self.remember_view()

    def lists_as_adult(self, root: str, url: str) -> Optional[bool]:
        """Whether the list counts the story at ``url`` in the library ``root`` (library-index.json's name for its folder) as adult, as it has the library now; None when it doesn't list it."""
        row = self._row_for_key((root, url))
        return None if row is None else row.is_adult

    def story_count(self) -> int:
        """How many stories the list has, hidden ones included."""
        return len(self._rows)

    def adult_root(self) -> Optional[Path]:
        """The separate adult library folder from Preferences, resolved, or None."""
        return self._configured_adult_root()


class LibraryBrowserFrame(wx.Frame):
    """A window of its own around a :class:`LibraryPanel`.

    Nothing in the program opens this any more: the story list is the
    main window, and Browse Library and the Library window's Open Story
    Browser button, which opened it, are gone. It is kept as the plain
    window the story list's tests and the visual walk put the panel in.

    Thin wrapper: the panel holds all the list logic and actions; this
    frame adds the window chrome (title, size) and the Escape-to-close
    accelerator. Attribute access falls through to the panel, so tests
    that reach ``frame.list_ctrl`` / ``frame._rows`` / ``frame._on_*``
    work on the panel."""

    def __init__(self, main_frame: wx.Window, prefs):
        super().__init__(
            main_frame, title="Library Browser", size=(900, 620),
        )
        self.panel = LibraryPanel(self, main_frame, prefs, on_close=self.Close)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.panel, 1, wx.EXPAND)
        self.SetSizer(sizer)
        self._install_escape_accel()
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


def _reexport_file(path: Path, fmt: str, out_dir: str) -> str:
    """Reconstruct a Story from a downloaded file and re-export it as
    ``fmt``. Returns the written path. Runs off the UI thread."""
    from ..exporters import EXPORTERS
    from ..file_story import load_story_from_file

    story = load_story_from_file(path)  # raises for TXT / unsupported
    exporter = EXPORTERS[fmt]
    return str(exporter(story, out_dir))
