"""Atomic-write helper — correctness and crash-resilience."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from ficary.atomic import (
    atomic_path,
    atomic_write_bytes,
    atomic_write_text,
    read_text_between_saves,
)


class TestAtomicWriteText:
    def test_writes_full_content(self, tmp_path):
        target = tmp_path / "out.txt"
        atomic_write_text(target, "hello world\n")
        assert target.read_text(encoding="utf-8") == "hello world\n"

    def test_replaces_existing_file(self, tmp_path):
        target = tmp_path / "out.txt"
        target.write_text("stale contents")
        atomic_write_text(target, "fresh contents")
        assert target.read_text(encoding="utf-8") == "fresh contents"

    def test_creates_parent_directory(self, tmp_path):
        target = tmp_path / "nested" / "deeper" / "out.txt"
        atomic_write_text(target, "hi")
        assert target.read_text(encoding="utf-8") == "hi"

    def test_no_tmp_file_left_on_success(self, tmp_path):
        target = tmp_path / "out.txt"
        atomic_write_text(target, "content")
        tmps = [
            p.name for p in tmp_path.iterdir()
            if p.name != "out.txt" and not p.is_dir()
        ]
        assert tmps == []

    def test_unicode_content(self, tmp_path):
        target = tmp_path / "out.txt"
        atomic_write_text(target, "hello 世界 — 日本語")
        assert target.read_text(encoding="utf-8") == "hello 世界 — 日本語"


class TestAtomicWriteBytes:
    def test_writes_full_bytes(self, tmp_path):
        target = tmp_path / "out.bin"
        atomic_write_bytes(target, b"\x00\x01\x02\xff")
        assert target.read_bytes() == b"\x00\x01\x02\xff"

    def test_empty_payload_is_allowed(self, tmp_path):
        target = tmp_path / "out.bin"
        atomic_write_bytes(target, b"")
        assert target.read_bytes() == b""


class TestAtomicPathContext:
    def test_swaps_in_on_success(self, tmp_path):
        target = tmp_path / "out.zip"
        with atomic_path(target) as tmp:
            tmp.write_bytes(b"PK\x03\x04 ... fake zip ...")
        assert target.read_bytes() == b"PK\x03\x04 ... fake zip ..."

    def test_no_target_written_on_exception(self, tmp_path):
        target = tmp_path / "out.zip"
        target.write_bytes(b"original")
        with pytest.raises(RuntimeError):
            with atomic_path(target) as tmp:
                tmp.write_bytes(b"partial write")
                raise RuntimeError("boom mid-write")
        # Original stays intact.
        assert target.read_bytes() == b"original"
        # Tmp file was cleaned up.
        tmps = [p for p in tmp_path.iterdir() if p.name != "out.zip"]
        assert tmps == []

    def test_tmp_path_is_in_same_directory_as_target(self, tmp_path):
        """Same-directory is required for the rename to be atomic on
        POSIX (cross-filesystem renames degrade to copy+unlink)."""
        target = tmp_path / "sub" / "out.txt"
        target.parent.mkdir()
        with atomic_path(target) as tmp:
            assert tmp.parent == target.parent
            tmp.write_text("x")

    def test_tmp_file_is_removed_on_exit_even_after_manual_replace(
        self, tmp_path,
    ):
        """If the caller somehow renames the tmp file themselves before
        the context exits, ``atomic_path`` should not fail noisily —
        just skip the final replace."""
        target = tmp_path / "out.txt"
        with pytest.raises(FileNotFoundError):
            with atomic_path(target) as tmp:
                tmp.write_text("x")
                os.unlink(tmp)  # simulate accidental cleanup
        # Target was never created; tmp is gone.
        assert not target.exists()


class TestInterruptSimulation:
    """We can't literally kill the process mid-write inside a test, but
    we can demonstrate that an exception raised after the tmp file was
    written (before the rename would have happened) leaves the
    existing target untouched and the tmp file cleaned up."""

    def test_original_file_preserved_on_writer_exception(self, tmp_path):
        target = tmp_path / "story.html"
        target.write_text("<html>old contents</html>")
        with pytest.raises(RuntimeError):
            with atomic_path(target) as tmp:
                tmp.write_text("<html>new partial")
                raise RuntimeError("simulated crash")
        assert target.read_text(encoding="utf-8") == "<html>old contents</html>"

    def test_no_tmp_left_behind_on_exception(self, tmp_path):
        target = tmp_path / "story.epub"
        target.write_text("existing")
        with pytest.raises(RuntimeError):
            with atomic_path(target) as tmp:
                tmp.write_text("partial")
                raise RuntimeError("crash")
        leftover = [p.name for p in tmp_path.iterdir() if p.name != "story.epub"]
        assert leftover == []


class TestPermissionPreservation:
    """``mkstemp`` creates files with mode 0600. Without explicit
    preservation, the atomic replace clobbers the target's prior mode
    — a shared NAS file becomes private and other tools (Plex,
    Calibre, the next ficary run under a different uid) lose read
    access. The fix mirrors the existing target's mode onto the temp
    before the rename.

    Skipped on Windows because ``chmod`` is mostly a no-op there and
    permission bits aren't the failure mode being protected."""

    def test_atomic_write_text_keeps_target_mode(self, tmp_path):
        if os.name == "nt":
            pytest.skip("POSIX permission semantics only")
        target = tmp_path / "out.txt"
        target.write_text("stale")
        os.chmod(target, 0o644)
        atomic_write_text(target, "fresh")
        mode = target.stat().st_mode & 0o777
        assert mode == 0o644

    def test_atomic_write_bytes_keeps_target_mode(self, tmp_path):
        if os.name == "nt":
            pytest.skip("POSIX permission semantics only")
        target = tmp_path / "out.bin"
        target.write_bytes(b"stale")
        os.chmod(target, 0o664)
        atomic_write_bytes(target, b"fresh")
        mode = target.stat().st_mode & 0o777
        assert mode == 0o664

    def test_atomic_path_keeps_target_mode(self, tmp_path):
        if os.name == "nt":
            pytest.skip("POSIX permission semantics only")
        target = tmp_path / "out.epub"
        target.write_bytes(b"stale")
        os.chmod(target, 0o644)
        with atomic_path(target) as tmp:
            tmp.write_bytes(b"fresh")
        mode = target.stat().st_mode & 0o777
        assert mode == 0o644

    def test_new_file_gets_secure_default(self, tmp_path):
        """When there's no pre-existing target, mkstemp's 0600 is the
        right default — we don't want to invent a permissive mode for
        a brand-new file."""
        if os.name == "nt":
            pytest.skip("POSIX permission semantics only")
        target = tmp_path / "brand-new.txt"
        atomic_write_text(target, "hi")
        mode = target.stat().st_mode & 0o777
        assert mode == 0o600


class TestAtomicPathReplaceFailure:
    """If ``os.replace`` fails on the success branch — Windows file
    lock, antivirus interception, target-directory permission flip —
    the temp file used to be orphaned because the cleanup only ran on
    the yield-exception path. Now both paths clean up."""

    def test_tmp_cleaned_when_replace_fails(self, tmp_path, monkeypatch):
        target = tmp_path / "out.epub"
        target.write_bytes(b"existing")

        import ficary.atomic as atomic_mod
        orig_replace = atomic_mod.os.replace

        def boom(src, dst):
            raise OSError("simulated replace failure")

        monkeypatch.setattr(atomic_mod.os, "replace", boom)

        with pytest.raises(OSError):
            with atomic_path(target) as tmp:
                tmp.write_bytes(b"new content")
        leftover = [p.name for p in tmp_path.iterdir() if p.name != "out.epub"]
        assert leftover == [], f"expected no temp leftovers, got {leftover}"

        # Sanity: the un-monkeypatched replace still works.
        monkeypatch.setattr(atomic_mod.os, "replace", orig_replace)
        with atomic_path(target) as tmp:
            tmp.write_bytes(b"recovered")
        assert target.read_bytes() == b"recovered"


class TestReplaceWhileTheTargetIsOpen:
    """Windows refuses to replace a file another thread or program has open, as the story list has the library index open for a moment while it reads it. Since 2026-12-04 the list reads it after every story a library update saves, while the update goes on saving."""

    @staticmethod
    def refused(monkeypatch, times: int) -> list:
        """``os.replace`` refuses the first ``times`` tries, as on Windows; returns the list of tries."""
        from ficary import atomic

        monkeypatch.setattr(atomic, "_REPLACE_IS_REFUSED_WHILE_OPEN", True)
        monkeypatch.setattr(atomic.time, "sleep", lambda seconds: None)
        real_replace = os.replace
        tries = []

        def replace(source, target):
            tries.append(target)
            if len(tries) <= times:
                raise PermissionError(5, "Access is denied")
            real_replace(source, target)

        monkeypatch.setattr(atomic.os, "replace", replace)
        return tries

    def test_a_write_refused_for_a_moment_gets_through(self, tmp_path, monkeypatch):
        target = tmp_path / "index.json"
        target.write_text("old")
        tries = self.refused(monkeypatch, times=2)

        atomic_write_text(target, "new")

        assert target.read_text(encoding="utf-8") == "new"
        assert len(tries) == 3

    def test_atomic_path_gets_through_too(self, tmp_path, monkeypatch):
        target = tmp_path / "book.epub"
        tries = self.refused(monkeypatch, times=1)

        with atomic_path(target) as temporary:
            Path(temporary).write_bytes(b"a book")

        assert target.read_bytes() == b"a book"
        assert len(tries) == 2

    def test_a_file_that_stays_locked_still_fails_and_leaves_no_temporary_file(self, tmp_path, monkeypatch):
        from ficary.atomic import REPLACE_TRIES_ON_WINDOWS

        target = tmp_path / "index.json"
        target.write_text("old")
        tries = self.refused(monkeypatch, times=1000)

        with pytest.raises(PermissionError):
            atomic_write_text(target, "new")

        assert len(tries) == REPLACE_TRIES_ON_WINDOWS
        assert target.read_text(encoding="utf-8") == "old"
        assert [path.name for path in tmp_path.iterdir()] == ["index.json"]

    def test_elsewhere_a_refusal_is_not_tried_again(self, tmp_path, monkeypatch):
        """On Linux and macOS a refusal is a real one: a folder without write permission."""
        from ficary import atomic

        self.refused(monkeypatch, times=1)
        monkeypatch.setattr(atomic, "_REPLACE_IS_REFUSED_WHILE_OPEN", False)

        with pytest.raises(PermissionError):
            atomic_write_text(tmp_path / "index.json", "new")


def test_reads_and_writes_are_tried_again_on_windows_alone():
    """Every other test here sets these for itself."""
    from ficary import atomic

    assert atomic._READ_IS_REFUSED_WHILE_REPLACED is (os.name == "nt")
    assert atomic._REPLACE_IS_REFUSED_WHILE_OPEN is (os.name == "nt")


class TestReadWhileTheFileIsReplaced:
    """Windows refuses to open a file for the moment a save puts its new copy in place, which the story list's reads of the library index meet during a library update (the Windows checks, 2026-12-04)."""

    @staticmethod
    def refused(monkeypatch, target: Path, times: int) -> list:
        """Reading ``target`` is refused the first ``times`` tries, as on Windows; returns the list of tries."""
        from ficary import atomic

        monkeypatch.setattr(atomic, "_READ_IS_REFUSED_WHILE_REPLACED", True)
        monkeypatch.setattr(atomic.time, "sleep", lambda seconds: None)
        reading = Path.read_text
        tries = []

        def read_text(self, *args, **kwargs):
            if self == target:
                tries.append(self)
                if len(tries) <= times:
                    raise PermissionError(13, "Permission denied")
            return reading(self, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", read_text)
        return tries

    def test_a_read_refused_for_a_moment_gets_through(self, tmp_path, monkeypatch):
        target = tmp_path / "index.json"
        target.write_text("saved", encoding="utf-8")
        tries = self.refused(monkeypatch, target, times=2)

        assert read_text_between_saves(target) == "saved"
        assert len(tries) == 3

    def test_a_file_that_stays_locked_still_fails(self, tmp_path, monkeypatch):
        from ficary.atomic import READ_TRIES_ON_WINDOWS

        target = tmp_path / "index.json"
        target.write_text("saved", encoding="utf-8")
        tries = self.refused(monkeypatch, target, times=READ_TRIES_ON_WINDOWS)

        with pytest.raises(PermissionError):
            read_text_between_saves(target)
        assert len(tries) == READ_TRIES_ON_WINDOWS

    def test_elsewhere_a_refusal_is_not_tried_again(self, tmp_path, monkeypatch):
        from ficary import atomic

        target = tmp_path / "index.json"
        target.write_text("saved", encoding="utf-8")
        tries = self.refused(monkeypatch, target, times=1)
        monkeypatch.setattr(atomic, "_READ_IS_REFUSED_WHILE_REPLACED", False)

        with pytest.raises(PermissionError):
            read_text_between_saves(target)
        assert len(tries) == 1

    def test_the_library_index_is_read_this_way(self, tmp_path, monkeypatch):
        """A refused read made the whole library look empty: LibraryIndex.load gives an empty index, with saves blocked, for a file it can't open."""
        import json

        from ficary.library.index import SCHEMA_VERSION, LibraryIndex

        library = tmp_path / "Library"
        path = tmp_path / "library_index.json"
        url = "https://www.fanfiction.net/s/1"
        path.write_text(json.dumps({
            "version": SCHEMA_VERSION,
            "libraries": {str(library): {"stories": {url: {"relpath": "A.epub", "title": "A"}}, "untrackable": []}},
        }), encoding="utf-8")
        tries = self.refused(monkeypatch, path, times=1)

        loaded = LibraryIndex.load(path)

        assert len(tries) == 2
        assert url in dict(loaded.stories_in(library))


@pytest.mark.skipif(sys.platform != "win32", reason="Only Windows refuses to replace a file that is open")
def test_on_windows_a_file_open_for_a_moment_no_longer_fails_the_write(tmp_path):
    """The real thing, no stand-ins: Windows refuses ``os.replace`` while a reader has the target open, and the write gets through once the reader lets go."""
    import threading

    target = tmp_path / "index.json"
    target.write_text("old", encoding="utf-8")
    other = tmp_path / "other.json"
    other.write_text("other", encoding="utf-8")
    reader = open(target, encoding="utf-8")
    try:
        with pytest.raises(PermissionError):
            os.replace(other, target)
    finally:
        reader.close()

    reader = open(target, encoding="utf-8")
    threading.Timer(0.15, reader.close).start()
    atomic_write_text(target, "new")

    assert target.read_text(encoding="utf-8") == "new"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own refusal is the question")
def test_on_windows_a_file_read_while_it_is_saved_over_and_over_is_never_refused(tmp_path, monkeypatch):
    """The other side of the test above, and the reason for read_text_between_saves. Windows refuses to open a file for the moment a save puts its new copy in place: first run 2026-12-04, reading with Path.read_text, 222 of about 15,000 reads were refused over 203 saves. A refused read of the library index made the story list show an empty library until its next refresh, and the list reads the index while an update saves it. Here a reader and a writer each go as fast as it can for two seconds, and no read is refused in the end."""
    import json
    import threading
    import time

    target = tmp_path / "index.json"
    padding = "x" * 50_000
    atomic_write_text(target, json.dumps({"save": 0, "padding": padding}))
    # Every refusal Windows makes, counted underneath the read that tries again.
    tried_again = []
    reading = Path.read_text

    def read_counting_refusals(self, *args, **kwargs):
        try:
            return reading(self, *args, **kwargs)
        except PermissionError:
            tried_again.append(1)
            raise

    monkeypatch.setattr(Path, "read_text", read_counting_refusals)
    stop = threading.Event()
    refused_reads = []
    reads = 0

    def read_over_and_over():
        nonlocal reads
        while not stop.is_set():
            try:
                json.loads(read_text_between_saves(target))
            except Exception as exc:  # noqa: BLE001 - every kind is a failure here
                refused_reads.append(repr(exc))
                continue
            reads += 1

    reader = threading.Thread(target=read_over_and_over, daemon=True)
    reader.start()
    saves = 0
    refused_saves = []
    ends = time.monotonic() + 2.0
    try:
        while time.monotonic() < ends:
            try:
                atomic_write_text(target, json.dumps({"save": saves + 1, "padding": padding}))
            except PermissionError as exc:
                refused_saves.append(repr(exc))
                continue
            saves += 1
    finally:
        stop.set()
        reader.join(5)

    print(f"{saves} saves and {reads} reads in two seconds; Windows refused {len(tried_again)} reads, tried again; refused in the end: {len(refused_reads)} reads, {len(refused_saves)} saves")
    assert refused_reads[:3] == []
    assert refused_saves[:3] == []
    assert saves > 10
    assert reads > 10
