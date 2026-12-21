"""Remove author's notes from a book already saved in the library, after
the fact, without downloading it again.

The book is read back off disk, each chapter is run through the same
author's-note passes a download uses — the cheap built-in label pass and
the AI pass over every paragraph — and the file is written again, in its
own format, with the notes gone. The original is kept beside it as a
``.bak`` the first time, so the notes can always be recovered; a second
run never overwrites that first, pristine backup.

Plain-text (.txt) books can't be read back into chapters, so they aren't
handled here — the same limit as re-export.
"""

from __future__ import annotations

import logging
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

logger = logging.getLogger(__name__)

# The formats a saved book can be read back from and written again. TXT
# is left out: it keeps no markup to strip notes out of cleanly.
READABLE_SUFFIXES = (".epub", ".html", ".htm")

# Which exporter rewrites each kind of file. A ``.htm`` file is written
# back as HTML — the bytes are the same, only the extension differs, and
# the result lands back on the original name.
_FORMAT_FOR_SUFFIX = {".epub": "epub", ".html": "html", ".htm": "html"}

# What a kept original is renamed to. ``.bak`` is not a library format
# (see ``library.scanner._EXTS``), so the backup never shows up as a
# second story in the list.
BACKUP_SUFFIX = ".bak"

# The AI note check's closing line starts with this, however it turned
# out, so the result can carry it back without parsing it into numbers.
_SUMMARY_MARKER = "AI note check"


class NoteRemovalError(Exception):
    """Author's notes could not be removed for a reason the user can act
    on: no AI model set, or the AI not answering. The file is left as it
    was."""


@dataclass
class NoteRemovalResult:
    """What a note-removal run did."""

    path: Path
    """The book, in the place it was already in."""
    backup: Path | None
    """The original, kept under this name, or None when none was made
    (``make_backup`` off, or one was already there from an earlier run)."""
    chapters: int
    """How many chapters the book has."""
    summary: str | None
    """The AI note check's own closing line, verbatim, or None when it
    had nothing to say."""


def supported(path: Path | str) -> bool:
    """Whether author's notes can be removed from the file at ``path``
    after the fact — it is a format that can be read back and rewritten."""
    return Path(path).suffix.lower() in READABLE_SUFFIXES


def backup_path_for(path: Path | str) -> Path:
    """Where the original of ``path`` is kept when its notes are removed."""
    p = Path(path)
    return p.with_name(p.name + BACKUP_SUFFIX)


class _SummaryCatcher:
    """A ``progress`` sink that passes every line on and remembers the
    AI note check's closing line, so the result can report it."""

    def __init__(self, onward: Callable[[str], None] | None):
        self._onward = onward
        self.summary: str | None = None

    def __call__(self, line: str) -> None:
        if _SUMMARY_MARKER in line:
            self.summary = line.strip()
        if self._onward is not None:
            self._onward(line)


def remove_notes_from_file(
    path: Path | str,
    *,
    llm_config: dict,
    make_backup: bool = True,
    note_progress: Callable[[int | None, int], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    progress: Callable[[str], None] | None = None,
) -> NoteRemovalResult:
    """Read the book at ``path`` back, remove its author's notes with the
    AI set in ``llm_config``, and write it again in place.

    The original is copied to ``<name>.bak`` first (unless ``make_backup``
    is off, or that backup already exists from an earlier run), and only
    then replaced, so a failure anywhere leaves the book as it was.

    ``note_progress(current, total)`` is told which chapter the AI check
    is on, ``should_stop`` lets a long run be cut short (the book is left
    untouched when it is), and ``progress`` takes the status lines.

    Raises :class:`NoteRemovalError` when no model is set or the AI does
    not answer, :class:`ficary.updater.ChaptersNotReadableError` when the
    file can't be read back, and :class:`ficary.exporters.ExportStopped`
    when ``should_stop`` cut the run short. In every one of those the
    book on disk is unchanged.
    """
    from .exporters import EXPORTERS
    from .llm_settings import has_model
    from .file_story import load_story_from_file
    from .updater import ChaptersNotReadableError

    path = Path(path)
    if not has_model(llm_config):
        raise NoteRemovalError(
            "No AI model is set, so there is nothing to remove author's "
            "notes with. Set one in the AI settings first."
        )
    fmt = _FORMAT_FOR_SUFFIX.get(path.suffix.lower())
    if fmt is None:
        raise ChaptersNotReadableError(
            f"Author's notes can't be removed from a "
            f"{path.suffix or 'file of this kind'} after the fact."
        )

    _confirm_ai_answers(llm_config)

    story = load_story_from_file(path)  # raises for TXT / unsupported
    # Every chapter here comes off disk; without this the AI pass would
    # skip the lot (see exporters._note_check_config_for).
    for chapter in story.chapters:
        chapter.recheck_notes = True

    catcher = _SummaryCatcher(progress)
    exporter = EXPORTERS[fmt]
    # Write the cleaned book beside the original first. Only once it is
    # whole do we back the original up and swap it in, so a cancel or an
    # error never leaves a half-written or note-less book in its place.
    tmp = path.with_name(f".{path.name}.removing-notes.{fmt}")
    backup: Path | None = None
    try:
        exporter(
            story,
            output_dir=str(path.parent),
            output_path=tmp,
            strip_notes=True,
            llm_config=llm_config,
            progress=catcher,
            note_progress=note_progress,
            should_stop=should_stop,
        )
        if make_backup:
            backup = backup_path_for(path)
            if not backup.exists():
                # Copy the original aside before it is overwritten. A
                # backup already there is the first run's, the real
                # original; leave it be rather than save a stripped copy
                # over it. The copy must succeed before the swap, so a
                # failure here never loses the notes.
                shutil.copy2(path, backup)
        os.replace(tmp, path)
    finally:
        # os.replace moved the temp away on success; a failure may have
        # left it behind.
        try:
            Path(tmp).unlink()
        except OSError:
            pass

    return NoteRemovalResult(
        path=path,
        backup=backup,
        chapters=len(story.chapters),
        summary=catcher.summary,
    )


def _confirm_ai_answers(llm_config: dict) -> None:
    """Check the AI is reachable and answering before any file is touched,
    so a provider that is off or signed out can't have a book rewritten
    with nothing removed. Raises :class:`NoteRemovalError` when it isn't."""
    from .attribution import probe_llm_endpoint

    result = probe_llm_endpoint(
        provider=llm_config.get("provider", ""),
        endpoint=llm_config.get("endpoint"),
        api_key=llm_config.get("api_key"),
        model=llm_config.get("model"),
    )
    if not result.ok:
        raise NoteRemovalError(
            result.detail or "The AI did not answer, so nothing was changed."
        )
