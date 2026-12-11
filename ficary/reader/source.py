"""Resolve a downloaded story to ordered, clean per-chapter text.

Three sources, all producing the same :class:`ReaderChapter` shape:

* the on-disk chapter cache the scraper already writes
  (``<cache>/<site>_<id>/ch_NNNN.json`` = ``{"title", "html"}``), read
  directly so the reader never re-fetches;
* an EPUB/HTML book Ficary exported, via :func:`ficary.updater.read_chapters`,
  for library entries whose cache was cleared; and
* any other story file, from another downloader or none (a web page, a
  plain text file, an EPUB), via :mod:`ficary.reader.any_file`, which works
  out the file's sections from what is in it.

Chapter text comes from :func:`ficary.exporters.html_to_text`, which keeps
paragraph breaks as blank lines — the structure both the screen-reader view
and the Phase 2 TTS chunker rely on. Chapters load lazily and are memoized.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from ..exporters import html_to_text
from ..models import Chapter, chapter_display_numbers, format_chapter_heading
from .. import sites

logger = logging.getLogger(__name__)

_CHAPTER_STEM_PREFIX = "ch_"

READER_SUFFIXES = (".epub", ".html", ".htm", ".txt")
"""The file types the reader opens from the library: every kind the library lists. The reader works out the chapters of a file from any program, text files included (ficary.reader.any_file). Here rather than in the Library tab's module, which needs wx, so the library's search reads the same kinds."""


class ReaderSourceError(Exception):
    """The requested story can't be opened for reading."""


@dataclass
class ReaderChapter:
    number: int
    heading: str  # display heading via format_chapter_heading
    text: str     # clean, paragraph-preserving plain text


class StorySource:
    """Ordered chapters for one story, loaded lazily and memoized.

    ``loader`` is a ``Callable[[int], Chapter]`` taking a 1-based chapter
    number and returning a raw :class:`ficary.models.Chapter` (title + html);
    :meth:`load_chapter` converts it to display text.
    """

    def __init__(self, *, title: str, author: str, story_key: str,
                 chapter_count: int, loader: Callable[[int], "Chapter | ReaderChapter"],
                 display_numbers: Optional[dict[int, int]] = None,
                 titles: Optional[dict[int, str]] = None,
                 headings: Optional[dict[int, str]] = None):
        self.title = title
        self.author = author
        self.story_key = story_key
        self._count = chapter_count
        self._loader = loader
        self._cache: dict[int, ReaderChapter] = {}
        # number → display number (structural chapters don't consume a
        # slot); missing entries fall back to the stored number.
        self._display_numbers = display_numbers or {}
        # number → the chapter's raw title, for headings without loading
        # its text; missing entries fall back to "Chapter N".
        self._titles = titles or {}
        # number → a heading to show exactly as it is: a file from another
        # program, whose headings are its own ("Copyright", "One"), not
        # Ficary's "Chapter N. Title".
        self._headings = headings or {}

    def chapter_count(self) -> int:
        return self._count

    def chapter_heading(self, number: int) -> str:
        """A chapter's heading as the book shows it ("Chapter 3. The Inn"), without loading its text: what the reader's chapter list shows (Matt, 2026-11-24: it said only "Chapter 3"). "Chapter N" where the title isn't known."""
        finished = self._headings.get(number)
        if finished is not None:
            return finished
        title = self._titles.get(number)
        if title is None:
            return f"Chapter {number}"
        return format_chapter_heading(self._display_numbers.get(number, number), title)

    def load_chapter(self, number: int) -> ReaderChapter:
        cached = self._cache.get(number)
        if cached is not None:
            return cached
        chapter = self._loader(number)
        # A file from another program comes already as text, with its own heading.
        if isinstance(chapter, ReaderChapter):
            self._cache[number] = chapter
            return chapter
        rc = ReaderChapter(
            number=number,
            heading=format_chapter_heading(
                self._display_numbers.get(number, number), chapter.title,
            ),
            text=html_to_text(chapter.html),
        )
        self._cache[number] = rc
        return rc

    # ── constructors ──────────────────────────────────────────────
    @classmethod
    def from_cache_dir(cls, cache_dir, url: str, *, title: str = "",
                       author: str = "") -> "StorySource":
        """Build from the scraper's on-disk chapter cache directory."""
        cache_dir = Path(cache_dir)
        numbers = _cached_chapter_numbers(cache_dir)
        if not numbers:
            raise ReaderSourceError(f"No cached chapters in {cache_dir}")
        meta = _read_meta(cache_dir)
        count = max(numbers)

        def loader(n: int) -> Chapter:
            ch = _read_cached_chapter(cache_dir, n)
            if ch is None:
                raise ReaderSourceError(f"Chapter {n} missing from cache {cache_dir}")
            return ch

        # One title-only sweep so display numbering can skip structural
        # chapters (Prologue, …). Unreadable chapters are left out of the
        # map; load_chapter falls back to the stored number for them.
        pairs = []
        for n in sorted(numbers):
            ch = _read_cached_chapter(cache_dir, n)
            if ch is not None:
                pairs.append((n, ch.title))

        return cls(
            title=title or meta.get("title") or "Untitled",
            author=author or meta.get("author") or "Unknown",
            story_key=sites.canonical_url(url) or url,
            chapter_count=count,
            loader=loader,
            display_numbers=chapter_display_numbers(pairs),
            titles=dict(pairs),
        )

    @classmethod
    def from_file(cls, path, *, url: str = "", title: str = "",
                  author: str = "") -> "StorySource":
        """Build from a story file (a library entry, or one chosen with Open reader): one of Ficary's own books by its chapters, any other by the sections :mod:`ficary.reader.any_file` finds in it."""
        from ..updater import ChaptersNotReadableError, read_chapters
        from .any_file import StoryFileError, check_size, has_pages_ficary_never_writes
        path = Path(path)
        if path.suffix.lower() == ".epub":
            try:
                # Before the reader of Ficary's own books unpacks every file in the book at once.
                check_size(path)
                another_programs_book = has_pages_ficary_never_writes(path)
            except StoryFileError as exc:
                raise ReaderSourceError(str(exc)) from exc
            except OSError as exc:
                raise ReaderSourceError(f"Can't read {path.name}: {exc.strerror or exc}") from exc
            except Exception as exc:
                # A book these checks couldn't make sense of is a bug here, not the user's to fix: the log keeps how it failed, and the GUI's single except clause still catches it.
                logger.exception("Looking into %s for the reader failed", path)
                raise ReaderSourceError(f"Can't read {path.name}: {exc}") from exc
            if another_programs_book:
                # A book from another program that names some of its pages the way Ficary does: the reader of Ficary's own books would show those pages and lose the rest.
                logger.debug("%s has pages Ficary's own books never have; reading it as any story file.", path.name)
                return cls._from_any_file(path, url=url, title=title, author=author)
        try:
            chapters = read_chapters(path)
        except ChaptersNotReadableError as exc:
            # Not a book Ficary wrote, or one it can't read back exactly (a merged book whose chapter numbers repeat): read it the way any other program's file is read.
            logger.debug("%s isn't read as one of Ficary's own books (%s); reading it as any story file.", path.name, exc)
            return cls._from_any_file(path, url=url, title=title, author=author)
        except Exception as exc:
            # Translate so the GUI's single except clause catches everything.
            raise ReaderSourceError(f"Can't read {path.name}: {exc}") from exc
        if not chapters:
            raise ReaderSourceError(f"No chapters found in {path}")
        by_number = {c.number: c for c in chapters}

        def loader(n: int) -> Chapter:
            try:
                return by_number[n]
            except KeyError:
                raise ReaderSourceError(f"Chapter {n} not present in {path}")

        return cls(
            title=title or path.stem or "Untitled",
            author=author or "Unknown",
            story_key=(sites.canonical_url(url) or url) if url else str(path.resolve()),
            chapter_count=max(by_number),
            loader=loader,
            display_numbers=chapter_display_numbers(
                (c.number, c.title) for c in chapters
            ),
            titles={c.number: c.title for c in chapters},
        )


    @classmethod
    def _from_any_file(cls, path: Path, *, url: str, title: str,
                       author: str) -> "StorySource":
        """Build from a story file another program made, or a plain text file, with its headings as the file gives them."""
        from .any_file import StoryFileError, read_story_file
        try:
            story = read_story_file(path, title=title)
        except StoryFileError as exc:
            raise ReaderSourceError(str(exc)) from exc
        except OSError as exc:
            raise ReaderSourceError(f"Can't read {path.name}: {exc.strerror or exc}") from exc
        except Exception as exc:
            # A file this couldn't make sense of is a bug here, not the user's to fix: the log keeps how it failed.
            logger.exception("Reading %s for the reader failed", path)
            raise ReaderSourceError(f"Can't read {path.name}: {exc}") from exc
        chapters = {
            number: ReaderChapter(number=number, heading=section.heading, text=section.text)
            for number, section in enumerate(story.sections, start=1)
        }

        def loader(n: int) -> ReaderChapter:
            try:
                return chapters[n]
            except KeyError:
                raise ReaderSourceError(f"Section {n} not present in {path}")

        return cls(
            title=title or story.title or path.stem or "Untitled",
            author=author or story.author or "Unknown",
            story_key=(sites.canonical_url(url) or url) if url else str(path.resolve()),
            chapter_count=len(chapters),
            loader=loader,
            headings={number: chapter.heading for number, chapter in chapters.items()},
        )


def _cached_chapter_numbers(cache_dir: Path) -> set[int]:
    """Chapter numbers present in the cache dir, across .json and legacy
    .html chapter files."""
    if not cache_dir.exists():
        return set()
    nums: set[int] = set()
    for suffix in (".json", ".html"):
        for p in cache_dir.glob(f"{_CHAPTER_STEM_PREFIX}[0-9]*{suffix}"):
            try:
                nums.add(int(p.stem[len(_CHAPTER_STEM_PREFIX):]))
            except ValueError:
                continue
    return nums


def _read_meta(cache_dir: Path) -> dict:
    path = cache_dir / "meta.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _read_cached_chapter(cache_dir: Path, n: int) -> Optional[Chapter]:
    path = cache_dir / f"{_CHAPTER_STEM_PREFIX}{n:04d}.json"
    if not path.exists():
        legacy = cache_dir / f"{_CHAPTER_STEM_PREFIX}{n:04d}.html"
        if not legacy.exists():
            return None
        path = legacy
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        return Chapter(number=n, title=data.get("title", ""), html=data.get("html", ""))
    except (OSError, ValueError):
        return None
