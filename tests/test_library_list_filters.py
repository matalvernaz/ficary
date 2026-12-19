"""The story list's Story status, Updated and Length filters, remembering
them (and Show adult, on its own setting) between sessions, and the two
reset buttons in Preferences: one for the list, one for every setting.

The GUI tests skip without wxPython or a display; run under xvfb-run.
"""

from __future__ import annotations

import json
import os
from datetime import date, timedelta
from pathlib import Path

import pytest

from ficary.library.story_status import ABANDONED, COMPLETE, IN_PROGRESS


# ── The filter on its own, no window ─────────────────────────────


def _row(**fields):
    """A list row with only what the filters look at set."""
    from ficary.library.browser import _Row

    values = dict(
        url="https://www.fanfiction.net/s/1/", title="T", author="A", fandom="F",
        fmt="epub", root=Path("/lib"), abs_path="/lib/t.epub", is_adult=False,
        library_label="lib",
    )
    values.update(fields)
    return _Row(**values)


def _filter(status=0, updated=0, length=0, today=date(2026, 3, 31)):
    from ficary.library.browser import StoryFilter

    return StoryFilter.from_choices(status, updated, length, today)


def _position(choices, name):
    return [choice_name for choice_name, _label, _value in choices].index(name)


def test_months_go_by_the_calendar():
    from ficary.library.browser import _months_before

    assert _months_before(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert _months_before(date(2028, 3, 31), 1) == date(2028, 2, 29)
    assert _months_before(date(2026, 1, 15), 1) == date(2025, 12, 15)
    assert _months_before(date(2028, 2, 29), 12) == date(2027, 2, 28)
    assert _months_before(date(2026, 8, 31), 6) == date(2026, 2, 28)


def test_in_the_last_month_takes_in_the_whole_first_day():
    from ficary.library.browser import _UPDATED_FILTERS

    month = _filter(updated=_position(_UPDATED_FILTERS, "month"))
    assert month.passes(_row(story_updated="2026-02-28"))
    assert month.passes(_row(story_updated="2026-03-31"))
    assert not month.passes(_row(story_updated="2026-02-27"))


def test_in_the_last_week_reaches_back_seven_days():
    from ficary.library.browser import _UPDATED_FILTERS

    week = _filter(updated=_position(_UPDATED_FILTERS, "week"), today=date(2026, 12, 19))
    assert week.passes(_row(story_updated="2026-12-12"))
    assert not week.passes(_row(story_updated="2026-12-11"))


def test_a_story_with_no_date_is_left_out_only_while_updated_is_on():
    from ficary.library.browser import _UPDATED_FILTERS

    undated = _row(story_updated="")
    unreadable = _row(story_updated="sometime")
    assert _filter().passes(undated)
    assert _filter().passes(unreadable)
    year = _filter(updated=_position(_UPDATED_FILTERS, "year"))
    assert not year.passes(undated)
    assert not year.passes(unreadable)


def test_story_status_lets_through_only_its_own_status():
    from ficary.library.browser import _STATUS_FILTERS

    rows = {word: _row(status_word=word) for word in (COMPLETE, IN_PROGRESS, ABANDONED)}
    for name, word in (("complete", COMPLETE), ("in_progress", IN_PROGRESS), ("abandoned", ABANDONED)):
        chosen = _filter(status=_position(_STATUS_FILTERS, name))
        assert [w for w, row in rows.items() if chosen.passes(row)] == [word]
    assert all(_filter().passes(row) for row in rows.values())


def test_the_lengths_meet_with_no_gap_and_no_overlap():
    from ficary.library.browser import _LENGTH_FILTERS

    bins = [_filter(length=position) for position in range(1, len(_LENGTH_FILTERS))]
    for words in (0, 9_999, 10_000, 49_999, 50_000, 99_999, 100_000, 2_000_000):
        taken_by = [position for position, chosen in enumerate(bins, 1) if chosen.passes(_row(word_count=words))]
        assert len(taken_by) == 1, (words, taken_by)
    assert _filter(length=_position(_LENGTH_FILTERS, "under_10k")).passes(_row(word_count=9_999))
    assert _filter(length=_position(_LENGTH_FILTERS, "10k_to_50k")).passes(_row(word_count=10_000))
    assert _filter(length=_position(_LENGTH_FILTERS, "100k_or_more")).passes(_row(word_count=100_000))


def test_a_story_with_no_word_count_is_left_out_only_while_length_is_on():
    uncounted = _row(word_count=None)
    assert _filter().passes(uncounted)
    assert not any(_filter(length=position).passes(uncounted) for position in range(1, 5))


def test_a_position_no_dropdown_has_lets_everything_through():
    bare = _row(story_updated="", word_count=None, status_word=ABANDONED)
    assert _filter(status=-1, updated=-1, length=-1).passes(bare)
    assert _filter(status=99, updated=99, length=99).passes(bare)


def test_a_saved_view_reads_back_as_it_was_saved():
    from ficary.library.browser import ListView

    view = ListView("story_updated", True, "complete", "3_months", "100k_or_more")
    assert ListView.from_json(view.to_json()) == view


@pytest.mark.parametrize("saved", [
    "", "not json", "[1, 2]", "null", '"title"',
])
def test_a_saved_view_that_isnt_one_opens_the_list_as_it_first_comes(saved):
    from ficary.library.browser import ListView

    assert ListView.from_json(saved) == ListView()


def test_a_part_of_a_saved_view_that_cant_be_read_is_left_as_it_first_comes():
    from ficary.library.browser import ListView

    saved = json.dumps({
        "sort": "rm -rf", "descending": "yes", "status": "complete",
        "updated": "fortnight", "length": None,
    })
    assert ListView.from_json(saved) == ListView(status="complete")


# ── The list ─────────────────────────────────────────────────────

wx = pytest.importorskip("wx")

needs_display = pytest.mark.skipif(
    not os.environ.get("DISPLAY"), reason="GUI tests need a display server (run under xvfb-run).",
)

from ficary import prefs as _p  # noqa: E402


class _MemoryPrefs:
    """Settings held in a dict, read the way ``prefs.Prefs`` reads them."""

    def __init__(self, initial=None):
        self.values = dict(initial or {})

    def get(self, key, default=None):
        value = self.values.get(key)
        if value:
            return value
        return default if default is not None else _p.DEFAULTS.get(key)

    def set(self, key, value):
        self.values[key] = "" if value is None else str(value)

    def get_bool(self, key, default=None):
        if key in self.values:
            return bool(self.values[key])
        return _p.DEFAULTS.get(key, False) if default is None else default

    def set_bool(self, key, value):
        self.values[key] = bool(value)


def _days_ago(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


def _entry(title, *, status="", updated="", words=None, abandoned=False, adult=None, **more):
    entry = {
        "relpath": f"{title}.epub", "title": title, "author": "Someone",
        "fandoms": ["Fandom"], "format": "epub", "adapter": "ffn",
        "added_at": "2026-01-01T00:00:00Z",
    }
    if status:
        entry["status"] = status
    if updated:
        entry["story_updated"] = updated
    if words is not None:
        entry["word_count"] = words
    if abandoned:
        entry["abandoned_at"] = "2026-01-02T00:00:00Z"
    if adult is not None:
        entry["adult"] = adult
    entry.update(more)
    return entry


def _install(monkeypatch, root: Path, stories: dict) -> None:
    """Point LibraryIndex.load at a one-folder index of ``stories``,
    keyed by title."""
    from ficary.library.index import SCHEMA_VERSION, LibraryIndex

    data = {
        "version": SCHEMA_VERSION,
        "libraries": {
            str(root): {
                "stories": {
                    f"https://www.fanfiction.net/s/{number}/": entry
                    for number, entry in enumerate(stories.values(), 1)
                },
                "untrackable": [],
            },
        },
    }
    fake = LibraryIndex(root / "idx.json", data)
    monkeypatch.setattr(LibraryIndex, "load", classmethod(lambda cls, path=None: fake))


def _a_library(monkeypatch, tmp_path) -> None:
    _install(monkeypatch, tmp_path, {
        "Done Long": _entry("Done Long", status="Complete", updated=_days_ago(3), words=150_000),
        "Going Short": _entry("Going Short", status="In-Progress", updated=_days_ago(400), words=5_000),
        "Quiet Middle": _entry("Quiet Middle", status="In-Progress", updated=_days_ago(900), words=60_000, abandoned=True),
        "Nothing Known": _entry("Nothing Known"),
        "Spicy Done": _entry("Spicy Done", status="Complete", updated=_days_ago(10), words=20_000, adult=True),
    })


@pytest.fixture
def make_list(wx_app, monkeypatch, tmp_path):
    """Open the story list on a made-up library with the given settings."""
    from ficary.library.browser import LibraryBrowserFrame

    _a_library(monkeypatch, tmp_path)
    frames = []

    def make(prefs=None):
        frame = LibraryBrowserFrame(wx.Frame(None), prefs or _MemoryPrefs())
        frames.append(frame)
        return frame.panel

    yield make
    for frame in frames:
        parent = frame.GetParent()
        frame.Destroy()
        parent.Destroy()


def _choose(ctrl, label: str) -> None:
    """Choose ``label`` in a dropdown the way a person does, event and all."""
    position = ctrl.FindString(label)
    assert position != wx.NOT_FOUND, label
    ctrl.SetSelection(position)
    event = wx.CommandEvent(wx.wxEVT_CHOICE, ctrl.GetId())
    event.SetEventObject(ctrl)
    event.SetInt(position)
    ctrl.GetEventHandler().ProcessEvent(event)


def _tick_show_adult(panel, ticked: bool) -> None:
    panel.adult_chk.SetValue(ticked)
    event = wx.CommandEvent(wx.wxEVT_CHECKBOX, panel.adult_chk.GetId())
    event.SetEventObject(panel.adult_chk)
    event.SetInt(int(ticked))
    panel.adult_chk.GetEventHandler().ProcessEvent(event)


def _titles(panel) -> set:
    return {row.title for row in panel._visible}


@needs_display
def test_every_filter_starts_on_letting_everything_through(make_list):
    panel = make_list()
    assert panel.status_filter_ctrl.GetStringSelection() == "Any status"
    assert panel.updated_filter_ctrl.GetStringSelection() == "Any time"
    assert panel.length_filter_ctrl.GetStringSelection() == "Any length"
    assert _titles(panel) == {"Done Long", "Going Short", "Quiet Middle", "Nothing Known"}
    assert "only" not in panel.count_ctrl.GetLabel()


@needs_display
def test_the_filters_narrow_the_list_and_the_line_under_it_says_how(make_list):
    panel = make_list()

    _choose(panel.status_filter_ctrl, "Complete")
    assert _titles(panel) == {"Done Long"}
    assert panel.count_ctrl.GetLabel().startswith("Showing 1 of 5 stories, only complete")

    _choose(panel.status_filter_ctrl, "Any status")
    _choose(panel.updated_filter_ctrl, "In the last month")
    assert _titles(panel) == {"Done Long"}
    _choose(panel.updated_filter_ctrl, "In the last year")
    assert _titles(panel) == {"Done Long"}
    _choose(panel.updated_filter_ctrl, "Any time")

    _choose(panel.length_filter_ctrl, "50,000 to 100,000 words")
    assert _titles(panel) == {"Quiet Middle"}
    _choose(panel.status_filter_ctrl, "Abandoned")
    assert _titles(panel) == {"Quiet Middle"}
    _choose(panel.updated_filter_ctrl, "In the last 6 months")
    assert _titles(panel) == set()
    assert panel.count_ctrl.GetLabel().startswith(
        "Showing 0 of 5 stories, only abandoned, updated in the last 6 months, 50,000 to 100,000 words"
    )


@needs_display
def test_the_status_filter_goes_by_the_status_the_details_box_shows(wx_app, monkeypatch, tmp_path):
    """Complete beats a mark; chapters waiting beat a mark; a mark is Abandoned."""
    from ficary.library.browser import LibraryBrowserFrame

    _install(monkeypatch, tmp_path, {
        "Finished Though Marked": _entry("Finished Though Marked", status="Completed", abandoned=True),
        "Marked": _entry("Marked", status="In-Progress", abandoned=True),
        "Writing Again": _entry("Writing Again", abandoned=True, chapter_count=3, remote_chapter_count=5),
    })
    frame = LibraryBrowserFrame(wx.Frame(None), _MemoryPrefs())
    try:
        panel = frame.panel
        _choose(panel.status_filter_ctrl, "Complete")
        assert _titles(panel) == {"Finished Though Marked"}
        _choose(panel.status_filter_ctrl, "Abandoned")
        assert _titles(panel) == {"Marked"}
        _choose(panel.status_filter_ctrl, "In progress")
        assert _titles(panel) == {"Writing Again"}
    finally:
        parent = frame.GetParent()
        frame.Destroy()
        parent.Destroy()


@needs_display
def test_with_nothing_listed_the_details_say_what_is_narrowing_the_list(make_list):
    panel = make_list()

    _choose(panel.length_filter_ctrl, "Under 10,000 words")
    _choose(panel.status_filter_ctrl, "Complete")
    assert panel.details_ctrl.GetValue() == "No stories match the Story status filter and the Length filter."

    # Show adult is offered only when ticking it would list something:
    # the adult story is complete but 20,000 words.
    _choose(panel.length_filter_ctrl, "10,000 to 50,000 words")
    assert panel.details_ctrl.GetValue() == (
        "No stories match the Story status filter and the Length filter. "
        "1 adult story would, with Show adult ticked."
    )

    panel.search_ctrl.SetValue("spicy")
    panel.flush_pending_filter()
    _tick_show_adult(panel, True)
    assert _titles(panel) == {"Spicy Done"}


@needs_display
def test_the_list_opens_as_it_first_comes_while_remembering_is_off(make_list):
    saved_view = json.dumps({"sort": "story_updated", "descending": True, "status": "complete", "updated": "any", "length": "any"})
    panel = make_list(_MemoryPrefs({
        _p.KEY_LIBRARY_LIST_VIEW: saved_view,
        _p.KEY_LIBRARY_LIST_SHOW_ADULT: True,
    }))
    assert panel.status_filter_ctrl.GetSelection() == 0
    assert panel.sort_ctrl.GetStringSelection() == "Title"
    assert not panel.adult_chk.GetValue()
    assert len(panel._visible) == 4


@needs_display
def test_remembering_opens_the_list_with_its_sort_and_filters_but_adult_still_hidden(make_list):
    saved_view = json.dumps({"sort": "story_updated", "descending": True, "status": "complete", "updated": "year", "length": "100k_or_more"})
    panel = make_list(_MemoryPrefs({
        _p.KEY_LIBRARY_REMEMBER_LIST_VIEW: True,
        _p.KEY_LIBRARY_LIST_VIEW: saved_view,
        _p.KEY_LIBRARY_LIST_SHOW_ADULT: True,
    }))
    assert panel.sort_ctrl.GetStringSelection() == "Story updated (newest first)"
    assert (panel._sort_attr, panel._sort_desc) == ("story_updated", True)
    assert panel.status_filter_ctrl.GetStringSelection() == "Complete"
    assert panel.updated_filter_ctrl.GetStringSelection() == "In the last year"
    assert panel.length_filter_ctrl.GetStringSelection() == "100,000 words or more"
    assert not panel.adult_chk.GetValue()
    assert _titles(panel) == {"Done Long"}


@needs_display
def test_show_adult_is_remembered_by_its_own_setting_alone(make_list):
    saved_view = json.dumps({"sort": "title", "descending": False, "status": "complete", "updated": "any", "length": "any"})
    panel = make_list(_MemoryPrefs({
        _p.KEY_LIBRARY_REMEMBER_SHOW_ADULT: True,
        _p.KEY_LIBRARY_LIST_SHOW_ADULT: True,
        _p.KEY_LIBRARY_LIST_VIEW: saved_view,
    }))
    assert panel.adult_chk.GetValue()
    assert panel.status_filter_ctrl.GetSelection() == 0
    assert "Spicy Done" in _titles(panel)


@needs_display
def test_changes_are_saved_only_while_remembering_is_on(make_list):
    from ficary.library.browser import ListView

    prefs = _MemoryPrefs()
    panel = make_list(prefs)
    _choose(panel.status_filter_ctrl, "Complete")
    _tick_show_adult(panel, True)
    assert _p.KEY_LIBRARY_LIST_VIEW not in prefs.values
    assert _p.KEY_LIBRARY_LIST_SHOW_ADULT not in prefs.values

    prefs.set_bool(_p.KEY_LIBRARY_REMEMBER_LIST_VIEW, True)
    _choose(panel.length_filter_ctrl, "Under 10,000 words")
    assert ListView.from_json(prefs.values[_p.KEY_LIBRARY_LIST_VIEW]) == ListView(status="complete", length="under_10k")
    _tick_show_adult(panel, False)
    assert _p.KEY_LIBRARY_LIST_SHOW_ADULT not in prefs.values

    prefs.set_bool(_p.KEY_LIBRARY_REMEMBER_SHOW_ADULT, True)
    _tick_show_adult(panel, True)
    assert prefs.values[_p.KEY_LIBRARY_LIST_SHOW_ADULT] is True


@needs_display
def test_a_sort_from_a_heading_click_is_remembered(make_list):
    from ficary.library.browser import ListView

    prefs = _MemoryPrefs({_p.KEY_LIBRARY_REMEMBER_LIST_VIEW: True})
    panel = make_list(prefs)
    event = wx.ListEvent(wx.wxEVT_LIST_COL_CLICK, panel.list_ctrl.GetId())
    event.SetColumn(3)
    panel._on_col_click(event)
    assert ListView.from_json(prefs.values[_p.KEY_LIBRARY_LIST_VIEW]).sort_attr == "story_updated"
    assert ListView.from_json(prefs.values[_p.KEY_LIBRARY_LIST_VIEW]).sort_descending is True

    _choose(panel.sort_ctrl, "Author")
    assert ListView.from_json(prefs.values[_p.KEY_LIBRARY_LIST_VIEW]).sort_attr == "author"


@needs_display
def test_a_remembered_sort_the_dropdown_doesnt_list_shows_its_field(make_list):
    """Author, Z to A comes from clicking the heading twice."""
    saved_view = json.dumps({"sort": "author", "descending": True})
    panel = make_list(_MemoryPrefs({
        _p.KEY_LIBRARY_REMEMBER_LIST_VIEW: True,
        _p.KEY_LIBRARY_LIST_VIEW: saved_view,
    }))
    assert panel.sort_ctrl.GetStringSelection() == "Author"
    assert (panel._sort_attr, panel._sort_desc) == ("author", True)


@needs_display
def test_reset_view_puts_the_list_back_and_what_is_saved_too(make_list):
    from ficary.library.browser import ListView

    prefs = _MemoryPrefs({
        _p.KEY_LIBRARY_REMEMBER_LIST_VIEW: True,
        _p.KEY_LIBRARY_REMEMBER_SHOW_ADULT: True,
    })
    panel = make_list(prefs)
    _choose(panel.sort_ctrl, "Author")
    _choose(panel.status_filter_ctrl, "Complete")
    _choose(panel.updated_filter_ctrl, "In the last week")
    _choose(panel.length_filter_ctrl, "100,000 words or more")
    _tick_show_adult(panel, True)
    panel.search_ctrl.SetValue("done")
    panel.flush_pending_filter()

    panel.reset_view()

    assert panel.search_ctrl.GetValue() == ""
    assert panel.sort_ctrl.GetStringSelection() == "Title"
    assert (panel._sort_attr, panel._sort_desc) == ("title", False)
    for ctrl in (panel.status_filter_ctrl, panel.updated_filter_ctrl, panel.length_filter_ctrl):
        assert ctrl.GetSelection() == 0
    assert not panel.adult_chk.GetValue()
    assert [row.title for row in panel._visible] == ["Done Long", "Going Short", "Nothing Known", "Quiet Middle"]
    assert ListView.from_json(prefs.values[_p.KEY_LIBRARY_LIST_VIEW]) == ListView()
    assert prefs.values[_p.KEY_LIBRARY_LIST_SHOW_ADULT] is False


@needs_display
def test_reset_view_drops_a_search_still_waiting_to_be_applied(make_list):
    panel = make_list()
    panel.search_ctrl.SetValue("done")
    assert panel._filter_later is not None and panel._filter_later.IsRunning()

    panel.reset_view()

    assert panel._filter_later is None
    assert len(panel._visible) == 4


# ── Preferences ──────────────────────────────────────────────────


@pytest.fixture
def preferences(wx_app):
    """Open Preferences on the given settings, with no main window."""
    from ficary.preferences import PreferencesDialog

    dialogs = []

    def make(prefs, main_frame=None):
        dialog = PreferencesDialog(None, prefs, main_frame)
        dialogs.append(dialog)
        return dialog

    yield make
    for dialog in dialogs:
        dialog.Destroy()


_CHANGED = {
    _p.KEY_FORMAT: "html",
    _p.KEY_NAME_TEMPLATE: "{title} by {author}",
    _p.KEY_CHECK_UPDATES: False,
    _p.KEY_ANNOUNCE_FINISHED: False,
    _p.KEY_LIBRARY_PATH_TEMPLATE: "{author}/{title}.{ext}",
    _p.KEY_LIBRARY_ABANDONED_AFTER_DAYS: "90",
    _p.KEY_LIBRARY_REMEMBER_LIST_VIEW: True,
    _p.KEY_LIBRARY_REMEMBER_SHOW_ADULT: True,
    _p.KEY_SPEECH_RATE: "40",
    _p.KEY_LOG_LEVEL: "DEBUG",
    _p.KEY_WATCH_AUTOPOLL: True,
    _p.KEY_INTERFACE_LANGUAGE: "en",
}
"""Settings changed from how Ficary comes, one of each kind of box."""

_KEPT = {
    _p.KEY_LIBRARY_PATH: "/home/someone/Stories",
    _p.KEY_LIBRARY_ADULT_PATH: "/home/someone/Private",
    _p.KEY_AO3_COOKIE: "session=abc",
    _p.KEY_AO3_USER_AGENT: "SomeBrowser/1.0",
    _p.KEY_ABS_URL: "https://books.example.org",
    _p.KEY_ABS_TOKEN: "token-123",
    _p.KEY_PUSHOVER_TOKEN: "pushover-app",
    _p.KEY_DISCORD_WEBHOOK: "https://discord.example/hook",
}
"""Folders, sign-ins and addresses, which Restore All leaves alone."""


def _what_save_writes(make_preferences, prefs) -> dict:
    """Every setting OK would save, from a dialog opened on ``prefs``."""
    dialog = make_preferences(prefs)
    dialog._save()
    return dict(prefs.values)


@needs_display
def test_restore_all_puts_every_setting_back_but_folders_and_sign_ins(preferences, monkeypatch):
    monkeypatch.setattr(wx, "MessageBox", lambda *args, **kwargs: wx.YES)
    prefs = _MemoryPrefs({**_CHANGED, **_KEPT})
    before = dict(prefs.values)
    dialog = preferences(prefs)

    dialog._on_restore_all_defaults(None)

    # Nothing saved yet: only the boxes changed.
    assert prefs.values == before
    assert dialog.format_ctrl.GetStringSelection().lower().startswith("epub")
    assert not dialog.remember_list_view_ctrl.GetValue()
    assert not dialog.remember_show_adult_ctrl.GetValue()
    assert dialog.library_path_ctrl.GetValue() == "/home/someone/Stories"
    assert dialog.ao3_cookie_ctrl.GetValue() == "session=abc"

    # OK saves what a fresh install saves, apart from what is kept.
    dialog._save()
    fresh = _what_save_writes(preferences, _MemoryPrefs())
    for key, value in prefs.values.items():
        if key in _KEPT:
            assert value == _KEPT[key], key
        else:
            assert value == fresh[key], key


@needs_display
def test_restore_all_does_nothing_unless_the_answer_is_yes(preferences, monkeypatch):
    monkeypatch.setattr(wx, "MessageBox", lambda *args, **kwargs: wx.NO)
    prefs = _MemoryPrefs({**_CHANGED, **_KEPT})
    dialog = preferences(prefs)

    dialog._on_restore_all_defaults(None)

    assert dialog.format_ctrl.GetStringSelection().lower().startswith("html")
    assert dialog.remember_list_view_ctrl.GetValue()
    assert dialog.name_template_ctrl.GetValue() == "{title} by {author}"


@needs_display
def test_the_remember_settings_start_off_and_save_as_ticked(preferences):
    prefs = _MemoryPrefs()
    dialog = preferences(prefs)
    assert not dialog.remember_list_view_ctrl.GetValue()
    assert not dialog.remember_show_adult_ctrl.GetValue()

    dialog.remember_list_view_ctrl.SetValue(True)
    dialog._save()
    assert prefs.values[_p.KEY_LIBRARY_REMEMBER_LIST_VIEW] is True
    assert prefs.values[_p.KEY_LIBRARY_REMEMBER_SHOW_ADULT] is False

    reopened = preferences(prefs)
    assert reopened.remember_list_view_ctrl.GetValue()


@needs_display
def test_reset_story_list_resets_the_list_now_and_says_so(preferences, make_list, monkeypatch):
    import ficary.announce

    said = []
    monkeypatch.setattr(ficary.announce, "announce", said.append)
    prefs = _MemoryPrefs({_p.KEY_LIBRARY_REMEMBER_LIST_VIEW: True})
    panel = make_list(prefs)
    _choose(panel.status_filter_ctrl, "Complete")

    class _Main:
        library_panel = panel

    dialog = preferences(prefs, _Main())
    dialog._on_reset_story_list(None)

    assert panel.status_filter_ctrl.GetSelection() == 0
    assert len(panel._visible) == 4
    assert dialog.reset_list_done.GetLabel().startswith("Done.")
    assert said and said[0].startswith("Done.")


@needs_display
def test_reset_story_list_with_no_main_window_resets_what_is_saved(preferences, monkeypatch):
    import ficary.announce
    from ficary.library.browser import ListView

    monkeypatch.setattr(ficary.announce, "announce", lambda text: None)
    prefs = _MemoryPrefs({
        _p.KEY_LIBRARY_LIST_VIEW: ListView(status="complete").to_json(),
        _p.KEY_LIBRARY_LIST_SHOW_ADULT: True,
    })
    dialog = preferences(prefs)
    dialog._on_reset_story_list(None)
    assert ListView.from_json(prefs.values[_p.KEY_LIBRARY_LIST_VIEW]) == ListView()
    assert prefs.values[_p.KEY_LIBRARY_LIST_SHOW_ADULT] is False


@needs_display
def test_turning_remembering_on_keeps_the_list_as_it_is_now(wx_app, monkeypatch, tmp_path):
    """Preferences' OK has the main window save the list as it is, so it
    is what the next start shows even with no change made after."""
    from ficary.gui import MainFrame
    from ficary.library.browser import ListView

    _a_library(monkeypatch, tmp_path)
    frame = MainFrame()
    try:
        prefs = _MemoryPrefs()
        frame.prefs = prefs
        panel = frame.library_panel
        panel._prefs = prefs
        _choose(panel.status_filter_ctrl, "Abandoned")
        assert _p.KEY_LIBRARY_LIST_VIEW not in prefs.values

        prefs.set_bool(_p.KEY_LIBRARY_REMEMBER_LIST_VIEW, True)
        frame.apply_preferences()

        assert ListView.from_json(prefs.values[_p.KEY_LIBRARY_LIST_VIEW]).status == "abandoned"
    finally:
        frame.Destroy()
