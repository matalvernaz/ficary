"""Reconstruct a :class:`~ficary.models.Story` from a book already saved in
the library, so it can be rendered again — re-exported to another format, or
written back with its author's notes removed — without downloading it afresh.
"""

from __future__ import annotations

from pathlib import Path

from .models import Story
from .updater import extract_metadata, read_chapters


def load_story_from_file(filepath: Path | str) -> Story:
    """Reconstruct a :class:`~ficary.models.Story` from a saved book so it
    can be rendered again — re-exported to another format, or written back
    with its author's notes removed.

    Reads the chapters (:func:`~ficary.updater.read_chapters`, which raises
    :class:`~ficary.updater.ChaptersNotReadableError` for plain text and any
    other format it can't parse) and every piece of metadata
    :func:`~ficary.updater.extract_metadata` recovers, so a re-render keeps
    the story's Updated date, word count, status, rating and fandoms rather
    than dropping them — the library's abandoned check, for one, reads the
    Updated date back out of the file.

    The story id is recovered from the saved source URL the same way a
    download sets it, so the AI author's-note disk cache files the result
    under the same story a fresh download would: a second pass over the
    same book costs no tokens.
    """
    path = Path(filepath)
    chapters = read_chapters(path)  # raises for TXT / unsupported
    md = extract_metadata(path)
    url = md.source_url or ""
    metadata = {
        "rating": md.rating,
        "status": md.status,
        "fandoms": list(md.fandoms),
    }
    # Carry the Updated date through: the library's abandoned check reads
    # it back out of the file, and the exporter would otherwise rebuild
    # the header without it. The word count is left for the exporter to
    # recompute from the (now note-free) text, the way re-export does.
    if md.updated:
        metadata["updated"] = md.updated
    return Story(
        id=_story_id_from_url(url),
        title=md.title or path.stem,
        author=md.author or "Unknown Author",
        summary=md.summary or "",
        url=url,
        chapters=chapters,
        metadata=metadata,
    )


def _story_id_from_url(url: str):
    """The site's own id for ``url``, as a download would set it, or 0
    when no site claims the URL or it carries no id. Used so a re-render's
    AI author's-note cache files under the same story a download does."""
    if not url:
        return 0
    from .sites import detect_scraper

    try:
        return detect_scraper(url).parse_story_id(url)
    except (ValueError, NotImplementedError, AttributeError):
        return 0
