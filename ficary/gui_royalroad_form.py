"""Royal Road's part of the search form: its Browse and Genre boxes, and what choosing a list switches off.

Royal Road finds stories two ways. Its search takes a title and every filter. Its lists (Trending, Best Rated, Rising Stars and the rest) take one genre and nothing else, and can't be searched by title. The form used to offer the lists as one filter among the others and send everything either way, so a list came back looking as if the tags and the status had counted, and a title typed with a list chosen quietly put the form back to the search (2026-12-05: "there doesn't seem to be an easy way to search rr by category or trending or whatever").

Here the Browse box decides which of the two the form is. While it is on a list, everything a list takes no notice of is switched off, its label with it, and left out of the search. A line under the box says which it is, and one spoken sentence says so when it changes, because a box that has been switched off is one the Tab key no longer stops at, which a screen reader gives no other sign of.
"""

from __future__ import annotations

import re
import sys

import wx

from .gui_ffn_browse import saved_section
from .gui_help import set_help
from .gui_layout import WrappingText

# What the Genre box shows when no genre is asked for.
ANY_GENRE = "any"

# The keys of the boxes a list takes no notice of. Browse and Genre are the two it uses.
CHOICES_A_LIST_SWITCHES_OFF = ("status", "type", "order_by")
TEXT_BOXES_A_LIST_SWITCHES_OFF = ("min_words", "max_words", "min_rating", "tags_picked", "warnings")

BROWSE_HELP = (
    "All stories searches Royal Road by title and by the filters below. The rest are Royal Road's own lists, "
    "such as Trending and Best Rated: a list can be narrowed by Genre and by nothing else. Enter searches."
)
GENRE_HELP = "One genre to narrow the list or the search to. Enter searches."

# Said once when the Browse box moves between the search and a list. Moving from one list to another says nothing more than the list's name, which the box says itself.
SAID_WHEN_A_LIST_IS_CHOSEN = "A list takes a genre and nothing else. The query and the other filters are off."
SAID_WHEN_THE_SEARCH_IS_CHOSEN = "Searching all stories. The query and every filter are on."

# The line under the Browse box.
LINE_FOR_THE_SEARCH = "Searching all stories. The query and every filter apply."
LINE_FOR_A_LIST = "The {name} list. Only Genre applies: the query and the other filters are off."

# Windows' message asking a drop-down box whether its list is open.
CB_GETDROPPEDSTATE = 0x0157


def _pieces(text) -> list[str]:
    """The entries of a box that holds a comma (or semicolon) separated list, blanks left out."""
    pieces = []
    for piece in re.split(r"[,;]", text if isinstance(text, str) else ""):
        piece = piece.strip()
        if piece:
            pieces.append(piece)
    return pieces


def _todays_name(value, names, earlier_names) -> str | None:
    """Which of ``names`` an earlier version meant by ``value``, whatever its capitals, or None when it is none of them."""
    if not isinstance(value, str):
        return None
    wanted = value.strip().lower()
    for earlier_name, name in earlier_names.items():
        if earlier_name.lower() == wanted:
            wanted = name.lower()
            break
    for name in names:
        if name.lower() == wanted:
            return name
    return None


def _without_repeats(entries: list[str]) -> list[str]:
    """``entries`` in order, each once, whatever its capitals."""
    kept = []
    seen = set()
    for entry in entries:
        if entry.lower() not in seen:
            seen.add(entry.lower())
            kept.append(entry)
    return kept


def _whole_number(text) -> int | None:
    """The whole number a saved box holds, or None when it holds none.

    Read with the search's own reading of the box (``search._rr_positive_int``), so the two cannot disagree. They did: "+100" is a number to the search and was none here, so a bound saved that way was dropped, and a superscript two is a digit to ``str.isdigit`` and no number to ``int``, so it was let through and then raised, while the form was being built."""
    from .search import _rr_positive_int

    try:
        return _rr_positive_int(text, "a saved bound")
    except ValueError:
        return None


def saved_state_as_this_version_reads_it(state: dict) -> dict:
    """A copy of Royal Road's saved search settings, with what an earlier version saved turned into what this form has.

    The form's boxes changed on 2026-12-05, and the settings are saved under the boxes' names and values:

    - The lists go by Royal Road's own names now ("active popular" is Ongoing Fictions). The monthly list is gone from the site, and becomes the weekly one, the nearest it has.
    - The status "complete" was there twice, as "completed" too. It is "completed".
    - The Genres box, which held several, is a Genre box that holds one, the only kind of narrowing a list takes. The first genre saved goes to it and any others join the tags, where the search counts a genre the same as a tag.
    - Tags and warnings Royal Road has renamed take their new names, so the pickers show them ticked.
    - The Min pages and Max pages boxes are gone. Royal Road counts in pages either way, and the search turns the Min and Max words boxes into pages itself, so a bound saved in pages becomes the same bound in words (the tighter of the two when both were filled in).
    """
    from .royalroad import RR_WORDS_PER_PAGE
    from .search import (
        RR_GENRES, RR_LIST_OLD_NAMES, RR_LISTS, RR_LISTS_NO_LONGER_THERE, RR_STATUS,
        RR_STATUS_OTHER_NAMES, RR_TAG_OLD_NAMES, RR_TAGS, RR_WARNING_OLD_NAMES, RR_WARNINGS,
    )

    filters = dict(saved_section(state, "filters"))
    text = dict(saved_section(state, "text"))

    # The list, under the name it has now.
    if "list" in filters:
        every_earlier_list_name = {**RR_LIST_OLD_NAMES, **RR_LISTS_NO_LONGER_THERE}
        list_name = _todays_name(filters["list"], RR_LISTS, every_earlier_list_name)
        if list_name is None:
            del filters["list"]
        else:
            filters["list"] = list_name

    # The status.
    if "status" in filters:
        status = _todays_name(filters["status"], RR_STATUS, RR_STATUS_OTHER_NAMES)
        if status is None:
            del filters["status"]
        else:
            filters["status"] = status

    # The genres an earlier version kept as a list: the first to the Genre box, the rest to the tags. (Settings this version saved have no such list, and their Genre box is left as it is.)
    from_the_genres_box = []
    for entry in _pieces(text.pop("genres", "")):
        genre = _todays_name(entry, RR_GENRES, {})
        if genre is not None and "genre" not in filters:
            filters["genre"] = genre
        else:
            from_the_genres_box.append(genre or entry)

    # The tags and the warnings, under the names they have now. Nothing that was typed in either box is taken out: only a second copy of the same entry is.
    for key, names, earlier_names, joining in (
        ("tags_picked", RR_TAGS, RR_TAG_OLD_NAMES, from_the_genres_box),
        ("warnings", RR_WARNINGS, RR_WARNING_OLD_NAMES, []),
    ):
        if key not in text and not joining:
            continue
        entries = [_todays_name(entry, names, earlier_names) or entry for entry in _pieces(text.get(key, ""))]
        text[key] = ", ".join(_without_repeats(entries + joining))

    # A bound in pages, as the same bound in words.
    fewest_pages = _whole_number(text.pop("min_pages", ""))
    most_pages = _whole_number(text.pop("max_pages", ""))
    if fewest_pages is not None:
        fewest_words = fewest_pages * RR_WORDS_PER_PAGE
        saved_fewest_words = _whole_number(text.get("min_words", ""))
        if saved_fewest_words is None or fewest_words > saved_fewest_words:
            text["min_words"] = str(fewest_words)
    if most_pages is not None:
        most_words = most_pages * RR_WORDS_PER_PAGE
        saved_most_words = _whole_number(text.get("max_words", ""))
        if saved_most_words is None or most_words < saved_most_words:
            text["max_words"] = str(most_words)

    brought_up_to_date = dict(state)
    brought_up_to_date["filters"] = filters
    brought_up_to_date["text"] = text
    return brought_up_to_date


def entries_the_picker_cannot_show(entries: list[str], options: list[str]) -> list[str]:
    """Those of a box's ``entries`` that are not among a picker's ``options``, whatever their capitals: a genre typed among the tags, or a tag Royal Road has added since this list of them was made.

    The picker ticks the entries it knows and hands back what is ticked, so anything else in the box was dropped the first time the picker was opened and closed with OK, without a word."""
    known = {option.lower() for option in options}
    return [entry for entry in entries if entry.lower() not in known]


def _its_list_is_open(choice) -> bool:
    """Whether a drop-down box has its list open, on Windows. There, Enter with the list open picks from it, and the box must be left to do that. Elsewhere an open list takes the keys itself, so the question never comes up."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    # A handle of its own on the library, so setting the types here changes them for nobody else.
    user32 = ctypes.WinDLL("user32")
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.restype = ctypes.c_ssize_t
    return bool(user32.SendMessageW(choice.GetHandle(), CB_GETDROPPEDSTATE, 0, 0))


class RoyalRoadFormMixin:
    def _build_rr_browse_row(self, panel, sizer, pad):
        """The Browse and Genre boxes and the line under them, which go straight after the query box and its Search button.

        After, not before: the cursor arrives in the query box, as on every site, and Tab from there goes forward. A row above the query box would sit behind the cursor, where Tab never meets it."""
        from .search import RR_GENRES, RR_LISTS

        row = wx.BoxSizer(wx.HORIZONTAL)
        browse_label = wx.StaticText(panel, label="&Browse:")
        row.Add(browse_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        browse = wx.Choice(panel, choices=list(RR_LISTS))
        browse.SetSelection(0)
        browse.SetName("Browse")
        set_help(browse, BROWSE_HELP)
        row.Add(browse, 0, wx.RIGHT, 12)

        genre_label = wx.StaticText(panel, label="&Genre:")
        row.Add(genre_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        genre = wx.Choice(panel, choices=[ANY_GENRE] + list(RR_GENRES))
        genre.SetSelection(0)
        genre.SetName("Genre")
        set_help(genre, GENRE_HELP)
        row.Add(genre, 0)
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, pad)

        self.rr_mode_line = WrappingText(panel, label=LINE_FOR_THE_SEARCH)
        self.rr_mode_line.SetName("What the Royal Road form is set to")
        sizer.Add(self.rr_mode_line, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, pad)

        # Kept with the form's other boxes, so they are saved, restored and sent as those are.
        self.filter_ctrls["list"] = browse
        self.filter_ctrls["genre"] = genre
        self.label_ctrls["list"] = browse_label
        self.label_ctrls["genre"] = genre_label
        self._rr_was_a_list = False

        browse.Bind(wx.EVT_CHOICE, self._on_rr_browse)
        for choice in (browse, genre):
            choice.Bind(wx.EVT_CHAR_HOOK, self._on_rr_key_in_a_choice)

    def _rr_list_chosen(self) -> bool:
        """Whether the Browse box is on one of Royal Road's lists. Its first entry is the search."""
        return self.filter_ctrls["list"].GetSelection() > 0

    def _refresh_rr_controls(self) -> None:
        """Switch on or off what the Browse box's choice does and doesn't use, and say which in the line under it."""
        searching = not self._rr_list_chosen()
        # A label is switched off with its box. On Windows a label's Alt letter moves the cursor to whatever comes after the label, and with only the box switched off that is the next box along.
        self.query_label.Enable(searching)
        self._set_enabled(self.query_ctrl, searching)
        for key in CHOICES_A_LIST_SWITCHES_OFF:
            self.label_ctrls[key].Enable(searching)
            self._set_enabled(self.filter_ctrls[key], searching)
        for key in TEXT_BOXES_A_LIST_SWITCHES_OFF:
            self.label_ctrls[key].Enable(searching)
            self._set_enabled(self.text_ctrls[key], searching)
            picker = self.picker_buttons.get(key)
            if picker is not None:
                self._set_enabled(picker, searching)
        if searching:
            line = LINE_FOR_THE_SEARCH
        else:
            line = LINE_FOR_A_LIST.format(name=self.filter_ctrls["list"].GetStringSelection())
        self.rr_mode_line.SetLabel(line)
        self._rr_was_a_list = not searching

    def _on_rr_browse(self, event):
        """The Browse box changed: switch the other boxes to suit, and say so when it has moved between the search and a list."""
        was_a_list = self._rr_was_a_list
        self._refresh_rr_controls()
        # The line under the box can take another line of the window now.
        self.Layout()
        self.FitInside()
        is_a_list = self._rr_list_chosen()
        if is_a_list != was_a_list:
            self._reply(SAID_WHEN_A_LIST_IS_CHOSEN if is_a_list else SAID_WHEN_THE_SEARCH_IS_CHOSEN)
        event.Skip()

    def _on_rr_key_in_a_choice(self, event):
        """Enter in the Browse or Genre box searches, as it does in the query box. With a list chosen the query box is switched off, and without this there was no Enter to press."""
        is_enter = event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER)
        if not is_enter or event.HasAnyModifiers() or _its_list_is_open(event.GetEventObject()):
            event.Skip()
            return
        self._on_search()
