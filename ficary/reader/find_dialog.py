"""The reader's Find dialog and its Find All list: Paperback's Find (crates/paperback/src/ui/find in Paperback's source), with the Direction and Wrap around of Notepad's Find dialog, as Matt asked (2026-12-09).

Both are modal, as the reader's Bookmarks window is. The Find dialog has the reader search while it stays open, so a search that finds nothing leaves it there with what was typed, as Paperback's does. One that finds something closes it, and the reader goes to the match once it has closed, so the cursor is back in the story's text before it moves. The words in these windows are English only, like the rest of the reader.
"""
from __future__ import annotations

from typing import Callable, Optional

import wx

from ..find_settings import FindSettings
from ..gui_layout import fit_to_contents
from ..text_find import FindOptions

FILL_DELAY_MS = 150
"""How long the Find All list stays empty after it shows. Paperback found that NVDA sometimes read out every row of a list filled while it was still announcing the list, all 40,000 of them, so its list is shown and given the cursor empty, then filled this long after."""


class FindDialog(wx.Dialog):
    """Find: what to find, how to match it, and which way F3 goes.

    ``on_find_next`` and ``on_find_all`` are the reader's. Each is given the text typed and the choices made; it searches, says why when there is nothing to go to, and returns what to go to, or None. When one returns something, the dialog closes and ``outcome`` holds it."""

    def __init__(
        self,
        parent,
        *,
        query: str,
        history: list[str],
        settings: FindSettings,
        on_find_next: Callable[[str, FindSettings], object],
        on_find_all: Callable[[str, FindSettings], object],
    ):
        super().__init__(parent, title="Find")
        self._on_find_next = on_find_next
        self._on_find_all = on_find_all
        self.outcome = None
        root = wx.BoxSizer(wx.VERTICAL)

        # What to find, with the last ten searches in its list.
        query_row = wx.BoxSizer(wx.HORIZONTAL)
        query_row.Add(wx.StaticText(self, label="Fi&nd what:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.query_box = wx.ComboBox(self, value=query, choices=history, style=wx.CB_DROPDOWN, size=self.FromDIP(wx.Size(260, -1)))
        query_row.Add(self.query_box, 1, wx.EXPAND)
        root.Add(query_row, 0, wx.EXPAND | wx.ALL, 8)

        # How to match: Paperback's three options. Made inside the group's box, so a screen reader names the group as the cursor goes into it.
        options_group = wx.StaticBoxSizer(wx.VERTICAL, self, "Options")
        options_box = options_group.GetStaticBox()
        self.match_case = wx.CheckBox(options_box, label="Match &case")
        self.whole_word = wx.CheckBox(options_box, label="Match &whole word")
        self.regular_expression = wx.CheckBox(options_box, label="Use &regular expressions")
        self.match_case.SetValue(settings.options.match_case)
        self.whole_word.SetValue(settings.options.whole_word)
        self.regular_expression.SetValue(settings.options.regular_expression)
        for check_box in (self.match_case, self.whole_word, self.regular_expression):
            options_group.Add(check_box, 0, wx.ALL, 3)
        root.Add(options_group, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        # Which way F3 goes, and whether it goes round past the ends of the story: Notepad's, which Matt asked for.
        direction_group = wx.StaticBoxSizer(wx.HORIZONTAL, self, "Direction")
        direction_box = direction_group.GetStaticBox()
        self.up = wx.RadioButton(direction_box, label="&Up", style=wx.RB_GROUP)
        self.down = wx.RadioButton(direction_box, label="&Down")
        self.up.SetValue(settings.up)
        self.down.SetValue(not settings.up)
        direction_group.Add(self.up, 0, wx.ALL, 3)
        direction_group.Add(self.down, 0, wx.ALL, 3)
        root.Add(direction_group, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.wrap = wx.CheckBox(self, label="Wra&p around")
        self.wrap.SetValue(settings.wrap)
        root.Add(self.wrap, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        # Find Next is the default, so Enter in the box finds.
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        self.find_next_button = wx.Button(self, label="&Find Next")
        self.find_all_button = wx.Button(self, label="Find &All")
        cancel_button = wx.Button(self, wx.ID_CANCEL, "Cancel")
        for button in (self.find_next_button, self.find_all_button, cancel_button):
            buttons.Add(button, 0, wx.ALL, 4)
        root.Add(buttons, 0, wx.ALIGN_RIGHT | wx.RIGHT | wx.BOTTOM, 4)
        self.find_next_button.SetDefault()
        self.find_next_button.Bind(wx.EVT_BUTTON, lambda event: self._search_with(self._on_find_next))
        self.find_all_button.Bind(wx.EVT_BUTTON, lambda event: self._search_with(self._on_find_all))

        self.SetSizer(root)
        fit_to_contents(self, (420, 300))
        self.CentreOnParent()
        self.query_box.SetFocus()
        self.query_box.SelectAll()

    def chosen_settings(self) -> FindSettings:
        """The choices as they are in the dialog now."""
        options = FindOptions(
            match_case=self.match_case.GetValue(),
            whole_word=self.whole_word.GetValue(),
            regular_expression=self.regular_expression.GetValue(),
        )
        return FindSettings(options=options, up=self.up.GetValue(), wrap=self.wrap.GetValue())

    def _search_with(self, search: Callable[[str, FindSettings], object]) -> None:
        outcome = search(self.query_box.GetValue(), self.chosen_settings())
        if outcome is None:
            # Nothing to go to, and the reader has said why. The dialog stays, as Paperback's does, and the cursor stays where it was; what was typed is selected if the cursor is in the box, so typing again replaces it.
            if wx.Window.FindFocus() is self.query_box:
                self.query_box.SelectAll()
            return
        self.outcome = outcome
        self.EndModal(wx.ID_OK)


class _ResultsList(wx.ListCtrl):
    """Find All's rows, each made only when it is shown: a long story can have tens of thousands of paragraphs with a match, and a list holding the text of every row would take a long time to fill."""

    def __init__(self, parent, label_of: Callable[[int], str]):
        super().__init__(parent, style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.LC_SINGLE_SEL | wx.LC_NO_HEADER)
        self._label_of = label_of
        self.InsertColumn(0, "Results", width=self.FromDIP(560))

    def OnGetItemText(self, item, column):
        return self._label_of(item)


class FindAllDialog(wx.Dialog):
    """Find All: a row for every paragraph with a match, the chapter's heading first, as Paperback's rows start with the page. It starts on the first row after the reading place. Enter, or Go, goes to the row's match; ``chosen`` holds the row."""

    def __init__(self, parent, *, count: int, first_row: int, label_of: Callable[[int], str]):
        super().__init__(parent, title="Find All", style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.chosen: Optional[int] = None
        self._count = count
        self._first_row = max(0, min(first_row, count - 1))
        self._fill_timer = None
        root = wx.BoxSizer(wx.VERTICAL)
        noun = "paragraph" if count == 1 else "paragraphs"
        root.Add(wx.StaticText(self, label=f"&Results: {count} {noun}"), 0, wx.ALL, 8)
        self.results = _ResultsList(self, label_of)
        self.results.SetName("Results")
        root.Add(self.results, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        go_button = wx.Button(self, wx.ID_OK, "&Go")
        cancel_button = wx.Button(self, wx.ID_CANCEL, "Cancel")
        buttons.Add(go_button, 0, wx.ALL, 4)
        buttons.Add(cancel_button, 0, wx.ALL, 4)
        root.Add(buttons, 0, wx.ALIGN_RIGHT | wx.ALL, 4)
        go_button.SetDefault()
        self.Bind(wx.EVT_BUTTON, lambda event: self._go(), id=wx.ID_OK)
        self.results.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda event: self._go())
        self.Bind(wx.EVT_INIT_DIALOG, self._on_init_dialog)
        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)
        self.SetSizer(root)
        fit_to_contents(self, (600, 420))
        self.CentreOnParent()

    def _on_init_dialog(self, event) -> None:
        event.Skip()
        self.results.SetFocus()
        self._fill_timer = wx.CallLater(FILL_DELAY_MS, self.fill)

    def fill(self) -> None:
        """Put the rows in, with the cursor on the row after the reading place."""
        if not self:
            return
        self.results.SetItemCount(self._count)
        if self._count:
            self.results.Select(self._first_row)
            self.results.Focus(self._first_row)
            self.results.EnsureVisible(self._first_row)
        self.results.SetFocus()

    def _go(self) -> None:
        row = self.results.GetFirstSelected()
        if row < 0:
            # Not filled yet, or nothing chosen: nowhere to go.
            return
        self.chosen = row
        self.EndModal(wx.ID_OK)

    def _on_destroy(self, event) -> None:
        if event.GetEventObject() is self and self._fill_timer is not None:
            self._fill_timer.Stop()
        event.Skip()
