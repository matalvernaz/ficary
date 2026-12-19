"""wxPython dialogs for the library's jobs.

Imported lazily from the main GUI so the rest of ``ficary.library``
stays wx-free for CLI use. The Library window that was here went on
2026-12-01: its settings are the Library tab of Preferences and its
jobs (``ficary.library.jobs``) run from the Library menu. Left here:

* ``UpdateOptionsDialog`` — Check for Updates with Options.
* ``ReorganizePreviewDialog`` — CheckListBox-based dry-run review,
  each row toggleable before applying.
* ``ReviewDialog`` and ``AbandonedStoriesDialog``.

NVDA reads CheckListBox check state natively on current wxPython, so
no row-prefix workaround is needed — the historical ``[x] / [ ]``
pattern was dropped to match the convention in ``gui_dialogs.py``.
Long operations (scan, apply) run on a worker thread and report back
through ``wx.CallAfter``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import wx

logger = logging.getLogger(__name__)

from ..gui_help import set_help
from ..gui_layout import WrappingText, fit_to_contents
from .gui_logic import format_move_label
from .index import LibraryIndex
from .reorganizer import MoveOp
from .review import promote_untrackable


class UpdateOptionsDialog(wx.Dialog):
    """Library > Check for Updates with Options: Check All Stories for Updates with its two options, which were check boxes beside its button in the Library window until that window went (2026-12-01).

    Asked each time and never kept: fresh copies of every chapter is slow, and a tick kept from last time would be a silent trap. The plain check stays one key (Ctrl+U)."""

    def __init__(self, parent):
        super().__init__(parent, title="Check for Updates with Options")
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        self.force_recheck_chk = wx.CheckBox(panel, label="&Force recheck (bypass TTL)")
        self.force_recheck_chk.SetName("Force recheck — bypass TTL")
        set_help(
            self.force_recheck_chk,
            "Ignore the recent-check timer and the finished/abandoned "
            "skip — check every indexed story against its site even if it "
            "was just checked or marked finished.",
        )
        sizer.Add(self.force_recheck_chk, 0, wx.ALL, 8)

        self.refetch_all_chk = wx.CheckBox(panel, label="Fres&h copies (re-download all chapters)")
        self.refetch_all_chk.SetName("Fresh copies — re-download every chapter")
        set_help(
            self.refetch_all_chk,
            "Re-download every chapter from the site instead of merging "
            "only new ones with what's on disk. Slower, but catches silent "
            "author edits to old chapters.",
        )
        sizer.Add(self.refetch_all_chk, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        buttons = wx.StdDialogButtonSizer()
        check = wx.Button(panel, wx.ID_OK, "Check for &Updates")
        check.SetDefault()
        buttons.AddButton(check)
        buttons.AddButton(wx.Button(panel, wx.ID_CANCEL, "&Cancel"))
        buttons.Realize()
        sizer.Add(buttons, 0, wx.EXPAND | wx.ALL, 8)

        panel.SetSizer(sizer)
        sizer.Fit(self)
        # As small as its two boxes and buttons, then larger wherever any
        # of them would be cut off.
        fit_to_contents(self, (360, 100))
        self.CentreOnParent()
        self.force_recheck_chk.SetFocus()

    @property
    def force_recheck(self) -> bool:
        return bool(self.force_recheck_chk.GetValue())

    @property
    def refetch_all(self) -> bool:
        return bool(self.refetch_all_chk.GetValue())


class ReorganizePreviewDialog(wx.Dialog):
    """Dry-run list of proposed moves with per-row checkboxes."""

    def __init__(self, parent: wx.Window, root: Path, moves: list[MoveOp]):
        super().__init__(
            parent,
            title="Reorganize Library — Preview",
            size=(820, 560),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self._root = Path(root).expanduser().resolve()
        self._moves = list(moves)
        self._build_ui()
        self._refresh_labels()
        self._set_all(True)
        fit_to_contents(self, (820, 560))

    def _build_ui(self) -> None:
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        sizer.Add(
            WrappingText(
                panel,
                label=(
                    f"{len(self._moves)} move(s) planned. "
                    "Tick the ones you want to apply, then press Apply "
                    "Selected. Use space to toggle the focused row."
                ),
            ),
            0, wx.ALL, 8,
        )

        top_row = wx.BoxSizer(wx.HORIZONTAL)
        select_all = wx.Button(panel, label="Select &All")
        select_all.Bind(wx.EVT_BUTTON, lambda e: self._set_all(True))
        top_row.Add(select_all, 0, wx.RIGHT, 6)
        select_none = wx.Button(panel, label="Select &None")
        select_none.Bind(wx.EVT_BUTTON, lambda e: self._set_all(False))
        top_row.Add(select_none, 0)
        sizer.Add(top_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self.list_ctrl = wx.CheckListBox(panel, choices=[])
        self.list_ctrl.SetName("Planned moves")
        self.list_ctrl.Bind(wx.EVT_CHECKLISTBOX, self._on_item_toggled)
        sizer.Add(self.list_ctrl, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        btn_row.AddStretchSpacer(1)
        apply_btn = wx.Button(panel, id=wx.ID_OK, label="&Apply Selected")
        apply_btn.SetDefault()
        btn_row.Add(apply_btn, 0, wx.RIGHT, 6)
        cancel_btn = wx.Button(panel, id=wx.ID_CANCEL, label="&Cancel")
        btn_row.Add(cancel_btn, 0)
        sizer.Add(btn_row, 0, wx.EXPAND | wx.ALL, 8)

        panel.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CANCEL)

    # ── Label formatting ──────────────────────────────────────

    def _refresh_labels(self) -> None:
        checks = [self.list_ctrl.IsChecked(i) for i in range(self.list_ctrl.GetCount())]
        self.list_ctrl.Clear()
        labels = [
            format_move_label(
                op, self._root,
                checked=(checks[i] if i < len(checks) else True),
            )
            for i, op in enumerate(self._moves)
        ]
        self.list_ctrl.SetItems(labels)
        for i, op in enumerate(self._moves):
            checked = checks[i] if i < len(checks) else True
            self.list_ctrl.Check(i, checked)

    def _on_item_toggled(self, event: wx.Event) -> None:
        idx = event.GetSelection()
        checked = self.list_ctrl.IsChecked(idx)
        self.list_ctrl.SetString(
            idx, format_move_label(self._moves[idx], self._root, checked),
        )

    def _set_all(self, checked: bool) -> None:
        for i in range(len(self._moves)):
            self.list_ctrl.Check(i, checked)
            self.list_ctrl.SetString(
                i, format_move_label(self._moves[i], self._root, checked),
            )

    # ── Public ────────────────────────────────────────────────

    def selected_indices(self) -> set[int]:
        return {
            i for i in range(self.list_ctrl.GetCount())
            if self.list_ctrl.IsChecked(i)
        }


class ReviewDialog(wx.Dialog):
    """Per-file URL-entry flow for untrackable library entries.

    One file in focus at a time. User pastes a source URL for the
    selected row and clicks Promote; that file moves into the library
    index's stories list with MEDIUM confidence. Index is saved on
    every successful promotion so a mid-review crash doesn't lose
    accepted entries.
    """

    def __init__(
        self,
        parent: wx.Window,
        *,
        idx: LibraryIndex,
        root: Path,
        untrackable: list[dict],
    ):
        super().__init__(
            parent,
            title="Review Ambiguous Files",
            size=(740, 540),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self._idx = idx
        self._root = Path(root).expanduser().resolve()
        self._pending = list(untrackable)
        self.promoted_count = 0
        self._build_ui()
        self._refresh_list()
        self._select_first_pending()
        fit_to_contents(self, (740, 540))

    def _build_ui(self) -> None:
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        sizer.Add(
            WrappingText(
                panel,
                label=(
                    "Pick a file, paste its source URL, and press Promote. "
                    "The file moves to the library index's tracked list so "
                    "Check for Updates can pick it up."
                ),
            ),
            0, wx.ALL, 8,
        )

        self.list_ctrl = wx.ListCtrl(
            panel,
            style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.BORDER_SUNKEN,
        )
        self.list_ctrl.SetName("Untrackable files")
        self.list_ctrl.InsertColumn(0, "File", width=280)
        self.list_ctrl.InsertColumn(1, "Title", width=200)
        self.list_ctrl.InsertColumn(2, "Author", width=140)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_select)
        sizer.Add(self.list_ctrl, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        url_row = wx.BoxSizer(wx.HORIZONTAL)
        url_row.Add(
            wx.StaticText(panel, label="Source &URL:"),
            0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6,
        )
        self.url_ctrl = wx.TextCtrl(
            panel, style=wx.TE_PROCESS_ENTER,
        )
        self.url_ctrl.SetName("Source URL")
        self.url_ctrl.Bind(wx.EVT_TEXT_ENTER, self._on_promote)
        url_row.Add(self.url_ctrl, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.promote_btn = wx.Button(panel, label="&Promote")
        self.promote_btn.Bind(wx.EVT_BUTTON, self._on_promote)
        url_row.Add(self.promote_btn, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.skip_btn = wx.Button(panel, label="&Skip")
        self.skip_btn.Bind(wx.EVT_BUTTON, self._on_skip)
        url_row.Add(self.skip_btn, 0, wx.ALIGN_CENTER_VERTICAL)
        sizer.Add(url_row, 0, wx.EXPAND | wx.ALL, 8)

        self.status_ctrl = wx.StaticText(panel, label="")
        self.status_ctrl.SetName("Review status")
        sizer.Add(self.status_ctrl, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        btn_row.AddStretchSpacer(1)
        close_btn = wx.Button(panel, id=wx.ID_CLOSE, label="&Close")
        close_btn.Bind(wx.EVT_BUTTON, lambda e: self.EndModal(wx.ID_CLOSE))
        btn_row.Add(close_btn, 0)
        sizer.Add(btn_row, 0, wx.EXPAND | wx.ALL, 8)

        panel.SetSizer(sizer)
        self.SetEscapeId(wx.ID_CLOSE)

    def _refresh_list(self) -> None:
        self.list_ctrl.DeleteAllItems()
        for i, entry in enumerate(self._pending):
            row = self.list_ctrl.InsertItem(
                i, entry.get("relpath") or "(unknown path)"
            )
            self.list_ctrl.SetItem(row, 1, entry.get("title") or "")
            self.list_ctrl.SetItem(row, 2, entry.get("author") or "")

    def _select_first_pending(self) -> None:
        if self._pending:
            self.list_ctrl.Select(0)
            self.list_ctrl.Focus(0)
            self.url_ctrl.SetFocus()

    def _selected_index(self) -> int:
        return self.list_ctrl.GetFirstSelected()

    def _on_select(self, event: wx.Event) -> None:
        # Clear the URL field when the selection changes so a user
        # doesn't accidentally promote file N with the URL they typed
        # for N-1.
        self.url_ctrl.SetValue("")
        self.status_ctrl.SetLabel("")

    def _on_promote(self, event: wx.Event) -> None:
        i = self._selected_index()
        if i < 0 or i >= len(self._pending):
            return
        url = self.url_ctrl.GetValue().strip()
        if not url:
            self.status_ctrl.SetLabel("Type a URL first, or press Skip.")
            return
        entry = self._pending[i]
        result = promote_untrackable(
            self._idx, self._root, entry.get("relpath") or "", url, save=True,
        )
        if not result.ok:
            self.status_ctrl.SetLabel(f"Not promoted: {result.message}")
            return
        self.promoted_count += 1
        del self._pending[i]
        self._refresh_list()
        if self._pending:
            new_i = min(i, len(self._pending) - 1)
            self.list_ctrl.Select(new_i)
            self.list_ctrl.Focus(new_i)
        self.url_ctrl.SetValue("")
        if self._pending:
            self.status_ctrl.SetLabel(
                f"Promoted to {result.adapter}. "
                f"{len(self._pending)} file(s) remaining."
            )
            return
        # The last one: said, and kept on the status line, rather than a
        # box to close (Matt asked for fewer, 2026-11-30).
        done = f"Promoted to {result.adapter}. No more untrackable files."
        self.status_ctrl.SetLabel(done)
        from ..announce import announce
        announce(done)

    def _on_skip(self, event: wx.Event) -> None:
        i = self._selected_index()
        if i < 0 or i >= len(self._pending):
            return
        if i + 1 < len(self._pending):
            self.list_ctrl.Select(i + 1)
            self.list_ctrl.Focus(i + 1)
        self.url_ctrl.SetValue("")
        self.status_ctrl.SetLabel("")


class AbandonedStoriesDialog(wx.Dialog):
    """Review, revive, or bulk-clear abandoned-WIP markings.

    Every row shows ``title — author  [marked YYYY-MM-DD]`` in a
    ``wx.ListCtrl`` so NVDA speaks the story identity plus the
    mark date as one unit. Revive operates on the selected row
    (single or multi-select); Revive All drops every flag in the
    current scope. Scope is the library root passed in by
    Library > Manage Abandoned Stories; ``None`` scopes to every
    indexed library (cross-library audit).
    """

    CHECK_FOR_UPDATES = wx.NewIdRef()
    """What ShowModal answers when Check for Updates closed the dialog: the main window then asks how far back to check (``ask_which_abandoned_to_check``)."""

    def __init__(self, parent: wx.Window, root: Path | None):
        super().__init__(
            parent, title="Abandoned stories",
            size=(720, 440),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self._root = root
        self._rows: list = []
        self._build_ui()
        self._refresh_rows()
        fit_to_contents(self, (720, 440))

    def _build_ui(self) -> None:
        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        scope_text = (
            f"Library: {self._root}"
            if self._root is not None
            else "Scope: every indexed library"
        )
        sizer.Add(
            wx.StaticText(panel, label=scope_text, style=wx.ST_ELLIPSIZE_MIDDLE),
            0, wx.ALL, 8,
        )

        self.list_ctrl = wx.ListCtrl(
            panel,
            style=wx.LC_REPORT | wx.BORDER_SUNKEN,
        )
        self.list_ctrl.SetName("Abandoned stories")
        set_help(
            self.list_ctrl,
            "Stories on the abandoned list, which update checks skip: the "
            "unfinished ones that haven't updated on their site for longer "
            "than the Library setting, and any you marked yourself. Last "
            "updated is when the story last changed on its site, Last checked "
            "when Ficary last asked. Select one or more, then Revive to start "
            "checking them again; a story you revive stays off the list.",
        )
        for i, (label, width) in enumerate([
            ("Title", 260), ("Author", 150),
            ("Last updated", 110), ("Last checked", 110), ("Path", 400),
        ]):
            self.list_ctrl.InsertColumn(i, label, width=width)
        sizer.Add(self.list_ctrl, 1, wx.EXPAND | wx.ALL, 8)

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        self.revive_btn = wx.Button(panel, label="&Revive selected")
        set_help(
            self.revive_btn,
            "Clear the abandoned mark on the selected stor(y/ies) so they "
            "are checked for updates again.",
        )
        self.revive_btn.Bind(wx.EVT_BUTTON, self._on_revive_selected)
        btn_row.Add(self.revive_btn, 0, wx.RIGHT, 6)

        self.revive_all_btn = wx.Button(panel, label="Revive &all")
        set_help(
            self.revive_all_btn,
            "Clear the abandoned mark on every story in the current scope "
            "(asks for confirmation first).",
        )
        self.revive_all_btn.Bind(wx.EVT_BUTTON, self._on_revive_all)
        btn_row.Add(self.revive_all_btn, 0, wx.RIGHT, 6)

        self.check_btn = wx.Button(panel, label="Check for &Updates...")
        set_help(
            self.check_btn,
            "Ask the sites about the stories on this list, choosing first how "
            "long ago they last updated. Any with new chapters come off the "
            "list and get them. Closes this window; the check's progress is "
            "in the status pane.",
        )
        self.check_btn.Bind(wx.EVT_BUTTON, lambda event: self.EndModal(self.CHECK_FOR_UPDATES))
        btn_row.Add(self.check_btn, 0, wx.RIGHT, 6)

        btn_row.AddStretchSpacer(1)
        close_btn = wx.Button(panel, id=wx.ID_CLOSE, label="&Close")
        set_help(close_btn, "Close this dialog.")
        close_btn.Bind(wx.EVT_BUTTON, lambda e: self.EndModal(wx.ID_CLOSE))
        btn_row.Add(close_btn, 0)
        sizer.Add(btn_row, 0, wx.EXPAND | wx.ALL, 8)

        # What Revive did, said here and through the screen reader rather
        # than in a box to close (2026-12-01).
        self.status_line = WrappingText(panel, label="")
        self.status_line.SetName("Abandoned stories status")
        sizer.Add(self.status_line, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self.SetEscapeId(wx.ID_CLOSE)
        panel.SetSizer(sizer)

    def _refresh_rows(self) -> None:
        from .abandoned import list_abandoned

        idx = LibraryIndex.load()
        roots_arg = [self._root] if self._root is not None else None
        self._rows = list_abandoned(idx, roots=roots_arg)
        self.list_ctrl.DeleteAllItems()
        for i, row in enumerate(self._rows):
            self.list_ctrl.InsertItem(i, row.title or "(no title)")
            self.list_ctrl.SetItem(i, 1, row.author or "(no author)")
            self.list_ctrl.SetItem(i, 2, row.story_updated[:10] or "(unknown)")
            self.list_ctrl.SetItem(i, 3, row.last_checked[:10] or "never")
            self.list_ctrl.SetItem(i, 4, row.relpath or "")
        self._update_button_state()

    def _update_button_state(self) -> None:
        has_rows = bool(self._rows)
        self.revive_btn.Enable(has_rows)
        self.revive_all_btn.Enable(has_rows)
        self.check_btn.Enable(has_rows)

    def _selected_urls(self) -> list[str]:
        urls: list[str] = []
        i = -1
        while True:
            i = self.list_ctrl.GetNextSelected(i)
            if i < 0:
                break
            if 0 <= i < len(self._rows):
                urls.append(self._rows[i].url)
        return urls

    def _on_revive_selected(self, event: wx.Event) -> None:
        urls = self._selected_urls()
        if not urls:
            self._reply("Select one or more rows first.")
            return
        self._do_revive(urls)

    def _reply(self, text: str) -> None:
        """Say ``text`` on the status line and through the screen reader, whatever the setting for finished jobs. These were boxes to close until Matt asked for fewer (2026-11-30)."""
        self.status_line.SetLabel(text)
        from ..announce import announce
        announce(text)

    def _on_revive_all(self, event: wx.Event) -> None:
        if not self._rows:
            return
        if wx.MessageBox(
            f"Revive all {len(self._rows)} abandoned stor"
            f"{'y' if len(self._rows) == 1 else 'ies'} in the current "
            "scope? They will be re-included in the next update check, and "
            "stay off the list from then on.",
            "Confirm revive all",
            wx.YES_NO | wx.ICON_QUESTION, self,
        ) != wx.YES:
            return
        self._do_revive(None)

    def _do_revive(self, urls: list[str] | None) -> None:
        from .abandoned import revive_abandoned

        idx = LibraryIndex.load()
        roots_arg = [self._root] if self._root is not None else None
        # ``urls=None`` is only reachable via the "Revive all" button,
        # which prompts a YES/NO confirm before getting here — pass the
        # explicit opt-in so the safety gate fires only on programming
        # mistakes, not on the legitimate UI path.
        report = revive_abandoned(
            idx, urls=urls, roots=roots_arg, revive_all=(urls is None),
        )
        if report.revived:
            idx.save()
        self._refresh_rows()
        self._reply(" ".join(report.summary().split()))


@dataclass(frozen=True)
class AbandonedCheckChoice:
    """Which abandoned stories to check: those that last updated within ``within_years`` years, or all of them when it is None."""

    within_years: int | None


def ask_which_abandoned_to_check(parent: wx.Window, roots: list[Path]) -> AbandonedCheckChoice | None:
    """Ask how long ago the abandoned stories to check last updated, each choice with how many stories it is. None when the question was cancelled. With no abandoned stories at all nothing is asked, and the check says so."""
    from .abandoned import CHECK_ABANDONED_WITHIN_YEARS, abandoned_to_check

    try:
        index = LibraryIndex.load()
    except Exception:  # noqa: BLE001 - the check reads the index again and says what went wrong
        logger.debug("library index could not be read for the abandoned check's question", exc_info=True)
        return AbandonedCheckChoice(None)

    def how_many(within_years: int | None) -> int:
        return sum(len(abandoned_to_check(index, root, within_years=within_years)) for root in roots)

    every_story = how_many(None)
    if every_story == 0:
        return AbandonedCheckChoice(None)

    def stories(number: int) -> str:
        return "1 story" if number == 1 else f"{number} stories"

    windows: list[int | None] = [*CHECK_ABANDONED_WITHIN_YEARS, None]
    counts = [how_many(years) for years in CHECK_ABANDONED_WITHIN_YEARS] + [every_story]
    labels = [f"Within {years} years ({stories(count)})" for years, count in zip(CHECK_ABANDONED_WITHIN_YEARS, counts)]
    labels.append(f"Any time ({stories(every_story)})")
    dialog = wx.SingleChoiceDialog(
        parent,
        "Check the abandoned stories that last updated on their site:",
        "Check Abandoned Stories for Updates",
        labels,
    )
    # Tall enough for every choice: by default the list showed three and
    # a half, and Any time had to be scrolled to. wxGTK works out a
    # list's height from rows smaller than GTK draws them, so the height
    # is set here, with room to spare for the rows' padding.
    for child in dialog.GetChildren():
        if isinstance(child, wx.ListBox):
            row_height = child.GetCharHeight() + 10
            child.SetMinSize(wx.Size(-1, row_height * len(labels) + 6))
    dialog.Fit()
    try:
        # The nearest choice that has any stories in it.
        first_with_stories = next(position for position, count in enumerate(counts) if count)
        dialog.SetSelection(first_with_stories)
        if dialog.ShowModal() != wx.ID_OK:
            return None
        return AbandonedCheckChoice(windows[dialog.GetSelection()])
    finally:
        dialog.Destroy()

