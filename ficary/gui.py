"""Accessible wxPython GUI for ficary.

Uses native Win32 controls via wxPython so NVDA, JAWS, and other
screen readers can read every widget natively.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
import weakref
import wx
import webbrowser
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Optional

from . import translation
from .translation import _, N_


@dataclass(frozen=True)
class _DownloadParams:
    """Immutable snapshot of every wx-widget setting a download/export
    worker needs.

    Snapshotted on the main thread at the moment the user triggers a
    job (Download click, Update, batch picker OK, search-frame Download
    Selected) and threaded through to ``_export_story`` /
    ``_resolve_output_dir`` so worker threads never read wx widgets
    directly. Reading widgets off-main was the long-standing round-5
    follow-up: wxPython on Windows usually returns sensible data but
    can race during widget destruction (e.g. close-during-export).

    The snapshot also fixes a separate UX bug: a queued batch used to
    pick up whatever the format dropdown happened to read when each
    worker eventually ran. Snapshotting at enqueue time pins the
    settings the user saw when they clicked Download.
    """

    fmt: str
    raw_output_dir: str
    filename_template: str
    hr_as_stars: bool
    strip_notes: bool
    llm_strip_notes: bool
    # The A/N-stripping config. Kept separate from the attribution
    # config below because either feature can be selected without the
    # other; sharing one slot meant choosing LLM speaker attribution did
    # nothing unless LLM note stripping happened to be on too.
    llm_render_config: Optional[dict] = None
    attribution_llm_config: Optional[dict] = None
    audio_backend: Optional[str] = None
    audio_size: Optional[str] = None
    speech_rate: Optional[int] = None
    enabled_tts_providers: tuple = ()
    use_fichub: bool = False
    merge_series: bool = False
    cf_solve: bool = False
    webnovel_cookie: str = ""
    ao3_cookie: str = ""
    ao3_user_agent: str = ""
    scribblehub_cookie: str = ""
    subscribestar_cookie: str = ""
    storiesonline_cookie: str = ""
    send_to_abs: bool = False
    # HTML title-page layout (exporters.HTML_STYLE_*). Set from the
    # "Default HTML layout" preference — there's no per-download control
    # in the main form, keeping that tab-stop chain short.
    html_style: str = "modern"
    # Structured per-chapter notes handling (exporters.CHAPTER_NOTES_*).
    # Prefs-only, same rationale as html_style.
    chapter_notes: str = "keep"
    # How many times Stop had been pressed when this job was asked for.
    # A job is stopped once Stop has been pressed again since: see
    # ``MainFrame._stop_requested``. Taken with the rest of the snapshot,
    # so a download still waiting in a queue is stopped as well.
    stop_generation: int = 0

    def export_identity(self) -> tuple:
        """The settings that decide which artifact this job produces.

        Two clicks on the same story are only the same job when they
        would write the same file. Deduplicating on the story URL alone
        meant asking for an EPUB and then a TXT of the same fic silently
        returned the EPUB twice: the second request was joined to the
        first and its format and destination were discarded.
        """
        return (
            self.fmt,
            self.raw_output_dir,
            self.filename_template,
            self.hr_as_stars,
            self.strip_notes,
            self.html_style,
            self.chapter_notes,
            self.send_to_abs,
        )


def _job_intent(params, update_path=None) -> str:
    """A tag naming the artifact a queued download job will produce.

    Empty when the caller has no snapshot to offer, which keeps the old
    "same story URL" behaviour for callers that genuinely mean the same
    job (an accidental double-click).
    """
    parts = []
    if params is not None and hasattr(params, "export_identity"):
        parts.extend(str(v) for v in params.export_identity())
    if update_path is not None:
        parts.append(f"update:{update_path}")
    # A download asked for after Stop is a new job. Joined to one that
    # is still winding down from the Stop, it would stop with it.
    stop_generation = getattr(params, "stop_generation", None)
    if stop_generation:
        parts.append(f"after-stop:{stop_generation}")
    return "\x1f".join(parts)


# The Add Story window's Stop button. "St&op": Alt+S is already Save
# to, and Alt+P Update Existing File.
STOP_BUTTON_LABEL = N_("St&op")
STOP_MENU_LABEL = N_("&Stop downloads")
STOP_MENU_SHORTCUT = "Ctrl+."


@dataclass(frozen=True)
class StoryCommand:
    """A Reader menu item for the story open on the Reader tab (ficary/reader/gui.py, ReaderPanel). These were the reader window's own menu until the reader became a tab (Matt, 2026-12-05)."""

    label: str
    # Its shortcut, as a menu writes one; "" for none.
    key: str
    # The ReaderPanel method it calls.
    method: str
    # Whether its key works only while the Reader tab shows: a typing key, which on the other tabs would be taken from every text box, or a key the other tabs use for something else (MainFrame._show_whether_reading).
    key_on_reader_tab_only: bool = False
    # Whether, chosen on another tab, it shows the Reader tab first, since it acts where the reader is looking. The listening ones (play, stop, the sleep timer) act from wherever you are.
    shows_reader_tab: bool = True


# Find again, and Find again the other way: F3 and Shift+F3, as in Paperback and Notepad; Cmd+G and Cmd+Shift+G on a Mac, where those are the keys for it (wx writes Cmd as Ctrl).
FIND_NEXT_SHORTCUT = "Ctrl+G" if sys.platform == "darwin" else "F3"
FIND_PREVIOUS_SHORTCUT = "Ctrl+Shift+G" if sys.platform == "darwin" else "Shift+F3"


# The Reader menu's items for the open story, after Open reader; None is a line between groups. Close story and the Soundscape editor come after them.
STORY_COMMANDS = (
    None,
    # [ and ], as in Paperback. These were Ctrl+Left and Ctrl+Right, which took the text box's own move-by-word keys.
    StoryCommand(N_("&Previous chapter"), "[", "previous_chapter", key_on_reader_tab_only=True),
    StoryCommand(N_("&Next chapter"), "]", "next_chapter", key_on_reader_tab_only=True),
    # Paperback's table of contents key. It was the theme's until 2026-12-04; the theme keeps its menu item.
    StoryCommand(N_("&Go to chapter list"), "Ctrl+T", "go_to_chapter_list"),
    None,
    # Paperback's Find, through the whole story, with Notepad's Direction and Wrap around (Matt, 2026-12-09). The keys work on the Reader tab only, as Matt approved: the Library tab is to have Ctrl+F for finding in its stories. Every letter in "Find previous" is taken on this menu, so it has none; Shift+F3 is its key.
    StoryCommand(N_("&Find..."), "Ctrl+F", "find", key_on_reader_tab_only=True),
    StoryCommand(N_("Find ne&xt"), FIND_NEXT_SHORTCUT, "find_next", key_on_reader_tab_only=True),
    StoryCommand(N_("Find previous"), FIND_PREVIOUS_SHORTCUT, "find_previous", key_on_reader_tab_only=True),
    None,
    StoryCommand(N_("&Add bookmark"), "Ctrl+B", "add_bookmark"),
    StoryCommand(N_("&Bookmarks..."), "Ctrl+Shift+B", "show_bookmarks"),
    None,
    StoryCommand(N_("&Larger text"), "Ctrl+=", "larger_text"),
    StoryCommand(N_("&Smaller text"), "Ctrl+-", "smaller_text"),
    StoryCommand(N_("Cycle &theme"), "", "cycle_theme"),
    None,
    StoryCommand(N_("Play/Pause (app &voice)"), "Ctrl+P", "play_pause", shows_reader_tab=False),
    # Ctrl+. is Stop downloads on the other tabs.
    StoryCommand(N_("Stop &reading"), "Ctrl+.", "stop_reading", key_on_reader_tab_only=True, shows_reader_tab=False),
    # Ctrl+Shift+A is Manage Abandoned Stories on the other tabs.
    StoryCommand(N_("Soun&dscape for this story..."), "Ctrl+Shift+A", "pick_soundscape", key_on_reader_tab_only=True),
    StoryCommand(N_("Set sleep t&imer..."), "Ctrl+Shift+T", "set_sleep_timer", shows_reader_tab=False),
    StoryCommand(N_("Sleep timer stat&us"), "Ctrl+Shift+S", "say_sleep_timer_status", shows_reader_tab=False),
    None,
)
# Close story's key, the one Windows programs close a document with (Paperback's too). It was Ctrl+W in the reader window, where nothing else had it; in the main window Ctrl+W is the Watchlist.
CLOSE_STORY_SHORTCUT = "Ctrl+F4"


def _widened(current: int, wanted: int, screen: int) -> int:
    """The width to make a window that should fit ``wanted``: never narrower than it is now (``current``, perhaps widened by hand), never wider than the ``screen``."""
    return min(max(wanted, current), screen)


def _searches_phrase(names, *, starts_sentence: bool = False) -> str:
    """Names the searches Stop stopped: "the FFN search", or "the FFN and AO3 searches"."""
    article = "The" if starts_sentence else "the"
    if len(names) == 1:
        return f"{article} {names[0]} search"
    return f"{article} {' and '.join(names)} searches"


def _stop_summary(*, running: int, batch_running: bool, dropped: int,
                  renders: int, library_update: bool, searches=()) -> str:
    """What the status pane says when Stop is pressed. ``searches`` names the sites whose searches it stopped."""
    if not (running or batch_running or dropped or renders or library_update):
        if searches:
            return f"\nStopped {_searches_phrase(list(searches))}. Nothing is downloading right now."
        return "\nNothing is downloading right now."
    parts = ["\nStopping downloads."]
    if running or batch_running:
        parts.append(
            "The story being downloaded stops at the end of the chapter it "
            "is on."
        )
    if dropped:
        parts.append(
            f"{dropped} download{'s' if dropped != 1 else ''} waiting "
            f"{'their' if dropped != 1 else 'its'} turn "
            f"{'were' if dropped != 1 else 'was'} dropped."
        )
    if renders:
        parts.append(
            "The audiobook being made stops after the piece it is speaking."
            if renders == 1 else
            f"The {renders} audiobooks being made stop after the piece each "
            "is speaking."
        )
    if library_update:
        parts.append("The library update stops too.")
    if searches:
        names = list(searches)
        verb = "stops" if len(names) == 1 else "stop"
        parts.append(f"{_searches_phrase(names, starts_sentence=True)} {verb} too.")
    parts.append(
        "Chapters already fetched are kept, so trying again carries on "
        "from there."
    )
    return " ".join(parts)


# How long after the window starts opening the screen reader may say the
# stored answer about new chapters. The answer is ready in about a
# second, while the screen reader is still reading the window that has
# just come up, and that reading would cut it short.
STORED_ANSWER_SPEECH_DELAY_S = 3.0

# Said when a story is stopped part-way by Stop.
STOPPED_PART_WAY_MESSAGE = (
    "  Stopped part-way through this story. Nothing was saved for it; the "
    "chapters fetched so far are kept, so trying again carries on from there."
)


def _finished_sentence(title: str, fmt: str) -> str:
    """What the screen reader says when one story has finished."""
    if fmt == "audio":
        return f"Audiobook finished: {title}."
    return f"Downloaded {title}."


def _batch_summary(label: str, *, total: int, succeeded: int, failed: int,
                   started: int, stopped: bool) -> str:
    """The last line of a batch: how it went, or how far it got before Stop."""
    if not stopped:
        return (
            f"\n{label} complete: {succeeded} succeeded, "
            f"{failed} failed out of {total}."
        )
    stopped_story = started - succeeded - failed
    not_started = total - started
    parts = [f"{succeeded} saved", f"{failed} failed"]
    if stopped_story > 0:
        parts.append(f"{stopped_story} stopped part-way")
    parts.append(f"{not_started} not started")
    return f"\n{label} stopped: " + ", ".join(parts) + f", out of {total}."


class _RenderCancelled(Exception):
    """An audiobook render stopped because the user pressed Cancel.

    Distinct from a failure: the download path reports it as the
    cancellation it is rather than as an error. Defined here so the
    handler does not have to import the audio stack, which costs about
    a third of a second at application startup.
    """


logger = logging.getLogger(__name__)

_LOG_FLUSH_INTERVAL_MS = 100
"""How often the UI pulls queued log lines onto the main thread."""

# In-memory log pane trims from _LOG_MAX_LINES down to _LOG_TRIM_TO_LINES
# on overflow (20% headroom). Trimming further would throw away recent
# context; trimming less would make the UI thrash as every new line
# triggers another trim. 5k lines ≈ one heavy download session.
_LOG_MAX_LINES = 5000
_LOG_TRIM_TO_LINES = 4000

# 1 MB × 3 backups — enough to catch the last handful of downloads
# when a user needs to share logs for a bug report, small enough that
# a portable zip on a flash drive doesn't balloon.
_LOG_FILE_MAX_BYTES = 1 * 1024 * 1024
_LOG_FILE_BACKUPS = 3

_LOG_LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR"]

# Suffix of the file being updated -> the format string to re-export it
# in, matching the format_ctrl choices. An update rewrites what's
# already on disk, so the file's own extension decides the format
# regardless of what the dropdown currently shows. No ".audio" entry:
# an audiobook has no chapter list to merge against, so those never
# reach the update path.
_UPDATE_FORMAT_BY_SUFFIX = {".epub": "epub", ".html": "html", ".txt": "txt"}


def _announce_label(ctrl: "wx.Window", text: str) -> None:
    """Update a StaticText (or similar) so a screen reader picks up the
    change.

    ``wx.StaticText.SetLabel`` alone is silent on Windows: NVDA only
    announces a control whose accessible *name* changed, not its
    visible label. Calling :meth:`wx.Window.SetName` with the same
    string flips the MSAA name attribute, which NVDA reads on its next
    poll. Where the platform exposes :meth:`wx.Accessible.NotifyEvent`,
    we also fire ``wx.ACC_EVENT_OBJECT_NAMECHANGE`` so the reader is
    woken immediately rather than on the next focus event.

    Used for transient status text — "(installing...)", "(installed)",
    download progress, install failure reasons — that the blind user
    otherwise can't tell has changed."""
    ctrl.SetLabel(text)
    try:
        ctrl.SetName(text)
    except Exception:
        return
    # ``GetAccessible()`` returns ``None`` for every stock wx control
    # that hasn't had a custom accessible object attached — which is
    # essentially all of them for this app. The old code bailed at
    # that point, meaning the immediate MSAA name-change wake-up
    # never fired and NVDA only picked up the change on the next focus
    # poll. ``wx.Accessible.NotifyEvent`` itself is a stand-alone
    # static-style notifier that works on the control directly, no
    # custom accessible object required.
    try:
        wx.Accessible.NotifyEvent(
            wx.ACC_EVENT_OBJECT_NAMECHANGE,
            ctrl,
            wx.ACC_SELF,
            0,
        )
    except Exception:
        # NotifyEvent isn't wired on every platform/version; failure
        # just means the reader won't be poked immediately, not that
        # the label didn't update.
        return


class _WxLogHandler(logging.Handler):
    """Pipe Python ``logging`` records into the GUI's status pane.

    Logging can fire from worker threads (scrapers, updater, TTS),
    but wxPython widget calls have to land on the main thread —
    ``wx.CallAfter`` marshals for us. ``format()`` is called on the
    calling thread (cheap string work) so the main thread just has
    to append to the deque.
    """

    def __init__(self, target):
        super().__init__()
        self._target = target

    def emit(self, record):
        # Lines mirrored to the file logger by ``exporters._emit`` are
        # already on their way to the GUI status pane via the progress
        # callback — skip them here so the user doesn't see every
        # ``[llm-an]`` (and similar) line twice. File handlers don't
        # check this flag, so the on-disk transcript is still complete.
        if getattr(record, "ui_already_emitted", False):
            return
        # A detail for whoever reads the log afterwards (which program
        # answered an AI request, and on which sign-in) is not news for
        # the person watching. The log file has it.
        if is_detail_for_the_log(record):
            return
        # A problem with a story the window is not to show problems for
        # (an adult story while Show adult is unticked). The log file
        # has it.
        if is_problem_for_the_log_only(record):
            return
        try:
            msg = self.format(record)
        except Exception:
            return
        try:
            wx.CallAfter(self._target, msg)
        except (RuntimeError, AssertionError):
            # wx.App is already torn down, or there is none (a worker
            # thread that outlived the window). wx.CallAfter raises
            # RuntimeError for the first and fails a plain ``assert``
            # for the second. Nothing sensible to do — the log line is
            # going to the void. Letting it raise would put a traceback
            # in the worker thread for what was only a log message.
            pass


class _EarlyWarnings(logging.Handler):
    """Holds the warnings Ficary's own code logs while the main window is
    being built, before the status pane is listening.

    The library list first loads then, and that is when a damaged
    library index is found and set aside; the settings are read then
    too. Those warnings went only to a log file, which is off by
    default, so the one line saying why the library looked empty was
    never seen. The main window shows what was held once the pane's
    own handler is in place.
    """

    # A window that fails to build leaves this attached; a cap keeps
    # that from growing without bound.
    _MAX_HELD = 50

    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.held: list[logging.LogRecord] = []

    def emit(self, record):
        if not record.name.startswith("ficary"):
            return
        if len(self.held) < self._MAX_HELD:
            self.held.append(record)


from . import legacy as _legacy
from .logging_utils import is_detail_for_the_log, is_problem_for_the_log_only
from .download_queue import (
    DownloadCancelled,
    owns,
    DownloadOutcome,
    DownloadQueues,
    site_slot,
    WORKER_THREAD_PREFIX,
    site_from_thread_name,
)
from .gui_help import set_help, is_own_destroy
from .gui_layout import fit_on_screen, grow_to_fit
from .sites import site_display_name
from . import activity
from .gui_status_bar import HINT as STATUS_BAR_HINT, add_activity_status_bar
from .merge import source_display_name
from .library.scanner import IMPORT_EXISTING_FOLDER
from .gui_dialogs import (
    OptionalFeaturesDialog,
    StoryPickerDialog,
    VoicePreviewDialog,
)
from .gui_search import SEARCH_SITES, SearchArea


def _update_snoozed(prefs) -> bool:
    """True while "Remind Me Later" is still keeping the update prompt away."""
    from . import prefs as _p

    try:
        snoozed_until = float(prefs.get(_p.KEY_UPDATE_SNOOZED_UNTIL, 0) or 0)
    except (TypeError, ValueError):
        snoozed_until = 0
    return bool(snoozed_until) and time.time() < snoozed_until


def _show_update_dialog(
    parent,
    *,
    body: str,
    primary_label: str,
    primary_result: str,
    release_url: str,
    changelog: str = "",
) -> str:
    """Modal four-button update prompt.

    ``wx.MessageDialog`` only carries three buttons (YES/NO/CANCEL),
    so this helper rolls a custom :class:`wx.Dialog` to surface a
    fourth "View Release Notes" action without forcing the user
    through a yes/no funnel that hides the changelog.

    Returned strings:
        ``"update"`` / ``"open_release"`` — primary action; the caller
            decides which by passing ``primary_result``.
        ``"release_notes"`` — open the release page but defer the
            install decision (the caller usually re-arms the snooze).
        ``"later"`` — explicit "Remind Me Later" or ESC/close.
        ``"skip"`` — pin this tag so it never re-prompts.

    The "View Release Notes" button is omitted entirely when no
    release URL is available (e.g. the GitHub API call returned an
    asset without an ``html_url``) so we never present a button that
    can't do its job.
    """
    # RESIZE_BORDER so a user several versions behind can grow the
    # dialog to read the aggregated changelog comfortably.
    dlg = wx.Dialog(
        parent,
        title="Update Available",
        style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
    )
    panel = wx.Panel(dlg)
    sizer = wx.BoxSizer(wx.VERTICAL)

    text = wx.StaticText(panel, label=body)
    text.Wrap(560)
    # Tag the body text so screen readers (NVDA, VoiceOver) announce
    # it as the dialog message rather than an unlabelled region.
    text.SetName("Update details")
    sizer.Add(text, 0, wx.ALL, 16)

    # Everything the user has missed since their installed version, not
    # just the newest release's notes. A read-only multiline TextCtrl is
    # navigable line-by-line under NVDA/VoiceOver, unlike a StaticText.
    if changelog:
        notes_label = wx.StaticText(panel, label="Changes since your version:")
        sizer.Add(notes_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 16)
        notes = wx.TextCtrl(
            panel,
            value=changelog,
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_BESTWRAP,
            size=(560, 220),
        )
        notes.SetName("Changes since your version")
        # Keep the caret at the top so the newest release is what's shown
        # first rather than scrolled to the end of the oldest entry.
        notes.SetInsertionPoint(0)
        sizer.Add(notes, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 16)

    btn_row = wx.BoxSizer(wx.HORIZONTAL)
    primary_btn = wx.Button(panel, label=primary_label)
    primary_btn.Bind(wx.EVT_BUTTON, lambda _e: dlg.EndModal(1))

    notes_btn = None
    if release_url:
        notes_btn = wx.Button(panel, label="View &Release Notes")
        notes_btn.Bind(wx.EVT_BUTTON, lambda _e: dlg.EndModal(2))

    later_btn = wx.Button(panel, label="Re&mind Me Later")
    later_btn.Bind(wx.EVT_BUTTON, lambda _e: dlg.EndModal(3))

    skip_btn = wx.Button(panel, label="&Skip This Version")
    skip_btn.Bind(wx.EVT_BUTTON, lambda _e: dlg.EndModal(4))

    btn_row.Add(primary_btn, 0, wx.RIGHT, 8)
    if notes_btn is not None:
        btn_row.Add(notes_btn, 0, wx.RIGHT, 8)
    btn_row.Add(later_btn, 0, wx.RIGHT, 8)
    btn_row.Add(skip_btn, 0)
    sizer.Add(btn_row, 0, wx.ALIGN_RIGHT | wx.ALL, 16)

    panel.SetSizerAndFit(sizer)
    dlg.Fit()
    dlg.SetAffirmativeId(1)  # ENTER triggers the primary action
    dlg.SetEscapeId(3)       # ESC = "Remind Me Later"
    primary_btn.SetDefault()
    primary_btn.SetFocus()

    try:
        result = dlg.ShowModal()
    finally:
        dlg.Destroy()

    return {
        1: primary_result,
        2: "release_notes",
        3: "later",
        4: "skip",
    }.get(result, "later")


class _UpdateProgressDialog(wx.Dialog):
    """Self-update progress: a gauge, a byte-count line, a spoken phase line, Cancel.

    Deliberately not ``wx.ProgressDialog``. On MSW that is a native task dialog on
    its own thread, so the app owns none of its children and there is no control to
    hang an accessible name-change off. That left the entire verify-extract-swap
    phase unannounced: the dialog sat reading "Downloaded 47 / 47 MB" and looked
    finished for as long as the install took. Owning the dialog also keeps teardown
    on the main thread, clear of the screen-reader COM races that tearing down a
    native task dialog mid-announcement provokes.

    Three channels, each carrying only what the others can't:

    ``_gauge`` carries how far along, and is never narrated here. It is a native
    ``msctls_progress32`` reporting ``ROLE_SYSTEM_PROGRESSBAR``, which NVDA already
    tracks -- beeping every 1% by default, or speaking every 10% if the user chose
    speech. Speaking our own percentage duplicates a channel the user has already
    tuned, is coarser than the default, and overrides a deliberate "progress bar
    output: off".

    ``_detail`` carries byte counts, for the eyes only. ``SetLabel`` without
    ``SetName`` is silent to a screen reader (see :func:`_announce_label`), which is
    what a figure changing ten times a second should be.

    ``_phase`` carries which phase, and is the only line announced. No
    accessibility API distinguishes "downloading" from "installing" when the bar
    reads 100% for both.
    """

    # Wide enough that neither status string needs the dialog to resize mid-download,
    # which would shift focus under the user.
    _WIDTH = 460

    def __init__(self, parent: wx.Window, tag: str, cancelled) -> None:
        super().__init__(parent, title="Downloading update")
        self._cancelled = cancelled
        self._install_announced = False  # one-shot, after the last progress callback

        sizer = wx.BoxSizer(wx.VERTICAL)
        self._phase = wx.StaticText(self, label=f"Downloading {tag}...")
        sizer.Add(self._phase, 0, wx.EXPAND | wx.ALL, 8)
        self._gauge = wx.Gauge(self, range=100, size=(self._WIDTH, -1))
        sizer.Add(self._gauge, 0, wx.EXPAND | wx.ALL, 8)
        self._detail = wx.StaticText(self, label="")
        sizer.Add(self._detail, 0, wx.EXPAND | wx.ALL, 8)
        self._cancel_btn = wx.Button(self, wx.ID_CANCEL, "&Cancel")
        self._cancel_btn.Bind(wx.EVT_BUTTON, self._on_cancel)
        sizer.Add(self._cancel_btn, 0, wx.ALL, 8)
        self.Bind(wx.EVT_CLOSE, self._on_cancel)
        self.SetSizerAndFit(sizer)

    def pump(self, done: int, total: int) -> None:  # main thread, via wx.CallAfter
        """Reflect download progress; total is 0 when no size was advertised."""
        if total <= 0:
            self._gauge.Pulse()
            return
        pct = min(100, int(done * 100 / total))
        self._gauge.SetValue(pct)
        self._detail.SetLabel(
            f"Downloaded {done / 1024 / 1024:.0f} / {total / 1024 / 1024:.0f} MB"
        )
        if pct >= 100 and not self._install_announced:
            self._install_announced = True
            _announce_label(self._phase, "Download finished. Installing the update.")

    def _on_cancel(self, event) -> None:
        if isinstance(event, wx.CloseEvent) and event.CanVeto():
            event.Veto()  # the frame destroys us once the worker unwinds; don't die early
        if self._cancelled.is_set():
            return
        self._cancelled.set()
        self._cancel_btn.Disable()
        # Cancellation is checked at the next progress callback, so it isn't instant --
        # and once the download finishes it stops taking effect at all. Say so rather
        # than leaving a pressed button with no feedback.
        _announce_label(
            self._phase, "Cancelling. This takes effect at the next download step."
        )


class MainFrame(wx.Frame):
    def __init__(self, *, quiet: bool = False):
        """The main window. ``quiet`` builds it without starting anything (no update check, no check for new chapters, no watchlist poll, no first-run questions), in the language already in use rather than the settings' one: ficary --check-translation builds it that way, hidden, to read its labels."""
        from . import __version__
        super().__init__(
            None,
            # Taller default now that the library list is the centre of
            # the window rather than a separate browser dialog.
            size=(900, 820),
            style=wx.DEFAULT_FRAME_STYLE,
        )
        self._early_warnings = _EarlyWarnings()
        logging.getLogger().addHandler(self._early_warnings)
        weakref.finalize(self, logging.getLogger().removeHandler, self._early_warnings)
        from .prefs import KEY_INTERFACE_LANGUAGE, Prefs
        self.prefs = Prefs()
        if not quiet:
            # The language is chosen here, before the first word of the
            # window and after the warnings are held, so what is wrong
            # with a language file shows in the status pane.
            translation.use_language(self.prefs.get(KEY_INTERFACE_LANGUAGE) or "")
        # The title on every tab but the Reader tab, which names the story open there (_show_whether_reading).
        # Translators: the main window's title. {version} is Ficary's version number.
        self._usual_title = _("Ficary {version} - Fanfiction Downloader & Reader").format(version=__version__)
        self.SetTitle(self._usual_title)
        # The library's long jobs (import, updates, reorganize, review),
        # which were the Library window's.
        from .library.jobs import LibraryJobs
        self.library_jobs = LibraryJobs(self, self.prefs)
        # ``_global_busy`` covers operations that don't route through
        # the per-site download queue: searches, voice previews, and
        # batch/picker flows. Per-site downloads (single URLs, library
        # update-all Phase 3) track their state in ``_active_sites``
        # instead, populated by the DownloadQueues listener so a
        # manual AO3 download can run while an FFN sweep is in flight.
        self._global_busy = False
        self._busy_kind = None
        # Stop (the Add Story button and File > Stop downloads). Every
        # download snapshot records this count; pressing Stop raises it,
        # which stops every download asked for before. The futures are
        # the jobs this window has queued and not seen finish, so Stop
        # can drop the ones still waiting.
        self._stop_generation = 0
        self._stop_lock = threading.Lock()
        self._own_download_futures: set = set()
        # The check for new chapters while the window is open
        # (ficary/library/background_check.py), made at launch when the
        # setting is on and there is a library. Stop and the library's
        # jobs end the round in progress; installing an update and the
        # window closing end the checks for good, and set the flag, after
        # which they never start again in this window.
        self._story_checks = None
        self._story_checks_ended = False
        # Which operation currently holds the global busy flag, when it
        # claimed ownership. Lets a late callback tell "still mine" from
        # "somebody else started something".
        self._busy_owner = None
        # Picker-flow ownership transfer flag. ``_run_picker_download``
        # runs on a raw worker thread (not the per-site queue) and
        # spawns a follow-up ``_run_picked_batch`` thread when the user
        # confirms selections. The follow-up takes over busy ownership,
        # but the outer ``_run_download`` finally would otherwise
        # clear ``_global_busy`` before the batch ran. The picker
        # handler sets this flag before ``picker_done.set()`` so the
        # outer finally can see "ownership transferred — leave busy
        # alone" and skip its clear. ``threading.Event``'s set/wait
        # establishes the happens-before relationship needed for the
        # worker thread to observe the write.
        self._picker_transferred_busy = False
        # site_name → (active, pending) for sites with jobs running
        # or queued. Updated from ``_on_site_queue_change`` on the
        # main thread; drives the close-confirmation dialog's summary.
        self._active_sites: dict[str, tuple[int, int]] = {}
        DownloadQueues.add_listener(self._on_site_queue_change)
        self._watching = False
        self._watch_seen = set()
        self._last_clip = ""
        # The Watchlist tab's panel, made the first time the tab shows
        # (its first reading of the watchlist can end in a message box,
        # which at launch would stand in front of the window).
        self.watchlist_panel = None
        # Where the cursor last was on each tab, to put it back there.
        self._tab_focus: dict = {}
        # Where the cursor was when Add Story opened, to go back to.
        self._add_story_return_focus = None
        # The story open on the Reader tab, which is there only while one is, and the tab that showed when it was opened, which closing it goes back to.
        self.reader_panel = None
        self._tab_before_reader = None
        # What F3 on the Reader tab finds again: the last search this run (a ficary.text_find.Search), kept here so it carries on from one story to the next.
        self.current_search = None
        # Whether the keys that work only on the Reader tab are on its Reader menu items just now, and the Library tab's on theirs (_show_whether_reading).
        self._reader_keys_given = False
        self._library_keys_given = False
        # Find in stories (Ctrl+F on the Library tab): one search at a time, its window, and what it found, kept for the rest of the run; and the reading of stories just downloaded into its search.
        from .library.find_dialog import FindInStories
        self.find_in_stories = FindInStories(self)
        self._update_dialog = None  # live only while a self-update downloads
        # Per-session record of fandom-subfolder create decisions:
        # fandom-folder name → True (create) / False (don't create).
        # Re-asked every launch so the user stays in control if they
        # rearrange folders by hand between sessions.
        self._fandom_folder_decisions: dict[str, bool] = {}
        # Attribution backends with a background ``pip install`` worker
        # still running. ``_on_install_attribution`` refuses to spawn a
        # second install for an already-running backend; without this
        # guard, switching the backend dropdown re-enables the Install
        # button mid-flight and a second click races the first installer
        # over the same venv.
        self._installing_attribution: set[str] = set()
        # Worker threads parked on a wx.MessageBox dispatched via
        # wx.CallAfter register their ``threading.Event`` here so the
        # close handler can wake them instantly when the frame is going
        # away. Without this, a Quit-during-download blocks the worker
        # for up to two minutes (the wait timeout) because the message
        # box never gets drawn against a frame that's already destroyed.
        self._pending_worker_dialogs: set[threading.Event] = set()
        self._pending_worker_dialogs_lock = threading.Lock()
        self._log_queue = deque()
        self._log_lock = threading.Lock()
        self._told_about_status_bar = False
        self._build_ui()
        self._load_prefs(configure_logging=not quiet)
        self._show_early_warnings()
        self.Bind(wx.EVT_CLOSE, self._on_close)
        # 820 pixels tall ran under the taskbar of a 768-pixel laptop
        # screen, status bar and all.
        fit_on_screen(self)
        self.Centre()
        if not quiet:
            self._start_update_check()
        self._start_update_recheck()
        if quiet:
            return
        self._start_story_check_at_launch()
        # Open with the cursor where it opened before the tabs: in the
        # story list's search box, not on the tab strip, which comes
        # first in the window now. Queued before the library questions,
        # so the cursor goes back there when a question closes: queued
        # after, it would run while the question was still open and
        # pull the cursor out from under it.
        wx.CallAfter(self._focus_story_list_search)
        # Deferred so the main window paints first — a modal dialog
        # popping up during the paint cycle looks like a crash.
        wx.CallAfter(self._library_questions_at_start)
        self._start_watchlist_poller()

    def stop_timers(self) -> None:
        """Stop the window's timers, for a window built quiet and destroyed without closing (ficary/translation_check.py)."""
        for name in ("_log_timer", "_clip_timer", "_update_timer"):
            timer = getattr(self, name, None)
            if timer is not None:
                timer.Stop()

    def _build_ui(self):
        root = wx.Panel(self)
        self._root_panel = root
        root_sizer = wx.BoxSizer(wx.VERTICAL)
        pad = 6

        # ── Add Story window ──────────────────────────────────
        # The whole download form lives in a persistent, hidden child
        # window (File → Add Story, Ctrl+D) so the main window stays a
        # clean library view. Built ONCE here and only ever
        # shown/hidden, never destroyed: dozens of code paths hold
        # references to these controls (_snapshot_download_params,
        # _load_prefs, apply_preferences, the clipboard watcher), and
        # they all keep working because the widgets outlive the window
        # being dismissed.
        self.add_story_frame = wx.Frame(
            self, title=_("Add Story"),
            style=wx.DEFAULT_FRAME_STYLE & ~(wx.MINIMIZE_BOX | wx.MAXIMIZE_BOX),
        )
        form = wx.Panel(self.add_story_frame)
        self._add_story_panel = form
        form_sizer = wx.BoxSizer(wx.VERTICAL)

        self._build_download_controls(form, form_sizer, pad)

        # ── Shared options (format / filename / output folder) ─
        opts = wx.BoxSizer(wx.HORIZONTAL)

        opts.Add(wx.StaticText(form, label=_("&Format:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.format_ctrl = wx.Choice(form, choices=["epub", "html", "txt", "audio"])
        self.format_ctrl.SetSelection(0)
        self.format_ctrl.SetName(_("Format"))
        set_help(
            self.format_ctrl,
            _("Output format: EPUB or HTML e-book, plain text, or a chaptered "
            "M4B audiobook. Choosing audio reveals the voice options."),
        )
        opts.Add(self.format_ctrl, 0, wx.RIGHT, 16)

        opts.Add(wx.StaticText(form, label=_("Filename te&mplate:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.name_ctrl = wx.TextCtrl(form, value="{title} - {author}", size=(200, -1))
        self.name_ctrl.SetName(_("Filename template"))
        set_help(
            self.name_ctrl,
            _("How the saved file is named, using fields like {title} and "
            "{author}. The format's extension is added automatically."),
        )
        opts.Add(self.name_ctrl, 1)

        form_sizer.Add(opts, 0, wx.EXPAND | wx.ALL, pad)

        # Extra export options row. It wraps where the window is narrower
        # than all of it, as when the window has been fitted to a small
        # screen; one row would be cut off at the right-hand edge.
        # Not EXTEND_LAST_ON_EACH_LINE, the default: it stretches the last
        # button on each line to the end of it.
        opts2 = wx.WrapSizer(wx.HORIZONTAL, wx.REMOVE_LEADING_SPACES)
        self.hr_stars_ctrl = wx.CheckBox(
            form,
            label=(
                _("Mark s&cene breaks clearly "
                "(* * * in text, a silence pause in audiobooks)")
            ),
        )
        self.hr_stars_ctrl.SetName(
            _("Mark scene breaks clearly — asterisks in text output, "
            "silence pause in audiobook output")
        )
        set_help(
            self.hr_stars_ctrl,
            _("Make scene breaks obvious: a * * * line in text and e-book "
            "output, and a short silence in audiobooks."),
        )
        opts2.Add(self.hr_stars_ctrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 16)
        self.strip_notes_ctrl = wx.CheckBox(
            form, label=_("Strip &author's notes (A/N paragraphs)")
        )
        self.strip_notes_ctrl.SetName(_("Strip author's notes"))
        set_help(
            self.strip_notes_ctrl,
            _("Remove author's-note paragraphs (A/N, beta thanks, review "
            "shout-outs) from the story text before saving."),
        )
        opts2.Add(self.strip_notes_ctrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 16)

        # LLM backstop: paired with the regex strip. Enabled
        # independently of the audiobook attribution backend so a
        # user can run a paid-API LLM on HTML/EPUB exports without
        # inheriting the audiobook narrator path.
        self.llm_strip_notes_ctrl = wx.CheckBox(
            form, label=_("Use AI to catch missed A/N (s&lower)")
        )
        self.llm_strip_notes_ctrl.SetName(_("Use AI to catch missed author's notes"))
        self.llm_strip_notes_ctrl.SetToolTip(
            _("Run the configured AI model over each chapter after the regex "
            "pass. Catches notes the regex misses but adds one "
            "round-trip per chapter — local Ollama is free but slow, "
            "paid APIs charge per token. Results are cached per story "
            "so re-exports don't re-spend. Click 'AI settings…' to "
            "pick the provider/model.")
        )
        opts2.Add(self.llm_strip_notes_ctrl, 0, wx.ALIGN_CENTER_VERTICAL)

        # FicHub, Combine-series, and the two site cookies moved to
        # Preferences → Downloads (round-10 declutter): set-once options
        # that were costing every download a tab stop. The download
        # snapshot reads them from prefs now.

        # Always-visible shortcut to the LLM settings dialog. The
        # audio toolbar has its own copy that surfaces only when
        # Format=audio + Attribution=LLM, but the A/N strip above
        # works for every export format — the user has to be able
        # to reach the dialog from HTML/EPUB/TXT mode too.
        self.llm_settings_main_btn = wx.Button(
            form, label=_("AI settin&gs…"),
        )
        self.llm_settings_main_btn.SetName(_("Open AI settings"))
        self.llm_settings_main_btn.SetToolTip(
            _("Configure the AI model used by the A/N option to the "
            "left (and by audiobook speaker detection when "
            "Format is audio and Attribution is AI).")
        )
        self.llm_settings_main_btn.Bind(wx.EVT_BUTTON, self._on_llm_settings)
        opts2.Add(
            self.llm_settings_main_btn, 0,
            wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 8,
        )
        form_sizer.Add(opts2, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, pad)

        # ── Audiobook settings (visible only when Format = audio) ────
        from . import attribution as _attribution_module
        self._attribution_module = _attribution_module
        self.audio_panel = wx.Panel(form)
        # Two rows of their own: the settings, then the buttons. As one
        # row they set the window's width, 1,225 pixels on Linux; as a
        # row that wraps, inside this panel, its second line was cut off
        # on Windows, since the panel's height took no account of it.
        # The controls are made in the same order either way.
        audio_sizer = wx.BoxSizer(wx.VERTICAL)
        audio_settings = wx.BoxSizer(wx.HORIZONTAL)
        audio_actions = wx.BoxSizer(wx.HORIZONTAL)

        audio_settings.Add(
            wx.StaticText(self.audio_panel, label=_("Speech &rate:")),
            0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4,
        )
        # Its own size: a fixed 70 pixels left no room for the plus and
        # minus buttons on Linux.
        self.speech_rate_ctrl = wx.SpinCtrl(
            self.audio_panel, min=-50, max=100, initial=0,
        )
        self.speech_rate_ctrl.SetName(_("Speech rate percent"))
        self.speech_rate_ctrl.SetToolTip(
            _("Integer percent delta applied to every TTS call. "
            "Example: -20 for 20% slower, +30 for 30% faster.")
        )
        audio_settings.Add(self.speech_rate_ctrl, 0, wx.RIGHT, 4)
        audio_settings.Add(
            wx.StaticText(self.audio_panel, label=_("% ")),
            0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 16,
        )

        audio_settings.Add(
            wx.StaticText(self.audio_panel, label=_("Attributio&n:")),
            0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4,
        )
        # Friendly display labels — the backend key is the lowercase
        # first token so they round-trip cleanly.
        self._attribution_choices = list(_attribution_module.available())
        display_labels = [
            _(_attribution_module.BACKENDS[b]["display"])
            for b in self._attribution_choices
        ]
        self.attribution_ctrl = wx.Choice(self.audio_panel, choices=display_labels)
        self.attribution_ctrl.SetSelection(0)
        self.attribution_ctrl.SetName(_("Attribution backend"))
        set_help(
            self.attribution_ctrl,
            _("How ficary decides who's speaking each line, to give "
            "characters their own voices: Built-in (fast, no download), "
            "fastcoref or BookNLP (neural models), or AI (most accurate, "
            "needs a local or remote model)."),
        )
        self.attribution_ctrl.Bind(wx.EVT_CHOICE, self._on_attribution_change)
        audio_settings.Add(self.attribution_ctrl, 0, wx.RIGHT, 4)

        # Secondary dropdown for backends with size variants (BookNLP).
        # Paired with a caption StaticText so both can be hidden together.
        self.size_label = wx.StaticText(self.audio_panel, label=_("Si&ze:"))
        audio_settings.Add(self.size_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        self.attribution_size_ctrl = wx.Choice(self.audio_panel, choices=[])
        self.attribution_size_ctrl.SetName(_("Attribution model size"))
        set_help(
            self.attribution_size_ctrl,
            _("Model size for backends that offer variants (BookNLP): the "
            "small model is faster and lighter, the big model is more "
            "accurate but a larger download."),
        )
        self.attribution_size_ctrl.Bind(wx.EVT_CHOICE, self._on_size_change)
        audio_settings.Add(self.attribution_size_ctrl, 0, wx.RIGHT, 8)

        self.attribution_status = wx.StaticText(self.audio_panel, label="")
        self.attribution_status.SetName(_("Attribution status"))
        audio_settings.Add(self.attribution_status, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)

        self.attribution_install_btn = wx.Button(
            self.audio_panel, label=_("&Install..."),
        )
        self.attribution_install_btn.SetName(_("Install attribution model"))
        set_help(
            self.attribution_install_btn,
            _("Download and install the model files the selected attribution "
            "backend needs. Enabled when the backend isn't installed yet."),
        )
        self.attribution_install_btn.Bind(wx.EVT_BUTTON, self._on_install_attribution)
        audio_actions.Add(self.attribution_install_btn, 0, wx.RIGHT, 4)

        # LLM-only "Settings..." button — opens a modal for provider /
        # model / API key / endpoint. Hidden unless the LLM backend is
        # selected so the audio toolbar stays uncluttered for everyone
        # using the heuristic / neural backends.
        self.llm_settings_btn = wx.Button(
            self.audio_panel, label=_("AI s&ettings..."),
        )
        self.llm_settings_btn.SetName(_("AI settings"))
        set_help(
            self.llm_settings_btn,
            _("Set the AI provider, model, API key and endpoint used by AI "
            "speaker detection."),
        )
        self.llm_settings_btn.Bind(wx.EVT_BUTTON, self._on_llm_settings)
        audio_actions.Add(self.llm_settings_btn, 0, wx.RIGHT, 4)
        self.llm_settings_btn.Hide()

        # Multi-provider TTS controls — pick which providers contribute
        # voices to the synthesis pool, and a button to install Piper /
        # download voices on first use.
        self.tts_providers_btn = wx.Button(
            self.audio_panel, label=_("&TTS providers..."),
        )
        self.tts_providers_btn.SetName(_("Manage TTS providers"))
        set_help(
            self.tts_providers_btn,
            _("Choose which text-to-speech providers supply narrator and "
            "character voices (Microsoft Edge online voices, offline "
            "Piper voices), and install Piper."),
        )
        self.tts_providers_btn.Bind(wx.EVT_BUTTON, self._on_tts_providers)
        audio_actions.Add(self.tts_providers_btn, 0, wx.RIGHT, 4)

        # Upload the finished M4B to Audiobookshelf (server + token
        # configured in Preferences → Audiobookshelf). Persisted so the
        # choice sticks across sessions.
        from .prefs import KEY_ABS_AUTO_SEND
        self.abs_send_ctrl = wx.CheckBox(
            self.audio_panel, label=_("Send to Audioboo&kshelf"))
        self.abs_send_ctrl.SetName(_("Upload finished audiobook to Audiobookshelf"))
        set_help(
            self.abs_send_ctrl,
            _("After the audiobook is built, upload it to the Audiobookshelf "
            "server configured in Preferences → Audiobookshelf."),
        )
        self.abs_send_ctrl.SetValue(self.prefs.get_bool(KEY_ABS_AUTO_SEND))
        self.abs_send_ctrl.Bind(
            wx.EVT_CHECKBOX,
            lambda e: self.prefs.set_bool(
                KEY_ABS_AUTO_SEND, self.abs_send_ctrl.GetValue()),
        )
        audio_actions.Add(self.abs_send_ctrl, 0, wx.ALIGN_CENTER_VERTICAL)

        # Track the currently-displayed size keys so we can map the
        # Choice's selection index back to a backend-specific size name.
        self._size_keys_shown = []

        audio_sizer.Add(audio_settings, 0, wx.EXPAND)
        audio_sizer.Add(audio_actions, 0, wx.TOP, 4)
        self.audio_panel.SetSizer(audio_sizer)
        form_sizer.Add(self.audio_panel, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, pad)

        self.format_ctrl.Bind(wx.EVT_CHOICE, self._on_format_change)
        self._update_audio_panel_visibility()
        self._refresh_attribution_status()

        out_sizer = wx.BoxSizer(wx.HORIZONTAL)
        out_sizer.Add(wx.StaticText(form, label=_("&Save to:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        # No hardcoded default: an empty Save-to plus no configured
        # library forces the "choose your library folder" prompt on the
        # first download (see _require_save_target). The old
        # ``~/Downloads`` default silently sent downloads into the
        # portable app folder on frozen Windows builds, where
        # ``portable.setup_env`` redirects HOME to the exe dir.
        self.output_ctrl = wx.TextCtrl(form)
        self.output_ctrl.SetName(_("Save to folder"))
        set_help(
            self.output_ctrl,
            _("Folder the finished file is saved to. If you've set a library "
            "folder, downloads are sorted into it automatically instead."),
        )
        out_sizer.Add(self.output_ctrl, 1, wx.RIGHT, 4)

        browse_btn = wx.Button(form, label=_("&Browse..."))
        set_help(browse_btn, _("Pick the save-to folder with a folder chooser."))
        browse_btn.Bind(wx.EVT_BUTTON, self._on_browse)
        out_sizer.Add(browse_btn, 0)

        form_sizer.Add(out_sizer, 0, wx.EXPAND | wx.ALL, pad)

        # Finalise the Add Story window: size to its content, keep it
        # hidden until asked for, and make its close button hide it
        # rather than destroy it (the controls must survive to be read
        # by the download snapshot / prefs sync). Escape hides it too.
        form.SetSizer(form_sizer)
        # Size the window with the audio panel visible so switching
        # Format to "audio" later never clips the voice controls; then
        # restore its real visibility for the default (non-audio) format.
        self.audio_panel.Show(True)
        form.Layout()
        self.add_story_frame.SetClientSize(form.GetBestSize())
        fit_on_screen(self.add_story_frame)
        self._update_audio_panel_visibility()
        self.add_story_frame.Bind(wx.EVT_CLOSE, self._hide_add_story)
        _hide_id = wx.NewIdRef()
        self.add_story_frame.Bind(
            wx.EVT_MENU, self._hide_add_story, id=int(_hide_id),
        )
        self.add_story_frame.SetAcceleratorTable(wx.AcceleratorTable([
            (wx.ACCEL_NORMAL, wx.WXK_ESCAPE, int(_hide_id)),
        ]))

        # ── Three tabs: Library, Search, Watchlist ───────────
        # (And a fourth, Reader, while a story is open: _show_reader.)
        # The search (a window per site until 2.20.38, one window after)
        # and the watchlist were windows of their own until Matt asked
        # whether Ficary should open so many (2026-11-30). As tabs they
        # sit beside the story list; Ctrl+Tab, Ctrl+Page Down and Page
        # Up, and the menus' Ctrl+L, Ctrl+1 to 5 and Ctrl+W move between
        # them. The tabs own all the vertical stretch; the status pane and
        # status bar below are shared. A download refreshes the story
        # list via _refresh_library_panel once the file is auto-indexed.
        from .library.browser import LibraryPanel
        self.notebook = wx.Notebook(root)
        self.notebook.SetName(_("Ficary's tabs"))
        self.library_panel = LibraryPanel(self.notebook, self, self.prefs)
        self.notebook.AddPage(self.library_panel, _("Library"))
        self.search_area = SearchArea(self.notebook, self, on_site_shown=self._on_search_site_shown)
        self.notebook.AddPage(self.search_area, _("Search"))
        # The Watchlist tab's panel is made into this the first time the
        # tab shows (see _show_watchlist_tab).
        self._watchlist_holder = wx.Panel(self.notebook)
        self._watchlist_holder.SetSizer(wx.BoxSizer(wx.VERTICAL))
        self.notebook.AddPage(self._watchlist_holder, _("Watchlist"))
        for page in (self.library_panel, self.search_area, self._watchlist_holder):
            page.Bind(wx.EVT_CHILD_FOCUS, lambda event, page=page: self._remember_tab_focus(event, page))
        self.notebook.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, self._on_tab_changed)
        root_sizer.Add(self.notebook, 1, wx.EXPAND | wx.ALL, pad)

        # ── Status log ───────────────────────────────────────
        # Log level, "Save log to file", and "Open log folder" live in
        # the View menu instead of cluttering the status row.
        # Backing state is held on these attributes so _apply_logging_config
        # can stay source-of-truth regardless of where the user toggled.
        self._log_level_idx = _LOG_LEVELS.index("INFO")
        self._log_to_file_enabled = False

        root_sizer.Add(
            wx.StaticText(root, label=_("S&tatus:")),
            0, wx.LEFT | wx.TOP | wx.RIGHT, pad,
        )

        # Fixed-height strip now that the library list owns the stretch:
        # the log is a status ticker at the bottom, not the main surface.
        self.log_ctrl = wx.TextCtrl(
            root,
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_DONTWRAP,
            size=(-1, 130),
        )
        self.log_ctrl.SetName(_("Status log"))
        set_help(
            self.log_ctrl,
            _("Live progress and messages for the current job — download "
            "progress, chapter counts, and any errors. Read-only."),
        )
        root_sizer.Add(self.log_ctrl, 0, wx.EXPAND | wx.ALL, pad)

        # Logging plumbing: bridge Python's root logger to _log() so
        # scraper / updater / TTS log records show up in the status pane
        # and the (optional) file, and detach on shutdown so a closed
        # app doesn't chase a dead wx.CallAfter.
        self._wx_log_handler = None
        self._file_log_handler = None

        root.SetSizer(root_sizer)

        self._log_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_log_flush, self._log_timer)
        self._log_timer.Start(_LOG_FLUSH_INTERVAL_MS)

        # What's happening now, in a sentence, for NVDA+End. Chapter
        # progress goes there rather than into the status log, where it
        # buried the name of the story it belonged to.
        self.status_bar = add_activity_status_bar(self)
        # On the Reader tab the bar starts with the chapter being read.
        self.status_bar.lead = self._status_bar_lead

        # No frame-level accelerator table: the download/update/watch
        # buttons moved into the Add Story window, taking their old
        # Ctrl+D/U/W with them. Ctrl+D now opens Add Story via a File
        # menu item; Update File keeps its own menu accelerator.
        #
        # Menu bar — built after the log handlers exist (the View menu
        # toggles them).
        self._build_menu_bar()
        # The Library tab shows first, with its keys.
        self._show_whether_reading()

        # Timer for clipboard polling (2 second interval)
        self._clip_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_clip_timer, self._clip_timer)

        # Closing the window tidies up in _on_close. Destroying it
        # without closing (code that calls Destroy() directly, as the
        # tests do) skipped all of that, and a wx.Timer still running
        # when its owner is deleted fires into freed memory: the test
        # suite died with a bus error, then a segfault, once enough
        # windows had been made and destroyed that way.
        self._own_window_id = self.GetId()
        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_window_destroy)

    def _build_download_controls(self, panel, sizer, pad):
        sizer.Add(
            wx.StaticText(panel, label=_("Story &URL or ID:")),
            0, wx.LEFT | wx.TOP, pad,
        )
        self.url_ctrl = wx.TextCtrl(panel, style=wx.TE_PROCESS_ENTER)
        self.url_ctrl.SetName(_("Story URL or ID"))
        set_help(
            self.url_ctrl,
            _("Paste a story link from any supported site, or a bare "
            "FanFiction.net story id. Press Enter to download. ficary works "
            "out which site the link belongs to."),
        )
        self.url_ctrl.Bind(wx.EVT_TEXT_ENTER, self._on_download)
        sizer.Add(self.url_ctrl, 0, wx.EXPAND | wx.ALL, pad)

        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)

        self.dl_btn = wx.Button(panel, label=_("&Download"))
        self.dl_btn.SetDefault()
        set_help(
            self.dl_btn,
            _("Download the story in the URL box using the format and options "
            "above (Ctrl+D)."),
        )
        self.dl_btn.Bind(wx.EVT_BUTTON, self._on_download)
        btn_sizer.Add(self.dl_btn, 0, wx.RIGHT, 8)

        self.update_btn = wx.Button(panel, label=_("U&pdate Existing File..."))
        set_help(
            self.update_btn,
            _("Pick a story file you've already downloaded and fetch any new "
            "chapters into it."),
        )
        self.update_btn.Bind(wx.EVT_BUTTON, self._on_update)
        btn_sizer.Add(self.update_btn, 0, wx.RIGHT, 8)

        self.watch_btn = wx.ToggleButton(panel, label=_("&Watch Clipboard"))
        self.watch_btn.SetName(_("Watch Clipboard toggle"))
        set_help(
            self.watch_btn,
            _("When on, ficary watches the clipboard and offers to download "
            "any supported story link you copy (Ctrl+W)."),
        )
        self.watch_btn.Bind(wx.EVT_TOGGLEBUTTON, self._on_watch_toggle)
        btn_sizer.Add(self.watch_btn, 0, wx.RIGHT, 8)

        self.voices_btn = wx.Button(panel, label=_("Preview &Voices..."))
        self.voices_btn.SetName(_("Preview character voices"))
        set_help(
            self.voices_btn,
            _("Hear a sample of the narrator and character voices before "
            "rendering a full audiobook."),
        )
        self.voices_btn.Bind(wx.EVT_BUTTON, self._on_preview_voices)
        btn_sizer.Add(self.voices_btn, 0, wx.RIGHT, 8)

        # Stops every download and audiobook in progress, like File >
        # Stop downloads. It was "Cancel render" and stopped only
        # audiobooks: a download, which on FanFiction.net can take ten
        # minutes or more, could not be stopped short of closing the
        # program. Always enabled, so it stays in the Tab order; with
        # nothing running it says so.
        self._render_cancel = None
        # Every in-flight render's cancel event. Concurrent per-site
        # downloads can each be exporting audio, and a single pointer
        # meant the first one to finish cleared the other's event and
        # disabled the shared button while it was still running.
        self._render_cancels = []
        self._render_cancel_lock = threading.Lock()
        self.cancel_render_btn = wx.Button(panel, label=_(STOP_BUTTON_LABEL))
        self.cancel_render_btn.SetName(_("Stop downloads and audiobooks in progress"))
        set_help(
            self.cancel_render_btn,
            _("Stop every download and audiobook in progress. A story stops "
            "at the end of the chapter it is on and an audiobook after the "
            "piece it is speaking, so no half-written files are left. "
            "Chapters already fetched are kept, so trying again carries on "
            "from there. File > Stop downloads (Ctrl+.) does the same."),
        )
        self.cancel_render_btn.Bind(wx.EVT_BUTTON, self._on_stop)
        btn_sizer.Add(self.cancel_render_btn, 0)

        sizer.Add(btn_sizer, 0, wx.ALL, pad)

    def _cancel_renders(self) -> int:
        """Ask every audiobook render in progress to stop. Returns how
        many were asked.

        With concurrent per-site downloads there can be more than one,
        and one shared button cannot mean "the one you were thinking
        of", so it means all of them."""
        with self._render_cancel_lock:
            pending = [c for c in self._render_cancels if not c.is_set()]
        for cancel in pending:
            cancel.set()
        return len(pending)

    def _stop_requested(self, params) -> bool:
        """True once Stop has been pressed since ``params`` was taken.
        A snapshot from before this existed, or a stand-in without the
        field, is never stopped."""
        taken_at = getattr(params, "stop_generation", None)
        if not isinstance(taken_at, int):
            return False
        return taken_at < self._stop_generation

    def _raise_if_stopped(self, params) -> None:
        if self._stop_requested(params):
            raise DownloadCancelled("Stopped part-way through the story.")

    def _on_stop(self, event=None):
        """Stop every download and audiobook in progress: the Add Story
        window's Stop button and File > Stop downloads.

        Downloads still waiting in a queue are dropped. A story being
        downloaded stops at the end of its current chapter (each
        progress report checks), a batch stops with it, an audiobook
        stops after the piece it is speaking, and a running library
        update stops as its Cancel button would stop it. A search stops
        as its Stop Search button would stop it. Chapters already
        fetched stay in the download cache.
        """
        # The round of the check for new chapters in progress stops too,
        # quietly. The next round comes on schedule; switching the check
        # off is in Preferences.
        self._cancel_story_check()
        with self._stop_lock:
            self._stop_generation += 1
            waiting = [f for f in self._own_download_futures if not f.done()]
        dropped = sum(1 for future in waiting if future.cancel())
        running = sum(1 for future in waiting if not future.cancelled() and not future.done())
        batch_running = bool(
            getattr(self, "_global_busy", False)
            and getattr(self, "_busy_kind", None) in ("download", "preview")
        )
        renders = self._cancel_renders()
        library_update = False
        try:
            library_update = bool(self.library_jobs.cancel_running_update())
        except Exception:  # noqa: BLE001 - nothing may stop Stop
            logger.debug("Could not stop the library update", exc_info=True)
        searches = []
        try:
            searches = self.search_area.stop_searches()
        except Exception:  # noqa: BLE001 - nothing may stop Stop
            logger.debug("Could not stop the search", exc_info=True)
        self._log(_stop_summary(
            running=running, batch_running=batch_running, dropped=dropped,
            renders=renders, library_update=library_update, searches=searches,
        ))

    # ── Helpers ───────────────────────────────────────────────

    def _announce(self, text: str) -> None:
        """Have the screen reader say ``text`` when a job finishes, if the
        setting is on (ficary.announce: only ever through a screen
        reader, never the computer's own voice). Said as well as the
        status pane line, never instead of it. Safe from any thread."""
        from . import prefs as _p

        try:
            if not self.prefs.get_bool(_p.KEY_ANNOUNCE_FINISHED):
                return
        except Exception:  # noqa: BLE001 - settings being saved or gone
            return
        from .announce import announce

        # Status lines can start with a blank line for the pane's sake.
        announce(text.strip())

    def _announce_now(self, text: str) -> None:
        """Have the screen reader say ``text`` whatever the setting for finished jobs: it answers a command just given, which nothing else on the screen says. Safe from any thread."""
        from .announce import announce

        announce(text.strip())

    def _reply(self, text: str) -> None:
        """Answer a command that found nothing to do, or can't be done just now, with why: a line in the status pane, said by the screen reader whatever the setting for finished jobs. These were boxes to close until Matt asked for fewer (2026-11-30); a question, or a failure that needs something done about it, is still a box. Safe from any thread."""
        self._log_as_is(text)
        self._announce_now(text)

    def _show_early_warnings(self) -> None:
        """Stop holding warnings, and put the ones logged while the window
        was being built into the status pane, through the pane's own
        handler so the chosen log level still applies."""
        early = getattr(self, "_early_warnings", None)
        if early is None:
            return
        self._early_warnings = None
        logging.getLogger().removeHandler(early)
        handler = getattr(self, "_wx_log_handler", None)
        if handler is None:
            return
        for record in early.held:
            handler.handle(record)

    def _log(self, msg):
        # Auto-prefix log lines emitted on a per-site queue worker so
        # the shared status pane stays readable when two sites are
        # downloading concurrently. Messages from the main thread and
        # from ad-hoc background threads (probe pools, TTS) fall
        # through unprefixed.
        site = site_from_thread_name(threading.current_thread().name)
        if site:
            msg = f"[{site_display_name(site)}] {msg}"
        with self._log_lock:
            self._log_queue.append(msg + "\n")

    def _log_as_is(self, msg):
        """A status pane line without the site's name in front, whichever thread it comes from: a library update's lines each name their story, so Matt dropped the site's (2026-11-24). Safe from any thread."""
        with self._log_lock:
            self._log_queue.append(msg + "\n")

    def _tell_about_status_bar_once(self) -> None:
        """Say where download progress is, the first time anything downloads. Worker-thread safe."""
        with self._log_lock:
            if self._told_about_status_bar:
                return
            self._told_about_status_bar = True
        self._log(STATUS_BAR_HINT)

    def _chapter_progress(self, job, doing: str, params):
        """The progress callback a download hands its site: each chapter goes to the status bar, as part of ``doing``, instead of a line in the status log, where a story's chapters buried its name. Stop is honoured between chapters."""
        def progress(current, total, title, cached):
            job.say(f"{doing}, chapter {current} of {total}.")
            self._raise_if_stopped(params)
        return progress

    def _export_line(self, line: str) -> None:
        """A line from the exporter. The AI note check says something about every chapter; the exporter logs those lines itself, so they stay out of the status log, where they buried the story's name. Its one-line tally at the end still goes in."""
        if line.lstrip().startswith("[AI notes]"):
            return
        self._log(line)

    # ── Logging controls ─────────────────────────────────────

    def _log_dir(self) -> Path:
        """Directory for log files.

        A custom folder set in Preferences (``KEY_LOG_DIR``) wins when
        it's usable — handy for pointing logs at a synced/shared folder.
        Falls back silently to the default (``<portable>/logs``) when the
        pref is blank or the folder can't be created / isn't writable:
        logging must never fail to start over a bad path. Portable build
        keeps the default next to the exe so logs travel with the
        install; dev/pip uses the same dotfile root as other state.
        """
        from . import portable
        prefs = getattr(self, "prefs", None)
        if prefs is not None:
            from . import prefs as _p
            custom = (prefs.get(_p.KEY_LOG_DIR) or "").strip()
            if custom:
                try:
                    d = Path(custom).expanduser()
                    d.mkdir(parents=True, exist_ok=True)
                    if os.access(d, os.W_OK):
                        return d
                except OSError:
                    pass  # unusable custom dir → fall through to default
        d = portable.portable_root() / "logs"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _log_file(self) -> Path:
        return self._log_dir() / "ficary.log"

    def _apply_logging_config(self):
        """Reconfigure root-logger handlers from the current state.

        Called after a level change, a file-toggle, and once at
        startup after prefs load. Idempotent: detaches any handlers
        it previously attached before re-attaching fresh ones.
        Reads ``self._log_level_idx`` / ``self._log_to_file_enabled``
        rather than wx controls so it works the same whether the user
        toggled via the View menu or via loaded prefs.
        """
        root = logging.getLogger()
        level_name = _LOG_LEVELS[self._log_level_idx]
        level = getattr(logging, level_name, logging.INFO)
        root.setLevel(level)

        # Cap third-party loggers at INFO even when the user picks DEBUG.
        # Without this, 90%+ of a DEBUG log is HF filelock polling,
        # httpcore/httpx request tracing from BookNLP's model fetch, and
        # asyncio proactor churn — none of it ficary's own output, and
        # it makes real diagnosis painful because the signal drowns.
        noisy_level = max(level, logging.INFO)
        for noisy in (
            "filelock", "asyncio",
            "urllib3", "httpcore", "httpcore.http11", "httpcore.connection",
            "httpx", "h5py._conv",
        ):
            logging.getLogger(noisy).setLevel(noisy_level)

        fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")

        if self._wx_log_handler is None:
            self._wx_log_handler = _WxLogHandler(self._log)
            self._wx_log_handler.setFormatter(logging.Formatter("%(message)s"))
            root.addHandler(self._wx_log_handler)
        # The status log shows the normal level at most: Debug adds detail
        # to the log file only (chosen by the maintainer, 2026-11-24). At
        # Debug the status log also got Ficary's internal notes, a line
        # per chapter from FanFiction.net among them, which is what the
        # status bar was meant to take out of it.
        self._wx_log_handler.setLevel(max(level, logging.INFO))

        want_file = self._log_to_file_enabled
        have_file = self._file_log_handler is not None
        if want_file and not have_file:
            try:
                from .logging_utils import LogFile

                fh = LogFile(
                    self._log_file(),
                    max_bytes=_LOG_FILE_MAX_BYTES,
                    backup_count=_LOG_FILE_BACKUPS,
                )
                fh.setFormatter(fmt)
                fh.setLevel(level)
                root.addHandler(fh)
                self._file_log_handler = fh
                self._log(f"(Logging to {self._log_file()})")
            except OSError as exc:
                self._log(f"(Could not open log file: {exc})")
                self._log_to_file_enabled = False
                if getattr(self, "_log_to_file_item", None) is not None:
                    self._log_to_file_item.Check(False)
        elif not want_file and have_file:
            root.removeHandler(self._file_log_handler)
            try:
                self._file_log_handler.close()
            except Exception:
                pass
            self._file_log_handler = None
        elif have_file:
            self._file_log_handler.setLevel(level)

    def _detach_log_handlers(self):
        """Remove our handlers from the root logger on shutdown."""
        root = logging.getLogger()
        for attr in ("_wx_log_handler", "_file_log_handler"):
            h = getattr(self, attr, None)
            if h is None:
                continue
            root.removeHandler(h)
            try:
                h.close()
            except Exception:
                pass
            setattr(self, attr, None)

    def _set_log_level_idx(self, idx):
        """Common path for View menu clicks and prefs-loaded startup."""
        from . import prefs as _p
        self._log_level_idx = idx
        self._apply_logging_config()
        self.prefs.set(_p.KEY_LOG_LEVEL, _LOG_LEVELS[idx])

    def _set_log_to_file(self, enabled):
        from . import prefs as _p
        self._log_to_file_enabled = bool(enabled)
        self._apply_logging_config()
        self.prefs.set_bool(_p.KEY_LOG_TO_FILE, self._log_to_file_enabled)

    def _on_open_log_folder(self, event):
        folder = self._log_dir()
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(folder))  # noqa: S606
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(folder)])
            else:
                subprocess.Popen(["xdg-open", str(folder)])
        except OSError as exc:
            wx.MessageBox(
                f"Could not open {folder}: {exc}",
                "Open log folder",
                wx.OK | wx.ICON_WARNING,
                parent=self,
            )

    def _on_log_flush(self, event):
        if not self._log_queue:
            return
        with self._log_lock:
            chunk = "".join(self._log_queue)
            self._log_queue.clear()
        if not chunk:
            return
        self.log_ctrl.AppendText(chunk)
        line_count = self.log_ctrl.GetNumberOfLines()
        if line_count > _LOG_MAX_LINES:
            cut_line = line_count - _LOG_TRIM_TO_LINES
            cut_pos = self.log_ctrl.XYToPosition(0, cut_line)
            if cut_pos > 0:
                self.log_ctrl.Remove(0, cut_pos)

    @property
    def _downloading(self) -> bool:
        """Legacy compatibility shim: True when *anything* is running.

        Callers scattered across the search frames and clipboard
        watcher still ask "is the app busy?" with this check. Per-site
        downloads (single URLs, library update-all) no longer disable
        buttons, but they do count toward busy for the close-confirm
        dialog and the "don't start another batch/search" guards.
        """
        return self._global_busy or bool(self._active_sites)

    def _has_active_background_work(self) -> bool:
        """True if a download/search/preview/batch is still running.

        Shared by the close-confirmation dialog and the update guard
        so both surfaces protect the same set of in-flight operations.
        """
        return self._global_busy or bool(self._active_sites)

    @_downloading.setter
    def _downloading(self, _value):  # pragma: no cover — legacy shim
        # The old code assigned ``self._downloading = True/False``
        # directly. State now derives from ``_global_busy`` plus the
        # queue snapshot, so those writes silently no-op.
        pass

    def _set_busy(self, busy, kind=None, owner=None):
        """Toggle the *global* busy flag — used by operations that
        don't route through the per-site download queue (searches,
        voice previews, batch picker flows, series-merge runs).
        Per-site downloads update busy state through the
        ``DownloadQueues`` listener instead, so a queued AO3 download
        does not block an FFN search or a cross-site batch.

        ``kind`` is one of ``"download"``, ``"preview"``, ``"search"``
        (or ``None`` when clearing). It drives the close-confirmation
        prompt's message so users see *what* they're cancelling, not a
        generic "work in progress" banner.

        ``owner`` identifies the operation holding busy. A caller that
        passes one may only clear busy while it still owns it, so a
        late callback from a job the user already finished with cannot
        unblock the app in the middle of a newer one. Callers that pass
        no owner keep the old unconditional behaviour.
        """
        # Flip the busy state SYNCHRONOUSLY so callers that immediately
        # read ``self._global_busy`` see the updated value. Earlier the
        # whole body ran via ``wx.CallAfter``, which meant two rapid
        # Download clicks could both observe ``_global_busy == False``
        # and both spawn workers. Bool assignment is atomic in CPython
        # so cross-thread sets are safe; only the UI refresh has to
        # marshal back to the main thread.
        if not busy and owner is not None:
            current = getattr(self, "_busy_owner", None)
            if current is not None and current is not owner:
                return
        self._global_busy = bool(busy)
        self._busy_kind = kind if busy else None
        self._busy_owner = owner if busy else None
        wx.CallAfter(self._refresh_busy_ui)

    def _refresh_busy_ui(self):
        """Re-apply button enable state from the current busy flags.

        Global operations (searches, voice previews, batch downloads)
        still disable the main buttons so the user can't triple-book
        the single thread those paths share. Per-site queue activity
        leaves the buttons enabled — a same-site click just queues
        behind the running job.
        """
        busy = self._global_busy
        try:
            self.dl_btn.Enable(not busy)
            self.update_btn.Enable(not busy)
            self.voices_btn.Enable(not busy)
        except RuntimeError:
            return
        try:
            self.search_area.apply_busy(busy)
        except Exception:
            pass

    def _on_site_queue_change(self, site_name, active, pending):
        """``DownloadQueues`` listener — fires on the worker thread
        whenever a site's job counts change. Marshals to the main
        thread before mutating shared state or touching wx controls.
        """
        def _apply():
            if active == 0 and pending == 0:
                self._active_sites.pop(site_name, None)
            else:
                self._active_sites[site_name] = (active, pending)
        try:
            wx.CallAfter(_apply)
        except RuntimeError:
            # wx teardown race — the listener will be removed on
            # close, but an in-flight notification can still land
            # here. Nothing sensible to do besides drop it.
            pass

    def _enqueue_site_job(self, url, job_fn, *, kind="download",
                          params=None, update_path=None):
        """Queue ``job_fn`` on the per-site worker for ``url``'s host.

        The body runs on a ``dlq-<site>`` thread, so any ``self._log``
        lines the job emits get an automatic ``[<site>] `` prefix from
        the thread-name check in ``_log``. Returns the ``Future`` so
        callers that need to wait on completion (library update-all)
        can await it.
        """
        from .sites import canonical_url, detect_scraper

        scraper_cls = detect_scraper(url)
        site_name = getattr(scraper_cls, "site_name", "unknown")
        # Make queueing visible: a click on Download for a site that's
        # already busy does nothing obvious today, which made this
        # feel like a broken button. Log the queue position so users
        # see their click took effect.
        snapshot = DownloadQueues.snapshot().get(site_name)
        if snapshot is not None:
            active, pending = snapshot
            if active + pending > 0:
                self._log(
                    f"Queued on {site_display_name(site_name)}: {url} "
                    f"(behind {active + pending} job"
                    f"{'s' if (active + pending) != 1 else ''})"
                )
        # Single-flight: a double-click, or a manual download of a story
        # a bulk update already queued, joins the in-flight job instead
        # of downloading it twice. The requested artifact is part of the
        # identity — same story, different format or folder, is a
        # different job.
        dedupe_key = canonical_url(url) or url
        intent = _job_intent(params, update_path)
        if intent:
            dedupe_key = f"{dedupe_key}|{intent}"
        future = DownloadQueues.enqueue(site_name, job_fn, dedupe_key=dedupe_key)
        # Only a job this window queued is Stop's to drop. One it joined
        # belongs to whoever queued it (a library update, say).
        if owns(future, job_fn):
            with self._stop_lock:
                self._own_download_futures.add(future)
            future.add_done_callback(self._forget_download_future)
        return future

    def _forget_download_future(self, future) -> None:
        with self._stop_lock:
            self._own_download_futures.discard(future)

    def _site_slot_for(self, url):
        """The download slot of ``url``'s site, as a ``with`` block.

        For the paths that download on their own thread instead of
        through :meth:`_enqueue_site_job`. A queued job already holds
        its site's slot; taking it again on that thread is harmless.
        Says so in the status pane when it has to wait, since otherwise
        the download just appears to hang.
        """
        from .sites import detect_scraper

        site_name = getattr(detect_scraper(url), "site_name", "unknown")
        return site_slot(
            site_name,
            on_wait=lambda: self._log(
                f"  Waiting for another {site_display_name(site_name)} download to finish..."
            ),
        )

    def _is_batch_url(self, url) -> bool:
        """True if ``url`` fans out to a picker or multi-work flow.

        Batch URLs (AO3 bookmarks, author pages, series pages) open a
        picker dialog on the main thread and then kick off N separate
        downloads. That flow doesn't map onto the one-job-per-enqueue
        model cleanly yet, so batches stay on the legacy global-busy
        path — they block other batches/searches but still run
        concurrently with per-site single-URL downloads.
        """
        from .ao3 import AO3Scraper
        from .erotica import LiteroticaScraper
        from .sites import detect_scraper

        if AO3Scraper.is_bookmarks_url(url):
            return True
        scraper_cls = detect_scraper(url)
        scraper = scraper_cls()
        if scraper.is_forum_url(url):
            return True
        if scraper.is_author_url(url):
            return True
        if (
            AO3Scraper.is_series_url(url)
            or LiteroticaScraper.is_series_url(url)
        ):
            return True
        return False

    def _url_opens_picker(self, url) -> bool:
        """True when ``url`` is answered with a story-picker dialog
        (author page, AO3 bookmarks, AO3 marked-for-later) rather than
        an immediate fan-out. Mirrors the routing order in
        ``_run_download``; series URLs are batch but never picker."""
        from .ao3 import AO3Scraper
        from .sites import detect_scraper

        if AO3Scraper.is_bookmarks_url(url):
            return True
        if AO3Scraper.is_reading_list_url(url):
            return True
        scraper = detect_scraper(url)()
        # A forum section answers with the same story picker an author
        # page does (via the section picker first, when the URL names the
        # board rather than one of its sections).
        if scraper.is_forum_url(url):
            return True
        return scraper.is_author_url(url)

    def _on_browse(self, event):
        dlg = wx.DirDialog(
            self, "Choose output folder",
            defaultPath=self.output_ctrl.GetValue(),
        )
        if dlg.ShowModal() == wx.ID_OK:
            self.output_ctrl.SetValue(dlg.GetPath())
        dlg.Destroy()

    # ── Audiobook settings ──────────────────────────────────

    def _on_format_change(self, event):
        self._update_audio_panel_visibility()

    def _update_audio_panel_visibility(self):
        is_audio = (
            self.format_ctrl.GetString(self.format_ctrl.GetSelection()) == "audio"
        )
        self.audio_panel.Show(is_audio)
        # The audio panel lives in the Add Story window now, so relayout
        # that form — not the main frame, which no longer contains it.
        self._add_story_panel.Layout()

    def _selected_attribution_backend(self):
        idx = self.attribution_ctrl.GetSelection()
        if idx < 0 or idx >= len(self._attribution_choices):
            return "builtin"
        return self._attribution_choices[idx]

    def _refresh_attribution_status(self):
        backend = self._selected_attribution_backend()
        # The LLM backend has no install step (urllib + json from the
        # stdlib are enough); show its config button instead and hide
        # the install button.
        is_llm = backend == "llm"
        self.llm_settings_btn.Show(is_llm)
        self.attribution_install_btn.Show(not is_llm)
        self.audio_panel.Layout()
        # The status and buttons here change with the backend (an AI
        # model's name runs long), so the window grows to fit them.
        wx.CallAfter(grow_to_fit, self.add_story_frame)
        if is_llm:
            _announce_label(self.attribution_status, self._llm_status_label())
            return
        # If a previous install is still running for this backend, keep
        # the button locked and surface that state to the screen reader
        # rather than re-enabling it on every dropdown change.
        if backend in self._installing_attribution:
            _announce_label(self.attribution_status, _("(installing...)"))
            self.attribution_install_btn.Enable(False)
            self.attribution_install_btn.SetLabel(_("&Install..."))
            return
        if backend == "builtin":
            _announce_label(self.attribution_status, _("(built-in)"))
            self.attribution_install_btn.Enable(False)
            self.attribution_install_btn.SetLabel(_("&Install..."))
            return
        reason = self._attribution_module.install_unsupported_reason(backend)
        if reason:
            _announce_label(self.attribution_status, _("(install unsupported)"))
            self.attribution_install_btn.Enable(False)
            self.attribution_install_btn.SetLabel(_("&Install..."))
            return
        if self._attribution_module.is_installed(backend):
            _announce_label(self.attribution_status, _("(installed)"))
            self.attribution_install_btn.Enable(True)
            self.attribution_install_btn.SetLabel(_("Re&install..."))
        else:
            _announce_label(self.attribution_status, _("(not installed)"))
            self.attribution_install_btn.Enable(True)
            self.attribution_install_btn.SetLabel(_("&Install..."))

    def _llm_status_label(self):
        """One-line summary of the LLM config — ``provider/model`` when
        configured, ``(needs setup)`` when not. Read live from prefs so
        the dialog's Save updates the toolbar without a redraw call."""
        from . import prefs as _p

        provider = (self.prefs.get(_p.KEY_LLM_PROVIDER) or "").strip()
        model = (self.prefs.get(_p.KEY_LLM_MODEL) or "").strip()
        if not provider or not model:
            return _("(needs setup)")
        return f"({provider} / {model})"

    def _on_llm_settings(self, event):
        from .gui_dialogs import LlmSettingsDialog

        dlg = LlmSettingsDialog(self, self.prefs)
        try:
            dlg.ShowModal()
        finally:
            dlg.Destroy()
        # Status label reads from prefs — refresh after Save.
        _announce_label(self.attribution_status, self._llm_status_label())

    def _on_tts_providers(self, event):
        from .gui_dialogs import TtsProvidersDialog

        dlg = TtsProvidersDialog(self, self.prefs, log_callback=self._log)
        try:
            dlg.ShowModal()
        finally:
            dlg.Destroy()

    def _enabled_tts_providers(self) -> list[str] | None:
        """Resolve the user's TTS-provider preference into the list the
        audiobook generator wants. Empty / unset means "all installed
        providers" — the generator handles that as None."""
        from . import prefs as _p

        raw = (self.prefs.get(_p.KEY_TTS_PROVIDERS) or "").strip()
        if not raw:
            return None
        names = [n.strip().lower() for n in raw.split(",") if n.strip()]
        return names or None

    def _llm_config_for_render(self):
        """Read the saved LLM prefs and build the kwargs dict that
        ``generate_audiobook`` forwards to the LLM backend. Returns
        None when the user hasn't picked a model yet — the dispatcher
        treats that as a config error and falls back to builtin so
        the render still produces audio."""
        from . import prefs as _p

        provider = (self.prefs.get(_p.KEY_LLM_PROVIDER) or "").strip() or "ollama"
        model = (self.prefs.get(_p.KEY_LLM_MODEL) or "").strip()
        api_key = (self.prefs.get(_p.KEY_LLM_API_KEY) or "").strip()
        endpoint = (self.prefs.get(_p.KEY_LLM_ENDPOINT) or "").strip()
        if not model:
            return None
        config = {
            "provider": provider,
            "model": model,
            "api_key": api_key,
            "endpoint": endpoint,
        }
        # 0 (the default) means "fall back to env var / built-in default";
        # only forward an explicit user-set value so the env override still
        # works for users who never opened the dialog.
        try:
            timeout_pref = int(self.prefs.get(_p.KEY_LLM_REQUEST_TIMEOUT_S) or 0)
        except (TypeError, ValueError):
            timeout_pref = 0
        if timeout_pref > 0:
            config["request_timeout_s"] = timeout_pref
        return config

    def _on_attribution_change(self, event):
        self._refresh_attribution_status()
        self._refresh_size_choices()
        backend = self._selected_attribution_backend()
        if backend == "builtin":
            return
        reason = self._attribution_module.install_unsupported_reason(backend)
        if reason:
            # Frozen .exe — deliver the explanation once, cleanly.
            for line in reason.splitlines():
                self._log(line)
            return
        if not self._attribution_module.is_installed(backend):
            self._log(
                f"Attribution backend '{backend}' is not installed. "
                f"Click Install or run: ficary --install-attribution {backend}"
            )

    def _on_size_change(self, event):
        # Purely cosmetic — value is read on demand via _selected_size().
        pass

    def _refresh_size_choices(self, preferred=None):
        """Populate the size dropdown from the selected backend's sizes
        registry. Hides the size row entirely when the backend offers
        no size variants. `preferred` lets callers (e.g. prefs load)
        force a specific option if it exists in the new size list."""
        backend = self._selected_attribution_backend()
        sizes = self._attribution_module.sizes_for(backend) or {}
        if not sizes:
            self._size_keys_shown = []
            self.attribution_size_ctrl.Clear()
            self.size_label.Hide()
            self.attribution_size_ctrl.Hide()
            self.audio_panel.Layout()
            return

        keys = list(sizes.keys())
        labels = [_(sizes[k]["display"]) for k in keys]
        self._size_keys_shown = keys
        self.attribution_size_ctrl.Set(labels)
        default = preferred if preferred in keys else self._attribution_module.default_size(backend)
        if default in keys:
            self.attribution_size_ctrl.SetSelection(keys.index(default))
        else:
            self.attribution_size_ctrl.SetSelection(0)
        self.size_label.Show()
        self.attribution_size_ctrl.Show()
        self.audio_panel.Layout()

    def _selected_size(self):
        """Return the backend-specific size key (e.g. 'small', 'big')
        or None if the current backend has no size variants."""
        if not self._size_keys_shown:
            return None
        idx = self.attribution_size_ctrl.GetSelection()
        if idx < 0 or idx >= len(self._size_keys_shown):
            return self._attribution_module.default_size(
                self._selected_attribution_backend()
            )
        return self._size_keys_shown[idx]

    def _on_install_attribution(self, event):
        backend = self._selected_attribution_backend()
        if backend == "builtin":
            return
        # Switching the backend dropdown re-enables the Install button
        # in ``_refresh_attribution_status``, which lets the user click
        # Install a second time on a backend whose previous install
        # thread is still running — two concurrent pip-install workers
        # against the same backend will race over the same venv. Track
        # in-progress installs and refuse to spawn a second one.
        if backend in self._installing_attribution:
            self._log(f"{backend} install already in progress; ignoring.")
            return
        info = self._attribution_module.BACKENDS[backend]
        size = info.get("size_hint", "?")
        # In the frozen .exe we warn about the total on-disk cost
        # (embedded Python + torch + package), which is far bigger
        # than the "backend size" alone.
        import sys as _sys
        frozen = bool(getattr(_sys, "frozen", False))
        if frozen:
            footprint = (
                "Downloads ~10 MB of embedded Python on first run, then "
                "pulls torch + transformers (~300 MB) and the model "
                "package (~90 MB for fastcoref, ~150 MB for BookNLP). "
                "Everything lives in %LOCALAPPDATA%\\ficary\\neural\\."
            )
        else:
            footprint = f"Download size: {size}. This runs `pip install {info['pip_name']}`."
        msg = (
            f"Install '{backend}'?\n\n"
            f"{info.get('description', '')}\n\n"
            f"{footprint}"
        )
        if wx.MessageBox(msg, "Confirm install", wx.YES_NO | wx.ICON_QUESTION) != wx.YES:
            return

        self._log(f"\nInstalling {backend} in the background...")
        self.attribution_install_btn.Enable(False)
        _announce_label(self.attribution_status, _("(installing...)"))
        self._installing_attribution.add(backend)

        def run():
            def cb(line):
                # Marshal log lines back to the main thread.
                wx.CallAfter(self._log, line)
            try:
                ok = self._attribution_module.install(backend, log_callback=cb)
            except Exception as exc:
                # Without this guard, an unexpected raise from the pip
                # subprocess (OSError, network exception, permission
                # error) skipped the ``wx.CallAfter(self._after_install…)``
                # line below. ``_installing_attribution`` then kept the
                # backend forever and the install button stayed disabled
                # with "(installing...)" as the status — only fixable
                # by a restart.
                wx.CallAfter(
                    self._log,
                    f"Install of {backend} crashed: {exc}",
                )
                ok = False
            wx.CallAfter(self._after_install, backend, ok, frozen)

        threading.Thread(target=run, daemon=True).start()

    def _after_install(self, backend, ok, frozen):
        self._installing_attribution.discard(backend)
        if ok:
            self._log(f"Installed {backend} successfully.")
            if frozen:
                # A .pth-using package like torch usually needs a fresh
                # interpreter to import cleanly. Don't try to hot-load;
                # prompt for a restart.
                wx.MessageBox(
                    f"{backend} was installed successfully.\n\n"
                    "Please restart ficary so the new modules are "
                    "loaded before you generate an audiobook.",
                    "Restart required",
                    wx.OK | wx.ICON_INFORMATION,
                )
        else:
            self._log(f"Install of {backend} failed — see log above for pip output.")
        self._refresh_attribution_status()

    # ── Prefs ────────────────────────────────────────────────

    def _load_prefs(self, *, configure_logging: bool = True):
        from . import prefs as _p

        tmpl = self.prefs.get(_p.KEY_NAME_TEMPLATE)
        if tmpl:
            self.name_ctrl.SetValue(tmpl)

        fmt = self.prefs.get(_p.KEY_FORMAT)
        if fmt:
            formats = [
                self.format_ctrl.GetString(i)
                for i in range(self.format_ctrl.GetCount())
            ]
            if fmt in formats:
                self.format_ctrl.SetSelection(formats.index(fmt))

        # Save-to always starts at the library root so fandom-folder
        # auto-routing applies by default. Pointing it elsewhere is a
        # per-download staging override and is deliberately not
        # persisted — a stored folder outside the library root silently
        # disabled auto-sort for every later download.
        library_root = (self.prefs.get(_p.KEY_LIBRARY_PATH, "") or "").strip()
        if library_root:
            self.output_ctrl.SetValue(library_root)

        self.hr_stars_ctrl.SetValue(self.prefs.get_bool(_p.KEY_HR_AS_STARS))
        self.strip_notes_ctrl.SetValue(self.prefs.get_bool(_p.KEY_STRIP_NOTES))
        self.llm_strip_notes_ctrl.SetValue(
            self.prefs.get_bool(_p.KEY_LLM_STRIP_NOTES)
        )
        # FicHub / merge-series / cookies live in Preferences → Downloads
        # now; the download snapshot reads them straight from prefs.

        try:
            rate = int(self.prefs.get(_p.KEY_SPEECH_RATE) or 0)
        except (TypeError, ValueError):
            rate = 0
        self.speech_rate_ctrl.SetValue(max(-50, min(100, rate)))

        backend = self.prefs.get(_p.KEY_ATTRIBUTION_BACKEND) or "builtin"
        if backend in self._attribution_choices:
            self.attribution_ctrl.SetSelection(
                self._attribution_choices.index(backend)
            )
        saved_size = self.prefs.get(_p.KEY_ATTRIBUTION_MODEL_SIZE) or None
        self._refresh_attribution_status()
        self._refresh_size_choices(preferred=saved_size)
        self._update_audio_panel_visibility()

        level = (self.prefs.get(_p.KEY_LOG_LEVEL) or "INFO").upper()
        if level in _LOG_LEVELS:
            self._log_level_idx = _LOG_LEVELS.index(level)
        self._log_to_file_enabled = self.prefs.get_bool(_p.KEY_LOG_TO_FILE)
        # A window built quiet leaves the logging of the program that
        # built it alone: ficary --check-translation builds two, and
        # they set the level back to the settings' and printed the
        # banner above its report.
        if configure_logging:
            self._apply_logging_config()
            # One-time startup banner so a shared log always states which
            # build (and Python) produced it — version/Python ambiguity has
            # turned remote debugging into guesswork more than once.
            from . import __version__ as _ver
            logger.info(
                "ficary %s starting (Python %s, %s)",
                _ver, sys.version.split()[0],
                "frozen" if getattr(sys, "frozen", False) else "source",
            )
        # Sync the View-menu radio/check items to match the restored state.
        for lvl_name, item in getattr(self, "_log_level_items", {}).items():
            item.Check(lvl_name == _LOG_LEVELS[self._log_level_idx])
        if getattr(self, "_log_to_file_item", None) is not None:
            self._log_to_file_item.Check(self._log_to_file_enabled)
        if getattr(self, "_confirm_close_item", None) is not None:
            self._confirm_close_item.Check(
                self.prefs.get_bool(_p.KEY_CONFIRM_CANCEL_ON_CLOSE)
            )

        # Each site's search-state prefs are loaded when the search
        # window first shows that site — not here.

    def _save_prefs(self):
        from . import prefs as _p

        self.prefs.set(_p.KEY_NAME_TEMPLATE, self.name_ctrl.GetValue())
        self.prefs.set(
            _p.KEY_FORMAT,
            self.format_ctrl.GetString(self.format_ctrl.GetSelection()),
        )
        # Save-to is intentionally absent: it's a per-download override
        # and persisting it lets it outlive the download it was meant
        # for, outranking the library root on every launch after.
        self.prefs.set_bool(_p.KEY_HR_AS_STARS, self.hr_stars_ctrl.GetValue())
        self.prefs.set_bool(_p.KEY_STRIP_NOTES, self.strip_notes_ctrl.GetValue())
        self.prefs.set_bool(
            _p.KEY_LLM_STRIP_NOTES, self.llm_strip_notes_ctrl.GetValue(),
        )
        # FicHub / merge-series / cookies are owned by the Preferences
        # dialog now — saving them here would clobber its edits with
        # stale values.
        self.prefs.set(_p.KEY_SPEECH_RATE, self.speech_rate_ctrl.GetValue())
        self.prefs.set(_p.KEY_ATTRIBUTION_BACKEND, self._selected_attribution_backend())
        self.prefs.set(_p.KEY_ATTRIBUTION_MODEL_SIZE, self._selected_size() or "")
        self.prefs.set(_p.KEY_LOG_LEVEL, _LOG_LEVELS[self._log_level_idx])
        self.prefs.set_bool(_p.KEY_LOG_TO_FILE, self._log_to_file_enabled)

        # Let the search tab's sites snapshot their own state to prefs.
        try:
            self.search_area.save_state()
        except (RuntimeError, AttributeError, OSError):
            logger.debug("save_state on the search tab failed", exc_info=True)

    def _on_close(self, event):
        # If a background job is still running, closing the window
        # silently cancels it — which has bitten users mid-audiobook
        # more than once. Prompt first, with a "Don't ask again"
        # checkbox that flips the pref off for users who'd rather not
        # see it. Veto the close on No; event.Veto() stops Wx from
        # tearing down the frame.
        # A library job was the Library window's, which asked before
        # closing on one; it has no window of its own now, so the main
        # window asks. Its question covers the downloads an update runs
        # (on its own thread, so they don't make the window busy).
        # Anything else running is asked about as well: with only the
        # job's question, Close anyway stopped other downloads, renders
        # and searches without a word (found in review, 2026-12-01).
        if self._should_confirm_close():
            library_job = self.library_jobs.running
            if library_job is not None and not self._confirm_close_during_library_job(library_job):
                event.Veto()
                return
            if self._downloading and not self._confirm_close_during_busy():
                event.Veto()
                return

        # Same idea for an in-progress Ollama model pull. The pull
        # worker is a daemon thread holding an open HTTP stream;
        # exiting the app kills the thread, which leaves Ollama with
        # a partial weight file it has to redo from scratch. Warn so
        # the user can finish the pull first if they want to.
        from . import ollama_install
        if ollama_install.has_active_pulls():
            choice = wx.MessageBox(
                "An Ollama model is still downloading. Quitting "
                "ficary now will cancel the download and Ollama will "
                "need to start over next time. Quit anyway?",
                "Pull in progress",
                wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
                self,
            )
            if choice != wx.YES:
                event.Veto()
                return

        # Nothing below can keep the window open, so it is going: an
        # update still running stops, and work finishing on other
        # threads touches nothing on screen. (Above the Ollama question
        # this stopped the library's jobs even when the answer was to
        # stay open.)
        self.library_jobs.shutdown()
        # Find in stories stops, keeping every story it has read into its
        # search, and so does reading stories just downloaded into it: the
        # next search finds those. Nothing it was doing comes to the window.
        self.find_in_stories.shut_down()
        # And the check for new chapters, for good: a round still asking a
        # site has nothing to tell a window that's gone.
        self._end_story_checks()

        # The search tab's sites save their filters and give up any
        # search; the watchlist lets a poll still running finish
        # quietly. Destroying the window runs no close handler of theirs.
        try:
            self.search_area.shutdown()
        except (RuntimeError, AttributeError, OSError):
            logger.debug("search tab shutdown on close failed", exc_info=True)
        if self.watchlist_panel is not None:
            self.watchlist_panel.shutdown()
        # The Reader tab goes with the window, and destroying it does none of the reader's putting away: saving the place, closing the state database, stopping the voice and the sleep timer.
        reader = getattr(self, "reader_panel", None)
        if reader is not None:
            self.reader_panel = None
            try:
                reader.close()
            except Exception:  # noqa: BLE001 - nothing in putting the reader away may keep Ficary open
                logger.warning("putting the reader away as Ficary closed failed", exc_info=True)
        # Release the audio device + poller/fade threads if audio was used.
        try:
            from .audio.engine import shutdown_engine
            shutdown_engine()
        except Exception:
            logger.debug("audio engine shutdown failed", exc_info=True)
        if getattr(self, "_watchlist_poller", None) is not None:
            self._watchlist_poller.stop()
        try:
            self._save_prefs()
        except (RuntimeError, OSError):
            logger.debug("_save_prefs on close failed", exc_info=True)
        if hasattr(self, "_log_timer"):
            self._log_timer.Stop()
        # Same treatment for the clipboard-watch timer — left running
        # past close, it kept calling _on_clip_timer which would touch
        # destroyed widgets if the user closed the window during an
        # active clipboard-watch session.
        if hasattr(self, "_clip_timer"):
            self._clip_timer.Stop()
        self._detach_log_handlers()
        # Unregister the DownloadQueues listener so the global queue
        # singleton stops holding a reference to this MainFrame after
        # shutdown. Without this the listener can keep the destroyed
        # frame alive (and scheduling stale ``wx.CallAfter``s) for as
        # long as the process is alive.
        try:
            DownloadQueues.remove_listener(self._on_site_queue_change)
        except (KeyError, ValueError, RuntimeError, AttributeError):
            logger.debug("DownloadQueues listener removal failed", exc_info=True)
        # Wake any worker thread parked on a wx.MessageBox we marshalled
        # via wx.CallAfter — once we Skip() the event, the frame is
        # destroyed and the prompt() will never run, so the worker would
        # otherwise block until the 120s timeout fires. Treat as
        # "user said no" by leaving ``answer["value"]`` at its False
        # default and just signalling the event.
        with self._pending_worker_dialogs_lock:
            for evt in list(self._pending_worker_dialogs):
                evt.set()
            self._pending_worker_dialogs.clear()
        event.Skip()

    def _on_window_destroy(self, event):
        """Stop what would outlive the window: its timers, the log
        handlers on the root logger, the download-queue listener and the
        watchlist poller. Runs when the window is really deleted, after
        _on_close on a normal exit (everything here is safe to repeat)
        and on its own when the window is destroyed without closing.
        """
        # EVT_WINDOW_DESTROY also arrives for every child window.
        if is_own_destroy(self._own_window_id, event):
            if hasattr(self, "_story_checks"):
                self._end_story_checks()
            for name in ("_log_timer", "_clip_timer", "_update_timer"):
                timer = getattr(self, name, None)
                if timer is not None:
                    timer.Stop()
            self._detach_log_handlers()
            try:
                DownloadQueues.remove_listener(self._on_site_queue_change)
            except (KeyError, ValueError, RuntimeError, AttributeError):
                pass
            poller = getattr(self, "_watchlist_poller", None)
            if poller is not None:
                poller.stop()
        event.Skip()

    def _should_confirm_close(self):
        from . import prefs as _p
        return self.prefs.get_bool(_p.KEY_CONFIRM_CANCEL_ON_CLOSE)

    def _confirm_close_during_library_job(self, job) -> bool:
        """Ask before closing while a library job runs; True to close. As the other close question, it has a Don't ask again box."""
        from . import prefs as _p
        from .library import jobs

        title, body = {
            jobs.UPDATE: (
                "Library update in progress",
                "A library update is still running.\n\n"
                "Close Ficary and stop it? Stories already updated stay "
                "updated, and chapters already fetched are kept.",
            ),
            jobs.IMPORT: (
                "Import in progress",
                "Ficary is still reading your library folders in "
                f"(Library > {IMPORT_EXISTING_FOLDER}).\n\n"
                "Close Ficary and stop it part-way? Run it again later to "
                "finish.",
            ),
            jobs.REORGANIZE: (
                "Reorganize in progress",
                "Ficary is still moving your library's files to match the "
                "path template.\n\n"
                "Close Ficary and stop it part-way? Files already moved "
                "stay where they were moved to, and Rescan Library Folders "
                "brings the list up to date with them.",
            ),
        }.get(job, ("Library job in progress", "A library job is still running.\n\nClose Ficary and stop it?"))
        # What it is busy with, from the status bar. With every story
        # but one finished, an update looked done while it went on for
        # most of an hour with one long story, and the question gave no
        # hint of which (Matt, 2026-12-04).
        doing_now = activity.doing_now()
        if doing_now:
            first_line, rest = body.split("\n\n", 1)
            body = f"{first_line}\n\n{doing_now}\n\n{rest}"
        dlg = wx.RichMessageDialog(
            self, body, title,
            style=wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
        )
        dlg.SetYesNoLabels("&Close anyway", "&Keep running")
        dlg.ShowCheckBox("&Don't ask again")
        result = dlg.ShowModal()
        dont_ask = dlg.IsCheckBoxChecked()
        dlg.Destroy()
        if dont_ask:
            self.prefs.set_bool(_p.KEY_CONFIRM_CANCEL_ON_CLOSE, False)
            if hasattr(self, "_confirm_close_item"):
                self._confirm_close_item.Check(False)
        return result == wx.ID_YES

    def _confirm_close_during_busy(self):
        """Show the close-cancel confirmation. Returns True if the user
        wants to proceed with closing (cancelling the job), False to
        keep the window open.
        """
        from . import prefs as _p

        # Per-site downloads list their active sites explicitly —
        # users want to know "what am I interrupting", not a generic
        # "a download is running" banner that hides the fact that two
        # different sites are both mid-flight.
        if self._active_sites and not self._global_busy:
            parts = []
            for name, (active, pending) in sorted(self._active_sites.items()):
                total = active + pending
                parts.append(
                    f"  \u2022 {name}: {total} job"
                    f"{'s' if total != 1 else ''}"
                )
            title = "Downloads in progress"
            body = (
                "Per-site downloads are still running:\n\n"
                + "\n".join(parts)
                + "\n\n"
                "Close ficary and cancel them? Chapters already "
                "fetched stay cached and will not need to be "
                "re-downloaded next time."
            )
            dlg = wx.RichMessageDialog(
                self, body, title,
                style=wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
            )
            dlg.SetYesNoLabels("&Close anyway", "&Keep running")
            dlg.ShowCheckBox("&Don't ask again")
            result = dlg.ShowModal()
            dont_ask = dlg.IsCheckBoxChecked()
            dlg.Destroy()
            if dont_ask:
                self.prefs.set_bool(_p.KEY_CONFIRM_CANCEL_ON_CLOSE, False)
                if hasattr(self, "_confirm_close_item"):
                    self._confirm_close_item.Check(False)
            return result == wx.ID_YES

        kind = self._busy_kind
        if kind == "preview":
            title = "Voice preview in progress"
            body = (
                "A voice preview is still fetching chapter data.\n\n"
                "Close ficary and cancel the preview? "
                "Cached chapters are kept either way."
            )
        elif kind == "search":
            title = "Search in progress"
            body = (
                "A search is still running.\n\n"
                "Close ficary and cancel the search?"
            )
        else:
            # Default covers "download" and any unexpected value.
            # Mention audiobooks explicitly because losing a half-built
            # M4B after 30+ minutes of TTS synthesis is the worst-case
            # scenario this prompt exists to prevent.
            is_audio = False
            try:
                is_audio = (
                    self.format_ctrl.GetString(
                        self.format_ctrl.GetSelection()
                    ) == "audio"
                )
            except (RuntimeError, AttributeError):
                pass
            if is_audio:
                title = "Audiobook generation in progress"
                body = (
                    "An audiobook is still being built.\n\n"
                    "Close ficary and cancel it? "
                    "Downloaded chapters stay cached, but any audio "
                    "synthesised so far will be discarded."
                )
            else:
                title = "Download in progress"
                body = (
                    "A download is still running.\n\n"
                    "Close ficary and cancel it? "
                    "Chapters already fetched stay cached and will "
                    "not need to be re-downloaded next time."
                )

        dlg = wx.RichMessageDialog(
            self, body, title,
            style=wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
        )
        dlg.SetYesNoLabels("&Close anyway", "&Keep running")
        dlg.ShowCheckBox("&Don't ask again")
        result = dlg.ShowModal()
        dont_ask = dlg.IsCheckBoxChecked()
        dlg.Destroy()

        if dont_ask:
            self.prefs.set_bool(_p.KEY_CONFIRM_CANCEL_ON_CLOSE, False)
            if hasattr(self, "_confirm_close_item"):
                self._confirm_close_item.Check(False)

        return result == wx.ID_YES

    # ── The check for new chapters ───────────────────────────

    def _start_story_check_at_launch(self) -> None:
        """Start checking the library for new chapters, if the setting is
        on and there is a library: the answer stored from the last check
        is said at once, with how long ago it was checked, and rounds of
        the check then run in the background while the window is open
        (ficary/library/background_check.py). Nothing is downloaded."""
        self._start_story_checks(say_stored_answer=True)

    def _start_story_checks(self, *, say_stored_answer: bool = False) -> None:
        """Start the rounds of the check for new chapters, unless they are
        running, the setting is off, there is no library, or this window
        has ended them for good."""
        from . import prefs as _p
        from .library.background_check import BackgroundCheck
        from .library.launch_check import library_roots

        if self._story_checks_ended:
            return
        if not self.prefs.get_bool(_p.KEY_CHECK_STORIES_AT_LAUNCH):
            return
        if not library_roots(self.prefs):
            return
        running = self._story_checks
        if running is not None and not running.closed:
            return
        # Set once the window has given an answer, stored or new; from
        # then on a round speaks up only when it finds new chapters.
        told = threading.Event()
        started = time.monotonic()
        checks = BackgroundCheck(
            lambda cancel_event: self._run_story_check(cancel_event, told),
            library_busy=self._library_busy,
            before_first_round=(
                (lambda cancel_event: self._say_stored_answer(cancel_event, told, started))
                if say_stored_answer else None
            ),
        )
        self._story_checks = checks
        checks.start()

    def _say_stored_answer(self, cancel_event, told, started: float) -> None:
        """As the window opens, on the check's thread: what the last check
        found, at once, with how long ago that was. The line used to come
        only when the check had asked every story that was due, two
        minutes after launch on Matt's library (2026-12-09). Nothing is
        said for a library never checked: the first round's answer is."""
        from .library import launch_check

        answer = launch_check.stored_answer(launch_check.library_roots(self.prefs))
        if answer is None or cancel_event.is_set():
            return
        line = launch_check.stored_answer_line(answer)
        told.set()
        self._log(line)
        activity.finished(line)
        logger.info("As Ficary opened, from the last check: %s", line, extra={"ui_already_emitted": True})
        if answer.waiting > 0:
            # Not in the window's first seconds: the screen reader reads
            # the window as it comes up, which would cut this short.
            cancel_event.wait(max(0.0, STORED_ANSWER_SPEECH_DELAY_S - (time.monotonic() - started)))
            if not cancel_event.is_set():
                self._announce(line)

    def _run_story_check(self, cancel_event, told) -> None:
        """One round of the check for new chapters, on the check's thread,
        and what the window says about it. The first answer the window
        gives goes in the status pane and the status bar, and is said when
        stories have new chapters. After that a round speaks up only when
        it finds new chapters; otherwise its answer only goes in the status
        bar, and only if it asked anything, so an hourly round doesn't put
        the same line in the status pane all day."""
        from .library import launch_check

        roots = launch_check.library_roots(self.prefs)
        # Stories that have gone quiet for longer than the Library setting
        # go on the abandoned list first, so this round doesn't ask about
        # them.
        if roots and self._may_sweep():
            self.library_jobs._mark_quiet_stories(roots)
        # While Show adult is unticked, what a site's code logs as a
        # warning for an adult story goes to the log file and not to the
        # status pane, as in a library update (Matt, 2026-12-18).
        hidden = self.library_jobs.hidden_adult_stories(roots)
        try:
            result = launch_check.check_for_new_chapters(
                roots,
                cancel_event=cancel_event,
                active_s=launch_check.active_recheck_s(self.prefs),
                may_record=self._story_check_may_record,
                hide_problems_of=(lambda entry: entry["url"] in hidden) if hidden else None,
            )
        except Exception:  # noqa: BLE001 - a failed check must not trouble the user
            logger.warning("Checking the library for new chapters failed", exc_info=True)
            return
        if result is None:
            return
        line = launch_check.waiting_summary(result.waiting)
        logger.log(
            logging.INFO if result.asked else logging.DEBUG,
            "Checked %d stories for new chapters: new chapters found for %d; %d waiting in all.",
            result.asked, result.found, result.waiting,
            extra={"ui_already_emitted": True},
        )
        if result.found or not told.is_set():
            told.set()
            self._log(line)
            activity.finished(line)
            if result.waiting > 0:
                # Said as well, like a finished download (chosen by the
                # maintainer): a line in the status pane is easy to miss.
                # Nothing is said when nothing is waiting.
                self._announce(line)
        elif result.asked:
            # The round's progress took the status bar; the answer goes back.
            activity.finished(line)

    def _cancel_story_check(self, *, again_when_free: bool = False) -> None:
        """End the round of the check for new chapters in progress, if one
        is; the rounds go on. The next comes on schedule, or with
        ``again_when_free`` (a library job stopped it) once no library job
        is running. Stop and the library's jobs call this."""
        checks = getattr(self, "_story_checks", None)
        if checks is not None:
            checks.stop_round(again_when_free=again_when_free)

    def _end_story_checks(self) -> None:
        """End the check for new chapters for good: the round in progress
        stops and no other starts while this window lasts. For installing
        an update and for closing the window, neither of which may wait
        for a round still asking a site (the frozen updater, 2026-12-01).
        Safe to repeat, from any thread."""
        self._story_checks_ended = True
        checks = getattr(self, "_story_checks", None)
        if checks is not None:
            checks.close()

    def _story_checks_follow_the_setting(self) -> None:
        """After Preferences: switched off, the check ends; switched on, or
        with a library folder newly set, it starts, with a round at once.
        A new "how often" is read by the next round."""
        from . import prefs as _p

        if not self.prefs.get_bool(_p.KEY_CHECK_STORIES_AT_LAUNCH):
            checks = self._story_checks
            if checks is not None:
                checks.close()
            return
        self._start_story_checks()

    def _library_busy(self) -> bool:
        """Whether a library job or the story list's Rescan is running:
        no round of the check for new chapters starts beside one."""
        try:
            if self.library_jobs.running is not None:
                return True
            return bool(getattr(getattr(self, "library_panel", None), "_rescan_running", False))
        except Exception:  # noqa: BLE001 - a window part-way gone: no round
            return True

    def _may_sweep(self) -> bool:
        """Whether the abandoned sweep may write the library index now: not
        while any library job runs, nor the story list's Rescan. A rescan,
        an import or a reorganize writes the whole index when it ends; an
        update has swept as it started, and saves what it has checked as
        it goes, which a sweep saving in between would make fail."""
        try:
            if getattr(getattr(self, "library_panel", None), "_rescan_running", False):
                return False
            return self.library_jobs.running is None
        except Exception:  # noqa: BLE001 - a window part-way gone: no sweep
            return False

    def _story_check_may_record(self) -> bool:
        """Whether a round of the check for new chapters may write its
        answers to the library index now. Not while an import, a
        reorganize or a rescan runs: each writes the whole index when it
        ends, and fails if anything else wrote it meanwhile. An update
        reads the index afresh for each batch it writes, so a round's last
        answers may still go in as one starts."""
        from .library.jobs import UPDATE

        try:
            if getattr(getattr(self, "library_panel", None), "_rescan_running", False):
                return False
            return self.library_jobs.running in (None, UPDATE)
        except Exception:  # noqa: BLE001 - a window part-way gone: keep out of the index
            return False

    # ── Watchlist autopoll ───────────────────────────────────

    def _start_watchlist_poller(self):
        """Instantiate the watchlist poller and, if the user has
        autopoll enabled, start its background thread. The poller is
        kept around in either case so the Preferences dialog can flip
        autopoll on/off at runtime by calling ``reconfigure()``.
        """
        from . import prefs as _p
        from .watchlist_poller import WatchlistPoller

        self._watchlist_poller = WatchlistPoller(self.prefs)
        if self.prefs.get_bool(_p.KEY_WATCH_AUTOPOLL):
            self._watchlist_poller.start()

    # ── Update check ─────────────────────────────────────────

    def _start_update_check(self):
        from . import prefs as _p, self_update

        # Clean up any leftover .exe.old from a previous update
        self_update.cleanup_old_exe()

        # Verify any just-applied update against its journal and offer
        # repair on a torn install. Deliberately not behind the
        # check-for-updates preference: this concerns an update the
        # user already chose to apply, not a new one.
        if self_update.is_frozen():
            threading.Thread(
                target=self._run_pending_repair_check, daemon=True,
            ).start()

        if not self.prefs.get_bool(_p.KEY_CHECK_UPDATES):
            return
        if os.environ.get(self_update.ENV_SKIP_UPDATE_CHECK):
            return

        threading.Thread(target=self._run_update_check, daemon=True).start()

    def _run_pending_repair_check(self):
        from . import self_update

        try:
            status = self_update.pending_update_status()
        except Exception:
            # Verification hashes the whole install; treat any surprise
            # (AV lock, disk hiccup) as "don't know" and stay quiet
            # rather than scaring the user over a transient read error.
            logger.warning("Pending-update verification failed", exc_info=True)
            return
        if status is None:
            return
        wx.CallAfter(self._prompt_repair, status)

    def _prompt_repair(self, status):
        from . import __version__

        tag = status["target_tag"]
        if status["state"] == "stale":
            detail = (
                f"The update to {tag} didn't finish installing — "
                f"ficary is still running {__version__}."
            )
        else:
            detail = (
                f"The update to {tag} didn't finish installing — "
                f"some program files are incomplete, which can cause "
                f"crashes or odd behavior."
            )
        choice = wx.MessageBox(
            f"{detail}\n\nRepair now? ficary will close, finish "
            f"installing the update, and reopen automatically. Your "
            f"settings and saved files are untouched.",
            "Finish installing update",
            wx.YES_NO | wx.YES_DEFAULT | wx.ICON_WARNING,
            self,
        )
        if choice != wx.YES:
            # Journal stays; the user is asked again next launch. A torn
            # install isn't safe to silently forget.
            return
        threading.Thread(
            target=self._perform_repair, args=(status,), daemon=True,
        ).start()

    def _perform_repair(self, status):
        from . import self_update

        try:
            self_update.retry_pending_update(status)
        except Exception as exc:
            logger.warning("Repair from retained zip failed: %s", exc)
            wx.CallAfter(self._repair_fallback, status)
            return
        wx.CallAfter(self._exit_to_apply, status["target_tag"])

    def _repair_fallback(self, status):
        """Retained zip unusable — route into a fresh download.

        ``allow_equal`` matters for the torn case: the install already
        reports the target version, so the normal newer-only check
        would refuse to re-offer it.
        """
        from . import self_update

        def worker():
            try:
                info = self_update.check_for_update(allow_equal=True)
            except Exception as exc:
                logger.warning("Repair re-download check failed", exc_info=True)
                wx.CallAfter(self._log, f"(Update repair failed: {exc})")
                return
            if info is None:
                wx.CallAfter(
                    self._log,
                    "(Update repair: no matching release found; "
                    "download the latest version from the release page.)",
                )
                return
            wx.CallAfter(self._perform_update, info)

        threading.Thread(target=worker, daemon=True).start()

    def _run_update_check(self, while_open=False):
        """Asks GitHub for a newer version and offers it. ``while_open``
        is the hourly check of a window that stays open
        (_on_update_timer): nobody asked for that one, so its failures
        go to the log file only, not the status pane, and what it finds
        waits until the window next comes to the front (_offer_update)."""
        from . import prefs as _p, self_update

        try:
            info = self_update.check_for_update()
        except self_update.UpdateCheckRateLimited as exc:
            # Nothing is wrong with the program or the connection, so
            # this is one plain line and no traceback in the log.
            logger.info("%s", exc.brief())
            if not while_open:
                wx.CallAfter(self._log, f"({exc.brief()})")
            return
        except Exception as exc:
            # Route to the file logger too — the GUI panel is gone the
            # moment the user closes the window, so a pane-only message
            # leaves no trail to debug curl/TLS/rate-limit failures from.
            logger.warning("Update check failed", exc_info=True)
            if not while_open:
                wx.CallAfter(self._log, f"(Update check failed: {exc})")
            return
        if info is None:
            return

        skipped = self.prefs.get(_p.KEY_SKIPPED_VERSION)
        if skipped and skipped == info["tag"]:
            return

        # "Remind Me Later" stores a wake-up timestamp; suppress the
        # prompt until that's elapsed so a user who declined this
        # morning isn't pestered every relaunch for the same release.
        if _update_snoozed(self.prefs):
            return

        # Fetch the aggregated changelog here on the daemon thread (past
        # the skip/snooze gates, so it only costs an API call when we're
        # actually going to prompt) — never on the main thread, where the
        # network round-trip would freeze the UI for a screen-reader user.
        info["changelog"] = self_update.fetch_changelog_since()
        if while_open:
            wx.CallAfter(self._offer_update, info)
        else:
            wx.CallAfter(self._prompt_update, info)

    def _start_update_recheck(self):
        """Asks again every UPDATE_RECHECK_S while the window stays
        open. The check at launch alone never came back to someone who
        pressed Remind Me Later and kept Ficary running."""
        from . import prefs as _p, self_update

        self._update_check_running = False
        self._update_prompt_open = False
        # An update the hourly check found, waiting for this window to
        # come to the front (_offer_update).
        self._update_waiting = None
        if os.environ.get(self_update.ENV_SKIP_UPDATE_CHECK):
            return
        self._update_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_update_timer, self._update_timer)
        self._update_timer.Start(_p.UPDATE_RECHECK_S * 1000)
        self.Bind(wx.EVT_ACTIVATE, self._on_activate_offer_update)

    def _on_update_timer(self, event):
        from . import prefs as _p

        # Checked at every tick, so that switching the checks on or off
        # in Preferences counts from the next one.
        if not self.prefs.get_bool(_p.KEY_CHECK_UPDATES):
            return
        if self._update_check_running or self._update_prompt_open:
            return
        # An offer still waiting is asked about again too: a newer
        # version may have come out since, and its answer replaces it.
        if _update_snoozed(self.prefs):
            return
        self._update_check_running = True

        def check():
            try:
                self._run_update_check(while_open=True)
            finally:
                self._update_check_running = False

        threading.Thread(target=check, daemon=True).start()

    def _offer_update(self, info):
        """Keeps an update the hourly check found until this window next
        comes to the front (_on_activate_offer_update). Never shown
        straight away, even with the window in front: someone may be
        typing in it, and a dialog that opens in the middle of that
        takes the next key as its answer, Enter pressing Update Now. A
        newer find replaces the one waiting."""
        self._update_waiting = info

    def _on_activate_offer_update(self, event):
        event.Skip()
        if self._update_waiting is not None:
            # After the activation has finished, when
            # _offer_waiting_update can tell whether the window came to
            # the front or went to the back: a dialog opened in the
            # middle of it can leave the focus in the wrong place.
            wx.CallAfter(self._offer_waiting_update)

    def _offer_waiting_update(self):
        """Shows the prompt for the update waiting, now that this window
        has come to the front, unless something is in its way: a prompt
        already open, the window gone to the back again, or work running
        that updating would have to stop (Update Now refuses then
        anyway). Then the offer waits for the next time."""
        from . import prefs as _p

        info = self._update_waiting
        if info is None:
            return
        # A Remind Me Later or Skip This Version pressed meanwhile, on a
        # prompt from the launch check or the Help menu, still counts.
        skipped = self.prefs.get(_p.KEY_SKIPPED_VERSION)
        if (skipped and skipped == info["tag"]) or _update_snoozed(self.prefs):
            self._update_waiting = None
            return
        if self._update_prompt_open:
            return
        if not self.IsActive() or self._has_active_background_work():
            return
        self._update_waiting = None
        self._prompt_update(info)

    def _prompt_update(self, info):
        from . import __version__
        from . import prefs as _p, self_update

        tag = info["tag"]
        size_mb = (info.get("size") or 0) / 1024 / 1024
        release_url = info.get("release_url") or ""

        if not self_update.can_self_replace():
            primary_label = "&Open Release Page"
            primary_result = "open_release"
            body = (
                f"Version {tag} is available (you have {__version__}).\n\n"
                f"Automatic update isn't available for this installation. "
                f"Open the release page to update manually?"
            )
        else:
            primary_label = "&Update Now"
            primary_result = "update"
            body = (
                f"Version {tag} is available. You currently have "
                f"{__version__}.\n\n"
                f"What will happen if you update:\n"
                f"  \u2022 ficary will download the new version (about "
                f"{size_mb:.0f} MB).\n"
                f"  \u2022 The app will close, replace itself, and reopen "
                f"automatically.\n"
                f"  \u2022 Your settings, cached chapters, and saved files "
                f"are untouched.\n"
                f"  \u2022 If the download fails or is cancelled, the "
                f"current version keeps running \u2014 nothing is changed "
                f"until the new file is fully downloaded.\n\n"
                f"Update now?"
            )

        # Marked open so the hourly check never puts a second prompt on
        # top of this one.
        self._update_prompt_open = True
        try:
            result = _show_update_dialog(
                self,
                body=body,
                primary_label=primary_label,
                primary_result=primary_result,
                release_url=release_url,
                changelog=info.get("changelog", ""),
            )
        finally:
            self._update_prompt_open = False

        if result == "update":
            self._perform_update(info)
        elif result == "open_release":
            if release_url:
                webbrowser.open(release_url)
        elif result == "release_notes":
            # User wanted to read the changelog before deciding. Open
            # the page and re-arm the snooze so we don't ambush them
            # again next launch \u2014 they'll come back to install when
            # they're ready.
            if release_url:
                webbrowser.open(release_url)
            self.prefs.set(
                _p.KEY_UPDATE_SNOOZED_UNTIL,
                int(time.time()) + _p.UPDATE_SNOOZE_S,
            )
        elif result == "skip":
            self.prefs.set(_p.KEY_SKIPPED_VERSION, tag)
        else:  # "later" or dialog dismissed without a button
            self.prefs.set(
                _p.KEY_UPDATE_SNOOZED_UNTIL,
                int(time.time()) + _p.UPDATE_SNOOZE_S,
            )

    def _perform_update(self, info):
        from . import self_update

        # Refuse to launch the updater while any background work is
        # active. _update_succeeded exits the app once the download
        # is done — by then ZipExtractor.exe is already blocked on our
        # PID, so we can't interactively cancel from there. The only
        # safe interaction point is before download starts. The check
        # mirrors the close-confirmation predicate so any path the
        # user's normal "X-out" prompt would catch also catches here.
        if self._has_active_background_work():
            wx.MessageBox(
                "Downloads, searches, or audiobook renders are still "
                "running.\n\nFinish or cancel them before updating — "
                "ficary has to close itself to swap in the new version, "
                "and that would interrupt any work in progress.",
                "Update blocked",
                wx.OK | wx.ICON_WARNING,
                self,
            )
            return

        # End the check for new chapters now, for good: no round may start
        # again while the update downloads. Left running, the check was
        # still asking FFN about its queued stories, one every few
        # seconds, when the app closed to install, and the update waited
        # for all of them. Ended here, it has stopped by the time the
        # download has. If the update is cancelled or fails, the next
        # launch checks again.
        self._end_story_checks()

        # Save prefs now so they're on disk before the swap
        try:
            self._save_prefs()
        except Exception:
            pass

        cancel_event = threading.Event()
        self._update_dialog = _UpdateProgressDialog(self, info["tag"], cancel_event)
        # Owner-disabled rather than PD_APP_MODAL: the frame accepts no input while the
        # dialog is up, without wx.ProgressDialog's separate-thread native machinery.
        self.Disable()
        self._update_dialog.Show()

        # progress_cb runs on the worker thread, but wxPython widgets are
        # not thread-safe — touching one from the worker deadlocks the main
        # event loop (freeze). Marshal display updates through wx.CallAfter,
        # and pass cancellation back the other way through a threading.Event
        # the Cancel button sets on the main thread. Throttle to ~10 Hz so we
        # don't flood the main thread.
        last_call = [0.0]

        def _pump(done, total):  # main thread
            if self._update_dialog is not None:  # a queued pump can outlive Destroy()
                self._update_dialog.pump(done, total)

        def progress_cb(done, total):  # worker thread
            # Raising aborts the download; download_and_replace cleans up and
            # re-raises, so worker() routes it to _update_failed. Cancellation
            # therefore lands within one throttle window, not instantly.
            if cancel_event.is_set():
                raise RuntimeError("Update cancelled by user.")
            now = time.monotonic()
            # Always push the final update; throttle intermediate ones
            if done < total and now - last_call[0] < 0.1:
                return
            last_call[0] = now
            wx.CallAfter(_pump, done, total)

        def worker():
            try:
                self_update.download_and_replace(info, progress_cb=progress_cb)
            except Exception as exc:
                wx.CallAfter(self._update_failed, exc)
                return
            wx.CallAfter(self._update_succeeded, info["tag"])

        threading.Thread(target=worker, daemon=True).start()

    def _close_update_dialog(self) -> None:
        """Re-enable the frame, then drop the progress dialog.

        Order matters: destroying the focused window while its owner is still
        disabled makes Windows hand focus to another application entirely.
        """
        self.Enable()
        if self._update_dialog is not None:
            self._update_dialog.Destroy()
            self._update_dialog = None

    def _update_failed(self, exc):
        self._close_update_dialog()
        wx.MessageBox(
            f"Update failed: {exc}\n\nYour current version is unchanged.",
            "Update Error",
            wx.OK | wx.ICON_ERROR,
            parent=self,
        )

    def _update_succeeded(self, tag):
        self._close_update_dialog()
        # _perform_update refused to start while work was active, but
        # work can START during the download (the clipboard-watch timer
        # keeps firing under the modal). The exit below bypasses
        # _on_close's confirmation, so re-check here. Declining is safe:
        # ZipExtractor is blocked on our PID and simply waits until the
        # app is closed normally.
        if self._has_active_background_work():
            if sys.platform == "darwin":
                # The bundle is already swapped on disk; only the
                # relaunch is pending.
                consequence = (
                    "the new version starts the next time ficary opens."
                )
            else:
                consequence = (
                    "the update is applied automatically the next time "
                    "ficary closes."
                )
            choice = wx.MessageBox(
                f"Updated to {tag}, but a download or render started "
                "while the update was downloading.\n\nQuit now and "
                f"interrupt it? Choosing No lets the work finish — "
                f"{consequence}",
                "Update ready",
                wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
                self,
            )
            if choice != wx.YES:
                return
        # No "Update Complete" confirmation here. The user already agreed
        # at the "Update Now" prompt — which spelled out that the app
        # closes and reopens by itself — so a second OK click was pure
        # friction. Go straight to the swap-and-relaunch; the window
        # closing and the fresh one opening is feedback enough (and a
        # screen reader announces both).
        self._exit_to_apply(tag)

    def _exit_to_apply(self, tag):
        """Flush state and exit so the already-spawned helper can swap files.

        Shared by the normal update flow and the torn-update repair.
        """
        logger.info("Update to %s staged; closing to install.", tag)
        # Prefs snapshot at _perform_update is stale by now — the user
        # may have toggled filters or edited fields while the download
        # ran. Save again so the post-restart app sees the latest state.
        try:
            self._save_prefs()
        except Exception:
            pass
        # Force wx.Config's in-memory buffer to disk before we spawn
        # the new process. Without this, the child can open wx.Config
        # before the parent has flushed, reading stale values.
        try:
            self.prefs.flush()
        except Exception:
            pass
        # Stop log/clip timers and hide the frame so the new process
        # doesn't see a second visible window during its early startup.
        try:
            if hasattr(self, "_log_timer"):
                self._log_timer.Stop()
            if hasattr(self, "_clip_timer"):
                self._clip_timer.Stop()
            self.Hide()
        except Exception:
            pass
        self._detach_log_handlers()
        # End the check for new chapters and stop the watchlist poll, as
        # destroying the window does on a normal close; this path only
        # hides the window. A check still asking FFN about its queued
        # stories kept the process alive, and the update waiting, for
        # up to two minutes. _perform_update ends the check sooner; the
        # repair path only gets here. Nothing here may keep the exit
        # below from happening.
        try:
            self._end_story_checks()
            poller = getattr(self, "_watchlist_poller", None)
            if poller is not None:
                poller.stop()
        except Exception:
            pass
        from . import self_update
        if sys.platform == "darwin":
            # The bundle swap already happened in-process; the original
            # .app path now holds the new version, so execv-ing our own
            # (unchanged) sys.executable path starts the new build.
            self_update.restart()
        # Windows: ZipExtractor.exe has already been spawned (by
        # download_and_replace or retry_pending_update); it's blocked on
        # our PID. Exiting releases its WaitForExit(), after which it
        # overwrites the install and relaunches ficary.exe itself — do
        # NOT call self_update.restart() here, that would race the
        # helper's relaunch. exit_for_helper ends the process within
        # seconds even if some thread is still busy.
        self_update.exit_for_helper()

    # ── Download ─────────────────────────────────────────────

    def _save_target_ready(self) -> bool:
        """Whether there is somewhere to save, without asking the user.

        True when the Save-to box has a folder in it, or a library is
        configured (in which case Save-to is filled in from it, as
        :meth:`_require_save_target` does). For callers that must not
        open a dialog, such as the clipboard watch's timer.

        MAIN THREAD ONLY — it reads and may set a wx control.
        """
        from . import prefs as _p

        if (self.output_ctrl.GetValue() or "").strip():
            return True
        library = (self.prefs.get(_p.KEY_LIBRARY_PATH, "") or "").strip()
        if library:
            self.output_ctrl.SetValue(library)
            return True
        return False

    def _require_save_target(self) -> bool:
        """Guarantee there's somewhere to save before a download starts.

        Returns True when a Save-to folder or a configured library
        exists. When neither does, forces the user to choose a library
        folder — no silent default (the old ``~/Downloads`` default
        landed inside the portable app folder on frozen builds and
        ignored the user's library entirely). The chosen folder becomes
        both the library root and the Save-to, so downloads sort into it
        automatically from then on. Returns False if the user cancels,
        which the caller treats as "abort this download".

        MAIN THREAD ONLY — it can show a modal folder picker.
        """
        if self._save_target_ready():
            return True
        return self._ask_for_library_folder(
            "No download: choose a library folder first "
            "(Save-to is empty and no library is set)."
        )

    def _ask_for_library_folder(self, cancelled_message: str) -> bool:
        """Ask where the library should be and make the answer the
        library folder and the Save-to folder. Returns False, after
        logging ``cancelled_message``, if the user cancels.

        MAIN THREAD ONLY — it shows a modal folder picker.
        """
        from . import prefs as _p

        with wx.DirDialog(
            self,
            "Choose the folder where ficary should keep your downloaded "
            "stories — your library. Downloads are saved here and sorted "
            "into fandom subfolders automatically.",
            style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                self._log(cancelled_message)
                return False
            chosen = dlg.GetPath()

        self.prefs.set(_p.KEY_LIBRARY_PATH, chosen)
        self.output_ctrl.SetValue(chosen)
        self._log(f"Library folder set: {chosen}")
        return True

    def _library_questions_at_start(self) -> None:
        """The one-time library questions at launch, at most one per
        launch: first the offer to use a library that was already
        scanned, and if that did not come up, the question of where the
        library should be."""
        if self._maybe_offer_library_as_default():
            return
        self._maybe_ask_for_library_at_first_start()

    def _maybe_ask_for_library_at_first_start(self) -> bool:
        """Ask where the library should be, the first time Ficary opens
        with none set. Returns whether it asked.

        Asked once: the answer is remembered whatever it was. Cancel
        means the first download asks, as it always did.
        """
        from . import prefs as _p

        if self.prefs.get_bool(_p.KEY_LIBRARY_ASKED_AT_START):
            return False
        self.prefs.set_bool(_p.KEY_LIBRARY_ASKED_AT_START, True)
        if self._save_target_ready():
            return False
        self._ask_for_library_folder(
            "No library folder chosen yet. Your first download will ask again."
        )
        return True

    def _on_add_story(self, event=None):
        """Show the Add Story window (download form) and focus its URL
        box. The window is persistent and hidden — Show/Raise/focus,
        never re-create — so every reference into its controls stays
        valid across open/close cycles."""
        frame = self.add_story_frame
        if not frame.IsShown():
            # Where the cursor was, to go back to when it closes: with
            # tabs, the story list may not be showing.
            self._add_story_return_focus = wx.Window.FindFocus()
            # Re-anchor near the main window each time it's summoned.
            frame.CentreOnParent()
        frame.Show()
        frame.Raise()
        self.url_ctrl.SetFocus()

    def _on_download(self, event):
        url = self.url_ctrl.GetValue().strip()
        if not url:
            self._log("Error: Please enter a story URL or ID.")
            return
        if not self._require_save_target():
            return
        # Snapshot wx-widget settings on the main thread here so the
        # worker thread reads only from the immutable params object.
        # Snapshotting at enqueue time also pins the settings to what
        # the user saw when they clicked — a queued batch can no
        # longer get its format silently swapped if the user edits the
        # form between clicks.
        params = self._snapshot_download_params()
        if self._is_batch_url(url):
            # Batch flows still serialize globally — they pop a picker
            # dialog and then fan out to many downloads, which the
            # single-job queue model doesn't cover yet.
            if self._global_busy:
                # Never swallow the click silently: a muted return here
                # reads as "series/author links just don't work" when a
                # search or batch is (or is stuck) running.
                self._log(
                    "Busy with another search or batch — wait for it to "
                    "finish, then try this link again."
                )
                return
            self._set_busy(True, kind="download")
            self._log(f"Starting download: {url}")
            threading.Thread(
                target=self._run_download, args=(url,),
                kwargs={"params": params}, daemon=True,
            ).start()
            if not self._url_opens_picker(url):
                # Series links fan out with no further questions, so the
                # Add Story window can go now. Picker links must NOT be
                # dismissed here: hiding the focused window while the
                # picker was opening could leave keyboard focus stranded
                # on the library list behind the modal — a screen-reader
                # user heard the form vanish and never found the story
                # list. The picker's selection handler dismisses it once
                # the batch is actually running.
                self._dismiss_add_story()
            return
        self._log(f"Starting download: {url}")
        self._enqueue_site_job(
            url, lambda u=url, p=params: self._run_download(u, params=p),
            params=params,
        )
        self._dismiss_add_story()

    def _dismiss_add_story(self):
        """Hide the Add Story window and put the cursor back where it was when the window opened, or on the tab showing when that's gone (it was always the story list, which with tabs may not be showing). When the window wasn't open (a clipboard-watch download, a batch from a story's list), the cursor stays where it is: moving it would take someone away from whatever they were doing."""
        if not self.add_story_frame.IsShown():
            return
        self.add_story_frame.Hide()
        self._restore_focus(self._add_story_return_focus)

    def _hide_add_story(self, event=None):
        """Dismiss the Add Story window from Escape or its close box,
        then refocus the library. Without the refocus an NVDA user who
        opened the window and pressed Escape was left in silence on a
        hidden control (audit #3).

        A close event during a forced OS shutdown/logout (``CanVeto``
        false) must be allowed through — hiding-instead-of-closing there
        would block logout — so only veto user-initiated closes."""
        if event is not None and hasattr(event, "CanVeto"):
            if not event.CanVeto():
                event.Skip()  # forced shutdown — let it close/destroy
                return
            event.Veto()      # user close — keep the window alive, hidden
        self._dismiss_add_story()

    def _on_browse_mousepad(self, event):
        """Open The Mousepad's story sections from the menu.

        The same flow answers the board's web address pasted into Add
        Story, but that requires knowing the address and knowing that
        pasting it does anything — so the only way to discover the
        sections was to be told. This is the entry point that makes
        them findable: pick a section, then pick stories from it.

        Deliberately routed through ``_run_download`` rather than
        calling the picker directly, so the section browse behaves
        exactly like the pasted-address path (same busy handling, same
        cookie and format settings, one code path to keep correct).
        """
        from .erotica.tapatalk import MOUSEPAD_BASE

        if not self._require_save_target():
            return
        if self._global_busy:
            # Same reasoning as the batch branch in _on_download: a
            # muted return reads as a dead menu item.
            self._log(
                "Busy with another search or batch — wait for it to "
                "finish, then browse again."
            )
            return
        params = self._snapshot_download_params()
        self._set_busy(True, kind="download")
        self._log("Browsing The Mousepad story sections...")
        threading.Thread(
            target=self._run_download, args=(f"{MOUSEPAD_BASE}/",),
            kwargs={"params": params}, daemon=True,
        ).start()

    def _on_add_from_url_list(self, event):
        """Open the bulk URL-list picker; enqueue every fic the user
        ticks through the same per-site queue a single download uses."""
        from .gui_dialogs import AddFromUrlListDialog

        if not self._require_save_target():
            return
        dlg = AddFromUrlListDialog(self)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            urls = dlg.picked_urls()
        finally:
            dlg.Destroy()
        if not urls:
            return
        # One snapshot for the whole batch — every queued fic uses the
        # settings that were active when the user OK'd the picker.
        params = self._snapshot_download_params()
        self._log(f"Add from URL list: enqueuing {len(urls)} fic(s).")
        for url in urls:
            self._enqueue_site_job(
                url,
                lambda u=url, p=params: self._run_download(u, params=p),
                params=params,
            )

    def _on_preview_voices(self, event):
        url = self.url_ctrl.GetValue().strip()
        if not url:
            self._log("Error: Enter a story URL or ID first.")
            return
        if self._global_busy:
            self._log("Already busy; finish the current job before previewing.")
            return
        # Snapshot output_dir on the main thread; the worker no longer
        # reads self.output_ctrl directly.
        output_dir = (self.output_ctrl.GetValue() or "").strip()
        self._log(f"Preview: fetching metadata for {url}")
        # Voice preview is a global-busy operation: it runs one off-
        # queue worker, opens a modal dialog at completion, and
        # populates the per-story voice map that the audiobook
        # generator reads back. The previous wiring routed it through
        # the per-site queue with ``kind="preview"``, but
        # ``_enqueue_site_job`` ignores ``kind`` — so close-confirmation
        # never showed the preview-specific prompt, the main buttons
        # stayed enabled, and concurrent previews on different sites
        # could pop overlapping dialogs. Now matches the
        # voice-dialog-driven semantics described in the close-
        # confirmation branch.
        # Cookies snapshotted on the main thread alongside output_dir, so
        # previewing a restricted AO3/webnovel work uses the same session
        # the download would.
        params = self._snapshot_download_params()
        self._set_busy(True, kind="preview")
        threading.Thread(
            target=self._run_preview_voices_with_busy,
            args=(url, output_dir, params), daemon=True,
        ).start()

    def _run_preview_voices_with_busy(self, url, output_dir: str, params=None):
        try:
            self._run_preview_voices(url, output_dir, params)
        finally:
            self._set_busy(False)

    def _run_preview_voices(self, url, output_dir: str, params=None):
        try:
            if params is not None:
                scraper = self._scraper_for(
                    url,
                    webnovel_cookie=params.webnovel_cookie,
                    ao3_cookie=params.ao3_cookie,
                    ao3_user_agent=params.ao3_user_agent,
                    cf_solve=params.cf_solve,
                    scribblehub_cookie=params.scribblehub_cookie,
                    subscribestar_cookie=params.subscribestar_cookie,
                    storiesonline_cookie=params.storiesonline_cookie,
                )
            else:
                scraper = self._scraper_for(url)
            scraper.parse_story_id(url)

            def progress(current, total, title, cached):
                tag = " (cached)" if cached else ""
                self._log(f"  [{current}/{total}] {title}{tag}")
                self._raise_if_stopped(params)

            # One chapter is enough to get a speaker inventory for most
            # fics. Users running preview on a 500-chapter fic shouldn't
            # wait for a full fetch.
            with self._site_slot_for(url):
                story = scraper.download(
                    url, progress_callback=progress, chapters=[(1, 1)],
                )

            from . import tts
            # output_dir is snapshotted on the main thread by
            # _on_preview_voices so this worker doesn't read
            # self.output_ctrl directly.
            preview_dir = Path(output_dir)
            preview_dir.mkdir(parents=True, exist_ok=True)
            map_path = _legacy.migrate_sidecar(preview_dir / f".ficary-voices-{story.id}.json")

            voices, mapper = tts.detect_voices(story, map_path=map_path)
            self._log(
                f"Detected {len(voices)} character(s). "
                f"Voice map: {map_path.name}"
            )
        except DownloadCancelled:
            self._log("Voice preview stopped.")
            return
        except Exception as exc:
            self._log(f"Preview failed: {exc}")
            return

        wx.CallAfter(self._open_voice_dialog, voices, mapper, tts.NARRATOR_VOICE)

    def _open_voice_dialog(self, voices, mapper, narrator_voice):
        if not voices:
            self._reply(
                "No speaking characters detected in chapter 1. The fic "
                "may be first-person narration with no dialogue, or the "
                "dialogue attribution heuristic couldn't find attributed "
                "speakers."
            )
            return
        dlg = VoicePreviewDialog(self, voices, mapper, narrator_voice)
        dlg.ShowModal()
        dlg.Destroy()

    def _on_update(self, event, *, refetch_all: bool = False):
        if self._global_busy:
            # A search or batch flow is running; Update would race
            # against the shared progress pane controls. Per-site
            # queue activity doesn't block Update — same-site updates
            # just queue behind the running job on that site.
            self._log(
                "Busy with another search or batch — wait for it to "
                "finish, then run Update again."
            )
            return
        dlg = wx.FileDialog(
            self, "Select file to update",
            wildcard="Supported files (*.epub;*.html;*.txt)|*.epub;*.html;*.txt",
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        )
        if dlg.ShowModal() != wx.ID_OK:
            dlg.Destroy()
            return
        path = dlg.GetPath()
        dlg.Destroy()

        self._begin_update_for_path(path, refetch_all=refetch_all)

    def _begin_update_for_path(self, path, *, refetch_all: bool = False):
        """Kick off a single-file update for a known path.

        Shared by File → Update (which picks the path via a dialog) and
        the story list's Check for Updates, so both route
        through the same source-URL detection, format pinning, merge-in-
        place, and per-site queueing.

        Returns None when the update was queued, or what stopped it (the
        file carries no source address, say), which is also written to
        the status log. It used to return the same way in both cases,
        and the story list went on to say "Update started" either way.
        """
        from .updater import extract_source_url, count_chapters

        try:
            url = extract_source_url(path)
            existing = count_chapters(path)
        except (ValueError, FileNotFoundError) as e:
            self._log(f"Error: {e}")
            return str(e) or type(e).__name__

        mode = " (fresh re-download)" if refetch_all else ""
        self._log(
            f"Updating{mode}: {url} (existing file has {existing} chapters)"
        )
        update_path = Path(path)
        # Format and destination are pinned on the snapshot rather than
        # by driving format_ctrl / output_ctrl. An update has to rewrite
        # the existing file in place, in the format it already is, but
        # _save_prefs persists both widgets — so driving them meant
        # updating one .txt file in a scratch folder permanently
        # switched the default format to txt and redirected every later
        # download into that folder.
        params = replace(
            self._snapshot_download_params(),
            fmt=_UPDATE_FORMAT_BY_SUFFIX.get(update_path.suffix.lower(), "epub"),
            raw_output_dir=str(update_path.parent),
        )
        self._enqueue_site_job(
            url,
            lambda: self._run_download(
                url,
                skip_chapters=existing,
                is_update=True,
                update_path=update_path,
                refetch_all=refetch_all,
                params=params,
            ),
            params=params,
            update_path=update_path,
        )
        return None

    def _on_update_refetch_all(self, event):
        """Update handler that forces a full upstream re-fetch.

        Merge-in-place is the default for updates — it reads existing
        chapters back out of the local file instead of re-downloading
        them. This variant bypasses the shortcut for the (rare) case
        where an author silently revised old chapters and the user
        wants the refreshed text.
        """
        self._on_update(event, refetch_all=True)

    # ── The tabs ──────────────────────────────────────────

    def _open_search(self, site_key):
        """Ctrl+1 to Ctrl+5: the Search tab on one site, with the cursor in its query box. Returns the tab."""
        # The site first: the tab shown with none chosen shows the first,
        # FFN, which built FFN's form and widened the window for it
        # before the site asked for (found in review, 2026-12-01).
        self.search_area.show_site(site_key, focus_query=False)
        self._select_tab(self.search_area, focus=False)
        self.search_area.panel_for(site_key).focus_query()
        return self.search_area

    def _on_search_site_shown(self, site_key, panel) -> None:
        """A site shown on the Search tab for the first time can need more room than the window has: its filters are a fixed number of columns."""
        if getattr(panel, "_fitted", False):
            return
        panel._fitted = True
        wx.CallAfter(self._fit_search_sites)

    def _fit_search_sites(self) -> None:
        """Widen the window, never narrow it, to the widest site the Search tab has shown, as the search window did for itself: on Windows the right-hand filters were drawn off the edge with nothing to scroll to them (GTK squeezes them instead, which the general fit doesn't see). Only the width: a site's form scrolls up and down when the window is too short for it. Clamped to the screen."""
        if not self:
            return
        from .gui_layout import grow_to_fit

        if self.IsMaximized() or self.IsFullScreen():
            # It has the whole screen already. Windows also reports a
            # maximized window a little wider than the screen, which the
            # rule below would narrow, un-maximizing it.
            self.Layout()
            return
        wanted = self._search_sites_width()
        try:
            screen = wx.Display(max(0, wx.Display.GetFromWindow(self))).GetClientArea().width
        except Exception:  # noqa: BLE001 - no display information: assume a small screen
            screen = 1366
        size = self.GetSize()
        width = _widened(size.width, wanted, screen)
        if width != size.width:
            self.SetSize(width, size.height)
            self.SetMinSize((min(wanted, screen), self.GetMinSize().height))
            # Widened from where it stood, its right-hand edge could pass
            # the screen's, with the filters there out of reach: it is
            # moved back on.
            fit_on_screen(self)
        self.Layout()
        grow_to_fit(self)

    def _search_sites_width(self) -> int:
        """How wide the window would like to be for the widest site the Search tab has shown: its whole form, and its results list's every column."""
        self.Layout()
        needed = self.search_area.width_wanted()
        # A site's form scrolls up and down when the window is too short
        # for it, and the scroll bar takes its width from the form.
        needed += wx.SystemSettings.GetMetric(wx.SYS_VSCROLL_X, self)
        # What the tab strip and the padding take around the tab.
        around = self.GetClientSize().width - self.search_area.GetSize().width
        return self.ClientToWindowSize(wx.Size(needed + around, 1)).width

    def _select_tab(self, page, *, focus=True) -> None:
        """Show ``page``'s tab and, unless ``focus`` is False (the caller places the cursor itself), put the cursor where it last was on it, or on its usual place."""
        number = self.notebook.FindPage(page)
        if number == wx.NOT_FOUND:
            return
        # ChangeSelection sends no page-changed event: the cursor is
        # placed here, after the tab is ready, not by _on_tab_changed.
        if self.notebook.GetSelection() != number:
            self.notebook.ChangeSelection(number)
        self._tab_shown(page)
        if focus:
            self._focus_tab(page)

    def _tab_shown(self, page) -> None:
        """What a tab needs the first time, or every time, it shows."""
        if page is self._watchlist_holder:
            self._show_watchlist_tab()
        elif page is self.search_area and self.search_area.current_site() is None:
            # Reached by Ctrl+Tab rather than Ctrl+1 to 5: the first site.
            self.search_area.show_site(SEARCH_SITES[0][0], focus_query=False)
        self._show_whether_reading()

    def _on_tab_changed(self, event) -> None:
        """The tab changed from the keyboard or the mouse (Ctrl+Tab, the tab strip's arrows). Arrowing along the tab strip keeps the cursor on the strip; Ctrl+Tab from inside a tab puts it where it last was on the new one."""
        event.Skip()
        number = event.GetSelection()
        if number == wx.NOT_FOUND:
            return
        page = self.notebook.GetPage(number)
        self._tab_shown(page)
        if wx.Window.FindFocus() is self.notebook:
            return
        wx.CallAfter(self._focus_tab, page)

    def _remember_tab_focus(self, event, page) -> None:
        event.Skip()
        focused = wx.Window.FindFocus()
        if focused is not None and focused is not page:
            self._tab_focus[page] = focused

    def _usable(self, window) -> bool:
        """Whether the cursor can be put on ``window``: it still exists, is on the screen in this window, and is switched on."""
        try:
            return bool(window) and window.IsShownOnScreen() and window.IsEnabled() and window.GetTopLevelParent() is self
        except RuntimeError:
            return False

    def _focus_tab(self, page) -> None:
        """Put the cursor where it last was on ``page``, or where it usually goes there: the story list, the search query, the watchlist, the story's text."""
        if not self or self.notebook.GetCurrentPage() is not page:
            return
        remembered = self._tab_focus.get(page)
        if remembered is not None and self._usable(remembered):
            remembered.SetFocus()
            return
        if page is self.library_panel:
            self.library_panel.list_ctrl.SetFocus()
        elif page is self.search_area:
            site = self.search_area.current_site()
            if site is not None:
                self.search_area.panel_for(site).focus_query()
            else:
                self.search_area.site_choice.SetFocus()
        elif page is self._watchlist_holder and self.watchlist_panel is not None:
            self.watchlist_panel.list_ctrl.SetFocus()
        elif page is self.reader_panel and page is not None:
            page.text.SetFocus()

    def _focus_story_list_search(self) -> None:
        if self and self.notebook.GetCurrentPage() is self.library_panel:
            self.library_panel.search_ctrl.SetFocus()

    def _focus_current_tab(self) -> None:
        self._focus_tab(self.notebook.GetCurrentPage())

    def _restore_focus(self, window) -> None:
        """Put the cursor back on ``window`` if it can still take it, else on the tab showing."""
        if window is not None and self._usable(window):
            window.SetFocus()
        else:
            self._focus_current_tab()

    def _on_next_tab(self, event=None) -> None:
        """View > Next Tab (Ctrl+Page Down): it works from anywhere in the window, the status pane included, where Ctrl+Tab does nothing."""
        self._step_tab(+1)

    def _on_previous_tab(self, event=None) -> None:
        """View > Previous Tab (Ctrl+Page Up)."""
        self._step_tab(-1)

    def _step_tab(self, step: int) -> None:
        count = self.notebook.GetPageCount()
        number = (self.notebook.GetSelection() + step) % count
        self._select_tab(self.notebook.GetPage(number))

    def _show_watchlist_tab(self):
        """The Watchlist tab's panel, made the first time and read again from disk each time after, since the background poll changes it."""
        if self.watchlist_panel is None:
            from .gui_watchlist import WatchlistPanel

            panel = WatchlistPanel(self._watchlist_holder, self)
            self._watchlist_holder.GetSizer().Add(panel, 1, wx.EXPAND)
            self._watchlist_holder.Layout()
            self.watchlist_panel = panel
        else:
            self.watchlist_panel._reload()
        return self.watchlist_panel

    def _run_series_merge_download(
        self, series_url, *, series_name=None, part_urls=None,
        params: Optional[_DownloadParams] = None, manage_busy: bool = True,
    ):
        if params is None:
            params = self._snapshot_download_params()
        try:
            from .ao3 import AO3Scraper
            from .erotica import LiteroticaScraper
            from .merge import merge_stories

            name = series_name
            work_urls = None
            if part_urls:
                # Literotica-style collapsed row. First try resolving the
                # canonical /series/se/<id> from the anchor part so we can
                # pick up chapters that never matched the search. Fall
                # back to the known part URLs if there's no series link.
                anchor = part_urls[0]
                try:
                    lit = LiteroticaScraper()
                    resolved = lit.resolve_series_url(anchor)
                except Exception as exc:
                    resolved = None
                    self._log(f"  (Couldn't resolve series URL: {exc})")
                if resolved:
                    self._log(f"Resolved full series: {resolved}")
                    try:
                        name, work_urls = lit.scrape_series_works(resolved)
                        series_url = resolved
                    except Exception as exc:
                        self._log(f"  (Series scrape failed: {exc}); using known parts.")
                        work_urls = None
                if not work_urls:
                    work_urls = part_urls
                    name = series_name or series_url
            else:
                # Match the non-merge series path: the params-built scraper
                # carries the session cookies, so a restricted AO3 series
                # lists (and downloads) with the user's login instead of
                # failing anonymously.
                scraper = self._scraper_for(
                    series_url,
                    webnovel_cookie=params.webnovel_cookie,
                    ao3_cookie=params.ao3_cookie,
                    ao3_user_agent=params.ao3_user_agent,
                    cf_solve=params.cf_solve,
                    scribblehub_cookie=params.scribblehub_cookie,
                    subscribestar_cookie=params.subscribestar_cookie,
                    storiesonline_cookie=params.storiesonline_cookie,
                )
                if AO3Scraper.is_series_url(series_url) and not isinstance(scraper, AO3Scraper):
                    scraper = AO3Scraper()
                elif LiteroticaScraper.is_series_url(series_url) and not isinstance(scraper, LiteroticaScraper):
                    scraper = LiteroticaScraper()

                self._log(f"Fetching series: {series_url}")
                name, work_urls = scraper.scrape_series_works(series_url)
            if not work_urls:
                self._log("No works found in this series.")
                return
            series_name = name

            self._log(f"Series: {series_name}")
            self._log(f"Downloading and merging {len(work_urls)} works...")
            self._tell_about_status_bar_once()

            stories = []
            failed = []
            for i, work_url in enumerate(work_urls, 1):
                if self._stop_requested(params):
                    raise DownloadCancelled("Stopped between parts of the series.")
                self._log(f"\n[{i}/{len(work_urls)}] {work_url}")
                doing = f'Downloading part {i} of {len(work_urls)} of "{series_name}"'
                part_job = activity.Job(f"{doing}.")
                progress = self._chapter_progress(part_job, doing, params)
                try:
                    work_scraper = self._scraper_for(
                        work_url,
                        webnovel_cookie=params.webnovel_cookie,
                        ao3_cookie=params.ao3_cookie,
                        ao3_user_agent=params.ao3_user_agent,
                        cf_solve=params.cf_solve,
                        scribblehub_cookie=params.scribblehub_cookie,
                        subscribestar_cookie=params.subscribestar_cookie,
                        storiesonline_cookie=params.storiesonline_cookie,
                    )
                    with self._site_slot_for(work_url):
                        stories.append(
                            work_scraper.download(work_url, progress_callback=progress)
                        )
                except DownloadCancelled:
                    raise
                except Exception as exc:
                    self._log(f"  Error: {exc}")
                    failed.append(work_url)
                finally:
                    part_job.end()

            if failed:
                self._log(
                    f"\n{len(failed)} of {len(work_urls)} part(s) failed and "
                    "were left out of the book:"
                )
                for u in failed:
                    self._log(f"  Failed: {u}")

            if not stories:
                self._log("Nothing downloaded.")
                return

            merged = merge_stories(series_name, series_url, stories)
            self._log(
                f"\nMerged {len(stories)} works / {len(merged.chapters)} sections"
            )
            doing = f'Downloaded {len(stories)} of {len(work_urls)} parts of "{series_name}"'
            with activity.Job(f"{doing}, saving.") as saving_job:
                path = self._export_story(merged, params, job=saving_job, doing=doing)
                finished = _finished_sentence(merged.title, params.fmt)
                saving_job.end(finished)
            self._log(f"Saved: {path}")
            self._announce(finished)
        except DownloadCancelled:
            # A merged book short of parts would read as complete, so
            # nothing is written.
            self._log(
                "\nSeries download stopped. Nothing was saved; the parts "
                "fetched so far are kept, so trying again carries on from "
                "there."
            )
        except _RenderCancelled as exc:
            self._log(f"\n{exc}")
        except Exception as exc:
            self._log(f"Series download failed: {exc}")
        finally:
            if manage_busy:
                self._set_busy(False)

    # ── Clipboard watch ──────────────────────────────────────

    def _on_watch_toggle(self, event):
        if self.watch_btn.GetValue():
            # Settle where to save now, while the user is at this
            # window. The watch itself runs from a timer, and a folder
            # picker opened from there would appear out of nowhere, in
            # front of whatever they had switched to. Without a folder,
            # a watched link used to download into whichever folder the
            # program happened to be running from.
            if not self._require_save_target():
                self.watch_btn.SetValue(False)
                self._log("Clipboard watch not started.")
                return
            self._watching = True
            self._watch_seen.clear()
            self._last_clip = self._get_clipboard()
            self._clip_timer.Start(2000)
            self._log("Watching clipboard. Copy a fanfiction URL to auto-download.")
            self.watch_btn.SetLabel(_("Stop &Watching"))
        else:
            self._watching = False
            self._clip_timer.Stop()
            self._log("Clipboard watch stopped.")
            self.watch_btn.SetLabel(_("&Watch Clipboard"))

    def _get_clipboard(self):
        # Wrap the whole read: on Linux/Wayland a flaky clipboard
        # manager can raise OSError mid-Open(); on macOS an in-flight
        # foreign copy can leave Open() returning False with a pending
        # request that the next read trips on. Without try/except an
        # exception here propagates up through the timer event handler
        # and silently kills the clipboard watch.
        text = ""
        try:
            if wx.TheClipboard.Open():
                try:
                    if wx.TheClipboard.IsSupported(wx.DataFormat(wx.DF_TEXT)):
                        data = wx.TextDataObject()
                        wx.TheClipboard.GetData(data)
                        text = data.GetText().strip()
                finally:
                    wx.TheClipboard.Close()
        except Exception:
            logger.debug("clipboard read failed", exc_info=True)
            return ""
        return text

    def _on_clip_timer(self, event):
        if not self._watching:
            return
        clip = self._get_clipboard()
        if clip == self._last_clip:
            return
        self._last_clip = clip

        from .sites import extract_story_url
        url = extract_story_url(clip)
        if not url:
            return
        if url in self._watch_seen:
            return

        if not self._save_target_ready():
            # The Save-to folder was emptied after the watch started.
            # This runs from a timer, so it cannot ask; and the link is
            # not marked as seen, so copying it again once a folder is
            # set downloads it.
            self._log(
                f"Clipboard: not downloading {url} because there is no "
                "folder to save to. Fill in Save to, or press Download "
                "once to choose a library folder."
            )
            return

        if self._is_batch_url(url):
            # Batch URLs still pop a picker on the main thread; the
            # clipboard watcher firing one mid-poll would be jarring.
            # Don't mark the URL as seen yet — if we drop it because
            # the app is busy, a subsequent clipboard hit (or the user
            # re-copying after the download finishes) needs to be able
            # to re-trigger it. Marking pre-busy permanently blacklisted
            # the URL for the rest of the watch session.
            if self._global_busy:
                self._log(f"Skipped (busy): {url}")
                return
            self._watch_seen.add(url)
            self._log(f"Clipboard detected: {url}")
            self.url_ctrl.SetValue(url)
            self._set_busy(True, kind="download")
            params = self._snapshot_download_params()
            threading.Thread(
                target=self._run_download, args=(url,),
                kwargs={"params": params}, daemon=True,
            ).start()
            return

        self._watch_seen.add(url)

        self._log(f"Clipboard detected: {url}")
        self.url_ctrl.SetValue(url)
        params = self._snapshot_download_params()
        self._enqueue_site_job(
            url,
            lambda u=url, p=params: self._run_download(u, params=p),
            params=params,
        )

    # ── Download worker ──────────────────────────────────────

    def _scraper_for(self, url, *, use_fichub=False, webnovel_cookie="",
                     ao3_cookie="", ao3_user_agent="", scribblehub_cookie="",
                     subscribestar_cookie="", storiesonline_cookie="",
                     cf_solve=False, use_cache=True):
        from .sites import detect_scraper
        cls = detect_scraper(url)
        # ``use_cache=False`` threads through every branch: a fresh-copy
        # re-pull must ignore the chapter cache or edited-upstream
        # chapters come back stale (_materialise_chapters serves any
        # cached chapter regardless of skip_chapters).
        base = {} if use_cache else {"use_cache": False}
        # cf_solve is a generic BaseScraper kwarg (every scraper accepts
        # it), so it rides in ``base`` and reaches whichever site class we
        # end up constructing — unlike the per-site cookie kwargs below.
        if cf_solve:
            base["cf_solve"] = True
        # use_fichub / *_cookie are per-site constructor kwargs; only forward
        # each to the scraper that accepts it so other site scrapers don't
        # choke on an unexpected kwarg.
        if use_fichub:
            from .scraper import FFNScraper
            if cls is FFNScraper:
                return cls(use_fichub=True, **base)
        if webnovel_cookie:
            from .webnovel import WebnovelScraper
            if cls is WebnovelScraper:
                return cls(session_cookie=webnovel_cookie, **base)
        if ao3_cookie or ao3_user_agent:
            from .ao3 import AO3Scraper
            if cls is AO3Scraper:
                return cls(
                    session_cookie=ao3_cookie,
                    session_user_agent=ao3_user_agent,
                    **base,
                )
        if scribblehub_cookie:
            from .scribblehub import ScribbleHubScraper
            if cls is ScribbleHubScraper:
                return cls(session_cookie=scribblehub_cookie, **base)
        if subscribestar_cookie:
            from .subscribestar import SubscribeStarScraper
            if cls is SubscribeStarScraper:
                return cls(session_cookie=subscribestar_cookie, **base)
        if storiesonline_cookie:
            from .erotica import StoriesOnlineScraper
            if cls is StoriesOnlineScraper:
                return cls(session_cookie=storiesonline_cookie, **base)
        return cls(**base)

    def _snapshot_download_params(self) -> _DownloadParams:
        """MAIN THREAD ONLY. Bundle every wx-widget setting a worker
        thread might need into an immutable :class:`_DownloadParams`.

        Call this just before queueing/spawning a download worker so
        the worker reads from the snapshot — never from
        ``self.<x>_ctrl`` directly. Batches snapshot once and reuse
        the same params for every item in the batch so changing the
        format dropdown mid-batch doesn't retroactively change which
        format old queued items export as.
        """
        from . import prefs as _p

        fmt = self.format_ctrl.GetString(self.format_ctrl.GetSelection())
        strip_notes = self.strip_notes_ctrl.GetValue()
        llm_strip_notes = (
            strip_notes and self.llm_strip_notes_ctrl.GetValue()
        )
        audio_backend = (
            self._selected_attribution_backend() if fmt == "audio" else None
        )
        # Snapshot the LLM connection whenever *either* feature needs it.
        # Resolving it once keeps a single Preferences read per click.
        llm_cfg = (
            self._llm_config_for_render()
            if (llm_strip_notes or audio_backend == "llm")
            else None
        )
        return _DownloadParams(
            fmt=fmt,
            raw_output_dir=(self.output_ctrl.GetValue() or "").strip(),
            filename_template=self.name_ctrl.GetValue(),
            hr_as_stars=self.hr_stars_ctrl.GetValue(),
            strip_notes=strip_notes,
            llm_strip_notes=llm_strip_notes,
            llm_render_config=llm_cfg if llm_strip_notes else None,
            attribution_llm_config=(
                llm_cfg if audio_backend == "llm" else None
            ),
            audio_backend=audio_backend,
            audio_size=(
                self._selected_size() if fmt == "audio" else None
            ),
            speech_rate=(
                self.speech_rate_ctrl.GetValue() if fmt == "audio" else None
            ),
            enabled_tts_providers=(
                tuple(self._enabled_tts_providers()) if fmt == "audio" else ()
            ),
            # Set-once options read from prefs since the round-10
            # declutter (Preferences → Downloads). Still snapshotted per
            # click so a queued batch keeps the values it started with.
            use_fichub=self.prefs.get_bool(_p.KEY_FICHUB),
            merge_series=self.prefs.get_bool(_p.KEY_MERGE_SERIES),
            cf_solve=self.prefs.get_bool(_p.KEY_CF_SOLVE),
            webnovel_cookie=(self.prefs.get(_p.KEY_WEBNOVEL_COOKIE) or "").strip(),
            ao3_cookie=(self.prefs.get(_p.KEY_AO3_COOKIE) or "").strip(),
            ao3_user_agent=(
                self.prefs.get(_p.KEY_AO3_USER_AGENT) or ""
            ).strip(),
            scribblehub_cookie=(
                self.prefs.get(_p.KEY_SCRIBBLEHUB_COOKIE) or ""
            ).strip(),
            subscribestar_cookie=(
                self.prefs.get(_p.KEY_SUBSCRIBESTAR_COOKIE) or ""
            ).strip(),
            storiesonline_cookie=(
                self.prefs.get(_p.KEY_STORIESONLINE_COOKIE) or ""
            ).strip(),
            html_style=(self.prefs.get(_p.KEY_HTML_STYLE) or "modern"),
            chapter_notes=(self.prefs.get(_p.KEY_CHAPTER_NOTES) or "keep"),
            send_to_abs=(
                self.abs_send_ctrl.GetValue() if fmt == "audio" else False
            ),
            stop_generation=self._stop_generation,
        )

    def _resolve_output_dir(self, story, params: _DownloadParams) -> str:
        """Pick the save folder for ``story``, auto-routing into the
        library's fandom subfolder when the user's Save-to folder
        matches the configured library root.

        Reads from a :class:`_DownloadParams` snapshot so worker
        threads don't touch wx widgets — see ``_snapshot_download_params``.

        Mirrors the CLI's ``_apply_library_autosort`` +
        ``_library_subdir_for`` behaviour so library-wide downloads
        sort the same way whether you start them from the GUI or the
        command line. If a fandom subfolder is missing, the user is
        asked once per-session before we create it — the answer is
        cached on ``_fandom_folder_decisions`` so subsequent downloads
        of the same fandom don't re-prompt.
        """
        from . import cli, prefs as _p

        raw_output = params.raw_output_dir
        if not raw_output:
            return raw_output
        base = Path(raw_output).expanduser()

        library_raw = (self.prefs.get(_p.KEY_LIBRARY_PATH, "") or "").strip()
        if not library_raw:
            return str(base)
        library_root = Path(library_raw).expanduser()
        try:
            same_root = base.resolve() == library_root.resolve()
        except OSError:
            same_root = str(base) == str(library_root)
        # Save-to is inside the library tree (root or a subfolder) when
        # we should let auto-sort steer adult/original adapter
        # downloads into their dedicated bucket. A save-to *outside*
        # the library root is the user pointing at a staging dir
        # explicitly and gets respected verbatim.
        try:
            base_resolved = base.resolve()
            library_resolved = library_root.resolve()
            inside_library = (
                base_resolved == library_resolved
                or library_resolved in base_resolved.parents
            )
        except OSError:
            inside_library = same_root
        if not inside_library:
            return str(base)

        from types import SimpleNamespace
        args_like = SimpleNamespace(
            output=str(library_root),
            _library_autosort=True,
            _library_template=(
                self.prefs.get(_p.KEY_LIBRARY_PATH_TEMPLATE)
                or "{fandom}/{title} - {author}.{ext}"
            ),
            _library_misc=(
                self.prefs.get(_p.KEY_LIBRARY_MISC_FOLDER) or "Misc"
            ),
            # Mirror the CLI's autosort namespace so adult and
            # original-fiction adapter downloads route to the user's
            # configured bucket names rather than the hardcoded
            # defaults baked into cli._library_subdir_for.
            _library_adult=(
                self.prefs.get(_p.KEY_LIBRARY_ADULT_FOLDER) or "Adult"
            ),
            _library_original=(
                self.prefs.get(_p.KEY_LIBRARY_ORIGINAL_FOLDER)
                or "Original Works"
            ),
            _library_adult_path=(
                self.prefs.get(_p.KEY_LIBRARY_ADULT_PATH, "") or ""
            ).strip(),
            format=params.fmt,
        )

        # A separate adult-library root supersedes the in-library Adult
        # subfolder for any inside-library save target: adult-adapter
        # downloads live in the wholly separate location the user chose.
        adult_root = cli._adult_root_override(story, args_like)
        if adult_root is not None:
            adult_root.mkdir(parents=True, exist_ok=True)
            return str(adult_root)

        subdir = cli._library_subdir_for(story, args_like)

        # Adult/original adapters with an inside-library save-to get
        # routed into their dedicated bucket regardless of whether the
        # user picked the library root or a subfolder. The save-target
        # gate used to require an exact root match, which meant any
        # remembered subfolder (e.g. last-used "Harry Potter/") silently
        # bypassed adult routing and put erotica downloads into the
        # fandom folder — the documented misfiling complaint. Adult
        # intent is unambiguous when the URL is an adult-site URL, so
        # we just do the right thing without prompting.
        if not same_root and subdir is not None:
            from .library.identifier import adapter_for_url
            from .library.template import (
                ADULT_FICTION_ADAPTERS, ORIGINAL_FICTION_ADAPTERS,
            )
            adapter = adapter_for_url(story.url or "")
            if adapter in ADULT_FICTION_ADAPTERS:
                bucket = (
                    self.prefs.get(_p.KEY_LIBRARY_ADULT_FOLDER) or "Adult"
                )
                target = library_root / bucket
                target.mkdir(parents=True, exist_ok=True)
                return str(target)
            if adapter in ORIGINAL_FICTION_ADAPTERS:
                bucket = (
                    self.prefs.get(_p.KEY_LIBRARY_ORIGINAL_FOLDER)
                    or "Original Works"
                )
                target = library_root / bucket
                target.mkdir(parents=True, exist_ok=True)
                return str(target)
            # Non-adult adapter inside a library subfolder: respect
            # whatever the user picked, don't second-guess.
            return str(base)
        if subdir is None or str(subdir) in ("", "."):
            return str(library_root)

        target = library_root / subdir
        if target.is_dir():
            return str(target)

        # First-time fandom: ask the user before creating the folder.
        # Cache their answer (per-fandom, per-session) so we don't
        # re-ask on the second Harry Potter fic of the session.
        fandom_key = str(subdir)
        decision = self._fandom_folder_decisions.get(fandom_key)
        if decision is None:
            decision = self._ask_create_fandom_folder(fandom_key, target)
            self._fandom_folder_decisions[fandom_key] = decision
        if decision:
            try:
                target.mkdir(parents=True, exist_ok=True)
                return str(target)
            except OSError as exc:
                self._log(
                    f"Could not create {target}: {exc}. "
                    "Saving into library root instead."
                )
        return str(library_root)

    def _ask_create_fandom_folder(self, fandom_key: str, target) -> bool:
        """Prompt the user to create a missing fandom subfolder.

        Runs on the main thread — every download worker funnels through
        ``_export_story`` via ``wx.CallAfter``-scheduled callbacks, but
        the export itself happens from the worker, so we marshal the
        message box explicitly. Returns True if the user accepted.
        """
        import threading as _th

        answer = {"value": False}
        done = _th.Event()

        def prompt():
            choice = wx.MessageBox(
                f"Create folder '{fandom_key}' for this fandom?\n\n"
                f"Full path:\n{target}",
                "New fandom folder",
                wx.YES_NO | wx.ICON_QUESTION,
                self,
            )
            answer["value"] = choice == wx.YES
            done.set()

        if wx.IsMainThread():
            prompt()
        else:
            with self._pending_worker_dialogs_lock:
                self._pending_worker_dialogs.add(done)
            try:
                wx.CallAfter(prompt)
                # Two minutes is well past any human "click yes/no"
                # reaction time. ``_on_close`` also sets ``done`` for
                # every registered event so a Quit-during-download
                # wakes us instantly — the timeout is just the ultimate
                # backstop for the (now extremely rare) case where the
                # frame is gone but no close handler fired.
                if not done.wait(timeout=120):
                    logger.debug(
                        "Fandom-folder prompt timed out (frame likely "
                        "destroyed); treating as 'no'."
                    )
            finally:
                with self._pending_worker_dialogs_lock:
                    self._pending_worker_dialogs.discard(done)
        return answer["value"]

    def _maybe_offer_library_as_default(self) -> bool:
        """One-time offer: if the user has scanned a library but hasn't
        set it as their default download folder, ask once.

        Silent no-op in every other case: already asked, already set,
        no library scanned, no scanned root with stories. The pref
        flag is flipped regardless of the user's answer so we don't
        nag on every launch. Returns whether it asked.
        """
        from . import prefs as _p

        if self.prefs.get_bool(_p.KEY_LIBRARY_DEFAULT_PROMPTED):
            return False
        if (self.prefs.get(_p.KEY_LIBRARY_PATH, "") or "").strip():
            return False
        try:
            from .library.index import LibraryIndex
        except Exception:
            return False
        try:
            idx = LibraryIndex.load()
            roots = idx.library_roots()
        except Exception:
            return False
        # Pick the root with the most tracked stories — that's
        # overwhelmingly the user's real library even if they poked
        # one-off scans elsewhere.
        best_root: str | None = None
        best_count = 0
        for root_str in roots:
            try:
                count = sum(1 for _ in idx.stories_in(Path(root_str)))
            except Exception:
                count = 0
            if count > best_count:
                best_count = count
                best_root = root_str
        if not best_root or best_count == 0:
            return False

        choice = wx.MessageBox(
            (
                f"You have a scanned library at:\n\n{best_root}\n\n"
                f"({best_count} tracked stor"
                f"{'y' if best_count == 1 else 'ies'})\n\n"
                "Use this folder as your default save location so new "
                "downloads sort into the right fandom folder "
                "automatically?"
            ),
            "ficary — Set library as default?",
            wx.YES_NO | wx.ICON_QUESTION,
            self,
        )
        self.prefs.set_bool(_p.KEY_LIBRARY_DEFAULT_PROMPTED, True)
        if choice == wx.YES:
            self.prefs.set(_p.KEY_LIBRARY_PATH, best_root)
            self.output_ctrl.SetValue(best_root)
            self._log(f"Library root set: {best_root}")
        return True

    def _export_story(self, story, params: _DownloadParams,
                      update_path=None, job=None, doing=None):
        """Run the configured exporter for ``story`` using the snapshot
        in ``params``.

        ``update_path`` is the exact file an update must replace. Without
        it the exporter re-derived the name from the upstream title and
        the filename template, so updating a book the user had renamed
        left the original untouched and wrote a second copy under the
        templated name.

        ``job`` is the download's sentence in the status bar and
        ``doing`` its start ("Downloading 2 of 5: "Title""): saving, and
        an audiobook's chapters as they are spoken, are said there. A
        caller without one gets a sentence of its own for an audiobook.

        Worker-thread safe: every value that used to be read live from
        ``self.<x>_ctrl`` now comes from the immutable snapshot. Audio
        attribution backend/size + LLM A/N config are pre-resolved on
        the main thread inside ``_snapshot_download_params`` so this
        path never has to call ``self._selected_attribution_backend``
        or ``self._llm_config_for_render`` off-main.
        """
        # An update owns its destination; autosort must not move it.
        output_dir = (
            str(Path(update_path).parent) if update_path
            else self._resolve_output_dir(story, params)
        )

        if params.fmt == "audio":
            from .tts import AudiobookCancelled, generate_audiobook

            making = f'Making the audiobook of "{story.title}"'

            def audio_progress(current, total, title):
                render_job.say(f"{making}, chapter {current} of {total}.")

            def checking_for_notes(place, chapters):
                # Every chapter is checked before any is read aloud. Once
                # that is over the sentence is the audiobook's own again,
                # until the first chapter is spoken.
                if place is None:
                    render_job.say(f"{making}.")
                else:
                    render_job.say(f"{making}, checking chapter {place} of {chapters} for author's notes.")

            backend = params.audio_backend or "builtin"
            size = params.audio_size
            rate = params.speech_rate if params.speech_rate is not None else 0
            # Two independent settings, two snapshot slots: LLM speaker
            # attribution and LLM A/N stripping can each be selected on
            # their own.
            llm_config = (
                params.attribution_llm_config if backend == "llm" else None
            )
            an_config = (
                params.llm_render_config if params.llm_strip_notes else None
            )
            size_note = f", size={size}" if size else ""
            llm_note = (
                f", AI={llm_config['provider']}/{llm_config['model']}"
                if llm_config else ""
            )
            self._log(
                f"\nGenerating audiobook (attribution={backend}{size_note}{llm_note}, "
                f"rate={rate:+d}%)..."
            )
            cancel = threading.Event()
            with self._render_cancel_lock:
                self._render_cancels.append(cancel)
                self._render_cancel = cancel
            # Stop pressed after this job was asked for, but before its
            # render was registered above, must still stop it. The
            # render checks the event before doing anything.
            if self._stop_requested(params):
                cancel.set()
            render_job = job if job is not None else activity.Job(f"{making}.")
            try:
                try:
                    m4b = generate_audiobook(
                        story, output_dir,
                        progress_callback=audio_progress,
                        speech_rate=rate,
                        attribution_backend=backend,
                        attribution_model_size=size,
                        attribution_llm_config=llm_config,
                        llm_an_config=an_config,
                        enabled_tts_providers=list(
                            params.enabled_tts_providers
                        ),
                        strip_notes=params.strip_notes,
                        hr_as_stars=params.hr_as_stars,
                        chapter_notes=params.chapter_notes,
                        cancel_event=cancel,
                        note_progress=checking_for_notes,
                    )
                except AudiobookCancelled as exc:
                    # Translate here, where tts is already imported, so
                    # the outer handler doesn't drag the whole audio
                    # stack into application startup.
                    raise _RenderCancelled(str(exc)) from exc
            finally:
                if job is None:
                    render_job.end()
                with self._render_cancel_lock:
                    if cancel in self._render_cancels:
                        self._render_cancels.remove(cancel)
                    remaining = list(self._render_cancels)
                    # Only surrender the shared pointer if it is still
                    # ours; a later render may have replaced it.
                    if self._render_cancel is cancel:
                        self._render_cancel = (
                            remaining[-1] if remaining else None
                        )
            if params.send_to_abs and m4b is not None:
                self._upload_to_abs(m4b, story)
            if m4b is not None:
                self._auto_index_download(m4b)
            return m4b

        from .exporters import EXPORTERS, ExportStopped
        exporter = EXPORTERS[params.fmt]
        an_llm_config = params.llm_render_config if params.llm_strip_notes else None
        if an_llm_config:
            # One line, and where the rest is: the check can take
            # minutes, and someone reading this log saw the line and
            # then nothing.
            where = (
                ", one call per chapter. The status bar says which chapter it is on."
                if job is not None else " (one call per chapter)"
            )
            self._log(
                f"  AI A/N check: {an_llm_config['provider']}/"
                f"{an_llm_config['model']}{where}"
            )
        if job is not None:
            # The AI check can take minutes, which "saving" alone would
            # not explain.
            saving = "checking for author's notes, then saving" if an_llm_config else "saving"
            job.say(f"{doing}, {saving}.")

        def checking_for_notes(place, chapters):
            # Which chapter the check is on, where a download's chapters
            # are said; "saving" again once it is over. One sentence sat
            # there for the whole check, six and a half minutes for a long book.
            if job is None:
                return
            if place is None:
                job.say(f"{doing}, saving.")
            else:
                job.say(f"{doing}, checking chapter {place} of {chapters} for author's notes.")

        try:
            path = exporter(
                story, output_dir, template=params.filename_template,
                hr_as_stars=params.hr_as_stars, strip_notes=params.strip_notes,
                html_style=params.html_style,
                chapter_notes=params.chapter_notes,
                llm_config=an_llm_config,
                progress=self._export_line,
                output_path=update_path,
                note_progress=checking_for_notes,
                # Stop during the AI check stops the download, as it does
                # between chapters (see exporters.ExportStopped).
                should_stop=lambda: self._stop_requested(params),
            )
        except ExportStopped as exc:
            self._log(f"  {exc}")
            raise DownloadCancelled(str(exc)) from exc
        self._auto_index_download(path)
        return path

    def _auto_index_download(self, path):
        """Record a just-exported file in the library index when it
        landed inside a configured library (main or separate adult
        root), so it shows up in the story list and the update tools
        without waiting for the next manual Scan Library.

        Worker-thread safe (no wx); prefs reads off-main follow the
        same pattern as _resolve_output_dir. Never raises — indexing
        is best-effort on top of an already-successful download.
        """
        try:
            from . import prefs as _p
            from .library.scanner import (
                library_skip_reason, record_downloaded_file,
            )
            library_root = (
                self.prefs.get(_p.KEY_LIBRARY_PATH, "") or ""
            ).strip() or None
            adult_root = (
                self.prefs.get(_p.KEY_LIBRARY_ADULT_PATH, "") or ""
            ).strip() or None
            recorded = record_downloaded_file(
                path, library_root=library_root, adult_root=adult_root,
            )
            if recorded:
                self._log("  Added to library index.")
                # Reflect the new story in the embedded list immediately.
                # Runs on a worker thread, so hop to the main thread.
                wx.CallAfter(self._refresh_library_panel)
                self._read_into_find(path)
            else:
                self._log(
                    "  " + library_skip_reason(path, library_root, adult_root),
                )
        except Exception:
            logger.debug("auto-index after download failed", exc_info=True)

    def _refresh_library_panel(self, *, keep_order=False):
        """Ask the embedded library list to reload from the index soon.

        Main-thread only; no-op if the panel isn't up yet (early
        startup). Requests within a few hundred milliseconds collapse
        into one reload: concurrent per-site downloads finish in bursts,
        and each used to trigger its own full rebuild of the list.
        ``keep_order``: see ``LibraryPanel.refresh_soon``."""
        panel = getattr(self, "library_panel", None)
        if panel is not None:
            try:
                panel.refresh_soon(keep_order=keep_order)
            except Exception:
                logger.debug("library panel refresh failed", exc_info=True)

    def _upload_to_abs(self, m4b_path, story):
        """Push a finished M4B to Audiobookshelf. Worker-thread safe (no
        wx); logs success/failure and never raises — a bad upload must
        not fail the render that produced the file."""
        try:
            from .audiobookshelf import ABSConfigError, upload_file
            upload_file(
                m4b_path, title=story.title, author=story.author,
                prefs=self.prefs,
            )
            self._log("Uploaded to Audiobookshelf.")
        except ABSConfigError as exc:
            self._log(f"Audiobookshelf not configured: {exc}")
        except Exception as exc:
            self._log(f"Audiobookshelf upload failed: {exc}")

    def _run_download(
        self, url, skip_chapters=0, is_update=False,
        update_path=None, refetch_all=False,
        params: Optional[_DownloadParams] = None,
    ):
        # ``params`` MUST be snapshotted on the main thread by the
        # caller. If None (legacy/test/internal callers that haven't
        # threaded params through yet), snapshot here as a fallback —
        # but flag it for cleanup so we eventually remove the off-main
        # widget reads completely.
        if params is None:
            logger.debug(
                "_run_download called without params; snapshotting on "
                "current thread (legacy path)."
            )
            params = self._snapshot_download_params()
        # The status bar's sentence for a single story, and what it says
        # once the story is done.
        job = None
        job_result = ""
        try:
            if self._stop_requested(params):
                # Queued before Stop and started just as Stop was
                # dropping the waiting ones.
                self._log(f"Not started, downloads were stopped: {url}")
                return DownloadOutcome(ok=False, reason="stopped")
            from .ao3 import AO3Scraper
            from .erotica import LiteroticaScraper
            from .updater import ChaptersNotReadableError, read_chapters

            # FicHub fast-path only on fresh downloads — updates and
            # fresh-copies re-pulls must read from the source. The
            # scraper itself also guards on skip_chapters, but gating
            # here keeps the picker/series branches below on plain
            # scrapers too.
            scraper = self._scraper_for(
                url, use_fichub=(params.use_fichub and not is_update),
                webnovel_cookie=params.webnovel_cookie,
                ao3_cookie=params.ao3_cookie,
                ao3_user_agent=params.ao3_user_agent,
                cf_solve=params.cf_solve,
                scribblehub_cookie=params.scribblehub_cookie,
                subscribestar_cookie=params.subscribestar_cookie,
                storiesonline_cookie=params.storiesonline_cookie,
                # Fresh-copy re-pull ignores the chapter cache so edited
                # chapters actually refetch (audit #1).
                use_cache=not refetch_all,
            )

            if not is_update and AO3Scraper.is_bookmarks_url(url):
                # The cookie-carrying scraper built above IS an AO3Scraper
                # for a bookmarks URL — a fresh anonymous instance here
                # silently listed only the public subset of the user's
                # bookmarks, defeating the cookie's headline use case.
                self._run_picker_download(
                    url, scraper, kind="bookmarks", params=params,
                )
                return

            if not is_update and AO3Scraper.is_reading_list_url(url):
                # Must run before the author check — is_author_url matches
                # any /users/<name> URL, which used to silently list the
                # user's AUTHORED works for a marked-for-later URL.
                self._run_picker_download(
                    url, scraper, kind="readings", params=params,
                )
                return

            if not is_update and scraper.is_forum_url(url):
                # Forum-backed sites (The Mousepad) keep their stories in
                # sections rather than under an author. Runs before the
                # author check for the same reason the bookmarks check
                # does: is_author_url is the broad catch-all.
                self._run_picker_download(
                    url, scraper, kind="forum", params=params,
                )
                return

            if not is_update and scraper.is_author_url(url):
                self._run_picker_download(
                    url, scraper, kind="author", params=params,
                )
                return

            if not is_update and (
                AO3Scraper.is_series_url(url)
                or LiteroticaScraper.is_series_url(url)
            ):
                # Ensure scraper matches the series host
                if AO3Scraper.is_series_url(url) and not isinstance(scraper, AO3Scraper):
                    scraper = AO3Scraper()
                elif LiteroticaScraper.is_series_url(url) and not isinstance(scraper, LiteroticaScraper):
                    scraper = LiteroticaScraper()
                if params.merge_series:
                    # Runs synchronously on this (raw) thread; let
                    # _run_download's own finally clear busy so it isn't
                    # cleared twice.
                    self._run_series_merge_download(
                        url, params=params, manage_busy=False
                    )
                else:
                    self._run_series_download(url, scraper, params=params)
                return

            if is_update and update_path is not None:
                from . import cli

                if cli._is_literotica_series(scraper, url):
                    job = activity.Job(f'Updating "{Path(update_path).stem}".')
                    outcome, job_result = self._update_merged_series(
                        url, scraper, update_path=Path(update_path), params=params, job=job,
                    )
                    return outcome

            scraper.parse_story_id(url)

            if is_update and update_path is not None:
                doing = f'Updating "{Path(update_path).stem}"'
            else:
                doing = f"Downloading from {source_display_name(url)}"
            self._tell_about_status_bar_once()
            job = activity.Job(f"{doing}.")
            progress = self._chapter_progress(job, doing, params)

            # Fresh-copies updates always re-fetch the whole story, so
            # skipping the existing chapters on the initial download is
            # a wasted round-trip — we'd pull just the new chapters,
            # then immediately fetch every chapter from 1 again. Fetch
            # the full story directly and skip the merge helper below.
            if is_update and refetch_all:
                self._log("Fresh-copies mode — re-downloading every chapter.")
                initial_skip = 0
            else:
                initial_skip = skip_chapters
            from . import chapter_match, cli

            # The book as it is, read first: to match its chapters to the
            # site's, to keep the ones the site took down, and so nothing
            # is written that loses one (Matt's rule, 2026-11-24).
            book = None
            if is_update and update_path is not None:
                try:
                    book = read_chapters(update_path)
                except ChaptersNotReadableError as exc:
                    self._log(
                        f"Couldn't read existing chapters ({exc}); "
                        "re-downloading full story..."
                    )

            # A site that lists its chapters is matched against the book
            # instead of going by position: only the chapters the book
            # lacks are downloaded, wherever the site has them.
            update_plan = None
            if is_update and not refetch_all and book is not None and getattr(scraper, "lists_chapters", False):
                with self._site_slot_for(url):
                    site_chapters = scraper.list_chapters(url)
                if site_chapters is not None:
                    try:
                        update_plan = chapter_match.plan_update(book, site_chapters)
                    except chapter_match.CannotMatch:
                        self._log(
                            "None of the book's chapters could be found on the "
                            "site by title, so it is updated by chapter count, as before."
                        )
                if update_plan is not None:
                    if not update_plan.new_positions:
                        self._log("Up to date. No new chapters.")
                        job_result = f"{Path(update_path).stem} is up to date. No new chapters."
                        self._announce(job_result)
                        return DownloadOutcome(ok=True, reason="already up to date")

            # Queued jobs hold their site's slot already. This is for
            # the times this method runs on a thread of its own.
            with self._site_slot_for(url):
                if update_plan is not None:
                    story = scraper.download(
                        url, progress_callback=progress,
                        chapters=[(position, position) for position in update_plan.new_positions],
                    )
                else:
                    story = scraper.download(
                        url, progress_callback=progress,
                        skip_chapters=initial_skip if book is not None or not is_update else 0,
                    )

            if is_update and not refetch_all and book is not None and len(story.chapters) == 0:
                self._log("Up to date. No new chapters.")
                job_result = f"{story.title} is up to date. No new chapters."
                self._announce(job_result)
                return DownloadOutcome(ok=True, reason="already up to date")

            if is_update and not refetch_all and book is not None:
                new_count = len(story.chapters)
                # Merge-in-place: the book's chapters with the new ones.
                # Avoids re-downloading every chapter from upstream just
                # to re-export, which used to silently take minutes per
                # story on libraries without a populated local cache.
                self._log(
                    f"Found {new_count} new chapter(s). Merging "
                    f"with {len(book)} existing."
                )
                if update_plan is not None:
                    # Never merged by number: a chapter downloaded by its
                    # place on the site would replace the book's chapter
                    # at the same number.
                    story.chapters = chapter_match.apply_plan(
                        book, {chapter.number: chapter for chapter in story.chapters}, update_plan,
                    )
                else:
                    from .models import merge_chapter_lists
                    story.chapters, dupes = merge_chapter_lists(
                        book, list(story.chapters),
                    )
                    if dupes:
                        self._log(
                            f"  ({dupes} chapter(s) replaced by "
                            "re-downloaded versions)"
                        )
                from . import webnovel as _wn
                stubs = sum(
                    1 for c in story.chapters if _wn.is_locked_stub(c.html)
                )
                if stubs:
                    self._log(
                        f"  Note: {stubs} paywalled placeholder "
                        "chapter(s) remain. After unlocking them, "
                        "update from the command line with "
                        "--webnovel-cookie (or use Force Full "
                        "Refresh) to fetch the real text."
                    )

            if is_update and refetch_all and book:
                # A fresh copy keeps the book's chapters the site no
                # longer has, each after the chapter it followed.
                fresh_count = len(story.chapters)
                story.chapters = chapter_match.keep_taken_down(
                    book, story.chapters,
                    titles_from_author=getattr(scraper, "lists_chapters", False),
                )
                if len(story.chapters) > fresh_count:
                    self._log(
                        f"  Kept {cli._chapters(len(story.chapters) - fresh_count)} "
                        "the site no longer has."
                    )

            if is_update:
                # Whatever the update did, everything the book had must
                # be in what is about to be written.
                cli._refuse_to_lose_chapters(
                    book, story.chapters, skip_chapters,
                    titles_from_author=getattr(scraper, "lists_chapters", False),
                )

            self._log(f"\n  Title:    {story.title}")
            self._log(f"  Author:   {story.author}")
            self._log(f"  Chapters: {len(story.chapters)}")

            path = self._export_story(
                story, params, update_path=update_path, job=job, doing=doing,
            )
            self._log(f"\nDone! Saved to: {path}")
            job_result = _finished_sentence(story.title, params.fmt)
            self._announce(job_result)
            # Hand back what was written. Another caller may be joined to
            # this job through the per-site queue's single-flight
            # registry, and it needs the paths as much as the verdict.
            return DownloadOutcome(
                ok=True, saved_paths=[str(path)] if path else [],
            )

        except _RenderCancelled as exc:
            # The user asked for this. Reporting it as an error reads
            # like the render broke.
            self._log(f"\n{exc}")
            return DownloadOutcome(ok=False, reason="cancelled")
        except DownloadCancelled:
            self._log(STOPPED_PART_WAY_MESSAGE)
            return DownloadOutcome(ok=False, reason="stopped")
        except Exception as e:
            self._log(f"\nError: {e}")
            job_result = "A download failed. The status pane says why."
            self._announce(job_result)
            return DownloadOutcome(ok=False, reason=str(e))
        finally:
            if job is not None:
                job.end(job_result)
            # Legacy raw-thread callers (batch/series/author dispatch)
            # set ``_global_busy`` before spawning the thread and rely
            # on this clear-on-exit. Per-site queue workers run on
            # ``dlq-*`` threads and manage busy state via the queue
            # listener, so clearing ``_global_busy`` here would
            # clobber an unrelated in-flight search or batch.
            #
            # ``_picker_transferred_busy`` consumes-and-clears here:
            # the picker handler spawned a ``_run_picked_batch`` thread
            # that now owns the busy state, and that thread's own
            # ``finally`` clears it on completion. Clearing busy here
            # would race the user clicking Download again before the
            # batch starts.
            transferred = self._picker_transferred_busy
            self._picker_transferred_busy = False
            if (
                not transferred
                and not threading.current_thread().name.startswith(
                    WORKER_THREAD_PREFIX
                )
            ):
                self._set_busy(False)

    def _update_merged_series(self, url, scraper, *, update_path: Path, params, job):
        """Update a Literotica series saved as one book (File > Update Existing File, or Check for Updates in a story's menu): when the series has parts the book doesn't, download them all and rebuild it, old parts from the cache. Never loses a part: see cli._download_series_as_one. Returns the outcome and the sentence to leave in the status bar.

        Runs inside _run_download's try, which reports an error, a Stop, and ends ``job``.
        """
        from . import cli
        from .updater import read_chapters

        doing = f'Updating "{update_path.stem}"'
        self._tell_about_status_bar_once()
        keeping = cli._parts_in_merged_book(read_chapters(update_path))
        if not keeping:
            raise ValueError(
                "the book doesn't say which parts it has, so it was left as "
                "it was. Download the series again to have the new parts."
            )
        with self._site_slot_for(url):
            listing = scraper.scrape_series_works(url)
            listed = {cli.LiteroticaScraper.parse_story_id(part) for part in listing[1]}
            if listed <= keeping:
                self._log("Up to date. No new parts.")
                result = f"{update_path.stem} is up to date. No new parts."
                self._announce(result)
                return DownloadOutcome(ok=True, reason="already up to date"), result

            def report_part(number, count, title):
                job.say(f"{doing}, part {number} of {count}.")
                self._raise_if_stopped(params)

            story, parts = cli._download_series_as_one(
                scraper, url, report_part=report_part, keeping=keeping, listing=listing,
            )
        self._log(f"\n  Series:   {story.title}")
        self._log(f"  Parts:    {parts} ({max(parts - len(keeping), 0)} new)")
        path = self._export_story(story, params, update_path=update_path, job=job, doing=doing)
        self._log(f"\nDone! Saved to: {path}")
        result = _finished_sentence(story.title, params.fmt)
        self._announce(result)
        return DownloadOutcome(ok=True, saved_paths=[str(path)] if path else []), result

    def _run_series_download(self, url, scraper, *, params: Optional[_DownloadParams] = None):
        self._log(f"Fetching series: {url}")
        series_name, work_urls = scraper.scrape_series_works(url)
        if not work_urls:
            self._log("No works found in this series.")
            return
        self._log(f"Series: {series_name}")
        self._log(f"Found {len(work_urls)} works. Downloading in series order...")
        self._batch_download(
            work_urls, scraper, summary_label="Series", params=params,
            series_name=series_name,
        )

    def _run_author_download(self, url, scraper, *, params: Optional[_DownloadParams] = None):
        self._log(f"Fetching author page: {url}")
        author_name, story_urls = scraper.scrape_author_stories(url)
        if not story_urls:
            self._log("No stories found on the author page.")
            return
        self._log(f"Author: {author_name}")
        self._log(f"Found {len(story_urls)} stories. Downloading all...")
        self._batch_download(
            story_urls, scraper, summary_label="Author batch", params=params,
        )

    def _ask_reading_list(self, owner, lists):
        """Ask which of a Wattpad user's reading lists to show, from a worker thread, as ``_ask_forum_section`` asks for a section. Returns the chosen list's dict, or None if the user cancelled."""
        result: list = []
        done = threading.Event()
        with self._pending_worker_dialogs_lock:
            self._pending_worker_dialogs.add(done)

        def show():
            try:
                choices = []
                for reading_list in lists:
                    count = reading_list.get("count")
                    stories = f"{count} stories" if isinstance(count, int) else "story count unknown"
                    choices.append(f"{reading_list['name']} ({stories})")
                dlg = wx.SingleChoiceDialog(
                    self, f"{owner}'s reading lists on Wattpad. Choose one to list its stories:",
                    "Reading lists", choices,
                )
                try:
                    if dlg.ShowModal() == wx.ID_OK:
                        result.append(lists[dlg.GetSelection()])
                finally:
                    dlg.Destroy()
            except Exception as exc:
                logger.exception("Reading list picker failed: %s", exc)
                self._log(f"Could not show the reading lists: {exc}")
            finally:
                done.set()

        wx.CallAfter(show)
        done.wait()
        with self._pending_worker_dialogs_lock:
            self._pending_worker_dialogs.discard(done)
        return result[0] if result else None

    def _show_authors_favourites(self, story_url, story_path, title):
        """The library's Author's Favourites: the stories the author of ``story_url`` favourited, as the site keeps them (FanFiction.net's Favorite Stories, AO3's bookmarks, Royal Road's Favorites, Wattpad's reading lists), in the usual list to tick and download. Matt asked for it on 2026-12-01."""
        from .author_favourites import site_of

        if site_of(story_url) is None:
            return
        # A list like this one claims the app as a batch does: one at a time.
        if self._global_busy:
            message = (
                "Busy with another search or batch. Wait for it to finish, "
                "then try again."
            )
            self._log(message)
            self._announce_now(message)
            return
        params = self._snapshot_download_params()
        self._set_busy(True, kind="download")
        self._log(f"Looking up the favourites of the author of “{title}”...")
        threading.Thread(
            target=self._run_authors_favourites,
            args=(story_url, story_path, title, params),
            daemon=True,
        ).start()

    def _run_authors_favourites(self, story_url, story_path, title, params):
        """WORKER THREAD for ``_show_authors_favourites``: find the author's page, then show their favourites through ``_run_picker_download``, whose picker hands the busy flag to the batch it starts."""
        from . import author_favourites

        try:
            site = author_favourites.site_of(story_url)
            # Listing pages don't go through FicHub; the site's own
            # scraper, with any sign-in it has (AO3's for private
            # bookmarks).
            scraper = self._scraper_for(
                story_url, use_fichub=False,
                ao3_cookie=params.ao3_cookie,
                ao3_user_agent=params.ao3_user_agent,
                cf_solve=params.cf_solve,
            )
            # The author's page as the story's file links it, if that
            # link is on the story's own site and leads to favourites;
            # else as the story's page on the site gives it.
            author_url = author_favourites.author_url_from_file(story_path)
            address = ""
            if author_url and author_favourites.site_of(author_url) == site:
                address = author_favourites.favourites_address(site, author_url)
            if not address:
                author_url = author_favourites.author_url_from_site(story_url, scraper)
                address = author_favourites.favourites_address(site, author_url) if author_url else ""
            if not address:
                self._reply(f"Could not find who wrote “{title}” on its site.")
                return
            reason = self._run_picker_download(
                address, scraper, kind=author_favourites.PICKER_KIND[site], params=params,
            )
            if reason:
                self._announce_now(reason)
        except Exception as exc:  # noqa: BLE001 - said, not raised: this is a worker thread
            logger.exception("Author's favourites failed for %s", story_url)
            reason = f"Could not list the author's favourites: {exc}"
            self._log(reason)
            self._announce_now(reason)
        finally:
            # The picker's batch, when one started, owns the busy flag
            # now and clears it when it ends (as _run_download's finally).
            transferred = self._picker_transferred_busy
            self._picker_transferred_busy = False
            if not transferred:
                self._set_busy(False)

    def _ask_forum_section(self, forums):
        """Ask which forum section to list, from a worker thread.

        Returns the chosen forum dict, or None if the user cancelled.
        Blocks on an Event the same way the story picker does — the
        dialog has to be built and shown on the main thread, and the
        worker must not race ahead and start listing a section nobody
        picked.
        """
        if not forums:
            return None
        result: list = []
        done = threading.Event()
        with self._pending_worker_dialogs_lock:
            self._pending_worker_dialogs.add(done)

        def show():
            try:
                choices = []
                for f in forums:
                    count = f.get("topics")
                    # "unknown" rather than a confident 0 when the count
                    # didn't come back; both mean "can't tell you", but
                    # only one of them is a lie.
                    threads = (
                        f"{count} threads" if isinstance(count, int)
                        else "thread count unknown"
                    )
                    desc = (f.get("description") or "").strip()
                    line = f"{f['name']} ({threads})"
                    if desc:
                        line += f" — {desc}"
                    choices.append(line)
                dlg = wx.SingleChoiceDialog(
                    self, "Choose a story section to list:",
                    "The Mousepad sections", choices,
                )
                try:
                    if dlg.ShowModal() == wx.ID_OK:
                        result.append(forums[dlg.GetSelection()])
                finally:
                    dlg.Destroy()
            except Exception as exc:
                logger.exception("Forum section picker failed: %s", exc)
                self._log(f"Could not show the section list: {exc}")
            finally:
                done.set()

        wx.CallAfter(show)
        done.wait()
        with self._pending_worker_dialogs_lock:
            self._pending_worker_dialogs.discard(done)
        return result[0] if result else None

    def _run_picker_download(self, url, scraper, *, kind, params: Optional[_DownloadParams] = None):
        """Fetch a work list (author page or AO3 bookmarks) and open the
        picker so the user can choose which works to download before we
        start pulling chapters.

        Returns None once the picker has been shown, or the sentence
        saying why nothing was (already in the status pane), for a
        caller that says it aloud.

        Blocks the worker thread on a ``threading.Event`` until the
        modal picker resolves. Without that block, the worker's outer
        ``finally`` clause cleared ``_global_busy`` while the picker
        was still on screen, briefly leaving the app in an "idle"
        state — clipboard watcher and double-clicks could fire a
        second download into the gap.
        """
        from .scraper import FFNScraper

        label = {
            "bookmarks": "bookmarks",
            "readings": "reading list",
            "forum": "forum section",
            "favourites": "favourite stories",
            "rr_favourites": "favourites",
            "wattpad_lists": "reading lists",
        }.get(kind, "author page")
        self._log(f"Fetching {label}: {url}")
        try:
            if kind == "favourites":
                # A FanFiction.net author's Favorite Stories: a section of
                # their page the author list reads as well.
                owner, works = scraper.scrape_author_works(url, only_favorites=True)
                title = f"Favourite stories of {owner}"
            elif kind == "rr_favourites":
                owner, works = scraper.scrape_favorite_works(url)
                title = f"Favourites of {owner}"
            elif kind == "wattpad_lists":
                # Wattpad has no favourites; its users' reading lists are
                # what it keeps instead. One list goes straight to its
                # stories; several are asked about first.
                owner, lists = scraper.scrape_user_reading_lists(url)
                if not lists:
                    reason = f"{owner} has no public reading lists."
                    self._log(reason)
                    return reason
                chosen = lists[0] if len(lists) == 1 else self._ask_reading_list(owner, lists)
                if chosen is None:
                    reason = "No reading list chosen; nothing listed."
                    self._log(f"({reason})")
                    return reason
                _list_name, works = scraper.scrape_reading_list_works(chosen["url"])
                title = f"Reading list: {chosen['name']}"
            elif kind == "bookmarks":
                owner, works = scraper.scrape_bookmark_works(url)
                title = f"Bookmarks: {owner}"
            elif kind == "readings":
                owner, works = scraper.scrape_reading_list_works(url)
                title = f"Reading list: {owner}"
            elif kind == "forum":
                section_url = url
                if not scraper.parse_forum_id(section_url):
                    # The URL named the board, not one of its sections,
                    # so ask which one before listing thousands of
                    # threads from the wrong place.
                    self._log("Reading the list of story sections...")
                    forums = scraper.story_forums(progress=self._log)
                    chosen = self._ask_forum_section(forums)
                    if chosen is None:
                        self._log("(No section chosen — nothing listed.)")
                        return
                    section_url = chosen["url"]
                    self._log(f"Section: {chosen['name']}")
                owner, works = scraper.scrape_forum_works(
                    section_url, progress=self._log,
                )
                title = f"Stories in {owner}"
            elif isinstance(scraper, FFNScraper):
                owner, works = scraper.scrape_author_works(
                    url, include_favorites=True,
                )
                title = f"Stories by {owner}"
            elif hasattr(scraper, "scrape_author_works"):
                owner, works = scraper.scrape_author_works(url)
                title = f"Stories by {owner}"
            else:
                owner, story_urls = scraper.scrape_author_stories(url)
                works = [
                    {"title": u, "url": u, "author": owner, "section": "own"}
                    for u in story_urls
                ]
                title = f"Stories by {owner}"
        except Exception as exc:
            reason = f"Failed to list {label}: {exc}"
            self._log(reason)
            return reason

        if not works:
            where = {
                "bookmarks": "these bookmarks",
                "readings": "this reading list",
                "forum": "this forum section",
                "favourites": "the author's favourite stories",
                "rr_favourites": "the author's favourites",
                "wattpad_lists": "the author's reading lists",
            }.get(kind, "this author page")
            reason = f"No stories found in {where}."
            self._log(reason)
            return reason
        self._log(f"Loaded {len(works)} entries. Showing picker...")
        # What each story is called, so the batch can say which one it is on.
        titles = {
            work["url"]: work["title"]
            for work in works
            if work.get("url") and work.get("title") and work["title"] != work["url"]
        }

        picker_done = threading.Event()
        with self._pending_worker_dialogs_lock:
            self._pending_worker_dialogs.add(picker_done)

        def _handle_selection(selected_urls):
            spawned = False
            try:
                if not selected_urls:
                    self._log("(No selections — nothing downloaded.)")
                    # The Add Story window stays open through the picker
                    # for this flow, so cancelling returns the user to it
                    # (URL intact) rather than dumping them on the
                    # library. Clipboard-watch picks never opened it —
                    # land those on the library list as before.
                    if self.add_story_frame.IsShown():
                        self.url_ctrl.SetFocus()
                    else:
                        self._focus_current_tab()
                    return
                self._log(f"Downloading {len(selected_urls)} selected...")
                # Stay global-busy through the batch — the worker
                # thread we spawn here will clear it on exit.
                self._set_busy(True, kind="download")
                # Re-snapshot params on the main thread here (we ARE
                # on it inside _handle_selection) rather than capturing
                # the picker-open-time snapshot, since the user could
                # have flipped settings while the picker was up.
                batch_params = params or self._snapshot_download_params()
                threading.Thread(
                    target=self._run_picked_batch,
                    args=(selected_urls, kind),
                    kwargs={"params": batch_params, "titles": titles},
                    daemon=True,
                ).start()
                spawned = True
                # The batch is running now; dismissing here (not at
                # Download-click time) keeps the form on screen until
                # the picker resolves and lands focus on the library
                # list, where the status strip narrates progress.
                self._dismiss_add_story()
            finally:
                # Signal the outer ``_run_download`` finally to leave
                # ``_global_busy`` alone when a batch follow-up is now
                # carrying it. Has to land BEFORE ``picker_done.set()``
                # so the worker thread observes the write under the
                # Event's happens-before relationship.
                if spawned:
                    self._picker_transferred_busy = True
                picker_done.set()

        wx.CallAfter(self._open_picker, title, works, _handle_selection)
        # Block here so the worker's outer ``finally`` doesn't clear
        # ``_global_busy`` while the picker is still on screen. The
        # event is also registered in ``_pending_worker_dialogs`` so
        # ``_on_close`` can wake us instantly on app shutdown.
        picker_done.wait()
        with self._pending_worker_dialogs_lock:
            self._pending_worker_dialogs.discard(picker_done)

    def _open_picker(self, title, works, on_ok):
        # ``on_ok`` is called UNCONDITIONALLY exactly once. The worker
        # thread that triggered this dialog is blocked on
        # ``picker_done.wait()`` inside ``_run_picker_download`` and
        # ``on_ok`` is what sets that event — if dialog construction or
        # ``ShowModal`` raises and we skip ``on_ok``, the worker leaks
        # forever (no timeout on the wait). Even on a hard error the
        # worker has to be released with an empty selection so its
        # outer finally runs.
        picked_urls: list[str] = []
        try:
            dlg = StoryPickerDialog(self, title, works, prefs=self.prefs)
            try:
                if dlg.ShowModal() == wx.ID_OK:
                    picked_urls = dlg.picked_urls()
            finally:
                dlg.Destroy()
        except Exception as exc:
            logger.exception("Story picker dialog failed: %s", exc)
            self._log(f"Could not show picker: {exc}")
        finally:
            on_ok(picked_urls)

    def _run_picked_batch(self, urls, kind, *, params: Optional[_DownloadParams] = None,
                          titles: Optional[dict] = None):
        if params is None:
            # This runs on a worker thread; the fallback used to call
            # _snapshot_download_params() — a MAIN THREAD ONLY function
            # reading ~10 wx widgets. Fail loudly instead of racing the
            # GUI: the production path always snapshots in the picker
            # handler before spawning.
            raise RuntimeError(
                "_run_picked_batch requires a main-thread _DownloadParams "
                "snapshot; pass params from the spawning handler"
            )
        try:
            # Each url may target a different scraper (e.g. bookmarks can
            # include works outside the owner's own, but on AO3 they're
            # still AO3 works). Use per-URL scraper resolution.
            succeeded = 0
            failed = []
            started = 0
            stopped = False
            for i, story_url in enumerate(urls, 1):
                if self._stop_requested(params):
                    stopped = True
                    break
                started = i
                self._tell_about_status_bar_once()
                title = " ".join(str((titles or {}).get(story_url) or "").split())
                if title:
                    doing = f'Downloading {i} of {len(urls)}: "{title}"'
                    self._log(f"\n{doing}")
                else:
                    doing = f"Downloading {i} of {len(urls)} from {source_display_name(story_url)}"
                    self._log(f"\n[{i}/{len(urls)}] {story_url}")
                # The click-time snapshot governs the whole batch: without
                # it, restricted AO3 works in a picker batch downloaded
                # anonymously (AO3LockedError despite a saved cookie) and
                # the FicHub fast-path was silently ignored.
                scraper = self._scraper_for(
                    story_url, use_fichub=params.use_fichub,
                    webnovel_cookie=params.webnovel_cookie,
                    ao3_cookie=params.ao3_cookie,
                    ao3_user_agent=params.ao3_user_agent,
                    cf_solve=params.cf_solve,
                    scribblehub_cookie=params.scribblehub_cookie,
                    subscribestar_cookie=params.subscribestar_cookie,
                    storiesonline_cookie=params.storiesonline_cookie,
                )

                story_job = activity.Job(f"{doing}.")
                progress = self._chapter_progress(story_job, doing, params)

                try:
                    with self._site_slot_for(story_url):
                        story = scraper.download(
                            story_url, progress_callback=progress,
                        )
                    path = self._export_story(story, params, job=story_job, doing=doing)
                    self._log(f'  Saved "{story.title}": {path}')
                    succeeded += 1
                except DownloadCancelled:
                    self._log(STOPPED_PART_WAY_MESSAGE)
                    stopped = True
                    break
                except _RenderCancelled as exc:
                    self._log(f"  {exc}")
                    stopped = True
                    break
                except Exception as exc:
                    self._log(f"  Error: {exc}")
                    failed.append(story_url)
                finally:
                    story_job.end()
            label = {
                "bookmarks": "Bookmarks batch",
                "forum": "Forum section batch",
                "readings": "Reading list batch",
                "favourites": "Favourites batch",
                "rr_favourites": "Favourites batch",
                "wattpad_lists": "Reading list batch",
            }.get(kind, "Author batch")
            summary = _batch_summary(
                label, total=len(urls), succeeded=succeeded,
                failed=len(failed), started=started, stopped=stopped,
            )
            self._log(summary)
            if not stopped:
                self._announce(summary)
            for u in failed:
                self._log(f"  Failed: {u}")
        finally:
            self._set_busy(False)

    def _batch_download(
        self, story_urls, scraper, summary_label="Batch",
        *, params: Optional[_DownloadParams] = None,
        series_name: Optional[str] = None,
    ):
        if params is None:
            params = self._snapshot_download_params()
        self._tell_about_status_bar_once()

        succeeded = 0
        failed = []
        started = 0
        stopped = False
        for i, story_url in enumerate(story_urls, 1):
            if self._stop_requested(params):
                stopped = True
                break
            started = i
            self._log(f"\n[{i}/{len(story_urls)}] {story_url}")
            if series_name:
                doing = f'Downloading part {i} of {len(story_urls)} of "{series_name}"'
            else:
                doing = f"Downloading {i} of {len(story_urls)} from {source_display_name(story_url)}"
            story_job = activity.Job(f"{doing}.")
            progress = self._chapter_progress(story_job, doing, params)
            try:
                with self._site_slot_for(story_url):
                    story = scraper.download(story_url, progress_callback=progress)
                path = self._export_story(story, params, job=story_job, doing=doing)
                self._log(f'  Saved "{story.title}": {path}')
                succeeded += 1
            except DownloadCancelled:
                self._log(STOPPED_PART_WAY_MESSAGE)
                stopped = True
                break
            except _RenderCancelled as exc:
                self._log(f"  {exc}")
                stopped = True
                break
            except Exception as e:
                self._log(f"  Error: {e}")
                failed.append(story_url)
            finally:
                story_job.end()

        summary = _batch_summary(
            summary_label, total=len(story_urls), succeeded=succeeded,
            failed=len(failed), started=started, stopped=stopped,
        )
        self._log(summary)
        if not stopped:
            self._announce(summary)
        for u in failed:
            self._log(f"  Failed: {u}")

    # ── Menu bar ──────────────────────────────────────────────

    _SEARCH_MENU_ITEMS = (
        # (accel, site_key, menu_label). Each opens the one search
        # window on that site; the same keys choose a site inside it
        # (gui_search.SEARCH_SITES, which is in the same order).
        #
        # Literotica used to have its own entry on Ctrl+4 but is now
        # part of the unified Erotic Story Search — the standalone
        # frame was a narrower version of the fan-out, and carrying
        # both caused user confusion about which one to open when
        # looking for a Literotica tag. The accelerators shift up by
        # one so the menu stays contiguous; Wattpad moves to Ctrl+4,
        # Erotic Story Search takes Ctrl+5.
        ("Ctrl+1", "ffn", N_("Search &FFN")),
        ("Ctrl+2", "ao3", N_("Search &AO3")),
        ("Ctrl+3", "royalroad", N_("Search &Royal Road")),
        ("Ctrl+4", "wattpad", N_("Search &Wattpad")),
        ("Ctrl+5", "erotica", N_("&Erotic Story Search (all sites, incl. Literotica)")),
    )

    def _build_menu_bar(self):
        bar = wx.MenuBar()
        # The keys that work only while the Reader tab shows, the main window's own keys that it lends that tab, and the keys that work only while the Library tab shows, as (item, label, key) (_show_whether_reading).
        self._keys_for_the_reader_tab = []
        self._keys_lent_to_the_reader_tab = []
        self._keys_for_the_library_tab = []

        file_menu = wx.Menu()
        add_story_item = file_menu.Append(
            wx.ID_ANY, _("&Add Story...") + "\tCtrl+D",
            _("Open the Add Story window to download a story into the library."),
        )
        self.Bind(wx.EVT_MENU, self._on_add_story, add_story_item)
        file_menu.AppendSeparator()
        # Ctrl+U / Ctrl+Shift+U now belong to the two "check for
        # updates" actions (library bulk check + app self-update).
        # The manual single-file update moves to Ctrl+Shift+F, and the
        # force-refetch variant to Ctrl+Shift+R (Refetch).
        update_item = file_menu.Append(
            wx.ID_ANY, _("&Update File...") + "\tCtrl+Shift+F",
        )
        self.Bind(wx.EVT_MENU, self._on_update, update_item)
        update_fresh_item = file_menu.Append(
            wx.ID_ANY,
            _("Update File with &Fresh Copy...") + "\tCtrl+Shift+R",
        )
        self.Bind(
            wx.EVT_MENU, self._on_update_refetch_all, update_fresh_item,
        )
        file_menu.AppendSeparator()
        add_from_list_item = file_menu.Append(
            wx.ID_ANY, _("Add from URL &list...") + "\tCtrl+Shift+L",
        )
        self.Bind(
            wx.EVT_MENU, self._on_add_from_url_list, add_from_list_item,
        )
        # On the Reader tab, Ctrl+. is the reader's Stop reading, as it was in the reader's own window.
        stop_item = file_menu.Append(
            wx.ID_ANY, _(STOP_MENU_LABEL) + "\t" + STOP_MENU_SHORTCUT,
            _("Stop every download and audiobook in progress. Chapters "
            "already fetched are kept."),
        )
        self.Bind(wx.EVT_MENU, self._on_stop, stop_item)
        self._keys_lent_to_the_reader_tab.append((stop_item, _(STOP_MENU_LABEL), STOP_MENU_SHORTCUT))
        file_menu.AppendSeparator()
        self._confirm_close_item = file_menu.AppendCheckItem(
            wx.ID_ANY, _("&Warn before closing during downloads"),
        )
        self.Bind(
            wx.EVT_MENU, self._on_confirm_close_menu,
            self._confirm_close_item,
        )
        file_menu.AppendSeparator()
        # The help is wx's own for Exit, given here so it can be translated.
        exit_item = file_menu.Append(wx.ID_EXIT, _("E&xit"), _("Quit this program"))
        self.Bind(wx.EVT_MENU, lambda e: self.Close(), exit_item)
        bar.Append(file_menu, _("&File"))

        edit_menu = wx.Menu()
        prefs_item = edit_menu.Append(
            wx.ID_PREFERENCES, _("&Preferences...") + "\tCtrl+,",
        )
        self.Bind(wx.EVT_MENU, self._on_preferences_menu, prefs_item)
        edit_menu.AppendSeparator()
        features_item = edit_menu.Append(
            wx.ID_ANY, _("Optional &Features..."),
        )
        self.Bind(wx.EVT_MENU, self._on_optional_features_menu, features_item)
        bar.Append(edit_menu, _("&Edit"))

        search_menu = wx.Menu()
        for accel, site_key, label in self._SEARCH_MENU_ITEMS:
            item = search_menu.Append(wx.ID_ANY, _(label) + "\t" + accel)
            # Closure captures site_key, not the loop variable.
            self.Bind(
                wx.EVT_MENU,
                lambda evt, k=site_key: self._open_search(k),
                item,
            )
        bar.Append(search_menu, _("&Search"))

        library_menu = wx.Menu()
        # Every Alt letter in this menu is its own: L F I R N U O P G V A S.
        # "Library..." (Ctrl+L) opened the Library window here; its jobs
        # are the items below and its settings are Library Settings.
        story_list_item = library_menu.Append(
            wx.ID_ANY, _("Go to Story &List") + "\tCtrl+L",
            _("Put the cursor on the list of your stories."),
        )
        self.Bind(wx.EVT_MENU, self._on_go_to_story_list, story_list_item)
        # Its key, Ctrl+F, is put on as the Library tab shows (_show_whether_reading): on the Reader tab Ctrl+F is the reader's Find.
        find_in_stories_label = _("&Find in Stories...")
        self.find_in_stories_item = library_menu.Append(
            wx.ID_ANY, find_in_stories_label,
            _("Find words in the text of every story in your library, and open "
            "a story at the first place it has them."),
        )
        self.Bind(wx.EVT_MENU, self._on_find_in_stories, self.find_in_stories_item)
        self._keys_for_the_library_tab.append((self.find_in_stories_item, find_in_stories_label, "Ctrl+F"))
        library_menu.AppendSeparator()
        # "Browse Library" (Ctrl+B) stood here. It dated from when the
        # story list was a window of its own, and since the list moved
        # into this one it only put the cursor back on the list.
        # Was the Library window's Scan Library button only.
        import_item = library_menu.Append(
            # The same words as IMPORT_EXISTING_FOLDER, which messages name it by.
            wx.ID_ANY, _("&Import Existing Folder..."),
            _("Read every story file in your library folder into the library, "
            "including ones Ficary did not download. Stories already "
            "listed stay listed."),
        )
        self.Bind(wx.EVT_MENU, self._on_import_existing_folder, import_item)
        # Was a button under the story list. It is about the whole
        # library, not about the selected story, so it belongs here, next
        # to the other command that reads the folders, and each one's
        # help line says how it differs from the other.
        rescan_item = library_menu.Append(
            wx.ID_ANY, _("&Rescan Library Folders"),
            _("Read the library folders again, and take off the list any "
            "story whose file is no longer there."),
        )
        self.Bind(wx.EVT_MENU, self._on_rescan_library_menu, rescan_item)
        library_menu.AppendSeparator()
        # Two commands, chosen by the maintainer: the quick one fetches
        # what is already known to be waiting (found at launch), the
        # other asks the sites about every story first.
        download_new_item = library_menu.Append(
            wx.ID_ANY, _("Download &New Chapters") + "\tCtrl+Shift+N",
            _("Download the stories already known to have new chapters, "
            "without asking the sites about any other story."),
        )
        self.Bind(wx.EVT_MENU, self._on_download_new_chapters, download_new_item)
        check_updates_item = library_menu.Append(
            wx.ID_ANY, _("Check All Stories for &Updates") + "\tCtrl+U",
            _("Ask the sites about every story in the library for new "
            "chapters, and download any it finds."),
        )
        self.Bind(
            wx.EVT_MENU, self._on_check_library_updates, check_updates_item,
        )
        # The Library window's two check boxes beside its update button.
        check_options_item = library_menu.Append(
            wx.ID_ANY, _("Check for Updates with &Options..."),
            _("Check every story for new chapters, choosing first whether to "
            "ask about recently checked and finished stories too, and "
            "whether to download every chapter again."),
        )
        self.Bind(
            wx.EVT_MENU, self._on_check_updates_with_options, check_options_item,
        )
        # Was the Library window's Cancel Update: stops the update and
        # nothing else, where Stop downloads stops everything.
        self._stop_library_update_item = library_menu.Append(
            wx.ID_ANY, _("Sto&p Library Update"),
            _("Stop the library update that is running. Other downloads "
            "carry on."),
        )
        self.Bind(
            wx.EVT_MENU, self._on_stop_library_update,
            self._stop_library_update_item,
        )
        self.Bind(
            wx.EVT_UPDATE_UI, self._on_update_stop_library_update,
            self._stop_library_update_item,
        )
        library_menu.AppendSeparator()
        reorganize_item = library_menu.Append(
            wx.ID_ANY, _("Reor&ganize Library..."),
            _("Move existing files to match the path template and sorting "
            "rules, after showing the planned moves."),
        )
        self.Bind(wx.EVT_MENU, self._on_reorganize_library, reorganize_item)
        review_item = library_menu.Append(
            wx.ID_ANY, _("Re&view Ambiguous Files..."),
            _("Review the files Ficary couldn't identify, and give each its "
            "story's details by hand."),
        )
        self.Bind(wx.EVT_MENU, self._on_review_ambiguous, review_item)
        manage_abandoned_label = _("Manage &Abandoned Stories...")
        manage_abandoned_item = library_menu.Append(
            wx.ID_ANY, manage_abandoned_label + "\tCtrl+Shift+A",
            _("Review, revive, or bulk-clear stories marked as abandoned "
            "work-in-progress."),
        )
        self.Bind(
            wx.EVT_MENU, self._on_manage_abandoned_menu, manage_abandoned_item,
        )
        # On the Reader tab, Ctrl+Shift+A picks the story's soundscape, as it did in the reader's own window.
        self._keys_lent_to_the_reader_tab.append((manage_abandoned_item, manage_abandoned_label, "Ctrl+Shift+A"))
        check_abandoned_item = library_menu.Append(
            wx.ID_ANY, _("&Check Abandoned Stories for Updates..."),
            _("Ask the sites about the stories on the abandoned list, choosing "
            "first how long ago they last updated. Any with new chapters come "
            "off the list and get them."),
        )
        self.Bind(wx.EVT_MENU, self._on_check_abandoned_menu, check_abandoned_item)
        library_menu.AppendSeparator()
        settings_item = library_menu.Append(
            # The same words as LIBRARY_SETTINGS_MENU_LABEL, which messages name it by.
            wx.ID_ANY, _("Library &Settings..."),
            _("The library folder, the separate adult library folder, how "
            "files are named and foldered, and when unfinished stories "
            "count as abandoned: the Library tab of Preferences."),
        )
        self.Bind(wx.EVT_MENU, self._on_library_settings, settings_item)
        bar.Append(library_menu, _("&Library"))

        reader_menu = wx.Menu()
        reader_item = reader_menu.Append(
            wx.ID_ANY, _("&Open reader...") + "\tCtrl+R",
        )
        self.Bind(wx.EVT_MENU, self._on_reader_menu, reader_item)
        # Each story command's item, by the ReaderPanel method it calls, and Close story's as "close_story".
        self.story_menu_items = {}
        for command in STORY_COMMANDS:
            if command is None:
                reader_menu.AppendSeparator()
                continue
            label = _(command.label)
            if command.key_on_reader_tab_only:
                # Its key is put on as the Reader tab shows (_show_whether_reading).
                item = reader_menu.Append(wx.ID_ANY, label)
                self._keys_for_the_reader_tab.append((item, label, command.key))
            elif command.key:
                item = reader_menu.Append(wx.ID_ANY, label + "\t" + command.key)
            else:
                item = reader_menu.Append(wx.ID_ANY, label)
            self.Bind(wx.EVT_MENU, lambda event, command=command: self._on_story_command(command), item)
            self.story_menu_items[command.method] = item
        close_story_label = _("&Close story")
        close_story_item = reader_menu.Append(wx.ID_ANY, close_story_label)
        self.story_menu_items["close_story"] = close_story_item
        self._keys_for_the_reader_tab.append((close_story_item, close_story_label, CLOSE_STORY_SHORTCUT))
        self.Bind(wx.EVT_MENU, self._on_close_story, close_story_item)
        reader_menu.AppendSeparator()
        # E: S is Smaller text's.
        soundscape_item = reader_menu.Append(
            wx.ID_ANY, _("Soundscape &editor..."),
        )
        self.Bind(wx.EVT_MENU, self._on_soundscape_editor, soundscape_item)
        bar.Append(reader_menu, _("&Reader"))

        watchlist_menu = wx.Menu()
        watchlist_item = watchlist_menu.Append(
            wx.ID_ANY, _("&Manage Watchlist") + "\tCtrl+W",
            _("The Watchlist tab."),
        )
        self.Bind(wx.EVT_MENU, self._on_watchlist_menu, watchlist_item)
        run_watches_item = watchlist_menu.Append(
            wx.ID_ANY, _("&Run All Watches Now") + "\tCtrl+Shift+W",
            _("Poll every enabled watch now, from any tab."),
        )
        self.Bind(wx.EVT_MENU, self._on_run_all_watches, run_watches_item)
        bar.Append(watchlist_menu, _("&Watchlist"))

        view_menu = wx.Menu()
        # The tabs, from anywhere in the window: Ctrl+Tab works only
        # from inside one.
        next_tab_item = view_menu.Append(wx.ID_ANY, _("&Next Tab") + "\tCtrl+PgDn")
        self.Bind(wx.EVT_MENU, self._on_next_tab, next_tab_item)
        previous_tab_item = view_menu.Append(wx.ID_ANY, _("&Previous Tab") + "\tCtrl+PgUp")
        self.Bind(wx.EVT_MENU, self._on_previous_tab, previous_tab_item)
        view_menu.AppendSeparator()
        log_submenu = wx.Menu()
        self._log_level_items = {}
        for lvl in _LOG_LEVELS:
            item = log_submenu.AppendRadioItem(wx.ID_ANY, lvl)
            self._log_level_items[lvl] = item
            self.Bind(
                wx.EVT_MENU,
                lambda evt, name=lvl: self._on_log_level_menu(name),
                item,
            )
        view_menu.AppendSubMenu(log_submenu, _("Log &Level"))
        self._log_to_file_item = view_menu.AppendCheckItem(
            wx.ID_ANY, _("&Save log to file"),
        )
        self.Bind(wx.EVT_MENU, self._on_log_to_file_menu, self._log_to_file_item)
        view_menu.AppendSeparator()
        open_log = view_menu.Append(wx.ID_ANY, _("&Open log folder"))
        self.Bind(wx.EVT_MENU, self._on_open_log_folder, open_log)
        bar.Append(view_menu, _("&View"))

        help_menu = wx.Menu()
        manual_item = help_menu.Append(wx.ID_HELP, _("Read the &Manual") + "\tF1")
        self.Bind(wx.EVT_MENU, self._on_open_manual, manual_item)
        check_item = help_menu.Append(
            wx.ID_ANY, _("&Check for App Updates...") + "\tCtrl+Shift+U",
        )
        self.Bind(wx.EVT_MENU, self._on_check_updates_menu, check_item)
        help_menu.AppendSeparator()
        # The help is wx's own for About, given here so it can be translated.
        about_item = help_menu.Append(wx.ID_ABOUT, _("&About Ficary"), _("Show about dialog"))
        self.Bind(wx.EVT_MENU, self._on_about, about_item)
        bar.Append(help_menu, _("&Help"))

        self.SetMenuBar(bar)

        # Reflect current log-level / log-to-file state. _load_prefs runs
        # after _build_ui and will re-sync these once prefs are read.
        current_level = _LOG_LEVELS[self._log_level_idx]
        self._log_level_items[current_level].Check(True)
        self._log_to_file_item.Check(self._log_to_file_enabled)

    def _on_log_level_menu(self, level_name):
        if level_name in _LOG_LEVELS:
            self._set_log_level_idx(_LOG_LEVELS.index(level_name))

    def _on_log_to_file_menu(self, event):
        self._set_log_to_file(self._log_to_file_item.IsChecked())

    def _on_confirm_close_menu(self, event):
        from . import prefs as _p
        self.prefs.set_bool(
            _p.KEY_CONFIRM_CANCEL_ON_CLOSE,
            self._confirm_close_item.IsChecked(),
        )

    def _on_preferences_menu(self, event, page=None):
        """Edit > Preferences, and Library > Library Settings, which opens it on its Library tab (``page="library"``)."""
        from . import prefs as _p
        from .preferences import PreferencesDialog

        # The dialog seeds its copies of the download-form fields
        # (filename template, format, log level, ...) from prefs, but
        # the form only persists those on app close. Without this
        # snapshot the dialog loads last session's values and writes
        # them back on OK, and apply_preferences() then pushes the
        # stale values into the live form.
        self._save_prefs()
        library_folder_keys = (_p.KEY_LIBRARY_PATH, _p.KEY_LIBRARY_ADULT_PATH)
        library_folders = [self.prefs.get(key, "") or "" for key in library_folder_keys]
        abandon_after = self.prefs.get(_p.KEY_LIBRARY_ABANDONED_AFTER_DAYS, "") or ""
        dlg = PreferencesDialog(self, self.prefs, main_frame=self, page=page)
        try:
            dlg.ShowModal()
            new_language = dlg.new_language
        finally:
            dlg.Destroy()
        # The story list shows the library folders' stories: a folder
        # changed there shows its own now. The Library window reloaded
        # the list when it closed.
        if [self.prefs.get(key, "") or "" for key in library_folder_keys] != library_folders:
            self._refresh_library_panel()
        # A shorter wait before a quiet story is marked abandoned marks the
        # stories it catches now, not at the next check or update.
        if (self.prefs.get(_p.KEY_LIBRARY_ABANDONED_AFTER_DAYS, "") or "") != abandon_after:
            self._mark_quiet_stories_soon()
        if new_language:
            self._offer_restart_for_language(new_language)

    def _mark_quiet_stories_soon(self) -> None:
        """Run the abandoned sweep on a thread of its own, unless a library job is running (it then runs before the next check or update). The sweep says what it marked and reloads the story list."""
        from .library import launch_check

        if not self._may_sweep():
            return
        roots = launch_check.library_roots(self.prefs)
        if not roots:
            return
        threading.Thread(
            target=self.library_jobs._mark_quiet_stories, args=(roots,),
            name="library-abandoned-sweep", daemon=True,
        ).start()

    def _offer_restart_for_language(self, code: str) -> None:
        """Ask whether to restart Ficary now its language is ``code``, which only shows from a start. Restart now closes the window the usual way, so a running download is asked about first, and Ficary starts again once it has closed (main())."""
        global _start_again_after_close
        dialog = wx.MessageDialog(
            self,
            # Translators: asked after the language is changed in Preferences. {language} is the new language's own name ("Français").
            _("Ficary will be in {language} from the next time it starts. Restart it now?").format(language=translation.language_name(code)),
            _("Language"),
            style=wx.YES_NO | wx.YES_DEFAULT | wx.ICON_QUESTION,
        )
        dialog.SetYesNoLabels(_("&Restart now"), _("&Later"))
        try:
            answer = dialog.ShowModal()
        finally:
            dialog.Destroy()
        if answer != wx.ID_YES:
            return
        _start_again_after_close = True
        if not self.Close():
            # Asked about a running job, the answer was to keep it: the
            # window stays open, and the new language waits for a start.
            _start_again_after_close = False

    def _on_optional_features_menu(self, event):
        dlg = OptionalFeaturesDialog(self)
        try:
            dlg.ShowModal()
        finally:
            dlg.Destroy()

    def apply_preferences(self):
        """Called from PreferencesDialog after OK. Re-reads every pref
        the main form mirrors and pushes it into the live controls so
        the change takes effect immediately, without waiting for an
        app restart. Also re-syncs the View/File menu check items and
        re-applies logging config.
        """
        from . import prefs as _p

        # Download-form fields that mirror prefs. Save-to is not one of
        # them — Preferences no longer owns a default output folder, so
        # OKing the dialog must leave a staging folder set this session
        # alone.
        self.name_ctrl.SetValue(self.prefs.get(_p.KEY_NAME_TEMPLATE) or "")

        fmt = (self.prefs.get(_p.KEY_FORMAT) or "epub").lower()
        fmt_choices = ["epub", "html", "txt", "audio"]
        if fmt in fmt_choices:
            self.format_ctrl.SetSelection(fmt_choices.index(fmt))
            self._update_audio_panel_visibility()

        self.hr_stars_ctrl.SetValue(self.prefs.get_bool(_p.KEY_HR_AS_STARS))
        self.strip_notes_ctrl.SetValue(self.prefs.get_bool(_p.KEY_STRIP_NOTES))
        self.llm_strip_notes_ctrl.SetValue(
            self.prefs.get_bool(_p.KEY_LLM_STRIP_NOTES)
        )

        try:
            rate = int(self.prefs.get(_p.KEY_SPEECH_RATE) or "0")
        except (TypeError, ValueError):
            rate = 0
        self.speech_rate_ctrl.SetValue(max(-50, min(100, rate)))

        backend = self.prefs.get(_p.KEY_ATTRIBUTION_BACKEND) or "builtin"
        if backend in self._attribution_choices:
            self.attribution_ctrl.SetSelection(
                self._attribution_choices.index(backend)
            )
            self._refresh_attribution_status()
            self._refresh_size_choices(
                preferred=self.prefs.get(_p.KEY_ATTRIBUTION_MODEL_SIZE) or None,
            )

        # Logging: level and file-output may have changed — route through
        # the existing setters so menu check items re-sync and the live
        # handlers get rebuilt.
        # A changed log folder only takes effect when the file handler is
        # rebuilt — _apply_logging_config reuses an existing one in place.
        # If the configured folder no longer matches the open handler,
        # drop it so the _set_log_to_file call below reopens it there.
        fh = getattr(self, "_file_log_handler", None)
        if fh is not None:
            try:
                same_dir = Path(fh.baseFilename).parent == self._log_dir()
            except Exception:
                same_dir = False
            if not same_dir:
                logging.getLogger().removeHandler(fh)
                try:
                    fh.close()
                except Exception:
                    pass
                self._file_log_handler = None

        level = (self.prefs.get(_p.KEY_LOG_LEVEL) or "INFO").upper()
        if level in _LOG_LEVELS:
            self._set_log_level_idx(_LOG_LEVELS.index(level))
            for lvl_name, item in getattr(self, "_log_level_items", {}).items():
                item.Check(lvl_name == level)
        self._set_log_to_file(self.prefs.get_bool(_p.KEY_LOG_TO_FILE))
        if getattr(self, "_log_to_file_item", None) is not None:
            self._log_to_file_item.Check(self._log_to_file_enabled)

        # File-menu "warn before closing" toggle
        if getattr(self, "_confirm_close_item", None) is not None:
            self._confirm_close_item.Check(
                self.prefs.get_bool(_p.KEY_CONFIRM_CANCEL_ON_CLOSE)
            )

        # The check for new chapters: off ends it, on (or a library
        # folder newly set) starts it.
        if hasattr(self, "_story_checks"):
            self._story_checks_follow_the_setting()

        # Watchlist autopoll — reconfigure picks up interval changes
        # and starts/stops the thread to match the current pref.
        if getattr(self, "_watchlist_poller", None) is not None:
            self._watchlist_poller.reconfigure()

        # Remembering the story list's sort and filters, just turned on,
        # starts from the list as it is now, not as it was some earlier
        # time it was on.
        if getattr(self, "library_panel", None) is not None:
            self.library_panel.remember_view()

    # ── The Library menu ──
    # Its commands were the Library window's buttons until that window
    # went (Matt asked whether Ficary should open so many windows,
    # 2026-11-30): its settings are on the Library tab of Preferences,
    # its jobs run in self.library_jobs and report in this window's
    # status pane and status bar.

    def _on_go_to_story_list(self, event=None):
        """Ctrl+L: the Library tab, with the cursor on the story list, wherever it was in this window."""
        self._select_tab(self.library_panel, focus=False)
        self.library_panel.list_ctrl.SetFocus()

    def _on_find_in_stories(self, event=None):
        """Library > Find in Stories (Ctrl+F on the Library tab): find words in the text of every story in the library. Chosen from another tab, it shows the Library tab first, so closing the window, or the story opened from it, comes back there."""
        if self.notebook.GetCurrentPage() is not self.library_panel:
            self._select_tab(self.library_panel)
        self.find_in_stories.open()

    def _read_into_find(self, path) -> None:
        """A story just saved in the library, at ``path``, goes into Find in stories' search now, so the next search needn't read it. Safe from any thread."""
        self.find_in_stories.read_in(path)

    def _on_import_existing_folder(self, event):
        """Library > Import Existing Folder: read the library folders into the index."""
        self.library_jobs.import_folder()

    def _on_download_new_chapters(self, event):
        """Ctrl+Shift+N: download the stories already known to have new
        chapters, asking the sites about nothing else."""
        self.library_jobs.download_new_chapters()

    def _on_check_library_updates(self, event):
        """Ctrl+U: ask the sites about every story and download what has
        new chapters. The launch-time check is stopped by the update
        itself (LibraryJobs.check_updates)."""
        self.library_jobs.check_updates()

    def _on_check_updates_with_options(self, event):
        """Library > Check for Updates with Options: the update with Force
        recheck or Fresh copies, asked for each time and never kept."""
        from .library.gui import UpdateOptionsDialog

        dlg = UpdateOptionsDialog(self)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            force, refetch_all = dlg.force_recheck, dlg.refetch_all
        finally:
            dlg.Destroy()
        self.library_jobs.check_updates(force=force, refetch_all=refetch_all)

    def _on_stop_library_update(self, event):
        """Library > Stop Library Update: stop the update and nothing else,
        as the Library window's Cancel Update did. Stop downloads (Ctrl+.)
        stops every download as well."""
        from .library.jobs import NO_UPDATE_RUNNING_MESSAGE, UPDATE_ALREADY_STOPPING_MESSAGE, UPDATE_STOPPING_MESSAGE

        jobs = self.library_jobs
        if jobs.update_stopping:
            self._reply(UPDATE_ALREADY_STOPPING_MESSAGE)
        elif jobs.cancel_running_update():
            self._reply(UPDATE_STOPPING_MESSAGE)
        else:
            self._reply(NO_UPDATE_RUNNING_MESSAGE)

    def _on_update_stop_library_update(self, event):
        """Stop Library Update is on only while an update runs, so the menu says whether one is running."""
        event.Enable(self.library_jobs.update_running)

    def _on_reorganize_library(self, event):
        """Library > Reorganize Library: move files to match the path template, after showing the moves."""
        self.library_jobs.reorganize()

    def _on_review_ambiguous(self, event):
        """Library > Review Ambiguous Files: give unidentified files their story's address by hand."""
        self.library_jobs.review_ambiguous()

    def _on_library_settings(self, event):
        """Library > Library Settings: Preferences, on its Library tab."""
        self._on_preferences_menu(event, page="library")

    def _on_manage_abandoned_menu(self, event):
        """Open the abandoned-stories review dialog straight from the
        Library menu.

        Scoped to the configured library folder when there is one, else
        the dialog audits every indexed library.
        """
        from . import prefs as _p
        from .library.gui import AbandonedStoriesDialog
        raw = (self.prefs.get(_p.KEY_LIBRARY_PATH, "") or "").strip()
        root = Path(raw).expanduser() if raw else None
        if root is not None and not root.is_dir():
            root = None
        dlg = AbandonedStoriesDialog(self, root)
        try:
            answer = dlg.ShowModal()
        finally:
            dlg.Destroy()
        # Its Check for Updates button closes it and asks how far back to go.
        if answer == AbandonedStoriesDialog.CHECK_FOR_UPDATES:
            self._on_check_abandoned_menu(None)

    def _on_check_abandoned_menu(self, event):
        """Library > Check Abandoned Stories for Updates: ask how long ago the stories to check last updated, with how many that is, then run the check (``LibraryJobs.check_abandoned``)."""
        from .library.gui import ask_which_abandoned_to_check
        from .library.jobs import busy_message

        # Said before the question, not after it has been answered.
        running = self.library_jobs.running
        if running is not None:
            self._reply(busy_message(running))
            return
        # The folders the check will go through, so the question counts
        # only stories it will check: with the library folder missing it
        # says so now, as every library job does, not after the question.
        root = self.library_jobs._library_root()
        if root is None:
            return
        choice = ask_which_abandoned_to_check(self, self.library_jobs._roots(root))
        if choice is None:
            return
        self.library_jobs.check_abandoned(choice.within_years)

    def _on_reader_menu(self, event):
        """Open a story file in the in-app reader: an EPUB book, a web page or a text file, from Ficary or any other program. All files can be chosen too, and one the reader can't read says what it is."""
        with wx.FileDialog(
            self, "Open a downloaded story to read",
            wildcard=(
                "Stories (*.epub;*.html;*.htm;*.xhtml;*.txt)|*.epub;*.html;*.htm;*.xhtml;*.txt"
                "|All files (*.*)|*.*"
            ),
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()
        self._open_reader_for_file(path)

    def _open_reader_for_file(self, path, *, url="", title="", author=""):
        """Build a StorySource from an exported file and show the reader. Returns the reader's tab, or None when the story couldn't be opened, which has been said."""
        from .reader.source import StorySource, ReaderSourceError
        try:
            source = StorySource.from_file(path, url=url, title=title, author=author)
        except (ReaderSourceError, OSError) as exc:
            wx.MessageBox(str(exc), "Reader", wx.OK | wx.ICON_ERROR, self)
            return None
        return self._show_reader(source)

    def _show_reader(self, source):
        """Open ``source`` on the Reader tab, after the Watchlist tab, with the cursor in its text where it was left. A story open there already is put away first, its place saved, and its tab goes. Returns the reader's tab, or None when the reader couldn't open the story, which has been said."""
        old = self.reader_panel
        showing = self.notebook.GetCurrentPage()
        # Closing the story goes back to the tab it was opened from; when another story is opened from the Reader tab, to the one the first came from.
        came_from = self._tab_before_reader if old is not None and showing is old else showing
        if old is not None:
            # Put away before the new one reads where stories were left, so the same story opened again starts where it was, not where it was a few seconds before.
            self.reader_panel = None
            try:
                old.close()
            except Exception:  # noqa: BLE001 - the new story opens anyway, and the old one's tab still goes
                logger.exception("Putting away the story open in the reader failed")
        from .reader.gui import ReaderPanel
        try:
            panel = ReaderPanel(self.notebook, self, self.prefs, source)
        except Exception as exc:  # noqa: BLE001 - said in the status pane, not a traceback in the reader's place
            logger.exception("The reader couldn't open %s", getattr(source, "story_key", source))
            # What was made of it would sit over the tabs.
            for child in self.notebook.GetChildren():
                if isinstance(child, ReaderPanel) and child is not old and self.notebook.FindPage(child) == wx.NOT_FOUND:
                    child.Destroy()
            if old is not None:
                self._take_reader_tab_away(old, came_from)
                self._tab_before_reader = None
            self._show_whether_reading()
            self._reply(_("The reader couldn't open this story: {error}").format(error=exc))
            return None
        panel.Bind(wx.EVT_CHILD_FOCUS, lambda event, page=panel: self._remember_tab_focus(event, page))
        self.reader_panel = panel
        self._tab_before_reader = came_from
        # Translators: the name of the tab that shows the story being read, there while one is open.
        self.notebook.AddPage(panel, _("Reader"))
        self._select_tab(panel, focus=False)
        if old is not None:
            self._take_reader_tab_away(old, came_from)
        # Measured on this tab only: measuring every tab shows each in turn, and on Windows the cursor goes into each one shown.
        grow_to_fit(self, every_page=False)
        panel.text.SetFocus()
        return panel

    def _open_story_at_first_match(self, matches, search) -> None:
        """Find in stories' Open: the story ``matches`` names (a text_search.StoryMatches) on the Reader tab, at ``search``'s first match in it, with ``search`` as F3's from then on. Opened as the story list's Enter opens it, with the same title and author, which the search read it with. When it can't be opened, says why, and whatever was open stays open, with F3's search as it was."""
        from .library.browser import open_story_in_reader, story_file_or_say_why

        path = story_file_or_say_why(self, str(Path(matches.root) / matches.relpath))
        if path is None:
            return
        panel = open_story_in_reader(self, path, url=matches.url, title=matches.title, author=matches.author, reply=self._reply)
        if panel is None:
            return

        def go_to_the_match() -> None:
            # Once the cursor has gone into the story's text, so what the reader says about the match comes after the screen reader has said where the cursor is. Not when the story has been put away meanwhile, or Ficary has begun closing.
            if not self or self.reader_panel is not panel or self.find_in_stories.closing.is_set():
                return
            panel.go_to_first_match(search)

        wx.CallAfter(go_to_the_match)

    def _on_close_story(self, event=None):
        """Reader > Close story (Ctrl+F4 on the Reader tab): put the story away, its place saved, and take its tab away, going back to the tab it was opened from with the cursor where it was there."""
        panel = self.reader_panel
        if panel is None:
            self._say_no_story_open()
            return
        self.reader_panel = None
        try:
            panel.close()
        except Exception:  # noqa: BLE001 - the tab goes anyway: left there, it would be a story Ficary says isn't open, with the Reader tab's keys still on
            logger.exception("Putting away the story open in the reader failed")
        self._take_reader_tab_away(panel, self._tab_before_reader)
        self._tab_before_reader = None
        self._show_whether_reading()

    def _take_reader_tab_away(self, panel, back_to) -> None:
        """Take ``panel``'s tab out of the window, its story already put away. If it is the tab showing, ``back_to`` shows first (the Library tab if that has gone), with the cursor where it last was there: taking away the tab showing would leave the toolkit to choose the next, and on Windows to send the cursor into it."""
        if self.notebook.GetCurrentPage() is panel:
            if back_to is None or back_to is panel or self.notebook.FindPage(back_to) == wx.NOT_FOUND:
                back_to = self.library_panel
            self._select_tab(back_to)
        number = self.notebook.FindPage(panel)
        if number != wx.NOT_FOUND:
            self.notebook.RemovePage(number)
        self._tab_focus.pop(panel, None)
        panel.Destroy()

    def _on_story_command(self, command) -> None:
        """A Reader menu command for the story open on the Reader tab, from any tab: one about where the reader is looking shows the Reader tab first, with the cursor where it was there; the listening ones act from where you are. With no story open, says how to open one."""
        reader = self.reader_panel
        if reader is None:
            self._say_no_story_open()
            return
        if command.shows_reader_tab and self.notebook.GetCurrentPage() is not reader:
            self._select_tab(reader)
        getattr(reader, command.method)()

    def _say_no_story_open(self) -> None:
        self._reply(_("No story is open in the reader. Press Enter on a story in the story list, or choose Open reader (Ctrl+R) on the Reader menu."))

    def _reading(self) -> bool:
        """Whether the Reader tab is the one showing."""
        reader = self.reader_panel
        return reader is not None and self.notebook.GetCurrentPage() is reader

    def _show_whether_reading(self) -> None:
        """Make the window match whether the Reader tab is the one showing. There, the title names the story (NVDA+T and Alt+Tab say what is open, as the reader window's title did), the status bar starts with the chapter being read, and the Reader menu has the keys that work only there: [ and ], which pressed in the story list on another tab would turn the chapter of a story that isn't showing and bring its tab up (Windows leaves them to a text box either way); Ctrl+F, F3 and Shift+F3, the reader's Find; Ctrl+. and Ctrl+Shift+A, which the other tabs' Stop downloads and Manage Abandoned Stories lend it; and Ctrl+F4. On the Library tab, Ctrl+F is Find in Stories instead; on the other tabs it is nothing. A menu item's key is part of its label, so a key moves by relabelling: on Windows a greyed item's key is still taken, and does nothing."""
        from . import __version__

        on_library_tab = self.notebook.GetCurrentPage() is self.library_panel
        if on_library_tab != self._library_keys_given:
            self._library_keys_given = on_library_tab
            for item, label, key in getattr(self, "_keys_for_the_library_tab", []):
                item.SetItemLabel(label + "\t" + key if on_library_tab else label)
        reading = self._reading()
        if reading:
            # Translators: the main window's title while the Reader tab shows. {story} is the title of the story being read, {version} Ficary's version number.
            title = _("{story} - Ficary {version}").format(story=self.reader_panel.source.title, version=__version__)
        else:
            title = self._usual_title
        if self.GetTitle() != title:
            self.SetTitle(title)
        if reading != self._reader_keys_given:
            self._reader_keys_given = reading
            for item, label, key in getattr(self, "_keys_for_the_reader_tab", []):
                item.SetItemLabel(label + "\t" + key if reading else label)
            for item, label, key in getattr(self, "_keys_lent_to_the_reader_tab", []):
                item.SetItemLabel(label if reading else label + "\t" + key)
        self._refresh_status_bar()

    def _status_bar_lead(self) -> str:
        """What the status bar starts with: the chapter being read while the Reader tab shows, else nothing."""
        if not self._reading():
            return ""
        return self.reader_panel.status_line

    def _refresh_status_bar(self) -> None:
        """Have the status bar say what it should now, rather than at its next look."""
        bar = getattr(self, "status_bar", None)
        if bar:
            bar.refresh()

    def _on_rescan_library_menu(self, event):
        """Library > Rescan Library Folders: read the folders again and
        take stories whose files have gone off the story list. The list
        does the work and says when it has finished."""
        self.library_panel._on_rescan(event)

    def _on_soundscape_editor(self, event):
        """Open the soundscape editor (manage ambient audio definitions)."""
        from .soundscape.editor import SoundscapeEditorDialog
        with SoundscapeEditorDialog(self) as dlg:
            dlg.ShowModal()

    def _on_watchlist_menu(self, event):
        """Ctrl+W: the Watchlist tab, with the cursor on its list (or where it last was there)."""
        self._select_tab(self._watchlist_holder)

    def _on_run_all_watches(self, event=None):
        """Watchlist > Run All Watches Now (Ctrl+Shift+W), from any tab: it was Ctrl+R in the watchlist's own window, and Ctrl+R is Open reader in the main window. The tab showing stays; what the poll finds is said in the status pane and to the screen reader."""
        panel = self.watchlist_panel
        if panel is None:
            # Made, not shown: the poll needs the panel, the cursor
            # doesn't need to move.
            from .gui_watchlist import WatchlistPanel

            panel = WatchlistPanel(self._watchlist_holder, self)
            self._watchlist_holder.GetSizer().Add(panel, 1, wx.EXPAND)
            self._watchlist_holder.Layout()
            self.watchlist_panel = panel
        if panel._polling:
            message = "The watchlist is already being polled."
            self._log(message)
            self._announce_now(message)
            return
        self._log("Polling all enabled watches...")
        panel._on_run_all()

    def _on_check_updates_menu(self, event):
        """Manual trigger: unlike the silent launch check, this surfaces
        the 'no update available' case so the user sees their click did
        something.
        """
        from . import self_update
        self._log("Checking for updates...")

        def worker():
            try:
                info = self_update.check_for_update()
            except Exception as exc:
                logger.warning("Update check failed", exc_info=True)
                wx.CallAfter(self._log, f"Update check failed: {exc}")
                wx.CallAfter(
                    wx.MessageBox,
                    f"Update check failed:\n\n{exc}",
                    "Check for Updates",
                    wx.OK | wx.ICON_WARNING, self,
                )
                return
            if info is None:
                wx.CallAfter(self._reply, "You have the latest version of Ficary.")
                return
            # User asked explicitly — clear any previously-skipped
            # version and any in-flight snooze so the prompt actually
            # shows up regardless of how recently they hit "Remind Me
            # Later" or "Skip This Version".
            from . import prefs as _p
            self.prefs.set(_p.KEY_SKIPPED_VERSION, "")
            self.prefs.set(_p.KEY_UPDATE_SNOOZED_UNTIL, 0)
            # Fetch on this worker thread, not in _prompt_update — a
            # network call on the main thread would freeze the GUI.
            info["changelog"] = self_update.fetch_changelog_since()
            wx.CallAfter(self._prompt_update, info)

        threading.Thread(target=worker, daemon=True).start()

    def _on_about(self, event):
        import wx.adv
        from . import __version__
        info = wx.adv.AboutDialogInfo()
        info.SetName("Ficary")
        info.SetVersion(__version__)
        info.SetDescription(
            "Cross-platform fanfiction downloader.\n\n"
            "Supports FanFiction.Net, Archive of Our Own, FicWad, "
            "Royal Road, MediaMiner, Literotica, and Wattpad. "
            "Exports to EPUB, HTML, TXT, and character-voiced audiobooks."
        )
        info.SetWebSite("https://github.com/matalvernaz/ficary")
        info.SetCopyright("(c) Matthew Alvernaz")
        wx.adv.AboutBox(info, self)

    def _on_open_manual(self, event):
        """Open the project README (the user-facing manual) in the browser."""
        webbrowser.open("https://github.com/matalvernaz/ficary#readme")


# Whether Ficary starts again once its window has closed: Restart now,
# after the language was changed in Preferences.
_start_again_after_close = False


def main(guard=None):
    """Open the main window and run until it closes. ``guard`` is this copy's hold on its settings folder (:mod:`ficary.single_instance`): while the window is open, starting Ficary again brings it to the front."""
    try:
        app = wx.App()
        frame = MainFrame()
        if guard is not None:
            from . import single_instance
            guard.start_answering(lambda: single_instance.bring_to_front(frame), wx.CallAfter)
        frame.Show()
        app.MainLoop()
    finally:
        # Let go once the window has gone, not when the program ends, which can take a while: starting Ficary from now on opens a new window, the restart after a language change included. A window that failed to open lets go too, or launches would be sent to a window that will never show.
        if guard is not None:
            guard.release()
    if _start_again_after_close:
        from . import self_update
        self_update.restart(self_update.command_that_started_ficary())
