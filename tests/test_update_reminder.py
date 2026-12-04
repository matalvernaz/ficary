"""Remind Me Later, and the update check of a Ficary that stays open.

Why this file exists: Remind Me Later used to keep the update prompt away for three days, and the only check ran at launch, so someone who pressed it and kept Ficary open was never asked again and forgot the update was there. It now waits a day, and a window that stays open asks GitHub again every hour. What that hourly check must never do is held here too: ask GitHub while the prompt is snoozed, put a second prompt over the first, or pop up while someone is using the window, where the next key they type would answer it. What it finds waits until the window comes to the front, and even then not over a dialog or work in progress.
"""
from __future__ import annotations

import logging
import os
import time

import pytest

from ficary import prefs
from ficary import self_update as su

ONE_DAY = 24 * 60 * 60
INFO = {"tag": "v9.9.9", "size": 42 * 1024 * 1024, "release_url": "https://github.com/matalvernaz/ficary/releases/tag/v9.9.9", "changelog": ""}


@pytest.fixture
def gui():
    pytest.importorskip("wx")
    return pytest.importorskip("ficary.gui")


class Window:
    """Stands in for the main window: what the update methods read and call, with its settings in a dict."""

    def __init__(self, gui, active=True, busy=False, checks_on=True):
        self.gui = gui
        self.settings = {}
        self.prefs = self
        self.active = active
        self.busy = busy
        self.checks_on = checks_on
        self.prompts = []
        self.lines = []
        self.checks_run = []
        self._update_check_running = False
        self._update_prompt_open = False
        self._update_waiting = None

    def get_bool(self, key):
        assert key == prefs.KEY_CHECK_UPDATES
        return self.checks_on

    def get(self, key, default=None):
        return self.settings.get(key, default)

    def set(self, key, value):
        self.settings[key] = value

    def IsActive(self):
        return self.active

    def _has_active_background_work(self):
        return self.busy

    def _prompt_update(self, info):
        self.prompts.append(info)

    def _log(self, line):
        self.lines.append(line)

    def _run_update_check(self, while_open=False):
        self.checks_run.append(while_open)

    def _offer_update(self, info):
        return self.gui.MainFrame._offer_update(self, info)

    def _offer_waiting_update(self):
        return self.gui.MainFrame._offer_waiting_update(self)


class Activation:
    """An EVT_ACTIVATE as the window gets it."""

    def __init__(self, active):
        self.active = active
        self.skipped = False

    def GetActive(self):
        return self.active

    def Skip(self):
        self.skipped = True


@pytest.fixture
def calls_now(gui, monkeypatch):
    """wx.CallAfter runs its function straight away, so a test sees what it does."""
    monkeypatch.setattr(gui.wx, "CallAfter", lambda function, *arguments, **options: function(*arguments, **options))


@pytest.fixture
def calls_later(gui, monkeypatch):
    """wx.CallAfter keeps its calls in a list, for a test to run when it chooses, as wx runs them after the event being handled."""
    queued = []
    monkeypatch.setattr(gui.wx, "CallAfter", lambda function, *arguments, **options: queued.append(lambda: function(*arguments, **options)))
    return queued


@pytest.fixture
def threads(gui, monkeypatch):
    """Threads the window starts are kept, not run, so a test can see and run them."""
    started = []

    class Thread:
        def __init__(self, target=None, daemon=None, **options):
            self.target = target

        def start(self):
            started.append(self.target)

    monkeypatch.setattr(gui.threading, "Thread", Thread)
    return started


def test_remind_me_later_waits_one_day():
    assert prefs.UPDATE_SNOOZE_S == ONE_DAY


def test_a_window_that_stays_open_asks_every_hour():
    assert prefs.UPDATE_RECHECK_S == 60 * 60


class TestThePrompt:
    def show_and_answer(self, gui, monkeypatch, window, answer):
        seen_open = []

        def dialog(parent, **options):
            seen_open.append(window._update_prompt_open)
            if isinstance(answer, Exception):
                raise answer
            return answer

        monkeypatch.setattr(gui, "_show_update_dialog", dialog)
        monkeypatch.setattr(su, "can_self_replace", lambda: True)
        gui.MainFrame._prompt_update(window, dict(INFO))
        return seen_open

    def test_remind_me_later_snoozes_the_prompt_for_a_day(self, gui, monkeypatch):
        window = Window(gui)
        before = time.time()
        self.show_and_answer(gui, monkeypatch, window, "later")
        snoozed_until = window.settings[prefs.KEY_UPDATE_SNOOZED_UNTIL]
        assert before + ONE_DAY - 1 <= snoozed_until <= time.time() + ONE_DAY + 1

    def test_the_prompt_counts_as_open_while_it_shows(self, gui, monkeypatch):
        window = Window(gui)
        assert self.show_and_answer(gui, monkeypatch, window, "later") == [True]
        assert window._update_prompt_open is False

    def test_a_prompt_that_fails_does_not_stay_counted_as_open(self, gui, monkeypatch):
        window = Window(gui)
        with pytest.raises(RuntimeError):
            self.show_and_answer(gui, monkeypatch, window, RuntimeError("the dialog broke"))
        assert window._update_prompt_open is False


class TestTheHourlyCheck:
    def test_asks_github_when_it_is_due(self, gui, threads):
        window = Window(gui)
        gui.MainFrame._on_update_timer(window, None)
        assert len(threads) == 1
        assert window._update_check_running is True
        threads[0]()
        assert window.checks_run == [True]
        assert window._update_check_running is False

    def test_a_check_that_fails_does_not_stay_counted_as_running(self, gui, threads):
        window = Window(gui)

        def broken(while_open=False):
            raise RuntimeError("no connection")

        window._run_update_check = broken
        gui.MainFrame._on_update_timer(window, None)
        with pytest.raises(RuntimeError):
            threads[0]()
        assert window._update_check_running is False

    def test_asks_nothing_while_the_prompt_is_snoozed(self, gui, threads):
        window = Window(gui)
        window.settings[prefs.KEY_UPDATE_SNOOZED_UNTIL] = time.time() + 600
        gui.MainFrame._on_update_timer(window, None)
        assert threads == []

    def test_asks_again_once_the_snooze_runs_out(self, gui, threads):
        window = Window(gui)
        window.settings[prefs.KEY_UPDATE_SNOOZED_UNTIL] = time.time() - 1
        gui.MainFrame._on_update_timer(window, None)
        assert len(threads) == 1

    def test_asks_nothing_with_update_checks_switched_off(self, gui, threads):
        gui.MainFrame._on_update_timer(Window(gui, checks_on=False), None)
        assert threads == []

    def test_asks_nothing_while_a_check_is_still_out(self, gui, threads):
        window = Window(gui)
        window._update_check_running = True
        gui.MainFrame._on_update_timer(window, None)
        assert threads == []

    def test_asks_nothing_while_a_prompt_is_open(self, gui, threads):
        window = Window(gui)
        window._update_prompt_open = True
        gui.MainFrame._on_update_timer(window, None)
        assert threads == []

    def test_asks_again_about_an_offer_still_waiting(self, gui, threads):
        """A newer version may have come out since the waiting offer was found."""
        window = Window(gui)
        window._update_waiting = dict(INFO)
        gui.MainFrame._on_update_timer(window, None)
        assert len(threads) == 1

    def test_its_failures_stay_out_of_the_status_pane(self, gui, monkeypatch, calls_now, caplog):
        """Nobody asked for the hourly check, so a laptop that is offline all afternoon does not get a line in the pane every hour."""
        window = Window(gui)

        def check():
            raise RuntimeError("HTTP Error 500")

        monkeypatch.setattr(su, "check_for_update", check)
        with caplog.at_level(logging.WARNING):
            gui.MainFrame._run_update_check(window, while_open=True)
        assert window.lines == []
        assert "Update check failed" in caplog.text

    def test_a_limit_from_github_stays_out_of_the_status_pane_too(self, gui, monkeypatch, calls_now):
        window = Window(gui)
        limited = su.UpdateCheckRateLimited(time.time() + 600)

        def check():
            raise limited

        monkeypatch.setattr(su, "check_for_update", check)
        gui.MainFrame._run_update_check(window, while_open=True)
        assert window.lines == []

    def test_what_it_finds_is_offered_not_forced(self, gui, monkeypatch, calls_now):
        window = Window(gui)
        monkeypatch.setattr(su, "check_for_update", lambda: dict(INFO))
        monkeypatch.setattr(su, "fetch_changelog_since", lambda *arguments, **options: "the notes")
        gui.MainFrame._run_update_check(window, while_open=True)
        assert window.prompts == []
        assert window._update_waiting["tag"] == INFO["tag"]

    def test_the_launch_check_still_prompts_at_once(self, gui, monkeypatch, calls_now):
        window = Window(gui, active=False)
        monkeypatch.setattr(su, "check_for_update", lambda: dict(INFO))
        monkeypatch.setattr(su, "fetch_changelog_since", lambda *arguments, **options: "the notes")
        gui.MainFrame._run_update_check(window)
        assert [info["tag"] for info in window.prompts] == [INFO["tag"]]

    def test_the_launch_check_still_keeps_to_the_snooze(self, gui, monkeypatch, calls_now):
        window = Window(gui)
        window.settings[prefs.KEY_UPDATE_SNOOZED_UNTIL] = time.time() + 600
        monkeypatch.setattr(su, "check_for_update", lambda: dict(INFO))
        monkeypatch.setattr(su, "fetch_changelog_since", lambda *arguments, **options: "the notes")
        gui.MainFrame._run_update_check(window)
        assert window.prompts == []


class TestTheOffer:
    def come_to_the_front(self, gui, window):
        window.active = True
        activation = Activation(True)
        gui.MainFrame._on_activate_offer_update(window, activation)
        return activation

    def test_never_shown_while_the_window_is_in_use(self, gui):
        """The window is in front, so someone may be typing in it: a prompt opening now would take their next key, and Enter is Update Now."""
        window = Window(gui)
        gui.MainFrame._offer_update(window, dict(INFO))
        assert window.prompts == []
        assert window._update_waiting["tag"] == INFO["tag"]

    def test_made_when_the_window_comes_back_to_the_front(self, gui, calls_now):
        window = Window(gui, active=False)
        gui.MainFrame._offer_update(window, dict(INFO))
        activation = self.come_to_the_front(gui, window)
        assert [info["tag"] for info in window.prompts] == [INFO["tag"]]
        assert window._update_waiting is None
        assert activation.skipped, "the window's other activation handling would be cut off"

    def test_made_once(self, gui, calls_now):
        window = Window(gui, active=False)
        gui.MainFrame._offer_update(window, dict(INFO))
        self.come_to_the_front(gui, window)
        window.active = False
        self.come_to_the_front(gui, window)
        assert len(window.prompts) == 1

    def test_made_once_when_the_window_comes_to_the_front_twice_in_a_row(self, gui, calls_later):
        """Two activations can come before wx gets round to what the first one asked for."""
        window = Window(gui, active=False)
        gui.MainFrame._offer_update(window, dict(INFO))
        self.come_to_the_front(gui, window)
        self.come_to_the_front(gui, window)
        for call in calls_later:
            call()
        assert [info["tag"] for info in window.prompts] == [INFO["tag"]]

    def test_a_newer_find_replaces_the_one_waiting(self, gui, calls_now):
        window = Window(gui, active=False)
        gui.MainFrame._offer_update(window, dict(INFO))
        gui.MainFrame._offer_update(window, dict(INFO, tag="v9.9.10"))
        self.come_to_the_front(gui, window)
        assert [info["tag"] for info in window.prompts] == ["v9.9.10"]

    def test_not_made_when_the_window_goes_to_the_back(self, gui, calls_now):
        """Also what happens with a dialog of Ficary's own over the window: it is not the window in front."""
        window = Window(gui, active=False)
        gui.MainFrame._offer_update(window, dict(INFO))
        activation = Activation(False)
        gui.MainFrame._on_activate_offer_update(window, activation)
        assert window.prompts == []
        assert window._update_waiting["tag"] == INFO["tag"]
        assert activation.skipped

    def test_waits_while_work_is_running(self, gui, calls_now):
        window = Window(gui, active=False, busy=True)
        gui.MainFrame._offer_update(window, dict(INFO))
        self.come_to_the_front(gui, window)
        assert window.prompts == []
        assert window._update_waiting["tag"] == INFO["tag"]

    def test_never_goes_over_a_prompt_already_open(self, gui, calls_now):
        window = Window(gui, active=False)
        gui.MainFrame._offer_update(window, dict(INFO))
        window._update_prompt_open = True
        self.come_to_the_front(gui, window)
        assert window.prompts == []
        assert window._update_waiting["tag"] == INFO["tag"]

    def test_dropped_after_remind_me_later_on_another_prompt(self, gui, calls_now):
        window = Window(gui, active=False)
        gui.MainFrame._offer_update(window, dict(INFO))
        window.settings[prefs.KEY_UPDATE_SNOOZED_UNTIL] = time.time() + ONE_DAY
        self.come_to_the_front(gui, window)
        assert window.prompts == []
        assert window._update_waiting is None

    def test_dropped_after_skip_this_version_on_another_prompt(self, gui, calls_now):
        window = Window(gui, active=False)
        gui.MainFrame._offer_update(window, dict(INFO))
        window.settings[prefs.KEY_SKIPPED_VERSION] = INFO["tag"]
        self.come_to_the_front(gui, window)
        assert window.prompts == []
        assert window._update_waiting is None

    def test_coming_to_the_front_with_nothing_waiting_shows_nothing(self, gui, calls_now):
        window = Window(gui, active=False)
        activation = self.come_to_the_front(gui, window)
        assert window.prompts == []
        assert activation.skipped


class TestTheRealWindow:
    """The timer itself, on a real main window."""

    @pytest.fixture
    def display(self, gui, wx_app):
        if not os.environ.get("DISPLAY"):
            pytest.skip("needs a display to make the main window")

    def test_a_window_that_opens_checks_again_every_hour(self, gui, display, monkeypatch):
        # The checks are switched back on for this one window, with GitHub's answer made up (nothing newer), so the launch check asks nobody.
        monkeypatch.delenv(su.ENV_SKIP_UPDATE_CHECK)
        monkeypatch.setattr(su, "check_for_update", lambda *arguments, **options: None)
        frame = gui.MainFrame()
        try:
            timer = frame._update_timer
            assert timer.IsRunning()
            assert timer.GetInterval() == prefs.UPDATE_RECHECK_S * 1000
            # The window's own clean-up stops it, as it does the window's other timers.
            destroyed = gui.wx.WindowDestroyEvent(frame)
            destroyed.SetId(frame._own_window_id)
            frame._on_window_destroy(destroyed)
            assert not timer.IsRunning()
        finally:
            frame.Destroy()

    def test_a_window_with_the_checks_switched_off_has_no_timer(self, gui, display):
        """As in every test, and in the Windows build's check that the window opens."""
        frame = gui.MainFrame()
        try:
            assert getattr(frame, "_update_timer", None) is None
            assert frame._update_prompt_open is False
            assert frame._update_waiting is None
        finally:
            frame.Destroy()
