"""The library's "Remove Author's Notes with AI" story action.

Validates the saved book, confirms with the user (it sends every chapter to
the AI and rewrites the file), runs the removal off the UI thread, and
reports the result. Kept out of the library panel so the panel stays a view
and this one-at-a-time flow's state lives in its own type.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Optional

import wx


# How often a "checking chapter N of M" line goes to the status pane. The
# line under the list updates every chapter; the pane gets one now and then
# so a long book (Ring Maker is 150+ chapters) doesn't bury the pane.
_PANE_LINE_EVERY = 25


class NoteRemovalFlow:
    """Drives "Remove Author's Notes with AI" for one library story at a
    time. The panel holds a single instance, forwards the menu action to
    :meth:`start`, and asks :meth:`busy_message` whether the item is free.
    """

    def __init__(self, panel) -> None:
        self._panel = panel
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    def busy_message(self) -> str:
        """Why the menu item is unavailable, or "" when it is free. One at a
        time: the menu greys the item out while a removal runs."""
        if self._running:
            return (
                "Author's notes are still being removed from another story. "
                "Try again when it has finished."
            )
        return ""

    def start(self, row) -> None:
        """Remove this story's author's notes with the AI, writing the book
        again in place and keeping the original as a .bak. Asks first, since
        it sends every chapter to the AI and rewrites the file."""
        from .. import note_strip
        from ..llm_settings import config_from_prefs, has_model
        from .browser import BOX_TITLE

        panel = self._panel
        path = panel._require_file(row)
        if path is None:
            return
        if self._running:
            panel._reply(self.busy_message())
            return
        if not note_strip.supported(path):
            panel._reply(
                "Author's notes can only be removed from EPUB or web-page "
                "stories after the fact, not from plain text."
            )
            return
        llm_config = config_from_prefs(panel._prefs)
        if not has_model(llm_config):
            wx.MessageBox(
                "No AI model is set yet. Open AI settings on the main "
                "window, choose a provider and a model, then try again.",
                BOX_TITLE, wx.OK | wx.ICON_INFORMATION, panel,
            )
            return
        provider = llm_config.get("provider", "")
        model = llm_config.get("model", "")
        if wx.MessageBox(
            f"Send every chapter of “{row.title}” to {provider}/{model} and "
            f"rewrite the file with the author's notes removed?\n\n"
            f"The original is kept beside it as a .bak. This can take a "
            f"while, and with a paid provider it costs money.",
            "Remove Author's Notes",
            wx.YES_NO | wx.ICON_QUESTION | wx.NO_DEFAULT, panel,
        ) != wx.YES:
            return
        self._run(row, path, llm_config)

    def _run(self, row, path: Path, llm_config: dict) -> None:
        # One at a time, same as re-export: the menu greys the item while
        # this runs, and this check holds if it is asked for anyway.
        if self._running:
            return
        from .. import note_strip

        self._running = True
        panel = self._panel
        title = row.title
        # Say it has started and that it's a long job, so the quiet while the
        # AI works its way through the chapters doesn't read as a freeze.
        starting = f"Removing author's notes from {title}..."
        panel.count_ctrl.SetLabel(starting)
        self._log(starting)
        self._speak_now(
            f"Removing author's notes from {title}. The AI checks every "
            f"chapter, which can take a few minutes."
        )

        def on_progress(current: Optional[int], total: int) -> None:
            wx.CallAfter(self._progress, current, total, title)

        def worker():
            try:
                result = note_strip.remove_notes_from_file(
                    path, llm_config=llm_config, note_progress=on_progress,
                )
            except Exception as exc:  # surface any read / AI / write failure
                wx.CallAfter(
                    self._done, None, str(exc) or type(exc).__name__, title,
                )
                return
            wx.CallAfter(self._done, result, None, title)

        threading.Thread(target=worker, daemon=True).start()

    def _progress(self, current: Optional[int], total: int, title: str) -> None:
        panel = self._panel
        if not panel:  # window gone
            return
        if current is None:
            line = f"Removing author's notes from {title}: saving..."
            panel.count_ctrl.SetLabel(line)
            self._log(line)
            return
        line = (
            f"Removing author's notes from {title}: checking chapter "
            f"{current} of {total}..."
        )
        panel.count_ctrl.SetLabel(line)
        # The line under the list ticks every chapter; the status pane gets one
        # at the start and every so often after, so it shows the job is alive
        # without a line per chapter.
        if current == 1 or current % _PANE_LINE_EVERY == 0:
            self._log(line)

    def _log(self, line: str) -> None:
        write = getattr(self._panel._main, "_log", None)
        if callable(write):
            write(line)

    def _speak_now(self, text: str) -> None:
        """Say ``text`` through the screen reader now: it answers the command
        just given, so it is said whatever the finished-jobs setting is."""
        say = getattr(self._panel._main, "_announce_now", None)
        if callable(say):
            say(text)

    def _done(self, result, error: Optional[str], title: str = "") -> None:
        from .browser import BOX_TITLE

        panel = self._panel
        if not panel:  # window gone
            return
        self._running = False
        if error:
            wx.MessageBox(
                f"Removing author's notes failed:\n\n{error}",
                BOX_TITLE, wx.OK | wx.ICON_ERROR, panel,
            )
            panel.count_ctrl.SetLabel("Removing author's notes failed.")
            return
        shown = f"Removed author's notes from “{title}”."
        if result.summary:
            shown += " " + result.summary
        if result.backup is not None:
            shown += f" Original kept as {result.backup.name}."
        panel._report(shown, f"Removed author's notes from {title}.")
