"""Find in stories on the Library tab of the real main window: Ctrl+F's window, what it lists, the Show adult tick it shares with the story list, opening a story at its first match with F3 going on from there, a search left running with the window closed, and stories just saved going into the search.

Matt approved it on 2026-12-09: "Ctrl+F on the Library tab opens Find in stories ... Results one row per story, most matches first ... Enter opens that story in the reader on its first match, with the search carried over, so F3 goes to the next match in that story." ficary/library/find_job.py does the searching, and tests/test_library_find_job.py tests that without windows. Here the window opens as it does in Ficary, modal, and is answered from inside its own wait, as a person answers it. tests/test_reader_keys_on_windows.py presses the keys for real on the Windows runner.
"""

from __future__ import annotations

import os
import threading
import types

import pytest

wx = pytest.importorskip("wx")

if not os.environ.get("DISPLAY"):
    pytest.skip("builds real windows (run under xvfb-run -a)", allow_module_level=True)

from ficary import activity  # noqa: E402
from ficary import cli  # noqa: E402
from ficary.find_settings import FindSettings, load_find_history, load_find_settings, remember_search, save_find_settings  # noqa: E402
from ficary.library import find_dialog, find_job  # noqa: E402
from ficary.library import jobs as library_jobs  # noqa: E402
from ficary.library.find_dialog import FindInStoriesDialog  # noqa: E402
from ficary.library.index import LibraryIndex  # noqa: E402
from ficary.library.text_search import StoryTextIndex, default_db_path  # noqa: E402
from ficary.text_find import FindOptions, Search  # noqa: E402

from .test_library_text_search import _add, _key, _root, _story_file, _write  # noqa: E402
from .test_reader_continuous import run_the_event_loop  # noqa: E402
from .test_reader_find_window import answer, click, find_next, span_of  # noqa: E402
from .test_reader_tab import choose, cursor_on, item_labelled, main, shortcut, showing  # noqa: E402,F401

HILLS = "https://example.com/s/1"
CAVES = "https://example.com/s/2"
SHEEP = "https://example.com/s/3"
TOWERS = "https://example.com/s/4"


# ── helpers ──────────────────────────────────────────────────────


def a_story(root, number, url, title, author, *paragraphs):
    """A plain text story of one chapter in the library ``root``, listed in the library index as a scan lists it."""
    relpath = f"story{number}.txt"
    path = _write(root, relpath, _story_file(*paragraphs))
    _add(root, url, relpath, title=title, author=author)
    return path


def the_library(tmp_path, main):
    """Four stories: "dragon" three times in Caves, twice in Hills, once in Towers, never in Sheep. The story list shows them."""
    root = _root(tmp_path)
    a_story(root, 1, HILLS, "Hills", "Ann", "A dragon slept under the hill.", "Nobody woke the dragon.")
    a_story(root, 2, CAVES, "Caves", "Bo", "The dragon cave.", "A dragon and another dragon.")
    a_story(root, 3, SHEEP, "Sheep", "Cy", "Only sheep here.")
    a_story(root, 4, TOWERS, "Towers", "", "One dragon on a tower.")
    main.library_panel.reload()
    return root


def mark(root, url, **fields):
    """Change the story's entry in the library index, as another copy of Ficary, or the story list, would."""
    index = LibraryIndex.load()
    index.library_state(root)["stories"][url].update(fields)
    index.save()


def answers(monkeypatch, *answered):
    """Answer the Find in stories windows shown from now on, one of ``answered`` each, as tests/test_reader_find_window.py's ``answer`` does. Called again in a test, it takes over from the last call rather than wrapping it: a window's wait wrapped twice gets two Cancels, and the second can end a test's own wait for the event loop instead of the window's."""
    monkeypatch.setattr(FindInStoriesDialog, "ShowModal", wx.Dialog.ShowModal)
    return answer(monkeypatch, FindInStoriesDialog, *answered)


def find_in_stories(main):
    """Library > Find in Stories, which Ctrl+F on the Library tab chooses."""
    choose(main, main.find_in_stories_item)


def settled(main, dialog, seconds=30.0) -> bool:
    """Wait until the search has ended and the results list has every row it is to have."""
    finder = main.find_in_stories
    return run_the_event_loop(lambda: finder.job is None and finder.outcome is not None and dialog.filled(), seconds=seconds)


def tick(check_box, value):
    """Tick or untick ``check_box`` as a person does, so it tells the window."""
    check_box.SetValue(value)
    event = wx.CommandEvent(wx.wxEVT_CHECKBOX, check_box.GetId())
    event.SetEventObject(check_box)
    event.SetInt(int(value))
    check_box.GetEventHandler().ProcessEvent(event)


def type_and_find(dialog, query, **choices):
    """Type ``query``, make ``choices`` (match_case, whole_word, regular_expression), and press Find."""
    dialog.query_box.SetValue(query)
    for name, value in choices.items():
        getattr(dialog, name).SetValue(value)
    click(dialog.find_button)


def search_for(main, query, *, seen=None, **choices):
    """An answer for the window: search for ``query`` with ``choices`` and wait for it to finish. What the window shows then goes in ``seen``."""

    def answer_it(dialog):
        type_and_find(dialog, query, **choices)
        assert settled(main, dialog)
        if seen is not None:
            seen.update(what_it_shows(dialog))

    return answer_it


def what_it_shows(dialog) -> dict:
    results = dialog.results
    return {
        "rows": [results.GetItemText(row) for row in range(results.GetItemCount())],
        "row": results.GetFirstSelected(),
        # As one line: the window wraps them to its width.
        "phase": " ".join(dialog.phase.GetLabelText().split()),
        "notes": " ".join(dialog.notes.GetLabelText().split()),
        "label": dialog.results_label.GetLabelText(),
        "in_results": wx.Window.FindFocus() is results,
        "in_query": in_query_box(dialog),
        "query_selection": dialog.query_box.GetTextSelection(),
        "query": dialog.query_box.GetValue(),
        "options": dialog.chosen_options(),
        "show_adult": dialog.show_adult.GetValue(),
        "stop_enabled": dialog.stop_button.IsEnabled(),
        "bar_full": dialog.gauge.GetValue() == dialog.gauge.GetRange(),
    }


def in_query_box(dialog) -> bool:
    """Whether the cursor is in Find what (on GTK, in the text box inside it)."""
    focus = wx.Window.FindFocus()
    return focus is not None and (focus is dialog.query_box or focus.GetParent() is dialog.query_box)


def press_enter_in_the_results(dialog, key=wx.WXK_RETURN):
    """Enter (or ``key``) in the results list, as the window gets it first (its key hook), before the default button would."""
    dialog.results.SetFocus()
    event = wx.KeyEvent(wx.wxEVT_CHAR_HOOK)
    event.SetKeyCode(key)
    event.SetEventObject(dialog.results)
    dialog.GetEventHandler().ProcessEvent(event)


def open_row(main, query, row=0, key=wx.WXK_RETURN, **choices):
    """An answer: search for ``query``, then Enter (or ``key``) on the result ``row``."""

    def answer_it(dialog):
        type_and_find(dialog, query, **choices)
        assert settled(main, dialog)
        dialog.results.Select(row)
        dialog.results.Focus(row)
        press_enter_in_the_results(dialog, key)

    return answer_it


def selected_text(reader) -> str:
    start, end = reader.text.GetSelection()
    return reader.text.GetRange(start, end)


def the_match_is_selected(main, word="dragon") -> bool:
    return run_the_event_loop(lambda: main.reader_panel is not None and selected_text(main.reader_panel).lower() == word, seconds=10.0)


@pytest.fixture
def index_lock_held():
    """The story-text index held by someone else in this Ficary, as a search running holds it, until the test lets go (``release``)."""
    lock = find_job._INDEX_WORK_LOCK
    lock.acquire()
    held = types.SimpleNamespace(released=False)

    def release():
        if not held.released:
            held.released = True
            lock.release()

    held.release = release
    yield held
    release()


# ── the menu item and its key ─────────────────────────────────────


def keys_of(main) -> dict[str, str]:
    return {text: shortcut(item_labelled(main, text)) for text in ("Find in Stories...", "Find...")}


def test_ctrl_f_is_find_in_stories_on_the_library_tab_the_readers_find_on_the_reader_tab_and_nothing_elsewhere(main):
    from .test_reader_continuous import short
    from .test_reader_tab import a_story as reader_story

    assert showing(main) == "Library"
    assert keys_of(main) == {"Find in Stories...": "Ctrl+F", "Find...": ""}
    main._show_reader(reader_story(3, short, key="find-in-stories:keys"))
    assert keys_of(main) == {"Find in Stories...": "", "Find...": "Ctrl+F"}
    main._select_tab(main.search_area)
    assert keys_of(main) == {"Find in Stories...": "", "Find...": ""}
    main._select_tab(main._watchlist_holder)
    assert keys_of(main) == {"Find in Stories...": "", "Find...": ""}
    main._select_tab(main.library_panel)
    assert keys_of(main) == {"Find in Stories...": "Ctrl+F", "Find...": ""}


def test_no_two_menu_items_share_a_key_on_any_tab(main):
    from .test_reader_continuous import short
    from .test_reader_tab import a_story as reader_story
    from .test_reader_tab import items_by_key

    main._show_reader(reader_story(3, short, key="find-in-stories:shared"))
    for page in (main.library_panel, main.search_area, main._watchlist_holder, main.reader_panel):
        main._select_tab(page)
        shared = {key: labels for key, labels in items_by_key(main).items() if len(labels) > 1}
        assert shared == {}, showing(main)


def test_chosen_from_another_tab_it_shows_the_library_tab_first(main, monkeypatch):
    shown = answers(monkeypatch, lambda dialog: None)
    main._select_tab(main.search_area)
    find_in_stories(main)
    assert len(shown) == 1
    assert showing(main) == "Library"


# ── what it lists ─────────────────────────────────────────────────


def test_a_row_for_each_story_most_matches_first_with_its_title_author_count_and_first_match(main, monkeypatch, tmp_path):
    the_library(tmp_path, main)
    seen = {}
    answers(monkeypatch, search_for(main, "dragon", seen=seen))
    # Whether, as each thing is said, the list has its rows and the cursor is on the first: moving the cursor cuts off what the screen reader is saying.
    on_the_first_row = []

    def hear(text, *args, **kwargs):
        dialog = main.find_in_stories.dialog
        on_the_first_row.append(dialog is not None and dialog.filled() and wx.Window.FindFocus() is dialog.results and dialog.results.GetFirstSelected() == 0)
        main.heard.append(text)

    monkeypatch.setattr("ficary.announce.announce", hear)
    find_in_stories(main)
    assert seen["rows"] == [
        "Caves, by Bo, 3 matches: Chapter 1: The dragon cave.",
        "Hills, by Ann, 2 matches: Chapter 1: A dragon slept under the hill.",
        # No author: no "by".
        "Towers, 1 match: Chapter 1: One dragon on a tower.",
    ]
    assert seen["label"] == "Results: 3 stories"
    assert seen["phase"] == "Found in 3 stories."
    assert seen["notes"] == ""
    # The cursor on the first story, which the screen reader says, then how many.
    assert seen["row"] == 0
    assert seen["in_results"]
    assert main.heard[-1] == "Found in 3 stories."
    assert on_the_first_row[-1] is True


def test_not_found_is_said_and_the_cursor_goes_back_to_find_what_with_the_text_selected(main, monkeypatch, tmp_path):
    the_library(tmp_path, main)
    seen = {}
    answers(monkeypatch, search_for(main, "unicorn", seen=seen))
    find_in_stories(main)
    assert seen["rows"] == []
    assert seen["phase"] == "Not found."
    assert seen["label"] == "Results:"
    assert main.heard[-1] == "Not found."
    # Done, though a search with nothing to match says nothing of how far it has got.
    assert seen["bar_full"]
    assert seen["in_query"]
    assert seen["query_selection"] == (0, len("unicorn"))


@pytest.mark.parametrize(("query", "choices", "why"), [
    ("   ", {}, "Type what to find first."),
    ("(", {"regular_expression": True}, "That isn't a regular expression Ficary can search with"),
    ("x" * 20_001, {}, "That search is 20,001 characters long"),
], ids=["nothing typed", "a broken regular expression", "too long"])
def test_a_search_that_cant_be_made_is_refused_before_anything_starts_or_is_kept(main, monkeypatch, tmp_path, query, choices, why):
    the_library(tmp_path, main)
    remember_search(main.prefs, "earlier")
    seen = {}

    def answer_it(dialog):
        type_and_find(dialog, query, **choices)
        seen.update(what_it_shows(dialog))
        seen["job"] = main.find_in_stories.job

    answers(monkeypatch, answer_it)
    find_in_stories(main)
    assert seen["job"] is None
    assert seen["phase"].startswith(why)
    assert main.said[-1].startswith(why)
    assert main.heard[-1].startswith(why)
    assert load_find_history(main.prefs) == ["earlier"]
    assert not default_db_path().exists()


def test_with_no_stories_in_the_library_it_says_so_and_searches_nothing(main, monkeypatch):
    seen = {}

    def answer_it(dialog):
        type_and_find(dialog, "dragon")
        seen.update(what_it_shows(dialog))
        seen["job"] = main.find_in_stories.job

    answers(monkeypatch, answer_it)
    find_in_stories(main)
    assert seen["job"] is None
    assert seen["phase"] == "There are no stories in your library to search."
    assert main.heard[-1] == "There are no stories in your library to search."
    assert not default_db_path().exists()


def test_the_search_its_options_and_the_history_are_every_finds_and_up_and_wrap_stay(main, monkeypatch, tmp_path):
    the_library(tmp_path, main)
    save_find_settings(main.prefs, FindSettings(options=FindOptions(match_case=True), up=True, wrap=False))
    answers(monkeypatch, search_for(main, "Dragon", match_case=False, whole_word=True))
    find_in_stories(main)
    assert load_find_settings(main.prefs) == FindSettings(options=FindOptions(whole_word=True), up=True, wrap=False)
    assert load_find_history(main.prefs)[0] == "Dragon"


def test_options_changed_and_the_window_closed_are_kept_as_the_reader_finds_are(main, monkeypatch, tmp_path):
    the_library(tmp_path, main)

    def answer_it(dialog):
        dialog.regular_expression.SetValue(True)

    answers(monkeypatch, answer_it)
    find_in_stories(main)
    assert load_find_settings(main.prefs).options == FindOptions(regular_expression=True)


def test_it_opens_with_f3s_search_else_the_last_searched_for(main, monkeypatch, tmp_path):
    the_library(tmp_path, main)
    remember_search(main.prefs, "from the history")
    queries = []
    answers(monkeypatch, lambda dialog: queries.append(dialog.query_box.GetValue()), lambda dialog: queries.append(dialog.query_box.GetValue()))
    find_in_stories(main)
    main.current_search = Search("from F3")
    find_in_stories(main)
    assert queries == ["from the history", "from F3"]


# ── adult stories follow Show adult ──────────────────────────────


def test_adult_stories_are_listed_only_while_show_adult_is_ticked_and_the_tick_is_the_story_lists(main, monkeypatch, tmp_path):
    root = the_library(tmp_path, main)
    mark(root, CAVES, adult=True)
    main.library_panel.reload()
    seen = {}

    def answer_it(dialog):
        search_for(main, "dragon", seen=seen)(dialog)
        seen["list_shows"] = len(main.library_panel._visible)
        tick(dialog.show_adult, True)
        seen["ticked"] = what_it_shows(dialog)
        seen["list_ticked"] = main.library_panel.shows_adult()
        seen["list_shows_ticked"] = len(main.library_panel._visible)
        seen["searches"] = main.find_in_stories.job

    answers(monkeypatch, answer_it)
    find_in_stories(main)
    assert seen["show_adult"] is False
    assert seen["rows"] == [
        "Hills, by Ann, 2 matches: Chapter 1: A dragon slept under the hill.",
        "Towers, 1 match: Chapter 1: One dragon on a tower.",
    ]
    assert seen["notes"] == "1 adult story also matches. Tick Show adult stories to list it."
    # Ticked: the adult story is there, without searching again, and the story list's Show adult is ticked too.
    assert seen["searches"] is None
    assert seen["list_ticked"] is True
    # And the story list shows its adult story too.
    assert (seen["list_shows"], seen["list_shows_ticked"]) == (3, 4)
    assert seen["ticked"]["rows"][0] == "Caves, by Bo, 3 matches: Chapter 1: The dragon cave."
    assert seen["ticked"]["notes"] == ""
    # The cursor stays on the story it was on, Hills, now the second.
    assert seen["ticked"]["row"] == 1
    assert main.heard[-1] == "Found in 3 stories."
    # And the window opens with the story list's tick as it is.
    ticks = []
    answers(monkeypatch, lambda dialog: ticks.append(dialog.show_adult.GetValue()))
    find_in_stories(main)
    assert ticks == [True]


def test_only_adult_stories_matching_says_so(main, monkeypatch, tmp_path):
    root = the_library(tmp_path, main)
    # Every story adult, so with Show adult unticked the story list shows none: there are still stories to search.
    for url in (HILLS, CAVES, SHEEP, TOWERS):
        mark(root, url, adult=True)
    main.library_panel.reload()
    seen = {}
    answers(monkeypatch, search_for(main, "dragon", seen=seen))
    find_in_stories(main)
    assert seen["rows"] == []
    assert seen["phase"] == "Found only in adult stories."
    assert seen["notes"] == "3 adult stories match. Tick Show adult stories to list them."
    assert main.heard[-1] == "Found only in adult stories. 3 adult stories match. Tick Show adult stories to list them."


def test_a_story_marked_adult_since_the_story_list_was_read_is_hidden(main, monkeypatch, tmp_path):
    """The story list read the library before another copy of Ficary marked the story adult; the search read it after."""
    root = the_library(tmp_path, main)
    mark(root, CAVES, adult=True)
    assert main.library_panel.lists_as_adult(_key(root), CAVES) is False
    seen = {}
    answers(monkeypatch, search_for(main, "dragon", seen=seen))
    find_in_stories(main)
    assert [row.split(",")[0] for row in seen["rows"]] == ["Hills", "Towers"]


def test_a_story_marked_adult_on_the_story_list_since_the_search_is_hidden(main, monkeypatch, tmp_path):
    root = the_library(tmp_path, main)
    seen = {}
    answers(monkeypatch, search_for(main, "dragon", seen=seen))
    find_in_stories(main)
    assert [row.split(",")[0] for row in seen["rows"]] == ["Caves", "Hills", "Towers"]
    # Mark Adult on the story list, which the search's own library index doesn't know.
    mark(root, CAVES, adult=True)
    main.library_panel.reload()
    again = {}

    def look(dialog):
        assert run_the_event_loop(dialog.filled, seconds=3.0)
        again.update(what_it_shows(dialog))

    answers(monkeypatch, look)
    find_in_stories(main)
    assert [row.split(",")[0] for row in again["rows"]] == ["Hills", "Towers"]
    assert again["notes"] == "1 adult story also matches. Tick Show adult stories to list it."


def test_with_show_adult_ticked_adult_stories_are_listed_too(main, monkeypatch, tmp_path):
    root = the_library(tmp_path, main)
    mark(root, CAVES, adapter="literotica")
    main.library_panel.reload()
    main.library_panel.set_show_adult(True)
    seen = {}
    answers(monkeypatch, search_for(main, "dragon", seen=seen))
    find_in_stories(main)
    assert [row.split(",")[0] for row in seen["rows"]] == ["Caves", "Hills", "Towers"]
    assert seen["show_adult"] is True


# ── what the window says while it searches ───────────────────────


def test_the_first_search_says_it_is_reading_then_searching_then_what_it_found(main, monkeypatch, tmp_path):
    the_library(tmp_path, main)
    # However quick: Windows' clock moves in steps of about 15 ms, so it can say no time has passed at all.
    monkeypatch.setattr(find_dialog, "SEARCHING_SAID_AFTER_SECONDS", -1.0)
    answers(monkeypatch, search_for(main, "dragon"))
    find_in_stories(main)
    assert main.heard == [find_dialog.READING_SAID, "Searching.", "Found in 3 stories."]
    # The next has nothing to read: only what it found.
    main.heard.clear()
    monkeypatch.setattr(find_dialog, "SEARCHING_SAID_AFTER_SECONDS", 60.0)
    answers(monkeypatch, search_for(main, "sheep"))
    find_in_stories(main)
    assert main.heard == ["Found in 1 story."]


def test_stop_stops_the_search_and_says_so(main, monkeypatch, tmp_path, index_lock_held):
    the_library(tmp_path, main)
    seen = {}

    def answer_it(dialog):
        type_and_find(dialog, "dragon")
        seen["running"] = what_it_shows(dialog)
        click(dialog.stop_button)
        seen["stopping"] = dialog.phase.GetLabelText()
        index_lock_held.release()
        assert settled(main, dialog)
        seen.update(what_it_shows(dialog))

    answers(monkeypatch, answer_it)
    find_in_stories(main)
    assert seen["running"]["stop_enabled"] is True
    assert seen["stopping"] == "Stopping."
    assert seen["phase"] == "Stopped."
    assert seen["stop_enabled"] is False
    assert main.heard[-1] == "Stopped."
    assert seen["in_query"]


def test_a_new_search_stops_the_last_and_only_the_new_ones_outcome_is_shown(main, monkeypatch, tmp_path, index_lock_held):
    the_library(tmp_path, main)
    seen = {}

    def answer_it(dialog):
        type_and_find(dialog, "dragon")
        first = main.find_in_stories.job
        type_and_find(dialog, "sheep")
        # What the stopped one still says changes nothing.
        first._on_progress(find_job.Progress(first.number, find_job.READING, 1, 4, 1))
        run_the_event_loop(lambda: False, seconds=0.2)
        seen["phase"] = dialog.phase.GetLabelText()
        seen["first_stopped"] = first.stopped()
        index_lock_held.release()
        assert settled(main, dialog)
        assert run_the_event_loop(lambda: not first.is_running(), seconds=10.0)
        # The first one's outcome, had it come through, would come after it ended.
        run_the_event_loop(lambda: False, seconds=0.3)
        seen["after"] = what_it_shows(dialog)

    answers(monkeypatch, answer_it)
    find_in_stories(main)
    assert seen["first_stopped"] is True
    assert seen["phase"] == "Stopping the last search."
    assert find_dialog.STOPPING_THE_LAST in main.heard
    assert "Stopped." not in main.heard
    assert seen["after"]["rows"] == ["Sheep, by Cy, 1 match: Chapter 1: Only sheep here."]


# ── the window closed while it searches ──────────────────────────


def start_and_close(main, monkeypatch, query):
    """Search for ``query`` and close the window straight away."""
    answers(monkeypatch, lambda dialog: type_and_find(dialog, query))
    find_in_stories(main)


def test_a_search_ending_with_the_window_closed_says_how_it_went_in_the_status_pane(main, monkeypatch, tmp_path, index_lock_held):
    the_library(tmp_path, main)
    start_and_close(main, monkeypatch, "dragon")
    assert main.find_in_stories.job is not None
    index_lock_held.release()
    assert run_the_event_loop(lambda: main.find_in_stories.job is None, seconds=30.0)
    line = 'Find in stories: 3 stories have "dragon". Ctrl+F on the Library tab lists them.'
    assert main.said[-1] == line
    assert main.heard[-1] == line
    assert activity.current() == line


def test_reopened_it_shows_the_last_search_with_the_cursor_on_the_story_last_opened(main, monkeypatch, tmp_path):
    the_library(tmp_path, main)
    answers(monkeypatch, open_row(main, "dragon", row=1, whole_word=True))
    find_in_stories(main)
    assert the_match_is_selected(main)
    main._on_close_story()
    seen = {}

    def look(dialog):
        assert run_the_event_loop(dialog.filled, seconds=3.0)
        seen.update(what_it_shows(dialog))

    answers(monkeypatch, look)
    find_in_stories(main)
    assert seen["query"] == "dragon"
    assert seen["options"] == FindOptions(whole_word=True)
    assert seen["row"] == 1
    assert seen["in_results"]
    assert len(seen["rows"]) == 3


def test_reopened_while_it_searches_it_shows_the_search_going_and_then_what_it_found(main, monkeypatch, tmp_path, index_lock_held):
    the_library(tmp_path, main)
    start_and_close(main, monkeypatch, "dragon")
    # Meanwhile the reader's Find looks for something else, with other options.
    main.current_search = Search("wolf", FindOptions(match_case=True))
    remember_search(main.prefs, "wolf")
    save_find_settings(main.prefs, FindSettings(options=FindOptions(match_case=True)))
    seen = {}

    def answer_it(dialog):
        seen["while"] = what_it_shows(dialog)
        index_lock_held.release()
        assert settled(main, dialog)
        seen["after"] = what_it_shows(dialog)

    answers(monkeypatch, answer_it)
    said_before = len(main.said)
    find_in_stories(main)
    assert seen["while"]["stop_enabled"] is True
    assert seen["while"]["phase"] == find_dialog.LOOKING
    assert seen["while"]["query"] == "dragon"
    assert seen["while"]["options"] == FindOptions()
    assert len(seen["after"]["rows"]) == 3
    assert seen["after"]["stop_enabled"] is False
    # Shown in the window, so not in the status pane.
    assert main.said[said_before:] == []


def test_what_wasnt_searched_is_said_under_the_results_and_the_stories_not_read_are_named_in_the_status_pane(main, monkeypatch, tmp_path):
    root = the_library(tmp_path, main)
    # A PDF named as an EPUB: the reader can't open it, so the search can't read it.
    (root / "broken.epub").write_bytes(b"%PDF-1.4\n" + b"x" * 100)
    _add(root, "https://example.com/s/9", "broken.epub", title="Broken", author="Fay")
    gone = tmp_path / "gone"
    _add(gone, "https://example.com/s/8", "away.txt", title="Away", author="Gil")
    main.library_panel.reload()
    seen = {}
    answers(monkeypatch, search_for(main, "dragon", seen=seen))
    find_in_stories(main)
    assert len(seen["rows"]) == 3
    assert seen["notes"] == f"The library in {_key(gone)} wasn't searched: its folder isn't there. 1 story couldn't be read, so it wasn't searched."
    assert main.heard[-1] == "Found in 3 stories. " + seen["notes"]
    lines = [line for line in main.said if "broken.epub" in line or "weren't searched" in line]
    assert lines[0] == "These stories weren't searched, as Find in stories couldn't read them:"
    assert lines[1].startswith("  broken.epub: ")


def test_the_old_search_index_is_mentioned_once_a_run(main, monkeypatch, tmp_path):
    from ficary.library.text_search import old_index_path

    root = the_library(tmp_path, main)
    old_index_path().write_bytes(b"old")
    answers(monkeypatch, search_for(main, "dragon"), search_for(main, "dragon"))
    find_in_stories(main)
    a_story(root, 5, "https://example.com/s/5", "Later", "Di", "A late dragon.")
    main.library_panel.reload()
    find_in_stories(main)
    notes = [line for line in main.said if line.startswith("The old library search index")]
    assert len(notes) == 1


def test_a_story_put_away_before_its_match_is_gone_to_isnt_searched(main, monkeypatch, tmp_path):
    the_library(tmp_path, main)
    answers(monkeypatch, search_for(main, "dragon"))
    find_in_stories(main)
    matches = main.find_in_stories.outcome.stories[0].matches
    main._open_story_at_first_match(matches, Search("dragon"))
    assert main.reader_panel is not None
    # Closed before the reader has been given its turn to go to the match.
    main._on_close_story()
    run_the_event_loop(lambda: False, seconds=0.3)
    assert main.current_search is None


# ── opening a story at its first match ───────────────────────────


@pytest.mark.parametrize("key", [wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER], ids=["Enter", "the keypad's Enter"])
def test_enter_on_a_story_opens_it_at_its_first_match_says_the_paragraph_and_f3_goes_on_to_the_next(main, monkeypatch, tmp_path, key):
    the_library(tmp_path, main)
    answers(monkeypatch, open_row(main, "dragon", row=1, key=key))
    find_in_stories(main)
    assert showing(main) == "Reader"
    reader = main.reader_panel
    assert reader.source.title == "Hills"
    assert the_match_is_selected(main)
    assert reader.text.GetSelection() == span_of(reader, 1, "dragon")
    assert main.heard[-1] == "A dragon slept under the hill."
    assert main.current_search == Search("dragon", FindOptions())
    find_next(main)
    assert run_the_event_loop(lambda: reader.text.GetSelection() == span_of(reader, 1, "dragon", nth=1), seconds=5.0)
    # Closing the story goes back to the Library tab.
    main._on_close_story()
    assert showing(main) == "Library"


def test_a_story_read_before_opens_at_its_first_match_not_the_next_after_where_it_was_left(main, monkeypatch, tmp_path):
    root = the_library(tmp_path, main)
    story = str(root / "story1.txt")
    # Hills read before, as far as its second dragon, and put away: it opens there again.
    main._open_reader_for_file(story, url=HILLS, title="Hills", author="Ann")
    left_at = span_of(main.reader_panel, 1, "dragon", nth=1)[0]
    main.reader_panel.text.SetInsertionPoint(left_at)
    main._on_close_story()
    main._open_reader_for_file(story, url=HILLS, title="Hills", author="Ann")
    assert main.reader_panel.text.GetInsertionPoint() == left_at
    main._on_close_story()
    answers(monkeypatch, open_row(main, "dragon", row=1))
    find_in_stories(main)
    assert the_match_is_selected(main)
    assert main.reader_panel.text.GetSelection() == span_of(main.reader_panel, 1, "dragon")


def test_the_search_that_found_the_story_is_f3s_with_its_own_options_whatever_the_window_has_now(main, monkeypatch, tmp_path):
    the_library(tmp_path, main)
    save_find_settings(main.prefs, FindSettings(up=True, wrap=False))

    def answer_it(dialog):
        type_and_find(dialog, "dragon")
        assert settled(main, dialog)
        # Ticked after the search, not searched with.
        dialog.match_case.SetValue(True)
        remember_search(main.prefs, "something else")
        dialog.results.Select(0)
        press_enter_in_the_results(dialog)

    answers(monkeypatch, answer_it)
    find_in_stories(main)
    assert the_match_is_selected(main)
    assert main.current_search == Search("dragon", FindOptions())
    assert load_find_settings(main.prefs) == FindSettings(options=FindOptions(), up=True, wrap=False)
    assert load_find_history(main.prefs)[0] == "dragon"


def test_open_and_a_double_click_open_the_story_too(main, monkeypatch, tmp_path):
    the_library(tmp_path, main)

    def with_open(dialog):
        type_and_find(dialog, "sheep")
        assert settled(main, dialog)
        click(dialog.open_button)

    answers(monkeypatch, with_open)
    find_in_stories(main)
    assert the_match_is_selected(main, "sheep")
    main._on_close_story()

    def with_a_double_click(dialog):
        assert run_the_event_loop(dialog.filled, seconds=3.0)
        event = wx.ListEvent(wx.wxEVT_LIST_ITEM_ACTIVATED, dialog.results.GetId())
        event.SetEventObject(dialog.results)
        event.SetIndex(0)
        dialog.results.GetEventHandler().ProcessEvent(event)

    answers(monkeypatch, with_a_double_click)
    find_in_stories(main)
    assert the_match_is_selected(main, "sheep")


def test_enter_in_find_what_is_left_to_the_window_which_searches(main, monkeypatch, tmp_path):
    the_library(tmp_path, main)
    seen = {}

    def answer_it(dialog):
        dialog.query_box.SetValue("dragon")
        dialog.query_box.SetFocus()
        event = wx.KeyEvent(wx.wxEVT_CHAR_HOOK)
        event.SetKeyCode(wx.WXK_RETURN)
        event.SetEventObject(dialog.query_box)
        dialog.GetEventHandler().ProcessEvent(event)
        seen["passed_on"] = event.GetSkipped()
        seen["chosen"] = dialog.chosen
        seen["default"] = dialog.GetDefaultItem() is dialog.find_button

    answers(monkeypatch, answer_it)
    find_in_stories(main)
    assert seen == {"passed_on": True, "chosen": None, "default": True}
    assert main.reader_panel is None


def test_a_story_changed_since_the_search_opens_at_the_first_match_it_has_now(main, monkeypatch, tmp_path):
    root = the_library(tmp_path, main)

    def answer_it(dialog):
        type_and_find(dialog, "dragon")
        assert settled(main, dialog)
        # Hills, rewritten since: its first dragon is now in the second paragraph.
        _write(root, "story1.txt", _story_file("A hill.", "The dragon came back."))
        dialog.results.Select(1)
        press_enter_in_the_results(dialog)

    answers(monkeypatch, answer_it)
    find_in_stories(main)
    assert the_match_is_selected(main)
    assert main.reader_panel.text.GetSelection() == span_of(main.reader_panel, 1, "dragon")
    assert main.heard[-1] == "The dragon came back."


def test_a_story_with_no_match_now_says_so_and_stays_where_it_opened(main, monkeypatch, tmp_path):
    root = the_library(tmp_path, main)

    def answer_it(dialog):
        type_and_find(dialog, "dragon")
        assert settled(main, dialog)
        _write(root, "story1.txt", _story_file("A hill.", "Nothing else."))
        dialog.results.Select(1)
        press_enter_in_the_results(dialog)

    answers(monkeypatch, answer_it)
    find_in_stories(main)
    why = "No match for that in this story now. It has changed since the search."
    assert run_the_event_loop(lambda: why in main.heard, seconds=10.0)
    reader = main.reader_panel
    assert reader.source.title == "Hills"
    start, end = reader.text.GetSelection()
    assert start == end


def test_a_first_match_in_no_paragraph_opens_on_that_blank_line(main, monkeypatch, tmp_path):
    root = _root(tmp_path)
    a_story(root, 1, HILLS, "Hills", "Ann", "First.", "Second, with a dragon.")
    main.library_panel.reload()
    seen = {}

    def answer_it(dialog):
        type_and_find(dialog, r"^\n|dragon", regular_expression=True)
        assert settled(main, dialog)
        seen.update(what_it_shows(dialog))
        press_enter_in_the_results(dialog)

    answers(monkeypatch, answer_it)
    find_in_stories(main)
    assert seen["rows"][0].endswith(": Chapter 1: blank line")
    assert run_the_event_loop(lambda: main.heard and main.heard[-1] == "Blank line.", seconds=10.0)
    reader = main.reader_panel
    start, end = reader.text.GetSelection()
    assert reader.text.GetRange(start, end) == "\n"


def the_story_open_before(main, tmp_path):
    """Another story open in the reader, at a place of its own, with F3's search set: none of which a story that can't be opened may change."""
    from .test_reader_continuous import short
    from .test_reader_tab import a_story as reader_story

    main._show_reader(reader_story(3, short, key="find-in-stories:before"))
    reader = main.reader_panel
    reader._go_to(2, 4)
    main.current_search = Search("before", FindOptions(match_case=True))
    return reader


@pytest.mark.parametrize("how", ["gone", "broken"])
def test_a_story_that_cant_be_opened_says_why_and_leaves_the_story_open_as_it_was(main, monkeypatch, tmp_path, how):
    root = the_library(tmp_path, main)
    before = the_story_open_before(main, tmp_path)
    place = before._place_at(before.text.GetInsertionPoint())
    boxes = []
    monkeypatch.setattr(wx, "MessageBox", lambda message, *args, **kwargs: boxes.append(message) or wx.OK)

    def answer_it(dialog):
        type_and_find(dialog, "dragon")
        assert settled(main, dialog)
        if how == "gone":
            (root / "story1.txt").unlink()
        else:
            # A file the reader can't read: from_file refuses it.
            monkeypatch.setattr("ficary.reader.source.StorySource.from_file", classmethod(lambda cls, *args, **kwargs: (_ for _ in ()).throw(OSError("unreadable"))))
        dialog.results.Select(1)
        press_enter_in_the_results(dialog)

    answers(monkeypatch, answer_it)
    main._select_tab(main.library_panel)
    find_in_stories(main)
    run_the_event_loop(lambda: False, seconds=0.3)
    assert len(boxes) == 1
    assert ("no longer on disk" in boxes[0]) if how == "gone" else ("unreadable" in boxes[0])
    assert main.reader_panel is before
    assert before._place_at(before.text.GetInsertionPoint()) == place
    assert main.current_search == Search("before", FindOptions(match_case=True))


def test_a_story_the_reader_fails_on_isnt_searched_and_f3s_search_stays(main, monkeypatch, tmp_path):
    """The reader putting away the story that was open and then failing on the new one: nothing is searched in a reader that isn't there."""
    from ficary.reader.gui import ReaderPanel

    the_library(tmp_path, main)
    the_story_open_before(main, tmp_path)

    def answer_it(dialog):
        type_and_find(dialog, "dragon")
        assert settled(main, dialog)

        def fails(self, *args, **kwargs):
            raise RuntimeError("the reader failed")

        monkeypatch.setattr(ReaderPanel, "__init__", fails)
        dialog.results.Select(1)
        press_enter_in_the_results(dialog)

    answers(monkeypatch, answer_it)
    main._select_tab(main.library_panel)
    find_in_stories(main)
    run_the_event_loop(lambda: False, seconds=0.3)
    assert main.reader_panel is None
    assert main.said[-1] == "The reader couldn't open this story: the reader failed"
    assert main.current_search == Search("before", FindOptions(match_case=True))


# ── Ficary closing ────────────────────────────────────────────────


def test_a_close_that_is_called_off_lets_the_search_go_on_and_a_download_still_goes_into_it(main, monkeypatch, tmp_path, index_lock_held):
    root = the_library(tmp_path, main)
    start_and_close(main, monkeypatch, "dragon")
    # A library update running, and the answer to the question about it is to stay open.
    monkeypatch.setattr(type(main.library_jobs), "running", property(lambda self: "update"))
    monkeypatch.setattr(main, "_should_confirm_close", lambda: True)
    monkeypatch.setattr(main, "_confirm_close_during_library_job", lambda job: False)
    main.Close()
    assert main
    assert not main.find_in_stories.closing.is_set()
    index_lock_held.release()
    assert run_the_event_loop(lambda: main.find_in_stories.job is None, seconds=30.0)
    assert main.said[-1].startswith('Find in stories: 3 stories have "dragon".')
    # A story downloaded afterwards goes into the search.
    path = a_story(root, 5, "https://example.com/s/5", "Later", "Di", "A late dragon.")
    main._read_into_find(path)
    assert main.find_in_stories._refresher.wait_until_idle()
    with StoryTextIndex(default_db_path()) as index:
        stored = index._connection.execute("SELECT count(*) FROM stories WHERE url = ?", ("https://example.com/s/5",)).fetchone()[0]
    assert stored == 1


def test_once_ficary_is_closing_the_search_stops_and_nothing_comes_to_the_window(main, monkeypatch, tmp_path, index_lock_held):
    """Ficary closing, its window not yet gone: what the search was doing goes nowhere."""
    the_library(tmp_path, main)
    start_and_close(main, monkeypatch, "dragon")
    job = main.find_in_stories.job
    said = len(main.said)
    main.find_in_stories.shut_down()
    index_lock_held.release()
    job.join(10.0)
    assert not job.is_running()
    # Stopped, not finished quietly: it never read the library into a search.
    assert not default_db_path().exists()
    run_the_event_loop(lambda: False, seconds=0.3)
    assert main.said[said:] == []
    # Nothing more is read into the search either.
    main._read_into_find(tmp_path / "lib" / "story1.txt")
    assert main.find_in_stories._refresher is None or main.find_in_stories._refresher.read == 0


def test_a_search_that_ends_just_as_ficary_starts_closing_says_nothing(main, monkeypatch, tmp_path, index_lock_held):
    """What it found is on its way to the main thread when Ficary starts closing, and goes no further."""
    the_library(tmp_path, main)
    start_and_close(main, monkeypatch, "dragon")
    job = main.find_in_stories.job
    ended = []
    real_on_done = job._on_done
    job._on_done = lambda outcome: (ended.append(outcome.kind), real_on_done(outcome))
    on_the_way = []
    with monkeypatch.context() as held_back:
        held_back.setattr(wx, "CallAfter", lambda function, *args, **kwargs: on_the_way.append((function, args, kwargs)))
        index_lock_held.release()
        job.join(30.0)
    assert not job.is_running()
    assert ended == [find_job.FOUND]
    said = len(main.said)
    main.find_in_stories.shut_down()
    for function, args, kwargs in on_the_way:
        function(*args, **kwargs)
    assert [line for line in main.said[said:] if "Find in stories" in line or "dragon" in line] == []
    assert main.find_in_stories.outcome is None


def test_closing_ficary_stops_a_search_left_running(main, monkeypatch, tmp_path, index_lock_held):
    the_library(tmp_path, main)
    start_and_close(main, monkeypatch, "dragon")
    finder = main.find_in_stories
    job = finder.job
    # Ficary closed, with nothing to ask first.
    monkeypatch.setattr(main, "_should_confirm_close", lambda: False)
    main.Close()
    assert run_the_event_loop(lambda: not main, seconds=5.0)
    assert finder.closing.is_set()
    index_lock_held.release()
    job.join(10.0)
    assert not job.is_running()
    assert not default_db_path().exists()


def test_what_a_search_sends_after_the_main_window_has_gone_goes_nowhere(main, monkeypatch, tmp_path):
    finder = main.find_in_stories
    arrived = []
    main._clip_timer.Stop()
    main.Destroy()
    run_the_event_loop(lambda: not main, seconds=5.0)
    finder._hop(arrived.append, "late")
    run_the_event_loop(lambda: False, seconds=0.3)
    assert arrived == []


# ── stories just saved go into the search ─────────────────────────


def test_a_download_recorded_in_the_library_is_read_into_the_search(main, monkeypatch, tmp_path):
    root = the_library(tmp_path, main)
    answers(monkeypatch, search_for(main, "sheep"))
    find_in_stories(main)
    path = _write(root, "story5.txt", _story_file("A wolf among the sheep."))

    def record(path, *, library_root=None, adult_root=None, **kwargs):
        # As a download Ficary made is recorded: under its story's address.
        _add(root, "https://example.com/s/5", "story5.txt", title="Wolf", author="Ed")
        return True

    monkeypatch.setattr("ficary.library.scanner.record_downloaded_file", record)
    main._auto_index_download(str(path))
    refresher = main.find_in_stories._refresher
    assert refresher is not None and refresher.wait_until_idle()
    assert refresher.read == 1


def test_a_download_left_out_of_the_library_isnt_read_into_the_search(main, monkeypatch, tmp_path):
    fed = []
    monkeypatch.setattr(main, "_read_into_find", fed.append)
    monkeypatch.setattr("ficary.library.scanner.record_downloaded_file", lambda *args, **kwargs: False)
    main._auto_index_download(str(tmp_path / "elsewhere.txt"))
    assert fed == []


def test_a_story_a_library_update_saves_is_read_into_the_search(main, monkeypatch, tmp_path):
    root = the_library(tmp_path, main)
    fed = []
    monkeypatch.setattr(main, "_read_into_find", fed.append)
    saved = root / "story1.txt"
    monkeypatch.setattr(library_jobs, "build_refresh_queue", lambda *args, **kwargs: ([{"url": HILLS, "path": str(saved)}], []))

    def run_update_queue(queue, *args, on_download_complete=None, **kwargs):
        on_download_complete(HILLS, saved)

    monkeypatch.setattr(cli, "_run_update_queue", run_update_queue)
    jobs = library_jobs.LibraryJobs(main, main.prefs)
    jobs._update_one_root(root, force=False, refetch_all=False, recheck_interval=0, cancel_event=threading.Event())
    assert fed == [saved]
