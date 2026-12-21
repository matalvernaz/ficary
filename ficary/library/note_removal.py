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
        panel.count_ctrl.SetLabel(f"Removing author's notes from {title}...")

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
            panel.count_ctrl.SetLabel(
                f"Removing author's notes from {title}: saving..."
            )
        else:
            panel.count_ctrl.SetLabel(
                f"Removing author's notes from {title}: checking chapter "
                f"{current} of {total}..."
            )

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
