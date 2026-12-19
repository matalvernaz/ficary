"""Checking the library for new chapters while Ficary is open.

Part of the library-first main window, chosen by the maintainer: Ficary
quietly asks each site how many chapters the stories it has not checked
lately now have, and says in one line how many stories have new chapters
waiting. How often a story is asked goes by how recently it last updated
(see ``recheck_interval_for``). Nothing is downloaded here. Library >
Download New Chapters (Ctrl+Shift+N) does that, for exactly what this
check found and without asking the sites again: the answers go into the
library index as ``remote_chapter_count``, which an update reads as
"owed chapters". Library > Check All Stories for Updates (Ctrl+U) asks
about every story and downloads what is new.

It runs the same probe loop as Ctrl+U (``cli._run_update_queue`` in
dry-run), so the Cloudflare breaker and the per-site pacing apply, and
it holds each site's download slot around every check, so it takes
turns with downloads instead of adding to a site's request rate.

It used to run once, as Ficary opened, and say its line when it had
asked every story that was due. Matt found that "always really slow"
(2026-12-09): FanFiction.net is asked one story at a time, about seven
seconds each, so the line came two minutes after Ficary opened, and
nothing was asked again while it stayed open, often most of a day. Now
the window says the answer stored from the last check at once
(``stored_answer``), with how long ago that was, and the check runs in
rounds in the background while the window is open
(``ficary/library/background_check.py``). Each story's interval is
stretched or shrunk a little, by an amount of its own (``_spread``), so
stories checked together stop coming due together.
"""
from __future__ import annotations

import hashlib
import logging
import threading
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Optional

logger = logging.getLogger(__name__)

# How often a story is asked about goes by how long ago it last updated
# on its site (chosen by the maintainer): asking every story every day
# made the check take most of an hour on a big FanFiction.net library,
# at its six seconds a story. Most unfinished stories in a library have
# been quiet for months. A quiet one that wakes up is found within its
# interval by this check, and at once by Check All Stories for Updates.
_HOUR_S = 60 * 60
_DAY_S = 24 * _HOUR_S
ACTIVE_STORY_DAYS = 30          # updated this recently: as often as Preferences says
SLOWING_STORY_DAYS = 182        # this recently: weekly
QUIET_STORY_DAYS = 730          # this recently: monthly; longer ago: every 60 days
_WEEK_S = 7 * _DAY_S
_MONTH_S = 30 * _DAY_S
# For stories quiet over two years: 209 of the 312 unfinished
# FanFiction.net stories in Matt's library (2026-12-09), half an hour of
# asking every month. They are not marked abandoned: that would leave
# them out of even a forced recheck.
_TWO_MONTHS_S = 60 * _DAY_S

# How often a story that updated in the last 30 days is asked about: the
# choices on the General page of Preferences, and the one taken until
# another is chosen. Each FanFiction.net story asked every six hours is
# four requests a day; 18 such stories in Matt's library make about 83
# a day with the quieter ones, where one Check All Stories is 325.
ACTIVE_RECHECK_CHOICES_S = (2 * _HOUR_S, 3 * _HOUR_S, 6 * _HOUR_S, 12 * _HOUR_S, 24 * _HOUR_S)
DEFAULT_ACTIVE_RECHECK_S = 6 * _HOUR_S
# Never more often than this, whatever the settings file says.
MIN_ACTIVE_RECHECK_S = 2 * _HOUR_S

# Each story's interval is stretched or shrunk by up to this fraction.
# After Check All Stories for Updates every story has been asked within
# the same hour, and without this they all came due together again: 253
# of Matt's stories in one 30-minute check a month later.
SPREAD = 0.1

# Answers kept in memory before they are written to the index, so a
# check cut short by closing Ficary still keeps most of what it learned.
_STAMP_FLUSH_EVERY = 25

# A recheck interval longer than any library can be old. Used to read
# what is waiting without counting anything as due for a check.
_NEVER_DUE_S = 10 ** 12


def _quiet(line: str) -> None:
    """Where the probe loop's per-story lines go: the debug log only.
    The window says one line for a whole check.

    Marked ``ui_already_emitted`` so the main window's status log leaves
    them out. It shows whatever level the log is set to, so at Debug a
    launch put a line there for every story in the library, thousands
    in a big one."""
    logger.debug("%s", line.rstrip(), extra={"ui_already_emitted": True})


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _day_of(text) -> Optional[date]:
    """The date at the start of ``text`` (YYYY-MM-DD...), or None."""
    try:
        return date.fromisoformat(str(text or "")[:10])
    except ValueError:
        return None


def _moment_of(text) -> Optional[datetime]:
    """The moment an index timestamp (ISO 8601, UTC) names, or None."""
    raw = str(text or "")
    if not raw:
        return None
    try:
        moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def updated_recently(story_updated, *, today: date) -> bool:
    """Whether a story is one of those asked about most often: updated on
    its site in the last 30 days, or with no date to go by."""
    updated = _day_of(story_updated)
    return updated is None or (today - updated).days <= ACTIVE_STORY_DAYS


def recheck_interval_for(story_updated, *, today: date, active_s: int = DEFAULT_ACTIVE_RECHECK_S) -> int:
    """How long a story may go between checks, by when it last updated on
    its site. ``active_s`` is for a story updated in the last 30 days, and
    for a story with no date, which is asked as often as those."""
    if updated_recently(story_updated, today=today):
        return active_s
    quiet_days = (today - _day_of(story_updated)).days
    if quiet_days <= SLOWING_STORY_DAYS:
        return _WEEK_S
    if quiet_days <= QUIET_STORY_DAYS:
        return _MONTH_S
    return _TWO_MONTHS_S


def _spread(url: str) -> float:
    """How much this story's interval is stretched or shrunk: a factor
    between 1 - SPREAD and 1 + SPREAD. It comes from the story's address,
    so it is the same for the story every time: a story checked every
    6 hours and 20 minutes stays on that, and the stories asked together
    by one check drift apart instead of all coming due at once."""
    digest = hashlib.sha256(url.encode("utf-8")).digest()
    fraction = int.from_bytes(digest[:8], "big") / float(1 << 64)
    return 1 - SPREAD + 2 * SPREAD * fraction


def _due(url: str, index_entry, *, now: datetime, active_s: int = DEFAULT_ACTIVE_RECHECK_S) -> bool:
    """Whether a story is due to be asked about: never asked, or asked
    longer ago than its interval, spread."""
    if not index_entry:
        return True
    last = _moment_of(index_entry.get("last_probed"))
    if last is None:
        return True
    interval = recheck_interval_for(index_entry.get("story_updated"), today=now.date(), active_s=active_s)
    return (now - last).total_seconds() >= interval * _spread(url)


def active_recheck_s(prefs) -> int:
    """How often a story updated in the last 30 days is asked about, from
    Preferences; never more often than every two hours."""
    from .. import prefs as _p

    try:
        seconds = int(prefs.get(_p.KEY_ACTIVE_STORY_RECHECK_S) or DEFAULT_ACTIVE_RECHECK_S)
    except (TypeError, ValueError):
        seconds = DEFAULT_ACTIVE_RECHECK_S
    return max(MIN_ACTIVE_RECHECK_S, seconds)


def library_roots(prefs) -> list[Path]:
    """The library folder and the separate adult folder, when set, that
    exist on disk: the two roots Ctrl+U checks."""
    from .. import prefs as _p

    roots: list[Path] = []
    for key in (_p.KEY_LIBRARY_PATH, _p.KEY_LIBRARY_ADULT_PATH):
        raw = (prefs.get(key) or "").strip()
        if not raw:
            continue
        folder = Path(raw).expanduser()
        if not folder.is_dir():
            continue
        try:
            resolved = folder.resolve()
        except OSError:
            resolved = folder
        if all(resolved != existing for existing in roots):
            roots.append(resolved)
    return roots


def _waiting(queue_entry) -> bool:
    """Whether a refresh-queue entry is a story known to have more
    chapters on its site than in its file."""
    remote = queue_entry.get("remote")
    return isinstance(remote, int) and remote > (queue_entry.get("local") or 0)


def waiting_stories(root: Path, *, index_path: Optional[Path] = None) -> set[str]:
    """The addresses of the stories in ``root`` that have more chapters on
    their site than in their file, found the way Ctrl+U will find them
    (see ``stories_waiting``)."""
    from .refresh import build_refresh_queue

    queue, _skipped = build_refresh_queue(
        root, index_path=index_path, skip_complete=True,
        recheck_interval_s=_NEVER_DUE_S, progress=_quiet,
    )
    return {entry["url"] for entry in queue if _waiting(entry)}


def stories_waiting(root: Path, *, index_path: Optional[Path] = None) -> int:
    """How many stories in ``root`` have more chapters on their site than
    in their file, counted the way Ctrl+U will find them: unfinished
    stories whose last check found more chapters than the file has. A
    story whose last update failed in a way that repeats while its book
    is unchanged (a paywall, a book an update can't add to) is left out,
    as updates leave it out: counted, it was announced at every launch
    and failed at every update (Matt, 2026-12-04)."""
    return len(waiting_stories(root, index_path=index_path))


def _has_stories(roots: Iterable[Path], index_path: Optional[Path]) -> bool:
    from .index import LibraryIndex

    try:
        index = LibraryIndex.load(index_path)
    except Exception:  # noqa: BLE001 - an unreadable index is reported elsewhere
        logger.debug("library index could not be read for the check for new chapters", exc_info=True)
        return False
    for root in roots:
        for _url, _entry in index.stories_in(root):
            return True
    return False


def _index_entries(root: Path, index_path: Optional[Path]) -> dict:
    """The index's entries for ``root`` by address; empty when the index
    can't be read."""
    from .index import LibraryIndex

    try:
        return dict(LibraryIndex.load(index_path).stories_in(root))
    except Exception:  # noqa: BLE001 - ask about everything rather than nothing
        logger.debug("library index could not be read for the check's schedule", exc_info=True)
        return {}


@dataclass(frozen=True)
class CheckResult:
    """How a check for new chapters went."""

    asked: int
    """How many stories the sites were asked about."""
    found: int
    """How many stories it found new chapters for that weren't known to have them before it."""
    waiting: int
    """How many stories in the library have new chapters, after it."""


def check_for_new_chapters(
    roots: Iterable[Path],
    *,
    cancel_event: threading.Event,
    index_path: Optional[Path] = None,
    active_s: int = DEFAULT_ACTIVE_RECHECK_S,
    run_update_queue: Optional[Callable] = None,
    now: Optional[Callable[[], datetime]] = None,
    may_record: Optional[Callable[[], bool]] = None,
    hide_problems_of: Optional[Callable[[dict], bool]] = None,
) -> Optional[CheckResult]:
    """Ask each site for the chapter count of every unfinished story in
    ``roots`` that is due (``_due``; ``active_s`` is the interval for the
    stories updated in the last 30 days), record the answers in the
    library index, and say how it went.

    The folders' stories are asked in one go, each site's beside the
    others', where the adult folder used to wait its turn: four seconds
    of asking held up by FanFiction.net's two minutes in the main folder.

    ``may_record``, if given, is asked before answers are written to the
    index. Answers it refuses are dropped and asked again next time: the
    main window refuses while an import, a reorganize or a rescan runs,
    each of which writes the whole index when it ends and fails if
    anything else wrote it in the meantime.

    ``hide_problems_of``, if given, takes a queue entry and says whether
    the warnings logged while its story is asked about are to stay out
    of the status pane (``cli._run_update_queue``): the main window
    passes it for the adult stories while Show adult is unticked.

    Returns None when there is nothing to report on: no stories in the
    index for these folders, or ``cancel_event`` was set before the end
    (Stop, a library job, or the window closing). Nothing is downloaded.
    """
    from .. import cli
    from ..download_queue import site_slot
    from .index import LibraryIndex
    from .refresh import build_refresh_queue, default_refresh_args

    roots = list(roots)
    if not roots or not _has_stories(roots, index_path):
        return None
    run = run_update_queue or cli._run_update_queue
    moment = (now or _utc_now)()

    to_ask: list[dict] = []
    skipped_count = 0
    waiting_before: set[tuple[Path, str]] = set()
    # Which folder each story asked about is in, to record its answer there.
    roots_of: dict[str, list[Path]] = {}
    for root in roots:
        if cancel_event.is_set():
            return None
        # No recheck interval: the schedule below decides who is asked.
        probe_queue, skipped = build_refresh_queue(
            root, index_path=index_path, skip_complete=True, progress=_quiet,
        )
        skipped_count += len(skipped)
        in_index = _index_entries(root, index_path)
        # Stories whose last check already found new chapters are known
        # to be waiting; of the rest, only those due by how recently they
        # last updated are asked about.
        for entry in probe_queue:
            if "remote" in entry:
                if _waiting(entry):
                    waiting_before.add((root, entry["url"]))
                continue
            if _due(entry["url"], in_index.get(entry["url"]), now=moment, active_s=active_s):
                to_ask.append(entry)
                roots_of.setdefault(entry["url"], []).append(root)

    if to_ask:
        args = default_refresh_args(dry_run=True)
        answers: dict = {}
        answers_lock = threading.Lock()

        def flush_locked():
            if not answers:
                return
            if may_record is not None and not may_record():
                logger.info(
                    "Not recording %d answers of the check for new chapters while the "
                    "library index is being rewritten; they are asked again next time.",
                    len(answers),
                )
                answers.clear()
                return
            by_root: dict[Path, dict] = {}
            for url, count in answers.items():
                for root in roots_of.get(url, ()):
                    by_root.setdefault(root, {})[url] = count
            for root, probed in by_root.items():
                try:
                    LibraryIndex.load(index_path).mark_probed(root, probed)
                except Exception:  # noqa: BLE001 - a lost batch is asked about again next time
                    logger.warning("Could not record the check for new chapters' answers", exc_info=True)
            answers.clear()

        def on_probe_complete(url, remote_count=None):
            with answers_lock:
                answers[url] = remote_count
                if len(answers) >= _STAMP_FLUSH_EVERY:
                    flush_locked()

        # Passed only when given, so every other call is as it was.
        hiding = {} if hide_problems_of is None else {"hide_problems_of": hide_problems_of}
        try:
            run(
                to_ask, args, args.probe_workers,
                skipped_count=skipped_count,
                label="Check for new chapters",
                progress=_quiet,
                on_probe_complete=on_probe_complete,
                cancel_event=cancel_event,
                probe_guard=lambda site_name: site_slot(site_name, cancel_event=cancel_event),
                **hiding,
            )
        finally:
            with answers_lock:
                flush_locked()

    if cancel_event.is_set():
        return None
    waiting_after = {
        (root, url) for root in roots for url in waiting_stories(root, index_path=index_path)
    }
    return CheckResult(
        asked=len(to_ask),
        found=len(waiting_after - waiting_before),
        waiting=len(waiting_after),
    )


@dataclass(frozen=True)
class StoredAnswer:
    """What the library index holds from the checks so far, read without
    asking any site."""

    waiting: int
    """How many stories have new chapters waiting."""
    checked_at: datetime
    """How fresh that is: when the stories most likely to have new
    chapters, those updated in the last 30 days, were last checked, the
    one checked longest ago. With none of those checked, when any story
    was last checked."""


def stored_answer(
    roots: Iterable[Path],
    *,
    index_path: Optional[Path] = None,
    now: Optional[Callable[[], datetime]] = None,
) -> Optional[StoredAnswer]:
    """The answer the last checks left in the library index, for the
    window to say the moment it opens instead of two minutes later.
    None when no story in these folders has ever been checked, so there
    is no answer yet. Asks no site and writes nothing."""
    from .refresh import build_refresh_queue

    today = (now or _utc_now)().date()
    waiting = 0
    recent: list[datetime] = []
    others: list[datetime] = []
    for root in roots:
        queue, _skipped = build_refresh_queue(
            root, index_path=index_path, skip_complete=True, progress=_quiet,
        )
        in_index = _index_entries(root, index_path)
        for entry in queue:
            index_entry = in_index.get(entry["url"]) or {}
            checked = _moment_of(index_entry.get("last_probed"))
            if _waiting(entry):
                waiting += 1
            elif checked is not None and updated_recently(index_entry.get("story_updated"), today=today):
                recent.append(checked)
                continue
            if checked is not None:
                others.append(checked)
    if recent:
        checked_at = min(recent)
    elif others:
        checked_at = max(others)
    else:
        return None
    return StoredAnswer(waiting=waiting, checked_at=checked_at)


def _count(number: int, thing: str) -> str:
    return f"{number} {thing}" if number == 1 else f"{number} {thing}s"


def how_long_ago(then: datetime, *, now: Optional[datetime] = None) -> str:
    """``then`` from now in a few words: "just now", "5 minutes ago",
    "3 hours ago", "2 days ago"."""
    seconds = max(0, int(((now or _utc_now()) - then).total_seconds()))
    minutes = seconds // 60
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{_count(minutes, 'minute')} ago"
    hours = minutes // 60
    if hours < 48:
        return f"{_count(hours, 'hour')} ago"
    return f"{_count(hours // 24, 'day')} ago"


# The menu item the line points at: it downloads exactly the stories
# this check found, without asking the sites again.
DOWNLOAD_NEW_CHAPTERS = "Download New Chapters"
DOWNLOAD_NEW_CHAPTERS_KEYS = "Ctrl+Shift+N"


def waiting_summary(waiting: int) -> str:
    """The one line the status pane gets when a check is done."""
    if waiting <= 0:
        return "No stories in your library have new chapters."
    stories = "1 story in your library has" if waiting == 1 else f"{waiting} stories in your library have"
    them = "it" if waiting == 1 else "them"
    return (
        f"{stories} new chapters. Library > {DOWNLOAD_NEW_CHAPTERS} "
        f"({DOWNLOAD_NEW_CHAPTERS_KEYS}) gets {them}."
    )


def stored_answer_line(answer: StoredAnswer, *, now: Optional[datetime] = None) -> str:
    """The line the window says as it opens: the stored answer, and how
    long ago it was checked."""
    return f"{waiting_summary(answer.waiting)} Last checked {how_long_ago(answer.checked_at, now=now)}."
