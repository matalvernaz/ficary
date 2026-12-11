"""The reader's Find on the Reader tab of the real main window: Ctrl+F's dialog, F3 and Shift+F3 after it, and Find All's list.

Matt, 2026-12-09: "In ficary, there is no find in the reader at all. Remember when I said to model the reader after paperback". It is Paperback's Find, through the whole story, with the Direction and Wrap around of Notepad's, which he asked for. ficary/reader/find.py does the searching, and tests/test_reader_find.py tests that without windows. Here the dialogs open as they do in Ficary, modal, and are answered from inside their own wait, as a person answers them. tests/test_reader_keys_on_windows.py presses the keys for real on the Windows runner, where the text box counts an emoji as two positions; these run there too.
"""

from __future__ import annotations

import os
import time
from types import SimpleNamespace

import pytest

wx = pytest.importorskip("wx")

if not os.environ.get("DISPLAY"):
    pytest.skip("builds real windows (run under xvfb-run -a)", allow_module_level=True)

from ficary.find_settings import FindSettings, load_find_history, load_find_settings, remember_search  # noqa: E402
from ficary.reader.find_dialog import FindAllDialog, FindDialog  # noqa: E402
from ficary.text_find import LONGEST_SEARCH, FindOptions  # noqa: E402

from .test_reader_continuous import EMOJI, a_story, fifty_thousand, recorded_voice, start_the_voice  # noqa: E402,F401
from .test_reader_tab import choose, cursor_on, main, showing  # noqa: E402,F401

DRAGONS = {
    1: "A dragon slept under the hill.\n\nNobody woke it.",
    2: "The second dragon was awake.\n\nIt was hungry.",
    3: "No dragons here, only sheep.",
    4: "The last dragon flew away.",
}


def dragons(number):
    return DRAGONS[number]


def open_dragons(main, *, key):
    """The four chapters above, open on the Reader tab with the caret at the start."""
    main._show_reader(a_story(4, dragons, key=key))
    reader = main.reader_panel
    reader.text.SetInsertionPoint(0)
    return reader


def answer(monkeypatch, dialog_class, *answers, after_ms=100):
    """Answer the ``dialog_class`` windows shown from now on, one of ``answers`` each, in order, from inside the window's own wait, as a person would: each is called with the window ``after_ms`` after it shows. A window an answer leaves open is cancelled, and so is one with no answer left, so no test waits on a window nobody answers. An answer that fails fails the test. Returns the windows shown."""
    real_show_modal = dialog_class.ShowModal
    waiting = list(answers)
    shown = []

    def show_modal(dialog):
        answer_it = waiting.pop(0) if waiting else None
        shown.append(dialog)
        failed = []

        def act():
            try:
                if answer_it is not None and dialog:
                    answer_it(dialog)
            except BaseException as error:  # noqa: BLE001 - raised again once the window's wait is over, so the test fails
                failed.append(error)
            finally:
                # Only a window still showing. On Windows a window stays modal until its wait is over, after EndModal has hidden it, and a second EndModal there would replace the answer's own (Go's OK with Cancel).
                if dialog and dialog.IsModal() and dialog.IsShown():
                    dialog.EndModal(wx.ID_CANCEL)

        wx.CallLater(after_ms, act)
        result = real_show_modal(dialog)
        if failed:
            raise failed[0]
        return result

    monkeypatch.setattr(dialog_class, "ShowModal", show_modal)
    return shown


def click(button):
    """Press ``button``, as Space or Enter on it does."""
    event = wx.CommandEvent(wx.wxEVT_BUTTON, button.GetId())
    event.SetEventObject(button)
    button.GetEventHandler().ProcessEvent(event)


def find_next_for(query, **choices):
    """An answer for the Find dialog: type ``query``, make ``choices`` (match_case, whole_word, regular_expression and wrap, True or False, and up, True for Up and False for Down), and press Find Next."""
    def answer_it(dialog):
        dialog.query_box.SetValue(query)
        for name, value in choices.items():
            if name == "up":
                (dialog.up if value else dialog.down).SetValue(True)
            else:
                getattr(dialog, name).SetValue(value)
        click(dialog.find_next_button)
    return answer_it


def span_of(reader, chapter, word, nth=0):
    """Where ``word`` is in the text box: its first in chapter ``chapter``'s text, or the ``nth`` after that."""
    body = reader.loaded.block(chapter).body
    index = -1
    for _ in range(nth + 1):
        index = body.index(word, index + 1)
    return reader.loaded.body_position(chapter, index), reader.loaded.body_position(chapter, index + len(word))


def find(main):
    choose(main, main.story_menu_items["find"])


def find_next(main):
    choose(main, main.story_menu_items["find_next"])


def find_previous(main):
    choose(main, main.story_menu_items["find_previous"])


# ── Find ─────────────────────────────────────────────────────────


def test_find_next_selects_the_match_says_its_paragraph_and_moves_the_reading_place_there(main, monkeypatch):
    reader = open_dragons(main, key="find:first")
    reader.text.SetInsertionPoint(reader.loaded.position_of(2, 0))
    answer(monkeypatch, FindDialog, find_next_for("DRAGON"))
    find(main)
    start, end = span_of(reader, 2, "dragon")
    assert reader.text.GetSelection() == (start, end)
    assert reader.text.GetRange(start, end) == "dragon"
    assert main.heard[-1] == "The second dragon was awake."
    assert cursor_on(reader.text)
    assert tuple(reader._state.load_position("find:first")) == reader.loaded.locate(start)


def test_find_next_with_a_match_selected_finds_the_next_one(main, monkeypatch):
    """As after F3. On Linux the dialog's box takes the selection from the story's text as it selects what is in it (X has one selection at a time), which left the caret at the match's start, and Find Next found the same match again (found 2026-12-09)."""
    reader = open_dragons(main, key="find:on-a-match")
    reader.text.SetSelection(*span_of(reader, 2, "dragon"))
    seen = {}

    def answer_it(dialog):
        seen["filled in"] = dialog.query_box.GetValue()
        click(dialog.find_next_button)

    answer(monkeypatch, FindDialog, answer_it)
    find(main)
    assert seen["filled in"] == "dragon"
    found = span_of(reader, 3, "dragon")
    assert reader.text.GetSelection() == found
    assert tuple(reader._state.load_position("find:on-a-match")) == reader.loaded.locate(found[0])


def test_find_next_from_a_match_to_the_one_straight_after_it_saves_that_as_the_reading_place(main, monkeypatch):
    # The match gone to starts where the one selected ends, where the Find dialog's box leaves the caret on Linux.
    main._show_reader(a_story(1, lambda number: "She laughed, hahaha, and went.", key="find:straight-after"))
    reader = main.reader_panel
    first = span_of(reader, 1, "ha")
    reader.text.SetSelection(*first)
    answer(monkeypatch, FindDialog, find_next_for("ha"))
    find(main)
    second = span_of(reader, 1, "ha", nth=1)
    assert second[0] == first[1]
    assert reader.text.GetSelection() == second
    assert tuple(reader._state.load_position("find:straight-after")) == reader.loaded.locate(second[0])


def test_find_cancelled_leaves_what_was_selected_and_f3_goes_on_from_it(main, monkeypatch):
    reader = open_dragons(main, key="find:cancelled")
    answer(monkeypatch, FindDialog, find_next_for("dragon"), lambda dialog: None)
    find(main)
    assert reader.text.GetSelection() == span_of(reader, 1, "dragon")
    find(main)
    assert reader.text.GetSelection() == span_of(reader, 1, "dragon")
    find_next(main)
    assert reader.text.GetSelection() == span_of(reader, 2, "dragon")


def test_find_cancelled_leaves_a_caret_on_the_blank_line_between_two_chapters_there(main, monkeypatch):
    reader = open_dragons(main, key="find:blank-line")
    blank_line = reader.loaded.block(1).end + 1
    assert reader.text.GetRange(blank_line - 1, blank_line + 1) == "\n\n"
    reader.text.SetInsertionPoint(blank_line)
    answer(monkeypatch, FindDialog)
    find(main)
    assert reader.text.GetSelection() == (blank_line, blank_line)


def test_find_cancelled_gives_back_a_selection_that_ends_on_the_blank_line_between_two_chapters_whole(main, monkeypatch):
    reader = open_dragons(main, key="find:to-blank-line")
    # Something in the Find dialog's box to select, so on Linux it takes the selection from the story's text (what is selected here is two lines, so it isn't put in the box).
    remember_search(reader.prefs, "dragon")
    start, _ = span_of(reader, 1, "Nobody")
    blank_line = reader.loaded.block(1).end + 1
    reader.text.SetSelection(start, blank_line)
    answer(monkeypatch, FindDialog)
    find(main)
    assert reader.text.GetSelection() == (start, blank_line)


def follow_timer_tick(reader):
    """What the reader's follow timer does every 0.4 seconds, done now, with the reading place due to be saved."""
    reader._last_pos_save = float("-inf")
    reader._on_follow_timer(SimpleNamespace(GetTimer=lambda: reader._follow_timer))


def test_the_reading_place_stays_where_it_was_while_the_find_windows_are_open_and_after(main, monkeypatch):
    # On Linux the Find dialog's box takes the selection from the story's text, and leaves the caret where the selection began; after Ctrl+A that is the start of what is loaded, not where the reader is.
    reader = open_dragons(main, key="find:reading-place")
    remember_search(reader.prefs, "dragon")
    reader.text.SetInsertionPoint(reader.loaded.position_of(2, 0))
    follow_timer_tick(reader)
    here = reader._place_now()
    assert here == (2, 0)
    reader.text.SelectAll()
    # As it is, not (0, GetLastPosition()): on Windows the rich text box's Ctrl+A takes in the paragraph mark it always ends with, one position past the last.
    selected = reader.text.GetSelection()
    while_open = []

    def tick_and_look(dialog):
        follow_timer_tick(reader)
        while_open.append(reader._place_now())

    answer(monkeypatch, FindDialog, tick_and_look, find_all_for("dragon"))
    shown = answer(monkeypatch, FindAllDialog, tick_and_look)
    # Cancelled from the Find dialog, then from Find All's list.
    find(main)
    find(main)
    assert len(shown) == 1
    assert while_open == [here, here]
    assert reader._place_now() == here
    assert tuple(reader._state.load_position("find:reading-place")) == here
    assert reader.text.GetSelection() == selected


def test_with_nothing_selected_the_reading_place_while_find_is_open_is_the_caret(main, monkeypatch):
    reader = open_dragons(main, key="find:caret-place")
    # Moved just before Ctrl+F, before the follow timer has looked.
    reader.text.SetInsertionPoint(reader.loaded.position_of(2, 0))
    seen = {}

    def tick_and_look(dialog):
        follow_timer_tick(reader)
        seen.update(selecting=reader._selecting(), place=reader._place_now())

    answer(monkeypatch, FindDialog, tick_and_look)
    find(main)
    assert seen == {"selecting": False, "place": (2, 0)}
    assert tuple(reader._state.load_position("find:caret-place")) == (2, 0)


def test_find_goes_to_a_match_in_a_chapter_not_loaded_yet(main, monkeypatch):
    main._show_reader(a_story(40, fifty_thousand, key="find:far"))
    reader = main.reader_panel
    assert 35 not in reader.loaded
    answer(monkeypatch, FindDialog, find_next_for("part 35 begins"))
    find(main)
    start, end = span_of(reader, 35, "Part 35 begins")
    assert reader.text.GetSelection() == (start, end)
    assert main.heard[-1] == "Part 35 begins."
    assert tuple(reader._state.load_position("find:far")) == reader.loaded.locate(start)


def test_a_search_that_finds_nothing_says_so_and_leaves_the_dialog_open_with_what_was_typed(main, monkeypatch):
    reader = open_dragons(main, key="find:nothing")
    seen = {}

    def answer_it(dialog):
        dialog.query_box.SetValue("unicorn")
        click(dialog.find_next_button)
        seen.update(open=dialog.IsModal(), typed=dialog.query_box.GetValue(), said=main.said[-1])

    answer(monkeypatch, FindDialog, answer_it)
    caret = reader.text.GetInsertionPoint()
    find(main)
    assert seen == {"open": True, "typed": "unicorn", "said": "Not found."}
    assert reader.text.GetSelection() == (caret, caret)


def test_a_broken_regular_expression_says_what_is_wrong_with_it(main, monkeypatch):
    open_dragons(main, key="find:broken")
    seen = {}

    def answer_it(dialog):
        dialog.regular_expression.SetValue(True)
        dialog.query_box.SetValue("dragon(")
        click(dialog.find_next_button)
        seen.update(open=dialog.IsModal(), said=main.said[-1])

    answer(monkeypatch, FindDialog, answer_it)
    find(main)
    assert seen["open"]
    assert seen["said"].startswith("That isn't a regular expression Ficary can search with: ")


def test_find_next_with_nothing_typed_asks_for_something(main, monkeypatch):
    open_dragons(main, key="find:empty")
    seen = {}

    def answer_it(dialog):
        dialog.query_box.SetValue("  ")
        click(dialog.find_next_button)
        seen.update(open=dialog.IsModal(), said=main.said[-1])

    answer(monkeypatch, FindDialog, answer_it)
    find(main)
    assert seen == {"open": True, "said": "Type what to find first."}
    assert main.current_search is None


@pytest.mark.parametrize("button", ["find_next_button", "find_all_button"])
def test_a_search_longer_than_find_takes_is_refused_before_anything_is_kept(main, monkeypatch, button):
    reader = open_dragons(main, key=f"find:too-long:{button}")
    before = {}
    seen = {}

    def note_what_the_first_search_kept(dialog):
        before.update(search=main.current_search, history=load_find_history(reader.prefs), settings=load_find_settings(reader.prefs))

    def refused(dialog):
        note_what_the_first_search_kept(dialog)
        # A choice changed too, which a search that was made would save.
        dialog.match_case.SetValue(True)
        dialog.query_box.SetValue("a" * (LONGEST_SEARCH + 1))
        click(getattr(dialog, button))
        seen.update(
            open=dialog.IsModal(), said=main.said[-1],
            search=main.current_search, history=load_find_history(reader.prefs), settings=load_find_settings(reader.prefs),
        )

    answer(monkeypatch, FindDialog, find_next_for("dragon"), refused)
    find(main)
    find(main)
    assert before["history"] == ["dragon"]
    assert before["search"] is not None and before["search"].query == "dragon"
    assert seen == {
        "open": True,
        "said": f"That search is {LONGEST_SEARCH + 1:,} characters long, and Find takes up to {LONGEST_SEARCH:,}.",
        "search": before["search"],
        "history": ["dragon"],
        "settings": before["settings"],
    }
    # Closed with Cancel, the dialog's choices are kept, as they always are (Paperback's way); the history and F3's search stay as they were.
    assert main.current_search == before["search"]
    assert load_find_history(reader.prefs) == ["dragon"]
    assert load_find_settings(reader.prefs).options.match_case


def test_find_chosen_from_another_tab_shows_the_reader_tab_first(main, monkeypatch):
    reader = open_dragons(main, key="find:from-library")
    reader.text.SetInsertionPoint(reader.loaded.position_of(3, 0))
    main._select_tab(main.library_panel)
    seen = {}

    def answer_it(dialog):
        seen["tab"] = showing(main)
        find_next_for("dragon")(dialog)

    answer(monkeypatch, FindDialog, answer_it)
    find(main)
    assert seen["tab"] == "Reader"
    assert reader.text.GetSelection() == span_of(reader, 3, "dragon")


def test_the_dialogs_choices_are_kept_when_it_is_cancelled_and_it_opens_with_them(main, monkeypatch):
    reader = open_dragons(main, key="find:choices")
    seen = {}

    def choose_then_cancel(dialog):
        seen["at first"] = dialog.chosen_settings()
        dialog.match_case.SetValue(True)
        dialog.whole_word.SetValue(True)
        dialog.up.SetValue(True)
        dialog.wrap.SetValue(False)

    def look(dialog):
        seen["next time"] = dialog.chosen_settings()

    answer(monkeypatch, FindDialog, choose_then_cancel, look)
    find(main)
    find(main)
    chosen = FindSettings(options=FindOptions(match_case=True, whole_word=True), up=True, wrap=False)
    # Down and Wrap around, until something else is chosen.
    assert seen["at first"] == FindSettings()
    assert load_find_settings(reader.prefs) == chosen
    assert seen["next time"] == chosen
    assert main.current_search is None


def test_find_starts_with_a_short_selection_else_the_last_search_else_the_last_in_the_history(main, monkeypatch):
    reader = open_dragons(main, key="find:filled-in")
    remember_search(reader.prefs, "from an earlier day")
    filled = []

    def note(dialog):
        filled.append((dialog.query_box.GetValue(), list(dialog.query_box.GetStrings())))

    answer(monkeypatch, FindDialog, note, find_next_for("hungry"), note, note, note)
    find(main)
    find(main)
    reader.text.SetInsertionPoint(0)
    find(main)
    reader.text.SetSelection(*span_of(reader, 3, "sheep"))
    find(main)
    # Over two lines: not something to find.
    start = reader.loaded.body_position(1, 0)
    reader.text.SetSelection(start, reader.loaded.body_position(1, DRAGONS[1].index("Nobody") + 6))
    find(main)
    history = ["hungry", "from an earlier day"]
    assert filled == [
        ("from an earlier day", ["from an earlier day"]),
        ("hungry", history),
        ("sheep", history),
        ("hungry", history),
    ]


def test_only_a_selection_of_at_most_a_hundred_characters_fills_in_find(main, monkeypatch):
    main._show_reader(a_story(1, lambda number: "x" * 150, key="find:long-selection"))
    reader = main.reader_panel
    filled = []
    answer(monkeypatch, FindDialog, *[lambda dialog: filled.append(dialog.query_box.GetValue())] * 2)
    start = reader.loaded.body_position(1, 0)
    reader.text.SetSelection(start, reader.loaded.body_position(1, 100))
    find(main)
    reader.text.SetSelection(start, reader.loaded.body_position(1, 101))
    find(main)
    assert filled == ["x" * 100, ""]


# ── F3 and Shift+F3 ──────────────────────────────────────────────


def test_f3_finds_the_next_match_down_and_shift_f3_the_one_before(main, monkeypatch):
    reader = open_dragons(main, key="find:again")
    answer(monkeypatch, FindDialog, find_next_for("dragon"))
    find(main)
    assert reader.text.GetSelection() == span_of(reader, 1, "dragon")
    find_next(main)
    assert reader.text.GetSelection() == span_of(reader, 2, "dragon")
    find_next(main)
    # Inside "dragons": Match whole word is off.
    assert reader.text.GetSelection() == span_of(reader, 3, "dragon")
    assert main.heard[-1] == "No dragons here, only sheep."
    find_previous(main)
    assert reader.text.GetSelection() == span_of(reader, 2, "dragon")
    assert main.heard[-1] == "The second dragon was awake."


def test_f3_searches_with_the_options_as_the_dialog_last_had_them(main, monkeypatch):
    """As Paperback's F3 does: an option ticked in the Find dialog and then cancelled counts too."""
    reader = open_dragons(main, key="find:options-for-f3")
    answer(monkeypatch, FindDialog, find_next_for("DRAGON"), lambda dialog: dialog.match_case.SetValue(True))
    find(main)
    assert reader.text.GetSelection() == span_of(reader, 1, "dragon")
    find(main)
    find_next(main)
    # Matching case, nothing in the story is "DRAGON".
    assert main.said[-1] == "Not found."
    assert reader.text.GetSelection() == span_of(reader, 1, "dragon")


def test_with_up_chosen_f3_goes_up_and_shift_f3_down(main, monkeypatch):
    reader = open_dragons(main, key="find:up")
    reader.text.SetInsertionPoint(reader.loaded.position_of(3, 0))
    answer(monkeypatch, FindDialog, find_next_for("dragon", up=True))
    find(main)
    assert reader.text.GetSelection() == span_of(reader, 2, "dragon")
    find_next(main)
    assert reader.text.GetSelection() == span_of(reader, 1, "dragon")
    find_previous(main)
    assert reader.text.GetSelection() == span_of(reader, 2, "dragon")


def test_match_whole_word_passes_over_the_word_inside_another(main, monkeypatch):
    reader = open_dragons(main, key="find:whole-word")
    reader.text.SetInsertionPoint(reader.loaded.position_of(2, 0))
    answer(monkeypatch, FindDialog, find_next_for("dragon", whole_word=True))
    find(main)
    assert reader.text.GetSelection() == span_of(reader, 2, "dragon")
    find_next(main)
    assert reader.text.GetSelection() == span_of(reader, 4, "dragon")


def test_past_the_last_match_f3_goes_round_to_the_first_and_says_so(main, monkeypatch):
    reader = open_dragons(main, key="find:wrap")
    reader.text.SetInsertionPoint(reader.loaded.position_of(4, 0))
    answer(monkeypatch, FindDialog, find_next_for("dragon"))
    find(main)
    assert reader.text.GetSelection() == span_of(reader, 4, "dragon")
    assert main.heard[-1] == "The last dragon flew away."
    find_next(main)
    assert reader.text.GetSelection() == span_of(reader, 1, "dragon")
    assert main.heard[-1] == "No more results. Wrapping search. A dragon slept under the hill."
    find_previous(main)
    assert reader.text.GetSelection() == span_of(reader, 4, "dragon")
    assert main.heard[-1] == "No more results. Wrapping search. The last dragon flew away."


def test_with_wrap_around_off_f3_stops_at_the_last_match_and_says_there_are_no_more(main, monkeypatch):
    reader = open_dragons(main, key="find:no-wrap")
    reader.text.SetInsertionPoint(reader.loaded.position_of(4, 0))
    answer(monkeypatch, FindDialog, find_next_for("dragon", wrap=False))
    find(main)
    last = span_of(reader, 4, "dragon")
    assert reader.text.GetSelection() == last
    find_next(main)
    assert main.said[-1] == "No more matches."
    assert reader.text.GetSelection() == last
    find_previous(main)
    assert reader.text.GetSelection() == span_of(reader, 3, "dragon")


def test_find_next_in_the_dialog_with_wrap_around_off_says_there_are_no_more_and_stays_open(main, monkeypatch):
    reader = open_dragons(main, key="find:dialog-no-wrap")
    reader.text.SetInsertionPoint(reader.loaded.end)
    seen = {}

    def answer_it(dialog):
        find_next_for("dragon", wrap=False)(dialog)
        seen.update(open=dialog.IsModal(), said=main.said[-1])

    answer(monkeypatch, FindDialog, answer_it)
    find(main)
    assert seen == {"open": True, "said": "No more matches."}
    assert reader.text.GetSelection() == (reader.loaded.end, reader.loaded.end)


def test_f3_in_a_story_with_no_match_says_not_found(main, monkeypatch):
    reader = open_dragons(main, key="find:none-here")
    answer(monkeypatch, FindDialog, find_next_for("dragon"))
    find(main)
    main._show_reader(a_story(3, lambda number: "Only sheep.", key="find:sheep"))
    reader = main.reader_panel
    caret = reader.text.GetInsertionPoint()
    find_next(main)
    assert main.said[-1] == "Not found."
    assert reader.text.GetSelection() == (caret, caret)


def test_the_last_search_carries_on_into_the_next_story_opened(main, monkeypatch):
    open_dragons(main, key="find:first-story")
    answer(monkeypatch, FindDialog, find_next_for("hungry"))
    find(main)
    reader = open_dragons(main, key="find:second-story")
    find_next(main)
    assert reader.text.GetSelection() == span_of(reader, 2, "hungry")


def test_f3_before_anything_is_searched_for_opens_find(main, monkeypatch):
    open_dragons(main, key="find:f3-first")
    shown = answer(monkeypatch, FindDialog)
    find_next(main)
    assert len(shown) == 1


def test_f3_before_anything_is_searched_for_finds_a_short_selection_again(main, monkeypatch):
    reader = open_dragons(main, key="find:f3-selection")
    shown = answer(monkeypatch, FindDialog)
    reader.text.SetSelection(*span_of(reader, 1, "dragon"))
    find_next(main)
    assert shown == []
    assert reader.text.GetSelection() == span_of(reader, 2, "dragon")
    assert main.current_search.query == "dragon"
    assert load_find_history(reader.prefs) == ["dragon"]


def test_find_starts_where_the_app_voice_has_got_to_and_stops_it(main, monkeypatch, recorded_voice):
    reader = open_dragons(main, key="find:voice")
    reader.text.SetInsertionPoint(reader.loaded.position_of(2, 0))
    start_the_voice(reader)
    # The voice has read on past chapter 2's dragon; the caret is still where Play was pressed.
    past = reader.loaded.block(2).body.index("awake")
    reader._highlight_chunk(SimpleNamespace(start=past, end=past + 5, index=0), reader._playback_gen)
    answer(monkeypatch, FindDialog, find_next_for("dragon"))
    find(main)
    assert reader.text.GetSelection() == span_of(reader, 3, "dragon")
    assert reader._live is None


def the_chapter_ends(reader):
    """The app voice finishing the chapter it is reading, as it tells the reader."""
    reader._on_tts_complete(0, reader._playback_gen)


def test_find_cancelled_leaves_the_caret_where_the_app_voice_moved_it_meanwhile(main, monkeypatch, recorded_voice):
    # The voice finishes chapter 1 while the Find dialog is open, and reads on into chapter 2, the caret with it.
    reader = open_dragons(main, key="find:voice-reads-on")
    reader.prefs.set("reader_autoadvance", True)
    start_the_voice(reader)
    answer(monkeypatch, FindDialog, lambda dialog: the_chapter_ends(reader))
    find(main)
    next_chapter = reader.loaded.position_of(2, 0)
    assert reader.text.GetSelection() == (next_chapter, next_chapter)
    assert recorded_voice[-1][0] == 2
    assert reader._live is not None


def test_find_cancelled_doesnt_select_again_what_the_app_voice_moved_the_caret_away_from(main, monkeypatch, recorded_voice):
    reader = open_dragons(main, key="find:voice-reads-on-from-a-selection")
    reader.prefs.set("reader_autoadvance", True)
    start_the_voice(reader)
    # Selected while the voice reads chapter 1, so the Find dialog opens with it in its box (and on Linux, the box takes the selection).
    reader.text.SetSelection(*span_of(reader, 1, "Nobody"))
    answer(monkeypatch, FindDialog, lambda dialog: the_chapter_ends(reader))
    find(main)
    next_chapter = reader.loaded.position_of(2, 0)
    assert reader.text.GetSelection() == (next_chapter, next_chapter)
    assert recorded_voice[-1][0] == 2


def test_find_cancelled_doesnt_select_again_what_started_where_the_app_voice_put_the_caret(main, monkeypatch, recorded_voice):
    # The voice reads on into chapter 2 and puts the caret at its start, where what was selected starts. On Linux the Find dialog's box leaves the caret there too, so where the caret is can't tell the two apart.
    reader = open_dragons(main, key="find:voice-reads-on-onto-a-selection")
    reader.prefs.set("reader_autoadvance", True)
    start_the_voice(reader)
    next_chapter = reader.loaded.position_of(2, 0)
    # The first word of chapter 2's heading.
    first_word = reader.loaded.block(2).heading.split()[0]
    reader.text.SetSelection(next_chapter, next_chapter + len(first_word))
    assert reader.text.GetStringSelection() == first_word
    answer(monkeypatch, FindDialog, lambda dialog: the_chapter_ends(reader))
    find(main)
    assert reader.text.GetSelection() == (next_chapter, next_chapter)
    assert recorded_voice[-1][0] == 2
    assert tuple(reader._state.load_position("find:voice-reads-on-onto-a-selection")) == (2, 0)


def test_find_next_in_the_dialog_starts_from_where_the_app_voice_left_the_caret_not_from_what_was_selected_before(main, monkeypatch, recorded_voice):
    reader = open_dragons(main, key="find:voice-moved-the-origin")
    reader.prefs.set("reader_autoadvance", True)
    start_the_voice(reader)
    reader.text.SetSelection(*span_of(reader, 3, "sheep"))

    def voice_reads_on_and_stops_then_find_next(dialog):
        the_chapter_ends(reader)
        reader._on_stop_tts(None)
        find_next_for("dragon")(dialog)

    answer(monkeypatch, FindDialog, voice_reads_on_and_stops_then_find_next)
    find(main)
    # Down from the start of chapter 2's text, where the voice stopped: not from "sheep", in chapter 3.
    assert reader.text.GetSelection() == span_of(reader, 2, "dragon")


def test_a_match_after_emoji_is_selected_exactly(main, monkeypatch):
    main._show_reader(a_story(2, lambda number: f"Smile {EMOJI}{EMOJI} at the {EMOJI} dragon, and the dragon smiles back.", key="find:emoji"))
    reader = main.reader_panel
    reader.text.SetInsertionPoint(reader.loaded.position_of(2, 0))
    answer(monkeypatch, FindDialog, find_next_for("dragon"))
    find(main)
    start, end = span_of(reader, 2, "dragon")
    assert reader.text.GetSelection() == (start, end)
    assert reader.text.GetRange(start, end) == "dragon"
    find_next(main)
    start, end = span_of(reader, 2, "dragon", nth=1)
    assert reader.text.GetSelection() == (start, end)
    assert reader.text.GetRange(start, end) == "dragon"


def test_a_search_that_takes_a_while_says_searching_first_and_a_quick_one_doesnt(main, monkeypatch):
    slow = set()

    def body(number):
        if number in slow:
            time.sleep(0.8)
        return fifty_thousand(number)

    main._show_reader(a_story(40, body, key="find:slow"))
    reader = main.reader_panel
    assert 40 not in reader.loaded
    slow.add(40)
    answer(monkeypatch, FindDialog, find_next_for("part 2 begins"), find_next_for("part 40 begins"))
    before = len(main.heard)
    find(main)
    assert main.heard[before:] == ["Part 2 begins."]
    before = len(main.heard)
    find(main)
    assert main.heard[before:] == ["Searching", "Part 40 begins."]
    assert reader.text.GetSelection() == span_of(reader, 40, "Part 40 begins")


def test_a_slow_regular_expression_says_searching_while_it_is_still_matching(main, monkeypatch):
    from functools import partial

    from ficary.reader import gui as reader_gui
    from ficary.text_find import TimeBudget

    # The regex library would take hours over this pattern in this text; it is stopped after a second and a half here, not five seconds.
    monkeypatch.setattr(reader_gui, "TimeBudget", partial(TimeBudget, 1.5))
    said_at = {}

    def heard(text):
        said_at.setdefault(text, time.monotonic())
        main.heard.append(text)

    monkeypatch.setattr("ficary.announce.announce", heard)
    main._show_reader(a_story(1, lambda number: "a" * 40 + "!", key="find:runaway"))
    answer(monkeypatch, FindDialog, find_next_for("(a|aa)+$", regular_expression=True))
    before = len(main.heard)
    find(main)
    gave_up = main.said[-1]
    assert gave_up.startswith("The search stopped after 1.5 seconds without finishing.")
    assert main.heard[before:] == ["Searching", gave_up]
    # Said while the pattern was still being matched, not once it had been given up.
    assert said_at[gave_up] - said_at["Searching"] > 0.5


# ── Find All ─────────────────────────────────────────────────────


def find_all_for(query):
    def answer_it(dialog):
        dialog.query_box.SetValue(query)
        click(dialog.find_all_button)
    return answer_it


def test_find_all_lists_each_paragraph_with_a_match_from_the_one_after_the_reading_place(main, monkeypatch):
    story = a_story(4, dragons, key="find:all")
    main._show_reader(story)
    reader = main.reader_panel
    reader.text.SetInsertionPoint(reader.loaded.position_of(2, 0))
    seen = {}

    def look_then_go_to_the_last(dialog):
        results = dialog.results
        seen["rows"] = [results.GetItemText(row) for row in range(results.GetItemCount())]
        seen["on"] = results.GetFirstSelected()
        seen["title"] = dialog.GetTitle()
        results.Select(seen["on"], False)
        results.Select(3)
        click(dialog.FindWindowById(wx.ID_OK))

    answer(monkeypatch, FindDialog, find_all_for("dragon"))
    # After the list fills, which is 150 ms after it shows.
    answer(monkeypatch, FindAllDialog, look_then_go_to_the_last, after_ms=600)
    find(main)
    assert seen["title"] == "Find All"
    assert seen["rows"] == [
        f"{story.chapter_heading(1)}: A dragon slept under the hill.",
        f"{story.chapter_heading(2)}: The second dragon was awake.",
        f"{story.chapter_heading(3)}: No dragons here, only sheep.",
        f"{story.chapter_heading(4)}: The last dragon flew away.",
    ]
    assert seen["on"] == 1
    assert reader.text.GetSelection() == span_of(reader, 4, "dragon")
    assert main.heard[-1] == "The last dragon flew away."
    assert main.current_search.query == "dragon"


def test_go_in_find_all_goes_to_the_row_it_starts_on(main, monkeypatch):
    reader = open_dragons(main, key="find:all-go")
    reader.text.SetInsertionPoint(reader.loaded.position_of(3, 0))
    answer(monkeypatch, FindDialog, find_all_for("dragon"))
    answer(monkeypatch, FindAllDialog, lambda dialog: click(dialog.FindWindowById(wx.ID_OK)), after_ms=600)
    find(main)
    assert reader.text.GetSelection() == span_of(reader, 3, "dragon")


def test_find_all_from_a_match_selected_starts_on_the_row_after_it(main, monkeypatch):
    """As after F3: the reading place is the end of what is selected, as Paperback has it."""
    reader = open_dragons(main, key="find:all-after-match")
    reader.text.SetSelection(*span_of(reader, 2, "dragon"))
    seen = {}

    def look(dialog):
        seen["on"] = dialog.results.GetFirstSelected()

    answer(monkeypatch, FindDialog, find_all_for("dragon"))
    answer(monkeypatch, FindAllDialog, look, after_ms=600)
    find(main)
    assert seen["on"] == 2


def test_find_all_cancelled_leaves_what_was_selected(main, monkeypatch):
    reader = open_dragons(main, key="find:all-cancel")
    selected = span_of(reader, 3, "dragon")
    reader.text.SetSelection(*selected)
    answer(monkeypatch, FindDialog, find_all_for("dragon"))
    shown = answer(monkeypatch, FindAllDialog, after_ms=600)
    find(main)
    assert len(shown) == 1
    assert reader.text.GetSelection() == selected


def test_find_all_that_finds_nothing_says_so_and_leaves_the_dialog_open(main, monkeypatch):
    open_dragons(main, key="find:all-nothing")
    seen = {}

    def answer_it(dialog):
        find_all_for("unicorn")(dialog)
        seen.update(open=dialog.IsModal(), said=main.said[-1])

    answer(monkeypatch, FindDialog, answer_it)
    shown = answer(monkeypatch, FindAllDialog)
    find(main)
    assert seen == {"open": True, "said": "Not found."}
    assert shown == []
