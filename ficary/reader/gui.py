"""The in-app reader: the main window's Reader tab, there while a story is open (Phase 1: screen-reader-native).

A story opens in a read-only, fully accessible text control so the user's own
NVDA / VoiceOver / Orca reads it (say-all) — the mode the AudioGames thread
most asked for. Chapter navigation, reading-position restore, bookmarks, and
low-vision themes are all keyboard-first. The app-voice transport (live TTS)
is added in Phase 2; this panel already emits the reader-open/close lifecycle
so the audio layer can hook in without touching this file.

It was a window of its own until Matt asked about it (2026-12-05): "It doesn't have a menu bar, and somehow acts like part of the program and a different one at the same time." It had a place of its own in Alt+Tab, a menu bar of one menu, and keys that meant something else in the main window, yet it closed with the main window. It is a tab of the main window now, and its commands are on the main window's Reader menu (ficary/gui.py, STORY_COMMANDS), which calls the methods under "commands" below.

The story is one continuous text, the way Paperback shows a book, so a
screen reader's say-all reads from one chapter straight into the next
(Matt, 2026-12-04). The chapter list, Jump to, bookmarks and the [ and ]
keys move the caret within it. ``document.py`` says which chapters are
loaded, where each starts, and why a long story is loaded a stretch at a
time.
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from typing import NamedTuple

import wx
from ..gui_layout import fit_to_contents

from ..audio.engine import describe_unavailable, get_engine
from ..audio.events import Event, ReaderEvent
from ..find_settings import FindSettings, load_find_history, load_find_settings, remember_search, save_find_settings
from ..soundscape import library as _sc_library
from ..soundscape.session import SoundscapeSession
from ..text_find import FindError, Matcher, Search, SearchTooLong, TimeBudget, check_search_length, is_empty_query
from ..prefs import (
    KEY_READER_AUTOADVANCE,
    KEY_READER_FONT_PT,
    KEY_READER_LANGUAGE,
    KEY_READER_THEME,
    KEY_READER_TTS_MODE,
    KEY_READER_VOICE,
    KEY_SPEECH_RATE,
    KEY_TTS_PROVIDERS,
)
from . import theme as _theme
from .document import (
    CHAPTER_SEPARATOR,
    LoadedChapters,
    index_for_units,
    make_block,
    measure_for_platform,
    plan_more_after,
    plan_window,
)
from .find import AllFound, Found, Place, find_all_in_story, find_in_story, paragraph_to_say, row_label
from .find_dialog import FindAllDialog, FindDialog
from .live_tts import LiveTTSController
from .sleep_timer import MAX_MINUTES, MIN_MINUTES, SleepTimer
from .state import ReaderStateDB
from .source import StorySource

logger = logging.getLogger(__name__)

_EXCERPT_RADIUS = 40  # chars either side of the caret saved with a bookmark
_POSITION_SAVE_INTERVAL_S = 5  # debounce for reading-position autosave
# How often the reader looks at where the caret (or the app voice) has got
# to: to add the next chapters before a say-all reaches the end of what is
# loaded, to keep the chapter list on the chapter being read, and to save
# the place. A screen reader's say-all moves the caret without a key press
# the reader could see, so a timer is the only way to follow it.
_FOLLOW_INTERVAL_MS = 400
_END_OF_CHAPTER = 2 ** 62  # an offset past any chapter's end: the end, once clamped
_SEARCHING_NOTICE_SECONDS = 0.5  # a Find still going after this long says "Searching"
_LONGEST_SELECTION_TO_FIND = 100  # characters: a longer selection isn't taken as something to find


def _put_on_clipboard(text: str) -> bool:
    """Put ``text`` on the clipboard, for good: wx takes what it put there back off when the program closes, unless it was flushed. False when the clipboard wouldn't take it."""
    if not wx.TheClipboard.Open():
        return False
    try:
        if not wx.TheClipboard.SetData(wx.TextDataObject(text)):
            return False
        # Best effort: on Linux it only stays if a clipboard manager runs.
        wx.TheClipboard.Flush()
    finally:
        wx.TheClipboard.Close()
    return True


class _Selection(NamedTuple):
    """What is selected in the story's text: where it starts and ends in the text box, and the same two as places in the story, which is where Find starts from. With nothing selected, the caret twice."""

    start: int
    end: int
    first: Place
    last: Place


class ReaderPanel(wx.Panel):
    """Reads one :class:`StorySource`, as the main window's Reader tab: ``parent`` is the main window's tabs and ``main_frame`` the main window, which answers for the reader in its status pane and shows the chapter being read on its status bar. One story at a time: the main window closes this one (``close``) before it opens another."""

    def __init__(self, parent, main_frame, prefs, source: StorySource):
        super().__init__(parent)
        self._main = main_frame
        self.prefs = prefs
        self.source = source
        self._alive = True
        # The chapters in the text box, and where each one starts there.
        self.loaded = LoadedChapters(measure_for_platform(wx.Platform))
        # Each chapter's length in the text box, once known: how the
        # reader decides how many chapters to load without loading them
        # twice.
        self._lengths: dict[int, int] = {}
        # Chapters that could not be read, shown as a line saying so. A
        # place in one is not saved over the place that was stored.
        self._unreadable: set[int] = set()
        # The chapter the reading position is in, and the chapter the
        # chapter list and Jump to were last set to (each is left alone
        # while it has the keyboard, so it doesn't move under the user).
        self._current_chapter = 1
        self._list_shows = 0
        self._jump_shows = 0
        self._buttons_show = None
        self._last_saved = None
        # Where the caret was the last time nothing was selected, as a
        # chapter and an offset: the reading place while something is.
        self._unselected_place = None
        # While the Find windows are open, what was selected when they opened (a _Selection), when something was, until the reader moves the caret itself (_put_caret): on Linux the Find dialog's box takes the selection from the story's text, and the dialog's searches start from it, and the reading place is kept from it (see find).
        self._selection_before_find = None
        self._paused = False
        self._engine = get_engine()
        self._live = None
        self._resolving_voice = False
        self._last_voice = ""
        # Every playback request carries this token. Stop, a chapter
        # change, a mode switch and close all bump it, so a voice
        # lookup that was still on the network when the user cancelled
        # can't come back and start speaking.
        self._playback_gen = 0
        # Where the app voice is: the chapter it is reading, as a block
        # (its text as the voice was given it), and a character index into
        # that text. Kept in step with the spoken chunk.
        self._listen_block = None
        self._listen_offset = 0
        # The stretch the app voice is highlighting, in text-box positions:
        # put back to the plain style, and only that, when it moves on.
        self._highlighted = None
        self._last_pos_save = 0.0
        self._soundscape_session = None
        self._sleep_timer = SleepTimer(on_expire=lambda: wx.CallAfter(self._on_sleep_expire))

        # The chapter being read, as "Part 3 (3 of 40)". The main window's status bar shows it while this tab does, so NVDA+End answers "where am I" without moving, as the reader window's own status bar did.
        self.status_line = ""
        self._closed = False
        # Whether READER_OPENED has gone out, so that a story failing to open sends no READER_CLOSED.
        self._said_opened = False

        # Opened last, just before the steps that can fail and let go of it.
        self._state = ReaderStateDB()
        try:
            self._build_ui()
            self.Bind(wx.EVT_SIZE, self._on_size)

            self._populate_chapter_list()
            self._restore_position()
            self._soundscape_session = self._make_soundscape_session()
            self._engine.emit(Event(ReaderEvent.READER_OPENED, story_key=self.source.story_key))
            self._said_opened = True
            # Not owned by the window: a timer sends its ticks to its owner
            # whether or not that still exists, and a window can be destroyed
            # without being closed (the tests do it). This one stops itself
            # once the window has gone.
            self._follow_timer = wx.Timer()
            self._follow_timer.Bind(wx.EVT_TIMER, self._on_follow_timer)
            self._follow_timer.Start(_FOLLOW_INTERVAL_MS)
        except BaseException:
            # A story that fails partway to open lets go of what it has taken before the main window says why. Nothing is saved: the story never got as far as showing its place, so the place stored is left as it was.
            self._closed = True
            self._stop_follow_timer()
            self._stop_playing()
            self._let_go_of_the_state()
            raise

    # ── UI construction ───────────────────────────────────────────
    def _build_ui(self) -> None:
        # The Alt letters keep off the menu bar's (F E S L R W V H): on a tab of the main window a button's letter beats the menu bar's (ficary/alt_letters.py). And off the T of "S&tatus:", the status pane's label below every tab, though on Windows Alt+T reaches the status pane only from the tab strip: from inside the Library or Reader tab it does nothing (tests/test_reader_keys_on_windows.py, 2026-12-05).
        root = wx.BoxSizer(wx.HORIZONTAL)

        left = wx.BoxSizer(wx.VERTICAL)
        left.Add(wx.StaticText(self, label="&Chapters"), 0, wx.ALL, 4)
        self.chapter_list = wx.ListCtrl(
            self, style=wx.LC_REPORT | wx.LC_SINGLE_SEL, size=self.FromDIP(wx.Size(240, -1)))
        self.chapter_list.InsertColumn(0, "Chapter", width=230)
        self.chapter_list.SetName("Chapters")
        # ACTIVATED (Enter/double-click) only. Binding SELECTED as well made
        # every arrow keypress load a chapter and yank focus to the text
        # control (the list was unbrowsable by keyboard), and the reader's
        # own programmatic Select() (``_follow`` makes one whenever the
        # reading position changes chapter) re-entered the handler with
        # caret=0, clobbering every restored reading position.
        self.chapter_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self._on_chapter_selected)
        left.Add(self.chapter_list, 1, wx.EXPAND | wx.ALL, 4)

        right = wx.BoxSizer(wx.VERTICAL)
        # Y: T is the Status label's.
        right.Add(wx.StaticText(self, label="Stor&y text"), 0, wx.ALL, 4)
        self.text = wx.TextCtrl(
            self, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2)
        # It holds the whole story now, not one chapter.
        self.text.SetName("Story text")
        self.text.Bind(wx.EVT_CHAR, self._on_text_char)
        self.text.Bind(wx.EVT_KEY_DOWN, self._on_text_key_down)
        # Ctrl+C and Ctrl+Insert, and Copy on the box's own menu.
        self.text.Bind(wx.EVT_TEXT_COPY, self._on_copy)
        # Loading the chapters before the caret moves every position in
        # the box, which would throw a say-all back to the top, so it waits
        # for a key press or a click: either one has already stopped one.
        self.text.Bind(wx.EVT_KEY_UP, self._after_a_move_by_hand)
        self.text.Bind(wx.EVT_LEFT_UP, self._after_a_move_by_hand)
        right.Add(self.text, 1, wx.EXPAND | wx.ALL, 4)

        nav = wx.BoxSizer(wx.HORIZONTAL)
        # I: V is the View menu's, P Play / Pause's.
        self.btn_prev = wx.Button(self, label="Prev&ious")
        self.btn_next = wx.Button(self, label="&Next")
        self.btn_prev.Bind(wx.EVT_BUTTON, lambda e: self._step_chapter(-1, focus=True))
        self.btn_next.Bind(wx.EVT_BUTTON, lambda e: self._step_chapter(1, focus=True))
        nav.Add(self.btn_prev, 0, wx.ALL, 4)
        nav.Add(self.btn_next, 0, wx.ALL, 4)
        nav.Add(wx.StaticText(self, label="&Jump to"), 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 8)
        self.jump = wx.Choice(self, choices=[])
        # A fixed width: it lists chapter headings now, and a long one made
        # it as wide as the heading, past the window's edge on Windows. The
        # list it drops down shows each heading whole.
        self.jump.SetMinSize(wx.Size(self.FromDIP(240), -1))
        self.jump.SetName("Jump to chapter")
        self.jump.Bind(wx.EVT_CHOICE, self._on_jump)
        nav.Add(self.jump, 0, wx.ALL, 4)
        right.Add(nav, 0, wx.ALL, 4)

        transport = wx.BoxSizer(wx.HORIZONTAL)
        transport.Add(wx.StaticText(self, label="Reading &mode"),
                      0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 4)
        self.mode = wx.Choice(self, choices=["Screen reader", "App voice"])
        self.mode.SetName("Reading mode")
        self.mode.SetSelection(1 if self.prefs.get(KEY_READER_TTS_MODE) == "appvoice" else 0)
        self.mode.Bind(wx.EVT_CHOICE, self._on_mode)
        transport.Add(self.mode, 0, wx.ALL, 4)
        self.btn_play = wx.Button(self, label="&Play / Pause")
        # O: S is the Search menu's, T the Status label's, P Play / Pause's.
        self.btn_stop = wx.Button(self, label="St&op")
        self.btn_play.Bind(wx.EVT_BUTTON, self._on_play_pause)
        self.btn_stop.Bind(wx.EVT_BUTTON, self._on_stop_tts)
        transport.Add(self.btn_play, 0, wx.ALL, 4)
        transport.Add(self.btn_stop, 0, wx.ALL, 4)
        # Name the service that will receive the story text. "App voice"
        # alone doesn't say whether that is a local model or a cloud
        # endpoint, and that is the difference the provider setting is
        # there to control.
        right.Add(transport, 0, wx.ALL, 4)
        self.voice_status = wx.StaticText(self, label="Voice: not started")
        self.voice_status.SetName("Voice status")
        # A line of its own, as wide as the story's text: a voice's name is longer than "not started", and beside the buttons it could run past the window's edge. The reader window grew for it; a tab would have to measure every tab to.
        right.Add(self.voice_status, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        root.Add(left, 0, wx.EXPAND)
        root.Add(right, 1, wx.EXPAND)
        self.SetSizer(root)

    # ── population + position ─────────────────────────────────────
    def _populate_chapter_list(self) -> None:
        count = self.source.chapter_count()
        labels = [self.source.chapter_heading(n) for n in range(1, count + 1)]
        for i, label in enumerate(labels):
            self.chapter_list.InsertItem(i, label)
        self.jump.Set(labels)

    def _restore_position(self) -> None:
        """Put the caret where the story was left. Not the cursor: the tab isn't showing yet, and a control that isn't showing can't take it. The main window puts the cursor in the text as it shows the tab."""
        pos = self._state.load_position(self.source.story_key)
        chapter, offset = pos if pos else (1, 0)
        chapter = max(1, min(chapter, self.source.chapter_count()))
        self._go_to(chapter, offset, focus=False)

    def _save_position(self) -> None:
        place = self._place_now()
        if place is None:
            return
        chapter, offset = place
        if chapter in self._unreadable:
            # The chapter couldn't be read, so the box shows a line saying
            # so; an offset into that line would overwrite the place that
            # was stored for the real chapter.
            return
        self._last_saved = place
        self._last_pos_save = time.monotonic()
        self._state.save_position(
            self.source.story_key, chapter, offset, title=self.source.title)

    def _place_now(self):
        """The place worth saving: a chapter number and an offset into that chapter as the reader lays it out (heading, blank line, text), the same two numbers the reader has always stored.

        While the app voice is reading, the spoken chunk is where the user actually is; the caret hasn't moved since they pressed Play. Otherwise the caret is, which is what screen-reader mode relies on, and while text is selected, where the caret was before it was. None before anything is loaded.
        """
        block = self._listen_block
        if self._live is not None and block is not None:
            index = max(0, min(self._listen_offset, len(block.body)))
            return block.number, block.body_start + self.loaded.measure(block.body[:index])
        self._note_place()
        return self._unselected_place

    def _selecting(self) -> bool:
        """Whether any of the text is selected. While the Find windows are open, what was selected when they opened still counts, until the reader moves the caret itself (_put_caret): on Linux the story's text loses its selection to the Find dialog's box while they are, and gets it back when they close (see find), and meanwhile the caret left at one end of it would be taken for the reading place and saved."""
        if self._selection_before_find is not None:
            return True
        try:
            start, end = self.text.GetSelection()
        except RuntimeError:
            return False
        return start != end

    def _note_place(self) -> None:
        """Remember where the caret is, unless text is selected. While it is, the caret is at the selection's start (that is all Windows' box reports), so after Ctrl+A it is at the very start of what is loaded; the place is still where it was before."""
        if self._selecting():
            return
        try:
            caret = self.text.GetInsertionPoint()
        except RuntimeError:
            return
        place = self.loaded.locate(caret)
        if place is not None:
            self._unselected_place = place

    def _save_if_moved(self) -> None:
        if time.monotonic() - self._last_pos_save < _POSITION_SAVE_INTERVAL_S:
            return
        if self._place_now() != self._last_saved:
            self._save_position()

    # ── the story's text ──────────────────────────────────────────
    def _make_block(self, number: int):
        """Chapter ``number`` as it goes into the text box. A chapter that can't be read becomes its heading and a line saying so, so the rest of the story still reads on past it."""
        try:
            chapter = self.source.load_chapter(number)
        except Exception as exc:  # ReaderSourceError or a corrupt chapter
            logger.warning("Reader couldn't read chapter %d of %s: %s", number, self.source.story_key, exc)
            self._unreadable.add(number)
            block = make_block(
                number, self.source.chapter_heading(number),
                f"Ficary couldn't read this chapter. {exc}")
        else:
            self._unreadable.discard(number)
            block = make_block(number, chapter.heading, chapter.text)
        block.measure_with(self.loaded.measure)
        self._lengths[number] = block.length
        return block

    def _block_length(self, number: int) -> int:
        if number not in self._lengths:
            self._make_block(number)
        return self._lengths[number]

    def _load_around(self, chapter: int, offset: int) -> None:
        """Fill the text box with the chapters around ``chapter`` (the whole story when it is short enough) and put the caret ``offset`` into that chapter."""
        count = self.source.chapter_count()
        first, last = plan_window(chapter, count, self._block_length)
        blocks = [self._make_block(number) for number in range(first, last + 1)]
        text = self.loaded.replace(blocks)
        # Replacing the text takes the voice's highlight with it.
        self._highlighted = None
        self.text.ChangeValue(text)
        self._apply_theme()
        self._check_drift("loading chapters %d to %d" % (first, last))
        self._put_caret(self.loaded.position_of(chapter, offset))

    def _load_more_after(self) -> None:
        """Add the next chapters to the end of the text box. Nothing already in it moves, so neither the caret nor a say-all in progress loses its place."""
        first, last = plan_more_after(self.loaded.last, self.source.chapter_count(), self._block_length)
        if last < first:
            return
        blocks = [self._make_block(number) for number in range(first, last + 1)]
        start = self.loaded.end
        addition = self.loaded.append(blocks)
        selection = self.text.GetSelection()
        # wx leaves the caret at the end of what it added; it goes back
        # where it was. On Windows wx also scrolls a rich text box to its
        # end after adding to it, unless the box is frozen. Frozen there,
        # nothing moves. GTK only scrolls when the view is already at the
        # very end, and freezing a box there swaps its text out from
        # under it, so it isn't frozen there.
        frozen = wx.Platform == "__WXMSW__"
        if frozen:
            self.text.Freeze()
        try:
            self.text.AppendText(addition)
            self.text.SetSelection(*selection)
        finally:
            if frozen:
                self.text.Thaw()
        self.text.SetStyle(start, self.loaded.end, _theme.base_style(self.text, self.prefs.get(KEY_READER_THEME)))
        self._check_drift("adding chapters %d to %d" % (first, last))

    def _check_drift(self, doing: str) -> None:
        """Say in the log if the text box and the reader disagree about where the text ends: every position after the first difference would be off, saved places and bookmarks included."""
        last = self.text.GetLastPosition()
        if last != self.loaded.end:
            logger.warning(
                "Reader: after %s the text box ends at %d, where its chapters end at %d",
                doing, last, self.loaded.end)

    def _apply_theme(self) -> None:
        _theme.apply_to_textctrl(
            self.text,
            self.prefs.get(KEY_READER_THEME),
            self.prefs.get(KEY_READER_FONT_PT),
        )

    # ── moving around the story ───────────────────────────────────
    def _go_to(self, chapter: int, offset: int = 0, *, focus: bool = True, speak: bool = False) -> None:
        """Put the caret ``offset`` into chapter ``chapter``, loading it first if it isn't loaded. Stops the app voice, as changing chapter always has; Play then reads from here."""
        self._halt_voice()
        chapter = max(1, min(chapter, self.source.chapter_count()))
        if chapter not in self.loaded:
            if self.loaded.blocks and chapter == self.loaded.last + 1:
                # The next chapter after what is loaded: adding it to the
                # end is quick and moves nothing.
                self._load_more_after()
            else:
                self._load_around(chapter, offset)
        self._put_caret(self.loaded.position_of(chapter, offset))
        self._follow(force=True)
        self._save_position()
        if focus:
            self.text.SetFocus()
        if speak:
            # Moving the caret from the program is silent to a screen
            # reader, so the heading it landed on is said.
            block = self.loaded.block(chapter)
            if block is not None:
                self._announce(block.heading)

    def _put_caret(self, position) -> None:
        if position is None:
            return
        # The reader moving the caret itself (to a chapter, on into the next as the app voice reads on, to where Stop left the voice, or after loading the text again) ends the Find windows' hold on what was selected: it isn't selected again when they close, and doesn't count as selected meanwhile (find).
        self._selection_before_find = None
        self.text.SetInsertionPoint(position)
        self.text.ShowPosition(position)

    def _reading_position(self) -> int:
        """Where the reader is in the text box: where the app voice has got to while it is reading, otherwise the caret, or while text is selected, where the caret was before it was."""
        if self._live is not None:
            listening = self._listening_position()
            if listening is not None:
                return listening
        if self._selecting() and self._unselected_place is not None:
            position = self.loaded.position_of(*self._unselected_place)
            if position is not None:
                return position
        return self.text.GetInsertionPoint()

    def _listening_position(self):
        """Where the app voice has got to, in the text box, or None when it isn't reading or its chapter isn't loaded."""
        block = self._listen_block
        if block is None:
            return None
        return self.loaded.body_position(block.number, self._listen_offset)

    def _step_chapter(self, direction: int, *, speak: bool = False, focus: bool = False) -> None:
        """Go to the start of the chapter before or after the reading position. From the middle of a chapter, back goes to that chapter's own start first, as Paperback's [ does."""
        try:
            here = self._reading_position()
        except RuntimeError:
            return
        if direction < 0:
            target = self.loaded.chapter_start_before(here)
            if target is None and self.loaded.first > 1:
                target = self.loaded.first - 1
        else:
            target = self.loaded.chapter_start_after(here)
            if target is None and self.loaded.last < self.source.chapter_count():
                target = self.loaded.last + 1
        if target is None:
            self._reply("No previous chapter." if direction < 0 else "No next chapter.")
            return
        self._go_to(target, 0, focus=focus, speak=speak)

    def _on_chapter_selected(self, event) -> None:
        self._go_to(event.GetIndex() + 1)

    def _on_go_to_chapter_list(self, event) -> None:
        """Ctrl+T: the chapter list, on the chapter being read, wherever the list was left. Enter there goes to the chapter picked; Tab goes back to the text, where it was."""
        self._follow(force=True)
        index = self._current_chapter - 1
        if 0 <= index < self.chapter_list.GetItemCount():
            # Here as well as in _follow, which leaves the list alone while
            # it has the keyboard. Before the focus moves, so the screen
            # reader reads the right chapter.
            self.chapter_list.Select(index)
            self.chapter_list.Focus(index)
            self.chapter_list.EnsureVisible(index)
            self._list_shows = self._current_chapter
        self.chapter_list.SetFocus()

    def _on_copy(self, event) -> None:
        """Copy. Ctrl+A in a story too long to load at once selects only what is loaded, so with all of that selected the whole story is copied, as Paperback does. The box copies anything else itself."""
        try:
            start, end = self.text.GetSelection()
            last = self.text.GetLastPosition()
        except RuntimeError:
            return
        everything_loaded = self.loaded.first == 1 and self.loaded.last == self.source.chapter_count()
        # Windows' box can count what select-all selects as past its last
        # position.
        if start >= end or start > 0 or end < last or everything_loaded:
            event.Skip()
            return
        with wx.BusyCursor():
            story = self._whole_story_text()
        if not _put_on_clipboard(story):
            self._reply("Couldn't put the story on the clipboard. Another program may be using it; try again in a moment.")

    def _whole_story_text(self) -> str:
        """The whole story as the box would show it with all of it loaded: each chapter's heading and text, with a blank line between chapters."""
        texts = []
        for number in range(1, self.source.chapter_count() + 1):
            block = self.loaded.block(number) or self._make_block(number)
            texts.append(block.text)
        return CHAPTER_SEPARATOR.join(texts)

    def _on_jump(self, event) -> None:
        chosen = self.jump.GetSelection()
        if chosen < 0:
            return
        self._go_to(chosen + 1)

    def _on_text_char(self, event) -> None:
        """[ and ] in the text box. The menu's own shortcuts catch them first wherever they can; this is for a keyboard where they can't, such as one where [ takes AltGr, so whatever keys made the character don't matter."""
        key = event.GetUnicodeKey()
        if key == ord("["):
            self._step_chapter(-1, speak=True)
            return
        if key == ord("]"):
            self._step_chapter(1, speak=True)
            return
        event.Skip()

    def _on_text_key_down(self, event) -> None:
        """Ctrl+Home and Ctrl+End go to the start and end of the story. The text box's own only reach the ends of what is loaded, which in a long story is somewhere in the middle of it."""
        # Before the key does anything, in case it selects (Shift and an
        # arrow, Ctrl+A): where the caret is now stays the reading place.
        self._note_place()
        key = event.GetKeyCode()
        if event.GetModifiers() == wx.MOD_CONTROL:
            if key in (wx.WXK_HOME, wx.WXK_NUMPAD_HOME) and self.loaded.first > 1:
                self._go_to(1, 0, focus=False)
                return
            if key in (wx.WXK_END, wx.WXK_NUMPAD_END) and self.loaded.last < self.source.chapter_count():
                self._go_to(self.source.chapter_count(), _END_OF_CHAPTER, focus=False)
                return
        event.Skip()

    def _after_a_move_by_hand(self, event) -> None:
        event.Skip()
        # After the box has handled the key or click, so the caret is
        # where it went.
        wx.CallAfter(self._reload_if_behind)

    def _reload_if_behind(self) -> None:
        """Load the chapters before the caret when it has been moved close to the start of what is loaded and the story goes back further."""
        if not self._alive or self._selecting():
            # Loading again would throw the selection away. The caret is at
            # its start, which after Ctrl+A is the very start of what is
            # loaded and looks like a move back there.
            return
        try:
            caret = self.text.GetInsertionPoint()
        except RuntimeError:
            return
        if self.loaded.needs_reload_behind(caret):
            self._reload_around_caret()

    def _reload_if_grown(self) -> bool:
        """Before anything that makes the box lay its text out again: cut what is loaded back to a stretch around the caret if reading on has made it several times that. True when it did, which also applied the theme."""
        if not self.loaded.has_grown():
            return False
        self._reload_around_caret()
        return True

    def _reload_around_caret(self) -> None:
        if self._selecting():
            # A font change with text selected: the selection goes with the
            # text it was in, and the caret goes back to where it was before
            # anything was selected, not to the selection's start.
            place = self._unselected_place
        else:
            place = self.loaded.locate(self.text.GetInsertionPoint())
        if place is None:
            return
        self._load_around(*place)

    def _on_size(self, event) -> None:
        if self._alive and self.loaded.blocks:
            self._reload_if_grown()
        event.Skip()

    def _on_follow_timer(self, event) -> None:
        """Add the next chapters before the caret or the app voice reaches the end of what is loaded, keep the chapter list on the chapter being read, and save the place now and then."""
        try:
            alive = bool(self) and self._alive
        except RuntimeError:
            alive = False
        if not alive:
            # Closed, or destroyed without being closed: nothing to follow.
            event.GetTimer().Stop()
            return
        try:
            caret = self.text.GetInsertionPoint()
        except RuntimeError:
            return
        self._note_place()
        listening = self._listening_position() if self._live is not None else None
        # Nothing is added while text is selected, unless it is ahead of the
        # app voice: after Ctrl+A, Copy is asked for all of the text, which
        # adding to it would change, and putting a selection back after
        # adding to the text can turn it round, so Shift and an arrow then
        # shrink it from the wrong end.
        if listening is not None or not self._selecting():
            furthest = max(caret, listening or 0)
            if self.loaded.needs_more_after(furthest, self.source.chapter_count()):
                self._load_more_after()
        self._follow()
        self._save_if_moved()

    def _follow(self, *, force: bool = False) -> None:
        """Show the chapter being read: in the chapter list, in Jump to, on the status bar, and in whether Previous and Next can be pressed. A list or Jump to that has the keyboard is left alone until it hasn't, so it doesn't move under the user."""
        try:
            here = self._reading_position()
        except RuntimeError:
            return
        block = self.loaded.block_at(here)
        if block is None:
            return
        number = block.number
        count = self.source.chapter_count()
        changed = number != self._current_chapter
        self._current_chapter = number
        focus = wx.Window.FindFocus()
        index = number - 1
        if (force or self._list_shows != number) and focus is not self.chapter_list:
            if index < self.chapter_list.GetItemCount():
                self.chapter_list.Select(index)
                self.chapter_list.Focus(index)
            self._list_shows = number
        if (force or self._jump_shows != number) and focus is not self.jump:
            self.jump.SetSelection(index)
            self._jump_shows = number
        buttons = (number > 1 or here > block.start, number < count)
        if force or buttons != self._buttons_show:
            self.btn_prev.Enable(buttons[0])
            self.btn_next.Enable(buttons[1])
            self._buttons_show = buttons
        if force or changed:
            self._show_status_line(f"{block.heading} ({number} of {count})")

    def _announce(self, text: str) -> None:
        from ..announce import announce
        announce(text)

    def _show_status_line(self, line: str) -> None:
        """Note the chapter being read for the main window's status bar, which shows it while this tab does, and have the bar say it now rather than at its next look."""
        self.status_line = line
        if self._main is not None:
            self._main._refresh_status_bar()

    # ── bookmarks ─────────────────────────────────────────────────
    def _on_add_bookmark(self, event) -> None:
        caret = self.text.GetInsertionPoint()
        place = self.loaded.locate(caret)
        if place is None:
            return
        chapter, offset = place
        # Cut from the chapter's own text, by character, so the excerpt
        # is whole characters whatever the box makes of a range that
        # starts or ends inside an emoji (two positions on Windows).
        block_text = self.loaded.block(chapter).text
        index = index_for_units(block_text, offset, self.loaded.measure)
        lo = max(0, index - _EXCERPT_RADIUS)
        excerpt = block_text[lo:index + _EXCERPT_RADIUS].replace("\n", " ").strip()
        default = f"Chapter {chapter}"
        with wx.TextEntryDialog(self, "Bookmark name:", "Add bookmark", default) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            name = dlg.GetValue().strip() or default
        self._state.add_bookmark(
            self.source.story_key, name, chapter, offset, excerpt)

    def _reply(self, text: str) -> None:
        """Answer a command, or say the sleep timer stopped reading: a line in the main window's status pane, said by the screen reader whatever the setting for finished jobs, as the main window answers its own commands. These were boxes to close until Matt asked for fewer (2026-11-30), then lines on the reader window's own status bar until the reader became a tab (2026-12-05)."""
        if not self._alive:
            return
        if self._main is not None:
            self._main._reply(text)
            return
        from ..announce import announce
        announce(text)

    def _on_list_bookmarks(self, event) -> None:
        marks = self._state.list_bookmarks(self.source.story_key)
        if not marks:
            self._reply("No bookmarks yet.")
            return
        with _BookmarksDialog(self, marks) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                for bid in dlg.deleted:
                    self._state.delete_bookmark(bid)
                return
            for bid in dlg.deleted:
                self._state.delete_bookmark(bid)
            chosen = dlg.chosen
        if chosen is not None:
            self._go_to(chosen.chapter_number, chosen.char_offset)

    # ── find ──────────────────────────────────────────────────────
    # Paperback's Find, through the whole story, with Notepad's Direction and Wrap around (Matt, 2026-12-09). The searching itself is in find.py.
    def _current_search(self):
        """What F3 finds again: the last thing searched for this run of Ficary. The main window keeps it, so it carries on from one story to the next. None before anything has been searched for."""
        holder = self._main if self._main is not None else self
        return getattr(holder, "current_search", None)

    def _set_current_search(self, search) -> None:
        holder = self._main if self._main is not None else self
        holder.current_search = search

    def _short_selection(self) -> str:
        """What is selected, when it is short enough to be something to find: one line of at most ``_LONGEST_SELECTION_TO_FIND`` characters. Paperback starts Find with whatever is selected; after Ctrl+A that would be the whole story. Empty otherwise."""
        try:
            selected = self.text.GetStringSelection()
        except RuntimeError:
            return ""
        if is_empty_query(selected) or len(selected) > _LONGEST_SELECTION_TO_FIND:
            return ""
        if "\n" in selected or "\r" in selected:
            return ""
        return selected

    def _find_text_of(self, number: int) -> str:
        """Chapter ``number`` as Find searches it: exactly as the text box shows it (heading, blank line, text), so a match's place in it is its place in the box. A chapter that can't be read has nothing to find in it; the reader says so where it shows it."""
        if number in self._unreadable:
            return ""
        block = self.loaded.block(number)
        if block is not None:
            return block.text
        try:
            chapter = self.source.load_chapter(number)
        except Exception:  # noqa: BLE001 - a chapter that can't be read is passed over; it says so when it is shown
            logger.debug("Find passed over chapter %d of %s, which couldn't be read", number, self.source.story_key, exc_info=True)
            return ""
        return make_block(number, chapter.heading, chapter.text).text

    def _place_at(self, position):
        """A text-box position as a place in the story for Find: a chapter and a character index into its text. None before anything is loaded."""
        located = self.loaded.locate(position)
        if located is None:
            return None
        chapter, offset = located
        block = self.loaded.block(chapter)
        return Place(chapter, index_for_units(block.text, offset, self.loaded.measure))

    def _selection_now(self):
        """What is selected, as a _Selection: the caret twice when nothing is. None before anything is loaded."""
        try:
            start, end = self.text.GetSelection()
        except RuntimeError:
            return None
        first = self._place_at(start)
        last = self._place_at(end)
        if first is None or last is None:
            return None
        return _Selection(start, end, first, last)

    def _select_again(self) -> None:
        """Select again what was selected when the Find dialog opened, if the dialog's box took it: on Linux the box takes the selection from the story's text as it selects what is in it (X has one selection at a time), and F3 starts from what is selected. The same positions in the text box, as places in the story would put an end on the blank line between two chapters at the end of the chapter before it. Nothing when the reader has moved the caret itself meanwhile (_put_caret): the app voice reading on into the next chapter, say, which isn't to be undone."""
        held = self._selection_before_find
        if held is None:
            return
        try:
            if self.text.GetSelection() != (held.start, held.end):
                self.text.SetSelection(held.start, held.end)
        except RuntimeError:
            return

    def _find_origin(self, forward: bool):
        """Where a find starts: where the app voice has got to while it is reading; otherwise, as Paperback's does, the end of what is selected going forward and its start going back, which is the caret when nothing is. While the Find dialog is open, what was selected when it opened, unless the reader has moved the caret itself since (_put_caret)."""
        if self._live is not None:
            listening = self._listening_position()
            if listening is not None:
                return self._place_at(listening)
        selection = self._selection_before_find or self._selection_now()
        if selection is None:
            return None
        return selection.last if forward else selection.first

    @contextmanager
    def _searching(self):
        """Around a whole-story search. It runs here and holds the window up while it does, as Paperback's does, and as Matt chose over searching in the background (2026-12-09). Reading the chapters of a long story off the disk the first time takes a few seconds: 1.7 to 3.7 for the three longest stories in his library, on the homelab, where the time limit on matching doesn't count it. After that they are kept, and a search takes a fraction of a second. So the busy cursor shows, and "Searching" is said if it is still going after half a second, from a timer of its own, since nothing here gets a turn until the search is done. The timer gets its turn during a slow regular expression too, as the matching lets go of Python's lock (text_find.Matcher); setting a search up doesn't let go of it, and the limits on how long a search can be keep that short."""
        # Held while "Searching" is said, and while the search is marked done, so it is never said after what the search found: cancelling the timer doesn't stop it once it has started.
        lock = threading.Lock()
        done = []

        def say_searching() -> None:
            with lock:
                if not done:
                    self._announce("Searching")

        notice = threading.Timer(_SEARCHING_NOTICE_SECONDS, say_searching)
        notice.daemon = True
        notice.start()
        try:
            with wx.BusyCursor():
                yield
        finally:
            with lock:
                done.append(True)
            notice.cancel()

    def _look_for(self, search, *, forward: bool, wrap: bool):
        """The match ``search`` finds from the reading place going ``forward`` (or back), to go to; or None, after saying why there is none to go to: "Not found." when the story has no match, "No more matches." when the only ones are the other way and Wrap around is off, or what is wrong with the search."""
        try:
            with self._searching():
                matcher = Matcher(search.query, search.options)
                origin = self._find_origin(forward)
                if origin is None:
                    return None
                found = find_in_story(
                    matcher, TimeBudget(),
                    chapter_count=self.source.chapter_count(), text_of=self._find_text_of,
                    origin=origin, forward=forward)
        except FindError as error:
            self._reply(str(error))
            return None
        if found is None:
            self._reply("Not found.")
            return None
        if found.wrapped and not wrap:
            self._reply("No more matches.")
            return None
        return found

    def _go_to_match(self, found: Found) -> None:
        """Select the match ``found`` in the story's text and say the paragraph it is in, after "No more results. Wrapping search." when the search went round an end of the story. The app voice stops and the reading place moves to the match, as going to a chapter does."""
        text = self._find_text_of(found.chapter)
        start_units = self.loaded.measure(text[:found.start])
        end_units = self.loaded.measure(text[:found.end])
        # This loads the chapter if it isn't loaded, saves the place (the match's start: the caret is there, with nothing selected yet), stops the voice and puts the cursor in the text. The match is then found in the text as it is loaded now.
        self._go_to(found.chapter, start_units)
        start = self.loaded.position_of(found.chapter, start_units)
        end = self.loaded.position_of(found.chapter, end_units)
        if start is not None and end is not None:
            self.text.SetSelection(start, end)
            self.text.ShowPosition(start)
        said = paragraph_to_say(text, found.start, found.end) or "Blank line."
        if found.wrapped:
            said = f"No more results. Wrapping search. {said}"
        self._announce(said)

    def _searched_for(self, query: str, settings):
        """The search typed into the Find dialog, as F3's from now on and at the top of the history, with the dialog's choices saved; or None, after saying why, with nothing saved, when nothing was typed or it is longer than Find takes."""
        if is_empty_query(query):
            self._reply("Type what to find first.")
            return None
        try:
            check_search_length(query, settings.options)
        except SearchTooLong as error:
            # Before anything is kept: a search Find won't make mustn't push one it will out of the history, or take F3's place.
            self._reply(str(error))
            return None
        save_find_settings(self.prefs, settings)
        remember_search(self.prefs, query)
        search = Search(query, settings.options)
        self._set_current_search(search)
        return search

    def _find_next_from_dialog(self, query: str, settings):
        """Find Next in the Find dialog: the match to go to, or None to leave the dialog open."""
        search = self._searched_for(query, settings)
        if search is None:
            return None
        return self._look_for(search, forward=not settings.up, wrap=settings.wrap)

    def _find_all_from_dialog(self, query: str, settings):
        """Find All in the Find dialog: every paragraph with a match, or None, after saying why, to leave the dialog open. It goes through the whole story whichever way Direction says, and doesn't wrap."""
        search = self._searched_for(query, settings)
        if search is None:
            return None
        try:
            with self._searching():
                matcher = Matcher(search.query, search.options)
                origin = self._find_origin(forward=True) or Place(1, 0)
                all_found = find_all_in_story(
                    matcher, TimeBudget(),
                    chapter_count=self.source.chapter_count(), text_of=self._find_text_of, origin=origin)
        except FindError as error:
            self._reply(str(error))
            return None
        if not all_found.lines:
            self._reply("Not found.")
            return None
        return all_found

    def _chosen_in_find_all(self, all_found: AllFound):
        """The Find All list: the match of the row chosen there, to go to, or None when it was closed without one."""
        labels: dict[int, str] = {}

        def label_of(row: int) -> str:
            if row not in labels:
                line = all_found.lines[row]
                labels[row] = row_label(self.source.chapter_heading(line.chapter), self._find_text_of(line.chapter), line)
            return labels[row]

        dialog = FindAllDialog(self, count=len(all_found.lines), first_row=all_found.first_row, label_of=label_of)
        try:
            if dialog.ShowModal() != wx.ID_OK or dialog.chosen is None:
                return None
            line = all_found.lines[dialog.chosen]
        finally:
            dialog.Destroy()
        return Found(line.chapter, line.match_start, line.match_end)

    def _find_again(self, *, the_other_way: bool) -> None:
        """F3, or Shift+F3 with ``the_other_way``: the last search again from the reading place, the way Direction says or the other way, with the options as the Find dialog last had them. Paperback's F3 searches with its dialog's options as they are, so one ticked there and then cancelled counts too."""
        settings = load_find_settings(self.prefs)
        current = self._current_search()
        if current is not None:
            query = current.query
        else:
            # Nothing searched for yet: a short selection is, as Paperback's F3 searches for it; with none, the Find dialog asks what to find.
            query = self._short_selection()
            if not query:
                self.find()
                return
            remember_search(self.prefs, query)
        search = Search(query, settings.options)
        self._set_current_search(search)
        going_down = not settings.up
        if the_other_way:
            going_down = not going_down
        found = self._look_for(search, forward=going_down, wrap=settings.wrap)
        if found is not None:
            self._go_to_match(found)

    # ── font + theme ──────────────────────────────────────────────
    def _bump_font(self, delta: int) -> None:
        pt = _theme.clamp_font_pt(self.prefs.get(KEY_READER_FONT_PT)) + delta
        self.prefs.set(KEY_READER_FONT_PT, _theme.clamp_font_pt(pt))
        self._restyle()

    def _on_cycle_theme(self, event) -> None:
        nxt = _theme.next_theme(self.prefs.get(KEY_READER_THEME))
        self.prefs.set(KEY_READER_THEME, nxt)
        self._restyle()

    def _restyle(self) -> None:
        """Show the text in the chosen font size and theme. Both make the box lay out all its text again, so a stretch that reading on has grown is cut back first."""
        self._highlighted = None
        if not self._reload_if_grown():
            self._apply_theme()

    # ── app-voice (live TTS) ──────────────────────────────────────
    def _new_playback_gen(self) -> int:
        """Invalidate every in-flight playback request and return the
        new token. Called by Stop, chapter loads, mode switches and
        close — anything that means "whatever was starting, don't"."""
        self._playback_gen += 1
        return self._playback_gen

    def _playback_current(self, gen: int) -> bool:
        return self._alive and gen == self._playback_gen

    def _dispose_live(self) -> None:
        """Stop and release the current controller, active or not.

        A controller that reached the end of its chapter is no longer
        active, but it still owns a temp directory full of synthesised
        MP3s. Replacing it without stopping it first leaked one of those
        directories per chapter for the life of the process.
        """
        live = getattr(self, "_live", None)
        self._live = None
        if live is None:
            return
        try:
            live.stop()
        except Exception:
            logger.debug("Reader TTS controller stop failed", exc_info=True)

    def _halt_voice(self) -> None:
        """Stop the app voice without moving the caret, for a move to somewhere else in the story: retire any pending playback request, release the controller whether or not it was still speaking (a finished one still owns its temp audio), and take its highlight down."""
        self._new_playback_gen()
        if self._live is not None:
            self._dispose_live()
            self._paused = False
        self._clear_highlight()

    def _on_mode(self, event) -> None:
        appvoice = self.mode.GetSelection() == 1
        self.prefs.set(KEY_READER_TTS_MODE, "appvoice" if appvoice else "screenreader")
        # Invalidate either way: switching *to* app voice mid-resolution
        # shouldn't inherit a request made before the user changed mind.
        self._new_playback_gen()
        if not appvoice:
            self._on_stop_tts(None)

    def _on_play_pause(self, event) -> None:
        if self.mode.GetSelection() != 1:
            self._reply(
                "Switch reading mode to 'App voice' to have Ficary read aloud. "
                "In 'Screen reader' mode your own screen reader reads the text.")
            return
        if self._live is not None and self._live.is_active():
            if self._paused:
                self._live.resume()
                self._paused = False
            else:
                self._live.pause()
                self._paused = True
            return
        # Try again before giving up: audio is started once per run of
        # the app, and headphones connected since then deserve a look.
        if not self._engine.available and not self._engine.retry_backend():
            wx.MessageBox(
                describe_unavailable(
                    self._engine.unavailable_reason,
                    self._engine.unavailable_detail,
                )
                + "\n\nUntil then, Screen reader mode still works: your "
                "own screen reader reads the chapter text.",
                "Reader", wx.OK | wx.ICON_INFORMATION, self)
            return
        if self._resolving_voice:
            return
        # Voice resolution can hit the network (edge-tts fetches its voice
        # catalog on first use) — run it off the GUI thread so a slow or
        # offline first Play doesn't freeze the window.
        self._resolving_voice = True
        gen = self._new_playback_gen()
        threading.Thread(
            target=self._resolve_voice_and_play, args=(gen,), daemon=True,
            name="ficary-reader-voice",
        ).start()

    def _resolve_voice_and_play(self, gen: int) -> None:
        voice = self._default_voice()
        wx.CallAfter(self._begin_playback, voice, gen)

    def _begin_playback(self, voice: str, gen: int | None = None) -> None:
        self._resolving_voice = False
        if gen is not None and not self._playback_current(gen):
            # Stop, a chapter change or a mode switch happened while the
            # voice catalog was being fetched. Honour that, don't speak.
            return
        if not self._alive:
            return
        try:
            if self.mode.GetSelection() != 1:
                # Reading mode moved to the screen reader while the voice
                # was resolving. Starting now would talk over it.
                return
        except RuntimeError:
            return
        if not voice:
            wx.MessageBox(
                "No TTS voice is available. Install the audio feature "
                "(edge-tts or Piper) to use app-voice reading.",
                "Reader", wx.OK | wx.ICON_INFORMATION, self)
            return
        self._paused = False
        self._last_voice = voice
        if gen is None:
            gen = self._new_playback_gen()
        block, resume_at = self._playback_start()
        if block is None:
            # Nothing is loaded to read.
            return
        # Release the previous chapter's controller (and its temp audio)
        # before the replacement takes its place.
        self._dispose_live()
        controller = LiveTTSController(
            self._engine, voice=voice,
            rate=str(self.prefs.get(KEY_SPEECH_RATE) or "0"),
            on_highlight=lambda c: wx.CallAfter(self._highlight_chunk, c, gen),
            on_complete=lambda failed: wx.CallAfter(
                self._on_tts_complete, failed, gen),
            on_failed=lambda error: wx.CallAfter(
                self._on_tts_failed, error, gen),
            story_key=self.source.story_key,
        )
        self._live = controller
        self._update_voice_status()
        # Resume where the listener (or the caret) left off instead of
        # restarting the chapter every time Play is pressed.
        self._listen_block = block
        self._listen_offset = resume_at
        controller.start(
            block.body, block.number, start_offset=resume_at,
        )

    def _playback_start(self):
        """Where the next Play should start reading from: the chapter at the caret, as a block, and a character index into its text (0 when the caret is on its heading).

        That is always the caret. Stop leaves the caret where the voice stopped, and moving to another chapter or on to the next one moves it there, so the caret is the listening position unless the user moved it, and then it is an explicit "read from here".
        """
        try:
            place = self.loaded.locate(self.text.GetInsertionPoint())
        except RuntimeError:
            place = None
        if place is None:
            return None, 0
        chapter, offset = place
        return self.loaded.block(chapter), self.loaded.body_index(chapter, offset)

    def _on_tts_failed(self, error, gen: int | None = None) -> None:
        """The voice gave up on this chapter. Say why, and stay put.

        This is deliberately not routed through
        :meth:`_on_tts_complete`: that one moves on to the next chapter,
        and a voice that cannot speak would then walk through the whole
        book one failed chapter at a time, taking the reading position
        with it.
        """
        if gen is not None and not self._playback_current(gen):
            return
        if not self._alive:
            return
        from ..tts_providers import explain_synthesis_error
        wx.MessageBox(
            "Ficary could not read this chapter aloud. "
            + explain_synthesis_error(error)
            + "\n\nReading has stopped here; your place has not moved on.",
            "Reader", wx.OK | wx.ICON_WARNING, self)

    def _on_tts_complete(self, failed_chunks: int, gen: int | None = None) -> None:
        """Natural end-of-chapter: announce any skipped sections, then
        auto-advance when the pref asks for it."""
        if gen is not None and not self._playback_current(gen):
            return
        if not self._alive:
            return
        if failed_chunks:
            wx.MessageBox(
                f"{failed_chunks} section(s) of this chapter couldn't be "
                "converted to speech and were skipped.",
                "Reader", wx.OK | wx.ICON_WARNING, self)
        if not self.prefs.get_bool(KEY_READER_AUTOADVANCE):
            return
        block = self._listen_block
        if block is None or block.number >= self.source.chapter_count():
            return
        if self._live is None or self._paused:
            return
        voice = self._last_voice
        # The caret goes to the start of the next chapter, as it did when
        # each chapter was a page of its own, and Play reads from the
        # caret. The keyboard stays wherever the user has it.
        self._go_to(block.number + 1, 0, focus=False)
        if voice:
            # Reuse the resolved voice — no need to re-hit the catalog
            # between chapters.
            self._begin_playback(voice)

    def _on_stop_tts(self, event) -> None:
        self._new_playback_gen()
        # Remember where the voice got to so Play resumes rather than
        # restarting the chapter.
        self._save_position()
        listening = self._listening_position() if self._live is not None else None
        self._dispose_live()
        self._paused = False
        self._clear_highlight()
        self._listen_block = None
        # Leave the caret where the voice stopped: that is where the
        # screen reader should pick up, and it keeps "resume" and "read
        # from the caret" pointing at the same place.
        if listening is not None:
            try:
                self._put_caret(listening)
            except RuntimeError:
                pass

    def _highlight_chunk(self, chunk, gen: int | None = None) -> None:
        if gen is not None and not self._playback_current(gen):
            # A CallAfter queued just before Stop (or from a superseded
            # worker) must not repaint a highlight nothing is reading.
            return
        if not self._alive or self._live is None:
            return
        # The spoken chunk *is* the listening position. The follow timer
        # saves it every few seconds, so a crash or a forced quit loses
        # seconds of audio rather than the whole chapter.
        self._listen_offset = chunk.start
        self._clear_highlight()
        block = self._listen_block
        if block is None:
            return
        start = self.loaded.body_position(block.number, chunk.start)
        end = self.loaded.body_position(block.number, chunk.end)
        if start is None or end is None:
            # The voice's chapter isn't in the box just now (the user moved
            # far enough away for it to be unloaded); it reads on unseen.
            return
        pal = _theme.palette(self.prefs.get(KEY_READER_THEME))
        self.text.SetStyle(start, end,
                           wx.TextAttr(wx.Colour(pal["hl_fg"]), wx.Colour(pal["hl_bg"])))
        self._highlighted = (start, end)
        self.text.ShowPosition(start)

    def _clear_highlight(self) -> None:
        """Put the passage the voice was highlighting back to the plain style; only that passage, not the whole story."""
        highlighted = self._highlighted
        self._highlighted = None
        if highlighted is None:
            return
        try:
            self.text.SetStyle(*highlighted, _theme.base_style(self.text, self.prefs.get(KEY_READER_THEME)))
        except RuntimeError:
            pass

    def _default_voice(self) -> str:
        """Pick the voice the reader should speak with.

        An explicit saved choice wins. Otherwise the catalog is narrowed
        to the providers the user left enabled and then to the reading
        language, so "offline only" really means offline and an English
        story isn't read by whichever locale happens to sort first in
        the provider's catalog.
        """
        try:
            from ..tts_providers import all_voices, voice_by_id

            saved = (self.prefs.get(KEY_READER_VOICE) or "").strip()
            providers = self._enabled_providers()
            if saved:
                info = voice_by_id(saved)
                if info is not None and (
                    not providers or info.provider in providers
                ):
                    return saved
            voices = all_voices(providers=providers)
            if providers:
                # Filter the result as well as the request: the catalog
                # is the thing that decides which service receives the
                # story text, so the restriction is enforced on what
                # comes back, not only on what was asked for.
                voices = [v for v in voices if v.provider in providers]
            if not voices:
                if providers:
                    logger.info(
                        "No reader voice available from the enabled "
                        "provider(s): %s", ", ".join(providers),
                    )
                return ""
            lang = self._preferred_language()
            if lang:
                matching = [v for v in voices if v.language.lower() == lang]
                if matching:
                    voices = matching
            return getattr(voices[0], "id", "") or getattr(voices[0], "name", "")
        except Exception:
            logger.debug("Reader voice selection failed", exc_info=True)
            return ""

    def _preferred_language(self) -> str:
        """Two-letter reading language: the explicit preference, else the
        system locale. Empty when neither is known, which means "don't
        filter" rather than "guess English"."""
        lang = (self.prefs.get(KEY_READER_LANGUAGE) or "").strip().lower()
        if lang:
            return lang.split("-", 1)[0]
        try:
            import locale

            tag = locale.getlocale()[0] or ""
        except Exception:
            tag = ""
        tag = tag.replace("-", "_").split("_", 1)[0].strip().lower()
        return tag if tag.isalpha() and len(tag) == 2 else ""

    def _enabled_providers(self) -> list[str] | None:
        """The TTS providers the user allows, or None for "any installed".

        Same preference the audiobook generator reads, so a reader that
        is told to stay local doesn't quietly reach a cloud voice the
        renderer would have refused.
        """
        raw = (self.prefs.get(KEY_TTS_PROVIDERS) or "").strip()
        if not raw:
            return None
        names = [n.strip().lower() for n in raw.split(",") if n.strip()]
        return names or None

    def _update_voice_status(self) -> None:
        status = getattr(self, "voice_status", None)
        if status is None:
            return
        voice = self._last_voice
        if not voice:
            label = "Voice: not started"
        else:
            from ..tts_providers import parse_voice_id

            provider, short = parse_voice_id(voice)
            label = f"Voice: {short} ({provider})"
        try:
            status.SetLabel(label)
            # "Voice: en-GB-RyanNeural (edge)" is longer than "Voice: not started". The line has the text's width to itself (_build_ui), so it only needs laying out again.
            self.Layout()
        except RuntimeError:
            pass

    def voice_provider_label(self) -> str:
        """Human-readable "which service will receive this text"."""
        from ..tts_providers import parse_voice_id

        voice = self._last_voice or self._default_voice()
        if not voice:
            return "none"
        provider, _ = parse_voice_id(voice)
        return provider

    # ── soundscape ────────────────────────────────────────────────
    def _make_soundscape_session(self):
        slug = self._state.get_soundscape(self.source.story_key)
        sc = _sc_library.load(slug) if slug else None
        return SoundscapeSession(self._engine, sc)

    def _on_pick_soundscape(self, event) -> None:
        slugs = _sc_library.list_slugs()
        choices = ["(none)"] + slugs
        with wx.SingleChoiceDialog(self, "Ambient soundscape for this story:",
                                   "Soundscape", choices) as dlg:
            current = self._state.get_soundscape(self.source.story_key)
            if current in slugs:
                dlg.SetSelection(slugs.index(current) + 1)
            if dlg.ShowModal() != wx.ID_OK:
                return
            sel = dlg.GetSelection()
        slug = None if sel == 0 else slugs[sel - 1]
        self._state.set_soundscape(self.source.story_key, slug)
        sc = _sc_library.load(slug) if slug else None
        if self._soundscape_session is not None:
            self._soundscape_session.set_soundscape(sc)

    # ── sleep timer ───────────────────────────────────────────────
    def _on_set_sleep(self, event) -> None:
        with wx.NumberEntryDialog(
            self, "Stop reading after how many minutes?", "Minutes",
            "Sleep timer", 30, MIN_MINUTES, MAX_MINUTES) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            minutes = dlg.GetValue()
        used = self._sleep_timer.start(minutes)
        self._reply(f"Sleep timer set for {used} minutes.")

    def _on_sleep_status(self, event) -> None:
        if self._sleep_timer.active:
            mins = (self._sleep_timer.remaining_seconds() + 59) // 60
            msg = f"Sleep timer active: about {mins} minute(s) remaining."
        else:
            msg = "No sleep timer set."
        self._reply(msg)

    def _on_sleep_expire(self) -> None:
        if not self._alive:
            return
        self._on_stop_tts(None)
        if self._soundscape_session is not None:
            self._soundscape_session.fade_out()
        self._reply("Sleep timer expired. Reading stopped.")

    # ── commands (the main window's Reader menu) ──────────────────
    def previous_chapter(self) -> None:
        """Reader > Previous chapter: back to this chapter's start, or from there to the one before, saying its heading."""
        self._step_chapter(-1, speak=True)

    def next_chapter(self) -> None:
        """Reader > Next chapter, saying its heading."""
        self._step_chapter(1, speak=True)

    def go_to_chapter_list(self) -> None:
        """Reader > Go to chapter list."""
        self._on_go_to_chapter_list(None)

    def find(self) -> None:
        """Reader > Find (Ctrl+F): the Find dialog, with what to find filled in from a short selection, else from the last search, as Paperback's is."""
        settings = load_find_settings(self.prefs)
        history = load_find_history(self.prefs)
        current = self._current_search()
        query = self._short_selection()
        if not query and current is not None:
            query = current.query
        if not query and history:
            query = history[0]
        # What is selected is taken before the dialog opens, and held until the Find windows have closed, or the reader moves the caret itself (_put_caret): on Linux the dialog's box takes the selection from the story's text, so a search from the dialog would start from the start of the match selected, and find it again, and the caret left at one end of it would be taken for the reading place and saved (_selecting). A caret with nothing selected isn't taken, so isn't held, and a caret alone doesn't count as something selected.
        selected = self._selection_now()
        dialog = FindDialog(
            self, query=query, history=history, settings=settings,
            on_find_next=self._find_next_from_dialog, on_find_all=self._find_all_from_dialog)
        if selected is not None and selected.start != selected.end:
            self._selection_before_find = selected
        try:
            try:
                dialog.ShowModal()
                outcome = dialog.outcome
                # Kept whether a search was made or not, as Paperback keeps them on Cancel.
                save_find_settings(self.prefs, dialog.chosen_settings())
            finally:
                dialog.Destroy()
            if isinstance(outcome, AllFound):
                outcome = self._chosen_in_find_all(outcome)
            if not isinstance(outcome, Found):
                # Nowhere gone to: what was selected is again, for F3 to start from.
                self._select_again()
        finally:
            self._selection_before_find = None
        if isinstance(outcome, Found):
            self._go_to_match(outcome)

    def find_next(self) -> None:
        """Reader > Find next (F3): the next match of the last search, the way Direction says; the Find dialog when nothing has been searched for."""
        self._find_again(the_other_way=False)

    def find_previous(self) -> None:
        """Reader > Find previous (Shift+F3): as Find next, the other way."""
        self._find_again(the_other_way=True)

    def go_to_first_match(self, search: Search) -> None:
        """For a story opened from Find in stories on the Library tab: go to ``search``'s first match in it, the one Find Next finds from the start of the story, which is where the search found it unless the story has changed since. ``search`` becomes F3's, its options the Find dialog's (Direction and Wrap around as they were), and it goes to the top of Find's history, as a search made with the Find dialog does, so F3 goes on to the story's next match. With no match in the story now, says so, and the reader stays where the story opened."""
        settings = load_find_settings(self.prefs)
        save_find_settings(self.prefs, FindSettings(options=search.options, up=settings.up, wrap=settings.wrap))
        remember_search(self.prefs, search.query)
        self._set_current_search(search)
        try:
            with self._searching():
                matcher = Matcher(search.query, search.options)
                found = find_in_story(
                    matcher, TimeBudget(),
                    chapter_count=self.source.chapter_count(), text_of=self._find_text_of,
                    origin=Place(1, 0), forward=True)
        except FindError as error:
            self._reply(str(error))
            return
        if found is None:
            self._reply("No match for that in this story now. It has changed since the search.")
            return
        self._go_to_match(found)

    def add_bookmark(self) -> None:
        """Reader > Add bookmark, where the caret is."""
        self._on_add_bookmark(None)

    def show_bookmarks(self) -> None:
        """Reader > Bookmarks."""
        self._on_list_bookmarks(None)

    def larger_text(self) -> None:
        """Reader > Larger text."""
        self._bump_font(1)

    def smaller_text(self) -> None:
        """Reader > Smaller text."""
        self._bump_font(-1)

    def cycle_theme(self) -> None:
        """Reader > Cycle theme."""
        self._on_cycle_theme(None)

    def play_pause(self) -> None:
        """Reader > Play/Pause (app voice)."""
        self._on_play_pause(None)

    def stop_reading(self) -> None:
        """Reader > Stop reading: the app voice stops, the caret where it got to."""
        self._on_stop_tts(None)

    def pick_soundscape(self) -> None:
        """Reader > Soundscape for this story."""
        self._on_pick_soundscape(None)

    def set_sleep_timer(self) -> None:
        """Reader > Set sleep timer."""
        self._on_set_sleep(None)

    def say_sleep_timer_status(self) -> None:
        """Reader > Sleep timer status."""
        self._on_sleep_status(None)

    # ── lifecycle ─────────────────────────────────────────────────
    def close(self) -> None:
        """Put the story away: save the place, stop the voice, the sleep timer and the soundscape, and let go of the reading-state database, as the reader window did as it closed. The main window calls it before it takes the tab away (Close story, another story opened, Ficary closing). A second call does nothing.

        A place that can't be saved (a full disk, a locked database) is said in the status pane, and the rest is done anyway: the reader window stayed open when that happened, but a tab left behind would be a story Ficary says isn't open."""
        if self._closed:
            return
        self._closed = True
        self._stop_follow_timer()
        first = self._save_position_as_closing()
        self._stop_playing()
        second = self._save_position_as_closing()
        self._let_go_of_the_state()
        # Said only when neither save worked: either one put a place in.
        if first is not None and second is not None and self._main is not None:
            # Not _reply: that says nothing once the reader has stopped.
            self._main._reply(f"The reader couldn't save your place in this story: {second}")

    def _save_position_as_closing(self):
        """Save the place as the story is put away; what went wrong if it couldn't be saved, else None."""
        try:
            self._save_position()
        except Exception as exc:  # noqa: BLE001 - said in the status pane; putting the story away goes on
            logger.warning("The reader couldn't save the place in %s", self.source.story_key, exc_info=True)
            return exc
        return None

    def _stop_playing(self) -> None:
        """Stop the voice, the sleep timer and the soundscape, and tell the soundscape the story has closed (if it was told it had opened)."""
        self._alive = False
        self._new_playback_gen()
        self._sleep_timer.cancel()
        self._dispose_live()
        if self._said_opened:
            try:
                self._engine.emit(Event(ReaderEvent.READER_CLOSED, story_key=self.source.story_key))
            except Exception:
                logger.debug("Telling the soundscape the story closed failed", exc_info=True)
        if self._soundscape_session is not None:
            try:
                self._soundscape_session.close()
            except Exception:
                pass

    def _let_go_of_the_state(self) -> None:
        try:
            self._state.close()
        except Exception:
            pass

    def _stop_follow_timer(self) -> None:
        timer = getattr(self, "_follow_timer", None)
        if timer is not None:
            timer.Stop()


class _BookmarksDialog(wx.Dialog):
    """List bookmarks: Enter/Jump to go, Delete to remove, Close to dismiss."""

    def __init__(self, parent, marks):
        super().__init__(parent, title="Bookmarks", size=(460, 340))
        self._marks = list(marks)
        self.chosen = None
        self.deleted: list[int] = []

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(wx.StaticText(self, label="&Bookmarks"), 0, wx.ALL, 6)
        self.listbox = wx.ListBox(self, choices=self._labels())
        self.listbox.SetName("Bookmarks")
        self.listbox.Bind(wx.EVT_LISTBOX_DCLICK, lambda e: self._jump())
        if self._marks:
            self.listbox.SetSelection(0)
        sizer.Add(self.listbox, 1, wx.EXPAND | wx.ALL, 6)

        row = wx.BoxSizer(wx.HORIZONTAL)
        btn_jump = wx.Button(self, wx.ID_OK, "&Jump")
        btn_del = wx.Button(self, label="&Delete")
        btn_close = wx.Button(self, wx.ID_CANCEL, "&Close")
        btn_del.Bind(wx.EVT_BUTTON, self._on_delete)
        row.Add(btn_jump, 0, wx.ALL, 4)
        row.Add(btn_del, 0, wx.ALL, 4)
        row.Add(btn_close, 0, wx.ALL, 4)
        sizer.Add(row, 0, wx.ALIGN_RIGHT)
        self.SetSizer(sizer)
        self.Bind(wx.EVT_BUTTON, self._on_jump_btn, id=wx.ID_OK)
        fit_to_contents(self, (460, 340))

    def _labels(self) -> list[str]:
        return [f"{m.name} — ch. {m.chapter_number}"
                + (f": {m.excerpt}" if m.excerpt else "") for m in self._marks]

    @property
    def _selected(self):
        i = self.listbox.GetSelection()
        return self._marks[i] if 0 <= i < len(self._marks) else None

    def _jump(self) -> None:
        self.chosen = self._selected
        self.EndModal(wx.ID_OK)

    def _on_jump_btn(self, event) -> None:
        self.chosen = self._selected
        event.Skip()

    def _on_delete(self, event) -> None:
        i = self.listbox.GetSelection()
        if not (0 <= i < len(self._marks)):
            return
        self.deleted.append(self._marks[i].id)
        del self._marks[i]
        self.listbox.Set(self._labels())
        if self._marks:
            self.listbox.SetSelection(min(i, len(self._marks) - 1))
