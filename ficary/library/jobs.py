"""The library's long jobs, run for the main window: reading the library folders in, checking the stories for new chapters and downloading them, reorganising the files, and reviewing the files that couldn't be identified.

They belonged to the Library window (Ctrl+L), which went when Matt asked whether Ficary should really open so many windows (2026-11-30): its settings moved to Preferences, its buttons to the Library menu, and its status pane and status bar to the main window's. One job runs at a time, as the window allowed: its buttons were off while one ran, and the menu commands say why they wait instead.

Every line goes to the main window's status pane and every chapter to its status bar. A library update is stopped by Library > Stop Library Update, which leaves other downloads running, or by Stop downloads, which stops everything.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

import wx

from .. import activity
from .. import prefs as _prefs
from .index import LibraryIndex
from .refresh import build_refresh_queue, default_refresh_args
from .reorganizer import apply as apply_moves, plan
from .review import untrackable_for_root
from .scanner import IMPORT_EXISTING_FOLDER, scan
from .template import DEFAULT_MISC_FOLDER, DEFAULT_TEMPLATE

logger = logging.getLogger(__name__)

# What each job is called when another command has to wait for it.
IMPORT = "import"
UPDATE = "update"
REORGANIZE = "reorganize"
_RUNNING_NAMES = {
    IMPORT: "Reading the library folders in",
    UPDATE: "A library update",
    REORGANIZE: "Reorganizing the library",
}

# The status pane's line when Stop Library Update finds nothing to stop.
NO_UPDATE_RUNNING_MESSAGE = "No library update is running."
# Library > Stop Library Update's answers while one runs. The update
# stops between steps, so it runs on for a while after the first press,
# and a second press said no update was running.
UPDATE_STOPPING_MESSAGE = "Stopping the library update after its current step."
UPDATE_ALREADY_STOPPING_MESSAGE = "The library update is already stopping, after its current step."

# What the check of abandoned stories calls itself in its closing line,
# where a library update says "Library update".
ABANDONED_CHECK_LABEL = "Abandoned stories check"

# Said when a library job is asked for while Rescan Library Folders runs.
RESCAN_RUNNING_MESSAGE = (
    "Rescan Library Folders is still running. Try again when it has finished."
)


# ``extra`` for a line the log file is to have and the status pane is
# not: the pane's handler leaves out what is marked as shown already.
_FOR_THE_LOG_FILE = {"ui_already_emitted": True}


def adult_problems_note(problems: int, cannot_check: int, *, log_file: bool, run: str = "update") -> str:
    """The one line the status pane gets in place of the adult stories' problems while Show adult is unticked (Matt, 2026-12-18: "the errors for them shouldn't show either. They should be logged but not shown in the status window"): how many had a problem in this update (``run`` is what to call it: the check of abandoned stories is a "check"), and how many can't be checked at all, with where their lines went. No names, like the story list's own count of the adult stories it hides. ``log_file`` is whether the log file has them; without it there is nowhere they were written."""
    parts = []
    if problems == 1:
        parts.append(f"1 adult story had a problem in this {run}")
    elif problems:
        parts.append(f"{problems} adult stories had problems in this {run}")
    if cannot_check == 1:
        parts.append("1 adult story can't be checked for updates")
    elif cannot_check:
        parts.append(f"{cannot_check} adult stories can't be checked for updates")
    one = problems + cannot_check == 1
    it_is, them = ("It is", "it") if one else ("They are", "them")
    told = f"{' and '.join(parts)}. {it_is} not listed here because Show adult is not ticked"
    if log_file:
        return f"{told}; the log file has {them}."
    return f"{told}. To see {them}, tick Show adult on the Library tab and run the {run} again."


def busy_message(running: str) -> str:
    """Said when a library command is asked for while ``running`` is still going."""
    return f"{_RUNNING_NAMES.get(running, 'Another library job')} is still running. Try again when it has finished."


class LibraryJobs:
    """The library's long jobs for one main window, one at a time.

    ``main`` is the main window: its status pane (``_log_as_is``), its screen-reader announcement (``_announce``), its story list (``_refresh_library_panel``), its question for a library folder when none is set (``_ask_for_library_folder``) and the check for new chapters, whose round in progress each job stops (``_cancel_story_check``)."""

    def __init__(self, main, prefs):
        self._main = main
        self._prefs = prefs
        # Which job is running (IMPORT, UPDATE or REORGANIZE), or None.
        # Every command checks it first, so a second job can't start
        # beside the first: importing while files are being moved would
        # index them half-way.
        self._running: str | None = None
        # The update's Stop. Made fresh for each update, so the worker
        # holds the very one Stop Library Update sets.
        self._update_cancel_event: threading.Event | None = None
        # The closing lines of the update in progress, one per library
        # folder, for the screen reader when it ends.
        self._update_summaries: list[str] = []
        # False once the main window is closing: work still finishing on
        # another thread then touches nothing on the screen.
        self._alive = True

    # ── What is running ─────────────────────────────────────

    @property
    def running(self) -> str | None:
        """The job running (IMPORT, UPDATE or REORGANIZE), or None."""
        return self._running

    @property
    def update_running(self) -> bool:
        return self._running == UPDATE

    @property
    def update_stopping(self) -> bool:
        """An update is running and has been asked to stop."""
        cancel_event = self._update_cancel_event
        return self._running == UPDATE and cancel_event is not None and cancel_event.is_set()

    def shutdown(self) -> None:
        """The main window is closing: stop an update and touch nothing on the screen from now on."""
        self._alive = False
        if self._update_cancel_event is not None:
            self._update_cancel_event.set()

    # ── Where the library is ────────────────────────────────

    def _library_root(self) -> Path | None:
        """The library folder; asked for when none is set. None, after saying why, when there is none to use."""
        raw = (self._prefs.get(_prefs.KEY_LIBRARY_PATH, "") or "").strip()
        if not raw:
            asked = self._main._ask_for_library_folder(
                "Nothing was done: no library folder was chosen."
            )
            if not asked:
                return None
            raw = (self._prefs.get(_prefs.KEY_LIBRARY_PATH, "") or "").strip()
            if not raw:
                return None
        root = Path(raw).expanduser()
        if not root.is_dir():
            wx.MessageBox(
                f"The library folder can't be found:\n\n{root}\n\n"
                "Library > Library Settings says where Ficary looks for it.",
                "Library", wx.OK | wx.ICON_ERROR, self._main,
            )
            return None
        return root

    def _roots(self, root: Path, *, note_missing_adult: bool = False) -> list[Path]:
        """The library folder and the separate adult library folder when one is set and exists, without the same folder twice. ``note_missing_adult`` says so when the adult folder is set but isn't there yet."""
        roots = [root]
        adult_raw = (self._prefs.get(_prefs.KEY_LIBRARY_ADULT_PATH, "") or "").strip()
        if not adult_raw:
            return roots
        adult_root = Path(adult_raw).expanduser()
        try:
            distinct = adult_root.resolve() != root.resolve()
        except OSError:
            distinct = str(adult_root) != str(root)
        if adult_root.is_dir() and distinct:
            roots.append(adult_root)
        elif not adult_root.is_dir() and note_missing_adult:
            self._say(f"(Adult library folder {adult_root} is not a directory yet — skipping.)")
        return roots

    # ── The adult stories, while they are hidden ────────────

    def _adult_is_hidden(self) -> bool:
        """Whether the story list is hiding the adult stories: Show adult is unticked. False for a window with no story list. Safe from any thread (``LibraryPanel.hides_adult``)."""
        story_list = getattr(self._main, "library_panel", None)
        hides_adult = getattr(story_list, "hides_adult", None)
        if not callable(hides_adult):
            return False
        try:
            return bool(hides_adult())
        except Exception:  # noqa: BLE001 - a list that can't say hides nothing
            logger.debug("the story list could not say whether it hides adult stories", exc_info=True)
            return False

    def _is_adult_root(self, root: Path) -> bool:
        """Whether ``root`` is the separate adult library folder of the settings."""
        if self._prefs is None:
            return False
        adult_raw = (self._prefs.get(_prefs.KEY_LIBRARY_ADULT_PATH, "") or "").strip()
        if not adult_raw:
            return False
        try:
            return Path(adult_raw).expanduser().resolve() == Path(root).expanduser().resolve()
        except OSError:
            return False

    def _adult_stories_in(self, root: Path) -> set[str]:
        """The addresses of the stories in ``root`` the library counts as adult, by the story list's own rule (``story_is_adult``): the story's own mark, else the adult folder or an adult site. Empty when the index can't be read: nothing is hidden then."""
        from .template import story_is_adult

        root_is_adult = self._is_adult_root(root)
        try:
            index = LibraryIndex.load()
            return {url for url, entry in index.stories_in(root) if story_is_adult(entry, root_is_adult)}
        except Exception:  # noqa: BLE001 - the update itself says what is wrong with the index
            logger.debug("could not read which stories in %s are adult", root, exc_info=True)
            return set()

    def hidden_adult_stories(self, roots) -> set[str]:
        """The addresses of the adult stories in ``roots`` while the story list hides them, and none while Show adult is ticked: the stories whose problems stay out of the status pane. For the check for new chapters, which asks about every folder's stories in one go. Safe from any thread."""
        if not self._adult_is_hidden():
            return set()
        hidden: set[str] = set()
        for root in roots:
            hidden |= self._adult_stories_in(root)
        return hidden

    def _log_file_takes(self, level: int) -> bool:
        """Whether a line logged at ``level`` is written to the log file, so a line kept out of the status pane is written somewhere: Save log to file is on, and the log level chosen lets it through (Error leaves warnings out)."""
        return bool(getattr(self._main, "_log_to_file_enabled", False)) and logger.isEnabledFor(level)

    def _say_the_update_failed(self, what: str, exc: Exception, *, root: Path | None, hide_adult: bool, run: str = "update") -> None:
        """An update stopped on an error nothing caught. Say so, and put the traceback in the log file: the pane's line was all there was, and it went with the window (Matt's log, 2026-12-18). While the adult stories are hidden and the adult library folder is the one it stopped in, the reason names what is hidden, so it goes to the log file only. Worker thread."""
        logger.error("%s: %s", what, exc, exc_info=exc, extra=_FOR_THE_LOG_FILE)
        if hide_adult and root is not None and self._is_adult_root(root):
            told = f"{what} in the adult library folder. The reason is not shown here because Show adult is not ticked"
            if self._log_file_takes(logging.ERROR):
                self._post_update_line(f"{told}; the log file has it.")
            else:
                self._post_update_line(f"{told}. To see it, tick Show adult on the Library tab and run the {run} again.")
        else:
            self._post_update_line(f"{what}: {exc}")

    # ── Saying things ───────────────────────────────────────

    def _say(self, line: str) -> None:
        """A line in the main window's status pane. Safe from any thread."""
        if not self._alive:
            return
        try:
            self._main._log_as_is(line)
        except RuntimeError:
            pass

    def _reply(self, line: str) -> None:
        """Answer a command that did nothing, with why: in the status pane, and said by the screen reader whatever the setting for finished jobs. Safe from any thread."""
        if not self._alive:
            return
        try:
            self._main._reply(line)
        except RuntimeError:
            pass

    def _post_update_line(self, line: str) -> None:
        """A library update's progress line. Its closing lines are kept for the screen reader, which hears them once the whole update has ended. Safe from any thread."""
        closing_lines = (
            "Library update complete", "Library update cancelled",
            f"{ABANDONED_CHECK_LABEL} complete", f"{ABANDONED_CHECK_LABEL} cancelled",
        )
        if line and line.lstrip().startswith(closing_lines):
            self._update_summaries.append(line.strip())
        self._say(line)

    def _stop_the_check_for_new_chapters(self) -> None:
        """One sweep of the library at a time: the round of the main window's check for new chapters in progress stops, and the next comes once this job has ended (``MainFrame._cancel_story_check``)."""
        stop = getattr(self._main, "_cancel_story_check", None)
        if callable(stop):
            stop(again_when_free=True)

    def _refused_because_busy(self) -> bool:
        """True, having said why, when another library job is running, or the story list's Rescan is: a job beside a rescan would rewrite the index under it, and a reorganize would move files the rescan is reading."""
        if self._running is not None:
            self._reply(busy_message(self._running))
            return True
        story_list = getattr(self._main, "library_panel", None)
        if getattr(story_list, "_rescan_running", False):
            self._reply(RESCAN_RUNNING_MESSAGE)
            return True
        return False

    def _refresh_story_list(self) -> None:
        """Reload the story list after a job changed the index on disk. Without this it kept showing its startup snapshot: blank update dates, missing new stories."""
        refresh = getattr(self._main, "_refresh_library_panel", None)
        if callable(refresh):
            try:
                refresh()
            except Exception:
                logger.debug("story list refresh failed", exc_info=True)

    def _mark_quiet_stories(self, roots: list[Path]) -> None:
        """Put the unfinished stories that have gone quiet for longer than the Library setting on the abandoned list, before an update asks the sites about anything, and say so. Worker thread."""
        from .abandoned import mark_quiet_stories, marked_quiet_line
        from ..library.story_status import abandon_after_days

        days = abandon_after_days(self._prefs)
        if days <= 0:
            return
        try:
            marked = mark_quiet_stories(roots, days)
        except Exception:  # noqa: BLE001 - the update goes on; the next one tries again
            logger.warning("Could not mark the quiet stories abandoned", exc_info=True)
            return
        if marked:
            self._say(marked_quiet_line(marked, days))
            # Their Status lines say Abandoned now.
            wx.CallAfter(self._refresh_story_list)

    def _story_saved(self) -> None:
        """A story the running update rewrote has been saved and indexed: the story list shows its new chapters, words and date now, not once the whole update has ended. An update that ran for 45 minutes left every story it had finished as it was all that time (Matt, 2026-12-04). The list keeps its order until the update ends, so nothing moves under the cursor (``LibraryPanel.refresh_soon``). Main thread."""
        if not self._alive:
            return
        refresh = getattr(self._main, "_refresh_library_panel", None)
        if callable(refresh):
            try:
                refresh(keep_order=True)
            except Exception:
                logger.debug("story list refresh failed", exc_info=True)

    # ── Import Existing Folder ──────────────────────────────

    def import_folder(self) -> bool:
        """Read every story file in the library folders into the index. Returns whether it started."""
        if self._refused_because_busy():
            return False
        root = self._library_root()
        if root is None:
            return False
        roots = self._roots(root, note_missing_adult=True)
        for one_root in roots:
            self._say(f"Scanning {one_root}...")
        self._running = IMPORT
        self._stop_the_check_for_new_chapters()

        def worker():
            results = []
            try:
                for one_root in roots:
                    results.append((one_root, scan(one_root, recursive=True)))
            except Exception as exc:
                wx.CallAfter(self._import_failed, exc)
                return
            wx.CallAfter(self._import_finished, results)

        threading.Thread(target=worker, name="library-import", daemon=True).start()
        return True

    def _report_scan_result(self, result, root: Path | None = None) -> None:
        prefix = f"{root}: " if root is not None else ""
        self._say(
            f"{prefix}Scanned {result.total_files} file(s): "
            f"{result.identified_via_url} tracked by URL, "
            f"{result.ambiguous} indexed-only, "
            f"{result.errors} error(s)."
        )
        if result.error_files:
            for path, message in result.error_files[:5]:
                self._say(f"  error: {path.name}: {message}")
            if len(result.error_files) > 5:
                self._say(f"  ... and {len(result.error_files) - 5} more")

    def _import_finished(self, results) -> None:
        self._running = None
        if not self._alive:
            return
        # Named by folder only when there were two.
        several = len(results) > 1
        for one_root, result in results:
            self._report_scan_result(result, root=one_root if several else None)
        self._refresh_story_list()

    def _import_failed(self, exc: Exception) -> None:
        self._running = None
        self._say(f"Scan failed: {exc}")

    # ── Updates ─────────────────────────────────────────────

    def download_new_chapters(self) -> bool:
        """Download only the stories already known to have new chapters, asking the sites about nothing else (Ctrl+Shift+N). Returns whether it started."""
        return self.check_updates(force=False, refetch_all=False, only_waiting=True)

    def check_updates(self, *, force: bool = False, refetch_all: bool = False, only_waiting: bool = False) -> bool:
        """Start a library update; returns whether it started.

        ``force`` asks about every story, even ones checked recently or marked finished; ``refetch_all`` downloads every chapter again instead of only the new ones (Check for Updates with Options). ``only_waiting`` is Download New Chapters."""
        if self._refused_because_busy():
            return False
        root = self._library_root()
        if root is None:
            return False
        roots = self._roots(root)

        # One sweep of the library at a time: the round of the check for
        # new chapters in progress stops here, and this update finds what
        # it had already found without asking the sites again.
        self._stop_the_check_for_new_chapters()

        # Say exactly what is about to run, so the status pane explains
        # "why is it slow" and "why did it ask again".
        mode_bits: list[str] = []
        if force:
            mode_bits.append("ignoring recent-probe TTL")
        if refetch_all:
            mode_bits.append("re-downloading every chapter")
        scope = f"{len(roots)} library roots" if len(roots) > 1 else str(root)
        if only_waiting:
            self._say(f"Downloading the stories in {scope} already known to have new chapters...")
        elif mode_bits:
            self._say(f"Updating {scope} ({', '.join(mode_bits)})...")
        else:
            self._say(f"Checking {scope} for updates...")
        # Chapters go to the status bar; say where, once.
        tell = getattr(self._main, "_tell_about_status_bar_once", None)
        if callable(tell):
            tell()

        cancel_event = threading.Event()
        self._update_cancel_event = cancel_event
        self._update_summaries = []
        self._running = UPDATE
        # Show adult as the update starts: while it is unticked, the
        # adult stories' problems go to the log file and not the pane.
        hide_adult = self._adult_is_hidden()

        def worker():
            # The folder being updated, for the line if it fails.
            current_root: Path | None = None
            try:
                from .refresh import DEFAULT_GUI_RECHECK_INTERVAL_S
                recheck_interval = 0 if force else DEFAULT_GUI_RECHECK_INTERVAL_S
                # Download New Chapters asks no site about anything, so
                # there is nothing for the sweep to save it.
                if not only_waiting:
                    self._mark_quiet_stories(roots)
                several = len(roots) > 1
                for one_root in roots:
                    if cancel_event.is_set():
                        break
                    current_root = one_root
                    if several:
                        self._post_update_line(f"\n— {one_root} —")
                    self._update_one_root(
                        one_root,
                        force=force,
                        refetch_all=refetch_all,
                        recheck_interval=recheck_interval,
                        cancel_event=cancel_event,
                        only_waiting=only_waiting,
                        hide_adult=hide_adult,
                    )
            except Exception as exc:
                self._say_the_update_failed("Update failed", exc, root=current_root, hide_adult=hide_adult)
            finally:
                wx.CallAfter(self._update_finished, cancel_event)

        threading.Thread(target=worker, name="library-update", daemon=True).start()
        return True

    def check_abandoned(self, within_years: int | None) -> bool:
        """Library > Check Abandoned Stories for Updates: ask the sites about the stories on the abandoned list that last updated within ``within_years`` years (None: all of them), download the new chapters of any that have them, and take those off the list. Runs as a library update, so Stop Library Update stops it. Returns whether it started."""
        from .abandoned import abandoned_to_check

        if self._refused_because_busy():
            return False
        root = self._library_root()
        if root is None:
            return False
        roots = self._roots(root)
        try:
            index = LibraryIndex.load()
            chosen = {one_root: abandoned_to_check(index, one_root, within_years=within_years) for one_root in roots}
        except Exception as exc:  # noqa: BLE001 - said, and nothing started
            self._reply(f"Could not read the library index: {exc}")
            return False
        total = sum(len(urls) for urls in chosen.values())
        stories = "abandoned story" if total == 1 else "abandoned stories"
        if within_years is None:
            which = stories
        else:
            which = f"{stories} that last updated within {within_years} years"
        if total == 0:
            self._reply(f"There are no {which}, so nothing was checked.")
            return False

        self._stop_the_check_for_new_chapters()
        self._say(f"Checking {total} {which} for new chapters...")
        tell = getattr(self._main, "_tell_about_status_bar_once", None)
        if callable(tell):
            tell()

        cancel_event = threading.Event()
        self._update_cancel_event = cancel_event
        self._update_summaries = []
        self._running = UPDATE
        # As for a library update (see ``check_updates``).
        hide_adult = self._adult_is_hidden()

        def worker():
            current_root: Path | None = None
            try:
                several = len(roots) > 1
                for one_root in roots:
                    if cancel_event.is_set():
                        break
                    if not chosen[one_root]:
                        continue
                    current_root = one_root
                    if several:
                        self._post_update_line(f"\n— {one_root} —")
                    self._update_one_root(
                        one_root,
                        force=False,
                        refetch_all=False,
                        recheck_interval=0,
                        cancel_event=cancel_event,
                        abandoned_urls=chosen[one_root],
                        hide_adult=hide_adult,
                    )
            except Exception as exc:
                self._say_the_update_failed(
                    "Check of abandoned stories failed", exc, root=current_root, hide_adult=hide_adult, run="check",
                )
            finally:
                wx.CallAfter(self._update_finished, cancel_event)

        threading.Thread(target=worker, name="library-abandoned-check", daemon=True).start()
        return True

    def cancel_running_update(self) -> bool:
        """Stop the library update in progress (Library > Stop Library Update, and Stop downloads); returns whether one was running, one already stopping included. Other downloads carry on. The caller says what came of it."""
        cancel_event = self._update_cancel_event
        if cancel_event is None or self._running != UPDATE:
            return False
        cancel_event.set()
        return True

    def _update_one_root(self, root, *, force, refetch_all, recheck_interval, cancel_event, only_waiting=False, abandoned_urls=None, hide_adult=False) -> None:
        """Check one library folder for updates and download what has them. Runs on the worker thread, once for the main folder and once for the adult one.

        ``abandoned_urls`` is Check Abandoned Stories for Updates: only those stories on the abandoned list are asked about, and any found with new chapters come off the list once the run ends (``revive_abandoned`` not by hand, so the sweep may mark them again after another long silence).

        ``hide_adult`` is Show adult unticked as the update started: what goes wrong for an adult story is then written to the log file and not to the status pane, which gets one line at the end saying how many there were (``adult_problems_note``). A story checked or updated without trouble is reported as ever."""
        checking_abandoned = abandoned_urls is not None
        # The adult stories of this folder while they are hidden, by
        # address, and the name of each one something was held back for.
        hidden_urls: set[str] = self._adult_stories_in(root) if hide_adult else set()
        held_back: list[str] = []
        # And the address of each one the queue left out for something
        # wrong, whose line went to the log file (``skip_line``).
        skipped_hidden: list[str] = []
        from .. import cli
        from .scanner import record_downloaded_file

        args = default_refresh_args(
            recheck_interval_s=recheck_interval,
            force_recheck=force,
            refetch_all=refetch_all,
            skip_complete=not force,
        )

        def queue_progress(line: str) -> None:
            # A story already known to have new chapters is named when it
            # downloads, so its "[resume]" line here would only say so
            # twice. Download New Chapters says nothing about the other
            # stories either: a "checked 2 days ago" line for each would
            # bury the ones it fetches.
            if only_waiting or "[resume]" in line:
                return
            self._post_update_line(line)

        def skip_line(url: str, line: str) -> None:
            """The queue's line for a story it leaves out because something is wrong: its book is missing or can't be read, or (in the check of abandoned stories, which has no list of them at the end) updates can't check it. An adult story's line goes to the log file while adult stories are hidden."""
            if checking_abandoned:
                # The queue is the whole library's, and the check says
                # why only for the stories it chose.
                if url not in abandoned_urls:
                    return
                say = self._post_update_line
            elif only_waiting:
                # Download New Chapters says nothing about the stories
                # it doesn't fetch (see ``queue_progress``).
                return
            else:
                say = queue_progress
            if url in hidden_urls:
                logger.warning("%s", line.strip(), extra=_FOR_THE_LOG_FILE)
                skipped_hidden.append(url)
            else:
                say(line)

        # Books an update can't check at all, listed at the end, where
        # they can be found: their notes otherwise sit among hundreds of
        # other skip lines, or nowhere for Download New Chapters.
        cannot_check: list[tuple[str, str]] = []
        # Their addresses, in the same order: asked for only while adult
        # stories are hidden, to tell which of them are adult.
        cannot_check_urls: list[str] = []
        # Stories skipped as a matter of course are counted, not listed
        # one line each: about 800 lines in Matt's library, before
        # anything useful (Matt, 2026-11-24: one summary line).
        routine_skips: list[str] = []
        if checking_abandoned:
            # The queue is the whole library's. The check of abandoned
            # stories says nothing about the rest, and says why for each
            # story it chose that can't be asked about (``skip_line``).
            def progress(line: str) -> None:
                pass
        else:
            progress = queue_progress
        # Passed only while something is hidden, so every other call is
        # as it was.
        which_story = {"cannot_check_urls": cannot_check_urls} if hidden_urls and not checking_abandoned else {}
        probe_queue, skipped = build_refresh_queue(
            root,
            # A story whose own status says abandoned (or finished) was
            # put on the list by hand all the same, and the check asks
            # about every story it chose.
            skip_complete=not force and not checking_abandoned,
            recheck_interval_s=recheck_interval,
            skip_abandoned=not checking_abandoned,
            progress=progress,
            cannot_check=None if checking_abandoned else cannot_check,
            routine_skip=routine_skips.append,
            retry_cannot_update=force,
            problem_skip=skip_line,
            **which_story,
        )
        # The stories found with new chapters by the check of abandoned
        # stories, to take off the list at the end, and the ones whose
        # site answered at all.
        found_again: set[str] = set()
        answered: set[str] = set()
        try:
            if checking_abandoned:
                probe_queue = [entry for entry in probe_queue if entry["url"] in abandoned_urls]
                skipped = []
                # A story chosen that isn't in the queue can't be asked
                # about; its line above says why.
                cannot_ask = len(abandoned_urls) - len(probe_queue)
                if cannot_ask:
                    stays = "it stays" if cannot_ask == 1 else "they stay"
                    # Nothing points at a line that was held back.
                    said_above = "" if skipped_hidden else " (said above)"
                    self._post_update_line(
                        f"{len(probe_queue)} to check; {cannot_ask} can't be checked"
                        f"{said_above}, so {stays} abandoned."
                    )
                else:
                    self._post_update_line(f"{len(probe_queue)} to check.")
                if not probe_queue:
                    return
            if only_waiting:
                probe_queue = [
                    entry for entry in probe_queue
                    if isinstance(entry.get("remote"), int) and entry["remote"] > (entry.get("local") or 0)
                ]
                skipped = []
                if not probe_queue:
                    self._post_update_line(
                        f"No stories in {root} are known to have new chapters. "
                        "Check All Stories for Updates (Ctrl+U) asks the sites."
                    )
                    return
            if not probe_queue and not skipped:
                self._post_update_line(f"No indexed stories for {root}. Use {IMPORT_EXISTING_FOLDER} first.")
                return

            # Say up front what the run will do, so someone who checks
            # twice in a row can hear why the second one asks about so
            # little. Stories already known to have new chapters are not
            # asked again (the update runner downloads them straight
            # away), so they are not counted as ones to check.
            if not only_waiting and not checking_abandoned:
                known = sum(1 for entry in probe_queue if "remote" in entry)
                parts = [f"{len(probe_queue) - known} to check"]
                if known:
                    parts.append(f"{known} already known to have new chapters")
                if routine_skips and recheck_interval > 0:
                    hours = recheck_interval / 3600
                    parts.append(
                        f"{len(routine_skips)} skipped as finished, abandoned or checked "
                        f"in the last {hours:g} hours (Force recheck checks all but "
                        "the abandoned ones)"
                    )
                elif routine_skips:
                    # Force recheck: only the abandoned are still skipped.
                    parts.append(f"{len(routine_skips)} skipped as abandoned")
                self._post_update_line("; ".join(parts) + ".")

            # Incremental ``last_probed`` stamping: buffer stamps and flush
            # every N probes plus once at the end, so closing the app
            # mid-probe doesn't lose all progress and force a full re-probe.
            stamp_flush_every = 25
            stamp_lock = threading.Lock()
            pending_stamps: dict[str, int | None] = {}

            def flush_stamps_locked():
                """Caller holds ``stamp_lock``. Reload the on-disk index, stamp pending URLs (with remote chapter counts so a later refresh can resume interrupted downloads), save, clear. Reloading per flush merges into the current disk state rather than overwriting it with a stale copy."""
                if not pending_stamps:
                    return
                try:
                    index = LibraryIndex.load()
                    index.mark_probed(root, dict(pending_stamps))
                except Exception as exc:
                    logger.exception("probe-stamp flush failed (pending=%d)", len(pending_stamps))
                    self._post_update_line(f"Warning: probe-stamp flush failed: {exc}")
                pending_stamps.clear()

            # The runner's own entries: its probe may put the book's
            # chapter count in "local" afresh, from matching the book's
            # chapters with the site's, and new chapters are what it then
            # finds beyond that count.
            queue_entries = {entry["url"]: entry for entry in probe_queue}
            if checking_abandoned:
                # A story an earlier check already found new chapters for
                # is downloaded without asking its site again, so its
                # probe never reports back: it counts as found now.
                for entry in probe_queue:
                    if self._has_new_chapters(entry, entry.get("remote")):
                        found_again.add(entry["url"])
                        answered.add(entry["url"])

            def on_probe_complete(url: str, remote_count: int | None = None) -> None:
                with stamp_lock:
                    pending_stamps[url] = remote_count
                    if checking_abandoned:
                        answered.add(url)
                        if self._has_new_chapters(queue_entries.get(url), remote_count):
                            found_again.add(url)
                        else:
                            # A download that found nothing new after all
                            # reports back with no count, to clear the one
                            # that said there were new chapters (a Royal
                            # Road author took them down, for one): the
                            # story stays on the list.
                            found_again.discard(url)
                    if len(pending_stamps) >= stamp_flush_every:
                        flush_stamps_locked()

            # The books this run rewrote, to refresh in the index at the end.
            updated_files: list[Path] = []

            def on_download_complete(url: str, path: Path) -> None:
                updated_files.append(path)
                # Saved and indexed by now (cli._auto_index_exported).
                wx.CallAfter(self._story_saved)
                # And read into Find in stories' search, so the next search needn't read it.
                read_in = getattr(self._main, "_read_into_find", None)
                if callable(read_in):
                    read_in(path)

            def on_cannot_update(url: str, path: Path, why: str) -> None:
                """Leave the story out of later updates while its book is unchanged: every launch counted it as having new chapters, and every update failed on it again (Matt, 2026-12-04)."""
                with stamp_lock:
                    try:
                        LibraryIndex.load().mark_cannot_update(root, url, why, path)
                    except Exception:  # noqa: BLE001 - it is tried again next time, no worse than before
                        logger.warning("Could not note that %s can't be updated", url, exc_info=True)

            # Passed only while something is hidden, so every other
            # call is as it was.
            hiding = {}
            if hidden_urls:
                hiding = {
                    "hide_problems_of": lambda entry: entry["url"] in hidden_urls,
                    "hidden_problems": held_back,
                }
            cli._run_update_queue(
                probe_queue, args, args.probe_workers,
                skipped_count=len(skipped),
                label=ABANDONED_CHECK_LABEL if checking_abandoned else "Library update",
                progress=self._post_update_line,
                on_probe_complete=on_probe_complete,
                on_download_complete=on_download_complete,
                on_cannot_update=on_cannot_update,
                cancel_event=cancel_event,
                # A line when each story starts and one when it ends; its
                # chapters go to the status bar.
                chapters_in_status_bar=True,
                **hiding,
            )

            with stamp_lock:
                flush_stamps_locked()

            # Each rewritten book was re-indexed as it was saved; this makes
            # sure of it, under this library folder. A rescan of the whole
            # library used to run here instead, which on a big library took
            # minutes after the summary had said the update was complete.
            for path in updated_files:
                record_downloaded_file(path, library_root=root)
        finally:
            if checking_abandoned and probe_queue:
                unanswered = len(probe_queue) - len(answered)
                self._take_off_the_abandoned_list(
                    root, found_again, stopped=cancel_event.is_set(), asked=len(probe_queue), unanswered=unanswered,
                    # Nothing points at a line that was held back.
                    lines_above=not held_back,
                )
            # The adult ones among them, while adult stories are hidden,
            # are counted in the line below and listed in the log file.
            adult_cannot_check = 0
            listed: list[tuple[str, str]] = []
            for position, (name, why_not) in enumerate(cannot_check):
                url = cannot_check_urls[position] if position < len(cannot_check_urls) else None
                if url is not None and url in hidden_urls:
                    adult_cannot_check += 1
                    logger.warning('Can\'t be checked for updates: "%s": %s.', name, why_not, extra=_FOR_THE_LOG_FILE)
                else:
                    listed.append((name, why_not))
            if listed:
                self._post_update_line("Can't be checked for updates:")
                for name, why_not in listed:
                    self._post_update_line(f'  "{name}": {why_not}.')
            problems = len(held_back) + len(skipped_hidden)
            if problems or adult_cannot_check:
                self._post_update_line(adult_problems_note(
                    problems, adult_cannot_check,
                    log_file=self._log_file_takes(logging.WARNING),
                    run="check" if checking_abandoned else "update",
                ))

    @staticmethod
    def _has_new_chapters(entry: dict | None, remote_count) -> bool:
        """Whether a probe's answer means new chapters for the story in the update runner's ``entry``: the runner's own test, against the count its probe left in ``entry["local"]``."""
        if entry is None or not isinstance(remote_count, int):
            return False
        return remote_count > (entry.get("local") or 0)

    def _take_off_the_abandoned_list(self, root: Path, urls: set[str], *, stopped: bool = False, asked: int = 0, unanswered: int = 0, lines_above: bool = True) -> None:
        """The check of abandoned stories found new chapters for ``urls``: take them off the abandoned list, so update checks ask about them again, and say which. Their chapters were downloaded by the run, unless it was stopped first; then they wait for Download New Chapters. Of the ``asked`` stories, ``unanswered`` got no answer from their site (a timeout, a block): they stay on the list, and aren't counted as having nothing new. Worker thread."""
        from .abandoned import revive_abandoned

        # After Stop, the closing line says how many weren't checked.
        if unanswered and not stopped:
            # ``lines_above`` is off when some of those lines were held
            # back (adult stories, while they are hidden): the line at
            # the end says where they went.
            if unanswered == 1:
                why = " (its line above says why)" if lines_above else ""
                self._post_update_line(f"1 couldn't be checked this time{why}, so it stays abandoned.")
            else:
                why = " (their lines above say why)" if lines_above else ""
                self._post_update_line(
                    f"{unanswered} couldn't be checked this time{why}, so they stay abandoned."
                )
        if not urls:
            answered = asked - unanswered
            if stopped or answered <= 0:
                return
            if unanswered and answered == 1:
                self._post_update_line("The 1 that answered had no new chapters, so it stays abandoned.")
            elif unanswered:
                self._post_update_line(f"None of the {answered} that answered had new chapters, so they stay abandoned.")
            elif asked == 1:
                self._post_update_line("It had no new chapters, so it stays abandoned.")
            else:
                self._post_update_line("None of them had new chapters, so they all stay abandoned.")
            return
        try:
            index = LibraryIndex.load()
            titles = {url: str(entry.get("title") or url) for url, entry in index.stories_in(root)}
            report = revive_abandoned(index, urls=sorted(urls), roots=[root], by_hand=False)
            if report.revived:
                index.save()
        except Exception as exc:  # noqa: BLE001 - said; the stories stay on the list
            logger.warning("Could not take the stories with new chapters off the abandoned list", exc_info=True)
            self._post_update_line(f"Could not take the stories with new chapters off the abandoned list: {exc}")
            return
        names = ", ".join(f"“{titles.get(url, url)}”" for url, _relpath in report.revived)
        if len(report.revived) == 1:
            self._post_update_line(f"Back in progress, with new chapters: {names}.")
        else:
            self._post_update_line(f"Back in progress, with new chapters ({len(report.revived)}): {names}.")

    def _update_finished(self, cancel_event: threading.Event) -> None:
        cancelled = cancel_event.is_set()
        if self._update_cancel_event is cancel_event:
            self._update_cancel_event = None
        self._running = None
        summaries, self._update_summaries = self._update_summaries, []
        if summaries:
            # Both libraries' results, when there are two, for the
            # status bar to keep showing once the update is over.
            activity.finished(" ".join(summaries))
        if not self._alive:
            return
        self._refresh_story_list()
        # Not after a stop: whoever stopped it heard it happen.
        if summaries and not cancelled:
            announce = getattr(self._main, "_announce", None)
            if callable(announce):
                announce(" ".join(summaries))

    # ── Review Ambiguous Files ──────────────────────────────

    def review_ambiguous(self) -> None:
        """Show the files the library couldn't identify, to give each its story's address by hand."""
        if self._refused_because_busy():
            return
        root = self._library_root()
        if root is None:
            return
        from .gui import ReviewDialog

        index = LibraryIndex.load()
        untrackable = untrackable_for_root(index, root)
        if not untrackable:
            self._reply(
                "No untrackable files in this library. "
                f"Use {IMPORT_EXISTING_FOLDER} first, or everything is already identified."
            )
            return
        dialog = ReviewDialog(self._main, idx=index, root=root, untrackable=untrackable)
        try:
            dialog.ShowModal()
            promoted = dialog.promoted_count
        finally:
            dialog.Destroy()
        if promoted:
            self._say(f"Review: promoted {promoted} file(s).")
            self._refresh_story_list()

    # ── Reorganize ──────────────────────────────────────────

    def reorganize(self) -> None:
        """Plan moving the library's files to match the path template, show the moves to choose from, and make the chosen ones."""
        if self._refused_because_busy():
            return
        root = self._library_root()
        if root is None:
            return
        from .gui import ReorganizePreviewDialog

        template = self._prefs.get(_prefs.KEY_LIBRARY_PATH_TEMPLATE) or DEFAULT_TEMPLATE
        misc = self._prefs.get(_prefs.KEY_LIBRARY_MISC_FOLDER) or DEFAULT_MISC_FOLDER
        try:
            moves = plan(root, template=template, misc_folder=misc)
        except Exception as exc:
            wx.MessageBox(
                f"Could not plan reorganize:\n\n{exc}",
                "Library", wx.OK | wx.ICON_ERROR, self._main,
            )
            return
        if not moves:
            self._reply("This library is already organized — no moves needed.")
            return
        preview = ReorganizePreviewDialog(self._main, root=root, moves=moves)
        try:
            if preview.ShowModal() == wx.ID_OK:
                self._apply_moves(root, moves, preview.selected_indices())
        finally:
            preview.Destroy()

    def _apply_moves(self, root, moves, selected_indices) -> None:
        self._say(f"Applying {len(selected_indices)} of {len(moves)} move(s)...")
        # A copy of the index first, so a reorganise that went wrong can
        # be undone with --restore-index. Taken before the worker starts,
        # so it is there even if the worker dies before the first move.
        try:
            from .backup import snapshot_before
            from .index import default_index_path
            snapshot = snapshot_before(f"GUI reorganize-apply on {root}", default_index_path())
            if snapshot is not None:
                self._say(f"Pre-apply index backup: {snapshot.name}")
        except Exception as exc:
            # No backup shouldn't stop the moves, but whoever looks later
            # should know there's no copy to go back to.
            self._say(f"Warning: pre-apply backup failed: {exc}")
        self._running = REORGANIZE
        self._stop_the_check_for_new_chapters()

        def worker():
            try:
                result = apply_moves(root, moves, selected_indices=selected_indices)
            except Exception as exc:
                wx.CallAfter(self._apply_failed, exc)
                return
            wx.CallAfter(self._apply_finished, result)

        threading.Thread(target=worker, name="library-reorganize", daemon=True).start()

    def _apply_finished(self, result) -> None:
        self._running = None
        if not self._alive:
            return
        self._say(f"Applied {result.applied}, skipped {result.skipped}, errors {result.errors}.")
        for message in result.messages[:5]:
            self._say(f"  {message}")
        if len(result.messages) > 5:
            self._say(f"  ... and {len(result.messages) - 5} more")
        self._refresh_story_list()

    def _apply_failed(self, exc: Exception) -> None:
        self._running = None
        self._say(f"Reorganize failed: {exc}")
