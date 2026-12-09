"""Checking the library for new chapters in rounds while the main window is open.

Matt leaves Ficary open eight to twenty-three hours at a time, and it
used to check for new chapters only as it opened, so a long session found
nothing new unless he ran Check All Stories for Updates: 36 minutes on
his library (2026-12-09). Now a round of the check runs as the window
opens, again every hour, and a couple of minutes after the computer
wakes from sleep. A round asks only the stories that are due
(``launch_check.recheck_interval_for``), so most rounds ask about a few
stories or none.

Rounds are timed by the wall clock, looked at after every short wait, as
the watchlist poll does. A wait on Windows doesn't count the time the
computer spends asleep, so one long wait would put the next round off
by however long it slept.

One sweep of the library at a time: no round starts while a library job
(an update, an import, a reorganize) or the story list's Rescan runs. A
job starting stops the round in progress, and the next round comes once
the library is free. Stop ends the round in progress, and the next comes
on schedule. Installing an update, closing the window and switching the
check off in Preferences end the rounds for good: a check still asking a
site while Ficary exited held up installing an update by up to two
minutes (2026-12-01).
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Optional

logger = logging.getLogger(__name__)

THREAD_NAME = "ficary-new-chapter-check"

# A round every hour, counted from when the last one started.
ROUND_EVERY_S = 60 * 60
# How long after the computer wakes the next round comes: the network
# can take a little while to come back.
AFTER_WAKING_S = 2 * 60
# How long after a library job stopped a round the next one may start,
# once the library is free. A job marks itself as running just after it
# stops the round, so without this a round could start in between.
AFTER_A_JOB_S = 30
# How long each wait is: the clock is looked at this often.
WAIT_S = 30
# The clock moved on this much further than a wait: the computer slept.
ASLEEP_S = 5 * 60


class BackgroundCheck:
    """One thread that runs the check for new chapters in rounds.

    ``run_round(cancel_event)`` runs one round; it must end soon after
    ``cancel_event`` is set. ``library_busy()`` says whether a library job
    or a rescan is running, beside which no round starts.
    ``before_first_round(cancel_event)``, if given, runs at the start of
    the first round, with that round's cancel event: the main window says
    the stored answer there. Both run on this object's thread.
    """

    def __init__(
        self,
        run_round: Callable[[threading.Event], None],
        *,
        library_busy: Callable[[], bool],
        before_first_round: Optional[Callable[[threading.Event], None]] = None,
        clock: Callable[[], float] = time.time,
        wait_s: float = WAIT_S,
    ):
        self._run_round = run_round
        self._library_busy = library_busy
        self._before_first_round = before_first_round
        self._clock = clock
        self._wait_s = wait_s
        self._lock = threading.Lock()
        # Set for good by close(): no round starts after it.
        self._closed = threading.Event()
        # The round in progress's own cancel event, made fresh for each
        # round, so stopping one round leaves the next alone.
        self._round_cancel: Optional[threading.Event] = None
        # When the next round is due, by the wall clock: the first at once.
        self._next_round_at = float("-inf")
        self._rounds_started = 0
        self._last_look: Optional[float] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def closed(self) -> bool:
        return self._closed.is_set()

    @property
    def next_round_at(self) -> float:
        """When the next round is due, by the wall clock (``time.time``)."""
        with self._lock:
            return self._next_round_at

    def start(self) -> None:
        """Start the thread; the first round runs at once."""
        with self._lock:
            if self._thread is not None or self._closed.is_set():
                return
            self._thread = threading.Thread(target=self._run, name=THREAD_NAME, daemon=True)
            self._thread.start()

    def stop_round(self, *, again_when_free: bool = False) -> None:
        """End the round in progress, if one is. The next round comes on
        schedule, or with ``again_when_free`` (a library job stopped it) as
        soon as no library job is running. For Stop and the library's
        jobs."""
        with self._lock:
            cancel = self._round_cancel
            if cancel is None or cancel.is_set():
                return
            cancel.set()
            if again_when_free:
                self._next_round_at = self._clock() + AFTER_A_JOB_S

    def close(self) -> None:
        """End the rounds for good: the one in progress stops and no other
        starts. For installing an update, closing the window and switching
        the check off. Returns at once, from any thread."""
        self._closed.set()
        with self._lock:
            if self._round_cancel is not None:
                self._round_cancel.set()

    # ── The thread ───────────────────────────────────────────

    def _run(self) -> None:
        while not self._closed.is_set():
            try:
                ran = self._step()
            except Exception:  # noqa: BLE001 - the thread must not die and leave no checks
                logger.warning("The check for new chapters could not look at its schedule", exc_info=True)
                ran = False
            if not ran:
                self._closed.wait(self._wait_s)

    def _step(self) -> bool:
        """Look at the clock once: note a wake from sleep, and run a round
        if one is due and the library is free. Returns whether one ran."""
        now = self._clock()
        last, self._last_look = self._last_look, now
        if last is not None and now - last > self._wait_s + ASLEEP_S:
            logger.info(
                "Ficary's computer was asleep for about %d minutes; checking for new chapters in %d minutes.",
                (now - last) // 60, AFTER_WAKING_S // 60,
            )
            with self._lock:
                self._next_round_at = now + AFTER_WAKING_S
        elif last is not None and now < last:
            # The clock was put back: a round due "in" the old future
            # would wait that much longer.
            with self._lock:
                self._next_round_at = min(self._next_round_at, now + ROUND_EVERY_S)
        with self._lock:
            due = now >= self._next_round_at
        if not due or self._closed.is_set() or self._library_busy():
            return False
        self._round(now)
        # The round's own time is not time asleep.
        self._last_look = self._clock()
        return True

    def _round(self, started_at: float) -> None:
        cancel = threading.Event()
        with self._lock:
            if self._closed.is_set():
                return
            self._round_cancel = cancel
            self._next_round_at = started_at + ROUND_EVERY_S
            first = self._rounds_started == 0
            self._rounds_started += 1
        try:
            if first and self._before_first_round is not None:
                try:
                    self._before_first_round(cancel)
                except Exception:  # noqa: BLE001 - the round still runs
                    logger.warning("Saying the stored answer about new chapters failed", exc_info=True)
            if not cancel.is_set():
                self._run_round(cancel)
        except Exception:  # noqa: BLE001 - the next round still comes
            logger.warning("A round of the check for new chapters failed", exc_info=True)
        finally:
            with self._lock:
                if self._round_cancel is cancel:
                    self._round_cancel = None
