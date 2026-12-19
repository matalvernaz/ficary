"""LibraryIndex — persistent JSON state for the library manager.

One JSON file lives with the ficary program install (next to
settings.ini in portable mode, under ~/.ficary/ in dev). The file
holds entries for every library root the user has scanned, so a
single ficary install can manage multiple library directories
without collision.

Schema is versioned. v1:
    {
      "version": 1,
      "libraries": {
        "<absolute library root>": {
          "last_scan": "<ISO-8601 UTC>",
          "stories": {
            "<source URL>": {
              "relpath": "<path relative to library root>",
              "title": "...",
              "author": "...",
              "fandoms": [...],
              "adapter": "ffn|ao3|...",
              "format": "epub|html|txt",
              "confidence": "high|medium|low",
              "chapter_count": N,
              "word_count": N,         # optional — from the file's "Words" field
              "summary": "...",        # optional — from the file; "" when it has none
              "file_mtime": <float>,   # stat().st_mtime, for cache-invalidate
              "file_size": <int>,      # stat().st_size,  for cache-invalidate
              "last_checked": "<ISO-8601 UTC>",
              "last_probed": "<ISO-8601 UTC>",      # optional
              "remote_chapter_count": N,            # optional — latest probe's upstream count
              "cannot_update": {                    # optional — the last update failed in a
                "why": "...",                       # way that repeats while the book is the
                "at": "<ISO-8601 UTC>",             # one it read (paywall, a book it can't
                "file": [<mtime>, <size>]           # add to); see cannot_update_reason
              },
              "chapter_hashes": ["<sha256>", ...]   # optional — per-chapter
                                                    # content hashes for silent-
                                                    # edit detection; populated
                                                    # by --populate-hashes or on
                                                    # successful download
            }
          },
          "untrackable": [
            {
              "relpath": "...",
              "format": "...",
              "reason": "..."
            }
          ]
        }
      }
    }
"""

from __future__ import annotations

import html
import json
import logging
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from ..atomic import atomic_write_text, read_text_between_saves
from ..sites import canonical_url
from .candidate import StoryCandidate

logger = logging.getLogger(__name__)


SCHEMA_VERSION = 1


def default_index_path() -> Path:
    """Resolve the index location when prefs don't override it."""
    from .. import portable
    return portable.portable_root() / "library-index.json"


def _now_iso() -> str:
    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_root(root: Path) -> str:
    """Absolute, resolved, string form — used as the dict key."""
    return str(Path(root).expanduser().resolve())


class IndexConflictError(RuntimeError):
    """Raised by :meth:`LibraryIndex.save` when the on-disk file has
    changed since this in-memory copy was loaded — another process or
    thread wrote between our load and save, and continuing would
    silently obliterate their changes. Callers should reload and merge.

    Optimistic concurrency check (mtime-based) rather than a file lock:
    no cross-platform stdlib lock primitive works on every filesystem
    Matt's libraries live on (NTFS, ext4, NFS shares); a mismatch is
    rare enough that the simple check covers the realistic threat —
    a CLI ``--update-library`` running alongside the GUI's Check for
    Updates."""


_EMPTY_LIBRARY = {"last_scan": None, "stories": {}, "untrackable": []}

KEPT_ACROSS_RESCANS = (
    "last_probed",
    "remote_chapter_count",
    "duplicate_relpaths",
    # ``chapter_hashes`` is preserved across rescans for the same reason
    # as ``last_probed`` / ``remote_chapter_count``: a plain
    # ``--scan-library`` re-walk shouldn't wipe the ground-truth hash
    # list that the bootstrap or a prior download populated. Silent-edit
    # detection reads this field on every run; losing it would silently
    # force a full refetch cycle just to repopulate.
    "chapter_hashes",
    # First-seen timestamp: set once when the story first enters the
    # index (a download or the first scan) and preserved across rescans,
    # so the browser can sort by "date added" without it resetting on
    # every scan.
    "added_at",
    # Manual classifications. These are the user's judgement, not
    # anything the scanner can derive from the file, so a rescan must
    # not silently revive a story the user retired or unhide one they
    # marked adult. Clearing them is an explicit action
    # (revive_abandoned, the browser's adult toggle).
    "abandoned_at",
    # A story revived by hand, which the abandoned sweep leaves alone
    # from then on (abandoned.py).
    "revived_at",
    "adult",
    # An update that failed in a way that repeats. Nothing in the file
    # says it, and a rescan doesn't change the file; the note records
    # the file it was about, and stops counting once that changes.
    "cannot_update",
)
"""The fields of a story's entry that a rescan keeps from the entry the
story already had, since nothing in its file says them again.
``LibraryIndex.record`` keeps them when it records a story over an
entry; a scan that clears the library first keeps them itself (see
``scanner.scan``), since clearing leaves no entry to keep them from."""


def _stat_signature(path: Path) -> "tuple[float, int] | None":
    """Return an ``(mtime, size)`` change-signature for the file, or
    ``None`` on any stat failure (file missing, permissions, network
    blip). Used by the save() conflict check; a missing signature is
    treated as "first write", which is safe.

    Size is folded in alongside mtime because a coarse-resolution
    filesystem (FAT/exFAT, some network mounts) can hand two writes the
    same mtime — two concurrent single-story writes produce different
    byte counts, so the size mismatch still trips the conflict guard
    that a bare mtime comparison would miss (audit #8). Not a full
    compare-and-swap (that needs a real lock); a cheap tightening of
    the existing optimistic check with no extra I/O — size is already
    in the stat we take."""
    try:
        st = path.stat()
        return (st.st_mtime, st.st_size)
    except OSError:
        return None


def cannot_update_reason(entry: dict, path: Path) -> str | None:
    """Why the story can't be updated, when its last update failed in a
    way that repeats (see :meth:`LibraryIndex.mark_cannot_update`) and its
    book at ``path`` is still the one that update read; otherwise None.

    A book that has changed since, downloaded again say, may take an
    update, so the note no longer counts. Updates leave a story out while
    it does: every launch counted such a story as having new chapters,
    and every update failed on it again (Matt, 2026-12-04: a paywalled
    webnovel.com book and four Literotica series saved by another
    program).
    """
    note = entry.get("cannot_update") if isinstance(entry, dict) else None
    if not isinstance(note, dict):
        return None
    saved = note.get("file")
    current = _stat_signature(Path(path))
    if not isinstance(saved, list) or current is None or list(current) != saved:
        return None
    why = note.get("why")
    return why.strip() if isinstance(why, str) and why.strip() else "its last update failed"


class LibraryIndex:
    """In-memory view of the on-disk library index, with save()."""

    def __init__(self, path: Path, data: dict):
        self._path = Path(path)
        self._data = data
        # ``_save_blocker`` carries a reason string when ``load()`` could
        # not snapshot an unreadable original index. ``save()`` refuses
        # to overwrite the disk file in that state — the in-memory copy
        # is empty, so a save would atomically destroy the original.
        # Cleared by :meth:`discard_save_blocker` (wired to the CLI's
        # ``--discard-bad-index`` and a future GUI recovery dialog).
        self._save_blocker: str | None = None
        # (mtime, size) signature captured at load time. ``save()``
        # re-stats before writing; a mismatch means another writer
        # touched the file and a blind overwrite would lose those
        # changes. None means "never loaded from disk" (first write, no
        # prior state to conflict with).
        self._loaded_sig: "tuple[float, int] | None" = None
        # True when ``load()`` found no file at all. Distinct from
        # ``_loaded_sig is None``, which an instance constructed
        # directly also has: only a load that *checked* and found
        # nothing may be surprised by a file appearing later.
        self._loaded_absent = False

    # ── Construction ────────────────────────────────────────────

    @classmethod
    def load(cls, path: Path | None = None, *, _retried: bool = False) -> "LibraryIndex":
        """Load the index from disk, or return an empty one if missing
        or malformed. Never raises on a bad file.

        A file whose content cannot be read (cut off, empty or all
        zeros after a power cut, not text) is moved aside as
        ``<name>.unreadable-<time>-<id>.json``, kept for anyone who wants
        to recover it by hand, and a new index is started; the user is
        told once. If it cannot be moved, saves are refused instead, as
        they are when the file cannot be opened at all (locked by
        another program): its content may be fine.

        Schema-version mismatch (e.g. a user downgrading ficary onto an
        index written by a newer build) is treated as "structurally
        unreadable" and returns empty — but only after first snapshotting
        the original file via :func:`library.backup.backup`. Without that
        snapshot, the next :meth:`save` would atomically replace the
        original with ``{}`` and silently wipe the user's library, with
        no signal that anything went wrong.

        When the snapshot itself fails (disk full, permissions), the
        returned index carries a ``_save_blocker`` reason — subsequent
        :meth:`save` calls raise ``RuntimeError`` until the user
        acknowledges the data-loss risk via
        :meth:`discard_save_blocker`. The app still loads (so the user
        can navigate / diagnose), it just can't overwrite the original
        index until the situation is resolved."""
        p = Path(path) if path else default_index_path()
        if not p.exists():
            inst = cls(p, _empty())
            # Record that the file was absent, as a state distinct from
            # "haven't checked". Two instances that both loaded before
            # either wrote used to believe they were each the first
            # writer, and the second save silently discarded the first.
            inst._loaded_absent = True
            return inst
        try:
            raw = json.loads(read_text_between_saves(p))
        except (ValueError, RecursionError):
            # ValueError: bad JSON and bytes that are not UTF-8.
            # RecursionError: deeply nested garbage.
            return cls._start_again_after_unreadable(p, retried=_retried)
        except OSError as exc:
            # There but not readable: locked by another program, or no
            # permission. The content may be fine, so it is left alone
            # and nothing is saved over it. The signature stays so a
            # writer that fixes it meanwhile still trips the conflict
            # check on save.
            inst = cls(p, _empty())
            inst._loaded_sig = _stat_signature(p)
            inst._save_blocker = (
                f"could not open {p} ({exc}); saves blocked until it can "
                "be read, or until acknowledged via discard_save_blocker()"
            )
            _tell_once(
                f"open:{p}",
                f"Ficary could not open its library index, {p} ({exc}). "
                "Until it can, the library looks empty and nothing is "
                "saved to it.",
            )
            return inst
        if (
            not isinstance(raw, dict)
            or raw.get("version") != SCHEMA_VERSION
            # A structurally-valid-but-wrong shape (e.g. ``libraries`` as
            # a list from a hand-edit) must be treated as unreadable, not
            # crash _migrate_non_canonical_keys with an AttributeError and
            # break load()'s "never raises" contract (audit #9).
            or not isinstance(raw.get("libraries", {}), dict)
            # Each library must itself be a mapping of url -> entry. A
            # null or list value further down used to escape as an
            # AttributeError from the key migration, breaking load()'s
            # never-raises contract for exactly the recovery tooling
            # that needs it most.
            or not all(
                isinstance(v, dict)
                for v in raw.get("libraries", {}).values()
            )
        ):
            snapshot_path, blocker = _snapshot_unreadable_index(p, raw)
            inst = cls(p, _empty())
            inst._loaded_sig = _stat_signature(p)
            if blocker is not None:
                inst._save_blocker = blocker
            return inst
        raw.setdefault("libraries", {})
        _migrate_non_canonical_keys(raw)
        _decode_character_references(raw)
        inst = cls(p, raw)
        inst._loaded_sig = _stat_signature(p)
        return inst

    @classmethod
    def _start_again_after_unreadable(cls, p: Path, *, retried: bool) -> "LibraryIndex":
        """The index file's content cannot be read. Move it aside, kept
        for recovery by hand, and start a new index as if there had been
        none; or, if it cannot be moved, refuse to save over it.

        This used to refuse every save in every case, with nothing in
        the app saying why the library looked empty and no way out but
        a command-line option that did not stick. That was the result
        of any power cut that caught the file part-way."""
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        aside = p.with_name(f"{p.stem}.unreadable-{stamp}-{uuid.uuid4().hex[:8]}{p.suffix}")
        try:
            p.rename(aside)
        except FileNotFoundError:
            # Another load (another thread, or the command line) moved
            # it first. Read whatever is there now, once.
            if not retried:
                return cls.load(p, _retried=True)
            inst = cls(p, _empty())
            inst._loaded_absent = True
            return inst
        except OSError as exc:
            inst = cls(p, _empty())
            inst._loaded_sig = _stat_signature(p)
            inst._save_blocker = (
                f"unreadable index at {p}, which could not be moved aside "
                f"({exc}); saving would overwrite it"
            )
            _tell_once(
                f"stuck:{p}",
                f"Ficary could not read its library index, {p}, or move it "
                f"aside ({exc}). Until that file is moved or deleted, the "
                "library looks empty and nothing is saved to it.",
            )
            return inst
        inst = cls(p, _empty())
        inst._loaded_absent = True
        _tell_once(
            f"aside:{aside}",
            "Ficary could not read its library index, so it kept the "
            f"file as {aside.name} and started a new one. Library > "
            "Import Existing Folder adds the stories in your library "
            "folder back.",
        )
        return inst

    def save(self) -> None:
        """Atomic write with fsync, gated by two safety checks:

        1. ``_save_blocker`` — refuse to save when ``load()`` detected an
           unreadable original it couldn't snapshot. Writing would
           atomically destroy the original.
        2. Mtime check — refuse to save when another process has
           written the file since we loaded it. Caller must reload and
           merge before retrying.
        """
        if self._save_blocker is not None:
            raise RuntimeError(
                f"library index in unsafe state, refusing to save: "
                f"{self._save_blocker}"
            )
        if self._loaded_sig is not None:
            current = _stat_signature(self._path)
            if current is not None and current != self._loaded_sig:
                raise IndexConflictError(
                    f"library index at {self._path} was modified by "
                    "another process since load(); reload before saving "
                    "to avoid silently overwriting concurrent changes"
                )
        elif getattr(self, "_loaded_absent", False):
            # We loaded nothing because the file did not exist. If it
            # exists now, somebody else got there first and this write
            # would erase their entries.
            if _stat_signature(self._path) is not None:
                raise IndexConflictError(
                    f"library index at {self._path} was created by "
                    "another writer since load(); reload before saving "
                    "to avoid discarding its entries"
                )
        atomic_write_text(
            self._path,
            json.dumps(self._data, indent=2, sort_keys=True),
            fsync_dir=True,
        )
        # Re-stat after our own write so subsequent saves don't
        # spuriously detect our last write as another writer's.
        self._loaded_sig = _stat_signature(self._path)
        self._loaded_absent = False

    @property
    def save_blocker(self) -> str | None:
        """Reason save is blocked, or ``None`` when save is safe.

        ``load()`` tells the user once when it sets this (a warning,
        which the status pane shows); the CLI prints it before
        ``--discard-bad-index`` is honoured."""
        return self._save_blocker

    def discard_save_blocker(self) -> None:
        """Clear the save-blocker flag.

        Call this only when the user has explicitly accepted that any
        unparseable original index file may be overwritten — wired to
        ``ficary --discard-bad-index`` and to a future GUI recovery
        dialog. Existing rolling backups (see ``library/backup.py``)
        remain in place if the snapshot itself succeeded; only the
        unsnapshotted case loses ground truth on next save, which is
        what the gate exists to make the user aware of."""
        self._save_blocker = None

    # ── Library-scoped accessors ────────────────────────────────

    def _library(self, root: Path, *, create: bool = True) -> dict:
        """Return the in-memory dict for ``root``.

        ``create=True`` (the default for mutating callers like
        ``record`` and ``library_state``) inserts an empty library
        entry if missing — keeps the historic mutate-on-touch behaviour
        for callers that genuinely want to start tracking a new root.

        ``create=False`` is for read-only paths (``stories_in``,
        ``untrackable_in``, ``lookup_by_url``). Without this split,
        every read of an unindexed root silently persisted a phantom
        library entry on the next save — observed as drift between
        what ``library_roots()`` returned and what the user had
        actually scanned."""
        key = _normalize_root(root)
        if create:
            return self._data["libraries"].setdefault(
                key, {"last_scan": None, "stories": {}, "untrackable": []}
            )
        return self._data["libraries"].get(key) or dict(_EMPTY_LIBRARY)

    def library_state(self, root: Path) -> dict:
        """Mutable in-place dict for a library root: ``stories``,
        ``untrackable``, and ``last_scan``. Callers that need to
        promote/demote entries reach in through this; single-read
        consumers stick to the stories_in / untrackable_in helpers."""
        return self._library(root, create=True)

    def record(self, root: Path, candidate: StoryCandidate) -> bool:
        """Add or update an entry for this candidate under ``root``.

        Trackable candidates (HIGH/MEDIUM) are keyed by *canonical*
        source URL (see :func:`ficary.sites.canonical_url`) so the same
        story embedded at two paths with slightly different URL forms
        (``/s/N`` vs ``/s/N/1/``) collapses to a single entry.

        When a second file maps to an already-recorded URL, the new
        relpath is appended to ``duplicate_relpaths`` on the existing
        entry rather than overwriting the primary ``relpath``. This
        preserves the original without silently losing information
        about the other copy. The scanner uses the return value to
        count duplicates for its scan summary: True if a new entry was
        created, False if this was a duplicate of an existing one.
        LOW-confidence candidates always append to ``untrackable`` and
        return True.
        """
        from ..sites import canonical_url

        lib = self._library(root)
        rel = str(candidate.path.relative_to(Path(root).expanduser().resolve()))
        md = candidate.metadata

        if candidate.is_trackable and md.source_url:
            key = canonical_url(md.source_url) or md.source_url
            existing = lib["stories"].get(key)
            if existing is not None and existing.get("relpath") != rel:
                # Duplicate copy of a story we've already indexed. Keep
                # the primary entry's relpath stable (so reorganise /
                # update-library keep pointing at the same file) and
                # record the second path as a sibling. Deduplicate in
                # case the same path turns up twice in a re-scan.
                dupes = existing.setdefault("duplicate_relpaths", [])
                if rel not in dupes and rel != existing.get("relpath"):
                    dupes.append(rel)
                return False

            # Preserve fields the scanner doesn't rewrite (last_probed,
            # duplicate_relpaths, remote_chapter_count) so a re-scan
            # never forgets that the update path already hit the remote
            # for this URL. Without this merge, rescan_library() after
            # --update-library would wipe last_probed and defeat the TTL
            # skip on the next run — and wipe remote_chapter_count,
            # losing the pending-update marker that lets an interrupted
            # batch resume without re-probing every story.
            existing_preserved = {}
            if existing is not None:
                for k in KEPT_ACROSS_RESCANS:
                    if k in existing:
                        existing_preserved[k] = existing[k]

            entry_record = {
                "relpath": rel,
                "title": md.title,
                "author": md.author,
                "fandoms": list(md.fandoms),
                "rating": md.rating,
                "status": md.status,
                "adapter": candidate.adapter_name,
                "format": md.format,
                "confidence": candidate.confidence.value,
                "chapter_count": md.chapter_count,
                # How many words the story has, from the file's own
                # metadata block; None for a file that does not say.
                # Entries recorded before this field existed have no
                # such key until the file is scanned again.
                "word_count": md.words,
                # The story's last-updated date on the SOURCE SITE
                # (YYYY-MM-DD, read from the file's metadata block) —
                # not the local file's mtime. Deliberately NOT in the
                # preserved keys above: merging new chapters rewrites
                # the file with a fresh date, and the next scan must
                # pick that up rather than keep the stale one.
                "story_updated": md.updated,
                # The story's summary from its file, re-read on every
                # record like the date above, so an update's new summary
                # replaces the old. An empty string for a file that has
                # none; entries recorded before this field existed have
                # no such key, and the story list reads their files.
                "summary": md.summary or "",
                "last_checked": _now_iso(),
                # First-seen stamp; overwritten from existing_preserved
                # below when this story was already indexed, so it only
                # ever reflects the FIRST time the story entered the
                # index (its download / first-scan time).
                "added_at": _now_iso(),
            }
            # Stamp mtime/size so build_refresh_queue can skip the
            # ebooklib re-parse on unchanged files. Stat can race
            # (file removed between walk and record) — fall back to
            # leaving the fields absent, which forces a fresh read on
            # the next probe. Better a slow probe than a wrong cache.
            try:
                st = candidate.path.stat()
                entry_record["file_mtime"] = st.st_mtime
                entry_record["file_size"] = st.st_size
            except OSError:
                pass
            entry_record.update(existing_preserved)
            lib["stories"][key] = entry_record
            return True

        # Re-running a scan over the same library shouldn't pile a
        # duplicate untrackable entry on every pass for the same
        # unparseable file. Replace any prior entry with the same
        # relpath rather than appending so the list reflects the
        # current state of the library, not the cumulative scan
        # history.
        new_entry = {
            "relpath": rel,
            "format": md.format,
            "title": md.title,
            "author": md.author,
            "reason": (
                "; ".join(candidate.notes)
                if candidate.notes
                else "no identification"
            ),
        }
        for i, existing in enumerate(lib["untrackable"]):
            if existing.get("relpath") == rel:
                lib["untrackable"][i] = new_entry
                return True
        lib["untrackable"].append(new_entry)
        return True

    def mark_scan_complete(self, root: Path) -> None:
        self._library(root)["last_scan"] = _now_iso()

    def mark_cannot_update(self, root: Path, url: str, why: str, path: Path) -> bool:
        """Note that the story's update failed in a way that repeats for as
        long as its book is the one at ``path`` now (a paywall, a book an
        update can't add to), so updates leave it out until the book
        changes or the person forces a recheck (see
        :func:`cannot_update_reason`). ``why`` is the reason in a few words.
        Returns whether the story was found and the note saved.
        """
        entry = self._library(root)["stories"].get(url)
        if entry is None:
            return False
        signature = _stat_signature(Path(path))
        if signature is None:
            return False
        entry["cannot_update"] = {"why": why, "at": _now_iso(), "file": list(signature)}
        self.save()
        return True

    def mark_probed(
        self,
        root: Path,
        probed: "list[str] | dict[str, int | None]",
        *,
        timestamp: str | None = None,
    ) -> int:
        """Stamp ``last_probed`` (and optionally ``remote_chapter_count``).

        ``probed`` is either:

        * A ``list[str]`` of URLs — stamps ``last_probed`` only (the
          original behaviour, preserved for the belt-and-braces pass
          where the caller already flushed counts and is just making
          sure every queued URL gets timestamped).
        * A ``dict[str, int | None]`` mapping URL → remote chapter
          count — stamps both ``last_probed`` and ``remote_chapter_count``
          per entry. ``None`` means "probe answered but had no count"
          (e.g. StoryNotFoundError); stamps ``last_probed`` and clears
          any stale count so the TTL absorbs the dead story.

        The count-aware shape is what enables resume-without-reprobe:
        if the process dies mid-batch, a later run sees
        ``remote_chapter_count > local`` on the unfinished entries and
        can queue them for download directly.

        Returns how many entries were actually updated — URLs absent
        from the index (e.g. a story that got removed between probe
        and stamp) are silently skipped. Saves once at the end so a
        library-update pass does a single disk write rather than N.
        """
        stamp = timestamp or _now_iso()
        stories = self._library(root)["stories"]
        touched = 0
        missed: list[str] = []

        if isinstance(probed, dict):
            items: "list[tuple[str, int | None]]" = list(probed.items())
        else:
            items = [(url, None) for url in probed]

        with_count_updates = isinstance(probed, dict)

        for url, remote_count in items:
            entry = stories.get(url)
            if entry is None:
                missed.append(url)
                continue
            entry["last_probed"] = stamp
            if with_count_updates:
                if remote_count is None:
                    # Probe answered with "no count available" —
                    # StoryNotFoundError, deletion, etc. Clear any stale
                    # pending-count so the next refresh doesn't treat a
                    # ghost as needing a download.
                    entry.pop("remote_chapter_count", None)
                else:
                    entry["remote_chapter_count"] = int(remote_count)
            touched += 1
        if touched:
            self.save()
        # Observability hook. If touched < len(urls), the caller sent
        # URLs that don't match any stored key — most often a path-
        # normalisation mismatch between the probe's root and the
        # stored library root, which silently drains stamps.
        logger.info(
            "mark_probed: stamped %d/%d under %r",
            touched, len(items), _normalize_root(root),
        )
        if missed:
            logger.warning(
                "mark_probed: %d URL(s) had no matching index entry: %r",
                len(missed), missed[:5],
            )
        return touched

    def clear_library(self, root: Path) -> None:
        """Drop all entries for a library root. Used when the user
        re-scans from scratch and wants the index to reflect the
        current disk state only (e.g., after deleting files)."""
        lib = self._library(root)
        lib["stories"] = {}
        lib["untrackable"] = []

    def lookup_by_url(self, root: Path, url: str) -> dict | None:
        # Stored keys are canonicalised (see ``record`` and
        # ``_migrate_non_canonical_keys``); callers routinely pass the
        # raw source_url from a file's metadata, which can be a fuller
        # form (chapter id in the path, query strings, etc.). Match the
        # storage convention before lookup.
        key = canonical_url(url) or url
        return self._library(root, create=False)["stories"].get(key)

    def stories_in(self, root: Path) -> Iterator[tuple[str, dict]]:
        for url, entry in self._library(root, create=False)["stories"].items():
            yield url, entry

    def remove(self, root: Path, url: str) -> bool:
        """Drop a single story from ``root``'s index. Returns ``True`` if it
        was present. The key is canonicalised to match storage (see
        ``record`` / ``lookup_by_url``); callers may pass either the stored
        key or a raw source URL. Caller is responsible for ``save()``."""
        stories = self._library(root, create=False)["stories"]
        for candidate in (url, canonical_url(url) or url):
            if candidate in stories:
                del stories[candidate]
                return True
        return False

    def untrackable_in(self, root: Path) -> list[dict]:
        return list(self._library(root, create=False)["untrackable"])

    def library_roots(self) -> list[str]:
        return list(self._data["libraries"].keys())

    @property
    def path(self) -> Path:
        return self._path


def _empty() -> dict:
    # Nothing in a new index was stored before details were decoded.
    return {"version": SCHEMA_VERSION, "libraries": {}, _DECODED_MARK: True}


def _snapshot_unreadable_index(
    path: Path, raw: object,
) -> tuple[Path | None, str | None]:
    """Back up an index whose schema we can't read before the next save
    overwrites it.

    Returns ``(snapshot_path, save_blocker_reason)``:

    * ``(<Path>, None)`` — snapshot succeeded; save is safe.
    * ``(None, None)`` — original file didn't exist (nothing to snapshot,
      nothing to lose).
    * ``(None, "<reason>")`` — snapshot failed; the caller should attach
      the reason to the LibraryIndex's ``_save_blocker`` so subsequent
      saves refuse to atomically destroy the original.

    ``load()`` still returns an empty index in every case — the loaded
    instance must be functional enough for the UI to render. But when
    the snapshot fails, the in-memory empty index carries a blocker so
    ``save()`` raises rather than silently overwriting the corrupt-but-
    recoverable original. This was a verified data-loss path before:
    swallowing every exception here meant a disk-full or permissions
    failure on backup proceeded to ``return empty``, and the next save
    atomically obliterated the original."""
    try:
        from .backup import backup, list_backups

        # load() runs on every library change, and until the first
        # save replaces the file each one used to take another copy of
        # it. Ten copies of the same file pushed every earlier backup,
        # the ones taken before a heal or a clean-up, out of the
        # rotation. One copy per content is enough.
        current = path.read_bytes()
        snapshot = next(
            (existing for existing in list_backups(path) if existing.read_bytes() == current),
            None,
        )
        if snapshot is None:
            snapshot = backup(path)
    except Exception as exc:
        logger.warning(
            "library index at %s has an unrecognised schema "
            "(got version=%r, expected %d) and snapshot failed: %s; "
            "saves blocked until --discard-bad-index acknowledges the risk",
            path,
            raw.get("version") if isinstance(raw, dict) else None,
            SCHEMA_VERSION,
            exc,
        )
        return None, (
            f"unreadable index schema at {path}; snapshot failed ({exc!r}); "
            "saving would overwrite the original irrecoverably"
        )
    if snapshot is None:
        return None, None
    logger.debug(
        "library index at %s has an unrecognised schema "
        "(got version=%r, expected %d); snapshotted to %s before "
        "treating as empty",
        path,
        raw.get("version") if isinstance(raw, dict) else None,
        SCHEMA_VERSION,
        snapshot,
    )
    _tell_once(
        f"snapshot:{snapshot}",
        "Ficary's library index was made by a newer version of Ficary, "
        "or is in a form this version does not know, so it kept a copy "
        f"as {snapshot.name} and started a new one. Library > Import "
        "Existing Folder adds the stories in your library folder back.",
    )
    return snapshot, None


# What a damaged index has already told the user in this run, so a
# load() repeated on every library change says each thing once.
_told: set[str] = set()
_told_lock = threading.Lock()


def _tell_once(key: str, line: str) -> None:
    """Warn the user about the index file: the status pane and the
    command line both show warnings. Once per run for each ``key``."""
    with _told_lock:
        if key in _told:
            logger.debug("%s", line)
            return
        _told.add(key)
    logger.warning("%s", line)


# The text fields an entry holds as read from its file: an HTML story's
# were stored with their character references still in them.
_DECODED_TEXT_FIELDS = ("title", "author")

# Set in an index once its details have been decoded, so they are decoded
# once only. Decoded on every load, a title whose own text holds a
# reference ("Love&amp;nothing", read correctly from its file now) lost
# a little more each time. Older versions keep the key when they save:
# they write the whole index back.
_DECODED_MARK = "character_references_decoded"

# A well-formed reference only: a name, or a number, and its semicolon.
# html.unescape also takes some names without one, as browsers do, which
# would turn the plain text "Love&nothing", "Sirius&regulus" or
# "Lost&paradise" into "Love¬hing", "Sirius®ulus" and "Lost¶dise". What
# Ficary wrote into its HTML always has the semicolon.
_WELL_FORMED_REFERENCE = re.compile(r"&(?:#[0-9]+|#[xX][0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);")


def _decode_text(value):
    """``value`` with its well-formed HTML character references decoded when it is text that has any; anything else as it is."""
    if isinstance(value, str) and "&" in value:
        return _WELL_FORMED_REFERENCE.sub(lambda reference: html.unescape(reference.group(0)), value)
    return value


def _decode_character_references(raw: dict) -> None:
    """Decode HTML character references in the stories' titles, authors and fandoms, in place.

    Before 2.21.0 an HTML story's details were read from its file without decoding them, so "Firebird's Fury" was stored as "Firebird&#39;s Fury", and the story list and the update lines read it out that way (Matt, 2026-12-01). The reader decodes them now; this puts right what earlier versions stored, with no rescan, once: an index already put right is marked, and kept as it is."""
    if raw.get(_DECODED_MARK):
        return
    raw[_DECODED_MARK] = True
    for library in raw.get("libraries", {}).values():
        stories = library.get("stories")
        if isinstance(stories, dict):
            entries = list(stories.values())
        else:
            entries = []
        untrackable = library.get("untrackable")
        if isinstance(untrackable, list):
            entries.extend(untrackable)
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            for field in _DECODED_TEXT_FIELDS:
                if field in entry:
                    entry[field] = _decode_text(entry[field])
            fandoms = entry.get("fandoms")
            if isinstance(fandoms, list):
                entry["fandoms"] = [_decode_text(fandom) for fandom in fandoms]


def _migrate_non_canonical_keys(raw: dict) -> None:
    """Re-key each library's ``stories`` dict by canonical URL.

    Indexes written by 1.20.x and earlier keyed entries by whatever
    source URL the parser pulled out of the file, including the
    ``/s/N/`` and ``/s/N/1/`` variants FFN uses. When two files for
    the same story happened to carry different URL shapes, both landed
    as separate entries — silently doubling up. ``canonical_url`` now
    collapses them, so on load we re-key the stored entries in place
    and merge any collisions via :func:`_merge_secondary_into_primary`.

    Collision merge preserves tracking state (``last_probed``,
    ``remote_chapter_count``, ``chapter_hashes``, ``duplicate_relpaths``)
    that an earlier version of this migration silently dropped from the
    loser — see :func:`_merge_secondary_into_primary` for the field-by-
    field policy.
    """
    # Imported locally because sites.py imports scraper modules that
    # pull in heavy dependencies; keeping the import out of module
    # scope avoids paying that cost on every library-tool invocation.
    from ..sites import canonical_url

    for lib in raw.get("libraries", {}).values():
        stories = lib.get("stories", {})
        if not isinstance(stories, dict):
            continue
        rekeyed: dict[str, dict] = {}
        for old_key, entry in stories.items():
            new_key = canonical_url(old_key) or old_key
            if _is_idless_forum_key(new_key):
                _warn_idless_forum_entry(new_key, entry)
                continue
            existing = rekeyed.get(new_key)
            if existing is None:
                rekeyed[new_key] = entry
                continue
            primary, secondary = _pick_primary_entry(existing, entry)
            _merge_secondary_into_primary(primary, secondary)
            rekeyed[new_key] = primary
        lib["stories"] = rekeyed


# A correctly canonicalised Tapatalk topic URL always carries its topic
# id in ``?t=<N>``. Anything else under ``/groups/<board>/`` is the
# id-less wreckage described in :func:`_is_idless_forum_key`.
_TAPATALK_CANONICAL_TOPIC_RE = re.compile(
    r"^https://www\.tapatalk\.com/groups/[^/]+/viewtopic\.php\?t=\d+$", re.I,
)


def _is_idless_forum_key(key: str) -> bool:
    """True for an index key that names a site but no particular story.

    Before the Tapatalk canonicalisation rule existed, ``canonical_url``
    dropped the query string from a Mousepad topic URL, so every story
    on the board canonicalised to the bare ``.../viewtopic.php``. The
    index is keyed by that string, so the whole board collapsed into a
    single entry and each further story was filed as that entry's
    duplicate rather than tracked in its own right.

    Such a key cannot be repaired in place — the topic id it needed is
    simply not in it. The entry is dropped here and the library scan
    rebuilds it correctly from the URL embedded in each file, which is
    the same path a first-time scan takes.
    """
    if "tapatalk.com" not in key.lower():
        return False
    return not _TAPATALK_CANONICAL_TOPIC_RE.match(key)


def _warn_idless_forum_entry(key: str, entry: dict) -> None:
    """Name every file the dropped entry was standing in for.

    Dropping an index entry silently would read to the user as stories
    vanishing from the library, so this says what went, why, and what
    to do about it. The files themselves are untouched on disk.
    """
    affected = [entry.get("relpath")] + list(
        entry.get("duplicate_relpaths") or []
    )
    names = [a for a in affected if a]
    logger.warning(
        "Library index: dropping the forum entry %r, which had collapsed "
        "%d file(s) onto one untrackable record: %s. Re-scan the library "
        "to track each story separately.",
        key, len(names), ", ".join(names) or "(none recorded)",
    )


def _merge_secondary_into_primary(primary: dict, secondary: dict) -> None:
    """Merge tracking fields from ``secondary`` into ``primary`` after a
    migration-time collision.

    The primary was chosen by :func:`_pick_primary_entry` as the
    higher-completeness entry; its identity fields (``relpath``,
    ``title``, ``author``, ``fandoms``, ``adapter``, ``format``,
    ``chapter_count``) are retained. Tracking fields are merged
    conservatively so we don't lose ground truth from either side:

    * ``duplicate_relpaths`` — union of primary's, secondary's, and
      secondary.relpath itself, minus the primary's own relpath.
    * ``last_probed`` / ``remote_chapter_count`` — taken from whichever
      entry has the newer ``last_probed`` (treating absent as oldest).
      They travel together because they're written in lockstep by
      :meth:`mark_probed`.
    * ``chapter_hashes`` — if primary has none and secondary does, adopt
      secondary's. If both have non-empty differing lists, keep the
      primary's and log WARNING so the migration is observable. Never
      silently drop the loser's hashes without surfacing the conflict.
    """
    primary_rel = primary.get("relpath")

    dupes = primary.setdefault("duplicate_relpaths", [])
    candidate_rel = secondary.get("relpath")
    if (
        candidate_rel
        and candidate_rel not in dupes
        and candidate_rel != primary_rel
    ):
        dupes.append(candidate_rel)
    for rel in secondary.get("duplicate_relpaths") or []:
        if rel and rel not in dupes and rel != primary_rel:
            dupes.append(rel)
    if not dupes:
        primary.pop("duplicate_relpaths", None)

    primary_lp = primary.get("last_probed") or ""
    secondary_lp = secondary.get("last_probed") or ""
    if secondary_lp and secondary_lp > primary_lp:
        primary["last_probed"] = secondary_lp
        if "remote_chapter_count" in secondary:
            primary["remote_chapter_count"] = secondary["remote_chapter_count"]
        else:
            primary.pop("remote_chapter_count", None)

    primary_hashes = primary.get("chapter_hashes")
    secondary_hashes = secondary.get("chapter_hashes")
    if not primary_hashes and secondary_hashes:
        primary["chapter_hashes"] = list(secondary_hashes)
    elif (
        primary_hashes
        and secondary_hashes
        and list(primary_hashes) != list(secondary_hashes)
    ):
        logger.warning(
            "migration: conflicting chapter_hashes for collapsed entry "
            "%r; keeping primary's (%d chapters), discarding secondary's "
            "(%d chapters); silent-edit detection may need re-bootstrap "
            "for this story",
            primary_rel or "?",
            len(primary_hashes),
            len(secondary_hashes),
        )


def _entry_completeness_score(entry: dict) -> int:
    """Score a story entry by how much metadata it has.

    Used to decide which of two colliding entries keeps the primary
    ``relpath`` when merging — prefer the one with more fields
    populated rather than defaulting to whichever was scanned first.
    """
    fields = ("title", "author", "chapter_count", "rating", "status")
    return sum(1 for f in fields if entry.get(f))


def _pick_primary_entry(a: dict, b: dict) -> tuple[dict, dict]:
    """Return ``(primary, secondary)`` for two entries that collided.

    Higher-completeness wins; ties go to ``a`` (which was inserted
    first in the walk) so the merge is deterministic.
    """
    if _entry_completeness_score(b) > _entry_completeness_score(a):
        return b, a
    return a, b
