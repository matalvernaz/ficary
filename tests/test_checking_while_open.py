"""Checking for new chapters while Ficary is open, and saying the stored answer at once.

Matt, 2026-12-09: "checking for updates is always really slow", and "Minutes is a long time to know whether you have new stuff or not". The check ran only as Ficary opened and said its line once it had asked every story that was due: FanFiction.net is asked one story at a time, about seven seconds each, so two minutes for his 18 recently updated stories, and nothing more while Ficary stayed open for most of a day. He agreed to the plan put to him:

1. Say the stored answer at once, with how long ago it was checked.
2. Keep checking while Ficary is open: a round every hour and after the computer wakes, each asking only the stories that are due.
3. Spread the schedule, and check stories quiet for over two years every 60 days.

A story updated in the last 30 days is asked every six hours unless Preferences say otherwise, where it was once a day.
"""

from __future__ import annotations

import threading
import time
from datetime import date, datetime, timedelta, timezone

import pytest

from ficary import prefs as prefs_module
from ficary.library import launch_check
from ficary.library.background_check import (
    AFTER_A_JOB_S,
    AFTER_WAKING_S,
    ASLEEP_S,
    ROUND_EVERY_S,
    THREAD_NAME,
    BackgroundCheck,
)
from ficary.library.index import LibraryIndex
from ficary.library.scanner import scan

from .library_fixtures import ficary_epub
from .test_new_chapters_at_launch import FakeSite, check_round, library, plug_in, url_of  # noqa: F401 - fixtures

HOUR = 60 * 60
DAY = 24 * HOUR
TODAY = date(2026, 12, 9)


def stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def ago(**how_long) -> datetime:
    return datetime.now(timezone.utc) - timedelta(**how_long)


def set_index(index_path, root, changes: dict) -> None:
    index = LibraryIndex.load(index_path)
    stories = index.library_state(root)["stories"]
    for number, fields in changes.items():
        stories[url_of(number)].update(fields)
    index.save()


def days_ago(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")


# ── 1. The stored answer ─────────────────────────────────────────


class TestTheStoredAnswer:
    def test_it_is_read_from_the_index_without_asking_any_site(self, library, monkeypatch):
        root, index_path = library
        site = FakeSite({})
        plug_in(monkeypatch, site)
        set_index(index_path, root, {
            101: {"last_probed": stamp(ago(hours=2)), "remote_chapter_count": 9},
            102: {"last_probed": stamp(ago(hours=2))},
            103: {"last_probed": stamp(ago(hours=2))},
        })
        answer = launch_check.stored_answer([root], index_path=index_path)
        assert answer.waiting == 1
        assert site.asked == []

    def test_a_library_never_checked_has_none(self, library):
        root, index_path = library
        assert launch_check.stored_answer([root], index_path=index_path) is None

    def test_its_age_is_that_of_the_recently_updated_story_checked_longest_ago(self, library):
        """Not the newest check: one story asked a minute ago says nothing about the others."""
        root, index_path = library
        oldest = ago(hours=5)
        set_index(index_path, root, {
            101: {"story_updated": days_ago(3), "last_probed": stamp(oldest)},
            102: {"story_updated": days_ago(10), "last_probed": stamp(ago(minutes=1))},
            # Quiet for a year: asked monthly, so its old check doesn't count.
            103: {"story_updated": days_ago(365), "last_probed": stamp(ago(days=20))},
        })
        answer = launch_check.stored_answer([root], index_path=index_path)
        assert answer.checked_at == oldest.replace(microsecond=0)

    def test_with_no_recently_updated_story_checked_its_age_is_the_last_check_of_any(self, library):
        root, index_path = library
        newest = ago(days=3)
        set_index(index_path, root, {
            101: {"story_updated": days_ago(400), "last_probed": stamp(newest)},
            102: {"story_updated": days_ago(400), "last_probed": stamp(ago(days=10))},
            103: {"story_updated": days_ago(400), "last_probed": stamp(ago(days=20))},
        })
        answer = launch_check.stored_answer([root], index_path=index_path)
        assert answer.checked_at == newest.replace(microsecond=0)

    def test_a_story_never_checked_does_not_make_the_answer_look_old(self, library):
        """A story just downloaded has never been asked about: the first round asks it."""
        root, index_path = library
        checked = ago(hours=1)
        set_index(index_path, root, {
            101: {"story_updated": days_ago(3), "last_probed": stamp(checked)},
            102: {"story_updated": days_ago(3), "last_probed": stamp(checked)},
        })
        answer = launch_check.stored_answer([root], index_path=index_path)
        assert answer.checked_at == checked.replace(microsecond=0)

    def test_the_line_says_how_long_ago(self):
        now = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
        answer = launch_check.StoredAnswer(waiting=3, checked_at=now - timedelta(hours=5, minutes=40))
        assert launch_check.stored_answer_line(answer, now=now) == (
            "3 stories in your library have new chapters. Library > Download New Chapters "
            "(Ctrl+Shift+N) gets them. Last checked 5 hours ago."
        )

    @pytest.mark.parametrize(
        "how_long, words",
        [
            (timedelta(seconds=30), "just now"),
            (timedelta(minutes=1), "1 minute ago"),
            (timedelta(minutes=59), "59 minutes ago"),
            (timedelta(hours=1), "1 hour ago"),
            (timedelta(hours=47, minutes=59), "47 hours ago"),
            (timedelta(hours=48), "2 days ago"),
            (timedelta(days=12), "12 days ago"),
            # A clock that has been put back.
            (timedelta(hours=-3), "just now"),
        ],
    )
    def test_how_long_ago(self, how_long, words):
        now = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
        assert launch_check.how_long_ago(now - how_long, now=now) == words


# ── 3. The schedule ──────────────────────────────────────────────


class TestTheSchedule:
    def test_a_story_quiet_for_over_two_years_is_asked_every_60_days(self):
        """209 of Matt's 312 unfinished FanFiction.net stories. Marked abandoned instead, even a forced recheck would leave them out."""
        assert launch_check.recheck_interval_for("2024-12-08", today=TODAY) == 60 * DAY
        assert launch_check.recheck_interval_for("2024-12-09", today=TODAY) == 30 * DAY

    def test_how_often_a_recently_updated_story_is_asked_is_the_settings(self):
        for updated in ("2026-12-01", None):
            assert launch_check.recheck_interval_for(updated, today=TODAY, active_s=3 * HOUR) == 3 * HOUR
        # Quieter stories keep their own intervals.
        assert launch_check.recheck_interval_for("2026-09-01", today=TODAY, active_s=3 * HOUR) == 7 * DAY

    @pytest.mark.parametrize(
        "saved, seconds",
        [
            (None, 6 * HOUR),
            ("", 6 * HOUR),
            (str(3 * HOUR), 3 * HOUR),
            (str(24 * HOUR), 24 * HOUR),
            ("not a number", 6 * HOUR),
            # Never more often than every two hours, whatever the settings file says.
            ("60", 2 * HOUR),
        ],
    )
    def test_the_setting(self, saved, seconds):
        class Prefs:
            def get(self, key, default=None):
                assert key == prefs_module.KEY_ACTIVE_STORY_RECHECK_S
                return saved

        assert launch_check.active_recheck_s(Prefs()) == seconds

    def test_each_story_keeps_its_own_spread_within_a_tenth(self):
        factors = [launch_check._spread(url_of(number)) for number in range(1, 301)]
        assert all(1 - launch_check.SPREAD <= factor < 1 + launch_check.SPREAD for factor in factors)
        assert [launch_check._spread(url_of(number)) for number in range(1, 301)] == factors
        # Spread over the whole range, not bunched in one corner of it.
        assert min(factors) < 0.92 and max(factors) > 1.08

    def test_stories_checked_together_stop_coming_due_together(self):
        """After Check All Stories for Updates, 253 of Matt's stories came due on one day a month later: half an hour of asking FanFiction.net in one go."""
        checked = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)
        entry = {"story_updated": "2026-01-01", "last_probed": stamp(checked)}
        due_days = set()
        for number in range(1, 254):
            day = 0
            while not launch_check._due(url_of(number), entry, now=checked + timedelta(days=day)):
                day += 1
            due_days.add(day)
        assert min(due_days) >= 27 and max(due_days) <= 33
        assert len(due_days) >= 6

    def test_a_story_is_due_at_its_own_spread_interval(self):
        url = url_of(102)
        interval = 7 * DAY * launch_check._spread(url)
        now = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
        entry = {"story_updated": "2026-09-01"}
        entry["last_probed"] = stamp(now - timedelta(seconds=interval - 120))
        assert not launch_check._due(url, entry, now=now)
        entry["last_probed"] = stamp(now - timedelta(seconds=interval + 120))
        assert launch_check._due(url, entry, now=now)


# ── A round of the check ─────────────────────────────────────────


class TestARound:
    def test_it_says_how_many_it_asked_and_how_many_it_found(self, library, monkeypatch):
        root, index_path = library
        set_index(index_path, root, {101: {"last_probed": stamp(ago(hours=1)), "remote_chapter_count": 9}})
        site = FakeSite({url_of(102): 5, url_of(103): 4})
        plug_in(monkeypatch, site)
        result = check_round(root, index_path)
        assert result == launch_check.CheckResult(asked=2, found=1, waiting=2)

    def test_a_recently_updated_story_is_asked_again_after_six_hours(self, library, monkeypatch):
        root, index_path = library
        set_index(index_path, root, {
            101: {"story_updated": days_ago(2), "last_probed": stamp(ago(hours=7))},
            102: {"story_updated": days_ago(2), "last_probed": stamp(ago(hours=5))},
            103: {"story_updated": days_ago(2), "last_probed": stamp(ago(hours=7))},
        })
        site = FakeSite({url_of(101): 3, url_of(103): 4})
        plug_in(monkeypatch, site)
        check_round(root, index_path)
        assert sorted(site.asked) == [url_of(101), url_of(103)]

    def test_preferences_can_make_it_less_often(self, library, monkeypatch):
        root, index_path = library
        set_index(index_path, root, {
            number: {"story_updated": days_ago(2), "last_probed": stamp(ago(hours=7))}
            for number in (101, 102, 103)
        })
        site = FakeSite({})
        plug_in(monkeypatch, site)
        result = check_round(root, index_path, active_s=12 * HOUR)
        assert site.asked == []
        assert result.asked == 0

    def test_both_library_folders_are_asked_in_one_go(self, library, tmp_path, monkeypatch):
        """The adult folder's four seconds of asking waited behind FanFiction.net's two minutes in the main folder."""
        root, index_path = library
        adult = tmp_path / "adult"
        adult.mkdir()
        ficary_epub(adult, title="Story 201", url=f"{url_of(201)}/1/", chapters=2, story_id=201)
        scan(adult, index_path=index_path)
        adult = adult.resolve()
        runs = []

        def run(queue, args, workers, *, on_probe_complete, **options):
            runs.append(sorted(entry["url"] for entry in queue))
            for entry in queue:
                on_probe_complete(entry["url"], entry["local"] + 1)
            return 0

        result = launch_check.check_for_new_chapters(
            [root, adult], cancel_event=threading.Event(), index_path=index_path, run_update_queue=run,
        )
        assert runs == [sorted([url_of(101), url_of(102), url_of(103), url_of(201)])]
        # Each answer went into its own folder's part of the index.
        main_stories = dict(LibraryIndex.load(index_path).stories_in(root))
        adult_stories = dict(LibraryIndex.load(index_path).stories_in(adult))
        assert main_stories[url_of(102)]["remote_chapter_count"] == 3
        assert adult_stories[url_of(201)]["remote_chapter_count"] == 3
        assert url_of(201) not in main_stories
        assert result == launch_check.CheckResult(asked=4, found=4, waiting=4)

    def test_answers_are_not_written_when_the_window_says_not_to(self, library, monkeypatch):
        """While an import, a reorganize or a rescan runs, each of which writes the whole index when it ends and fails if anything else wrote it meanwhile."""
        root, index_path = library
        before = dict(LibraryIndex.load(index_path).stories_in(root))
        site = FakeSite({url_of(101): 5, url_of(102): 2, url_of(103): 4})
        plug_in(monkeypatch, site)
        check_round(root, index_path, may_record=lambda: False)
        assert len(site.asked) == 3
        assert dict(LibraryIndex.load(index_path).stories_in(root)) == before


# ── 2. The rounds ────────────────────────────────────────────────


class Clock:
    def __init__(self, now: float = 1_000_000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


class Rounds:
    """A stand-in round that writes down when it ran, and the cancel event it was given."""

    def __init__(self, clock):
        self.clock = clock
        self.ran: list[float] = []
        self.cancels: list[threading.Event] = []

    def __call__(self, cancel_event):
        self.ran.append(self.clock())
        self.cancels.append(cancel_event)


def schedule(*, busy=lambda: False, before_first_round=None):
    clock = Clock()
    rounds = Rounds(clock)
    checks = BackgroundCheck(rounds, library_busy=busy, before_first_round=before_first_round, clock=clock)
    return checks, rounds, clock


def look(checks, clock, *, after: float) -> bool:
    """Wait ``after`` seconds by the clock, as the thread would, and look once."""
    clock.now += after
    return checks._step()


def until_a_round(checks, clock, *, limit: float = 3 * ROUND_EVERY_S) -> float:
    """Look every 30 seconds, as the thread does, until a round runs; how long that took."""
    waited = 0.0
    while waited < limit:
        waited += 30
        if look(checks, clock, after=30):
            return waited
    raise AssertionError(f"no round within {limit} seconds")


class TestTheRounds:
    def test_the_first_round_runs_at_once_after_the_stored_answer(self):
        order = []
        checks, rounds, clock = schedule(before_first_round=lambda cancel_event: order.append(("stored answer", cancel_event)))
        assert checks._step()
        assert len(rounds.ran) == 1
        # The stored answer belongs to the first round: Stop then stops both.
        assert order == [("stored answer", rounds.cancels[0])]
        assert look(checks, clock, after=30) is False
        assert len(order) == 1, "the stored answer is said once"

    def test_the_next_round_comes_an_hour_after_the_last_began(self):
        checks, rounds, clock = schedule()
        checks._step()
        assert until_a_round(checks, clock) == ROUND_EVERY_S
        assert len(rounds.ran) == 2

    def test_no_round_starts_while_the_library_is_busy_and_one_starts_once_it_is_free(self):
        busy = [True]
        checks, rounds, clock = schedule(busy=lambda: busy[0])
        assert not checks._step()
        assert not look(checks, clock, after=30)
        busy[0] = False
        assert look(checks, clock, after=30)
        assert rounds.ran == [clock.now]

    def test_waking_from_sleep_brings_a_round_two_minutes_later(self):
        """Even before the hour is up: the laptop was away, and what was posted meanwhile is news."""
        checks, rounds, clock = schedule()
        checks._step()
        look(checks, clock, after=30)
        # Twenty minutes asleep inside one wait.
        assert not look(checks, clock, after=30 + 20 * 60)
        assert checks.next_round_at == clock.now + AFTER_WAKING_S
        assert until_a_round(checks, clock) == AFTER_WAKING_S
        assert len(rounds.ran) == 2

    def test_after_a_night_asleep_the_round_still_waits_for_the_network(self):
        checks, rounds, clock = schedule()
        checks._step()
        assert not look(checks, clock, after=10 * HOUR)
        assert len(rounds.ran) == 1
        assert checks.next_round_at == clock.now + AFTER_WAKING_S

    def test_a_slow_wait_is_not_taken_for_sleep(self):
        checks, rounds, clock = schedule()
        checks._step()
        look(checks, clock, after=30)
        look(checks, clock, after=30 + ASLEEP_S - 1)
        assert checks.next_round_at == rounds.ran[0] + ROUND_EVERY_S

    def test_a_clock_put_back_does_not_hold_the_rounds_off(self):
        checks, rounds, clock = schedule()
        checks._step()
        clock.now -= 10 * DAY
        checks._step()
        assert checks.next_round_at <= clock.now + ROUND_EVERY_S

    def test_stop_ends_the_round_in_progress_and_the_next_comes_on_schedule(self):
        checks, rounds, clock = schedule()
        began = threading.Event()

        def a_long_round(cancel_event):
            rounds.cancels.append(cancel_event)
            began.set()
            cancel_event.wait(10)

        checks._run_round = a_long_round
        runner = threading.Thread(target=checks._step, daemon=True)
        runner.start()
        assert began.wait(5)
        started = clock.now
        clock.now += 40
        checks.stop_round()
        runner.join(5)
        assert not runner.is_alive()
        assert rounds.cancels[0].is_set()
        assert checks.next_round_at == started + ROUND_EVERY_S
        assert not checks.closed

    def test_a_library_job_ends_the_round_in_progress_and_the_next_comes_once_it_is_over(self):
        busy = [False]
        checks, rounds, clock = schedule(busy=lambda: busy[0])
        began = threading.Event()

        def a_long_round(cancel_event):
            rounds.cancels.append(cancel_event)
            began.set()
            cancel_event.wait(10)

        checks._run_round = a_long_round
        runner = threading.Thread(target=checks._step, daemon=True)
        runner.start()
        assert began.wait(5)
        clock.now += 40
        checks.stop_round(again_when_free=True)
        busy[0] = True
        runner.join(5)
        assert checks.next_round_at == clock.now + AFTER_A_JOB_S
        checks._run_round = rounds
        # Half an hour of the job, looked at every 30 seconds.
        for _ in range(60):
            assert not look(checks, clock, after=30)
        busy[0] = False
        assert look(checks, clock, after=30)

    def test_each_round_has_its_own_cancel_event(self):
        """Stopping one round leaves the next alone; the window used to keep one event that, once set, was set for good."""
        checks, rounds, clock = schedule()
        checks._step()
        until_a_round(checks, clock)
        assert len(rounds.cancels) == 2
        assert rounds.cancels[0] is not rounds.cancels[1]

    def test_stop_between_rounds_changes_nothing(self):
        checks, rounds, clock = schedule()
        checks._step()
        due = checks.next_round_at
        checks.stop_round(again_when_free=True)
        assert checks.next_round_at == due
        assert not rounds.cancels[0].is_set()

    def test_closing_ends_the_round_in_progress_and_no_other_starts(self):
        checks, rounds, clock = schedule()
        began = threading.Event()

        def a_long_round(cancel_event):
            rounds.cancels.append(cancel_event)
            began.set()
            cancel_event.wait(10)

        checks._run_round = a_long_round
        runner = threading.Thread(target=checks._step, daemon=True)
        runner.start()
        assert began.wait(5)
        checks.close()
        runner.join(5)
        assert rounds.cancels[0].is_set()
        assert checks.closed
        assert not look(checks, clock, after=2 * ROUND_EVERY_S)
        checks.start()
        assert checks._thread is None, "a closed check never starts its thread"

    def test_a_round_that_fails_does_not_stop_the_rounds(self):
        checks, rounds, clock = schedule()

        def broken(cancel_event):
            raise RuntimeError("the index is unreadable")

        checks._run_round = broken
        assert checks._step()
        checks._run_round = rounds
        assert until_a_round(checks, clock) == ROUND_EVERY_S


class TestTheThread:
    def test_it_runs_the_first_round_at_once_and_ends_when_closed(self):
        ran = threading.Event()
        names = []

        def a_round(cancel_event):
            names.append(threading.current_thread().name)
            ran.set()

        checks = BackgroundCheck(a_round, library_busy=lambda: False, wait_s=0.05)
        checks.start()
        assert ran.wait(5)
        assert names == [THREAD_NAME]
        thread = checks._thread
        assert thread.daemon
        started = time.monotonic()
        checks.close()
        thread.join(5)
        assert not thread.is_alive()
        assert time.monotonic() - started < 2

    def test_starting_twice_makes_one_thread(self):
        checks = BackgroundCheck(lambda cancel_event: None, library_busy=lambda: True, wait_s=0.05)
        try:
            checks.start()
            first = checks._thread
            checks.start()
            assert checks._thread is first
        finally:
            checks.close()
