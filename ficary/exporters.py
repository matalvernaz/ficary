"""Export a Story to EPUB, HTML, or plain text."""

import io
import logging
import re
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import Callable

from bs4 import BeautifulSoup, NavigableString, Tag

from . import single_flight
from .atomic import atomic_path, atomic_write_text
from .models import Story, chapter_display_numbers, format_chapter_heading

logger = logging.getLogger(__name__)

DEFAULT_TEMPLATE = "{title} - {author}"

# How many "Title (2).epub" variants to try before giving up.
_MAX_COLLISION_SUFFIX = 100

# Selectable HTML title-page layouts (``--html-style`` / the "Default
# HTML layout" preference). ``modern`` is the styled default: an
# ``<h1>`` over a ``<table class="meta-table">`` and a page title of
# "<title> by <author>". ``classic`` reproduces the flat ``<p>Label:
# value</p>`` title page emitted by legacy browser fanfic downloaders,
# with a bare ``<title>`` of just the story name. Only the title page
# and the ``<title>`` differ between layouts — chapter markup is
# byte-for-byte identical, so a classic export still round-trips
# through ``updater._read_html_chapters`` (chapters) and
# ``_parse_paragraph_labels`` (metadata).
HTML_STYLE_MODERN = "modern"
HTML_STYLE_CLASSIC = "classic"
HTML_STYLES = (HTML_STYLE_MODERN, HTML_STYLE_CLASSIC)
DEFAULT_HTML_STYLE = HTML_STYLE_MODERN

# What happens to a site's structured per-chapter note blocks (AO3's
# Chapter Summary / Notes / End Notes asides). ``collapse`` is honoured
# by the HTML exporter only — <details> support in EPUB readers is too
# inconsistent to ship, so EPUB/TXT/audio treat it as ``keep``.
CHAPTER_NOTES_KEEP = "keep"
CHAPTER_NOTES_COLLAPSE = "collapse"
CHAPTER_NOTES_OMIT = "omit"
CHAPTER_NOTES_MODES = (
    CHAPTER_NOTES_KEEP, CHAPTER_NOTES_COLLAPSE, CHAPTER_NOTES_OMIT,
)
DEFAULT_CHAPTER_NOTES = CHAPTER_NOTES_KEEP


def _site_id_attribute(chapter) -> str:
    """The ``data-site-id`` attribute for a chapter's heading, or nothing when its site id isn't known. Read back by the updater, so an update can tell which of the site's chapters the book has after the site has taken some down."""
    site_id = getattr(chapter, "site_id", "") or ""
    if not site_id:
        return ""
    return f' data-site-id="{escape(site_id, quote=True)}"'


def _emit(progress: Callable[[str], None] | None, line: str) -> None:
    """Send a status line both to the GUI / CLI ``progress`` callback
    and to the file logger.

    Without this mirror, anything the user sees in the GUI status pane
    (cache hits, per-chapter LLM calls, circuit-breaker trips, pull
    progress) is invisible to a postmortem of ``ficary.log``. Routing
    through one helper keeps the two streams in sync — the on-screen
    text and the on-disk log say the same thing in the same order.

    When ``progress`` is set, the line is already on its way to the
    user (GUI status pane or CLI stdout). The ``ui_already_emitted``
    marker on the log record tells display-side handlers (the GUI's
    ``_WxLogHandler`` in particular) to skip it so it doesn't appear
    twice. File handlers ignore the marker and capture the line as
    normal.
    """
    if progress:
        progress(line)
        logger.info(
            "%s", line.lstrip(),
            extra={"ui_already_emitted": True},
        )
    else:
        logger.info("%s", line.lstrip())


# Win32 reserved device names. Any filename whose stem (case-insensitive)
# matches one of these is rejected by CreateFile with ERROR_INVALID_NAME
# regardless of extension, so a fic titled "CON" or "Aux" can't be saved
# unless we rewrite the stem. Source:
# learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file
_WIN_RESERVED_NAMES = frozenset({
    "con", "prn", "aux", "nul",
    *(f"com{n}" for n in range(1, 10)),
    *(f"lpt{n}" for n in range(1, 10)),
})


def _safe_filename(name):
    """Strip characters illegal in filenames on Windows/macOS/Linux and
    escape Windows reserved device names.

    The trailing-`.`/`-space` strip is also Windows-specific: Win32
    silently drops them on save, so the on-disk name wouldn't match
    what the caller asked for and library de-duplication would later
    re-export the same fic.
    """
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(". ")
    if not cleaned:
        return cleaned
    # Split off an extension so "CON.txt" → "_CON.txt" rather than
    # "_CON" (which would lose the export format on disk).
    stem, dot, ext = cleaned.partition(".")
    if stem.lower() in _WIN_RESERVED_NAMES:
        stem = "_" + stem
    return stem + dot + ext


def _destination(
    story: Story, output_dir, template: str, suffix: str, output_path=None,
) -> Path:
    """Decide where an export is written.

    ``output_path`` is an exact destination the caller has already
    chosen — an update replacing a specific file, for instance. It is
    honoured as given (only the extension is corrected when it names a
    different format), because the caller, not the template, owns that
    decision. Otherwise the template names the file and
    :func:`resolve_export_path` keeps it from landing on a different
    story's export.
    """
    if output_path is not None:
        path = Path(output_path)
        if path.suffix.lower() != suffix:
            # An explicit format change must not leave EPUB bytes under
            # a ``.html`` name: keep the requested format's extension
            # and write beside the original instead of over it.
            path = path.with_name(path.stem + suffix)
            logger.info(
                "Requested format differs from the target file; writing "
                "%s instead of replacing it", path.name,
            )
            return resolve_export_path(path, story)
        return path
    filename = format_filename(story, template) + suffix
    return resolve_export_path(Path(output_dir) / filename, story)


def _existing_source_url(path: Path) -> str:
    """The source URL of the export already at ``path``, if we can tell.

    Tries the file's own embedded metadata first, then the library
    index, which knows the URL for every file it has scanned even when
    the file itself carries no readable source (a lossy TXT, a
    third-party import). Returns an empty string when neither answers.
    """
    try:
        from .updater import extract_source_url

        found = extract_source_url(path)
        if found:
            return found
    except Exception:
        pass
    try:
        from .library.index import LibraryIndex

        index = LibraryIndex.load()
        resolved = path.resolve()
        for root in index.library_roots():
            root_path = Path(root)
            for url, entry in index.stories_in(root_path):
                rel = entry.get("relpath")
                if rel and (root_path / rel).resolve() == resolved:
                    return url
    except Exception:
        logger.debug("index lookup for %s failed", path, exc_info=True)
    return ""


def _existing_is_other_story(path: Path, story: Story) -> bool:
    """True only when the file at ``path`` is positively a *different* work.

    Deliberately conservative. An unidentifiable file keeps the
    historical overwrite behaviour: refusing to write would strand a
    re-download behind an ever-growing chain of numbered siblings,
    which is a worse failure than the one this guards against.
    """
    url = getattr(story, "url", None)
    if not url:
        return False
    existing = _existing_source_url(path)
    if not existing:
        return False
    from .sites import canonical_url

    return canonical_url(existing) != canonical_url(url)


def resolve_export_path(path: Path, story: Story) -> Path:
    """Return the path this export may safely write to.

    Two different stories can produce the same ``{title} - {author}``
    filename — a common title by a common pen name, or the same work
    posted under two ids. Writing anyway replaced one story's file with
    the other's and the user lost a book they never asked to replace.
    When the existing file is a different work, step aside to a
    numbered sibling instead.
    """
    path = Path(path)
    if not path.exists() or not _existing_is_other_story(path, story):
        return path
    stem, suffix = path.stem, path.suffix
    for n in range(2, _MAX_COLLISION_SUFFIX):
        candidate = path.with_name(f"{stem} ({n}){suffix}")
        if not candidate.exists() or not _existing_is_other_story(
            candidate, story,
        ):
            logger.info(
                "%s already holds a different story; writing %s instead",
                path.name, candidate.name,
            )
            return candidate
    raise OSError(
        f"Could not find a free filename near {path.name} — "
        f"{_MAX_COLLISION_SUFFIX} numbered variants are already taken."
    )


def format_filename(story: Story, template: str = DEFAULT_TEMPLATE) -> str:
    """Build a filename (no extension) from a template and story metadata."""
    fields = {
        "title": story.title,
        "author": story.author,
        "id": str(story.id),
        "words": story.metadata.get("words", "unknown"),
        "status": story.metadata.get("status", "unknown"),
        "rating": story.metadata.get("rating", "unknown"),
        "language": story.metadata.get("language", "unknown"),
        "chapters": str(len(story.chapters)),
    }
    try:
        raw = template.format_map(fields)
    except KeyError as exc:
        raise ValueError(
            f"Unknown placeholder {exc} in --name template.\n"
            f"Available: {', '.join(f'{{{k}}}' for k in fields)}"
        ) from None
    return _safe_filename(raw)


# ── Metadata helpers ──────────────────────────────────────────────


def _is_adult_story(story: Story) -> bool:
    """True when ``story``'s source URL belongs to an adult-only adapter.

    Used to suppress writing the site's URL-slug ``category`` value
    (a kink / genre, not a fandom) to the EPUB title page — that
    value would otherwise be parsed back as a fandom by
    ``updater._fill_from_epub`` and re-leak the story out of the
    dedicated Adult bucket on the next library scan. Import inside
    the function so the library module doesn't get pulled in for
    callers that just want plain export.
    """
    try:
        from .library.identifier import adapter_for_url
        from .library.template import ADULT_FICTION_ADAPTERS
    except Exception:
        return False
    return adapter_for_url(story.url or "") in ADULT_FICTION_ADAPTERS


def _format_epoch(ts):
    """Format an epoch timestamp as YYYY-MM-DD."""
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")


def _count_story_words(story: Story) -> int:
    """Total word count across every downloaded chapter's rendered text.
    Used as a fallback when the source site doesn't expose a word count
    in its metadata. Counts runs of \\w+ characters after HTML strip.
    """
    total = 0
    for ch in story.chapters:
        if not ch.html:
            continue
        text = BeautifulSoup(ch.html, "html.parser").get_text(" ", strip=True)
        total += len(re.findall(r"\w+", text))
    return total


def _meta_fields(story: Story) -> list[tuple[str, str]]:
    """Return an ordered list of (label, value) pairs for the story
    header. All values are coerced to ``str`` and any
    present-but-``None`` field is skipped so an upstream metadata
    quirk doesn't crash the export mid-render."""
    m = story.metadata
    fields = []
    fields.append(("Title", story.title))
    fields.append(("Author", story.author))
    # Adult-site scrapers store kink/genre URL-slugs in
    # ``metadata['category']`` ("bdsm", "celebrity", "interracial").
    # That field is structurally a fandom in the title-page reader
    # (``updater._fill_from_epub`` treats it as the canonical fandom
    # tag), so writing it for adult adapters would cement the
    # category as a fandom on the next library scan and re-leak the
    # story out of the dedicated Adult bucket. Skip the row entirely
    # for those adapters — the kink is preserved in dc:subject via
    # genre/characters/tags lower down.
    if m.get("category") and not _is_adult_story(story):
        fields.append(("Category", str(m["category"])))
    if m.get("genre"):
        fields.append(("Genre", str(m["genre"]).replace(",", ", ")))
    if m.get("characters"):
        fields.append(("Characters", str(m["characters"])))
    if story.summary:
        fields.append(("Summary", story.summary))
    if m.get("status"):
        fields.append(("Status", str(m["status"])))
    if m.get("rating"):
        fields.append(("Rating", str(m["rating"])))
    fields.append(("Chapters", str(len(story.chapters))))
    # Words: prefer the source site's count (accurate, includes anything
    # we didn't download like omakes or appendices); fall back to
    # counting our rendered chapter text so sites that don't expose one
    # (RR, MediaMiner, Literotica) still get a number in the header.
    total_words = None
    if "words" in m and m["words"]:
        words_display = m["words"]
        try:
            total_words = int(str(m["words"]).replace(",", ""))
        except (TypeError, ValueError):
            total_words = None
    else:
        counted = _count_story_words(story)
        if counted:
            words_display = f"{counted:,}"
            total_words = counted
        else:
            words_display = None
    if words_display:
        fields.append(("Words", words_display))
        if total_words:
            total_minutes = max(1, round(total_words / 250))
            if total_minutes >= 60:
                hours, minutes = divmod(total_minutes, 60)
                reading_time = f"{hours} hours {minutes} minutes"
            else:
                reading_time = f"{total_minutes} minutes"
            fields.append(("Reading Time", reading_time))
    # date_updated / date_published may be ``None`` or a string instead
    # of the expected epoch; skip rather than crash mid-render.
    date_updated = m.get("date_updated")
    if date_updated is not None:
        try:
            fields.append(("Updated", _format_epoch(int(date_updated))))
        except (TypeError, ValueError, OSError, OverflowError):
            if m.get("updated"):
                fields.append(("Updated", str(m["updated"])))
    elif m.get("updated"):
        fields.append(("Updated", str(m["updated"])))
    date_published = m.get("date_published")
    if date_published is not None:
        try:
            fields.append(("Published", _format_epoch(int(date_published))))
        except (TypeError, ValueError, OSError, OverflowError):
            if m.get("published"):
                fields.append(("Published", str(m["published"])))
    elif m.get("published"):
        fields.append(("Published", str(m["published"])))
    fields.append(("Downloaded", datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")))
    # Coerce: a Story reconstructed from a local file (merge/anthology
    # paths) can carry url=None, and the downstream html.escape() raises
    # on a non-str.
    fields.append(("Source", str(story.url or "")))
    return fields


# ── HTML → plain-text converter ───────────────────────────────────


def html_to_text(html: str) -> str:
    """Convert chapter HTML to readable plain text."""
    soup = BeautifulSoup(html, "html.parser")

    for br in soup.find_all("br"):
        br.replace_with("\n")

    parts = []
    for child in soup.children:
        if isinstance(child, NavigableString):
            text = str(child).strip()
            if text:
                parts.append(text)
        elif isinstance(child, Tag):
            if child.name == "hr":
                parts.append("* * *")
            else:
                text = child.get_text().strip()
                if text:
                    parts.append(text)

    return "\n\n".join(parts)


# ── Exporters ─────────────────────────────────────────────────────


def _new_note_check(llm_config: dict | None, strip_notes: bool):
    """Start keeping score of the LLM author's-note check for one
    export. The LLM pass only runs as a second pass behind the regex
    one, so with note stripping off there is no check to follow."""
    from .attribution import NoteCheckRun

    return NoteCheckRun(llm_config if strip_notes else None)


class _NoteCheckWhereabouts:
    """Tells whoever is waiting which chapter the AI note check is on,
    and when it is no longer on any.

    ``listener`` is called with a chapter's place in the book and how
    many chapters the book has, as that chapter is put to the check. It
    is called once more, with None for the place, when the check has
    moved on from the last chapter it was put to: the book is finished
    with, or the check was given up, or the chapters that follow are
    ones it leaves alone. Without that last call a status bar would go
    on saying "checking chapter 12" while something else was being done.

    The check asks a model about one chapter at a time and can take ten
    seconds or more for each, so a book of 35 was six and a half minutes with
    nothing to say how far it had got.

    Nothing the listener does can stop the book being written. The
    first thing it raises is logged, and it is not called again."""

    def __init__(self, listener: Callable[[int | None, int], None] | None, chapters: int):
        self._listener = listener
        self.chapters = chapters
        self._said_checking = False
        # Whether any chapter of this book was put to the check.
        self.checked_any = False

    def checking(self, place: int) -> None:
        """The chapter at ``place`` (the first is 1) is being put to the check."""
        self._tell(place)
        self._said_checking = True
        self.checked_any = True

    def not_checking(self) -> None:
        """No chapter is being put to the check now. Said once, and only after a chapter was."""
        if self._said_checking:
            self._said_checking = False
            self._tell(None)

    def _tell(self, place: int | None) -> None:
        if self._listener is None:
            return
        try:
            self._listener(place, self.chapters)
        except Exception:
            logger.warning(
                "Whatever follows the AI note check's progress failed; "
                "the book goes on without it being told.",
                exc_info=True,
            )
            self._listener = None


class ExportStopped(Exception):
    """Stop was pressed while the AI check for author's notes was running
    on a book. Nothing has been written: the book's file is only written
    once every chapter is done, so an update leaves the old file as it
    was. The model's answers so far are already saved, one chapter at a
    time (``_llm_an_save_cache``), so trying again does not pay for
    them twice.

    Stop ended a download between chapters while they arrived, but once
    they were all in, the check went on to the last chapter and the book
    was saved whatever was pressed. Asked for 2026-11-30: Stop there does
    what it does while chapters arrive."""


def _stop_if_asked(
    should_stop: Callable[[], bool] | None, place: int | None, chapters: int,
) -> None:
    """Raise :class:`ExportStopped` if ``should_stop`` says so. ``place``
    is the chapter about to be put to the check, or None after the last."""
    if should_stop is None or not should_stop():
        return
    where = (
        f"before chapter {place} of {chapters}" if place is not None
        else "after its last chapter"
    )
    raise ExportStopped(
        f"Stopped during the AI check for author's notes, {where}. "
        "Nothing was saved. The answers the AI gave are kept, so trying "
        "again does not pay for them twice."
    )


def _note_check_config_saying_where(
    note_check, chapter, place: int, whereabouts: _NoteCheckWhereabouts,
    should_stop: Callable[[], bool] | None = None,
) -> dict | None:
    """What :func:`_note_check_config_for` chooses for ``chapter``, with
    ``whereabouts`` told whether that puts the chapter to the check.
    Before a chapter is put to it, Stop is honoured (``should_stop``)."""
    config = _note_check_config_for(note_check, chapter)
    if config:
        _stop_if_asked(should_stop, place, whereabouts.chapters)
        whereabouts.checking(place)
    else:
        whereabouts.not_checking()
    return config


def _note_check_over(
    whereabouts: _NoteCheckWhereabouts, should_stop: Callable[[], bool] | None,
) -> None:
    """After a book's last chapter: tell ``whereabouts`` the check is
    over, and honour a Stop pressed while the last chapter was checked.
    A book no chapter of which was checked is quick to write, and Stop
    is not asked about it."""
    whereabouts.not_checking()
    if whereabouts.checked_any:
        _stop_if_asked(should_stop, None, whereabouts.chapters)


def _note_check_config_for(note_check, chapter) -> dict | None:
    """The LLM config to check ``chapter`` with, or None to leave the
    LLM out of this chapter.

    Chapters read back off disk are normally never checked. An update
    merges the existing file's chapters with the newly fetched ones and
    re-exports the lot, so without this every old chapter is classified
    again on every update. The disk cache can't absorb that during an
    update: a chapter read back from an export is post-strip, so its key
    never matches the fresh download's. The regex pass still runs, which
    is what strips notes out of a foreign (FanFicFare / FicHub) file's
    chapters on first update.

    A chapter whose ``recheck_notes`` is set overrides that: it is the one
    job that means to check saved chapters, removing author's notes from a
    book already on disk (:func:`ficary.note_strip.remove_notes_from_file`).
    There every chapter comes off disk, so skipping them would check
    nothing.

    Once the check has been stopped for this book, every later chapter
    goes without it and is counted, so the closing line can say how
    many did.
    """
    if getattr(chapter, "from_existing_file", False) and not getattr(
        chapter, "recheck_notes", False
    ):
        return None
    if note_check.requested and note_check.stopped:
        note_check.chapter_skipped()
        return None
    return note_check.config


def _structural_notes_for(chapter) -> bool:
    """Whether the note stripper's position-based passes may run on
    ``chapter``. Only on a chapter as it was downloaded.

    An update merges the saved file's chapters with the new ones and
    exports the lot again. A saved chapter has been through those
    passes already, and they are not safe to repeat: the first run
    takes the chapter's banner and its closing note, and a second run
    finds the next line that reads like a banner, or the scene that is
    now last, and takes story. A saved chapter still gets the label
    pass, which is what strips the obvious "A/N:" paragraphs out of a
    file that came from another program, and which finds nothing the
    second time round.
    """
    return not getattr(chapter, "from_existing_file", False)


def _report_note_check(
    note_check, progress: Callable[[str], None] | None,
) -> None:
    """Close an export with one line on how the LLM note check went.

    The line goes to the status pane or console through ``progress``
    and to the log file. A check that missed chapters is logged as a
    warning, so it is still found when nobody was watching the pane.
    """
    line = note_check.summary()
    if not line:
        return
    if progress:
        progress("  " + line)
    logger.log(
        logging.WARNING if note_check.had_problems else logging.INFO,
        "%s", line,
        # Already on its way to the GUI through ``progress``; without
        # this the status pane would show it twice (see ``_emit``).
        extra={"ui_already_emitted": bool(progress)},
    )


def _prepare_chapter_html(
    html: str,
    hr_as_stars: bool,
    strip_notes: bool,
    *,
    chapter_notes: str = DEFAULT_CHAPTER_NOTES,
    ornament_tokens: frozenset = frozenset(),
    llm_config: dict | None = None,
    note_check=None,
    site_name: str | None = None,
    story_id=None,
    chapter_number: int | None = None,
    progress: Callable[[str], None] | None = None,
    structural_notes: bool = True,
) -> str:
    """Apply optional chapter-level transformations in the right order.

    ``chapter_notes`` handles the structured per-chapter note asides
    (see :func:`_apply_chapter_notes_mode`); callers pass ``collapse``
    only for HTML output. ``ornament_tokens`` is the story-level set
    from :func:`_story_ornament_tokens`, consumed by the hr-as-stars
    pass. ``llm_config`` enables a second-pass A/N
    strip via :func:`strip_an_via_llm`. Only runs when ``strip_notes``
    is also on — the LLM is a backstop for cases the regex misses, not
    a replacement for it. ``site_name`` / ``story_id`` /
    ``chapter_number`` are forwarded into the LLM helper's per-story
    disk cache so re-exports don't re-spend tokens. ``note_check`` is
    the book's running tally of that pass, when one is being kept.
    ``structural_notes`` False keeps the regex strip to labelled
    paragraphs: see :func:`_structural_notes_for`.
    """
    html = _apply_chapter_notes_mode(html, chapter_notes)
    html = _normalize_chapter_markup(html)
    if strip_notes:
        html = strip_note_paragraphs(html, structural=structural_notes)
        if llm_config:
            html = strip_an_via_llm(
                html,
                llm_config=llm_config,
                note_check=note_check,
                site_name=site_name,
                story_id=story_id,
                chapter_number=chapter_number,
                progress=progress,
            )
        # Both passes can leave a divider stranded at a chapter edge
        # (an <hr> whose author's note was just removed). Clean it up
        # after all note-stripping has run.
        html = _drop_orphan_edge_dividers(html)
    if hr_as_stars:
        html = _apply_hr_as_stars(html, ornament_tokens)
    return html


def _prepare_chapter_html_with_llm_fallback(
    html: str,
    hr_as_stars: bool,
    strip_notes: bool,
    *,
    chapter_notes: str = DEFAULT_CHAPTER_NOTES,
    ornament_tokens: frozenset = frozenset(),
    llm_config: dict | None,
    note_check,
    site_name: str | None,
    story_id,
    chapter_number: int | None,
    progress: Callable[[str], None] | None,
    structural_notes: bool = True,
) -> str:
    """Run the chapter pipeline, and get the chapter into the book
    whatever the LLM author's-note pass does.

    ``llm_config`` is what :func:`_note_check_config_for` chose for
    this chapter (None leaves the LLM out). ``note_check`` is the
    book's :class:`~ficary.attribution.NoteCheckRun`.

    When the LLM pass fails, the failure goes to ``note_check``, which
    decides whether the rest of the book is still worth asking about
    and words the line the user sees, and the chapter is prepared
    again with the regex pass alone. Three failures are expected and
    handled this way:

    * :class:`~ficary.attribution.LLMUnavailable` (and its
      :class:`~ficary.attribution.LLMTimeout` subclass): nothing is
      listening, or the model did not reply in time.
    * :class:`~ficary.attribution.LLMRejected`: the provider replied
      with an error status, such as an account that is out of credit.
    * :class:`~ficary.attribution.LLMIncompleteAnswer`: a reply came
      back with nothing in it that reads as a verdict.

    None of them is allowed to fail the export. The LLM pass is an
    addition to the regex pass, never a requirement.
    """
    from .attribution import LLMIncompleteAnswer, LLMRejected, LLMUnavailable

    def prepare(config: dict | None) -> str:
        return _prepare_chapter_html(
            html, hr_as_stars, strip_notes,
            chapter_notes=chapter_notes,
            ornament_tokens=ornament_tokens,
            llm_config=config,
            note_check=note_check,
            site_name=site_name,
            story_id=story_id,
            chapter_number=chapter_number,
            progress=progress,
            structural_notes=structural_notes,
        )

    if not llm_config:
        return prepare(None)
    try:
        return prepare(llm_config)
    except (LLMUnavailable, LLMRejected, LLMIncompleteAnswer) as exc:
        chapter_label = (
            f"chapter {chapter_number}"
            if chapter_number is not None
            else "chapter"
        )
        line = note_check.chapter_failed(exc, chapter_label)
        if progress:
            progress(line)
        # A warning, so one search of the log file answers "why were
        # the notes still in my book?" even at the default log level.
        logger.warning(
            "%s", line.strip(),
            # Already shown through ``progress``; see ``_emit``.
            extra={"ui_already_emitted": bool(progress)},
        )
        # Prepare this chapter again without the LLM, so its
        # regex-stripped text still lands in the export.
        return prepare(None)


def export_txt(
    story: Story,
    output_dir: str = ".",
    template: str = DEFAULT_TEMPLATE,
    hr_as_stars: bool = False,  # accepted for signature parity; TXT always renders hr as "* * *"
    strip_notes: bool = False,
    llm_config: dict | None = None,
    progress: Callable[[str], None] | None = None,
    html_style: str = DEFAULT_HTML_STYLE,  # accepted for signature parity; HTML-only
    chapter_notes: str = DEFAULT_CHAPTER_NOTES,
    output_path: Path | str | None = None,
    *,
    note_progress: Callable[[int | None, int], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> Path:
    chapter_notes = _chapter_notes_for_format(
        chapter_notes, supports_collapse=False,
    )
    path = _destination(
        story, output_dir, template, ".txt", output_path,
    )

    site_name, _publisher = _site_info(story.url)

    # Assemble in memory and hand the finished payload to the atomic
    # writer so a crash mid-export can't leave a half-written file in
    # the library — the next library scan would treat the partial as
    # a valid story and skip re-downloading it.
    buf = io.StringIO()
    for label, value in _meta_fields(story):
        buf.write(f"{label}: {value}\n")
    buf.write("=" * 60 + "\n")
    display_ns = chapter_display_numbers((c.number, c.title) for c in story.chapters)
    note_check = _new_note_check(llm_config, strip_notes)
    whereabouts = _NoteCheckWhereabouts(note_progress, len(story.chapters))
    for place, ch in enumerate(story.chapters, 1):
        buf.write(f"\n\n--- {format_chapter_heading(display_ns[ch.number], ch.title)} ---\n\n")
        html = _prepare_chapter_html_with_llm_fallback(
            ch.html, hr_as_stars=False, strip_notes=strip_notes,
            chapter_notes=chapter_notes,
            llm_config=_note_check_config_saying_where(note_check, ch, place, whereabouts, should_stop),
            note_check=note_check,
            site_name=site_name, story_id=story.id,
            chapter_number=ch.number, progress=progress,
            structural_notes=_structural_notes_for(ch),
        )
        buf.write(html_to_text(html))
    _note_check_over(whereabouts, should_stop)
    _report_note_check(note_check, progress)
    with single_flight.path_lock(path):
        # Shared: a new book gets the system's usual permissions, so a
        # media server under another account can read it.
        atomic_write_text(path, buf.getvalue(), shared=True)
    return path


def _html_meta_block(story: Story, html_style: str) -> str:
    """Render the HTML title page (heading + story metadata) in the
    requested layout.

    ``modern`` emits an ``<h1>`` over a ``<table class="meta-table">``.
    ``classic`` emits the flat ``<p>Label: value</p>`` list of the
    legacy downloader format: no heading, the author rendered as a
    link, the summary left un-italicised, and the source URL alone on
    the final line with no label (matching the reference format). Both
    layouts iterate the same :func:`_meta_fields`, so any field present
    in one is present in the other.
    """
    fields = _meta_fields(story)
    if html_style == HTML_STYLE_CLASSIC:
        lines = []
        for label, value in fields:
            val_esc = escape(value)
            if label == "Source":
                # Reference format prints the story URL alone, unlabelled.
                # extract_story_url still recovers it from the body (and
                # prefers the /s/ story link over the /u/ author link), so
                # update detection survives the missing label.
                lines.append(f'<p><a href="{escape(value)}">{val_esc}</a></p>')
                continue
            if label == "Author" and story.author_url:
                cell = f'<a href="{escape(story.author_url)}">{val_esc}</a>'
            else:
                cell = val_esc
            lines.append(f"<p>{label}: {cell}</p>")
        return "".join(f"{line}\n" for line in lines)

    rows = []
    for label, value in fields:
        val_esc = escape(value)
        if label == "Author" and story.author_url:
            cell = f'<a href="{escape(story.author_url)}">{val_esc}</a>'
        elif label == "Source":
            cell = f'<a href="{escape(value)}">{val_esc}</a>'
        elif label == "Summary":
            cell = f'<em>{val_esc}</em>'
        else:
            cell = val_esc
        rows.append(f"<tr><th>{label}</th><td>{cell}</td></tr>")
    heading = escape(story.title)
    body = "".join(f"{row}\n" for row in rows)
    return (
        f"<h1>{heading}</h1>\n"
        f'<table class="meta-table">\n'
        f"{body}"
        f"</table>\n"
    )


def export_html(
    story: Story,
    output_dir: str = ".",
    template: str = DEFAULT_TEMPLATE,
    hr_as_stars: bool = False,
    strip_notes: bool = False,
    llm_config: dict | None = None,
    progress: Callable[[str], None] | None = None,
    html_style: str = DEFAULT_HTML_STYLE,
    chapter_notes: str = DEFAULT_CHAPTER_NOTES,
    output_path: Path | str | None = None,
    *,
    note_progress: Callable[[int | None, int], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> Path:
    chapter_notes = _chapter_notes_for_format(
        chapter_notes, supports_collapse=True,
    )
    path = _destination(
        story, output_dir, template, ".html", output_path,
    )

    site_name, _publisher = _site_info(story.url)

    title_esc = escape(story.title)
    author_esc = escape(story.author)
    # Modern names the tab "<title> by <author>"; classic keeps the
    # bare story title the legacy downloaders wrote.
    if html_style == HTML_STYLE_CLASSIC:
        page_title = title_esc
    else:
        page_title = f"{title_esc} by {author_esc}"

    # Build the full document in memory first, then atomic-write it.
    # See ``export_txt`` for why this shape matters.
    buf = io.StringIO()
    buf.write(
        f'<!DOCTYPE html>\n<html lang="en">\n<head>\n'
        f'<meta charset="utf-8">\n'
        f"<title>{page_title}</title>\n"
        f"<style>\n"
        f"body{{max-width:800px;margin:2em auto;padding:0 1em;"
        f"font-family:Georgia,serif;line-height:1.6}}\n"
        f"h1{{text-align:center}}\n"
        f".meta-table{{border-collapse:collapse;margin:1em 0;width:100%}}\n"
        f".meta-table th{{text-align:right;padding:.25em 1em .25em 0;"
        f"vertical-align:top;white-space:nowrap;color:#555}}\n"
        f".meta-table td{{padding:.25em 0;vertical-align:top}}\n"
        f".chapter{{margin:2em 0}}\n"
        f".chapter h2{{border-bottom:1px solid #ddd;padding-bottom:.3em}}\n"
        f".chapter p{{margin:0 0 0.25em 0;text-indent:1.5em}}\n"
        f".chapter h2+p,.chapter hr+p,.chapter .scenebreak+p{{text-indent:0}}\n"
        f"blockquote{{margin:1em 2em;font-style:italic}}\n"
        f"blockquote p{{text-indent:0}}\n"
        f".scenebreak{{text-align:center;margin:1.5em 0;letter-spacing:.5em}}\n"
        f".center,[align=center]{{text-align:center}}\n"
        f"a{{color:#36c}}\n"
        f"</style>\n</head>\n<body>\n"
    )
    buf.write(_html_meta_block(story, html_style))
    buf.write("<hr>\n")

    # Table of Contents — use the chapter's actual ``number`` (not its
    # position) so a partial-range download (e.g. ``--chapters 5-10``)
    # produces ``id="chapter-5"`` rather than ``id="chapter-1"``. The
    # updater's read_html_chapters parses the id back into ``Chapter.number``,
    # and a positional id would silently mis-number chapters on merge.
    buf.write('<nav id="toc">\n<h2>Table of Contents</h2>\n<ol>\n')
    display_ns = chapter_display_numbers((c.number, c.title) for c in story.chapters)
    for i, ch in enumerate(story.chapters, 1):
        anchor_n = ch.number if ch.number else i
        heading = format_chapter_heading(display_ns[ch.number], ch.title)
        buf.write(
            f'<li><a href="#chapter-{anchor_n}">{escape(heading)}</a></li>\n'
        )
    buf.write("</ol>\n</nav>\n<hr>\n")

    ornament_tokens = (
        _story_ornament_tokens(story.chapters) if hr_as_stars else frozenset()
    )
    note_check = _new_note_check(llm_config, strip_notes)
    whereabouts = _NoteCheckWhereabouts(note_progress, len(story.chapters))
    for i, ch in enumerate(story.chapters, 1):
        ch_title = escape(format_chapter_heading(display_ns[ch.number], ch.title))
        anchor_n = ch.number if ch.number else i
        buf.write(
            f'<div class="chapter" id="chapter-{anchor_n}">'
            f'<h2{_site_id_attribute(ch)}>{ch_title}</h2>\n'
        )
        chapter_html = _prepare_chapter_html_with_llm_fallback(
            ch.html, hr_as_stars, strip_notes,
            chapter_notes=chapter_notes,
            ornament_tokens=ornament_tokens,
            llm_config=_note_check_config_saying_where(note_check, ch, i, whereabouts, should_stop),
            note_check=note_check,
            site_name=site_name,
            story_id=story.id,
            chapter_number=ch.number,
            progress=progress,
            structural_notes=_structural_notes_for(ch),
        )
        buf.write(chapter_html)
        buf.write("\n</div><hr>\n")
    _note_check_over(whereabouts, should_stop)
    _report_note_check(note_check, progress)

    buf.write("</body>\n</html>\n")
    with single_flight.path_lock(path):
        # Shared: a new book gets the system's usual permissions, so a
        # media server under another account can read it.
        atomic_write_text(path, buf.getvalue(), shared=True)
    return path


_COVER_CACHE_TTL_S = 7 * 24 * 3600
"""Cover images are near-immutable once the author uploads them —
AO3 re-hosts by content-hash, FFN and Wattpad serve from a CDN with
aggressive caching. A week's TTL is long enough that re-exporting
a story the next day doesn't re-fetch, and short enough that a
deliberately replaced cover makes it into the library within a
normal update cycle."""


_COVER_MAX_BYTES = 10 * 1024 * 1024
"""Hard cap on cover-image bytes we'll fetch / cache / load. Real covers
are well under 2 MB; refusing oversized blobs prevents an upstream
server (compromised or buggy) from blowing batch-export memory."""


# Magic-byte prefixes for the cover image types we accept. A successful
# 200 from a CDN doesn't actually guarantee the body is an image — bot-
# protection gateways often serve HTML challenges with 200 + JSON
# Content-Type, and CDN caches occasionally lie. Checking the first few
# bytes against the type the server claimed is the cheap way to keep
# EPUB covers from being silently filled with text/html.
#
# WebP isn't listed here because its magic is split: ``RIFF<4-byte
# size>WEBP``. A bare ``RIFF`` prefix would also accept WAV and AVI
# bodies served with ``image/webp``, so ``_looks_like_image`` checks
# the WEBP fourcc at offset 8 explicitly.
_COVER_MAGIC_PREFIXES = {
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/gif": (b"GIF87a", b"GIF89a"),
}

# Allowlist of content types we'll accept as a cover. WebP is allowed
# here but validated separately below.
_COVER_ACCEPTED_TYPES = frozenset(_COVER_MAGIC_PREFIXES) | {"image/webp"}


def _looks_like_image(content: bytes, media_type: str) -> bool:
    """Cheap sanity check: does ``content`` start with a magic-byte
    sequence consistent with ``media_type``? Unknown types are accepted
    so a new image format we forgot to enumerate isn't rejected — but
    the known types must match.

    WebP is special-cased because its magic is ``RIFF<size:4>WEBP`` —
    the leading ``RIFF`` alone matches WAV and AVI bodies the server
    might mislabel as ``image/webp``.
    """
    if media_type == "image/webp":
        return (
            len(content) >= 12
            and content.startswith(b"RIFF")
            and content[8:12] == b"WEBP"
        )
    prefixes = _COVER_MAGIC_PREFIXES.get(media_type)
    if prefixes is None:
        return True
    return any(content.startswith(p) for p in prefixes)


def _cover_cache_path(cover_url: str):
    """Return the on-disk path for a cached cover image, or ``None``
    when the portable/cache bootstrap isn't available (e.g. during
    some tests). We key the cache on a hash of the URL — the URL
    itself is too long / contains characters illegal in filenames on
    Windows."""
    try:
        from . import portable
        cache_root = portable.cache_dir() / "covers"
    except Exception:
        return None
    cache_root.mkdir(parents=True, exist_ok=True)
    import hashlib
    digest = hashlib.sha256(cover_url.encode("utf-8")).hexdigest()[:24]
    return cache_root / digest


def _fetch_cover_image(cover_url, *, use_cache: bool = True):
    """Download a cover image, returning ``(content_bytes, media_type)``
    or ``None``.

    When ``use_cache`` is true (the default), the result is cached
    under the portable cache dir keyed on a hash of ``cover_url``.
    Subsequent exports of the same story — or of different stories
    with the same cover URL, which happens for anthology series —
    skip the network fetch entirely.

    The cache entry stores the content-type as a short header line
    so reads can reconstruct the ``(bytes, media_type)`` tuple
    without a second round-trip. Cached entries older than
    :data:`_COVER_CACHE_TTL_S` are re-fetched so updated covers
    propagate into re-exports within a normal update cycle.
    """
    import time
    cache_path = _cover_cache_path(cover_url) if use_cache else None
    if cache_path is not None and cache_path.exists():
        try:
            age = time.time() - cache_path.stat().st_mtime
        except OSError:
            age = _COVER_CACHE_TTL_S + 1  # force refetch
        if age < _COVER_CACHE_TTL_S:
            try:
                if cache_path.stat().st_size > _COVER_MAX_BYTES:
                    # Stale-or-attacker-poisoned oversize cache entry —
                    # treat it as corrupt and let the fetch path retry.
                    raise OSError("cached cover exceeds size cap")
                blob = cache_path.read_bytes()
                # Format: ``<media_type>\n<bytes>``. The media type
                # never contains a newline in practice, so a single
                # newline terminator is an unambiguous split.
                newline = blob.find(b"\n")
                if newline > 0:
                    media_type = blob[:newline].decode(
                        "ascii", errors="replace",
                    )
                    content = blob[newline + 1:]
                    # Revalidate cached entries on read — a previous
                    # build may have cached an HTML challenge page
                    # before the fetch-time validation existed, and
                    # we don't want that to keep poisoning re-exports
                    # until TTL expiry.
                    bare = media_type.split(";", 1)[0].strip().lower()
                    if (
                        len(content) > 500
                        and bare in _COVER_ACCEPTED_TYPES
                        and _looks_like_image(content, bare)
                    ):
                        return content, bare
                    # Drop the bad entry so we don't keep paying the
                    # validation cost on every export.
                    try:
                        cache_path.unlink(missing_ok=True)
                    except OSError:
                        pass
            except OSError:
                # Corrupt / unreadable / oversize cache entry — fall
                # through to the live fetch. The next successful fetch
                # overwrites the bad entry.
                pass

    try:
        from curl_cffi import requests as curl_requests

        resp = curl_requests.get(cover_url, impersonate="chrome", timeout=15)
        if (
            resp.status_code == 200
            and len(resp.content) > 500
            and len(resp.content) <= _COVER_MAX_BYTES
        ):
            ct = resp.headers.get("content-type", "image/jpeg")
            bare = ct.split(";", 1)[0].strip().lower()
            # Drop non-image / non-known content types and any body
            # whose magic bytes contradict the claimed type. A
            # Cloudflare HTML challenge served with ``content-type:
            # image/jpeg`` would otherwise sail through and get
            # embedded as the EPUB cover.
            if bare not in _COVER_ACCEPTED_TYPES:
                return None
            if not _looks_like_image(resp.content, bare):
                return None
            if cache_path is not None:
                try:
                    from .atomic import atomic_write_bytes
                    atomic_write_bytes(
                        cache_path,
                        bare.encode("ascii", errors="replace") + b"\n" + resp.content,
                    )
                except OSError:
                    # Cache is best-effort — a full disk or a
                    # permission issue shouldn't fail the export.
                    pass
            return resp.content, bare
    except Exception:
        pass
    return None


_LANG_CODES = {
    "english": "en", "spanish": "es", "french": "fr", "german": "de",
    "italian": "it", "portuguese": "pt", "russian": "ru", "japanese": "ja",
    "chinese": "zh", "korean": "ko", "dutch": "nl", "polish": "pl",
    "indonesian": "id", "turkish": "tr", "arabic": "ar", "hindi": "hi",
}


def _site_info(url: str) -> tuple[str, str]:
    """Return (identifier_prefix, publisher) for a story URL."""
    text = (url or "").lower()
    if "archiveofourown.org" in text or "ao3.org" in text:
        return "ao3", "archiveofourown.org"
    if "ficwad.com" in text:
        return "ficwad", "ficwad.com"
    if "royalroad.com" in text:
        return "royalroad", "royalroad.com"
    if "mediaminer.org" in text:
        return "mediaminer", "mediaminer.org"
    if "literotica.com" in text:
        return "literotica", "literotica.com"
    return "ffn", "fanfiction.net"


_HR_RE = re.compile(r"<hr\s*/?>|<hr\s[^>]*/?>", re.IGNORECASE)
_HR_STARS_REPLACEMENT = (
    '<div class="scenebreak" '
    'style="text-align:center;margin:1em 0">* * *</div>'
)

# Characters that legitimately appear in a text scene-break line:
# dashes, equals, tildes, asterisks, hashes, plus, punctuation, whitespace,
# and the letter ornaments ``oOxX0`` that fanfic authors type between
# dashes (``-x-x-x-``, ``oOoOo``). Keep in sync with ``tts._SCENE_BREAK_DECO_CHARS``.
_SCENE_BREAK_DECO_CHARS = set(
    "-=_~*#+.,;:!?/\\|"
    " \t"
    "oOxX0"
    "•·×"
    "★☆♦♠♥♣♢♤♡♧"
    "‡†§❦❧✦✧❖⟡"
    "⋆⸺⸻—–‒"
)

_ELLIPSIS_ONLY_RE = re.compile(r"^[\.…\s]+$")

# The tiny label allowed between the ornament runs of a part-marker
# divider: an optional part word (``P`` / ``pt.`` / ``Part`` / ``#``)
# plus optional digits. Deliberately excludes ``Chapter``/``Ch`` — an
# ornament-wrapped chapter banner is a heading, not a scene break, and
# the banner passes own that case.
_PART_MARKER_CORE_RE = re.compile(
    r"^(?:part|pt\.?|p\.?|#)?\s*\d{0,4}$",
    re.IGNORECASE,
)

# Longest core we accept ("Part 9999" is 9 chars); anything longer is
# a real label, not a counter.
_PART_MARKER_CORE_MAX_LEN = 10

# Minimum ornament run on each side of the core. One deco char could
# be normal punctuation hugging a short word; two or more is styling.
_PART_MARKER_MIN_FLANK = 2


def _is_part_marker_divider(s: str) -> bool:
    """Detect ornament-wrapped part counters used as scene breaks:
    ``oooP1ooo``, ``oooPooo``, ``~*~ Part 2 ~*~``, ``--- 3 ---``.

    These fail :func:`_is_divider_text`'s all-deco rule because of the
    ``P``/digit core, but they're unambiguous dividers: prose never
    wraps a bare part token in symmetric ornament runs. Also used by
    ``tts._is_scene_break_line``.
    """
    i = 0
    while i < len(s) and s[i] in _SCENE_BREAK_DECO_CHARS:
        i += 1
    j = len(s)
    while j > i and s[j - 1] in _SCENE_BREAK_DECO_CHARS:
        j -= 1
    left, core, right = s[:i].strip(), s[i:j].strip(), s[j:].strip()
    if len(left) < _PART_MARKER_MIN_FLANK or len(right) < _PART_MARKER_MIN_FLANK:
        return False
    if not core or len(core) > _PART_MARKER_CORE_MAX_LEN:
        return False
    if not _PART_MARKER_CORE_RE.match(core):
        return False
    # Guard the one ambiguous corner: an all-lowercase letter core
    # inside letter-only lowercase ornaments ("ooopooo") could be a
    # prose exclamation. Require a digit, an uppercase letter, or a
    # non-letter symbol somewhere in the ornaments.
    if not (
        any(c.isdigit() for c in core)
        or any(c.isupper() for c in core)
        or any(c not in "oOxX0 \t" for c in left + right)
    ):
        return False
    return True


def _is_divider_text(text: str) -> bool:
    """Detect a paragraph whose visible text is purely a scene-break
    divider.

    Accepts both short classic forms (``---``, ``***``, ``* * *``,
    ``oOo``) and the long run forms common on FFN (``-x-x-x-x-...``
    of 30, 60, 80+ chars), plus ornament-wrapped part counters
    (``oooP1ooo``). Conservative on ornamental-letter lines
    (``oOo`` / ``xXx``) so short words like ``ox`` don't trip it.
    """
    s = (text or "").strip()
    if len(s) < 3:
        return False
    if _ELLIPSIS_ONLY_RE.match(s):
        return False
    if _is_part_marker_divider(s):
        return True
    if not all(c in _SCENE_BREAK_DECO_CHARS for c in s):
        return False
    # Line contains at least one non-letter deco char (``-``, ``=``, ``*``,
    # ``#``, ``~``, ``.``, ``•``, etc.) — unambiguously a divider no matter
    # how long; real prose can't consist only of these.
    if any(c not in "oOxX0 \t" for c in s):
        # Long but still meaningful: even a 200-char run of ``-x-x-x-`` is
        # obviously a divider — authors don't type 200 chars of symbols
        # as prose.
        return True
    # Pure ornamental-letter line (only oOxX0 + whitespace): cap length
    # and require distinctive patterning so we don't eat "oO" or "OxO"
    # mid-prose.
    if len(s) > 40:
        return False
    # Mixed case (``oOo``, ``xXx``), zero-bearing (``o0o``), or pure-
    # uppercase X runs (``XXX`` / ``XXXX`` / ``X X X``). ``OOO`` and
    # lowercase ``ooo`` / ``xxx`` stay excluded — rating labels and
    # prose affection markers — see ``tts._is_scene_break_line``.
    has_lower = any(c in "ox" for c in s)
    has_upper = any(c in "OX" for c in s)
    has_zero = "0" in s
    if (has_lower and has_upper) or has_zero:
        return True
    letters = [c for c in s if c.isalpha()]
    if len(letters) >= 3 and all(c == "X" for c in letters):
        return True
    return False


_BARE_ORNAMENT_TOKEN_RE = re.compile(r"[ox]+|O+")
"""The ornament shapes :func:`_is_divider_text` deliberately excludes:
all-lowercase ``o``/``x`` runs and pure-uppercase ``O`` runs. In
isolation they're ambiguous (``xxx`` rating labels, ``ooo`` moan-lines
in prose), so they only convert under the story-frequency gate below."""

_ORNAMENT_MIN_COUNT = 3
"""Standalone-paragraph occurrences of the identical token across the
story before it counts as an authorial divider convention. A one-off
rating label or exclamation stays prose; a fence the author types
around every embedded letter crosses this easily."""

_PARA_INNER_RE = re.compile(r"<p\b[^>]*>(.*?)</p>", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")


def _story_ornament_tokens(chapters) -> frozenset:
    """Bare ornament tokens (``ooo``, ``xxx``, ``OOO``) this story's
    author demonstrably uses as a standalone-paragraph divider
    convention — the identical token appears as its own paragraph at
    least :data:`_ORNAMENT_MIN_COUNT` times across all chapters.

    This is the second corroborating signal that lets the divider
    passes convert an otherwise-excluded ornament class. Tokens are
    whitespace-stripped for identity (``o o o`` counts as ``ooo``) but
    not case-folded — ``ooo`` and ``OOO`` are distinct conventions.
    """
    from collections import Counter

    counts = Counter()
    for ch in chapters:
        html = getattr(ch, "html", None) or ""
        for m in _PARA_INNER_RE.finditer(html):
            text = _TAG_RE.sub("", m.group(1)).strip()
            token = re.sub(r"\s+", "", text)
            if 3 <= len(token) <= 40 and _BARE_ORNAMENT_TOKEN_RE.fullmatch(token):
                counts[token] += 1
    return frozenset(
        t for t, n in counts.items() if n >= _ORNAMENT_MIN_COUNT
    )


def _apply_hr_as_stars(html: str, ornament_tokens: frozenset = frozenset()) -> str:
    """Replace scene-break dividers with a centred ``* * *`` divider so
    readers whose stylesheet renders rules as a thin line don't miss
    them. Covers both ``<hr>`` tags and paragraph-level text dividers
    like ``-x-x-x-...`` or ``***`` that authors type in lieu of an
    actual horizontal rule. ``ornament_tokens`` extends detection to
    the story's frequency-confirmed bare ornaments (see
    :func:`_story_ornament_tokens`)."""
    from bs4 import BeautifulSoup

    # First pass: plain ``<hr>`` tags via fast regex — bs4 is expensive
    # and many chapters have no text dividers at all.
    html = _HR_RE.sub(_HR_STARS_REPLACEMENT, html)
    # Second pass: text-divider paragraphs. Only parse with bs4 when the
    # chapter has at least one short-ish paragraph that might be a
    # divider, keeping the common case cheap.
    if "<p" not in html.lower():
        return html
    soup = BeautifulSoup(html, "html.parser")
    replaced = False
    for tag in soup.find_all(["p", "div"]):
        text = tag.get_text(" ", strip=True)
        if not text:
            continue
        if not _is_divider_text(text):
            if re.sub(r"\s+", "", text) not in ornament_tokens:
                continue
        new = BeautifulSoup(_HR_STARS_REPLACEMENT, "html.parser")
        tag.replace_with(new)
        replaced = True
    return str(soup) if replaced else html


_CHAPTER_NOTES_ASIDE_CLASS_RE = re.compile(
    r"\bao3-chapter-(?:summary|notes|end-notes)\b"
)


def _chapter_notes_for_format(mode: str, *, supports_collapse: bool) -> str:
    """Resolve the chapter-notes preference for one output format.

    ``collapse`` needs ``<details>`` rendering, which only the HTML
    exporter provides — everywhere else it degrades to ``keep``.
    Unknown values (a hand-edited prefs file) also degrade to ``keep``
    so an export never fails over a display preference.
    """
    if mode not in CHAPTER_NOTES_MODES:
        return CHAPTER_NOTES_KEEP
    if mode == CHAPTER_NOTES_COLLAPSE and not supports_collapse:
        return CHAPTER_NOTES_KEEP
    return mode


def _apply_chapter_notes_mode(html: str, mode: str) -> str:
    """Apply the chapter-notes preference to a chapter's structured
    note asides (``ao3-chapter-summary`` / ``-notes`` / ``-end-notes``).

    ``omit`` drops the asides (in-text footnote links that pointed into
    an end-notes block go dead — the reference marker stays, its target
    doesn't). ``collapse`` wraps each aside's content in a
    ``<details>`` whose ``<summary>`` is the block label, so the notes
    read as one collapsed disclosure instead of inline text; the HTML
    exporter is the only caller that passes it.
    """
    if mode not in (CHAPTER_NOTES_COLLAPSE, CHAPTER_NOTES_OMIT):
        return html
    if "ao3-chapter-" not in html:
        return html
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    changed = False
    for aside in soup.find_all("aside", class_=_CHAPTER_NOTES_ASIDE_CLASS_RE):
        if mode == CHAPTER_NOTES_OMIT:
            aside.decompose()
            changed = True
            continue
        label_tag = aside.find("h4")
        label = label_tag.get_text(strip=True) if label_tag else "Notes"
        if label_tag:
            label_tag.decompose()
        details = soup.new_tag("details")
        summary = soup.new_tag("summary")
        summary.string = label
        details.append(summary)
        for child in list(aside.children):
            details.append(child.extract())
        aside.append(details)
        changed = True
    return str(soup) if changed else html


_HEADING_TAGS = ("h1", "h2", "h3", "h4", "h5", "h6")
_HEADING_PROBE_RE = re.compile(r"<h[1-6][\s>]", re.IGNORECASE)
_BARE_SPAN_PROBE_RE = re.compile(r"<span>", re.IGNORECASE)


def _normalize_chapter_markup(html: str) -> str:
    """Always-on chapter markup normalisation, applied before the
    optional transforms so every site's output shares one shape.

    Two rewrites, one parse:

    * Headings whose visible text is a scene-break divider
      (``oooP1ooo``, ``***``) become ``<hr>``. Authors mark dividers
      up as h3/h4 for the centred styling, but as headings they flood
      a screen reader's heading list with noise — there is no reading
      where a divider is legitimately a heading, so unlike
      ``--hr-as-stars`` this isn't optional. The ``<hr>`` then takes
      the normal divider path (``--hr-as-stars``, TTS pauses).
    * Attribute-less ``<span>`` wrappers are unwrapped. AO3 works
      pasted from Google Docs wrap every paragraph's text in bare
      spans; other sites' chapters are plain ``<p>`` text.
    """
    has_headings = bool(_HEADING_PROBE_RE.search(html))
    has_bare_spans = bool(_BARE_SPAN_PROBE_RE.search(html))
    if not has_headings and not has_bare_spans:
        return html
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    changed = False
    if has_headings:
        for tag in soup.find_all(list(_HEADING_TAGS)):
            text = tag.get_text(" ", strip=True)
            if text and _is_divider_text(text):
                tag.replace_with(soup.new_tag("hr"))
                changed = True
    if has_bare_spans:
        for tag in soup.find_all("span"):
            if not tag.attrs:
                tag.unwrap()
                changed = True
    if not changed:
        return html
    soup.smooth()
    return str(soup)


# Phrases that start an author's note paragraph on FFN (where notes are
# mingled with story text in the #storytext container). Kept conservative
# so we don't strip in-story prose that happens to start with "Note".
#
# Each label is required to be followed by a separator (colon / dash /
# end-of-strong-tag-style boundary) — that's what keeps a story sentence
# starting with the literal word "Disclaimer" or "Quick Note" out of the
# strip set: only the labelled-paragraph form qualifies.
_AN_MARKER_RE = re.compile(
    r"""^\s*
        [\[\(]?\s*                             # optional opening bracket
        (?:
            a\s*/\s*n                          # A/N  A / N
            | a\.\s*n\.?                       # A.N. / A. N.
            | an(?=\s*[:\-—–])                 # "AN" when followed by a separator
            | author[’'`´]?s?\s+note            # Author's Note / Author Note
            | author[’'`´]?s?\s+n\.?            # Author's N. (rare)
            | author[’'`´]?s?\s+comment(?:ary|s)?(?=\s*[:\-—–])  # "Author's Commentary:" / "Author's Comments:"
            | author[’'`´]?s?\s+(?:ramble|rambles|rambling|ramblings)(?=\s*[:\-—–])  # "Author's Rambles:" / "Author's Ramblings:"
            | from\s+the\s+author(?=\s*[:\-—–])  # "From the Author:"
            | disclai?mer(?=\s*[:\-—–])        # "Disclaimer:" — extremely common
                                                # FFN chapter prefix that the
                                                # structural passes used to miss
                                                # because the post-divider para
                                                # was prose, not a Chapter banner.
                                                # Also as it is often misspelt,
                                                # "Disclamer:", which opened every
                                                # chapter of one long story.
            | quick\s+notes?(?=\s*[:\-—–])     # "Quick Note:" / "Quick Notes:"
            | side[\s\-]?notes?(?=\s*[:\-—–])  # "Side Note:" / "Sidenote:"
            | foot[\s\-]?notes?(?=\s*[:\-—–])  # "Footnote:" / "Foot Note:"
            | end[\s\-]?notes?(?=\s*[:\-—–])   # "End Note:" / "Endnote:"
            | (?:                              # Chapter-Note labels — "Post Chapter Note:",
                                                # "Pre Chapter Note:", "End Chapter Note:",
                                                # "Chapter Note:" (with optional
                                                # post/pre/end/start/final/closing prefix
                                                # and optional hyphen). Common FFN style:
                                                # CharmedMilliE, Karry Master, etc. label
                                                # the tail-block "Post Chapter Note:" which
                                                # the bare A/N regex never caught.
                (?:post|pre|end|start|opening|closing|final|ending)
                [\s\-]+
              )?
              chapter[\s\-]+notes?(?=\s*[:\-—–])
            | announcement(?=\s*[:\-—–])       # "Announcement:"
            | p\.?\s*s\.?(?=\s*[:\-—–])        # "P.S.:" / "PS:" / "P. S.:"
            | p\.?\s*p\.?\s*s\.?(?=\s*[:\-—–]) # "P.P.S.:" / "PPS:"
            | edit(?:ed)?(?:\s+\S{1,15})?(?=\s*[:\-—–])   # "Edit:", "EDIT:", "Edited 9/29:"
            | eta(?=\s*[:\-—–])                # "ETA:" (Edited To Add — fanfic convention)
            | update(?=\s*[:\-—–])             # "Update:" — chapter-prefix update notice
            | beta[’'`´]?d?\s+by               # "Beta'd by Name" / "Betaed by"
            | beta(?=\s*[:\-—–])               # "Beta:"
            | warning[s]?(?=\s*[:\-—–])        # "Warning:" / "Warnings:"
            | trigger\s+warning[s]?(?=\s*[:\-—–])  # "Trigger Warning:" / "Trigger Warnings:"
            | summary(?=\s*[:\-—–])            # "Summary:" — AO3-style chapter summary
                                                # (which is a non-narrative author block
                                                # bundled into the body on cross-posts)
            | recap(?=\s*[:\-—–])              # "Recap:" — when present as a labelled
                                                # paragraph (vs. embedded recap prose)
        )
        [\s:\-—–)\]\.]*                        # trailing punctuation
    """,
    re.IGNORECASE | re.VERBOSE,
)


# A paragraph the author types as a redundant chapter title inside the
# story body — sits between the intro-note divider and the first line of
# prose, or between the last line of prose and the outro-note divider.
# We only use it as a *corroborating* signal, never to strip on its own.
_TOP_BANNER_RE = re.compile(
    r"""^\s*
        (?:
            chapter\s+\d+(?:\s*[-–—:.]\s*.{0,80})?   # "Chapter 1" / "Chapter 1 - Title"
            | ch(?:\.|apter)?\s*\d+                  # "Ch 1" / "Ch. 1"
            | prologue | epilogue
            | part\s+\d+
        )\s*[.!]?\s*$
    """,
    re.IGNORECASE | re.VERBOSE,
)
_END_BANNER_RE = re.compile(
    r"""^\s*[-–—\s]*
        (?:
            end\s*(?:of\s+)?(?:chapter|ch\.?|part|story)?
            | fin
            | the\s+end
            | to\s+be\s+continued | to\s+be\s+concluded | tbc
        )
        [-–—\s.!…]*$
    """,
    re.IGNORECASE | re.VERBOSE,
)


# Common-sense structural cutoffs.
#
# A *header* paragraph that names the chapter ("Chapter 1",
# "Chapter One", "Prologue", "Si Vis Pacem - Chapter Three:") is a
# reliable boundary: everything before it is fic-front-matter
# (disclaimers, "I own nothing", author intros). An *end* paragraph
# ("-End", "End of Chapter", "Fin", "TBC") is the mirror: everything
# from it onward is back-matter (rambles, "thanks for reading",
# Patreon plugs, sign-offs).
#
# Both regexes use ``re.search`` (not ``match``) and a length cap so
# a paragraph reading "He turned to chapter five of his book." can't
# masquerade as a banner. ``\d+|<spelled>`` covers FFN's mix of
# digits and word numerals — the user reported "Si Vis Pacem -
# Chapter One:" specifically, which the digit-only ``_TOP_BANNER_RE``
# above missed.
_CHAPTER_HEADER_RE = re.compile(
    r"""\b(?:
        chapter\s+
        (?:
            \d+
            | one | two | three | four | five | six | seven | eight | nine | ten
            | eleven | twelve | thirteen | fourteen | fifteen | sixteen
            | seventeen | eighteen | nineteen | twenty
            | twenty[-\s]?(?:one|two|three|four|five|six|seven|eight|nine)
            | thirty | forty | fifty
        )
        | ch\.?\s*\d+
        | prologue | epilogue
        | part\s+\d+
    )\b""",
    re.IGNORECASE | re.VERBOSE,
)

# Length caps for the standalone-marker check. A real chapter header
# rarely exceeds 100 chars; an end marker is even tighter — usually a
# few characters. The caps keep mid-prose sentences ("the end of his
# patience", "she ran into Chapter House") from triggering a strip.
_CHAPTER_HEADER_MAX_LEN = 100
_END_MARKER_MAX_LEN = 60
# A banner leads with its marker, give or take decoration: "-Chapter
# One:", "* Prologue *", "~ Chapter 5 ~". Prose that happens to mention
# a chapter reaches the marker later in the sentence.
_CHAPTER_HEADER_MAX_MARKER_OFFSET = 4
# Banners are titles, not sentences. "Chapter Twenty-Three: The Long
# Road Home" is six words; a sentence opening "Chapter four had been
# the worst of them, she thought." is ten.
_CHAPTER_HEADER_MAX_WORDS = 8


def _is_chapter_header_paragraph(text: str) -> bool:
    """``True`` when the paragraph's whole text is a chapter banner.

    Corroborating signals, all required: the chapter-header regex
    matches, the match starts the paragraph rather than sitting mid-
    sentence, the text is title-length in words, and it's short enough
    overall to be standalone.

    False positives here strip real prose, so the gate is intentionally
    conservative — and doubly so since the update path re-runs this over
    chapters read back from an existing file. A predicate that matches
    prose doesn't just strip a paragraph once; it strips the next one on
    every subsequent update, walking down the chapter.
    """
    s = (text or "").strip()
    if not s or len(s) > _CHAPTER_HEADER_MAX_LEN:
        return False
    if len(s.split()) > _CHAPTER_HEADER_MAX_WORDS:
        return False
    match = _CHAPTER_HEADER_RE.search(s)
    if match is None:
        return False
    return match.start() <= _CHAPTER_HEADER_MAX_MARKER_OFFSET


# The banner said again, with what happens in the chapter after it,
# is a line, not a paragraph of story. The longest seen is 33 words.
_REPEATED_BANNER_MAX_WORDS = 60

# What ends the part of a chapter line that names the chapter: a colon,
# a long dash, or a hyphen with spaces round it ("Twenty-One" keeps its).
_CHAPTER_LABEL_END_RE = re.compile(r"\s*[:–—]\s*|\s+-\s+")


def _chapter_label(text: str) -> str:
    """The part of a chapter line that names the chapter: what comes
    before its first colon or dash, in lower case, with a closing
    "summary" left off. "Chapter Twenty: The Bridge" and "Chapter
    Twenty Summary: The riders reach..." both give "chapter twenty"."""
    named = _CHAPTER_LABEL_END_RE.split((text or "").strip(), maxsplit=1)[0]
    words = named.lower().split()
    if words and words[-1] == "summary":
        words = words[:-1]
    return " ".join(words)


def _says_the_banner_again(banner_text: str, text: str) -> bool:
    """Whether ``text``, the paragraph right under a chapter's banner,
    is that banner said again with something after it: "Chapter Twenty:
    The riders reach the river and find the bridge gone." or "Chapter
    Twenty Summary: ..." under "Chapter Twenty: The Bridge".

    Some authors head every chapter with its title and then a line
    saying what happens in it. The second is too long to be taken for a
    banner, so it was left at the top of the chapter.

    All of these, or it stays. Its name, up to the first colon or dash,
    is the banner's name word for word, so a character reading a book's
    chapter title aloud, in quotation marks, is not it. That name says
    which chapter it is ("Chapter Three", "Epilogue"): the banner
    "1 - Chapter One" shares only "1" with a line of a numbered list
    that opens "1: ...". The name is followed by a colon or a dash and
    something more, which neither the banner written out twice nor a
    line of story that opens "Chapter Three of my new life" is. And it
    is a line, not a paragraph.
    """
    text = (text or "").strip()
    if _CHAPTER_LABEL_END_RE.search(text) is None:
        return False
    label = _chapter_label(text)
    if not label or label != _chapter_label(banner_text):
        return False
    if _CHAPTER_HEADER_RE.search(label) is None:
        return False
    return _word_count(text) <= _REPEATED_BANNER_MAX_WORDS


def _is_end_marker_paragraph(text: str) -> bool:
    """``True`` when the paragraph's whole text is an end-of-chapter
    marker. Same two-signal logic as the chapter header check, with
    a tighter length cap because outros are usually a few characters
    (``-End``, ``Fin``, ``TBC``). Reuses ``_END_BANNER_RE`` so the
    existing bottom-structural pass and this new one stay in
    lockstep on what counts as an end signal."""
    s = (text or "").strip()
    if not s or len(s) > _END_MARKER_MAX_LEN:
        return False
    return bool(_END_BANNER_RE.match(s))

# Phrases that almost always appear in an author's note and virtually
# never appear in narrative prose. Multi-word where possible — single
# words would misfire (``patron`` shows up in fantasy prose, ``review``
# in board-meeting scenes). Kept lowercase; the checker lowercases the
# candidate text once per block.
_NOTE_KEYWORDS = (
    "patreon",
    "pat re on",          # the Kairomaru-style anti-linkify spelling
    "ko-fi",
    "kofi",
    "please review",
    "please favorite", "please favourite",
    "please follow",
    "leave a review",
    "leave a comment", "drop a comment",
    "review and", "favorite and", "favourite and",
    "thanks for reading", "thank you for reading",
    "hope you enjoyed", "hope you enjoy",
    "next chapter", "next update", "until next",
    "keep reading to find out",
    "let me know what you think",
    "check out my", "check out my profile", "on my profile",
    "subscribe", "subscribers",
    "author's note", "author note", "a/n",  # belt-and-braces: the
    # prefix pass catches these when they *start* the paragraph, this
    # list catches them when they're buried mid-paragraph.
    # Ownership disclaimers — virtually always part of an A/N block,
    # the wording is a near-template across fandom.
    "disclaimer",
    "i do not own", "i don't own", "i own nothing",
    "all rights belong", "rights belong to",
    "credit goes to", "credit to the author",
    # Beta/proofreader credits.
    "beta'd by", "beta-d by", "betaed by",
    "thank you to my beta", "thanks to my beta",
)


# Subset of ``_NOTE_KEYWORDS`` that's so strongly indicative of an
# author's note that the structural pass treats it as a *hard* signal —
# enough to drop a pre-divider all-bold block on its own without
# requiring a Chapter-banner paragraph after the divider. Keep this
# list ruthlessly tight: anything that can plausibly appear in narrative
# prose belongs in the soft list above, not here. (For example
# ``thanks for reading`` is real-prose-plausible — a character
# thanking another in-world; ``patreon`` and ``i do not own`` are not.)
_HARD_NOTE_KEYWORDS = (
    "patreon",
    "pat re on",
    "ko-fi", "kofi",
    "disclaimer",
    "i do not own", "i don't own", "i own nothing",
    "beta'd by", "beta-d by", "betaed by",
    "leave a review",
    "please review",
    "please favorite", "please favourite",
    "author's note", "author note", "a/n",
)


def _block_has_hard_note_keyword(items):
    """Stricter sibling of :func:`_block_has_note_keyword`. Returns True
    when any paragraph contains a phrase from ``_HARD_NOTE_KEYWORDS``.

    Used by the relaxed pre-divider pass: a single all-bold pre-divider
    block with a hard signal is enough to drop the block without the
    usual post-divider banner requirement, because the combination of
    "fully bold" + "patreon/disclaimer/I do not own" is virtually never
    real prose.
    """
    return _narration_holds_any(items, _HARD_NOTE_KEYWORDS)


def _block_has_note_keyword(items):
    """Return True if any paragraph's text in ``items`` (a slice of the
    top_level list produced by ``strip_note_paragraphs``) contains a
    note keyword."""
    return _narration_holds_any(items, _NOTE_KEYWORDS)


def _narration_holds_any(items, phrases) -> bool:
    """Whether any line in ``items`` that is not a line of dialogue
    holds one of ``phrases``.

    A stock phrase spoken by a character is the character speaking,
    not the author: "I subscribe to a bulletin," said by somebody in
    the story, once cost a chapter all of its text. Lines that open
    with a quotation mark are left out of the search, and so are
    comments and scripts, which no reader sees.
    """
    for _kind, node in items:
        for line in _paragraph_lines(node):
            stripped = line.strip()
            if not stripped or stripped[:1] in _OPENING_QUOTES:
                continue
            lower = stripped.lower()
            if any(phrase in lower for phrase in phrases):
                return True
    return False


def _is_fully_bold(tag):
    """True if every visible text node inside ``tag`` has a ``<strong>``
    or ``<b>`` ancestor *within* the tag. Authors who fence their notes
    with dividers almost always bold the entire note for emphasis; real
    prose mixes bold words into plain text, so bare-text presence is a
    strong negative signal.
    """
    bold_names = {"strong", "b"}
    saw_text = False
    for text_node in tag.find_all(string=True):
        s = str(text_node).strip()
        if not s:
            continue
        saw_text = True
        parent = text_node.parent
        has_bold = False
        while parent is not None and parent is not tag:
            if getattr(parent, "name", None) in bold_names:
                has_bold = True
                break
            parent = parent.parent
        if not has_bold:
            return False
    return saw_text


def _block_is_all_bold(items):
    """True if every tag paragraph in ``items`` is fully bold. Bare
    NavigableString items count against (can't be bold)."""
    saw_tag = False
    for kind, node in items:
        if kind != "tag":
            return False
        saw_tag = True
        if not _is_fully_bold(node):
            return False
    return saw_tag


# ── What the note stripper may remove ─────────────────────────────
#
# Every rule in ``strip_note_paragraphs`` removes a span: a labelled
# block, everything above a chapter banner, everything after the last
# divider, everything under an end marker. Each used to judge its span
# by where it sat, and one of them by a single stock phrase, never by
# what was in it. A chapter whose only divider sat under its opening
# notes lost all 5,970 words of its story to a closing "Check out my
# forums", and another lost 6,192 to a character saying "I subscribe
# to".
#
# Measured over 891 cached chapters from nine sites. The rules removed
# 323 spans. Two were the chapters above, with 124 and 116 paragraphs
# that open with a quotation mark. The other 321 held no such
# paragraph at all, and the longest of them was 859 words. In those
# chapters, 13 of the 342 scenes that lie between two dividers hold
# one of the stock phrases ("until next", "hope you enjoy", "next
# chapter"), so a phrase alone says very little.

# A span holding this many lines of dialogue is story, whatever else
# is in it. Two, so that one quoted line in a note (an epigraph, a
# reader's question) does not make story of it.
_STORY_DIALOGUE_LINES = 2
# What a line of dialogue opens with.
_OPENING_QUOTES = "\"“„«‹「『‘'"
# The most words one removal may hold. The longest note measured was
# 859 words.
_NOTE_MAX_WORDS = 1000
# The most words one labelled paragraph or block may hold and still be
# taken for the note its label names. The longest measured was 210. A
# chapter posted as one wall of text that opens "Disclaimer:" is
# several times that.
_LABELLED_BLOCK_MAX_WORDS = 400
# The text after a chapter's last divider is taken for a closing note
# on the strength of one stock phrase in it, which is the weakest
# evidence any pass goes on, so it gets the tightest limits. It may
# hold this many words: the longest closing note measured was 569,
# apart from one AO3 end-notes block of 859, and ``--chapter-notes``
# is the setting for those.
_CLOSING_NOTE_MAX_WORDS = 600
# And it may be this share of its chapter: one part in three. The
# largest closing note measured was 27% of its chapter (thirteen
# numbered notes under a short story). Text after the only divider of
# a chapter with long notes above it is the story, and it is most of
# the chapter.
_CLOSING_NOTE_SHARE = 3
# A removal this small is allowed whatever share of the chapter it is:
# a two-line chapter with a one-line note under it is still a chapter
# with a note.
_NOTE_ALWAYS_SMALL_WORDS = 50

# Characters of scripts written without spaces between words. To
# ``str.split`` a paragraph of Chinese is one word, which would let a
# whole chapter pass for a fifty-word note, so each of these counts as
# a word of its own.
_SPACELESS_SCRIPT_CHARS = (
    "぀-ヿ"                           # kana
    "㐀-䶿一-鿿豈-﫿"  # CJK ideographs
    "฀-๿຀-໿"              # Thai, Lao
    "က-႟ក-៿"              # Myanmar, Khmer
)
_WORD_RE = re.compile(
    f"[{_SPACELESS_SCRIPT_CHARS}]|[^\\s{_SPACELESS_SCRIPT_CHARS}]+"
)
# Tags whose contents are not text a reader sees.
_UNSEEN_TEXT_TAGS = frozenset({"script", "style", "template"})
# Tags that make a block of their own inside another block.
_INNER_BLOCK_TAGS = [
    "p", "div", "blockquote", "center", "li", "pre", "tr",
    "h1", "h2", "h3", "h4", "h5", "h6",
]


# Tags that mark up words inside a line, not a block of their own.
_INLINE_TAGS = frozenset({
    "a", "b", "big", "cite", "code", "em", "font", "i", "s", "small",
    "span", "strike", "strong", "sub", "sup", "tt", "u",
})


def _is_inside_a_line(node, words_after_count: bool = True) -> bool:
    """Whether ``node`` is inline markup with words of the same line
    beside it: a word in italics in the middle of a sentence.

    In a chapter laid out as bare text with line breaks, such a tag is
    a child of the chapter like any paragraph. "It was not <i>the
    end</i>, she told herself" then offers "the end" as a paragraph of
    its own, and the end-marker pass took the rest of the chapter. A
    marker set in bold on a line by itself has line breaks, blocks or
    nothing around it, not words.

    ``words_after_count`` False asks only about words before the tag.
    That is for a chapter banner, which may have its title after it on
    the same line ("<b>Chapter 74</b> – <u>The Title</u>") but opens
    the line it is on.
    """
    if not isinstance(node, Tag) or node.name not in _INLINE_TAGS:
        return False
    sides = [node.previous_siblings]
    if words_after_count:
        sides.append(node.next_siblings)
    for neighbours in sides:
        for neighbour in neighbours:
            if isinstance(neighbour, Tag):
                # A line break or a block ends the line on this side;
                # more inline markup with words in it carries it on.
                if neighbour.name in _INLINE_TAGS and _seen_text(neighbour):
                    return True
                break
            if _seen_text(neighbour):
                return True
    return False


def _word_count(text: str) -> int:
    """How many words ``text`` holds."""
    return len(_WORD_RE.findall(text))


def _seen_text(node) -> str:
    """The text of ``node`` that a reader sees. Nothing for a comment,
    a script or a style sheet, which a plain ``str(node)`` or
    ``get_text`` on the tag itself would hand back as words."""
    if isinstance(node, Tag):
        if node.name in _UNSEEN_TEXT_TAGS:
            return ""
        return node.get_text(" ", strip=True)
    # Comments, doctypes and the like are NavigableString subclasses.
    if type(node) is NavigableString:
        return str(node).strip()
    return ""


def _lines_broken_by_br(node) -> list[str]:
    """The lines of one block, split at its line breaks."""
    if not isinstance(node, Tag):
        return [_seen_text(node)]
    lines = []
    current = []
    for piece in node.descendants:
        if isinstance(piece, Tag):
            if piece.name == "br":
                lines.append("".join(current))
                current = []
            continue
        if type(piece) is NavigableString:
            parent = piece.parent
            if parent is not None and parent.name in _UNSEEN_TEXT_TAGS:
                continue
            current.append(str(piece))
    lines.append("".join(current))
    return lines


def _paragraph_lines(node) -> list[str]:
    """The paragraph-sized pieces of text inside ``node``: the
    innermost blocks it holds, each split at its line breaks. A chapter
    kept as one block of lines, and a wrapper around many paragraphs,
    both come apart into the lines a reader would hear as separate."""
    if not isinstance(node, Tag):
        return [_seen_text(node)]
    if node.name in _UNSEEN_TEXT_TAGS:
        return []
    inner_blocks = node.find_all(_INNER_BLOCK_TAGS)
    innermost = [
        block for block in inner_blocks
        if block.find(_INNER_BLOCK_TAGS) is None
    ]
    lines = []
    for block in innermost or [node]:
        lines.extend(_lines_broken_by_br(block))
    return lines


def _dialogue_line_count(nodes) -> int:
    """How many paragraph-sized lines in ``nodes`` open with a
    quotation mark."""
    count = 0
    for node in nodes:
        for line in _paragraph_lines(node):
            if line.lstrip()[:1] in _OPENING_QUOTES and line.strip():
                count += 1
    return count


def _is_note_sized(span_words: int, words_left_after: int) -> bool:
    """Whether a span is small enough, beside what would be left of its
    chapter, to be an author's note.

    ``words_left_after`` is how much text the chapter would still hold
    with the span gone. No note is longer than :data:`_NOTE_MAX_WORDS`,
    and past :data:`_NOTE_ALWAYS_SMALL_WORDS` it may not be more than
    it leaves behind.

    This is the test for a span nothing vouches for but a label on its
    first line or a model's say-so: a wrapper around a whole chapter,
    a block of lines, a run of paragraphs a model flagged. A span that
    fails is left in the chapter. A note left in costs the reader a few
    lines. Story taken out is gone from the saved book, and nothing
    says so.
    """
    if span_words > _NOTE_MAX_WORDS:
        return False
    if span_words <= _NOTE_ALWAYS_SMALL_WORDS:
        return True
    return span_words <= words_left_after


def strip_note_paragraphs(html: str, structural: bool = True) -> str:
    """Drop paragraph-level author's notes from chapter HTML.

    Three passes, each independent:

    1. **Prefix pass** (conservative): paragraphs whose visible text
       starts with ``A/N``, ``AN:``, ``Author's Note``, etc. Matches
       only when the author explicitly labelled the paragraph.
    2. **Top structural pass**: when the chapter has a scene-break
       divider *and* the paragraph immediately after it is a chapter-
       title banner (``Chapter 1 - Title``, ``Prologue``), treat the
       content before the divider as an author-note preamble. Only
       fires when the pre-divider block also shows a note signal —
       either every paragraph is fully bold, or at least one
       paragraph contains a note keyword (``patreon``, ``thanks for
       reading``, ``leave a review``, etc.). Two-signal gate keeps
       innocent openings (a fic that starts with a flashback ``<hr>``)
       intact.
    3. **Bottom structural pass**: when the last scene-break divider
       is followed by at least one paragraph *and* that trailing
       block contains a note keyword, drop the divider and everything
       after it. Also pulls in a preceding ``-End Chapter-`` style
       banner so the visible chapter doesn't end on one. Keyword-only
       gate because outros rarely have a banner analogous to the
       top's ``Chapter N`` signal.

    Chapters without any divider go through unchanged.

    Whatever a pass decides, the span it would remove is then looked
    at for what it holds (see the constants above
    :func:`_word_count`): a span with lines of dialogue in it is story,
    a span over :data:`_NOTE_MAX_WORDS` is too long to be a note, and
    text after the last divider that is more than a third of the
    chapter is the chapter. Such a span stays, and the debug log says
    which and why.

    ``structural`` False runs the prefix pass alone. That is for a
    chapter read back from a saved file. The other passes judge by
    position, and they are only right about a chapter as it was
    downloaded: once the real banner has gone, the next line that
    reads like one (a character reading out "Chapter One: ...") is
    taken for it, and each update took another piece of the story.
    """
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")

    def _words_in_chapter() -> int:
        """How many words the chapter holds at this moment, with
        everything removed so far left out."""
        return sum(_word_count(_seen_text(child)) for child in soup.children)

    def _refused(span_words: int, where: str, why: str) -> None:
        """Put on record that a span was left in, so "why is that note
        still in my book" has an answer in the log."""
        logger.debug(
            "Note stripping left %d words %s in place: %s "
            "(the chapter has %d).",
            span_words, where, why, _words_in_chapter(),
        )

    # Pass 1: prefix-based stripping (safe, label-only).
    for tag in soup.find_all(["p", "div", "blockquote"]):
        text = _seen_text(tag)
        if not text:
            continue
        if not _AN_MARKER_RE.match(text):
            continue
        where = "in a block that opens with a note's label"
        block_words = _word_count(text)
        if block_words > _LABELLED_BLOCK_MAX_WORDS:
            _refused(block_words, where, "too long to be one note")
            continue
        one_paragraph = (
            tag.name == "p"
            and tag.find("br") is None
            and tag.find(_INNER_BLOCK_TAGS) is None
        )
        if not one_paragraph:
            # A block that holds other blocks, or lines of its own, is
            # labelled only as far as its first line. It may be a
            # wrapper around the whole chapter, or a chapter kept in
            # one block with line breaks. When it stays, a labelled
            # paragraph inside it is still reached on its own, later
            # in this loop.
            if _dialogue_line_count([tag]) >= _STORY_DIALOGUE_LINES:
                _refused(block_words, where, "it holds lines of dialogue")
                continue
            words_left_after = _words_in_chapter() - block_words
            if not _is_note_sized(block_words, words_left_after):
                _refused(block_words, where, "it is most of the chapter")
                continue
        tag.decompose()

    if not structural:
        return str(soup)

    # Build a top-level view for the structural passes so we can index
    # into dividers without re-scanning after deletions.
    top_level = []
    for ch in list(soup.children):
        if isinstance(ch, NavigableString):
            if ch.strip():
                top_level.append(("text", ch))
            continue
        if isinstance(ch, Tag):
            top_level.append(("tag", ch))

    def _item_is_divider(item):
        kind, node = item
        if kind == "tag" and node.name == "hr":
            return True
        if kind == "tag":
            text = node.get_text(" ", strip=True)
            if text and _is_divider_text(text):
                return True
        return False

    divider_indexes = [i for i, it in enumerate(top_level) if _item_is_divider(it)]

    # Nodes the passes below have already removed, by identity. A span
    # can reach back over them. They must not be counted again, and a
    # stock phrase in one of them is not a signal about what is left.
    dropped: set[int] = set()

    def _drop(item):
        kind, node = item
        dropped.add(id(node))
        if kind == "tag":
            node.decompose()
        else:
            node.extract()

    def _still_there(items) -> list:
        """``items`` without the ones already removed."""
        return [item for item in items if id(item[1]) not in dropped]

    def _may_remove(items, where: str, closing_note: bool = False) -> bool:
        """Whether what is left of ``items`` may be removed as a note.
        ``where`` names the span for the log when it may not.

        ``closing_note`` is for the one pass with nothing but a stock
        phrase to go on: its span must also be shorter, and the
        smaller part of the chapter by a wide margin.
        """
        nodes = [node for _kind, node in _still_there(items)]
        span_words = sum(_word_count(_seen_text(node)) for node in nodes)
        if span_words > _NOTE_MAX_WORDS:
            _refused(span_words, where, "more words than a note holds")
            return False
        if _dialogue_line_count(nodes) >= _STORY_DIALOGUE_LINES:
            _refused(span_words, where, "it holds lines of dialogue")
            return False
        if closing_note and span_words > _CLOSING_NOTE_MAX_WORDS:
            _refused(span_words, where, "more words than a closing note holds")
            return False
        if closing_note and span_words > _NOTE_ALWAYS_SMALL_WORDS:
            if span_words * _CLOSING_NOTE_SHARE > _words_in_chapter():
                _refused(
                    span_words, where,
                    "it is more than a third of the chapter",
                )
                return False
        return True

    top_drop_end = -1  # last index the top pass consumed (-1 = untouched)

    # Pass 2-pre (head): chapter-banner cutoff. If the chapter has a
    # standalone "Chapter N" / "Chapter Three" / "Prologue" header
    # paragraph in its top half, everything before and including
    # that header is fic-front-matter (disclaimers, "I own nothing",
    # author intros). Strip it. Two-signal gate: header-regex match
    # AND positional (top half), so a flashback titled "Chapter Five"
    # mid-prose can't trigger a chapter-gutting strip.
    n_top = len(top_level)
    if n_top >= 4:
        head_limit = n_top // 2
        for i, item in enumerate(top_level[:head_limit]):
            kind, node = item
            if kind != "tag":
                continue
            text = node.get_text(" ", strip=True)
            if (
                text
                and _is_chapter_header_paragraph(text)
                and not _is_inside_a_line(node, words_after_count=False)
            ):
                front_matter = top_level[: i + 1]
                # With story above it, this is not the chapter's
                # banner. It is a line of the story that reads like
                # one (a book's "Chapter One: ..." read out, a "Part
                # 2" heading inside the chapter). Any banner further
                # down has more story above it still, so the search
                # ends here.
                if not _may_remove(front_matter, "above a chapter banner"):
                    break
                for it in front_matter:
                    _drop(it)
                top_drop_end = i
                # The banner said again on the next line goes with it.
                if i + 1 < n_top:
                    next_kind, next_node = top_level[i + 1]
                    if (
                        next_kind == "tag"
                        and next_node.name in ("p", "div")
                        and next_node.find(_INNER_BLOCK_TAGS) is None
                        and next_node.find("br") is None
                        and _says_the_banner_again(
                            text, next_node.get_text(" ", strip=True),
                        )
                    ):
                        _drop(top_level[i + 1])
                        top_drop_end = i + 1
                break

    # Pass 2a: top structural — divider + Chapter banner + note signal.
    if divider_indexes:
        first = divider_indexes[0]
        banner_idx = None
        if first + 1 < len(top_level):
            kind, node = top_level[first + 1]
            if (
                kind == "tag"
                and id(node) not in dropped
                and not _is_inside_a_line(node, words_after_count=False)
            ):
                banner_text = node.get_text(" ", strip=True)
                if banner_text and _TOP_BANNER_RE.match(banner_text):
                    banner_idx = first + 1

        if banner_idx is not None:
            pre = _still_there(top_level[:first])
            if pre and (
                _block_is_all_bold(pre) or _block_has_note_keyword(pre)
            ) and _may_remove(
                top_level[: banner_idx + 1], "above the first divider",
            ):
                for item in top_level[: banner_idx + 1]:
                    _drop(item)
                top_drop_end = banner_idx

    # Pass 2b: top structural relaxed — divider + small all-bold pre-
    # block + hard note keyword, with no banner requirement after the
    # divider. Triggered by FFN's overwhelmingly common "<p><strong>
    # Disclaimer: I don't own X</strong></p><hr>story prose" shape,
    # which the banner-gated pass refuses because the post-divider
    # paragraph is plain story content, not a "Chapter N" line. Three
    # corroborating signals (≤3-paragraph pre-block + fully bold +
    # hard keyword) keep this from misfiring on a dramatic bold line
    # before a flashback divider.
    if divider_indexes and top_drop_end < 0:
        first = divider_indexes[0]
        pre = top_level[:first]
        # The cap stops us from swallowing several paragraphs of
        # story prose if a dramatic narrative beat happens to be
        # bolded — real disclaimers are 1–2 paragraphs at most.
        _MAX_PRE_DIVIDER_PARAGRAPHS = 3
        if (
            pre
            and len(pre) <= _MAX_PRE_DIVIDER_PARAGRAPHS
            and _block_is_all_bold(pre)
            and _block_has_hard_note_keyword(pre)
            # Three paragraphs can still be a first scene: a bold block
            # of lines that opens "Disclaimer:" and carries on into
            # the story.
            and _may_remove(top_level[: first + 1], "above the first divider")
        ):
            # Drop the pre-block and the divider itself so the chapter
            # opens cleanly on the first prose paragraph.
            for item in top_level[: first + 1]:
                _drop(item)
            top_drop_end = first

    # Pass 3: bottom structural — needs divider + post-block note keyword.
    if divider_indexes:
        last = divider_indexes[-1]
        # Skip if the top pass already consumed (or overlaps) this divider.
        if last > top_drop_end:
            post = _still_there(top_level[last + 1:])
            if post and _block_has_note_keyword(post):
                outro_start = last
                if last - 1 > top_drop_end:
                    kind, node = top_level[last - 1]
                    if kind == "tag" and not _is_inside_a_line(node):
                        banner_text = node.get_text(" ", strip=True)
                        if banner_text and _END_BANNER_RE.match(banner_text):
                            outro_start = last - 1
                outro = top_level[outro_start:]
                # "After the last divider" is the end of the chapter
                # only when the chapter has a divider near its end.
                # When its last divider is the one under the opening
                # notes, or the one before the final scene, what
                # follows is story, and a stock phrase in it (a closing
                # line with no divider of its own, or a line of
                # dialogue) is no reason to take it.
                if _may_remove(
                    outro, "after the last divider", closing_note=True,
                ):
                    for item in outro:
                        _drop(item)

    # Pass 4 (tail): end-marker cutoff. If the chapter has a
    # standalone "-End" / "Fin" / "TBC" paragraph past the first
    # 25%, everything from there onward is back-matter — outro
    # rambles, "thanks for reading", Patreon plugs, sign-offs.
    # Two-signal gate: end-marker regex match AND positional
    # (past the first quarter), so a sentence like "the end of an
    # era" near the start can't trigger.
    #
    # Forward walk so the *first* marker past the floor wins: the
    # marker is a structural separator the author placed before
    # their A/N, and the A/N itself can contain phrases the regex
    # would also match (e.g. "to be continued in the sequel").
    # Cutting at the first match keeps the entire post-marker A/N
    # block in the strip.
    #
    # 25% (vs. the chapter-header rule's 50%) because end markers
    # appear naturally in the trailing region of any chapter while
    # chapter headers MUST be near the top to be banners — looser
    # gate is safe for the tail, would over-fire on a leading
    # flashback labelled "Chapter Five".
    if n_top >= 4:
        bottom_floor = max(1, n_top // 4)
        for i in range(bottom_floor, n_top):
            kind, node = top_level[i]
            if kind != "tag":
                continue
            # Skip nodes already dropped by an earlier pass.
            if not getattr(node, "name", None):
                continue
            text = node.get_text(" ", strip=True)
            if (
                text
                and _is_end_marker_paragraph(text)
                and not _is_inside_a_line(node)
            ):
                back_matter = top_level[i:]
                # With story under it, this is an ending inside the
                # story (a tale told within the chapter closing on
                # "The End."). The chapter's own end marker, if it
                # has one, is further down: keep looking.
                if not _may_remove(back_matter, "under an end marker"):
                    continue
                for it in back_matter:
                    _drop(it)
                break

    return str(soup)


def _node_is_divider(node) -> bool:
    """True if ``node`` is a scene-break divider: an ``<hr>`` or a tag
    whose visible text is purely divider punctuation (``* * *``)."""
    if not isinstance(node, Tag):
        return False
    if node.name == "hr":
        return True
    text = node.get_text(" ", strip=True)
    return bool(text) and _is_divider_text(text)


def _drop_orphan_edge_dividers(html: str) -> str:
    """Drop scene-break dividers stranded at a chapter's first or last
    position.

    Note-stripping can leave a divider with nothing on one side of it —
    the ``<hr>`` that separated a top-of-chapter author's note from the
    story survives after the note paragraphs are removed, so the chapter
    opens on a lone ``* * *``. A divider bordering the edge separates
    nothing; drop it, along with any empty paragraphs sitting between it
    and the edge. Interior dividers, which still sit between two blocks
    of content, are left untouched.
    """
    soup = BeautifulSoup(html, "html.parser")

    def _is_empty_chrome(node) -> bool:
        # A tag carrying neither text nor an embedded image/line-break is
        # layout chrome (a stray <p></p>) and skippable at the edge.
        return (
            isinstance(node, Tag)
            and node.name != "hr"
            and not node.get_text(strip=True)
            and node.find(["img", "br"]) is None
        )

    def _trim_edge(from_end: bool) -> None:
        # Re-scan after each removal so the tree stays authoritative;
        # a NavigableString can't be decomposed, but it also can't be a
        # divider or empty chrome, so a text node at the edge stops the
        # trim (it's real content).
        while True:
            content = [
                n for n in soup.children
                if isinstance(n, Tag)
                or (isinstance(n, NavigableString) and n.strip())
            ]
            if not content:
                return
            edge = content[-1] if from_end else content[0]
            if _is_empty_chrome(edge) or _node_is_divider(edge):
                edge.decompose()
                continue
            return

    _trim_edge(from_end=False)
    _trim_edge(from_end=True)
    return str(soup)


# ── LLM author's-note backstop (HTML pipeline) ────────────────────


# Threshold above which the LLM's flag set looks like a hallucination
# rather than an honest A/N pass — most chapters are >80% prose, so a
# classifier saying "drop more than two-fifths of this chapter" is
# almost always wrong about a chunk of it.
_LLM_AN_RUNAWAY_THRESHOLD = 0.40

# Re-classify cap during the verification round. Anything that survives
# this stricter pass is what we actually drop. Tighter than the first
# pass because the verification prompt asks for high confidence only.
_LLM_AN_VERIFY_THRESHOLD = 0.40

# Hard ceiling on the post-verification flag rate. The verification
# round normally trims a runaway first pass back to a sensible subset,
# but on rare inputs the model agrees with its own hallucination and
# returns the same flag set on both passes — a 95-paragraph chapter
# came back 95/95 true on every round during the diagnostic that
# produced this guard. When verification keeps more than this fraction
# of the chapter we treat the LLM as having failed entirely on this
# chapter and fall through to regex-only A/N stripping. Set higher
# than the first-pass runaway threshold because verification has
# already seen the suspect set once; if it still wants to drop more
# than this much, it isn't a verification round, it's a second
# rubber-stamp. Defense in depth on top of the per-batch chunking in
# ``classify_authors_notes_via_llm``.
_LLM_AN_VERIFY_KEEP_CEILING = 0.85

# Don't bother classifying chapters with too few paragraphs — there's
# nothing for a backstop to catch and the round-trip is pure latency.
_LLM_AN_MIN_PARAGRAPHS = 4


def _llm_an_cache_path(site_name: str, story_id) -> Path | None:
    """Return the on-disk cache file for LLM A/N classifications, or
    None if the cache directory can't be created."""
    try:
        from .scraper import _default_cache_dir
    except ImportError:  # pragma: no cover — defensive
        return None
    try:
        base = _default_cache_dir() / "llm_an"
        base.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", str(story_id))
    return base / f"{site_name}_{safe_id}.json"


def _llm_an_cache_key(paragraphs: list[str], llm_config: dict) -> str:
    """Stable cache key for a chapter's paragraph list under a given LLM
    config. Hashes the joined text plus the provider, endpoint, and model
    so that switching any of those forces a re-classify rather than
    serving a stale entry from a different backend."""
    import hashlib

    h = hashlib.sha1(usedforsecurity=False)
    for p in paragraphs:
        h.update(p.encode("utf-8", errors="replace"))
        h.update(b"\x1e")  # record separator so neighbouring paras don't blur
    h.update(b"\x1d")
    h.update((llm_config.get("provider") or "").encode("utf-8", errors="replace"))
    h.update(b"\x1d")
    h.update((llm_config.get("endpoint") or "").encode("utf-8", errors="replace"))
    h.update(b"\x1d")
    h.update((llm_config.get("model") or "").encode("utf-8", errors="replace"))
    return h.hexdigest()


def _llm_an_load_cache(path: Path | None) -> dict:
    """Read a story's cached LLM A/N classifications. A file that is
    missing, unreadable, or not the JSON object it should be counts as
    an empty cache: the chapters are simply classified again."""
    if path is None or not path.exists():
        return {}
    try:
        import json
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


# The field a cached classification keeps its paragraph numbers under.
_LLM_AN_CACHE_FLAGS_FIELD = "flags"


def _llm_an_cached_flags(entry) -> set[int] | None:
    """The flagged paragraphs a cache entry records, or None when the
    entry is missing or cannot be trusted, and the chapter has to be
    classified again.

    Entries are written as ``{"flags": [...]}``. Older versions wrote
    the bare list, and wrote an empty one both when the model found no
    notes and when the request had failed: an account that had run out
    of credit was stored as "no notes" for every chapter of the book.
    The two cannot be told apart afterwards, so an old empty list is
    not trusted. The chapter is asked about once more and stored in
    the new form. An old list with flags in it can only have come from
    a real answer, so it is kept.
    """
    if isinstance(entry, dict):
        stored = entry.get(_LLM_AN_CACHE_FLAGS_FIELD)
        if not isinstance(stored, list):
            return None
    elif isinstance(entry, list) and entry:
        stored = entry
    else:
        return None
    return {
        index for index in stored
        if isinstance(index, int) and not isinstance(index, bool)
    }


def _llm_an_cache_entry(flagged: set[int]) -> dict:
    """The cache entry for a chapter the model answered for in full."""
    return {_LLM_AN_CACHE_FLAGS_FIELD: sorted(flagged)}


def _llm_an_save_cache(path: Path | None, data: dict) -> None:
    """Persist the LLM A/N classifier cache atomically.

    Why atomic: ``_llm_an_load_cache`` consults this on every export and
    swallows any ``ValueError`` from a half-written file by returning
    ``{}`` — silently throwing away every previously cached
    classification. The temp+fsync+rename pattern via
    :func:`~ficary.atomic.atomic_write_text` guarantees old-or-new on
    disk, never partial.
    """
    if path is None:
        return
    try:
        import json
        from .atomic import atomic_write_text
        atomic_write_text(path, json.dumps(data, separators=(",", ":")))
    except OSError:
        pass


_LLM_AN_VERIFY_PROMPT = (
    "You are an editor preparing fanfiction for clean reading. The "
    "user wants the actual story text, not author commentary. Earlier "
    "you flagged the paragraphs below as author's notes — but the "
    "flag rate was high enough that we want a second look before "
    "dropping that much content. Re-classify each numbered paragraph "
    "with HIGH CONFIDENCE only: mark `true` only if the paragraph "
    "is unambiguously author commentary (disclaimer / Patreon plug / "
    "thanks for reviews / update schedule / response to reader / "
    "translator note). When in doubt, mark `false` and let the "
    "paragraph stay in the story. Respond with ONLY a JSON object "
    'whose keys are paragraph numbers (as strings) and values are '
    'booleans. Example: {"1": true, "2": false}.'
)


def _llm_an_verify(
    paragraphs: list[str],
    flagged: set[int],
    *,
    llm_config: dict,
) -> set[int]:
    """Send the flagged subset back to the LLM with a stricter prompt.

    Used when the first-pass flag rate exceeds
    ``_LLM_AN_RUNAWAY_THRESHOLD`` — rather than discarding every flag
    on the assumption that the model misread the chapter, we ask it
    to re-decide on just the suspect paragraphs with explicit
    "high confidence only" instructions. The intersection wins:
    a paragraph has to fail both passes to be dropped.

    Falls back to ``set()`` (i.e., drop nothing) on any transport or
    parse failure, mirroring the regex-only behaviour that's the
    contract for a misconfigured backend.
    """
    if not flagged or not llm_config:
        return set()
    from . import attribution

    subset_indices = sorted(flagged)
    subset = [paragraphs[i] for i in subset_indices]

    # Re-use the existing classifier infrastructure for the round-trip
    # but with the stricter system prompt. The classifier accepts a
    # custom system prompt via the prompt_override hook so we don't
    # have to duplicate the JSON-parse / endpoint plumbing.
    second_flagged = attribution.classify_authors_notes_via_llm(
        subset,
        llm_config=llm_config,
        system_prompt_override=_LLM_AN_VERIFY_PROMPT,
    )
    # Map second-pass indices (which are 0-based on ``subset``) back
    # onto the original chapter-paragraph indices.
    return {subset_indices[i] for i in second_flagged}


def strip_an_via_llm(
    html: str,
    *,
    llm_config: dict | None,
    note_check=None,
    site_name: str | None = None,
    story_id=None,
    chapter_number: int | None = None,
    progress: Callable[[str], None] | None = None,
) -> str:
    """Drop paragraph-level author's notes the regex pass missed.

    Runs after :func:`strip_note_paragraphs` so the cheap regex catches
    the easy 80% (explicit ``A/N:`` labels, structural pre/post-divider
    blocks) without burning LLM tokens. The LLM picks up the disguised
    cases — outros without keyword hits, mid-chapter shout-outs, the
    author posting a "edit: thanks for the corrections!" without any
    of the structural cues we look for.

    Behaviour:

    * No-op when ``llm_config`` is None or empty.
    * No-op for chapters with fewer than ``_LLM_AN_MIN_PARAGRAPHS``
      top-level paragraphs.
    * Two-round verification when the first pass flags more than
      ``_LLM_AN_RUNAWAY_THRESHOLD`` of the chapter — the second
      round uses a stricter "high confidence only" prompt and only
      paragraphs surviving both rounds get dropped. This is the
      "extra verification before declaring the chapter worthless"
      gate.
    * Per-story disk cache keyed by chapter content hash + model
      name. Re-exporting the same story doesn't re-spend tokens on
      unchanged chapters; bumping the model invalidates the cache
      naturally since the model name is part of the key.

    * Only an answer that covers the whole chapter is saved to that
      cache. A chapter the model answered for in part has the notes it
      did find removed, and is asked about again next time.

    A request that fails outright raises one of the ``attribution``
    LLM errors (unreachable, timed out, rejected, or nothing usable
    in the reply) instead of returning the chapter untouched. That
    used to be reported as "no A/N paragraphs found" and saved, so the
    chapter was never checked again. The chapter loop
    (:func:`_prepare_chapter_html_with_llm_fallback`) catches them and
    carries on with the regex result: the LLM stays an addition to the
    regex pass, never a requirement.

    ``note_check`` is the book's running tally
    (:class:`~ficary.attribution.NoteCheckRun`), told here how each
    chapter the model did answer for turned out.
    """
    if not html or not llm_config:
        return html
    provider = llm_config.get("provider", "")
    model = llm_config.get("model", "")
    if not provider or not model:
        return html

    soup = BeautifulSoup(html, "html.parser")
    paragraph_tags: list = []
    paragraph_texts: list[str] = []
    for ch in list(soup.children):
        if not isinstance(ch, Tag):
            continue
        if ch.name not in {"p", "blockquote", "div"}:
            continue
        text = ch.get_text(" ", strip=True)
        if not text:
            continue
        paragraph_tags.append(ch)
        paragraph_texts.append(text)

    if len(paragraph_texts) < _LLM_AN_MIN_PARAGRAPHS:
        return html

    cache_path = (
        _llm_an_cache_path(site_name, story_id)
        if site_name and story_id is not None
        else None
    )
    cache = _llm_an_load_cache(cache_path)
    cache_key = _llm_an_cache_key(paragraph_texts, llm_config)
    chapter_label = (
        f"chapter {chapter_number}" if chapter_number is not None else "chapter"
    )

    cached_flags = _llm_an_cached_flags(cache.get(cache_key))
    flagged: set[int]
    # Track whether we already emitted a verification-round summary.
    # The verification message ("kept N/M flags" / "dropped every
    # flag") IS the outcome line for that path, so we don't follow
    # it with a redundant "stripped X paragraphs" message below.
    outcome_already_logged = False
    # Set when part of the chapter went unanswered. What did come back
    # is still used for this export, but it is not saved.
    incomplete = None

    if cached_flags is not None:
        flagged = cached_flags
        _emit(progress, f"  [AI notes] {chapter_label}: cache hit")
    else:
        from . import attribution
        suffix = ""
        timeout_s = attribution._llm_request_timeout_s()
        suffix += f" (timeout {timeout_s}s"
        if provider == "ollama":
            endpoint = attribution._llm_normalize_endpoint(
                provider, llm_config.get("endpoint"),
            )
            runtime = attribution._llm_ollama_runtime(endpoint, model)
            if runtime:
                suffix += f", {runtime}"
        suffix += ")"
        _emit(
            progress,
            f"  [AI notes] {chapter_label}: classifying via {provider}/{model}{suffix}",
        )
        try:
            first = attribution.classify_authors_notes_via_llm(
                paragraph_texts, llm_config=llm_config,
            )
        except attribution.LLMIncompleteAnswer as exc:
            if not exc.answered_batches:
                # Nothing usable came back for any of it. The chapter
                # loop handles that like any other failed chapter.
                raise
            first = exc.flagged
            incomplete = exc
            _emit(
                progress,
                f"  [AI notes] {chapter_label}: part of this chapter could "
                f"not be checked ({exc.reason}); the result is not saved, "
                "so it is checked again next time",
            )
        # Runaway guard: too many flags on a single chapter is the
        # classifier's failure mode (occasional models read a long
        # chapter as one giant author's note when the opening
        # paragraph is unusually meta). Verify before acting.
        ratio = len(first) / len(paragraph_texts) if paragraph_texts else 0.0
        if first and ratio > _LLM_AN_RUNAWAY_THRESHOLD:
            _emit(
                progress,
                f"  [AI notes] {chapter_label}: first pass flagged "
                f"{len(first)}/{len(paragraph_texts)} paragraphs "
                f"({ratio:.0%}); running verification round",
            )
            verification_unreadable = False
            try:
                flagged = _llm_an_verify(
                    paragraph_texts, first, llm_config=llm_config,
                )
            except attribution.LLMIncompleteAnswer as exc:
                # The second look did not come back whole, so the
                # first pass's suspiciously large set of flags stays
                # unconfirmed, and unconfirmed paragraphs stay in the
                # story.
                flagged = set()
                incomplete = incomplete or exc
                verification_unreadable = True
                _emit(
                    progress,
                    f"  [AI notes] {chapter_label}: verification round "
                    f"could not be read ({exc.reason}); keeping chapter "
                    "intact, and the result is not saved",
                )
            keep_ratio = (
                len(flagged) / len(paragraph_texts)
                if paragraph_texts else 0.0
            )
            if verification_unreadable:
                pass  # said above
            elif flagged and keep_ratio > _LLM_AN_VERIFY_KEEP_CEILING:
                _emit(
                    progress,
                    f"  [AI notes] {chapter_label}: verification kept "
                    f"{len(flagged)}/{len(paragraph_texts)} flag(s) "
                    f"({keep_ratio:.0%}); rejecting as runaway, "
                    "falling back to regex",
                )
                flagged = set()
            elif not flagged:
                _emit(
                    progress,
                    f"  [AI notes] {chapter_label}: verification dropped "
                    "every flag — keeping chapter intact",
                )
            else:
                _emit(
                    progress,
                    f"  [AI notes] {chapter_label}: verification kept "
                    f"{len(flagged)}/{len(first)} flag(s)",
                )
            outcome_already_logged = True
        else:
            flagged = first
        # Only an answer that covers the whole chapter is remembered.
        if incomplete is None:
            cache[cache_key] = _llm_an_cache_entry(flagged)
            _llm_an_save_cache(cache_path, cache)

    # For every model: a line that moves the story on in time is story,
    # and so is what was flagged along with it. Done to the flags as
    # they come out of the cache too, so a chapter a model was already
    # asked about is put right without asking again. See
    # ``attribution.drop_an_flag_runs_on_time_skips``.
    if flagged:
        from . import attribution
        before = len(flagged)
        flagged = attribution.drop_an_flag_runs_on_time_skips(
            flagged, paragraph_texts,
        )
        if len(flagged) < before:
            _emit(
                progress,
                f"  [AI notes] {chapter_label}: left "
                f"{before - len(flagged)} flagged paragraph(s) in place "
                "around a line that moves the story on in time",
            )

    # Boundary-only constraint for providers whose A/N classifier we
    # don't trust mid-chapter (currently Ollama). Drops any LLM flag
    # outside the head/tail windows BEFORE expand_an_block runs, so
    # the expansion sweep can't anchor on a hallucinated mid-chapter
    # flag. See ``attribution.constrain_an_to_boundaries``.
    if flagged:
        from . import attribution
        if attribution.should_constrain_an_to_boundaries(provider):
            # The same providers are not trusted on lines of dialogue:
            # a character speaking is what they most often take for
            # the author. See ``attribution.drop_an_flags_on_dialogue``.
            before = len(flagged)
            flagged = attribution.drop_an_flags_on_dialogue(
                flagged, paragraph_texts,
            )
            if len(flagged) < before:
                _emit(
                    progress,
                    f"  [AI notes] {chapter_label}: dropped "
                    f"{before - len(flagged)} AI flag(s) on lines of "
                    f"dialogue ({provider} boundary-only mode)",
                )
            before = len(flagged)
            flagged = attribution.constrain_an_to_boundaries(
                flagged, len(paragraph_texts),
            )
            if len(flagged) < before:
                _emit(
                    progress,
                    f"  [AI notes] {chapter_label}: dropped "
                    f"{before - len(flagged)} mid-chapter AI flag(s) "
                    f"({provider} boundary-only mode)",
                )

    # Block expansion: the LLM picks individual paragraphs but A/Ns
    # come in contiguous runs at chapter head/tail, so any flagged
    # paragraph in those regions anchors a sweep of its neighbours.
    # Not made over lines of dialogue, nor past what a note holds, so
    # a few wrong flags cannot take a scene with them. See
    # ``attribution.expand_an_block`` for the gates.
    if flagged:
        from . import attribution
        before = len(flagged)
        flagged = attribution.expand_an_block(
            flagged, len(paragraph_texts), paragraph_texts,
        )
        if len(flagged) > before:
            _emit(
                progress,
                f"  [AI notes] {chapter_label}: expanded "
                f"{before} AI flag(s) into {len(flagged)} "
                "paragraph(s) covering the head/tail A/N block",
            )

    # Always emit the outcome so the user sees what the LLM actually
    # decided per chapter — the bare "classifying via …" line leaves
    # them wondering whether anything got stripped or the call was a
    # no-op. Skip when the verification path already said it.
    if not outcome_already_logged:
        if flagged:
            _emit(
                progress,
                f"  [AI notes] {chapter_label}: stripped "
                f"{len(flagged)}/{len(paragraph_texts)} paragraph(s) "
                "as A/N",
            )
        elif incomplete is None:
            # Not said for a chapter only partly checked: "none found"
            # would claim more than is known.
            _emit(
                progress,
                f"  [AI notes] {chapter_label}: no A/N paragraphs found",
            )

    if note_check is not None:
        if incomplete is None:
            note_check.chapter_checked(removed=len(flagged))
        else:
            note_check.chapter_partly_checked(incomplete)

    if not flagged:
        return html

    # Drop in original order using the captured tag references.
    for idx in sorted(flagged):
        if 0 <= idx < len(paragraph_tags):
            paragraph_tags[idx].decompose()

    return str(soup)


# Obsolete/presentational elements → EPUB3-safe replacements. EPUB3's
# content model rejects the pre-HTML5 tags scraped fanfic is full of;
# epubcheck flags each as RSC-005. We convert (never delete the text
# node inside) so author formatting survives as a styleable class.
_XHTML_TAG_MAP = {
    "center": ("div", "center"),
    "font": ("span", None),
    "strike": ("span", "strike"),
    "s": ("span", "strike"),
    "big": ("span", "big"),
    "tt": ("span", "mono"),
    "u": ("span", "underline"),
}

# Presentational attributes epubcheck rejects on any element. ``align``
# is special-cased into a class; the rest are dropped outright.
_XHTML_ATTR_DROP = frozenset({
    "size", "noshade", "width", "height", "border", "bgcolor",
    "valign", "color", "face", "cellpadding", "cellspacing", "nowrap",
})

# CSS backing the converted classes — appended to the stylesheet so the
# visual result matches the original presentational markup.
_XHTML_SANITIZE_CSS = (
    b".strike{text-decoration:line-through}"
    b".underline{text-decoration:underline}"
    b".mono{font-family:monospace}"
    b".big{font-size:larger}"
)


_BARE_AMP_RE = re.compile(
    r"&(?![A-Za-z][A-Za-z0-9]*;|#\d+;|#[Xx][0-9A-Fa-f]+;)"
)

# Elements whose content is code, not the author's text. A <script> made
# the chapter "scripted" (epubcheck OPF-014), and some readers run it.
_XHTML_CODE_ELEMENTS = ("script", "noscript")

# Link addresses that lead somewhere from inside an EPUB: the web and mail.
_OUTSIDE_ADDRESS_RE = re.compile(r"(?:https?|mailto):", re.IGNORECASE)

# Attributes that only mean something on a link with an address.
_LINK_ONLY_ATTRS = ("rel", "target", "hreflang", "type", "download", "ping", "referrerpolicy")


def _tidy_links_and_ids(soup) -> None:
    """The markup epubcheck rejects that scraped chapters carry with links,
    ids and code. Each made the whole EPUB invalid, and Amazon's Send to
    Kindle refuses invalid EPUBs. The author's text is kept every time.

    * ``<script>``/``<noscript>`` and ``on...`` attributes go: code, not
      text.
    * A link with no address: a Word bookmark (``<a name="_GoBack"
      rel="nofollow">``, in anything written in Word and pasted into AO3)
      or an old named anchor. Its name becomes an id when a link in the
      chapter points at it, and it goes when it is empty and nothing
      does; one with text keeps the text.
    * A link to ``#something`` that is not in the chapter keeps its text
      and loses the link: each chapter is its own file, so the target
      (an end note, say) is not there. So does a link relative to the
      story's site, or a ``javascript:`` one.
    * An id used twice in a chapter keeps only its first use.
    """
    for element in soup.find_all(list(_XHTML_CODE_ELEMENTS)):
        element.decompose()
    for tag in soup.find_all(True):
        for attr in [name for name in tag.attrs if name.lower().startswith("on")]:
            del tag[attr]

    seen_ids: set[str] = set()
    for tag in soup.find_all(id=True):
        if tag["id"] in seen_ids:
            del tag["id"]
        else:
            seen_ids.add(tag["id"])

    wanted = {
        (link.get("href") or "")[1:]
        for link in soup.find_all("a", href=True)
        if (link.get("href") or "").startswith("#")
    }
    for anchor in soup.find_all("a"):
        if anchor.get("href"):
            continue
        name = (anchor.get("name") or "").strip()
        if name and name in wanted and not anchor.get("id") and name not in seen_ids:
            anchor["id"] = name
            seen_ids.add(name)
        for attr in ("name", "href", *_LINK_ONLY_ATTRS):
            if attr in anchor.attrs:
                del anchor[attr]
        if anchor.get("id"):
            continue
        if anchor.get_text(strip=True) or anchor.find(True):
            anchor.unwrap()
        else:
            anchor.decompose()

    for link in soup.find_all("a", href=True):
        target = link["href"].strip()
        if target.startswith("#"):
            if target[1:] not in seen_ids:
                link.unwrap()
        elif target.startswith("//"):
            # Protocol-relative: an outside address all the same.
            link["href"] = "https:" + target
        elif not _OUTSIDE_ADDRESS_RE.match(target):
            # Relative to the story site (SOL's cover links back to the
            # story page), or javascript:. Either points at nothing in
            # the EPUB (epubcheck RSC-007).
            link.unwrap()


def _xhtml_sanitize(html: str) -> str:
    """Rewrite scraped chapter HTML into EPUB3-clean XHTML.

    Converts obsolete presentational elements to styled spans/divs,
    strips presentational attributes epubcheck rejects, and replaces
    remote ``<img>`` with a text placeholder (EPUB can't reference an
    off-package resource — RSC-006). Text nodes are never removed, so
    author content survives; only markup epubcheck would reject is
    changed. Applied only on the EPUB path — html/txt exports keep the
    original markup verbatim.
    """
    from bs4 import BeautifulSoup

    # Escape bare ampersands (anything not already a well-formed named /
    # decimal / hex entity) BEFORE parsing. html.parser's default
    # convert_charrefs otherwise buffers a trailing ``&word`` with no
    # terminator and silently drops it — ``AT&T`` at the end of a text
    # node became ``ATT`` — which would violate the "text nodes are never
    # removed" guarantee above. Idempotent: real entities are left intact.
    html = _BARE_AMP_RE.sub("&amp;", html)

    soup = BeautifulSoup(html, "html.parser")

    for tag in soup.find_all(list(_XHTML_TAG_MAP)):
        new_name, css_class = _XHTML_TAG_MAP[tag.name]
        # align=center|right on the old element carries into a class.
        align = (tag.get("align") or "").strip().lower()
        tag.name = new_name
        tag.attrs = {}
        classes = [c for c in (css_class,) if c]
        if align in ("center", "right", "left", "justify"):
            classes.append(align)
        if classes:
            tag["class"] = classes

    for tag in soup.find_all(True):
        if tag.name in ("img",):
            continue
        align = (tag.get("align") or "").strip().lower()
        for attr in list(tag.attrs):
            if attr in _XHTML_ATTR_DROP or attr == "align":
                del tag[attr]
        if align in ("center", "right", "left", "justify"):
            existing = tag.get("class") or []
            if align not in existing:
                tag["class"] = existing + [align]

    _tidy_links_and_ids(soup)

    for img in soup.find_all("img"):
        src = (img.get("src") or "").strip()
        # Remote/absolute images can't be packaged; leave a readable
        # marker rather than a dangling reference.
        alt = (img.get("alt") or "").strip()
        label = alt or (src.rsplit("/", 1)[-1] if src else "image")
        placeholder = soup.new_tag("p")
        placeholder["class"] = ["scenebreak"]
        placeholder.string = f"[image: {label}]"
        img.replace_with(placeholder)

    out = str(soup)
    if not out.strip() and html.strip():
        # Sanitisation must never silently empty a non-empty chapter
        # (ebooklib turns unparseable content into b"" downstream, which
        # is exactly the failure this guard exists to catch).
        logger.warning(
            "XHTML sanitize produced empty output for a non-empty chapter; "
            "keeping the original markup.",
        )
        return html
    return out


def export_epub(
    story: Story,
    output_dir: str = ".",
    template: str = DEFAULT_TEMPLATE,
    hr_as_stars: bool = False,
    strip_notes: bool = False,
    llm_config: dict | None = None,
    progress: Callable[[str], None] | None = None,
    html_style: str = DEFAULT_HTML_STYLE,  # accepted for signature parity; HTML-only
    chapter_notes: str = DEFAULT_CHAPTER_NOTES,
    output_path: Path | str | None = None,
    *,
    note_progress: Callable[[int | None, int], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> Path:
    chapter_notes = _chapter_notes_for_format(
        chapter_notes, supports_collapse=False,
    )
    try:
        from ebooklib import epub
    except ImportError:
        raise ImportError(
            "EPUB export requires the 'ebooklib' package.\n"
            "Install it with: pip install 'ficary[epub]'  (or pip install ebooklib)"
        )

    meta = story.metadata
    book = epub.EpubBook()
    site_prefix, publisher = _site_info(story.url)
    book.set_identifier(f"{site_prefix}-{story.id}")
    book.set_title(story.title)
    book.add_author(story.author)
    # Only emit description/source when non-empty: an empty
    # ``<dc:description/>`` (blank summary) or a literal "None" source
    # (story.url is None) are both epubcheck complaints.
    if story.summary:
        book.add_metadata("DC", "description", story.summary)
    if story.url:
        book.add_metadata("DC", "source", story.url)
    book.add_metadata("DC", "publisher", publisher)

    # ``dict.get(key, default)`` returns the *stored* value when the key
    # exists — including ``None``. A scraper that wrote ``{"language":
    # None}`` (some FicWad pages do) would otherwise blow up on the
    # following ``.lower()``. Same defensive coercion for the rest of
    # the metadata fields below: each one is best-effort, and a missing
    # / weird value should leave the EPUB intact rather than crashing
    # the export halfway through.
    lang = meta.get("language") or "English"
    lang_code = _LANG_CODES.get(str(lang).strip().lower(), "en")
    book.set_language(lang_code)

    published = meta.get("date_published")
    if published is not None:
        try:
            book.add_metadata("DC", "date", _format_epoch(int(published)))
        except (TypeError, ValueError, OSError, OverflowError):
            pass
    # ``dcterms:modified`` is emitted automatically by ebooklib at
    # write time and the OPF spec requires exactly one such element.
    # The pre-2.4.14 code added a second ``<dc:modified>`` (not even a
    # valid Dublin Core term) which produced an invalid EPUB. The
    # author's last-update date lives in the title-page metadata
    # table; we don't need it in OPF metadata too.

    tags = []
    genre = meta.get("genre")
    if genre:
        tags.extend(g.strip() for g in re.split(r"[/,]", str(genre)))
    characters = meta.get("characters")
    if characters:
        tags.extend(c.strip() for c in str(characters).split(","))
    if meta.get("rating"):
        tags.append(f"Rated {meta['rating']}")
    if meta.get("status"):
        tags.append(str(meta["status"]))
    for tag in tags:
        if tag:
            book.add_metadata("DC", "subject", tag)

    if len(story.chapters) > 1:
        book.add_metadata(
            None, "meta", "", {"name": "calibre:series", "content": story.title}
        )

    cover_url = meta.get("cover_url")
    if cover_url:
        result = _fetch_cover_image(cover_url)
        if result:
            img_bytes, media_type = result
            # ``image/png; charset=utf-8`` used to slip the whole
            # parameter string into the filename ("cover.png;
            # charset=utf-8") and break ebooklib's manifest. Normalise
            # to the bare media type, then map through an allowlist —
            # an unexpected type (text/html from a bot-protection
            # gateway, image/webp from a CDN that lies about caching)
            # silently drops the cover rather than embedding a
            # not-actually-an-image as one.
            bare_type = str(media_type).split(";", 1)[0].strip().lower()
            cover_exts = {
                "image/jpeg": "jpg",
                "image/png": "png",
                "image/gif": "gif",
                # image/webp is EPUB-core only from 3.3; older epubcheck
                # versions reject it, so drop it rather than embed an
                # unsupported cover type.
            }
            ext = cover_exts.get(bare_type)
            if ext:
                book.set_cover(f"images/cover.{ext}", img_bytes)

    css = epub.EpubItem(
        uid="style",
        file_name="style/default.css",
        media_type="text/css",
        content=(
            # Readable defaults for most ebook readers
            b"body{font-family:Georgia,serif;line-height:1.6}"
            # Book-style paragraphs: small top-margin, first-line indent
            # Readers that ship their own CSS will override this.
            b"p{margin:0 0 0.25em 0;text-indent:1.5em}"
            # First paragraph after a heading or section break has no indent
            b"h1+p,h2+p,h3+p,h4+p,hr+p,.scenebreak+p,.first+p,p.first{text-indent:0}"
            # Block quotes (used for summaries) keep their own indent
            b"blockquote{margin:1em 2em;font-style:italic}"
            b"blockquote p{text-indent:0}"
            # Metadata tables
            b"table{border-collapse:collapse;margin:1em 0}"
            b"th{text-align:right;padding:.25em 1em .25em 0;vertical-align:top;color:#555}"
            b"td{padding:.25em 0;vertical-align:top}"
            b"a{color:#36c}"
            # Scene breaks
            b".scenebreak{text-align:center;margin:1.5em 0;letter-spacing:.5em}"
            # Centred bits authors style with text-align or align=center
            b".center,[align=center]{text-align:center}"
            b".right{text-align:right}"
            b".left{text-align:left}"
            b".justify{text-align:justify}"
            # Preserve author emphasis
            b"em,i{font-style:italic}"
            b"strong,b{font-weight:bold}"
        ) + _XHTML_SANITIZE_CSS,
    )
    book.add_item(css)

    # Title page with metadata
    title_page = epub.EpubHtml(
        title="Title Page", file_name="title.xhtml", lang=lang_code
    )
    rows = []
    for label, value in _meta_fields(story):
        val_esc = escape(value)
        if label == "Author" and story.author_url:
            cell = f'<a href="{escape(story.author_url)}">{val_esc}</a>'
        elif label == "Source":
            cell = f'<a href="{escape(value)}">{val_esc}</a>'
        elif label == "Summary":
            cell = f"<em>{val_esc}</em>"
        else:
            cell = val_esc
        rows.append(f"<tr><th>{label}</th><td>{cell}</td></tr>")
    title_html = (
        f"<h1>{escape(story.title)}</h1>\n"
        f'<table>\n{"".join(rows)}\n</table>'
    )
    title_page.content = title_html.encode("utf-8")
    title_page.add_item(css)
    book.add_item(title_page)

    epub_chapters = []
    ornament_tokens = (
        _story_ornament_tokens(story.chapters) if hr_as_stars else frozenset()
    )
    display_ns = chapter_display_numbers((c.number, c.title) for c in story.chapters)
    note_check = _new_note_check(llm_config, strip_notes)
    whereabouts = _NoteCheckWhereabouts(note_progress, len(story.chapters))
    for place, ch in enumerate(story.chapters, 1):
        ch_heading = format_chapter_heading(display_ns[ch.number], ch.title)
        ec = epub.EpubHtml(
            title=ch_heading,
            file_name=f"chapter_{ch.number}.xhtml",
            lang=lang_code,
        )
        heading = escape(ch_heading)
        chapter_html = _prepare_chapter_html_with_llm_fallback(
            ch.html, hr_as_stars, strip_notes,
            chapter_notes=chapter_notes,
            ornament_tokens=ornament_tokens,
            llm_config=_note_check_config_saying_where(note_check, ch, place, whereabouts, should_stop),
            note_check=note_check,
            site_name=site_prefix,
            story_id=story.id,
            chapter_number=ch.number,
            progress=progress,
            structural_notes=_structural_notes_for(ch),
        )
        # Sanitise AFTER the strip-notes / LLM pass so those regexes see
        # the raw markup they were tuned against; only the EPUB path
        # gets the EPUB3 content-model cleanup.
        chapter_html = _xhtml_sanitize(chapter_html)
        ec.content = f"<h2{_site_id_attribute(ch)}>{heading}</h2>\n{chapter_html}".encode("utf-8")
        ec.add_item(css)
        book.add_item(ec)
        epub_chapters.append(ec)
    _note_check_over(whereabouts, should_stop)
    _report_note_check(note_check, progress)

    book.toc = [title_page] + epub_chapters
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = ["nav", title_page] + epub_chapters

    path = _destination(
        story, output_dir, template, ".epub", output_path,
    )
    # ``ebooklib`` insists on writing via a filesystem path rather than
    # a stream, so we hand it a temp path inside ``atomic_path`` and let
    # the context manager commit the rename on a clean exit. A crash or
    # exception from inside ``write_epub`` leaves the existing file (if
    # any) untouched instead of corrupting it.
    with single_flight.path_lock(path), atomic_path(path, shared=True) as tmp:
        epub.write_epub(str(tmp), book)
    return path


EXPORTERS = {
    "txt": export_txt,
    "html": export_html,
    "epub": export_epub,
}


def check_format_deps(fmt: str) -> None:
    """Raise ImportError with an install hint if the exporter for `fmt`
    needs an optional dependency that isn't installed. Cheap to call —
    meant as a pre-flight check before a long download."""
    if fmt == "epub":
        try:
            import ebooklib  # noqa: F401
        except ImportError:
            raise ImportError(
                "EPUB export requires the 'ebooklib' package.\n"
                "Install it with: pip install 'ficary[epub]'  (or pip install ebooklib)"
            )
    elif fmt == "audio":
        try:
            import edge_tts  # noqa: F401
        except ImportError:
            raise ImportError(
                "Audiobook export requires the 'edge-tts' package.\n"
                "Install it with: pip install 'ficary[audio]'  (or pip install edge-tts)"
            )
