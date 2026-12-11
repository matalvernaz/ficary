"""Find in stories, on the Library tab (Ctrl+F there): the window that finds words in the text of every story in the library, and the main window's part in it, one search at a time.

Matt approved it on 2026-12-09: "Ctrl+F on the Library tab opens Find in stories ... Results one row per story, most matches first ... Enter opens that story in the reader on its first match, with the search carried over, so F3 goes to the next match in that story." The search runs on a thread of its own (find_job.py). The first one reads every story into the search, which took 11 to 16 minutes for his 838 stories, so the window can be closed while it runs: the search carries on, says how it went when it ends, and what it found is there when the window opens again, for the rest of the run.

The window is modal, as the reader's Find windows are, and its words are English only, like theirs. What a search needs is imported when it is first wanted, not as Ficary opens: the main window makes a FindInStories as it starts.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING, Callable, Optional

import wx

from .. import activity
from ..gui_layout import fit_to_contents

if TYPE_CHECKING:
    from ..text_find import FindOptions, Search
    from .find_job import FoundStory, LibraryFindJob, Outcome, Progress, StoryTextRefresher

logger = logging.getLogger(__name__)

READING_SAID = "Reading your stories into the search. On a big library this takes several minutes the first time. You can close this window; Find carries on."
"""Said, with the window open, once a search starts reading stories from their files."""

SEARCHING_SAID_AFTER_SECONDS = 1.0
"""How long the look at the library's files must have taken for "Searching." to be said as the search starts. A search with nothing much to read says only what it found."""

STOPPING_THE_LAST = "Stopping the last search."
"""Shown, and said, while a new search waits for the one it stopped to let go of the index."""

LOOKING = "Looking for new and changed stories."


def _stories(count: int) -> str:
    return "1 story" if count == 1 else f"{count:,} stories"


def story_row(found: "FoundStory") -> str:
    """A story's row in the results: its title, its author, how many matches it has, and the words for its first match, as the reader's Find All shows a match."""
    matches = found.matches
    by = f", by {matches.author}" if matches.author else ""
    return f"{matches.title}{by}, {matches.count_in_words()}: {matches.first_label}"


class _StoryResults(wx.ListCtrl):
    """The stories found, a row each, each made only when it is shown: a word like "the" is in every story in the library."""

    def __init__(self, parent, label_of: Callable[[int], str]):
        super().__init__(parent, style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.LC_SINGLE_SEL | wx.LC_NO_HEADER)
        self._label_of = label_of
        self.InsertColumn(0, "Results", width=self.FromDIP(640))

    def OnGetItemText(self, item, column):
        return self._label_of(item)


class FindInStoriesDialog(wx.Dialog):
    """Find in stories' window. It shows what FindInStories gives it and passes on what is asked of it: ``on_find(query, options)`` for Find, ``on_stop()`` for Stop, ``on_show_adult(ticked)`` for Show adult stories; ``say(text)`` has the screen reader say something. A story chosen with Open, Enter or a double click closes the window, with its row in ``chosen``."""

    def __init__(
        self,
        parent,
        *,
        query: str,
        history: list[str],
        options: "FindOptions",
        show_adult: bool,
        on_find: Callable[[str, "FindOptions"], None],
        on_stop: Callable[[], None],
        on_show_adult: Callable[[bool], None],
        say: Callable[[str], None],
    ):
        super().__init__(parent, title="Find in Stories", style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.chosen: Optional[int] = None
        self._on_find = on_find
        self._on_stop = on_stop
        self._on_show_adult = on_show_adult
        self._say = say
        self._labels: list[str] = []
        self._cursor_on = 0
        self._then: Optional[Callable[[], None]] = None
        self._fill_timer: Optional[wx.CallLater] = None
        # The results to fill in once the window shows, with the cursor on them, rather than in Find what.
        self._fill_when_shown = False
        root = wx.BoxSizer(wx.VERTICAL)

        # What to find, with the last ten searches of every Find in its list.
        query_row = wx.BoxSizer(wx.HORIZONTAL)
        query_row.Add(wx.StaticText(self, label="Fi&nd what:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.query_box = wx.ComboBox(self, value=query, choices=history, style=wx.CB_DROPDOWN, size=self.FromDIP(wx.Size(320, -1)))
        query_row.Add(self.query_box, 1, wx.EXPAND)
        root.Add(query_row, 0, wx.EXPAND | wx.ALL, 8)

        # How to match: the reader's Find's three options, which every Find shares. Made inside the group's box, so a screen reader names the group as the cursor goes into it.
        options_group = wx.StaticBoxSizer(wx.VERTICAL, self, "Options")
        options_box = options_group.GetStaticBox()
        self.match_case = wx.CheckBox(options_box, label="Match &case")
        self.whole_word = wx.CheckBox(options_box, label="Match &whole word")
        self.regular_expression = wx.CheckBox(options_box, label="Use &regular expressions")
        self.match_case.SetValue(options.match_case)
        self.whole_word.SetValue(options.whole_word)
        self.regular_expression.SetValue(options.regular_expression)
        for check_box in (self.match_case, self.whole_word, self.regular_expression):
            options_group.Add(check_box, 0, wx.ALL, 3)
        root.Add(options_group, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        # The Library tab's Show adult: the same tick.
        self.show_adult = wx.CheckBox(self, label="Show &adult stories")
        self.show_adult.SetValue(show_adult)
        root.Add(self.show_adult, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        # Find is the default, so Enter in the box finds.
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        self.find_button = wx.Button(self, label="&Find")
        self.stop_button = wx.Button(self, label="&Stop")
        self.stop_button.Disable()
        buttons.Add(self.find_button, 0, wx.ALL, 4)
        buttons.Add(self.stop_button, 0, wx.ALL, 4)
        root.Add(buttons, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
        self.find_button.SetDefault()

        # What the search is doing, and how far it has got. The bar says how far itself: a screen reader reports a progress bar as it moves, and only changes of what the search is doing are said.
        self.phase = wx.StaticText(self, label="")
        root.Add(self.phase, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.gauge = wx.Gauge(self, range=1)
        self.gauge.SetName("Progress")
        root.Add(self.gauge, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self.results_label = wx.StaticText(self, label="Resul&ts:")
        root.Add(self.results_label, 0, wx.LEFT | wx.RIGHT, 8)
        self.results = _StoryResults(self, self._label_of)
        self.results.SetName("Results")
        root.Add(self.results, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)
        # What was left out of the search, or of the results.
        self.notes = wx.StaticText(self, label="")
        root.Add(self.notes, 0, wx.EXPAND | wx.ALL, 8)

        bottom = wx.BoxSizer(wx.HORIZONTAL)
        self.open_button = wx.Button(self, label="&Open")
        close_button = wx.Button(self, wx.ID_CANCEL, "Close")
        bottom.Add(self.open_button, 0, wx.ALL, 4)
        bottom.Add(close_button, 0, wx.ALL, 4)
        root.Add(bottom, 0, wx.ALIGN_RIGHT | wx.ALL, 4)

        self.find_button.Bind(wx.EVT_BUTTON, lambda event: self._on_find(self.query_box.GetValue(), self.chosen_options()))
        self.stop_button.Bind(wx.EVT_BUTTON, lambda event: self._on_stop())
        self.show_adult.Bind(wx.EVT_CHECKBOX, lambda event: self._on_show_adult(self.show_adult.GetValue()))
        self.open_button.Bind(wx.EVT_BUTTON, lambda event: self._open())
        self.results.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda event: self._open())
        self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)
        self.Bind(wx.EVT_INIT_DIALOG, self._on_init_dialog)
        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)
        self.SetSizer(root)
        fit_to_contents(self, (680, 560))
        self.CentreOnParent()
        self.query_box.SetFocus()
        self.query_box.SelectAll()

    # ── what FindInStories shows ──────────────────────────────────

    def chosen_options(self) -> "FindOptions":
        """The options as they are in the window now."""
        from ..text_find import FindOptions

        return FindOptions(
            match_case=self.match_case.GetValue(),
            whole_word=self.whole_word.GetValue(),
            regular_expression=self.regular_expression.GetValue(),
        )

    def set_history(self, history: list[str], query: str) -> None:
        """Have Find what's list be ``history``, with ``query`` in the box."""
        if list(self.query_box.GetStrings()) == list(history):
            return
        self.query_box.Set(history)
        self.query_box.SetValue(query)

    def set_running(self, running: bool) -> None:
        """Whether a search is running, which Stop stops."""
        if not running and wx.Window.FindFocus() is self.stop_button:
            # Stop is about to be greyed out, and the cursor can't stay on it.
            self.back_to_query()
        self.stop_button.Enable(running)

    def show_phase(self, text: str) -> None:
        self.phase.SetLabelText(text)
        self.phase.Wrap(self.FromDIP(640))
        self.Layout()

    def show_notes(self, text: str) -> None:
        self.notes.SetLabelText(text)
        self.notes.Wrap(self.FromDIP(640))
        self.Layout()

    def show_progress(self, done: int, total: int) -> None:
        total = max(1, total)
        self.gauge.SetRange(total)
        self.gauge.SetValue(max(0, min(done, total)))

    def show_rows(self, labels: list[str], *, cursor_on: int, take_cursor: bool, then: Optional[Callable[[], None]] = None) -> None:
        """List ``labels``, with the row ``cursor_on`` chosen. With ``take_cursor``, the cursor goes to the list, which is filled FILL_DELAY_MS later, as the reader's Find All is, and ``then`` is called once it is. Without, the list is filled at once and the cursor stays where it is."""
        self._stop_filling()
        self._labels = list(labels)
        self._cursor_on = max(0, min(cursor_on, len(self._labels) - 1))
        self.results_label.SetLabel(f"Resul&ts: {_stories(len(self._labels))}")
        if not take_cursor:
            self.results.SetItemCount(len(self._labels))
            self._choose_row()
            self.results.Refresh()
            return
        self.results.SetItemCount(0)
        self._then = then
        if not self.IsShown():
            self._fill_when_shown = True
            return
        self.results.SetFocus()
        self._start_filling()

    def clear_rows(self) -> None:
        self._stop_filling()
        self._fill_when_shown = False
        self._labels = []
        self.results.SetItemCount(0)
        self.results.Refresh()
        self.results_label.SetLabel("Resul&ts:")

    def current_row(self) -> int:
        """The row chosen in the results, or -1."""
        return self.results.GetFirstSelected()

    def filled(self) -> bool:
        """Whether the results list has every row it is to have: the tests wait for it."""
        return self._fill_timer is None and not self._fill_when_shown and self.results.GetItemCount() == len(self._labels)

    def back_to_query(self) -> None:
        """The cursor in Find what, with what is typed there selected, so typing replaces it."""
        self._fill_when_shown = False
        self.query_box.SetFocus()
        self.query_box.SelectAll()

    # ── inside ────────────────────────────────────────────────────

    def _label_of(self, row: int) -> str:
        if 0 <= row < len(self._labels):
            return self._labels[row]
        return ""

    def _on_init_dialog(self, event) -> None:
        event.Skip()
        if self._fill_when_shown:
            self._fill_when_shown = False
            self.results.SetFocus()
            self._start_filling()

    def _start_filling(self) -> None:
        # NVDA can read out every row of a list filled while it is still announcing the list (Paperback found this), so the list gets the cursor empty and is filled a moment later.
        from ..reader.find_dialog import FILL_DELAY_MS

        self._fill_timer = wx.CallLater(FILL_DELAY_MS, self._fill)

    def _stop_filling(self) -> None:
        if self._fill_timer is not None:
            self._fill_timer.Stop()
            self._fill_timer = None

    def _fill(self) -> None:
        if not self:
            return
        self._fill_timer = None
        self.results.SetItemCount(len(self._labels))
        self._choose_row()
        self.results.SetFocus()
        then, self._then = self._then, None
        if then is not None:
            then()

    def _choose_row(self) -> None:
        if not self._labels:
            return
        self.results.Select(self._cursor_on)
        self.results.Focus(self._cursor_on)
        self.results.EnsureVisible(self._cursor_on)

    def _on_char_hook(self, event) -> None:
        # Enter on a story in the results opens it, with Shift, Ctrl or Alt held too. Taken here, before the window hands Enter to its default button, Find, which would search again.
        if event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and wx.Window.FindFocus() is self.results:
            self._open()
            return
        event.Skip()

    def _open(self) -> None:
        if self.chosen is not None:
            return
        if not self._labels:
            self._say("There are no results to open.")
            return
        row = self.results.GetFirstSelected()
        if row < 0 or row >= len(self._labels):
            # Not filled in yet.
            return
        self.chosen = row
        self.EndModal(wx.ID_OK)

    def _on_destroy(self, event) -> None:
        if event.GetEventObject() is self:
            self._stop_filling()
        event.Skip()


class FindInStories:
    """The main window's Find in stories: one search at a time, the window, what the last search found (kept for the rest of the run), and the reading of stories just saved in the library into the search (``read_in``).

    ``main`` is the main window: its settings (``prefs``), its story list (``library_panel``), its status pane and screen-reader announcements (``_log_as_is``, ``_reply``, ``_announce``, ``_announce_now``) and the Reader tab (``_open_story_at_first_match``). ``db_path`` and ``workers`` are for the tests."""

    def __init__(self, main, *, db_path=None, workers: Optional[int] = None):
        self._main = main
        self._db_path = db_path
        self._workers = workers
        self.closing = threading.Event()
        """Set once Ficary is closing for good (``shut_down``): nothing more is searched or read in, and nothing more comes to the window."""
        self.job: Optional["LibraryFindJob"] = None
        """The search running, if one is."""
        self.progress: Optional["Progress"] = None
        """How far it has got."""
        self.outcome: Optional["Outcome"] = None
        """How the last search ended, kept for the window, until the next search starts."""
        self.last_opened: Optional[tuple[str, str]] = None
        """The story last opened from the results, as (library, address): the cursor goes back to it."""
        self.dialog: Optional[FindInStoriesDialog] = None
        self._shown: list["FoundStory"] = []
        self._waiting_for_the_last = False
        self._reading_said = False
        self._looking_since: Optional[float] = None
        self._old_index_note_said = False
        self._refresher: Optional["StoryTextRefresher"] = None
        self._refresher_lock = threading.Lock()

    # ── from the main window ──────────────────────────────────────

    def open(self) -> None:
        """Show the window, with the search running or what the last one found, until it is closed or a story is chosen; then open that story at its first match."""
        from ..find_settings import load_find_history, load_find_settings

        main = self._main
        history = load_find_history(main.prefs)
        search = self.job.search if self.job is not None else (self.outcome.search if self.outcome is not None else None)
        if search is not None:
            query, options = search.query, search.options
        else:
            # As the reader's Find starts: with F3's search, else the last searched for.
            current = getattr(main, "current_search", None)
            query = current.query if current is not None else (history[0] if history else "")
            options = load_find_settings(main.prefs).options
        dialog = FindInStoriesDialog(
            main, query=query, history=history, options=options,
            show_adult=main.library_panel.shows_adult(),
            on_find=self._find, on_stop=self.stop, on_show_adult=self._show_adult_changed, say=self._say,
        )
        self.dialog = dialog
        chosen = None
        try:
            self._show_where_it_is(dialog)
            dialog.ShowModal()
            if dialog.chosen is not None and 0 <= dialog.chosen < len(self._shown):
                chosen = self._shown[dialog.chosen]
            # Kept whether a search was made or not, as the reader's Find keeps them on Cancel.
            self._keep_options(dialog.chosen_options())
        finally:
            self.dialog = None
            dialog.Destroy()
        if chosen is not None and self.outcome is not None:
            self.last_opened = (chosen.matches.root, chosen.matches.url)
            main._open_story_at_first_match(chosen.matches, self.outcome.search)

    def stop(self) -> None:
        """Stop the search running. It keeps every story read into the search so far."""
        job = self.job
        if job is None:
            return
        job.stop()
        if self.dialog is not None:
            self.dialog.show_phase("Stopping.")

    def read_in(self, path) -> None:
        """Read the story just saved at ``path`` into the search, on a thread of its own, if there is a search yet (StoryTextRefresher). Safe from any thread."""
        if self.closing.is_set():
            return
        with self._refresher_lock:
            if self._refresher is None:
                from .find_job import StoryTextRefresher

                self._refresher = StoryTextRefresher(closing=self.closing.is_set, db_path=self._db_path)
            refresher = self._refresher
        refresher.add(path)

    def shut_down(self) -> None:
        """Ficary is closing for good: stop the search, keeping what it has read, and drop the stories waiting to be read in; the next search reads them. Nothing from either comes to the window from now on."""
        self.closing.set()
        job = self.job
        if job is not None:
            job.stop()
        with self._refresher_lock:
            refresher = self._refresher
        if refresher is not None:
            refresher.drop_all()

    # ── the window's buttons ──────────────────────────────────────

    def _find(self, query: str, options: "FindOptions") -> None:
        from ..find_settings import remember_search
        from ..text_find import FindError, Matcher, Search, is_empty_query

        if is_empty_query(query):
            self._refuse("Type what to find first.")
            return
        try:
            # What is wrong with a search is said before anything is kept or started, as the reader's Find says it.
            Matcher(query, options)
        except FindError as error:
            self._refuse(str(error))
            return
        if self._main.library_panel.story_count() == 0:
            self._refuse("There are no stories in your library to search.")
            return
        self._keep_options(options)
        history = remember_search(self._main.prefs, query)
        if self.dialog is not None:
            self.dialog.set_history(history, query)
        self._start(Search(query, options))

    def _refuse(self, why: str) -> None:
        self._main._reply(why)
        dialog = self.dialog
        if dialog is not None:
            dialog.show_phase(why)
            dialog.back_to_query()

    def _show_adult_changed(self, ticked: bool) -> None:
        """Show adult stories ticked or unticked in the window: the Library tab's tick too, and the results again, without searching again."""
        from .find_job import FOUND

        self._main.library_panel.set_show_adult(ticked)
        dialog = self.dialog
        outcome = self.outcome
        if dialog is None or outcome is None or outcome.kind != FOUND:
            return
        row = dialog.current_row()
        keep = self._key_of(self._shown[row]) if 0 <= row < len(self._shown) else None
        shown, hidden = self._split_by_adult(outcome)
        self._shown = shown
        words = self._outcome_words(outcome, len(shown), len(hidden))
        notes = self._notes(outcome, shown=len(shown), hidden=len(hidden))
        dialog.show_phase(words)
        dialog.show_notes(" ".join(notes))
        if shown:
            dialog.show_rows([story_row(story) for story in shown], cursor_on=self._row_of(keep), take_cursor=False)
        else:
            dialog.clear_rows()
        self._say(" ".join([words, *notes]))

    # ── a search ──────────────────────────────────────────────────

    def _start(self, search: "Search") -> None:
        from .find_job import LibraryFindJob

        last = self.job
        if last is not None:
            last.stop()
        # Its outcome, when it comes, is no longer wanted: only the job running's is (by its number).
        self._waiting_for_the_last = last is not None and last.is_running()
        self.outcome = None
        self.progress = None
        self.last_opened = None
        self._shown = []
        self._reading_said = False
        self._looking_since = None
        job = LibraryFindJob(
            search,
            adult_root=self._main.library_panel.adult_root(),
            on_progress=lambda progress: self._hop(self._progress_arrived, progress),
            on_done=lambda outcome: self._hop(self._outcome_arrived, outcome),
            closing=self.closing.is_set,
            db_path=self._db_path,
            workers=self._workers,
        )
        self.job = job
        dialog = self.dialog
        if dialog is not None:
            dialog.clear_rows()
            dialog.show_notes("")
            dialog.show_progress(0, 1)
            dialog.set_running(True)
            if self._waiting_for_the_last:
                dialog.show_phase(STOPPING_THE_LAST)
                self._say(STOPPING_THE_LAST)
            else:
                dialog.show_phase(LOOKING)
        job.start()

    def _hop(self, handle: Callable, value) -> None:
        """Hand ``value`` to ``handle`` on the main thread, unless Ficary has begun closing, or the main window has gone, by the time it gets there. Called on the job's thread."""

        def on_main_thread() -> None:
            if self.closing.is_set() or not self._main:
                return
            handle(value)

        try:
            wx.CallAfter(on_main_thread)
        except Exception:  # noqa: BLE001 - wx has gone, so Ficary has closed
            logger.debug("Find in stories had nowhere to send %r", value, exc_info=True)

    def _progress_arrived(self, progress: "Progress") -> None:
        from .find_job import READING, SEARCHING

        job = self.job
        if job is None or progress.job != job.number:
            return
        last = self.progress
        self.progress = progress
        self._waiting_for_the_last = False
        if progress.phase == READING and self._looking_since is None:
            self._looking_since = time.monotonic()
        dialog = self.dialog
        if dialog is None:
            return
        dialog.show_progress(progress.done, progress.total)
        dialog.show_phase(self._phase_words(progress))
        if progress.phase == READING and progress.read and not self._reading_said:
            self._reading_said = True
            self._say(READING_SAID)
        elif progress.phase == SEARCHING and (last is None or last.phase != SEARCHING):
            looking_since = self._looking_since
            if looking_since is not None and time.monotonic() - looking_since > SEARCHING_SAID_AFTER_SECONDS:
                self._say("Searching.")

    def _outcome_arrived(self, outcome: "Outcome") -> None:
        job = self.job
        if job is None or outcome.job != job.number:
            return
        self.job = None
        self.progress = None
        self._waiting_for_the_last = False
        self.outcome = outcome
        main = self._main
        if outcome.old_index_note and not self._old_index_note_said:
            self._old_index_note_said = True
            main._log_as_is(outcome.old_index_note)
        report = outcome.report
        if report is not None and report.unreadable_now:
            # Where each is in its library, which says which story it is.
            main._log_as_is("These stories weren't searched, as Find in stories couldn't read them:")
            for place, why in report.unreadable_now:
                main._log_as_is(f"  {place}: {why}")
        dialog = self.dialog
        if dialog is not None:
            self._show_outcome(dialog, speak=True)
            return
        line = self._outcome_line(outcome)
        if line:
            main._log_as_is(line)
            main._announce(line)
            activity.finished(line)

    # ── what the window shows ─────────────────────────────────────

    def _show_where_it_is(self, dialog: FindInStoriesDialog) -> None:
        """The window as it opens: the search running, or what the last one found, with the cursor on the story last opened from it."""
        if self.job is not None:
            dialog.set_running(True)
            if self.progress is not None:
                dialog.show_progress(self.progress.done, self.progress.total)
                dialog.show_phase(self._phase_words(self.progress))
            else:
                dialog.show_phase(STOPPING_THE_LAST if self._waiting_for_the_last else LOOKING)
            return
        if self.outcome is not None:
            self._show_outcome(dialog, speak=False)

    def _show_outcome(self, dialog: FindInStoriesDialog, *, speak: bool) -> None:
        from .find_job import FOUND

        outcome = self.outcome
        dialog.set_running(False)
        if outcome.kind == FOUND:
            # Done: the bar full, whatever the search last reported (one with nothing to match reports nothing).
            dialog.show_progress(1, 1)
        shown, hidden = self._split_by_adult(outcome) if outcome.kind == FOUND else ([], [])
        self._shown = shown
        words = self._outcome_words(outcome, len(shown), len(hidden))
        notes = self._notes(outcome, shown=len(shown), hidden=len(hidden)) if outcome.kind == FOUND else []
        dialog.show_phase(words)
        dialog.show_notes(" ".join(notes))
        said = " ".join([words, *notes])
        if shown:
            # Said once the cursor is on the first story (or the one last opened): moving the cursor cuts off what the screen reader is saying.
            dialog.show_rows(
                [story_row(story) for story in shown],
                cursor_on=self._row_of(self.last_opened), take_cursor=True,
                then=(lambda: self._say(said)) if speak else None,
            )
            return
        dialog.clear_rows()
        dialog.back_to_query()
        if speak:
            self._say(said)

    def _split_by_adult(self, outcome: "Outcome") -> tuple[list["FoundStory"], list["FoundStory"]]:
        """The stories found, as (to list, adult and hidden): adult ones are listed only while Show adult is ticked. A story counts as adult when the library index the search read says so, or the story list does now: each can be out of date (Mark Adult since the search, another copy of Ficary marking one since the list was read), and a story wrongly hidden is the better mistake."""
        panel = self._main.library_panel
        show_adult = panel.shows_adult()
        shown: list = []
        hidden: list = []
        for story in outcome.stories:
            adult = story.adult or bool(panel.lists_as_adult(story.matches.root, story.matches.url))
            if adult and not show_adult:
                hidden.append(story)
            else:
                shown.append(story)
        return shown, hidden

    @staticmethod
    def _key_of(story: "FoundStory") -> tuple[str, str]:
        return (story.matches.root, story.matches.url)

    def _row_of(self, key: Optional[tuple[str, str]]) -> int:
        if key is not None:
            for row, story in enumerate(self._shown):
                if self._key_of(story) == key:
                    return row
        return 0

    @staticmethod
    def _phase_words(progress: "Progress") -> str:
        from .find_job import READING

        if progress.phase == READING:
            if progress.read:
                return f"Reading your stories into the search: {progress.done:,} of {progress.total:,}."
            if progress.total:
                return f"Looking for new and changed stories: {progress.done:,} of {progress.total:,}."
            return LOOKING
        if progress.total:
            return f"Searching: {progress.done:,} of {progress.total:,} stories."
        return "Searching."

    @staticmethod
    def _outcome_words(outcome: "Outcome", shown: int, hidden: int) -> str:
        from .find_job import FAILED, FOUND

        if outcome.kind == FOUND:
            if shown:
                return f"Found in {_stories(shown)}."
            if hidden:
                return "Found only in adult stories."
            return "Not found."
        if outcome.kind == FAILED:
            return outcome.why
        return "Stopped."

    @staticmethod
    def _notes(outcome: "Outcome", *, shown: int, hidden: int) -> list[str]:
        """What was left out of the search, or of the results."""
        notes = []
        report = outcome.report
        if report is not None and report.missing_libraries:
            missing = report.missing_libraries
            if len(missing) == 1:
                notes.append(f"The library in {missing[0]} wasn't searched: its folder isn't there.")
            else:
                notes.append(f"{len(missing)} libraries weren't searched, as their folders aren't there: {', '.join(missing)}.")
        if report is not None and report.unreadable:
            if report.unreadable == 1:
                notes.append("1 story couldn't be read, so it wasn't searched.")
            else:
                notes.append(f"{report.unreadable:,} stories couldn't be read, so they weren't searched.")
        if hidden:
            also = " also" if shown else ""
            if hidden == 1:
                notes.append(f"1 adult story{also} matches. Tick Show adult stories to list it.")
            else:
                notes.append(f"{hidden:,} adult stories{also} match. Tick Show adult stories to list them.")
        return notes

    def _outcome_line(self, outcome: "Outcome") -> str:
        """How a search ended with the window closed, for the status pane and the screen reader."""
        from .find_job import FAILED, FOUND, query_as_said

        if outcome.kind == FAILED:
            why = outcome.why
            return why if why.startswith("Find in stories") else f"Find in stories: {why}"
        if outcome.kind != FOUND:
            return ""
        query = query_as_said(outcome.search.query)
        shown, hidden = self._split_by_adult(outcome)
        if shown:
            them = "it" if len(shown) == 1 else "them"
            have = "has" if len(shown) == 1 else "have"
            line = f'Find in stories: {_stories(len(shown))} {have} "{query}". Ctrl+F on the Library tab lists {them}.'
        elif hidden:
            line = f'Find in stories: "{query}" is only in adult stories.'
        else:
            line = f'Find in stories: no story has "{query}".'
        notes = self._notes(outcome, shown=len(shown), hidden=len(hidden))
        return " ".join([line, *notes])

    def _keep_options(self, options: "FindOptions") -> None:
        """Keep the window's options as every Find's, with Direction and Wrap around as the reader's Find last had them."""
        from ..find_settings import FindSettings, load_find_settings, save_find_settings

        saved = load_find_settings(self._main.prefs)
        save_find_settings(self._main.prefs, FindSettings(options=options, up=saved.up, wrap=saved.wrap))

    def _say(self, text: str) -> None:
        self._main._announce_now(text)
