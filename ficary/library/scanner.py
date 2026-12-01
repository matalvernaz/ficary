"""Scan orchestrator: walk → read → identify → index. No file moves."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator, Optional

from ..updater import extract_metadata
from .candidate import Confidence
from .identifier import identify
from .index import KEPT_ACROSS_RESCANS, LibraryIndex


_EXTS = (".epub", ".html", ".txt")


def _owning_root(
    resolved: Path,
    library_root: str | Path | None,
    adult_root: str | Path | None,
) -> Path | None:
    """Return whichever configured root contains ``resolved``, or None.

    A file sitting *at* a root rather than under it isn't a library
    story — the roots themselves are folders, so an exact match means
    the caller handed us a directory.
    """
    for raw_root in (library_root, adult_root):
        if not raw_root or not str(raw_root).strip():
            continue
        root = Path(str(raw_root)).expanduser()
        try:
            root_resolved = root.resolve(strict=True)
        except OSError:
            continue
        if resolved == root_resolved:
            continue
        if root_resolved in resolved.parents:
            return root_resolved
    return None


# Where the library folder is set, in the words on the screen: the Library
# menu's item that opens Preferences on its Library tab, and the label of
# the box there. It was the Library window (Ctrl+L) until that went
# (2026-12-01). tests/test_library_autoindex.py checks these against the
# menu's and the tab's own source, so renaming either without updating
# these fails a test.
LIBRARY_SETTINGS_MENU_LABEL = "Library &Settings"
LIBRARY_FOLDER_MENU_PATH = "Library > Library Settings"
LIBRARY_FOLDER_FIELD_NAME = "Library folder"
# The Library menu item that reads the library folder into the index. It
# was "Scan Library", a button in the Library window.
IMPORT_EXISTING_FOLDER = "Import Existing Folder"


def library_skip_reason(
    path: Path | str,
    library_root: str | Path | None,
    adult_root: str | Path | None = None,
) -> str:
    """Explain, in one user-facing line, why :func:`record_downloaded_file`
    declined to index ``path``.

    Success logs "Added to library index." and a decline used to log
    nothing at all, so a Save-to folder outside the library looked
    exactly like a successful index in the download log. Callers log
    this instead of staying silent.
    """
    path = Path(path).expanduser()
    if path.suffix.lower() not in _EXTS:
        return (
            f"Not added to library index — {path.suffix or 'this'} files "
            "aren't indexed."
        )
    roots = [
        str(r).strip() for r in (library_root, adult_root)
        if r and str(r).strip()
    ]
    if not roots:
        # The pointer has to name things that exist. It used to say
        # "Settings → Library" when there was no Settings menu and no
        # Library page in Preferences. The command line has no option
        # for it, so the same words serve there.
        return (
            "Not added to library index — no library folder is configured. "
            f"Set one in the desktop app under {LIBRARY_FOLDER_MENU_PATH}, "
            f"in the {LIBRARY_FOLDER_FIELD_NAME} box."
        )
    try:
        resolved = path.resolve(strict=True)
    except OSError:
        return f"Not added to library index — {path} could not be read."
    if _owning_root(resolved, library_root, adult_root) is None:
        return (
            f"Not added to library index — {path} is outside your library "
            f"folder ({', '.join(roots)}). Point Save-to inside the library, "
            f"or use Library > {IMPORT_EXISTING_FOLDER} after moving the file."
        )
    return (
        "Not added to library index — indexing failed; the next "
        f"{IMPORT_EXISTING_FOLDER} (Library menu) will pick it up."
    )


def _walk_files(
    root: Path, recursive: bool,
    on_unlisted_folder: Callable[[Path, OSError], None] | None = None,
) -> Iterator[Path]:
    """Yield every file under ``root`` without following symlinks.

    Using ``os.walk(followlinks=False)`` instead of ``Path.rglob``
    protects against two failure modes: self-referential symlinks
    that would loop forever, and unintended double-indexing when a
    user's library contains convenience symlinks to files that
    already live elsewhere in the tree.

    ``on_unlisted_folder`` is told of each folder that could not be
    listed, which ``os.walk`` otherwise passes over without a word.
    """
    if not recursive:
        for entry in root.iterdir():
            if entry.is_file() and not entry.is_symlink():
                yield entry
        return

    def unlisted(error: OSError) -> None:
        if on_unlisted_folder is not None:
            on_unlisted_folder(Path(error.filename) if error.filename else root, error)

    for dirpath, _dirnames, filenames in os.walk(str(root), followlinks=False, onerror=unlisted):
        for fname in filenames:
            candidate = Path(dirpath) / fname
            # Still skip symlink files even when walking without
            # following — they could point outside the library or
            # duplicate indexed content.
            if candidate.is_symlink():
                continue
            yield candidate


@dataclass
class ScanResult:
    root: Path
    total_files: int = 0
    identified_via_url: int = 0
    ambiguous: int = 0
    errors: int = 0
    duplicates: int = 0
    newly_abandoned: int = 0
    error_files: list[tuple[Path, str]] = field(default_factory=list)


def _resolve_abandoned_threshold(override: int | None) -> int:
    """Return the abandonment threshold in days, or 0 when disabled.

    Precedence: explicit ``override`` arg > ``KEY_LIBRARY_ABANDONED_
    AFTER_DAYS`` pref > 0. The pref lookup is lazy so the scanner
    stays importable in test/headless contexts where Prefs' wx-
    settings backend can't initialise.
    """
    if override is not None:
        return max(0, int(override))
    try:
        from ..prefs import KEY_LIBRARY_ABANDONED_AFTER_DAYS, Prefs
        raw = Prefs().get(KEY_LIBRARY_ABANDONED_AFTER_DAYS) or ""
    except Exception:
        return 0
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 0


def _resolve_bucket_folders() -> tuple[str, str]:
    """Return ``(adult_folder, original_folder)`` from user prefs, or
    the built-in defaults when prefs can't be read (test/headless).

    Threaded into :func:`~ficary.library.identifier.identify` so the
    scanner can override embedded fandoms / parent-folder backfills
    for adult and original-fiction adapters — those buckets are
    determined by source site, not by wherever the file sits today.
    """
    from .template import DEFAULT_ADULT_FOLDER, DEFAULT_ORIGINAL_FOLDER
    try:
        from ..prefs import (
            KEY_LIBRARY_ADULT_FOLDER, KEY_LIBRARY_ORIGINAL_FOLDER, Prefs,
        )
        prefs = Prefs()
        adult = prefs.get(KEY_LIBRARY_ADULT_FOLDER) or DEFAULT_ADULT_FOLDER
        original = (
            prefs.get(KEY_LIBRARY_ORIGINAL_FOLDER) or DEFAULT_ORIGINAL_FOLDER
        )
        return adult, original
    except Exception:
        return DEFAULT_ADULT_FOLDER, DEFAULT_ORIGINAL_FOLDER


def scan(
    root: Path,
    *,
    index_path: Path | None = None,
    recursive: bool = True,
    clear_existing: bool = False,
    abandoned_after_days: int | None = None,
) -> ScanResult:
    """Scan ``root`` and populate/update the library index.

    ``clear_existing`` replaces this library's entries with the scan
    results instead of merging — use it when the user wants orphans
    (files deleted off disk) dropped from the index.

    ``abandoned_after_days`` controls the inline abandoned-WIP sweep
    that runs at the end of every scan. ``None`` (the default) reads
    the threshold from ``KEY_LIBRARY_ABANDONED_AFTER_DAYS`` in user
    prefs; ``0`` disables the sweep for this run regardless of the
    pref; any positive integer forces the threshold to that value.
    Rolling the sweep into ``scan`` matches user expectation —
    "just a thing that happens when I scan" — and folds the
    newly-marked count into :class:`ScanResult` so the CLI summary
    can surface it.
    """
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise NotADirectoryError(f"{root} is not a directory")

    index = LibraryIndex.load(index_path)
    # ``clear_existing`` rebuilds the index from disk state, so a
    # per-file extraction error mid-scan used to delete that file's
    # prior entry without warning — a poisoned FicHub HTML on rescan
    # day silently demoted a tracked story to "missing" until the user
    # noticed it disappeared from --library-stats. Cache the pre-clear
    # state by relpath so we can re-inject any file the per-file
    # extractor fails on, mirroring the merge semantics of a normal
    # (non-clear) rescan. Keyed by relpath since URL might not match
    # if the failing file was tracked under a non-canonical URL form.
    preserved_by_relpath: dict[str, tuple[str, dict]] = {}
    # The same entries by address, and the files listed apart, for what
    # is done after the walk (``_carry_over_after_clearing``).
    entries_before: dict[str, dict] = {}
    unidentified_before: list[dict] = []
    if clear_existing:
        for url, entry in list(index.stories_in(root)):
            entries_before[url] = dict(entry)
            rel = entry.get("relpath")
            if rel:
                preserved_by_relpath[rel] = (url, dict(entry))
        unidentified_before = index.untrackable_in(root)
        index.clear_library(root)

    result = ScanResult(root=root)
    # Folders the walk could not list, with why. See below the loop.
    unlisted_folders: list[tuple[Path, OSError]] = []

    adult_folder, original_folder = _resolve_bucket_folders()

    for path in _walk_files(
        root, recursive,
        on_unlisted_folder=lambda folder, error: unlisted_folders.append((folder, error)),
    ):
        if path.suffix.lower() not in _EXTS:
            continue
        result.total_files += 1
        try:
            md = extract_metadata(path)
            # Pass ``root`` so identify() can backfill the fandom from
            # the parent folder when the file's HTML metadata didn't
            # include one (most common on FicLab dumps whose tags row
            # mixes genres/characters/status/fandom into one blob).
            #
            # Pass the configured adult/original folder names so adult
            # and original-fiction adapters route to their dedicated
            # buckets regardless of where the file currently sits —
            # this is what migrates legacy erotica out of fandom folders
            # on the next scan + reorganise cycle.
            candidate = identify(
                path, md, root=root,
                adult_folder=adult_folder,
                original_folder=original_folder,
            )
            # record() returns False when this candidate was a
            # duplicate of a story already indexed under the same
            # canonical URL — the second (third, …) copy is recorded
            # in the primary entry's duplicate_relpaths list. Surface
            # the count so --scan-library can tell the user.
            is_new = index.record(root, candidate)
            if not is_new:
                result.duplicates += 1
            if candidate.confidence == Confidence.HIGH:
                result.identified_via_url += 1
            else:
                result.ambiguous += 1
        except Exception as exc:
            result.errors += 1
            result.error_files.append((path, str(exc)))
            # If this file had a prior entry and we cleared the
            # library before the loop, re-inject the cached copy so a
            # transient parse error doesn't silently drop a tracked
            # story from the index. The relpath relative-to-root form
            # matches what ``index.record`` writes.
            if preserved_by_relpath:
                try:
                    rel = str(path.relative_to(root))
                except ValueError:
                    rel = ""
                cached = preserved_by_relpath.get(rel)
                if cached is not None:
                    url, prior = cached
                    index.library_state(root)["stories"][url] = prior

    _carry_over_after_clearing(
        index, root, entries_before, unidentified_before, unlisted_folders, result,
    )

    days = _resolve_abandoned_threshold(abandoned_after_days)
    if days > 0:
        # Late import: abandoned.py imports extract_status out of
        # updater.py, and scanner.py is itself imported from cli.py
        # at startup. Keeping the import inside the conditional
        # avoids doing the work when the feature is off.
        from .abandoned import mark_abandoned

        report = mark_abandoned(index, root, days)
        result.newly_abandoned = report.newly_marked_count

    index.mark_scan_complete(root)
    index.save()
    return result


def _carry_over_after_clearing(
    index: LibraryIndex,
    root: Path,
    entries_before: dict[str, dict],
    unidentified_before: list[dict],
    unlisted_folders: list[tuple[Path, OSError]],
    result: ScanResult,
) -> None:
    """After a scan that cleared the library first, carry over from the
    entries it had what the walk could not find again.

    What a story's file does not say. Each story found again gets back
    the fields of its old entry in ``KEPT_ACROSS_RESCANS``: the adult and
    abandoned marks, the date it was added, what the update check last
    learnt. ``LibraryIndex.record`` keeps those when it records a story
    over an entry, but clearing had left none, so every rescan wiped
    them from every story. Its copies are the ones the walk found,
    which is how a copy deleted since stops being listed.

    Nor does a file always say what story it is. One given its address
    by hand in Review Ambiguous still names none, so the walk lists it
    apart again; its old entry, address and all, is put back instead.

    What a folder the walk could not list held. The walk never saw those
    files, so it cannot know they have gone: no permission, or a network
    share away for a moment, is far likelier. Clearing dropped them all
    the same, and when the library folder itself could not be listed the
    index was saved empty. So:

    - a story the walk did not find at all keeps its old entry, at the
      first of its old places it could not look at;
    - a story it found elsewhere keeps each such place as a copy (it
      may have been moved since; that is told at the next rescan that
      can look);
    - a file listed apart, with no story on a site to tie it to, stays
      listed.

    Each such folder is named in ``result`` with how many it kept. A
    folder the index had nothing in is not: a library at the top of a
    drive has system folders that cannot be listed by anyone, and naming
    those on every rescan would say nothing useful. (A file that could
    not be read is put back during the walk itself.)
    """
    if not entries_before and not unidentified_before:
        return
    state = index.library_state(root)
    stories = state["stories"]
    # The files the walk found and could not tie to a story.
    found_without_address = {entry.get("relpath") for entry in state["untrackable"]}

    def unlisted_folder_of(rel: str) -> Optional[Path]:
        """The folder that could not be listed that ``rel`` lies in."""
        place = root / rel
        for folder, _error in unlisted_folders:
            if place == folder or folder in place.parents:
                return folder
        return None

    kept_in: dict[Path, int] = {}
    for url, before in entries_before.items():
        old_places = [before.get("relpath"), *_as_list(before.get("duplicate_relpaths"))]
        unseen = [rel for rel in old_places if rel and unlisted_folder_of(rel) is not None]
        now = stories.get(url)
        if now is None and before.get("relpath") in found_without_address:
            # Its file is there and names no story: an address given by
            # hand, or one the file has lost since. The address stands.
            stories[url] = dict(before)
            state["untrackable"] = [
                entry for entry in state["untrackable"]
                if entry.get("relpath") != before.get("relpath")
            ]
            found_without_address.discard(before.get("relpath"))
            continue
        if now is None:
            if not unseen:
                continue  # gone: what a clearing scan is for
            if before.get("relpath") in unseen:
                now = dict(before)
            else:
                now = {**before, "relpath": unseen[0], "duplicate_relpaths": unseen[1:]}
                if not now["duplicate_relpaths"]:
                    del now["duplicate_relpaths"]
            stories[url] = now
        else:
            for key in KEPT_ACROSS_RESCANS:
                if key != "duplicate_relpaths" and key in before:
                    now[key] = before[key]
            for rel in unseen:
                if rel == now.get("relpath"):
                    continue
                copies = now.setdefault("duplicate_relpaths", [])
                if rel not in copies:
                    copies.append(rel)
        for folder in {unlisted_folder_of(rel) for rel in unseen}:
            kept_in[folder] = kept_in.get(folder, 0) + 1

    listed_apart = {entry.get("relpath") for entry in state["untrackable"]}
    for entry in unidentified_before:
        rel = entry.get("relpath")
        folder = unlisted_folder_of(rel) if rel else None
        if folder is None or rel in listed_apart:
            continue
        state["untrackable"].append(entry)
        listed_apart.add(rel)
        kept_in[folder] = kept_in.get(folder, 0) + 1

    for folder, error in unlisted_folders:
        kept = kept_in.get(folder, 0)
        if not kept:
            continue
        reason = error.strerror or str(error) or type(error).__name__
        in_it = "1 story in it" if kept == 1 else f"{kept} stories in it"
        result.errors += 1
        result.error_files.append((
            folder,
            f"the folder could not be listed ({reason}); {in_it} kept as before",
        ))


def _as_list(value) -> list:
    """``value`` when it is a list, else an empty one: an index can have
    been written by hand."""
    return value if isinstance(value, list) else []


def record_downloaded_file(
    path: Path | str,
    *,
    library_root: str | Path | None,
    adult_root: str | Path | None = None,
    index_path: Path | None = None,
) -> bool:
    """Index a single just-downloaded file, if it landed in a library.

    Downloads used to enter the index only via a full Scan Library
    pass, so a fresh download was invisible to the browser and the
    update tools until the next manual scan. This is the per-file
    equivalent of one scan-loop iteration: identify the file, record
    it under whichever configured root contains it, save.

    Returns True when the file was recorded, False when it was left
    alone (no configured root contains it, unsupported extension, or
    the file couldn't be read). Never raises — a failed index write
    must not turn a successful download into an error. Concurrent
    writers (a library update running alongside the download) are
    handled by one reload-and-retry on the index's optimistic
    concurrency check.
    """
    path = Path(path).expanduser()
    if path.suffix.lower() not in _EXTS:
        return False
    try:
        resolved = path.resolve(strict=True)
    except OSError:
        return False

    owning_root = _owning_root(resolved, library_root, adult_root)
    if owning_root is None:
        return False

    try:
        md = extract_metadata(resolved)
        adult_folder, original_folder = _resolve_bucket_folders()
        candidate = identify(
            resolved, md, root=owning_root,
            adult_folder=adult_folder,
            original_folder=original_folder,
        )
        from .index import IndexConflictError
        for attempt in range(2):
            index = LibraryIndex.load(index_path)
            index.record(owning_root, candidate)
            try:
                index.save()
                return True
            except IndexConflictError:
                if attempt == 0:
                    continue  # another writer landed first; merge onto theirs
                raise
    except Exception:
        import logging
        logging.getLogger(__name__).warning(
            "Could not index downloaded file %s — it will be picked up "
            "by the next library scan.", path, exc_info=True,
        )
    return False
