"""Royal Road's search form: a Browse box that decides whether the form searches or shows one of the site's lists, and a Genre box that narrows either.

Matt, 2026-12-05: "there doesn't seem to be an easy way to search rr by category or trending or whatever." The lists were one filter among the others, three boxes after the query. Everything on the form was sent with a list, though the site takes a genre with a list and nothing else, so a list came back looking as if the tags and the status had counted. A title typed with a list chosen put the Browse box back to the search without a word. And a search with nothing to search for did nothing on the form at all: its one line went to the status pane.

Now the Browse and Genre boxes come straight after the query box. With a list chosen, everything a list takes no notice of is switched off, its label too, and left out of what is sent; a line under the box says which state the form is in, and one sentence is spoken when it changes.
"""

from __future__ import annotations

import json
import logging
import os
import threading

import pytest

wx = pytest.importorskip("wx")

if not os.environ.get("DISPLAY"):
    pytest.skip("search form tests need a display (run under xvfb-run -a)", allow_module_level=True)

from ficary import gui, gui_royalroad_form, gui_search, search  # noqa: E402
from ficary.gui_royalroad_form import (  # noqa: E402
    LINE_FOR_THE_SEARCH,
    SAID_WHEN_A_LIST_IS_CHOSEN,
    SAID_WHEN_THE_SEARCH_IS_CHOSEN,
    entries_the_picker_cannot_show,
    saved_state_as_this_version_reads_it,
)
from ficary.search import RR_GENRES, RR_LISTS, RR_SEARCH_NOT_A_LIST  # noqa: E402

STORY = {"title": "A Story", "url": "https://www.royalroad.com/fiction/1/a-story", "author": ""}

# The boxes a list switches off, by the name a screen reader says for each.
OFF_ON_A_LIST = ["Search Royal Road query", "Status", "Type", "Sort by", "Min words", "Max words", "Min rating", "Tags", "Warnings"]


def pump(rounds: int = 20) -> None:
    for _ in range(rounds):
        wx.Yield()


@pytest.fixture
def main(wx_app, monkeypatch):
    """The main window, with what it writes to its status pane kept in ``main.said`` and what the screen reader is told at once in ``main.replied``."""
    frame = gui.MainFrame()
    frame.said = []
    frame._log = frame.said.append
    frame.replied = []
    monkeypatch.setattr("ficary.announce.announce", frame.replied.append)
    yield frame
    if frame:
        frame.Destroy()
    pump(5)


@pytest.fixture
def form(main):
    """Royal Road's form on the Search tab."""
    return main._open_search("royalroad").panel_for("royalroad")


class Searches:
    """Stands in for the search itself, and keeps what each search was asked for."""

    def __init__(self):
        self.asked = []
        self.done = threading.Event()

    def __call__(self, search_function, query, **named):
        self.asked.append({"query": query, "limit": named.pop("limit"), "start_page": named.pop("start_page"), "filters": named})
        self.done.set()
        return search.SearchPage([dict(STORY)], exhausted=True), 2


@pytest.fixture
def searches(monkeypatch):
    stand_in = Searches()
    monkeypatch.setattr("ficary.search.fetch_until_limit", stand_in)
    return stand_in


def let_it_finish(form, searches) -> None:
    """Wait for the search the form started, and for its results to be shown."""
    assert searches.done.wait(3)
    for _ in range(40):
        pump(5)
        if not form.searching:
            return
        threading.Event().wait(0.02)


def choose(choice, entry: str) -> None:
    """Choose ``entry`` in a drop-down box, as arrowing to it does."""
    number = choice.FindString(entry)
    assert number != wx.NOT_FOUND, f"{entry!r} is not in the box"
    choice.SetSelection(number)
    event = wx.CommandEvent(wx.wxEVT_CHOICE, choice.GetId())
    event.SetEventObject(choice)
    event.SetInt(number)
    choice.GetEventHandler().ProcessEvent(event)


def press(control, key_code: int) -> wx.KeyEvent:
    """Send ``control`` a key the way the keyboard does, before the control itself sees it. Returns the event, which says whether it was left for the control."""
    event = wx.KeyEvent(wx.wxEVT_CHAR_HOOK)
    event.SetKeyCode(key_code)
    event.SetEventObject(control)
    control.GetEventHandler().ProcessEvent(event)
    return event


def named(form, name: str):
    """The box on the form a screen reader calls ``name``."""
    found = [child for child in form.GetChildren() if child.GetName() == name]
    assert len(found) == 1, f"{len(found)} boxes are called {name!r}"
    return found[0]


def switched_off(form) -> list[str]:
    """The names of the boxes the form has switched off, in Tab order, leaving out its buttons."""
    return [
        child.GetName() for child in form.GetChildren()
        if isinstance(child, (wx.TextCtrl, wx.Choice)) and not child.IsThisEnabled()
    ]


# ── Where the boxes are ───────────────────────────────────────────


def test_browse_and_genre_come_straight_after_the_query_and_its_search_button(form):
    """Tab order is the order the boxes were made in. The lists were the first of the filters, with the genres four rows down among the pickers."""
    reached_by_tab = [child for child in form.GetChildren() if isinstance(child, (wx.TextCtrl, wx.Choice, wx.Button)) and child.IsShown()]
    names = [child.GetLabel().replace("&", "") if isinstance(child, wx.Button) else child.GetName() for child in reached_by_tab]
    assert names[:4] == ["Search Royal Road query", "Search", "Browse", "Genre"]


def test_the_browse_box_offers_the_search_and_then_the_sites_lists(form):
    browse = form.filter_ctrls["list"]
    assert browse.GetStrings() == list(RR_LISTS)
    assert browse.GetStrings()[0] == RR_SEARCH_NOT_A_LIST
    assert browse.GetSelection() == 0


def test_the_genre_box_offers_one_genre_at_a_time(form):
    genre = form.filter_ctrls["genre"]
    assert genre.GetStrings() == ["any"] + list(RR_GENRES)
    assert genre.GetSelection() == 0


def test_the_boxes_the_site_takes_no_notice_of_are_gone(form):
    """Royal Road counts in pages either way, and the search turns the Min and Max words boxes into pages itself, so a second pair of boxes in pages said the same thing twice. The Genres picker is the Genre box now."""
    assert sorted(form.text_ctrls) == ["max_words", "min_rating", "min_words", "tags_picked", "warnings"]
    assert sorted(form.filter_ctrls) == ["genre", "list", "order_by", "status", "type"]


def test_the_three_number_boxes_share_a_row(form):
    """Two to a row left Min rating on a row of its own."""
    heights = {form.text_ctrls[key].GetPosition().y for key in ("min_words", "max_words", "min_rating")}
    assert len(heights) == 1


# ── What a list switches off ──────────────────────────────────────


def test_a_list_switches_off_everything_it_takes_no_notice_of(form):
    assert switched_off(form) == []
    choose(form.filter_ctrls["list"], "Trending")
    assert switched_off(form) == OFF_ON_A_LIST
    # What a list does use, and the button that asks for it.
    assert form.filter_ctrls["list"].IsThisEnabled()
    assert form.filter_ctrls["genre"].IsThisEnabled()
    assert form.search_btn.IsThisEnabled()


def test_a_list_switches_off_the_pick_buttons_and_the_labels_too(form):
    """A label left on keeps its Alt letter, and on Windows that letter then moves the cursor to whatever comes after the label: the next box along, which is not the one it names."""
    choose(form.filter_ctrls["list"], "Best Rated")
    assert not form.query_label.IsThisEnabled()
    for key in ("status", "type", "order_by", "min_words", "max_words", "min_rating", "tags_picked", "warnings"):
        assert not form.label_ctrls[key].IsThisEnabled(), key
    for key in ("tags_picked", "warnings"):
        assert not form.picker_buttons[key].IsThisEnabled(), key
    for key in ("list", "genre"):
        assert form.label_ctrls[key].IsThisEnabled(), key


def test_going_back_to_the_search_switches_everything_on_again(form):
    choose(form.filter_ctrls["list"], "Trending")
    choose(form.filter_ctrls["list"], RR_SEARCH_NOT_A_LIST)
    assert switched_off(form) == []
    assert form.query_label.IsThisEnabled()
    assert all(label.IsThisEnabled() for label in form.label_ctrls.values())
    assert all(button.IsThisEnabled() for button in form.picker_buttons.values())


def test_what_was_typed_in_a_box_is_still_there_when_it_comes_back_on(form):
    form.query_ctrl.SetValue("dragons")
    form.text_ctrls["tags_picked"].SetValue("LitRPG")
    choose(form.filter_ctrls["list"], "Trending")
    choose(form.filter_ctrls["list"], RR_SEARCH_NOT_A_LIST)
    assert form.query_ctrl.GetValue() == "dragons"
    assert form.text_ctrls["tags_picked"].GetValue() == "LitRPG"


def test_the_line_under_the_box_says_which_state_the_form_is_in(form):
    line = form.rr_mode_line
    assert line.unwrapped_label() == LINE_FOR_THE_SEARCH == "Searching all stories. The query and every filter apply."
    choose(form.filter_ctrls["list"], "Rising Stars")
    assert line.unwrapped_label() == "The Rising Stars list. Only Genre applies: the query and the other filters are off."
    choose(form.filter_ctrls["list"], RR_SEARCH_NOT_A_LIST)
    assert line.unwrapped_label() == LINE_FOR_THE_SEARCH


def test_the_change_is_spoken_once_and_one_list_to_another_says_nothing_more(main, form):
    """A box switched off is one the Tab key no longer stops at, and a screen reader gives no other sign of it."""
    browse = form.filter_ctrls["list"]
    choose(browse, "Best Rated")
    assert main.replied == [SAID_WHEN_A_LIST_IS_CHOSEN]
    assert SAID_WHEN_A_LIST_IS_CHOSEN == "A list takes a genre and nothing else. The query and the other filters are off."
    # Arrowing on through the lists: the box says each name itself.
    choose(browse, "Trending")
    choose(browse, "Ongoing Fictions")
    assert main.replied == [SAID_WHEN_A_LIST_IS_CHOSEN]
    choose(browse, RR_SEARCH_NOT_A_LIST)
    assert main.replied == [SAID_WHEN_A_LIST_IS_CHOSEN, SAID_WHEN_THE_SEARCH_IS_CHOSEN]


# ── What is sent ──────────────────────────────────────────────────


def test_a_list_is_asked_for_with_its_genre_and_nothing_else(main, form, searches):
    """Everything on the form used to be sent with a list, and the title box with it."""
    form.query_ctrl.SetValue("dragons")
    form.filter_ctrls["status"].SetStringSelection("ongoing")
    form.text_ctrls["tags_picked"].SetValue("LitRPG")
    form.text_ctrls["min_words"].SetValue("50000")
    choose(form.filter_ctrls["list"], "Trending")
    choose(form.filter_ctrls["genre"], "Fantasy")
    form._on_search()
    let_it_finish(form, searches)
    assert searches.asked == [{"query": "", "limit": 20, "start_page": 1, "filters": {"list": "Trending", "genre": "Fantasy"}}]
    assert "Loading Royal Road's Trending list, Fantasy only." in main.said


def test_a_title_left_in_the_box_no_longer_turns_the_list_off(form, searches):
    """It put the Browse box back to the search without a word, so the list that was asked for never came."""
    form.query_ctrl.SetValue("dragons")
    choose(form.filter_ctrls["list"], "Rising Stars")
    form._on_search()
    let_it_finish(form, searches)
    assert form.filter_ctrls["list"].GetStringSelection() == "Rising Stars"
    assert searches.asked[0]["query"] == ""
    assert form.last_query == ""
    # Kept for when the form goes back to the search.
    assert form.query_ctrl.GetValue() == "dragons"


def test_a_search_sends_the_title_and_every_filter(form, searches):
    form.query_ctrl.SetValue("dragons")
    form.filter_ctrls["status"].SetStringSelection("ongoing")
    choose(form.filter_ctrls["genre"], "Horror")
    form.text_ctrls["tags_picked"].SetValue("LitRPG, Magic")
    form.text_ctrls["warnings"].SetValue("Profanity")
    form.text_ctrls["min_words"].SetValue("50000")
    form._on_search()
    let_it_finish(form, searches)
    assert searches.asked == [{
        "query": "dragons", "limit": 20, "start_page": 1,
        "filters": {"genre": "Horror", "status": "ongoing", "min_words": "50000", "tags_picked": "LitRPG, Magic", "warnings": "Profanity"},
    }]


def test_a_genre_alone_is_enough_to_search_on(form, searches):
    """The list of what makes a search without a title named the Genres picker, which is gone."""
    choose(form.filter_ctrls["genre"], "Mystery")
    form._on_search()
    let_it_finish(form, searches)
    assert searches.asked == [{"query": "", "limit": 20, "start_page": 1, "filters": {"genre": "Mystery"}}]


def test_royal_road_is_asked_for_a_page_of_its_own_size(form, searches):
    """Twenty stories to a page: asking for the usual twenty-five fetched a second page for five more, and every request is one more chance of a Cloudflare challenge."""
    form.query_ctrl.SetValue("dragons")
    form._on_search()
    let_it_finish(form, searches)
    assert searches.asked[0]["limit"] == 20


def test_another_site_is_still_asked_for_twenty_five(main, searches):
    wattpad = main._open_search("wattpad").panel_for("wattpad")
    wattpad.query_ctrl.SetValue("dragons")
    wattpad._on_search()
    let_it_finish(wattpad, searches)
    assert searches.asked[0]["limit"] == 25


# ── Enter ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("box", ["list", "genre"])
def test_enter_in_the_browse_or_genre_box_searches(form, monkeypatch, box):
    """Enter searched from the query box only, and a list switches the query box off."""
    searched = []
    monkeypatch.setattr(form, "_on_search", lambda: searched.append("searched"))
    event = press(form.filter_ctrls[box], wx.WXK_RETURN)
    assert searched == ["searched"]
    assert not event.GetSkipped()


def test_any_other_key_is_left_to_the_box(form, monkeypatch):
    searched = []
    monkeypatch.setattr(form, "_on_search", lambda: searched.append("searched"))
    for key_code in (wx.WXK_DOWN, wx.WXK_SPACE, ord("T")):
        assert press(form.filter_ctrls["list"], key_code).GetSkipped()
    assert searched == []


def test_enter_with_the_boxs_own_list_open_is_left_to_the_box(form, monkeypatch):
    """On Windows Enter then picks from the list. The press is real on the Windows runner (tests/test_royalroad_form_on_windows.py); here the question is answered for it."""
    searched = []
    monkeypatch.setattr(form, "_on_search", lambda: searched.append("searched"))
    monkeypatch.setattr(gui_royalroad_form, "_its_list_is_open", lambda choice: True)
    assert press(form.filter_ctrls["list"], wx.WXK_RETURN).GetSkipped()
    assert searched == []


class SearchThatWaits(Searches):
    """A search that stays running until it is told it may finish."""

    def __init__(self):
        super().__init__()
        self.may_finish = threading.Event()

    def __call__(self, search_function, query, **named):
        answer = super().__call__(search_function, query, **named)
        self.may_finish.wait(5)
        return answer


def test_enter_while_the_search_is_running_starts_no_second_one(main, form, monkeypatch):
    """Enter in the Browse box goes the way Enter in the query box goes, so it is held to the same rule: one search at a time, and a word about why. A list that is being tried again after a refusal can run for several seconds, long enough to press Enter twice."""
    running = SearchThatWaits()
    monkeypatch.setattr("ficary.search.fetch_until_limit", running)
    browse = form.filter_ctrls["list"]
    choose(browse, "Trending")
    try:
        press(browse, wx.WXK_RETURN)
        assert running.done.wait(3)
        pump()
        assert form.searching
        main.replied.clear()

        press(browse, wx.WXK_RETURN)
        pump()
        assert len(running.asked) == 1
        assert main.replied == [gui_search.SEARCH_WAITS_MESSAGE]
        assert form.summary_ctrl.GetValue() == gui_search.SEARCH_WAITS_MESSAGE
    finally:
        running.may_finish.set()
    let_it_finish(form, running)
    assert len(running.asked) == 1
    assert form.results_ctrl.GetItemCount() == 1


# ── Nothing to search for ─────────────────────────────────────────


def test_a_search_with_nothing_to_search_for_says_so_on_the_form(main, form, searches):
    """It did nothing at all where it was pressed: its one line, "Error: Please enter a search query.", went to the status pane."""
    form._on_search()
    pump()
    assert searches.asked == []
    message = (
        "Nothing to search for yet. Type a title in the Query box, choose a genre or another filter, "
        "or choose one of Royal Road's lists in the Browse box."
    )
    assert form.summary_ctrl.GetValue() == message
    assert main.replied == [message]
    assert main.said == [message]
    assert not form.searching


@pytest.mark.parametrize("site_key", ["ffn", "ao3", "wattpad", "erotica"])
def test_every_site_answers_an_empty_search_on_its_own_form(main, searches, site_key):
    panel = main._open_search(site_key).panel_for(site_key)
    panel._on_search()
    pump()
    assert searches.asked == []
    said = panel.summary_ctrl.GetValue()
    assert said.startswith("Nothing to search for yet. Type something in the Query box")
    assert main.replied == [said]


# ── Where the cursor goes ─────────────────────────────────────────


def test_the_cursor_arrives_in_the_query_box_or_in_browse_when_a_list_has_the_query_off(form):
    """Ctrl+3 puts the cursor in the query box, as on every site. A box that is switched off can't take it: it stayed wherever it was, which can be a site out of sight."""
    assert form._first_box() is form.query_ctrl
    choose(form.filter_ctrls["list"], "Trending")
    assert form._first_box() is form.filter_ctrls["list"]


def test_arriving_puts_the_cursor_there(form, monkeypatch):
    landed = []
    monkeypatch.setattr(form.query_ctrl, "SetFocus", lambda: landed.append("query"))
    monkeypatch.setattr(form.filter_ctrls["list"], "SetFocus", lambda: landed.append("browse"))
    # Arriving from somewhere else: the cursor is on none of the form's boxes.
    monkeypatch.setattr(wx.Window, "FindFocus", staticmethod(lambda: None))
    form.focus_query()
    choose(form.filter_ctrls["list"], "Trending")
    form.focus_query()
    assert landed == ["query", "browse"]


def test_the_query_box_switched_off_under_the_cursor_sends_it_to_browse(form, monkeypatch):
    """The cursor was sent to the first box on the form, which was the query box itself, a moment before it went off."""
    landed = []
    monkeypatch.setattr(form.query_ctrl, "SetFocus", lambda: landed.append("query"))
    monkeypatch.setattr(form.filter_ctrls["list"], "SetFocus", lambda: landed.append("browse"))
    monkeypatch.setattr(wx.Window, "FindFocus", staticmethod(lambda: form.query_ctrl))
    choose(form.filter_ctrls["list"], "Trending")
    assert landed == ["browse"]


def test_a_button_switched_off_under_the_cursor_sends_it_to_browse_on_a_list(form, monkeypatch):
    """With no results to go to, the cursor used to be sent to the query box, which a list has switched off: on Windows it then moved on by itself, out of the form."""
    choose(form.filter_ctrls["list"], "Trending")
    landed = []
    monkeypatch.setattr(form.query_ctrl, "SetFocus", lambda: landed.append("query"))
    monkeypatch.setattr(form.filter_ctrls["list"], "SetFocus", lambda: landed.append("browse"))
    monkeypatch.setattr(wx.Window, "FindFocus", staticmethod(lambda: form.search_btn))
    form._set_enabled(form.search_btn, False)
    assert landed == ["browse"]


# ── What is kept for next time ────────────────────────────────────


def open_with_saved(monkeypatch, saved: dict):
    """The main window and Royal Road's form, opened as if ``saved`` were what the settings held for it."""
    frame = gui.MainFrame()
    key = gui_search.SearchPanel._PREF_KEY_BY_SITE["royalroad"]
    real_get = frame.prefs.get
    monkeypatch.setattr(frame.prefs, "get", lambda asked, default=None: json.dumps(saved) if asked == key else real_get(asked, default))
    return frame, frame._open_search("royalroad").panel_for("royalroad")


def test_the_list_and_genre_are_kept_and_come_back_with_the_boxes_switched_off(main, form, monkeypatch):
    choose(form.filter_ctrls["list"], "Trending")
    choose(form.filter_ctrls["genre"], "Fantasy")
    form.save_state()
    saved = json.loads(main.prefs.get(gui_search.SearchPanel._PREF_KEY_BY_SITE["royalroad"]))
    assert saved["filters"]["list"] == "Trending"
    assert saved["filters"]["genre"] == "Fantasy"

    frame, again = open_with_saved(monkeypatch, saved)
    try:
        assert again.filter_ctrls["list"].GetStringSelection() == "Trending"
        assert again.filter_ctrls["genre"].GetStringSelection() == "Fantasy"
        assert switched_off(again) == OFF_ON_A_LIST
        assert again.rr_mode_line.unwrapped_label() == "The Trending list. Only Genre applies: the query and the other filters are off."
        assert again._first_box() is again.filter_ctrls["list"]
    finally:
        frame.Destroy()


def test_what_an_earlier_version_saved_comes_back_in_the_boxes_this_one_has(wx_app, monkeypatch):
    saved = {
        "filters": {"list": "active popular", "status": "complete", "type": "original"},
        "text": {"genres": "Fantasy, Horror", "tags_picked": "Harem, LitRPG", "warnings": "Gore", "min_pages": "100", "max_words": "90000"},
        "checks": {},
    }
    frame, form = open_with_saved(monkeypatch, saved)
    try:
        assert form.filter_ctrls["list"].GetStringSelection() == "Ongoing Fictions"
        assert form.filter_ctrls["genre"].GetStringSelection() == "Fantasy"
        assert form.filter_ctrls["status"].GetStringSelection() == "completed"
        assert form.filter_ctrls["type"].GetStringSelection() == "original"
        assert form.text_ctrls["tags_picked"].GetValue() == "Multiple Lovers, LitRPG, Horror"
        assert form.text_ctrls["warnings"].GetValue() == "Graphic Violence"
        assert form.text_ctrls["min_words"].GetValue() == "27500"
        assert form.text_ctrls["max_words"].GetValue() == "90000"
    finally:
        frame.Destroy()


@pytest.mark.parametrize(
    "saved_as, now",
    [
        ("search", RR_SEARCH_NOT_A_LIST),
        ("best rated", "Best Rated"),
        ("trending", "Trending"),
        ("active popular", "Ongoing Fictions"),
        ("weekly popular", "Popular This Week"),
        ("latest updates", "Latest Updates"),
        ("new releases", "Newest Fictions"),
        ("complete", "Complete"),
        ("rising stars", "Rising Stars"),
        # Royal Road has no monthly list any more: the weekly one is the nearest.
        ("monthly popular", "Popular This Week"),
    ],
)
def test_every_list_an_earlier_version_could_save_has_a_name_now(saved_as, now):
    assert saved_state_as_this_version_reads_it({"filters": {"list": saved_as}})["filters"].get("list") == now


def test_a_list_that_was_never_one_is_left_out():
    assert "list" not in saved_state_as_this_version_reads_it({"filters": {"list": "nonsense"}})["filters"]


def test_the_first_saved_genre_goes_to_the_genre_box_and_the_rest_join_the_tags():
    """A list takes one genre. The search counts a genre typed among the tags the same as a tag, so none is lost: not the second genre, not the one already typed among the tags, and not the entry that was never a genre."""
    state = saved_state_as_this_version_reads_it({"text": {"genres": "sci-fi, Fantasy, made_up, Horror", "tags_picked": "LitRPG, fantasy"}})
    assert state["filters"].get("genre") == "Sci-fi"
    assert state["text"]["tags_picked"] == "LitRPG, fantasy, made_up, Horror"
    assert "genres" not in state["text"]


def test_saved_genres_that_are_none_of_royal_roads_all_join_the_tags():
    state = saved_state_as_this_version_reads_it({"text": {"genres": "made_up, another"}})
    assert "genre" not in state["filters"]
    assert state["text"]["tags_picked"] == "made_up, another"


def test_a_bound_saved_in_pages_becomes_the_same_bound_in_words():
    """275 words to the page, the rate Royal Road's own word counts are worked out at."""
    state = saved_state_as_this_version_reads_it({"text": {"min_pages": "200", "max_pages": "1000"}})
    assert state["text"].get("min_words") == "55000"
    assert state["text"].get("max_words") == "275000"
    assert "min_pages" not in state["text"] and "max_pages" not in state["text"]


@pytest.mark.parametrize(
    "saved, box, kept",
    [
        # 200 pages are 55,000 words, and 1,000 pages are 275,000.
        ({"min_words": "50000", "min_pages": "200"}, "min_words", "55000"),
        ({"min_words": "60000", "min_pages": "200"}, "min_words", "60000"),
        ({"max_words": "300000", "max_pages": "1000"}, "max_words", "275000"),
        ({"max_words": "100000", "max_pages": "1000"}, "max_words", "100000"),
    ],
)
def test_saved_in_words_and_in_pages_the_tighter_bound_is_kept(saved, box, kept):
    assert saved_state_as_this_version_reads_it({"text": saved})["text"][box] == kept


def test_pages_that_are_not_a_number_change_nothing():
    state = saved_state_as_this_version_reads_it({"text": {"min_words": "50000", "min_pages": "lots", "max_pages": ""}})
    assert state["text"]["min_words"] == "50000"
    assert "max_words" not in state["text"]


@pytest.mark.parametrize("written", ["+200", " 200 ", "0200"])
def test_a_saved_bound_is_a_number_whenever_the_search_takes_it_for_one(written):
    """The search reads "+200" as 200. Here it was read as no number, so a bound saved that way went when the Min pages box did."""
    assert search._rr_positive_int(written, "min_pages") == 200
    state = saved_state_as_this_version_reads_it({"text": {"min_pages": written}})
    assert state["text"] == {"min_words": "55000"}


@pytest.mark.parametrize("written", ["\N{SUPERSCRIPT TWO}", "-5", "1.5", "five"])
def test_a_saved_bound_the_search_would_refuse_is_left_out_and_stops_nothing(written):
    """A superscript two is a digit to ``str.isdigit`` and no number to ``int``. It was let through by the one and raised in the other, while the form was being built."""
    with pytest.raises(ValueError):
        search._rr_positive_int(written, "min_pages")
    state = saved_state_as_this_version_reads_it({"text": {"min_words": "50000", "min_pages": written, "max_pages": written}})
    assert state["text"] == {"min_words": "50000"}


def test_a_bound_in_pages_takes_the_place_of_one_in_words_that_is_no_number():
    state = saved_state_as_this_version_reads_it({"text": {"min_words": "\N{SUPERSCRIPT TWO}", "min_pages": "200"}})
    assert state["text"] == {"min_words": "55000"}


def open_on(main, monkeypatch, saved: dict):
    """Royal Road's form, opened in ``main`` as if ``saved`` were what the settings held for it."""
    key = gui_search.SearchPanel._PREF_KEY_BY_SITE["royalroad"]
    real_get = main.prefs.get
    monkeypatch.setattr(main.prefs, "get", lambda asked, default=None: json.dumps(saved) if asked == key else real_get(asked, default))
    return main._open_search("royalroad").panel_for("royalroad")


def test_the_form_opens_on_a_saved_bound_that_is_a_digit_and_no_number(main, monkeypatch):
    """The settings are read while the form is built. What raised there left Royal Road's search unable to open until the settings were cleared by hand."""
    form = open_on(main, monkeypatch, {"text": {"min_pages": "\N{SUPERSCRIPT TWO}", "min_words": "50000"}})
    assert form.text_ctrls["min_words"].GetValue() == "50000"


def test_settings_that_cannot_be_brought_up_to_date_are_left_out_and_the_form_still_opens(main, monkeypatch, caplog):
    """Whatever else a saved value may one day do to that step, the worst it does is lose the settings. They are left out whole, as settings that are no JSON are, and the status pane says so."""
    def cannot(state):
        raise RuntimeError("a saved value this step was not written for")

    monkeypatch.setattr(gui_search, "saved_state_as_this_version_reads_it", cannot)
    with caplog.at_level(logging.DEBUG, logger="ficary.gui_search"):
        form = open_on(main, monkeypatch, {"filters": {"genre": "Horror"}, "text": {"min_words": "50000"}})
    assert form.filter_ctrls["genre"].GetStringSelection() == "any"
    assert form.text_ctrls["min_words"].GetValue() == ""
    said = [(record.levelname, record.getMessage(), record.exc_info is not None) for record in caplog.records]
    assert said == [
        # The line the status pane shows carries no traceback: the pane would print every line of one.
        ("WARNING", "Royal Road's saved search settings could not be read, so its search form has opened without them.", False),
        ("DEBUG", "What stopped Royal Road's saved search settings being read", True),
    ]


def what_the_form_saves(main, form) -> dict:
    form.save_state()
    return json.loads(main.prefs.get(gui_search.SearchPanel._PREF_KEY_BY_SITE["royalroad"]))


def test_what_this_version_saves_is_read_back_unchanged(main, form):
    """Settings are read through the same step every time, new ones too, so it must leave new ones alone. Twice: the form as it opens, and with every box filled in."""
    as_it_opens = what_the_form_saves(main, form)
    assert as_it_opens["filters"]["list"] == RR_SEARCH_NOT_A_LIST
    assert as_it_opens["filters"]["genre"] == "any"
    assert saved_state_as_this_version_reads_it(as_it_opens) == as_it_opens

    choose(form.filter_ctrls["genre"], "Fantasy")
    form.filter_ctrls["status"].SetStringSelection("ongoing")
    form.filter_ctrls["type"].SetStringSelection("original")
    form.text_ctrls["min_words"].SetValue("50000")
    form.text_ctrls["max_words"].SetValue("900000")
    form.text_ctrls["min_rating"].SetValue("4")
    # A genre typed among the tags as well as chosen in the Genre box stays where it was typed.
    form.text_ctrls["tags_picked"].SetValue("LitRPG, Fantasy, Magic")
    form.text_ctrls["warnings"].SetValue("Profanity")
    choose(form.filter_ctrls["list"], "Trending")
    filled_in = what_the_form_saves(main, form)
    assert filled_in["filters"]["list"] == "Trending"
    assert filled_in["text"]["tags_picked"] == "LitRPG, Fantasy, Magic"
    assert saved_state_as_this_version_reads_it(filled_in) == filled_in


def test_every_box_comes_back_as_it_was_saved(main, form, monkeypatch):
    choose(form.filter_ctrls["genre"], "Horror")
    form.filter_ctrls["status"].SetStringSelection("hiatus")
    form.filter_ctrls["type"].SetStringSelection("fanfiction")
    form.text_ctrls["min_words"].SetValue("50000")
    form.text_ctrls["max_words"].SetValue("900000")
    form.text_ctrls["min_rating"].SetValue("4")
    form.text_ctrls["tags_picked"].SetValue("LitRPG, Magic")
    form.text_ctrls["warnings"].SetValue("Profanity")
    saved = what_the_form_saves(main, form)

    frame, again = open_with_saved(monkeypatch, saved)
    try:
        assert {key: box.GetStringSelection() for key, box in again.filter_ctrls.items()} == {
            "list": RR_SEARCH_NOT_A_LIST, "genre": "Horror", "status": "hiatus", "type": "fanfiction",
            # A sort belongs to the search it was chosen for, and is not brought back.
            "order_by": again.filter_ctrls["order_by"].GetString(0),
        }
        assert {key: box.GetValue() for key, box in again.text_ctrls.items()} == {
            "min_words": "50000", "max_words": "900000", "min_rating": "4", "tags_picked": "LitRPG, Magic", "warnings": "Profanity",
        }
        assert switched_off(again) == []
    finally:
        frame.Destroy()


@pytest.mark.parametrize("damaged", [{"filters": ["status"], "text": "words"}, {"filters": None}, {"text": {"genres": 5, "min_pages": ["1"]}}, {}])
def test_settings_of_the_wrong_shape_are_read_as_not_saved(damaged):
    state = saved_state_as_this_version_reads_it(damaged)
    assert isinstance(state["filters"], dict)
    assert isinstance(state["text"], dict)


# ── The pickers ───────────────────────────────────────────────────


class PickerThatPicks:
    """Stands in for the tick-list window, closed with OK on ``picked``."""

    picked: list = []
    opened_with: dict = {}

    def __init__(self, parent, title, options, initial=()):
        PickerThatPicks.opened_with = {"title": title, "options": list(options), "initial": list(initial)}

    def ShowModal(self):
        return wx.ID_OK

    def picked_labels(self):
        return list(PickerThatPicks.picked)

    def Destroy(self):
        pass


def test_the_picker_leaves_in_the_box_what_it_has_no_entry_for(form, monkeypatch):
    """A genre typed among the tags, or a tag Royal Road has added since: the picker can't show either, and closing it with OK used to drop them."""
    monkeypatch.setattr(gui_search, "MultiPickerDialog", PickerThatPicks)
    PickerThatPicks.picked = ["LitRPG", "Magic"]
    box = form.text_ctrls["tags_picked"]
    box.SetValue("LitRPG, Horror, brand_new_tag")
    form._open_multi_picker(box, "Pick Royal Road tags", form.multi_options["tags_picked"])
    assert PickerThatPicks.opened_with["initial"] == ["LitRPG", "Horror", "brand_new_tag"]
    assert box.GetValue() == "LitRPG, Magic, Horror, brand_new_tag"


def test_an_entry_the_picker_does_have_is_dropped_when_it_is_unticked(form, monkeypatch):
    monkeypatch.setattr(gui_search, "MultiPickerDialog", PickerThatPicks)
    PickerThatPicks.picked = ["Magic"]
    box = form.text_ctrls["tags_picked"]
    box.SetValue("litrpg, Magic")
    form._open_multi_picker(box, "Pick Royal Road tags", form.multi_options["tags_picked"])
    assert box.GetValue() == "Magic"


def test_entries_are_told_apart_whatever_their_capitals():
    assert entries_the_picker_cannot_show(["litrpg", "Horror", "MAGIC"], ["LitRPG", "Magic"]) == ["Horror"]


def test_each_pick_button_says_what_it_picks(form):
    assert form.picker_buttons["tags_picked"].GetLabel() == "Pic&k tags..."
    assert form.picker_buttons["warnings"].GetLabel() == "Pi&ck warnings..."


def test_another_sites_picker_is_as_it_was(main, monkeypatch):
    """Only Royal Road's picker keeps what it has no entry for. The erotica form's entries carry a count that changes with the site chosen, and that form's own code takes out the ones that no longer fit."""
    erotica = main._open_search("erotica").panel_for("erotica")
    assert erotica.picker_buttons["tags"].GetLabel() == "Pic&k..."
    monkeypatch.setattr(gui_search, "MultiPickerDialog", PickerThatPicks)
    first_tag = erotica.multi_options["tags"][0]
    PickerThatPicks.picked = [first_tag]
    box = erotica.text_ctrls["tags"]
    box.SetValue("typed_by_hand")
    erotica._open_multi_picker(box, "Pick erotica tags", erotica.multi_options["tags"])
    assert box.GetValue() == first_tag


# ── Alt letters ───────────────────────────────────────────────────


def test_every_alt_letter_on_the_form_is_different(form):
    """Two labels with one letter only move the cursor between them, and two buttons with one letter press neither. Status, Type and Sort by shared T, Genres and Tags shared G, Min rating had the Results list's R, Max pages the Search button's A, Min pages the Show Parts button's P, and all three Pick buttons had K."""
    from ficary.alt_letters import alt_letter

    letters = {}
    for child in form.GetChildren():
        letter = alt_letter(child.GetLabel()) if child.IsShown() else None
        if letter:
            letters.setdefault(letter, []).append(child.GetLabel())
    assert {letter: labels for letter, labels in letters.items() if len(labels) > 1} == {}
    assert {labels[0]: letter for letter, labels in letters.items()} == {
        "&Query:": "q", "Se&arch": "a", "&Browse:": "b", "&Genre:": "g",
        "S&tatus:": "t", "T&ype:": "y", "S&ort by:": "o",
        "Min &words:": "w", "Ma&x words:": "x", "Min rat&ing:": "i",
        "Pic&k tags...": "k", "War&nings:": "n", "Pi&ck warnings...": "c",
        "&Results:": "r", "S&ummary:": "u",
        "&Download Selected": "d", "Show &Parts...": "p", "Load &More": "m",
    }


# ── The log file ──────────────────────────────────────────────────


def test_a_refused_search_is_written_to_the_log_file(main, monkeypatch):
    """Set up as the program sets it up, and read back from the file itself: what the search form writes goes to the status pane only, so a search that failed on someone's machine left nothing in their log."""
    from tests.test_royalroad_search import challenge, page, serve

    search._forget_rr_connection()
    monkeypatch.setattr(search, "_rr_browser_that_last_got_through", None)
    monkeypatch.setattr(search.time, "sleep", lambda seconds: None)
    serve(monkeypatch, [challenge(), page("royalroad_best_rated.html")])
    main._set_log_to_file(True)
    try:
        search.search_royalroad("", list="Best Rated")
        for handler in logging.getLogger().handlers:
            handler.flush()
        written = main._log_file().read_text(encoding="utf-8")
    finally:
        main._set_log_to_file(False)
    assert (
        "WARNING ficary.search: Royal Road search: a Cloudflare challenge (HTTP 403) on try 1 of 5, as chrome146, "
        "for https://www.royalroad.com/fictions/best-rated"
    ) in written
    assert "INFO ficary.search: Royal Road search: got through on try 2, as safari." in written
