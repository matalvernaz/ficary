"""Find in stories, the Library tab's search through the text of every story, run on a thread of its own so Ficary carries on meanwhile; and the reading of stories just downloaded into the search, so the next search needn't read them. Nothing here touches wx: the main window passes callbacks, and each one hops to its own thread.

Matt approved this on 2026-12-09: "Ctrl+F on the Library tab opens Find in stories ... The index builds itself the first time you search. It runs in the background with progress in the status pane ... After that it keeps itself current: new downloads and updates go in as they happen." Reading every story the first time took 11 to 16 minutes for his 838 stories (measured 2026-12-10), so a search can be left to run with its window closed.
"""
from __future__ import annotations

import itertools
import logging
import queue
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .. import activity
from ..text_find import FindError, Search
from .index import LibraryIndex
from .template import story_is_adult
from .text_search import (
    LibraryStory,
    SearchCancelled,
    SearchIndexError,
    StoryMatches,
    StoryTextIndex,
    UpdateReport,
    default_db_path,
    old_index_note,
    using_index,
)

logger = logging.getLogger(__name__)

READING = "reading"
"""The phase in which the library's files are compared with the index, and anything new or changed is read into it."""

SEARCHING = "searching"
"""The phase in which the index is searched."""

FOUND = "found"
FAILED = "failed"
STOPPED = "stopped"

PROGRESS_INTERVAL_SECONDS = 0.1
"""How often, at most, a job reports how far it has got, besides the start of each phase, the first story read from its file, and the end of a phase. Comparing a library that hasn't changed with the index takes a fraction of a second for hundreds of stories, and a report for each would only queue up behind one another."""

LONGEST_QUERY_SAID = 60
"""How much of what is being found the status bar repeats, in characters: Find takes up to 20,000."""

_INDEX_WORK_LOCK = threading.Lock()
"""Held by whatever in this Ficary has the story-text index open: a Find in stories job for the whole of its run, the refresher for each story it reads in. So a new search waits for a stopped one to let go before it starts, a story just downloaded is never read in while a search is reading the library, and nothing writes while a search empties a damaged index. Other copies of Ficary, the command line among them, are kept apart by SQLite (library/text_search.py)."""

_job_numbers = itertools.count(1)


@dataclass(frozen=True)
class Progress:
    """How far a job has got."""

    job: int
    phase: str
    done: int
    total: int
    read: int = 0
    """While READING: the stories read from their files so far, new or changed. The rest were only compared with the index."""


@dataclass(frozen=True)
class FoundStory:
    """A story with a match, and whether the job's library index counts it as adult (``story_is_adult``)."""

    matches: StoryMatches
    adult: bool


@dataclass(frozen=True)
class Outcome:
    """How a job ended: FOUND, with the stories found (most matches first); FAILED, with why, in words for the person searching; or STOPPED."""

    job: int
    search: Search
    kind: str
    stories: tuple[FoundStory, ...] = ()
    report: Optional[UpdateReport] = None
    why: str = ""
    old_index_note: Optional[str] = None
    """When this search read stories from their files and the full-text index older versions of Ficary kept is still there: a line saying it can be deleted."""


class LibraryFindJob:
    """One Find in stories: the index brought up to date with every library the library index lists, then searched. ``on_progress(Progress)`` and ``on_done(Outcome)`` are called on the job's own thread; ``on_done`` exactly once, however it ends.

    ``adult_root`` is the separate adult library folder from Preferences, resolved, or None: read on the main thread, which owns the settings. ``closing()`` says whether Ficary is closing for good; a job looks at it, and at ``stop()``, before each story, while SQLite runs a statement, and once it has the index to itself."""

    def __init__(
        self,
        search: Search,
        *,
        adult_root: Optional[Path],
        on_progress: Callable[[Progress], None],
        on_done: Callable[[Outcome], None],
        closing: Callable[[], bool] = lambda: False,
        db_path: Optional[Path] = None,
        workers: Optional[int] = None,
        status_bar: bool = True,
    ):
        self.number = next(_job_numbers)
        self.search = search
        self._adult_root = adult_root
        self._on_progress = on_progress
        self._on_done = on_done
        self._closing = closing
        self._db_path = db_path
        self._workers = workers
        self._status_bar = status_bar
        self._stop = threading.Event()
        self._sentence_job: Optional[activity.Job] = None
        self._last_report: Optional[tuple[str, int]] = None
        self._last_report_time = 0.0
        self._thread = threading.Thread(target=self._run, name=f"library-find-{self.number}", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        """Ask the job to stop. It does at its next look (see the class), keeping every story read so far, and ends STOPPED."""
        self._stop.set()

    def stopped(self) -> bool:
        """Whether the job has been asked to stop, or Ficary is closing."""
        return self._stop.is_set() or self._closing()

    def is_running(self) -> bool:
        return self._thread.is_alive()

    def join(self, timeout: Optional[float] = None) -> None:
        self._thread.join(timeout)

    # ── on the job's thread ───────────────────────────────────────

    def _run(self) -> None:
        sentence = activity.Job(self._sentence(READING, 0, 0, 0)) if self._status_bar else None
        self._sentence_job = sentence
        try:
            outcome = self._find()
        except BaseException as error:  # noqa: BLE001 - on_done must hear how it ended, whatever happened
            logger.exception("Find in stories failed")
            outcome = Outcome(self.number, self.search, FAILED, why=f"Find in stories failed: {error}")
        finally:
            if sentence is not None:
                sentence.end()
        self._on_done(outcome)

    def _find(self) -> Outcome:
        # A new search waits here for the one it stopped to let go of the index.
        with _INDEX_WORK_LOCK:
            # Looked at again once the index is this job's: it may have been stopped, or Ficary begun closing, while it waited.
            if self.stopped():
                return Outcome(self.number, self.search, STOPPED)
            try:
                library_index = LibraryIndex.load()
            except Exception as error:  # noqa: BLE001 - said, as the story list says it
                logger.warning("Find in stories couldn't read the library index", exc_info=True)
                return Outcome(self.number, self.search, FAILED, why=f"The library index couldn't be read: {error}")

            def bring_up_to_date_and_search(index: StoryTextIndex):
                self._report_progress(READING, 0, 0, 0, force=True)
                report = index.bring_up_to_date(
                    library_index, None,
                    progress=lambda done, total, read: self._report_progress(READING, done, total, read),
                    cancelled=self.stopped,
                )
                # Said here, whatever the search reports: one with nothing to match in calls no progress at all.
                self._report_progress(SEARCHING, 0, 0, 0, force=True)
                found = index.search(
                    self.search, library_index, report.roots,
                    workers=self._workers,
                    progress=lambda done, total: self._report_progress(SEARCHING, done, total, 0),
                    cancelled=self.stopped,
                )
                return report, found

            try:
                report, found = using_index(bring_up_to_date_and_search, self._db_path, cancelled=self.stopped)
            except SearchCancelled:
                return Outcome(self.number, self.search, STOPPED)
            except (FindError, SearchIndexError) as error:
                return Outcome(self.number, self.search, FAILED, why=str(error))
        stories = tuple(FoundStory(matches, self._is_adult(library_index, matches)) for matches in found)
        note = old_index_note() if report.read else None
        return Outcome(self.number, self.search, FOUND, stories=stories, report=report, old_index_note=note)

    def _is_adult(self, library_index, matches: StoryMatches) -> bool:
        """Whether this job's library index counts ``matches``'s story as adult. The search only returns stories it lists (StoryTextIndex.search)."""
        entry = library_index.lookup_by_url(Path(matches.root), matches.url) or {}
        root_is_adult = False
        if self._adult_root is not None:
            try:
                root_is_adult = Path(matches.root).expanduser().resolve() == self._adult_root
            except OSError:
                root_is_adult = Path(matches.root) == self._adult_root
        return story_is_adult(entry, root_is_adult)

    def _report_progress(self, phase: str, done: int, total: int, read: int, *, force: bool = False) -> None:
        """Pass on how far the job has got: the start and end of each phase, the first story read from its file, and otherwise at most every PROGRESS_INTERVAL_SECONDS."""
        now = time.monotonic()
        first_read = read > 0 and (self._last_report is None or self._last_report[1] == 0)
        phase_changed = self._last_report is None or self._last_report[0] != phase
        if not (force or phase_changed or first_read or done >= total or now - self._last_report_time >= PROGRESS_INTERVAL_SECONDS):
            return
        self._last_report = (phase, read)
        self._last_report_time = now
        if self._sentence_job is not None:
            self._sentence_job.say(self._sentence(phase, done, total, read))
        self._on_progress(Progress(self.number, phase, done, total, read))

    def _sentence(self, phase: str, done: int, total: int, read: int) -> str:
        """What the status bar says while the job runs."""
        doing = f'Finding "{query_as_said(self.search.query)}" in your stories'
        if phase == SEARCHING:
            return f"{doing}: searching."
        if not total:
            return f"{doing}."
        if read:
            return f"{doing}: reading them into the search, {done:,} of {total:,}."
        return f"{doing}: looking for changes, {done:,} of {total:,}."


def query_as_said(query: str) -> str:
    """``query`` as a sentence about it quotes it: on one line, and cut to LONGEST_QUERY_SAID characters."""
    said = " ".join(query.split())
    if len(said) > LONGEST_QUERY_SAID:
        said = said[:LONGEST_QUERY_SAID] + "…"
    return said


class StoryTextRefresher:
    """Reads stories just downloaded or updated into the story-text index, one at a time on a thread of its own, so the next search needn't. Fed the files' paths after the library index has them (``add``).

    Only when there is an index: until someone searches, there is none, and nothing is made here; the first search reads every story anyway. Best effort: what fails is logged, and the next search's look at the files finds it. ``closing()`` says Ficary is closing for good: what is queued is dropped, and nothing more is read."""

    def __init__(self, *, closing: Callable[[], bool] = lambda: False, db_path: Optional[Path] = None):
        self._closing = closing
        self._db_path = db_path
        self._queue: queue.Queue[Optional[Path]] = queue.Queue()
        self._start_lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self.read = 0
        """How many stories it has read into the index: for the tests."""

    def add(self, path) -> None:
        """Read the story whose file is ``path`` into the index, soon."""
        if self._closing():
            return
        self._queue.put(Path(path))
        with self._start_lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="story-text-refresher", daemon=True)
                self._thread.start()

    def drop_all(self) -> None:
        """Forget whatever is queued, and let the thread end: Ficary is closing."""
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        self._queue.put(None)

    def wait_until_idle(self, timeout: float = 10.0) -> bool:
        """Wait until everything queued so far has been dealt with: for the tests. Returns whether it was."""
        finished = threading.Event()
        self._queue.put(finished)  # type: ignore[arg-type]
        return finished.wait(timeout)

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            if isinstance(item, threading.Event):
                item.set()
                continue
            # Whatever else is queued already goes with it, for one read of the library index.
            paths = [item]
            markers = []
            while True:
                try:
                    more = self._queue.get_nowait()
                except queue.Empty:
                    break
                if more is None:
                    self._queue.put(None)
                    break
                if isinstance(more, threading.Event):
                    markers.append(more)
                    continue
                paths.append(more)
            try:
                self._read_in(paths)
            except Exception:  # noqa: BLE001 - best effort; the next search finds what this missed
                logger.debug("Reading downloaded stories into the library's search failed", exc_info=True)
            for marker in markers:
                marker.set()

    def _read_in(self, paths: list[Path]) -> None:
        path_of_index = Path(self._db_path) if self._db_path is not None else default_db_path()
        if self._closing() or not path_of_index.exists():
            return
        library_index = LibraryIndex.load()
        for path in paths:
            if self._closing():
                return
            story = story_for_file(library_index, path)
            if story is None:
                continue
            with _INDEX_WORK_LOCK:
                # Looked at again with the index to itself: Ficary may have begun closing while it waited for a search to finish.
                if self._closing():
                    return
                try:
                    # create=False: an index deleted a moment ago isn't made again here, holding this one story.
                    with StoryTextIndex(path_of_index, create=False) as index:
                        index.refresh_story(story)
                except SearchIndexError:
                    logger.debug("Couldn't read %s into the library's search", path, exc_info=True)
                    continue
            self.read += 1


def story_for_file(library_index, path) -> Optional[LibraryStory]:
    """The library story whose file is ``path``, as the library index has it: under the library's own name for its folder (library-index.json's key, which the search keeps its stories under), with its entry. None when no library lists it."""
    try:
        resolved = Path(path).expanduser().resolve()
    except OSError:
        return None
    # Every library holding the file, innermost first. One can be inside another (an adult library kept in the main one), and a story is listed in whichever its download or a scan put it in: a download into the inner one is recorded in the outer (scanner._owning_root).
    holding: list[tuple[int, str, Path]] = []
    for key in library_index.library_roots():
        try:
            relative = resolved.relative_to(Path(key))
        except ValueError:
            continue
        holding.append((len(Path(key).parts), key, relative))
    holding.sort(key=lambda held: held[0], reverse=True)
    for _depth, key, relative in holding:
        for url, entry in library_index.stories_in(Path(key)):
            if entry.get("relpath") == str(relative):
                return LibraryStory(key, url, entry)
    return None
