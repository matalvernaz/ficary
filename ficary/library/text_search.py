"""The library's stories, kept ready to search the way the reader's Find searches one story: the same text, the same matching, the same places.

Matt, 2026-12-09, after Find came to the reader: "Is there a way, and would it be worth it, to wire a find thing into the entire program including the cli? ... Should it be more of a core part of the program than an addon?" Then, with the sizes and timings measured on a copy of his library put to him: "Do you think compressing the index is worth it? If so please build everything as is." So every story in the library is searched with the reader's own Find (ficary/text_find.py), and a story the library finds a match in is the story the reader opens, with the match at the place the reader's Find lands on.

What is kept, in one SQLite file, library-find.db in Ficary's data folder:

* Each chapter's text exactly as the reader's Find searches it (its heading, a blank line, then its text, as reader/document.py lays it out), compressed. A library story is read with ``LibraryStory.source``, which gives the reader the same title and author the Library tab gives it, since a file from another program is read with the title as a hint.
* A word index (SQLite's FTS5) of the same text. It only narrows which chapters are worth looking at: every chapter it lets through is searched with the reader's matcher, and it must never leave out one the matcher would find something in. So a regular expression, which can match anything, is looked for in every chapter. Words are kept the way SQLite's unicode61 tokenizer folds them; where a case-insensitive search could match characters it splits or folds differently (capital I, which matches the dotless ı it keeps as a letter of its own; Georgian and Cherokee capitals), the search is cut there and its parts looked up on their own (``_plan_for``).
* What the file was when it was read: its place, kind, SHA-256 and the title it was read with, and what says it is the same file without reading it (``_stamp``). Before each search the library's files are compared with that, and anything new or changed is read again (``StoryTextIndex.bring_up_to_date``). The first search reads every story, which takes a while on a big library (11 to 16 minutes for 838 stories on the homelab, measured 2026-12-10, the longer with the computer busy; mostly unpacking and parsing the files).

The search itself takes one snapshot of the database and hands each story's chapters to a few threads, which match them with the regex library outside Python's lock. Each story has the reader's five seconds; a search that runs out of them in any story stops altogether. Per story it finds how many matches there are, counted to COUNT_LIMIT, the first match, and the first ROWS_PER_STORY of the rows the reader's Find All would list.

The old library-search.db, the full-text index Ficary used before this, is never opened, moved or deleted here: a copy of an older Ficary may have it open, and SQLite's side files for it must stay with it. ``old_index_note`` says it can be deleted.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import sqlite3
import threading
import zlib
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator, Optional, TypeVar

import regex

from ..reader.document import make_block
from ..reader.find import Found, FoundLine, owning_line, row_label
from ..reader.source import READER_SUFFIXES, ReaderSourceError, StorySource
from ..text_find import TIME_LIMIT_SECONDS, FindOptions, Matcher, Search, TimeBudget, TookTooLong, flags_for, is_empty_query, pattern_for, what_to_try_when_too_slow

try:
    from regex import _regex as _regex_engine
except ImportError:  # a release of the regex library laid out otherwise: its list of cases isn't used
    _regex_engine = None

logger = logging.getLogger(__name__)

DATABASE_NAME = "library-find.db"
"""The file the library's story text is kept in, in Ficary's data folder. A new name: an older Ficary that finds its own library-search.db, and writes its rows into it, never mixes them with these."""

OLD_DATABASE_NAME = "library-search.db"
"""The full-text index older versions of Ficary kept. Never opened here; see ``old_index_note``."""

SCHEMA_VERSION = "3"
"""The layout of the tables. A database with another is emptied and built again (it is all read from the library's files)."""

TEXT_VERSION = "1"
"""Which version of the reader's text the kept chapters are. Bump it whenever the reader's text of a story changes (how a file is read, how a chapter is laid out or cleaned), and every library's text is read again on its next search. tests/test_library_text_search.py pins the reader's text of some stories, and says so when it changes."""

TOKENIZER = "unicode61 remove_diacritics 2"
"""How the word index splits text into words and folds them: lower case, accents taken off."""

COMPRESSION_LEVEL = 6
"""zlib's level for the kept text: 526 MB for the 1.2 billion characters of Matt's library (measured 2026-12-09)."""

LONGEST_FOLDED_RUN = 8192
"""FTS5 keeps at most 32,768 bytes of a word, cutting the rest off, and a folded character takes at most 4 bytes, so only a run of this many characters without a space can hold a word that is cut. A chapter with such a run is searched whatever the word index says, and a word this long in a search isn't looked up."""

LONGEST_KEPT_TERM_BYTES = 4 * (LONGEST_FOLDED_RUN - 1)
"""The longest a word can be in the list of words and certainly not have been cut. A word that was cut can end in the middle of a character (measured: 11,000 three-byte characters keep 32,768 bytes), so it isn't text at all; such words are left out of the list, and the chapters they are in are searched anyway."""

MOST_TERMS_PER_WORD = 1000
"""A piece of a word in the search that is part of more words of the library than this doesn't narrow the search: an OR of thousands of words takes the word index longer than it saves (measured 2026-12-10: 273 words 0.03 s, 2,649 words 1.0 s, 128,697 words over 5 minutes)."""

MOST_WORD_LIST_SCANS = 4
"""The most lookups one search makes that read the whole list of words (for the words a word of the search must end, or be inside): each reads all of it, 0.05 s for the 234,239 words of a copy of Matt's library (measured 2026-12-10). A search cut into many parts (``_plan_for``) makes no more than this; its other parts narrow it less."""

MOST_PREFIX_LOOKUPS = 32
"""The most lookups one search makes for the words a word of the search must begin. Each reads at most MOST_TERMS_PER_WORD + 1 words of the list, in order: about 1 ms on the same copy."""

MOST_GROUPED_TERMS = 2 * MOST_TERMS_PER_WORD
"""The most words, all together, one search asks the word index for in groups of more than one ("this word or that"): each costs it about a third of a millisecond (measured 2026-12-10: 2,000 in one to four groups, 0.55 to 0.69 s; 4,000 in four groups, 1.8 s). A search that isn't cut asks for no more than this: a group for its first word and one for its last."""

MOST_SINGLE_WORDS = 4000
"""The most single words one search asks the word index for. Those are cheap (the 2,000 commonest words of the same copy, all at once: 0.51 s), and a 20,000-character passage from a story has about 3,600 words, some of them the same."""

MOST_EXPANSION_BYTES = 256 * 1024
"""The most bytes of words, all together, one search keeps from the lookups that can find many words for one (begins, ends, is inside). A lookup stops as soon as it passes what is left, and is then no help, so a list with many long words can't fill memory. On the same copy the longest word is 929 bytes, and a group of a thousand words about 10 KB."""

VERIFIED_REGEX_RELEASES = frozenset({"2026.4.4", "2026.12.8"})
"""The releases of the regex library whose own list of each character's cases has been checked, character by character, against what its matcher matches (tests/test_library_text_search.py runs the check for the release installed, when it is one of these). On these, case partners come from that list; on any other they are found by matching (MOST_CHARACTERS_MATCHED_BY_HAND)."""

MOST_CHARACTERS_MATCHED_BY_HAND = 64
"""On a regex release not in VERIFIED_REGEX_RELEASES, the most characters one search finds the case partners of by matching: about 5 ms each, after a quarter of a second the first time, and each is kept. A case-insensitive search with more characters than this not yet known doesn't use the word index at all."""

COUNT_LIMIT = 1000
"""Matches in one story are counted to this many, and "1,000 or more" said beyond it. Counting every "the" in a library one by one would take tens of seconds."""

ROWS_PER_STORY = 3
"""How many of a story's paragraphs with a match are shown with it."""

STORY_TIME_LIMIT_SECONDS = TIME_LIMIT_SECONDS
"""How long matching may take in one story: the reader's limit for the one story it has open. Running out of it in any story stops the whole search."""

MOST_WORKERS = 8
"""At most this many threads match stories at once."""

STORIES_WAITING_PER_WORKER = 2
"""How many stories' text, read and not yet matched, may wait for each thread. More would only hold more text in memory."""

BUSY_WAIT_MILLISECONDS = 5000
"""How long SQLite waits for another copy of Ficary's change to the index to finish before saying the index is busy. A stop isn't seen while it waits (SQLite asks nothing then), so it can take this long more."""

PROGRESS_STEPS = 10000
"""While a statement runs for a search or the reading before it that can be stopped, SQLite asks whether it has been, every this many of its steps (about a millisecond's work), and a yes interrupts the statement. ROLLBACK takes a handful of steps, so it is never interrupted itself."""

UNTITLED = "(untitled)"
"""A library story's title when its entry has none: what the Library tab lists, and gives the reader."""

_LONE_SURROGATE = re.compile("[\ud800-\udfff]")
_RUN_AT_START = regex.compile(rf"\S{{{LONGEST_FOLDED_RUN}}}")
_RUN_AFTER_A_SPACE = regex.compile(rf"\s\S{{{LONGEST_FOLDED_RUN}}}")
_FILE_CHUNK = 1024 * 1024

_T = TypeVar("_T")


class SearchIndexError(Exception):
    """The library's search index can't be used just now. The message says why, in words for the person searching."""


class SearchIndexDamaged(SearchIndexError):
    """SQLite says the index file is damaged, or isn't a database."""


class SearchCancelled(Exception):
    """The person searching stopped the search, or the reading before it."""


def default_db_path() -> Path:
    """Where the library's story text is kept: beside library-index.json in Ficary's data folder."""
    from .. import portable
    return portable.portable_root() / DATABASE_NAME


def old_index_path() -> Path:
    """Where older versions of Ficary kept their full-text index."""
    from .. import portable
    return portable.portable_root() / OLD_DATABASE_NAME


def old_index_note() -> Optional[str]:
    """A line saying the old full-text index is no longer used and can be deleted, with where it is and how big; None when there isn't one. The file is only looked at, never opened: a copy of an older Ficary may be using it."""
    path = old_index_path()
    try:
        size = path.stat().st_size
    except OSError:
        return None
    return (
        f"The old library search index, {path} ({_size_in_words(size)}), is no longer used. "
        f"It can be deleted, with any {path.name}-wal and {path.name}-shm beside it, while no copy of Ficary is open."
    )


def _size_in_words(size: int) -> str:
    megabytes = size / (1024 * 1024)
    if megabytes >= 1:
        return f"{megabytes:,.0f} MB"
    return f"{size / 1024:,.0f} KB"


@dataclass
class LibraryStory:
    """A story the library index lists: its library (the folder, as library-index.json names it), its address, and its entry there."""

    root: str
    url: str
    entry: dict

    @property
    def relpath(self) -> str:
        return self.entry.get("relpath") or ""

    @property
    def path(self) -> Path:
        return Path(self.root) / self.relpath

    @property
    def suffix(self) -> str:
        return Path(self.relpath).suffix.lower()

    @property
    def title(self) -> str:
        """The title the Library tab lists, and gives the reader as a hint."""
        return self.entry.get("title") or UNTITLED

    @property
    def author(self) -> str:
        return self.entry.get("author") or ""

    def source(self) -> StorySource:
        """The story as the reader reads it when the Library tab opens it, with the same title and author. A file from another program is read with the title as a hint to its title page, so the text depends on it."""
        return StorySource.from_file(self.path, url=self.url, title=self.title, author=self.author)


def library_stories(library_index, roots: list[str]) -> list[LibraryStory]:
    """Every story ``library_index`` lists in the libraries ``roots``, in the order it lists them."""
    stories = []
    for root in roots:
        for url, entry in library_index.stories_in(Path(root)):
            stories.append(LibraryStory(root, url, entry))
    return stories


def chapter_text_for_find(source: StorySource, number: int) -> str:
    """Chapter ``number`` of ``source`` as the reader's Find searches it: its heading, a blank line, then its text, cleaned the way the text box shows them (reader/gui.py ``_find_text_of``). A chapter that can't be read has nothing to find in it."""
    try:
        chapter = source.load_chapter(number)
    except Exception:  # noqa: BLE001 - the reader passes over a chapter it can't read, and so does Find
        logger.debug("Passed over chapter %d of %s, which couldn't be read", number, source.story_key, exc_info=True)
        return ""
    return make_block(number, chapter.heading, chapter.text).text


@dataclass
class UpdateReport:
    """What bringing the index up to date did."""

    roots: list[str] = field(default_factory=list)
    """The libraries brought up to date: the ones asked for whose folders are there. Search these."""
    missing_libraries: list[str] = field(default_factory=list)
    """Libraries asked for whose folders aren't there (a drive not connected, say). Left as they were, and not searched."""
    stories: int = 0
    read: int = 0
    """Stories read from their files this time: new, changed, or all of them when asked to."""
    chapters_read: int = 0
    moved: int = 0
    """Stories found at a new place in the library, the same file, and not read again."""
    removed: int = 0
    """Stories gone from the library, taken out."""
    missing: int = 0
    """Stories whose files aren't where the library says. Taken out, unless the index still has the story's file, unchanged, where it found it before (``_row_is_true``): then it is searched there."""
    unreadable: int = 0
    """Stories found to be ones that couldn't be read: read this time and couldn't be, held by the index as a file that couldn't be read, or of a kind or with a name the search can't take. What this look at the files found, not what a search made after leaves out: another copy of Ficary may read one meanwhile."""
    unreadable_now: list[tuple[str, str]] = field(default_factory=list)
    """Of those, the ones read this time and the ones the search can't take: where each is in its library, and why. Every one when every story is read again (``force``)."""


@dataclass(frozen=True)
class FoundRow:
    """A row the reader's Find All would list: a paragraph with a match, and the words it shows for it."""

    line: FoundLine
    label: str


@dataclass(frozen=True)
class StoryMatches:
    """A story with matches in it."""

    root: str
    url: str
    relpath: str
    title: str
    author: str
    count: int
    """How many matches, counted to COUNT_LIMIT."""
    first: Found
    """The first match in the story, in the reader's terms: what Find Next finds from the start of the story."""
    first_label: str
    """The words for the first match, as a row of the reader's Find All shows a match: its chapter's heading, then the words around it. A match of nothing but line breaks and spaces has no paragraph, and no row in Find All: "blank line" after the heading."""
    rows: tuple[FoundRow, ...]
    """The first ROWS_PER_STORY rows of the story's Find All."""

    @property
    def count_is_capped(self) -> bool:
        return self.count >= COUNT_LIMIT

    def count_in_words(self) -> str:
        """How many matches, as said: "1 match", "12 matches" or "1,000 or more matches"."""
        if self.count_is_capped:
            return f"{COUNT_LIMIT:,} or more matches"
        if self.count == 1:
            return "1 match"
        return f"{self.count:,} matches"


def took_too_long_in_library(seconds: float, options: FindOptions) -> str:
    """What to say when matching a search with ``options`` ran out of its ``seconds`` in a story of the library."""
    return f"The search stopped: matching took more than {seconds:g} seconds in one story without finishing. {what_to_try_when_too_slow(options)}"


def default_workers() -> int:
    """How many threads match stories: one for each processor, at most MOST_WORKERS."""
    return max(1, min(MOST_WORKERS, os.cpu_count() or 4))


def can_reset_damaged_index() -> bool:
    """Whether this Python can have SQLite empty a damaged database in place (Connection.setconfig, Python 3.12 and later; every build Ficary ships is)."""
    return hasattr(sqlite3.Connection, "setconfig") and hasattr(sqlite3, "SQLITE_DBCONFIG_RESET_DATABASE")


def damaged_index_advice(path: Path) -> str:
    """What to say about a damaged index this Python can't reset."""
    return (
        f"The library's search index, {path}, is damaged. "
        "Close every copy of Ficary, delete that file, and search again: it is built again from your stories."
    )


def reset_damaged_index(path: Path) -> None:
    """Empty the damaged database at ``path`` in place, with SQLite's own reset, under SQLite's own locks (measured 2026-12-10: a file of garbage and a database with a page overwritten both come back as a sound empty database, while another connection has the file open). The file is never deleted or renamed, so a copy of Ficary using it is never left writing to a file that is gone, and SQLite's side files stay with it."""
    connection = sqlite3.connect(str(path), isolation_level=None, timeout=BUSY_WAIT_MILLISECONDS / 1000)
    try:
        connection.execute(f"PRAGMA busy_timeout = {int(BUSY_WAIT_MILLISECONDS)}")
        connection.setconfig(sqlite3.SQLITE_DBCONFIG_RESET_DATABASE, True)
        try:
            connection.execute("VACUUM")
        finally:
            connection.setconfig(sqlite3.SQLITE_DBCONFIG_RESET_DATABASE, False)
    except sqlite3.Error as error:
        raise _index_error(error, path) from error
    finally:
        connection.close()


def using_index(work: Callable[["StoryTextIndex"], _T], path: Optional[Path] = None, *, cancelled: Optional[Callable[[], bool]] = None) -> _T:
    """Run ``work`` with the index at ``path`` (the usual place when None) open, and close it after. When SQLite finds the file damaged, the index is emptied in place and ``work`` run once more, which reads the library's stories again; where this Python can't do that, SearchIndexDamaged says how to. ``cancelled()`` is asked before the index is emptied and again before ``work`` runs once more: a search stopped meanwhile, or a Ficary closing, leaves the file as it is (SearchCancelled)."""
    path = Path(path) if path is not None else default_db_path()
    for attempt in (1, 2):
        try:
            with StoryTextIndex(path) as index:
                return work(index)
        except SearchIndexDamaged:
            if not can_reset_damaged_index():
                raise SearchIndexDamaged(damaged_index_advice(path)) from None
            if attempt == 2:
                raise SearchIndexDamaged(
                    f"The library's search index, {path}, was damaged, and was still damaged after Ficary emptied it to build it again. "
                    "Close every copy of Ficary, delete that file, and search again."
                ) from None
            if cancelled is not None and cancelled():
                raise SearchCancelled() from None
            logger.warning("The library's search index at %s is damaged; emptying it to build it again.", path)
            reset_damaged_index(path)
            if cancelled is not None and cancelled():
                raise SearchCancelled() from None
    raise AssertionError("not reached")


@dataclass
class _Row:
    """A story as the index has it."""

    id: int
    root: str
    url: str
    relpath: str
    suffix: str
    title_hint: str
    size: int
    mtime_ns: int
    change_ns: int
    file_id: str
    sha256: str
    readable: bool

    @property
    def stamp(self) -> tuple[int, int, int, str]:
        """The file's ``_stamp`` when it was read."""
        return (self.size, self.mtime_ns, self.change_ns, self.file_id)


_ROW_COLUMNS = "id, root, url, relpath, suffix, title_hint, size, mtime_ns, change_ns, file_id, sha256, readable"


def _row_from(values) -> _Row:
    return _Row(*values[:11], bool(values[11]))


@dataclass
class _ReadStory:
    """A story read from its file, ready to store."""

    size: int
    mtime_ns: int
    change_ns: int
    file_id: str
    sha256: str
    readable: bool
    chapters: list[tuple[int, bytes, bool, bytes, str]]
    """Per chapter: its number, its heading (UTF-8), whether it is searched whatever the word index says, its text compressed, and its text as the word index takes it."""

    @property
    def stamp(self) -> tuple[int, int, int, str]:
        """The file's ``_stamp`` before it was read (with a size no file has when it changed while it was read)."""
        return (self.size, self.mtime_ns, self.change_ns, self.file_id)


@dataclass
class _StoryWork:
    """A story's chapters, read from the database, for a thread to match."""

    root: str
    url: str
    relpath: str
    title: str
    author: str
    chapters: list[tuple[int, bytes, bytes]]
    """Per chapter: its number, its heading (UTF-8) and its text compressed."""


_TABLES = (
    "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    """CREATE TABLE stories (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        root TEXT NOT NULL,
        url TEXT NOT NULL,
        relpath TEXT NOT NULL,
        suffix TEXT NOT NULL,
        title_hint TEXT NOT NULL,
        size INTEGER NOT NULL,
        mtime_ns INTEGER NOT NULL,
        change_ns INTEGER NOT NULL,
        file_id TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        readable INTEGER NOT NULL,
        chapter_count INTEGER NOT NULL,
        UNIQUE (root, url)
    )""",
    """CREATE TABLE chapters (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        story INTEGER NOT NULL,
        number INTEGER NOT NULL,
        heading BLOB NOT NULL,
        always_searched INTEGER NOT NULL,
        text BLOB NOT NULL
    )""",
    "CREATE INDEX chapters_of_story ON chapters (story, number)",
    "CREATE INDEX chapters_always_searched ON chapters (always_searched) WHERE always_searched = 1",
    f"CREATE VIRTUAL TABLE words USING fts5(content, content='', detail=none, tokenize='{TOKENIZER}')",
    "CREATE TABLE terms (term TEXT PRIMARY KEY) WITHOUT ROWID",
)

_DROPS = (
    "DROP TABLE IF EXISTS words",
    "DROP TABLE IF EXISTS terms",
    "DROP TABLE IF EXISTS chapters",
    "DROP TABLE IF EXISTS stories",
    "DROP TABLE IF EXISTS meta",
)

_META = {"schema": SCHEMA_VERSION, "text_version": TEXT_VERSION, "tokenizer": TOKENIZER}

_SCRATCH_TABLES = (
    # Each story's words as it is stored, for the list of words: the word index itself can't say which words a chapter has.
    f"CREATE VIRTUAL TABLE IF NOT EXISTS temp.story_words USING fts5(content, content='', detail=none, tokenize='{TOKENIZER}')",
    "CREATE VIRTUAL TABLE IF NOT EXISTS temp.story_terms USING fts5vocab(temp, story_words, row)",
    # Text to split into words in order: a search, or the characters it might match.
    f"CREATE VIRTUAL TABLE IF NOT EXISTS temp.split_words USING fts5(content, content='', tokenize='{TOKENIZER}')",
    "CREATE VIRTUAL TABLE IF NOT EXISTS temp.split_terms USING fts5vocab(temp, split_words, instance)",
    "CREATE VIRTUAL TABLE IF NOT EXISTS temp.all_terms USING fts5vocab(main, words, row)",
    "CREATE TEMP TABLE IF NOT EXISTS candidates (id INTEGER PRIMARY KEY)",
)


class StoryTextIndex:
    """The library's story text, open. ``using_index`` opens one and deals with a damaged file; open one directly only where a damaged file should simply be reported.

    One connection, used by one thread at a time (any thread: it is opened with check_same_thread=False). Other copies of Ficary may use the same file at the same time: every change is one transaction, a search reads one snapshot, and SQLite waits up to BUSY_WAIT_MILLISECONDS for another copy's change to finish before saying the index is busy.

    ``create=False`` opens only a file that is there, never making one (SearchIndexError when there is none): for keeping an index up to date as stories download, which mustn't make one nobody has searched with, nor one deleted by hand a moment before."""

    def __init__(self, path: Optional[Path] = None, *, create: bool = True):
        self.path = Path(path) if path is not None else default_db_path()
        self._connection: Optional[sqlite3.Connection] = None
        if create:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
            except OSError as error:
                raise SearchIndexError(f"The library's search index can't be made at {self.path}: {error.strerror or error}.") from error
        try:
            with self._sqlite_errors():
                if create:
                    self._connection = sqlite3.connect(str(self.path), isolation_level=None, check_same_thread=False, timeout=BUSY_WAIT_MILLISECONDS / 1000)
                else:
                    # SQLite's read-write mode, which opens the file only if it is there.
                    self._connection = sqlite3.connect(
                        self.path.absolute().as_uri() + "?mode=rw", uri=True,
                        isolation_level=None, check_same_thread=False, timeout=BUSY_WAIT_MILLISECONDS / 1000,
                    )
                self._connection.execute(f"PRAGMA busy_timeout = {int(BUSY_WAIT_MILLISECONDS)}")
                self._connection.execute("PRAGMA journal_mode = WAL")
                self._connection.execute("PRAGMA synchronous = NORMAL")
                self._make_tables()
                for statement in _SCRATCH_TABLES:
                    self._connection.execute(statement)
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        if self._connection is not None:
            try:
                self._connection.close()
            except sqlite3.Error:
                pass
            self._connection = None

    def __enter__(self) -> "StoryTextIndex":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ── the tables ────────────────────────────────────────────────

    def _make_tables(self) -> None:
        """Make the tables, or empty and make them again when they are of another layout, text version or tokenizer. The check is made again inside the write lock, so two copies of Ficary finding an old layout at once make the new one once."""
        if self._tables_are_current():
            return
        connection = self._connection
        connection.execute("BEGIN IMMEDIATE")
        try:
            if not self._tables_are_current():
                for statement in _DROPS:
                    connection.execute(statement)
                for statement in _TABLES:
                    try:
                        connection.execute(statement)
                    except sqlite3.OperationalError as error:
                        if "fts5" in str(error).lower() or "no such module" in str(error).lower():
                            raise SearchIndexError(
                                "Searching the library needs SQLite with its FTS5 extension, and this Python's SQLite hasn't got it. "
                                "Every python.org build has it, as do most others."
                            ) from error
                        raise
                connection.executemany("INSERT INTO meta (key, value) VALUES (?, ?)", list(_META.items()))
            connection.execute("COMMIT")
        except BaseException:
            _roll_back(connection)
            raise

    def _tables_are_current(self) -> bool:
        try:
            found = dict(self._connection.execute("SELECT key, value FROM meta"))
        except sqlite3.OperationalError as error:
            if "no such table" in str(error).lower():
                return False
            raise
        return found == _META

    @contextmanager
    def _sqlite_errors(self, cancelled: Optional[Callable[[], bool]] = None) -> Iterator[None]:
        """SQLite's errors as SearchIndexError, in words for the person searching. With ``cancelled``, SQLite asks it every PROGRESS_STEPS steps of any statement run meanwhile, and a yes interrupts the statement, which comes out as SearchCancelled. An interrupted change is rolled back whole (SQLite rolls back a transaction whose INSERT, UPDATE or DELETE it interrupts; _WriteTransaction any other); what was stored before is kept."""
        connection = self._connection
        if cancelled is not None:
            connection.set_progress_handler(lambda: 1 if cancelled() else 0, PROGRESS_STEPS)
        try:
            yield
        except sqlite3.Error as error:
            if cancelled is not None and _error_name(error) == "SQLITE_INTERRUPT" and cancelled():
                raise SearchCancelled() from error
            raise _index_error(error, self.path) from error
        finally:
            if cancelled is not None:
                connection.set_progress_handler(None, 0)

    def _write(self) -> "_WriteTransaction":
        return _WriteTransaction(self._connection)

    # ── bringing it up to date ────────────────────────────────────

    def bring_up_to_date(
        self,
        library_index,
        roots: Optional[list[str]] = None,
        *,
        force: bool = False,
        progress: Optional[Callable[[int, int, int], None]] = None,
        cancelled: Optional[Callable[[], bool]] = None,
    ) -> UpdateReport:
        """Make the index hold what the libraries ``roots`` (every library ``library_index`` lists when None) have now, reading only what is new or has changed: a story it hasn't got, a file of another size or kind, or read with another title; a file of the same size somewhere else or with another time is read again only when its SHA-256 differs; a file that couldn't be read from disk last time, before its SHA-256 was taken, is read again. Stories gone from the library, or whose files are gone, are taken out; with every library asked for, so are libraries the library index no longer lists. A library whose folder isn't there is left as it is. ``force`` reads every story again.

        ``progress(done, total, read)`` is called before each story and once at the end; ``cancelled()`` is asked before each story, and by SQLite while a statement runs, and SearchCancelled raised when it says so. What was read before then is kept."""
        every_library = roots is None
        asked_for = [str(root) for root in (library_index.library_roots() if every_library else roots)]
        report = UpdateReport()
        for root in asked_for:
            if Path(root).is_dir():
                report.roots.append(root)
            else:
                report.missing_libraries.append(root)
        stories = library_stories(library_index, report.roots)
        report.stories = len(stories)
        with self._sqlite_errors(cancelled):
            known = self._rows(None if every_library else asked_for)
            wanted = {(story.root, story.url) for story in stories}
            kept_as_they_are = set(report.missing_libraries)
            for key, row in known.items():
                if key not in wanted and row.root not in kept_as_they_are:
                    self._remove_story(row.id)
                    report.removed += 1
            for done, story in enumerate(stories):
                if cancelled is not None and cancelled():
                    raise SearchCancelled()
                if progress is not None:
                    progress(done, len(stories), report.read)
                self._bring_story_up_to_date(story, known.get((story.root, story.url)), force, report)
            if progress is not None:
                progress(len(stories), len(stories), report.read)
            if force:
                self._tidy()
        return report

    def refresh_story(self, story: LibraryStory) -> None:
        """Bring one story up to date, as a search would: for a story just downloaded or updated, so the next search needn't read it."""
        report = UpdateReport()
        with self._sqlite_errors():
            row = self._rows_for(story.root, story.url)
            self._bring_story_up_to_date(story, row, False, report)

    def _rows(self, roots: Optional[list[str]]) -> dict[tuple[str, str], _Row]:
        if roots is None:
            cursor = self._connection.execute(f"SELECT {_ROW_COLUMNS} FROM stories")
        elif not roots:
            return {}
        else:
            places = ", ".join("?" for _root in roots)
            cursor = self._connection.execute(f"SELECT {_ROW_COLUMNS} FROM stories WHERE root IN ({places})", roots)
        rows = {}
        for values in cursor:
            row = _row_from(values)
            rows[(row.root, row.url)] = row
        return rows

    def _rows_for(self, root: str, url: str) -> Optional[_Row]:
        values = self._connection.execute(f"SELECT {_ROW_COLUMNS} FROM stories WHERE root = ? AND url = ?", (root, url)).fetchone()
        return _row_from(values) if values is not None else None

    def _bring_story_up_to_date(self, story: LibraryStory, row: Optional[_Row], force: bool, report: UpdateReport) -> None:
        if not story.relpath:
            if row is not None:
                self._remove_story(row.id)
            report.missing += 1
            return
        if story.suffix not in READER_SUFFIXES or not _can_store(story):
            # Not a kind of file the reader opens from the library, or a story whose names can't be written down: nothing to search.
            if row is not None:
                self._remove_story(row.id)
            report.unreadable += 1
            why = "the reader doesn't open this kind of file" if story.suffix not in READER_SUFFIXES else "its address, place or title has a character the search can't store"
            report.unreadable_now.append((story.relpath, why))
            return
        try:
            before = os.stat(story.path)
        except OSError:
            if row is not None:
                self._remove_story(row.id, missing=story)
            report.missing += 1
            return
        digest = None
        if row is not None and not force and row.title_hint == story.title and row.suffix == story.suffix:
            # A file that couldn't be read from disk last time, before its SHA-256 was taken (an input/output error, which may have passed), is read again; one the reader couldn't make sense of isn't, until it changes.
            if row.sha256 and row.relpath == story.relpath and row.stamp == _stamp(before):
                if not row.readable:
                    report.unreadable += 1
                return
            if row.size == before.st_size:
                # The same size somewhere else, touched, or its details changed: often a story the library was reorganised around, which needn't be read again if it is the same file.
                try:
                    digest = _sha256_of(story.path)
                except OSError:
                    digest = None
                if digest is not None and digest == row.sha256:
                    self._note_move(row, story, before)
                    report.moved += 1
                    if not row.readable:
                        report.unreadable += 1
                    return
        self._read_and_store(story, before, digest, force, report)

    def _read_and_store(self, story: LibraryStory, before: os.stat_result, digest: Optional[str], force: bool, report: UpdateReport) -> None:
        """Read ``story`` from its file and store what the reader's Find would search in it. A file that changes while it is read is stored as one to read again next time. A story that couldn't be read is counted so only when the index keeps that: another copy of Ficary may have stored the file as it is now meanwhile, or read it where this copy couldn't, and that is searched."""
        try:
            if digest is None:
                digest = _sha256_of(story.path)
            chapters = _read_chapters(story)
            readable = True
            why = ""
        except Exception as error:  # noqa: BLE001 - a story the reader can't open is counted and passed over, whatever the reason
            if not isinstance(error, (OSError, ReaderSourceError)):
                logger.warning("Reading %s for the library's search failed", story.path, exc_info=True)
            chapters = []
            readable = False
            why = str(error) or type(error).__name__
            if digest is None:
                digest = ""
        try:
            after = os.stat(story.path)
            changed = _stamp(after) != _stamp(before)
        except OSError:
            changed = True
        size, mtime_ns, change_ns, file_id = _stamp(before)
        read = _ReadStory(
            # A size no file has, so the next search reads it again.
            size=-1 if changed else size,
            mtime_ns=mtime_ns,
            change_ns=change_ns,
            file_id=file_id,
            sha256=digest,
            readable=readable,
            chapters=[_prepared_chapter(number, heading, text) for number, heading, text in chapters],
        )
        kept = self._store_story(story, read, force)
        report.read += 1
        if readable:
            report.chapters_read += len(chapters)
        elif kept:
            report.unreadable += 1
            report.unreadable_now.append((story.relpath, why))

    def _store_story(self, story: LibraryStory, read: _ReadStory, force: bool) -> bool:
        """Put ``read`` in place of whatever the index has for ``story``, in one transaction. Inside the write lock the story's row is looked at again: when another copy of Ficary has just stored this same file, there is nothing to do, unless that copy couldn't read it and this one could; a read that failed is dropped when the index has a working read of the file, of the same bytes or of bytes this read never got to see (it failed before it had the SHA-256); when what was read here is no longer what is on disk and the row still is (another copy stored the file as it is now, or noted where it went), the read is dropped (``_row_is_true``); and the words taken out of the word index are always the ones it really holds. Returns whether the index holds what was read: False when it was dropped."""
        with self._write() as connection:
            row = self._rows_for(story.root, story.url)
            if _row_is_true(row) and not _has_stamp(story.path, read.stamp):
                # Stored over the row, this read would leave a search made before the next look at the files without what the file says now, or naming a place that is gone.
                return False
            if (
                row is not None and not force and read.size >= 0
                and (row.relpath, row.suffix, row.title_hint, row.stamp)
                == (story.relpath, story.suffix, story.title, read.stamp)
            ):
                # The index has a read of this very file. One copy of Ficary can fail where another doesn't (out of memory, say, or an input/output error before it has the SHA-256): a read that failed never replaces a working read of the same bytes, nor of bytes it never got to see.
                if row.readable and not read.readable and read.sha256 in ("", row.sha256):
                    return False
                if row.sha256 == read.sha256 and row.readable == read.readable:
                    return True
            values = (
                story.relpath, story.suffix, story.title, read.size, read.mtime_ns, read.change_ns, read.file_id, read.sha256,
                int(read.readable), len(read.chapters),
            )
            if row is not None:
                self._delete_chapters(row.id)
                connection.execute(
                    "UPDATE stories SET relpath = ?, suffix = ?, title_hint = ?, size = ?, mtime_ns = ?, change_ns = ?, file_id = ?, sha256 = ?, readable = ?, chapter_count = ? WHERE id = ?",
                    (*values, row.id),
                )
                story_id = row.id
            else:
                cursor = connection.execute(
                    "INSERT INTO stories (root, url, relpath, suffix, title_hint, size, mtime_ns, change_ns, file_id, sha256, readable, chapter_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (story.root, story.url, *values),
                )
                story_id = cursor.lastrowid
            for number, heading, always_searched, text, words in read.chapters:
                cursor = connection.execute(
                    "INSERT INTO chapters (story, number, heading, always_searched, text) VALUES (?, ?, ?, ?, ?)",
                    (story_id, number, heading, int(always_searched), text),
                )
                connection.execute("INSERT INTO words (rowid, content) VALUES (?, ?)", (cursor.lastrowid, words))
                connection.execute("INSERT INTO temp.story_words (content) VALUES (?)", (words,))
            # The story's words join the list of words in the same transaction, so the list never lacks a word the word index has.
            connection.execute(
                "INSERT OR IGNORE INTO terms (term) SELECT term FROM temp.story_terms WHERE length(CAST(term AS BLOB)) <= ?",
                (LONGEST_KEPT_TERM_BYTES,),
            )
            connection.execute("INSERT INTO temp.story_words (story_words) VALUES ('delete-all')")
        return True

    def _delete_chapters(self, story_id: int) -> None:
        """Take a story's chapters out, words and all. The word index keeps no text, so taking a chapter's words out of it needs the very text they were put in with: the stored text, as it was given to it."""
        connection = self._connection
        chapters = connection.execute("SELECT id, text FROM chapters WHERE story = ?", (story_id,)).fetchall()
        for chapter_id, stored in chapters:
            connection.execute(
                "INSERT INTO words (words, rowid, content) VALUES ('delete', ?, ?)",
                (chapter_id, _words_of(_text_from_stored(stored))),
            )
        connection.execute("DELETE FROM chapters WHERE story = ?", (story_id,))

    def _remove_story(self, story_id: int, missing: Optional[LibraryStory] = None) -> None:
        """Take a story out, words and all. ``missing``: the story whose file wasn't there. Inside the write lock, when the index's row for it still holds what is on disk (its file is back and another copy of Ficary stored it, or another copy noted where it went), it is kept (``_row_is_true``): taken out, a search made before the next look at the files would miss it."""
        with self._write() as connection:
            if missing is not None and _row_is_true(self._rows_for(missing.root, missing.url)):
                return
            self._delete_chapters(story_id)
            connection.execute("DELETE FROM stories WHERE id = ?", (story_id,))

    def _note_move(self, row: _Row, story: LibraryStory, now: os.stat_result) -> None:
        """The same file at a new place, touched, or with its details changed: only where it is and its ``_stamp`` change. Only while both things this was decided from still hold, looked at again inside the write lock: the index's row as it was compared, its place and stamp too (another copy of Ficary may have read the story again, or noted a newer move, meanwhile), and the file at the new place as it was compared (it may have gone again, or changed). Otherwise a search would name a place that is gone, or that the other copy's library doesn't list."""
        noted = _stamp(now)
        _size, mtime_ns, change_ns, file_id = noted
        with self._write() as connection:
            if not _has_stamp(story.path, noted):
                return
            connection.execute(
                "UPDATE stories SET relpath = ?, mtime_ns = ?, change_ns = ?, file_id = ? WHERE id = ? AND relpath = ? AND suffix = ? AND title_hint = ? AND sha256 = ? AND size = ? AND mtime_ns = ? AND change_ns = ? AND file_id = ?",
                (story.relpath, mtime_ns, change_ns, file_id, row.id, row.relpath, row.suffix, row.title_hint, row.sha256, *row.stamp),
            )

    def _tidy(self) -> None:
        """After everything was read again: the list of words made again from the word index, so it holds no word that is no longer in any story, and the word index's pieces merged."""
        with self._write() as connection:
            connection.execute("DELETE FROM terms")
            connection.execute(
                "INSERT INTO terms (term) SELECT term FROM temp.all_terms WHERE length(CAST(term AS BLOB)) <= ?",
                (LONGEST_KEPT_TERM_BYTES,),
            )
            connection.execute("INSERT INTO words (words) VALUES ('optimize')")

    # ── searching ─────────────────────────────────────────────────

    def search(
        self,
        search: Search,
        library_index,
        roots: list[str],
        *,
        workers: Optional[int] = None,
        progress: Optional[Callable[[int, int], None]] = None,
        cancelled: Optional[Callable[[], bool]] = None,
    ) -> list[StoryMatches]:
        """Every story in the libraries ``roots`` with a match for ``search``: most matches first, then by title. Bring the index up to date first (``bring_up_to_date``); its report's ``roots`` are the ones to search. Titles and authors are ``library_index``'s, and a story it doesn't list isn't searched: another copy of Ficary, or a download, put it in the index after ``library_index`` was read, and there is no title or author to show for it, nor anything to say whether it is an adult story. The next search, with the library index read again, finds it.

        Raises SearchTooLong for a search longer than Find takes, BadPattern for a regular expression Find can't use, TookTooLong (worded for the library) when matching runs out of its time in a story, and SearchCancelled when ``cancelled()`` says so; SQLite asks it too, while a statement runs. ``progress(done, total)`` is called as stories are matched."""
        if is_empty_query(search.query) or not roots:
            return []
        matcher = Matcher(search.query, search.options)
        entries = {}
        for story in library_stories(library_index, roots):
            entries[(story.root, story.url)] = story
        stop = threading.Event()
        found: list[StoryMatches] = []
        worker_count = workers or default_workers()
        with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="library-find") as pool:
            pending: set[Future] = set()
            done = 0
            try:
                with self._sqlite_errors(cancelled), self._snapshot() as connection:
                    # Which chapters to look in, and their text, all read in one snapshot: the words looked up, the word index and the text agree with one another whatever another copy of Ficary writes meanwhile.
                    plan = _plan_for(connection, search)
                    if cancelled is not None and cancelled():
                        raise SearchCancelled()
                    plan = self._fill_candidates(connection, plan)
                    stories = self._stories_to_search(connection, plan, roots)
                    total = len(stories)
                    for story_id, root, url, relpath, _title_hint in stories:
                        if cancelled is not None and cancelled():
                            raise SearchCancelled()
                        listed = entries.get((root, url))
                        if listed is None:
                            done += 1
                            continue
                        chapters = self._chapters_to_search(connection, plan, story_id)
                        if not chapters:
                            done += 1
                            continue
                        work = _StoryWork(
                            root=root, url=url, relpath=relpath,
                            title=listed.title, author=listed.author,
                            chapters=chapters,
                        )
                        while len(pending) >= worker_count * STORIES_WAITING_PER_WORKER:
                            done += self._collect(pending, found, stop, cancelled, progress, done, total, search.options)
                        pending.add(pool.submit(_match_story, matcher, work, stop))
                while pending:
                    done += self._collect(pending, found, stop, cancelled, progress, done, total, search.options)
            except BaseException:
                stop.set()
                for future in pending:
                    future.cancel()
                raise
        found.sort(key=lambda story: (-story.count, story.title.casefold(), story.title, story.root, story.relpath))
        return found

    @staticmethod
    def _collect(pending: set, found: list, stop: threading.Event, cancelled, progress, done: int, total: int, options: FindOptions) -> int:
        """Wait for a story to be matched (looking at ``cancelled`` meanwhile) and keep what it found. Returns how many stories finished. ``options`` are the search's, for what a story that took too long says to try."""
        finished, still_pending = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
        pending.clear()
        pending.update(still_pending)
        if cancelled is not None and cancelled():
            raise SearchCancelled()
        for future in finished:
            try:
                matches = future.result()
            except TookTooLong as error:
                raise TookTooLong(took_too_long_in_library(STORY_TIME_LIMIT_SECONDS, options)) from error
            if matches is not None:
                found.append(matches)
        if finished and progress is not None:
            progress(done + len(finished), total)
        return len(finished)

    @contextmanager
    def _snapshot(self) -> Iterator[sqlite3.Connection]:
        """One read transaction: everything read in it is the database as it was at its first read, whatever other copies of Ficary write meanwhile."""
        connection = self._connection
        connection.execute("BEGIN")
        try:
            yield connection
        finally:
            _roll_back(connection)

    @staticmethod
    def _fill_candidates(connection, plan: "_Plan") -> "_Plan":
        """Put the chapters ``plan`` lets through in ``temp.candidates``. Returns the plan to search by: every chapter, should the word index refuse the search it is given."""
        if plan.kind == _Plan.EVERY_CHAPTER:
            return plan
        connection.execute("DELETE FROM temp.candidates")
        if plan.kind == _Plan.MATCHING:
            try:
                connection.execute("INSERT OR IGNORE INTO temp.candidates (id) SELECT rowid FROM words WHERE words MATCH ?", (plan.expression,))
            except sqlite3.OperationalError as error:
                if _error_name(error) not in ("SQLITE_ERROR", ""):
                    raise
                # A search the word index can't take (it never should): every chapter is searched, which is slower and still right.
                logger.warning("The word index couldn't take %r (%s); searching every chapter.", plan.expression[:200], error)
                return _Plan(_Plan.EVERY_CHAPTER)
        connection.execute("INSERT OR IGNORE INTO temp.candidates (id) SELECT id FROM chapters WHERE always_searched = 1")
        return plan

    @staticmethod
    def _stories_to_search(connection, plan: "_Plan", roots: list[str]) -> list[tuple]:
        """The stories in ``roots`` with a chapter ``plan`` lets through (``_fill_candidates`` first)."""
        places = ", ".join("?" for _root in roots)
        if plan.kind == _Plan.EVERY_CHAPTER:
            return connection.execute(
                f"SELECT id, root, url, relpath, title_hint FROM stories WHERE readable = 1 AND root IN ({places}) ORDER BY id",
                roots,
            ).fetchall()
        return connection.execute(
            f"""SELECT s.id, s.root, s.url, s.relpath, s.title_hint FROM stories AS s
                WHERE s.readable = 1 AND s.root IN ({places})
                AND EXISTS (SELECT 1 FROM chapters AS c JOIN temp.candidates AS k ON k.id = c.id WHERE c.story = s.id)
                ORDER BY s.id""",
            roots,
        ).fetchall()

    @staticmethod
    def _chapters_to_search(connection, plan: "_Plan", story_id: int) -> list[tuple[int, bytes, bytes]]:
        if plan.kind == _Plan.EVERY_CHAPTER:
            return connection.execute("SELECT number, heading, text FROM chapters WHERE story = ? ORDER BY number", (story_id,)).fetchall()
        return connection.execute(
            "SELECT c.number, c.heading, c.text FROM chapters AS c JOIN temp.candidates AS k ON k.id = c.id WHERE c.story = ? ORDER BY c.number",
            (story_id,),
        ).fetchall()


class _WriteTransaction:
    """BEGIN IMMEDIATE (SQLite's write lock, waiting for another copy of Ficary's change to finish) to COMMIT, or ROLLBACK when anything goes wrong."""

    def __init__(self, connection: sqlite3.Connection):
        self._connection = connection

    def __enter__(self) -> sqlite3.Connection:
        self._connection.execute("BEGIN IMMEDIATE")
        return self._connection

    def __exit__(self, kind, error, trace) -> None:
        if kind is None:
            self._connection.execute("COMMIT")
        else:
            _roll_back(self._connection)


def _roll_back(connection: sqlite3.Connection) -> None:
    for attempt in (1, 2):
        try:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            return
        except sqlite3.Error as error:
            if attempt == 2 or _error_name(error) != "SQLITE_INTERRUPT":
                return
            # Stopped (StoryTextIndex._sqlite_errors) and the ROLLBACK itself interrupted, which PROGRESS_STEPS should never let happen: a transaction left open would refuse every later one, so it is rolled back without the asking. The stop is on its way out already.
            connection.set_progress_handler(None, 0)


# ── what the word index lets through ─────────────────────────────


@dataclass(frozen=True)
class _Plan:
    """Which chapters to search: every one, the ones matching a word index search (and the ones always searched), or only the ones always searched."""

    EVERY_CHAPTER = "every chapter"
    MATCHING = "matching"
    ALWAYS_SEARCHED = "always searched"

    kind: str
    expression: str = ""


def _plan_for(connection: sqlite3.Connection, search: Search) -> _Plan:
    """Which chapters could hold a match for ``search``. Never fewer than could: the word index is only asked about what it holds just as the matcher sees it.

    The search's own words are split the same way the text was. A match can begin or end in the middle of a word of the text, so the first word of the search need only end a word of the text, the last begin one, and a search of one word be inside one; every word between must be a word of the text exactly. Whole word doesn't narrow that: its word characters are the regex library's, which aren't quite SQLite's.

    Ignoring case, a character with a case partner that the word index splits or folds otherwise (``_unalike_characters``) can't be looked up: capital I, whose partners include the dotless ı the word index keeps as a letter of its own, and the capitals of Georgian, Cherokee and other scripts newer than SQLite's tables. The search is cut at each such character, which is left out, and each part is looked up by the rules above as a search of its own: at a cut the text joins on or breaks off just as it can where a match begins or ends in the middle of a word. On a copy of Matt's library (2026-12-10), a 600-character passage pasted from a story was looked for in every chapter because of one capital I, and so would "I said" be.

    The lookups are made in the order of the search, each once, within MOST_WORD_LIST_SCANS, MOST_PREFIX_LOOKUPS, MOST_GROUPED_TERMS, MOST_SINGLE_WORDS and MOST_EXPANSION_BYTES; one past them is left out, which only lets more chapters through. Only a lookup made that finds no word at all says no chapter but those always searched can hold a match."""
    options = search.options
    query = search.query
    if options.regular_expression or _LONE_SURROGATE.search(query):
        return _Plan(_Plan.EVERY_CHAPTER)
    if options.match_case:
        parts = [query]
    else:
        unalike = _unalike_characters(connection, query)
        if unalike is None:
            return _Plan(_Plan.EVERY_CHAPTER)
        parts = _cut_at(query, unalike)
    lookups = _Lookups(connection)
    for tokens in _split(connection, parts):
        last = len(tokens) - 1
        for place, token in enumerate(tokens):
            if token is None:
                # Too long to have been kept whole: no help.
                continue
            if last == 0:
                rule = _CONTAINING
            elif place == 0:
                rule = _ENDING
            elif place == last:
                rule = _STARTING
            else:
                rule = _EQUAL
            if not lookups.look_up(rule, token):
                return _Plan(_Plan.ALWAYS_SEARCHED)
    if not lookups.groups:
        return _Plan(_Plan.EVERY_CHAPTER)
    expression = " AND ".join("(" + " OR ".join(_quoted(term) for term in group) + ")" for group in lookups.groups)
    return _Plan(_Plan.MATCHING, expression)


_CONTAINING = "containing"
_ENDING = "ending"
_STARTING = "starting"
_EQUAL = "equal"


def _cut_at(query: str, unalike: set[str]) -> list[str]:
    """``query`` cut at each of the characters ``unalike``, which are left out: the parts between, empty ones too."""
    parts = []
    start = 0
    for place, character in enumerate(query):
        if character in unalike:
            parts.append(query[start:place])
            start = place + 1
    parts.append(query[start:])
    return parts


class _Lookups:
    """The lookups in the list of words that one plan makes, and the groups of words it keeps from them: each lookup made once, in the order asked, within the plan's limits."""

    def __init__(self, connection: sqlite3.Connection):
        self._connection = connection
        self._made: set[tuple[str, str]] = set()
        self._kept: set[tuple[str, ...]] = set()
        self.groups: list[tuple[str, ...]] = []
        """The groups of words kept, in order, each once: a chapter with a match has a word of every one."""
        self._scans = 0
        self._prefix_lookups = 0
        self._grouped_terms = 0
        self._single_words = 0
        self._expansion_bytes = 0

    def look_up(self, rule: str, token: str) -> bool:
        """Look ``token`` up by ``rule`` and keep the group of words found, if it fits what is left. False when the lookup, made, finds no word at all."""
        if (rule, token) in self._made:
            return True
        self._made.add((rule, token))
        terms = self._terms(rule, token)
        if terms is None:
            return True
        if not terms:
            return False
        self._keep(rule, tuple(terms))
        return True

    def _terms(self, rule: str, token: str) -> Optional[list[str]]:
        """The words of the list ``token`` stands for by ``rule``; None when the lookup can't help: past the plan's limits, or more words than MOST_TERMS_PER_WORD or than the bytes left."""
        connection = self._connection
        if rule == _EQUAL:
            return _terms_equal(connection, token)
        bytes_left = MOST_EXPANSION_BYTES - self._expansion_bytes
        if rule == _STARTING:
            if self._prefix_lookups >= MOST_PREFIX_LOOKUPS:
                return None
            self._prefix_lookups += 1
            return _terms_starting(connection, token, bytes_left)
        if self._scans >= MOST_WORD_LIST_SCANS:
            return None
        self._scans += 1
        if rule == _ENDING:
            return _terms_ending(connection, token, bytes_left)
        return _terms_containing(connection, token, bytes_left)

    def _keep(self, rule: str, terms: tuple[str, ...]) -> None:
        if terms in self._kept:
            return
        if len(terms) == 1:
            if self._single_words >= MOST_SINGLE_WORDS:
                return
            self._single_words += 1
        else:
            if self._grouped_terms + len(terms) > MOST_GROUPED_TERMS:
                return
            self._grouped_terms += len(terms)
        if rule != _EQUAL:
            # The lookup stopped before passing the bytes left, so these fit.
            self._expansion_bytes += sum(len(term.encode("utf-8")) for term in terms)
        self._kept.add(terms)
        self.groups.append(terms)


def _quoted(term: str) -> str:
    # A word the tokenizer made comes back from it the same when split again (measured for every character, 2026-12-10), so quoting it asks for exactly that word.
    return '"' + term.replace('"', '""') + '"'


def _terms_containing(connection, token: str, most_bytes: int) -> Optional[list[str]]:
    return _gathered(connection.execute("SELECT term FROM terms WHERE instr(term, ?) > 0", (token,)), most_bytes)


def _terms_ending(connection, token: str, most_bytes: int) -> Optional[list[str]]:
    return _gathered(connection.execute("SELECT term FROM terms WHERE substr(term, -?) = ?", (len(token), token)), most_bytes)


def _terms_starting(connection, token: str, most_bytes: int) -> Optional[list[str]]:
    # The list is in the order of its bytes, so the words starting with ``token`` are together from ``token`` on.
    rows = connection.execute("SELECT term FROM terms WHERE term >= ? ORDER BY term", (token,))
    return _gathered(rows, most_bytes, lambda term: term.startswith(token))


def _terms_equal(connection, token: str) -> list[str]:
    row = connection.execute("SELECT term FROM terms WHERE term = ?", (token,)).fetchone()
    return [row[0]] if row is not None else []


def _gathered(rows: sqlite3.Cursor, most_bytes: int, belongs: Optional[Callable[[str], bool]] = None) -> Optional[list[str]]:
    """The words ``rows`` gives, up to the first that doesn't ``belong``; None as soon as there are more than MOST_TERMS_PER_WORD of them or more than ``most_bytes`` bytes of them. So a group is kept whole or not at all, and never held past what it may have."""
    terms: list[str] = []
    size = 0
    try:
        for (term,) in rows:
            if belongs is not None and not belongs(term):
                break
            terms.append(term)
            size += len(term.encode("utf-8"))
            if len(terms) > MOST_TERMS_PER_WORD or size > most_bytes:
                return None
    finally:
        rows.close()
    return terms


def _split(connection, texts: list[str]) -> list[list[Optional[str]]]:
    """Each of ``texts`` split into words the way the word index splits text, in order. A word too long to have been kept whole is None."""
    connection.execute("INSERT INTO temp.split_words (split_words) VALUES ('delete-all')")
    connection.executemany("INSERT INTO temp.split_words (rowid, content) VALUES (?, ?)", [(number + 1, text) for number, text in enumerate(texts)])
    split: list[list[Optional[str]]] = [[] for _text in texts]
    for document, term in connection.execute("SELECT doc, CAST(term AS BLOB) FROM temp.split_terms ORDER BY doc, offset"):
        if len(term) > LONGEST_KEPT_TERM_BYTES:
            split[document - 1].append(None)
        else:
            word = term.decode("utf-8")
            split[document - 1].append(None if len(word) >= LONGEST_FOLDED_RUN else word)
    connection.execute("INSERT INTO temp.split_words (split_words) VALUES ('delete-all')")
    return split


def _unalike_characters(connection, query: str) -> Optional[set[str]]:
    """The characters of ``query`` a case-insensitive search can't look up in the word index: those with a case partner (``case_partners``) that the word index splits into words, or folds, otherwise than the character itself. Each is split inside "q…q", so a character that is a word character to one and not to the other counts as a difference too. None when finding the partners would take too long (MOST_CHARACTERS_MATCHED_BY_HAND)."""
    characters = set(query)
    with _PARTNERS_LOCK:
        if _trusted_case_list() is None:
            # Kept partners are never forgotten, so no more than these are matched by hand below.
            unknown = sum(1 for character in characters if character not in _PARTNERS)
            if unknown > MOST_CHARACTERS_MATCHED_BY_HAND:
                return None
    pairs = []
    for character in characters:
        for partner in case_partners(character):
            if partner != character:
                pairs.append((character, partner))
    if not pairs:
        return set()
    texts = []
    for character, partner in pairs:
        texts.append(f"q{character}q")
        texts.append(f"q{partner}q")
    split = _split(connection, texts)
    unalike = set()
    for number, (character, _partner) in enumerate(pairs):
        if split[2 * number] != split[2 * number + 1]:
            unalike.add(character)
    return unalike


# ── case partners ────────────────────────────────────────────────


_EVERY_CHARACTER: Optional[str] = None
_PARTNERS: dict[str, str] = {}
_PARTNERS_LOCK = threading.Lock()
_UNDECIDED = object()
_case_list: object = _UNDECIDED

_CASE_PROBE = "IiİıKkKßẞſsSΣσςµμΜﬅﬆᎠꭰაᲐ" + "1-語"
"""What the regex library's list of cases is checked against its matcher with, before it is used: the characters whose cases are odd (dotted and dotless I, the Kelvin sign, the long s, final sigma, the micro sign, the st ligatures, the sharp s), a Cherokee and a Georgian pair, and three with no case."""


def case_partners(character: str) -> str:
    """Every character a case-insensitive Find matches ``character`` to, itself included, in the order of their code points: exactly the matcher's idea of case.

    On a release of the regex library in VERIFIED_REGEX_RELEASES, they come from the library's own list of each character's cases, which its matcher compares with: about a microsecond each. On any other release they are found by matching (``_partners_matched_by_hand``), which is exact whatever the release and takes about 5 ms a character. Measured 2026-12-10, on 2026.4.4 and 2026.12.8: the list and matching agree for every one of the characters with more than one case (2,996 and 3,037 of them)."""
    with _PARTNERS_LOCK:
        listed = _trusted_case_list()
        if listed is not None:
            return _listed_partners(listed, character)
        return _partners_matched_by_hand(character)


def _listed_partners(listed, character: str) -> str:
    return "".join(sorted(chr(code) for code in listed(flags_for(FindOptions()), ord(character)) if code is not None))


def _partners_matched_by_hand(character: str) -> str:
    """``character``'s case partners found by asking the regex library, with the matcher's own flags, to match it against every character there is. The first takes about a quarter of a second, and each character about 5 ms; all are kept. Call with _PARTNERS_LOCK held."""
    global _EVERY_CHARACTER
    partners = _PARTNERS.get(character)
    if partners is not None:
        return partners
    if _EVERY_CHARACTER is None:
        _EVERY_CHARACTER = "".join(chr(code) for code in range(0x110000) if not 0xD800 <= code <= 0xDFFF)
    pattern = regex.compile(regex.escape(character), flags_for(FindOptions()))
    partners = "".join(pattern.findall(_EVERY_CHARACTER))
    _PARTNERS[character] = partners
    return partners


def _library_case_list():
    """The regex library's own list of a character's cases, ``get_all_cases(flags, code)``, kept in its C part with the matcher that compares with it; None when this release hasn't got it."""
    return getattr(_regex_engine, "get_all_cases", None)


def _trusted_case_list():
    """The regex library's list of cases when it can stand in for matching by hand, else None: decided once a run. Call with _PARTNERS_LOCK held."""
    global _case_list
    if _case_list is _UNDECIDED:
        _case_list = _case_list_to_trust()
    return _case_list


def _case_list_to_trust():
    release = getattr(regex, "__version__", None)
    if release not in VERIFIED_REGEX_RELEASES:
        logger.info("Case partners are found by matching: regex %s hasn't been checked against its own list of cases.", release)
        return None
    listed = _library_case_list()
    if listed is None:
        logger.warning("Case partners are found by matching: regex %s has no list of cases.", release)
        return None
    try:
        agrees = _case_list_agrees(listed)
    except Exception:  # noqa: BLE001 - a list that can't even be asked can't be trusted
        logger.warning("Case partners are found by matching: regex %s's list of cases couldn't be checked.", release, exc_info=True)
        return None
    if not agrees:
        logger.warning("Case partners are found by matching: regex %s's list of cases disagrees with its matcher.", release)
        return None
    logger.info("Case partners come from regex %s's own list of cases.", release)
    return listed


def _case_list_agrees(listed) -> bool:
    """Whether the regex library's list of cases says just what its matcher does, for each character of _CASE_PROBE: patterns of one and of two of it, made as Find makes them, each match exactly the characters its list names, of every character any of the lists name (measured 2026-12-10: 6 ms)."""
    options = FindOptions()
    flags = flags_for(options)
    lists = {character: {chr(code) for code in listed(flags, ord(character)) if code is not None} for character in _CASE_PROBE}
    pool = set(_CASE_PROBE).union(*lists.values())
    for character, partners in lists.items():
        if character not in partners:
            return False
        one = regex.compile(pattern_for(character, options), flags)
        two = regex.compile(pattern_for(character * 2, options), flags)
        for other in pool:
            expected = other in partners
            if bool(one.fullmatch(other)) != expected or bool(two.fullmatch(other * 2)) != expected:
                return False
    return True


# ── matching one story ───────────────────────────────────────────


def _match_story(matcher: Matcher, work: _StoryWork, stop: threading.Event) -> Optional[StoryMatches]:
    """``work``'s matches, as the reader would find them: the first, how many (to COUNT_LIMIT), and the first ROWS_PER_STORY of its Find All rows. Matching runs on a thread of its own, with the reader's time for one story. None when it has no match, or the search was stopped."""
    budget = TimeBudget(STORY_TIME_LIMIT_SECONDS)
    count = 0
    first: Optional[Found] = None
    first_label = ""
    rows: list[FoundRow] = []
    for number, stored_heading, stored_text in work.chapters:
        if stop.is_set():
            return None
        text = _text_from_stored(stored_text)
        heading = stored_heading.decode("utf-8", "surrogatepass")
        # As the reader's find_all_in_story: where the paragraph of this chapter's last row ends.
        row_paragraph_end = -1
        enough = False
        with closing(matcher.iter_spans(text, budget)) as spans:
            for start, end in spans:
                if first is None:
                    first = Found(number, start, end)
                    first_label = _label_for(heading, text, number, start, end)
                if count < COUNT_LIMIT:
                    count += 1
                if len(rows) < ROWS_PER_STORY and start > row_paragraph_end:
                    paragraph = owning_line(text, start, end)
                    if paragraph is not None:
                        line = FoundLine(number, paragraph[0], paragraph[1], start, end)
                        rows.append(FoundRow(line, row_label(heading, text, line)))
                        row_paragraph_end = paragraph[1]
                if count >= COUNT_LIMIT and len(rows) >= ROWS_PER_STORY:
                    enough = True
                    break
        if enough:
            break
    if first is None:
        return None
    return StoryMatches(
        root=work.root, url=work.url, relpath=work.relpath, title=work.title, author=work.author,
        count=count, first=first, first_label=first_label, rows=tuple(rows),
    )


def _label_for(heading: str, text: str, number: int, start: int, end: int) -> str:
    """The words for the match from ``start`` to ``end`` in chapter ``number``: the row Find All shows for its paragraph, or, for a match of nothing but line breaks and spaces, which is in no paragraph, the heading and "blank line"."""
    paragraph = owning_line(text, start, end)
    if paragraph is None:
        return f"{heading}: blank line"
    return row_label(heading, text, FoundLine(number, paragraph[0], paragraph[1], start, end))


# ── reading and storing text ─────────────────────────────────────


def _read_chapters(story: LibraryStory) -> list[tuple[int, str, str]]:
    """Each chapter of ``story``: its number, its heading as the reader's chapter list and Find All give it, and its text as the reader's Find searches it."""
    source = story.source()
    chapters = []
    for number in range(1, source.chapter_count() + 1):
        chapters.append((number, source.chapter_heading(number), chapter_text_for_find(source, number)))
    return chapters


def _prepared_chapter(number: int, heading: str, text: str) -> tuple[int, bytes, bool, bytes, str]:
    stored = zlib.compress(text.encode("utf-8", "surrogatepass"), COMPRESSION_LEVEL)
    return (number, heading.encode("utf-8", "surrogatepass"), _has_long_run(text), stored, _words_of(text))


def _has_long_run(text: str) -> bool:
    """Whether ``text`` has a run of LONGEST_FOLDED_RUN or more characters without a space. A run that isn't at the start of the text comes after a space, so only those places are tried: trying from every character, as a plain search for such a run does, takes time with the square of each run's length (measured 2026-12-10: a 115,260-character chapter of Chinese, which has no spaces, in paragraphs of 1,920 characters, 1.7 s that way and 3 ms this way; prose, 87 ms and 25 ms for 708,000 characters)."""
    return _RUN_AT_START.match(text) is not None or _RUN_AFTER_A_SPACE.search(text) is not None


def _row_is_true(row: Optional[_Row]) -> bool:
    """Whether ``row`` still holds what is on disk: the file at its own place has the stamp it was read with. Asked inside the write lock, wherever a write was decided from a look at the files made before it, which may be out of date by then: such a write never replaces a row that is still true with what no longer is (``_store_story``, ``_remove_story``; ``_note_move`` goes further, and goes through only while the row and the file at the new place are both as it compared them). What the library index decides (a story it no longer lists, or lists without a file, of a kind the reader doesn't open, or with names SQLite can't take) the files can't overrule: two copies with different library indexes may undo each other's, and the next search, from the library index as it is then, puts it right."""
    return row is not None and _has_stamp(Path(row.root) / row.relpath, row.stamp)


def _has_stamp(path: Path, stamp: tuple[int, int, int, str]) -> bool:
    """Whether the file at ``path`` has ``stamp`` now. A file that isn't there, or can't be looked at, hasn't."""
    try:
        return _stamp(os.stat(path)) == stamp
    except OSError:
        return False


CHANGE_TIME_IS_KEPT = os.name != "nt"
"""Whether ``os.stat`` gives the time anything about a file last changed (Linux, macOS), which no program can put back as it can a file's modification time. On Windows it gives the time the file was made instead, which a file saved over keeps."""


def _stamp(status: os.stat_result) -> tuple[int, int, int, str]:
    """What says a file is the one read before without reading it again, as git's index keeps it: its size, its modification time, the time anything about it last changed (0 where that isn't kept, CHANGE_TIME_IS_KEPT), and its number on its disk, which a file saved over by another, written new and renamed into its place as most programs save, doesn't share. The number is kept as text: on some disks it is too big for SQLite's numbers.

    A file rewritten in place to exactly its old size, with its modification time put back by hand, keeps all four on Windows, and isn't read again until --populate-search reads every story again."""
    change_ns = status.st_ctime_ns if CHANGE_TIME_IS_KEPT else 0
    return (status.st_size, status.st_mtime_ns, change_ns, str(status.st_ino))


def _text_from_stored(stored: bytes) -> str:
    return zlib.decompress(stored).decode("utf-8", "surrogatepass")


def _words_of(text: str) -> str:
    """``text`` as the word index is given it: a character SQLite can't take (half of a pair that makes one character in UTF-16, alone) becomes a space. A search with one in it doesn't use the word index."""
    if _LONE_SURROGATE.search(text) is None:
        return text
    return _LONE_SURROGATE.sub(" ", text)


def _can_store(story: LibraryStory) -> bool:
    """Whether the story's library, address, place and title can be written to SQLite. A name with half a UTF-16 pair in it, which a library index can hold, can't."""
    try:
        for text in (story.root, story.url, story.relpath, story.title):
            text.encode("utf-8")
    except UnicodeEncodeError:
        logger.debug("A story in %s can't be searched: its address, place or title has a character SQLite can't store.", story.root)
        return False
    return True


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while True:
            chunk = file.read(_FILE_CHUNK)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


# ── SQLite's errors in words ─────────────────────────────────────

_NAMES_BY_MESSAGE = (
    ("file is not a database", "SQLITE_NOTADB"),
    ("database disk image is malformed", "SQLITE_CORRUPT"),
    ("database is locked", "SQLITE_BUSY"),
    ("database table is locked", "SQLITE_LOCKED"),
    ("readonly database", "SQLITE_READONLY"),
    ("database or disk is full", "SQLITE_FULL"),
    ("unable to open database file", "SQLITE_CANTOPEN"),
    ("disk i/o error", "SQLITE_IOERR"),
    ("access permission denied", "SQLITE_PERM"),
    ("interrupted", "SQLITE_INTERRUPT"),
)


def _error_name(error: sqlite3.Error) -> str:
    """SQLite's name for ``error`` ("SQLITE_BUSY"): from Python where it says (3.11 and later), else from SQLite's message."""
    name = getattr(error, "sqlite_errorname", None)
    if name:
        return name
    message = str(error).lower()
    for words, name in _NAMES_BY_MESSAGE:
        if words in message:
            return name
    return ""


def is_damage(error: sqlite3.Error) -> bool:
    """Whether SQLite says the file is damaged, or isn't a database at all."""
    name = _error_name(error)
    return name.startswith("SQLITE_CORRUPT") or name == "SQLITE_NOTADB"


def _index_error(error: sqlite3.Error, path: Path) -> SearchIndexError:
    """``error`` as a SearchIndexError, in words for the person searching. Only damage is ever answered by emptying the index (``using_index``); busy, read-only, full and the rest are said as they are."""
    name = _error_name(error)
    if is_damage(error):
        return SearchIndexDamaged(f"The library's search index, {path}, is damaged: {error}.")
    if name.startswith("SQLITE_BUSY") or name.startswith("SQLITE_LOCKED"):
        return SearchIndexError(f"The library's search index, {path}, is busy: another copy of Ficary is writing to it. Try again in a moment.")
    if name.startswith("SQLITE_READONLY"):
        return SearchIndexError(f"The library's search index, {path}, can't be written to: {error}.")
    if name == "SQLITE_FULL":
        return SearchIndexError(f"There isn't room on the disk for the library's search index, {path}.")
    if name.startswith("SQLITE_CANTOPEN") or name.startswith("SQLITE_PERM") or name.startswith("SQLITE_IOERR"):
        return SearchIndexError(f"The library's search index, {path}, can't be opened: {error}.")
    return SearchIndexError(f"The library's search index, {path}, failed: {error}.")

