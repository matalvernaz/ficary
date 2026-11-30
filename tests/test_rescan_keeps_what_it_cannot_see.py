"""A rescan keeps the stories in a folder it could not read, and what
every story's entry holds that its file does not say.

Library > Rescan Library Folders clears each library's entries from the
index and records again what it finds, so a story whose file has gone
leaves the list. It finds stories by walking the folders, and a folder
the walk could not list (no permission, a network share gone for a
moment) was passed over without a word. Every story the index had in it
was then left out, its adult and abandoned marks and the date it was
added going with it, although its file was very likely still there.
When the library folder itself could not be listed, that was the whole
library, saved empty.

A file the scan could not read was already kept as it was. A folder now
is too, and is named among what could not be read. A folder the index
had no story in is passed over as before: a library at the top of a
drive has system folders no one can list, and naming them on every
rescan would say nothing useful.

Clearing also took away what nothing in a story's file says again: the
adult and abandoned marks the user set, the date it was added, what the
update check last learnt about it. The index keeps those when a story is
recorded over an entry it already has, but a rescan clears every entry
first, so a rescan of a library that could be read in full wiped them
from every story. Those tests need no locked folder.

The folders are locked for real, which needs a system where an ordinary
user can be refused a folder: those tests skip themselves on Windows and
when run as root.
"""

from __future__ import annotations

import os
import stat
import time
from pathlib import Path

import pytest

pytest.importorskip("ebooklib")

from ficary.exporters import export_epub  # noqa: E402
from ficary.library.index import LibraryIndex  # noqa: E402
from ficary.library.scanner import scan  # noqa: E402
from ficary.models import Chapter, Story  # noqa: E402

needs_a_lockable_folder = pytest.mark.skipif(
    os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="needs a folder an ordinary user can be refused",
)

WHAT_THE_FILE_DOES_NOT_SAY = {
    "adult": True,
    "abandoned_at": "2026-01-01T00:00:00Z",
    "added_at": "2025-05-05T00:00:00Z",
    "last_probed": "2026-02-02T00:00:00Z",
    "remote_chapter_count": 9,
    "chapter_hashes": ["one", "two"],
}


def _book(folder: Path, number: int, title: str) -> Path:
    """Write a made-up story into ``folder`` and return its file."""
    folder.mkdir(parents=True, exist_ok=True)
    story = Story(
        id=number, title=title, author="Someone", summary="",
        url=f"https://www.fanfiction.net/s/{number}/1/",
        chapters=[Chapter(number=1, title="One", html="<p>A line of the story.</p>")],
    )
    return Path(export_epub(story, str(folder)))


def _entries(index_path: Path, library: Path) -> dict:
    """The index's entries for ``library``, by title."""
    return {
        entry["title"]: entry
        for _url, entry in LibraryIndex.load(index_path).stories_in(library)
    }


def _mark(index_path: Path, library: Path, title: str, **marks) -> None:
    """Set ``marks`` on the entry for ``title``, as the story list does."""
    index = LibraryIndex.load(index_path)
    for _url, entry in index.stories_in(library):
        if entry["title"] == title:
            entry.update(marks)
    index.save()


class _Locked:
    """``folder`` refuses to be listed while the block runs."""

    def __init__(self, folder: Path):
        self.folder = folder

    def __enter__(self):
        self.mode = stat.S_IMODE(self.folder.stat().st_mode)
        self.folder.chmod(0)
        return self.folder

    def __exit__(self, *exc_info):
        self.folder.chmod(self.mode)


@pytest.fixture
def library(tmp_path):
    """A library of two folders, a story in each and one more whose file
    has gone since it was indexed."""
    root = tmp_path / "lib"
    index_path = tmp_path / "idx.json"
    _book(root / "Readable", 1, "Kept Because It Is There")
    _book(root / "Locked", 2, "In The Locked Folder")
    gone = _book(root / "Readable", 3, "Deleted Since")
    scan(root, index_path=index_path, clear_existing=True, abandoned_after_days=0)
    _mark(index_path, root, "In The Locked Folder", adult=True, abandoned_at="2026-01-01T00:00:00Z", added_at="2025-05-05T00:00:00Z")
    gone.unlink()
    return root.resolve(), index_path


@needs_a_lockable_folder
def test_a_folder_that_cannot_be_listed_keeps_its_stories_and_their_marks(library):
    root, index_path = library
    before = _entries(index_path, root)["In The Locked Folder"]

    with _Locked(root / "Locked"):
        result = scan(root, index_path=index_path, clear_existing=True, abandoned_after_days=0)

    after = _entries(index_path, root)
    assert sorted(after) == ["In The Locked Folder", "Kept Because It Is There"], "the deleted one still goes"
    assert after["In The Locked Folder"] == before, "marks, dates and all"
    assert result.errors == 1
    assert result.error_files == [(
        root / "Locked",
        "the folder could not be listed (Permission denied); 1 story in it kept as before",
    )]


@needs_a_lockable_folder
def test_a_story_seen_elsewhere_is_not_put_back_where_it_was(library):
    """Its file was moved out of the locked folder before the rescan. The
    scan records it where it is now, and that is what stays."""
    root, index_path = library
    old_file = next((root / "Locked").glob("*.epub"))
    new_file = root / "Readable" / old_file.name
    old_file.rename(new_file)
    # Something else in the locked folder, so it still has a story the
    # index knows of.
    _book(root / "Locked", 4, "Also In The Locked Folder")
    scan(root, index_path=index_path, abandoned_after_days=0)

    with _Locked(root / "Locked"):
        scan(root, index_path=index_path, clear_existing=True, abandoned_after_days=0)

    moved = _entries(index_path, root)["In The Locked Folder"]
    assert moved["relpath"] == str(Path("Readable") / old_file.name)
    # Its marks are its own, wherever its file is now.
    assert moved["adult"] is True and moved["abandoned_at"] == "2026-01-01T00:00:00Z"
    # Whether the file in the locked folder was moved or copied cannot be
    # told without looking, so it stays listed as a copy until it can.
    assert moved["duplicate_relpaths"] == [str(Path("Locked") / old_file.name)]


@needs_a_lockable_folder
def test_a_library_folder_that_cannot_be_listed_keeps_every_story(library):
    root, index_path = library
    before = _entries(index_path, root)

    with _Locked(root):
        result = scan(root, index_path=index_path, clear_existing=True, abandoned_after_days=0)

    assert _entries(index_path, root) == before, "not saved empty"
    assert result.error_files == [(
        root,
        "the folder could not be listed (Permission denied); 3 stories in it kept as before",
    )]


@needs_a_lockable_folder
def test_a_folder_the_index_has_no_story_in_is_passed_over_as_before(library):
    root, index_path = library
    (root / "System Folder").mkdir()

    with _Locked(root / "System Folder"):
        result = scan(root, index_path=index_path, clear_existing=True, abandoned_after_days=0)

    assert result.errors == 0
    assert result.error_files == []
    assert sorted(_entries(index_path, root)) == ["In The Locked Folder", "Kept Because It Is There"]


@needs_a_lockable_folder
def test_a_scan_that_adds_without_clearing_is_unchanged(library):
    """Only a scan that clears the index first can lose anything."""
    root, index_path = library
    before = _entries(index_path, root)["In The Locked Folder"]

    with _Locked(root / "Locked"):
        result = scan(root, index_path=index_path, abandoned_after_days=0)

    assert _entries(index_path, root)["In The Locked Folder"] == before
    assert result.error_files == []


# ── What a story's file does not say ─────────────────────────────


def test_a_rescan_keeps_each_storys_marks_and_dates(library):
    """Every folder readable. This wiped them from every story."""
    root, index_path = library
    _mark(index_path, root, "Kept Because It Is There", **WHAT_THE_FILE_DOES_NOT_SAY)

    scan(root, index_path=index_path, clear_existing=True, abandoned_after_days=0)

    kept = _entries(index_path, root)["Kept Because It Is There"]
    assert {key: kept.get(key) for key in WHAT_THE_FILE_DOES_NOT_SAY} == WHAT_THE_FILE_DOES_NOT_SAY


def test_a_rescan_does_not_bring_back_a_mark_taken_off(library):
    root, index_path = library
    index = LibraryIndex.load(index_path)
    for _url, entry in index.stories_in(root):
        if entry["title"] == "In The Locked Folder":
            del entry["abandoned_at"]
    index.save()

    scan(root, index_path=index_path, clear_existing=True, abandoned_after_days=0)

    assert "abandoned_at" not in _entries(index_path, root)["In The Locked Folder"]


def test_a_copy_that_has_gone_is_not_kept_as_a_copy(library):
    """What the walk could see is the truth: a copy deleted from a
    readable folder is no longer listed as one."""
    root, index_path = library
    copy = root / "Readable" / "A Copy.epub"
    original = next((root / "Readable").glob("Kept Because*.epub"))
    copy.write_bytes(original.read_bytes())
    scan(root, index_path=index_path, abandoned_after_days=0)
    assert _entries(index_path, root)["Kept Because It Is There"]["duplicate_relpaths"] == [str(Path("Readable") / "A Copy.epub")]
    copy.unlink()

    scan(root, index_path=index_path, clear_existing=True, abandoned_after_days=0)

    assert not _entries(index_path, root)["Kept Because It Is There"].get("duplicate_relpaths")


# ── Copies, and books with no address, in a folder that cannot be listed ──


@needs_a_lockable_folder
def test_a_locked_copy_keeps_the_storys_marks_and_stays_listed_as_a_copy(library):
    """The story's entry was the copy in the locked folder, and a second
    copy is in a readable one. The readable copy is what the walk finds;
    the marks and the locked copy were both lost."""
    root, index_path = library
    locked_copy = next((root / "Locked").glob("*.epub"))
    readable_copy = root / "Readable" / "Second Copy.epub"
    readable_copy.write_bytes(locked_copy.read_bytes())

    with _Locked(root / "Locked"):
        result = scan(root, index_path=index_path, clear_existing=True, abandoned_after_days=0)

    entry = _entries(index_path, root)["In The Locked Folder"]
    assert entry["relpath"] == str(Path("Readable") / "Second Copy.epub")
    assert entry["duplicate_relpaths"] == [str(Path("Locked") / locked_copy.name)]
    assert entry["adult"] is True and entry["added_at"] == "2025-05-05T00:00:00Z"
    assert result.error_files == [(
        root / "Locked",
        "the folder could not be listed (Permission denied); 1 story in it kept as before",
    )]


@needs_a_lockable_folder
def test_a_story_whose_only_seen_copy_has_gone_keeps_the_one_it_could_not_see(library):
    """Its entry was in a readable folder and has been deleted; a copy is
    in the locked folder. That copy becomes its place."""
    root, index_path = library
    first = next((root / "Readable").glob("Kept Because*.epub"))
    locked_copy = root / "Locked" / "Locked Copy.epub"
    locked_copy.write_bytes(first.read_bytes())
    scan(root, index_path=index_path, abandoned_after_days=0)
    first.unlink()

    with _Locked(root / "Locked"):
        scan(root, index_path=index_path, clear_existing=True, abandoned_after_days=0)

    entry = _entries(index_path, root)["Kept Because It Is There"]
    assert entry["relpath"] == str(Path("Locked") / "Locked Copy.epub")
    assert not entry.get("duplicate_relpaths")


@needs_a_lockable_folder
def test_a_book_with_no_address_in_a_locked_folder_is_kept(library):
    """A file the scan could not tie to a story on a site is listed apart,
    and was dropped from that list the same way."""
    root, index_path = library
    (root / "Locked" / "No Address.txt").write_text("A story with nothing to say where it came from.", encoding="utf-8")
    scan(root, index_path=index_path, abandoned_after_days=0)
    before = [entry for entry in LibraryIndex.load(index_path).untrackable_in(root) if entry["relpath"].startswith("Locked")]
    assert before, "the book is listed apart to start with"

    with _Locked(root / "Locked"):
        result = scan(root, index_path=index_path, clear_existing=True, abandoned_after_days=0)

    after = [entry for entry in LibraryIndex.load(index_path).untrackable_in(root) if entry["relpath"].startswith("Locked")]
    assert after == before
    assert result.error_files == [(
        root / "Locked",
        "the folder could not be listed (Permission denied); 2 stories in it kept as before",
    )]


@needs_a_lockable_folder
def test_with_old_stories_marked_abandoned_a_locked_folder_does_not_stop_the_rescan(library):
    """Marking stories abandoned after so many days looks at each file.
    A story put back from a locked folder made that look fail, the whole
    rescan with it, before anything was saved."""
    root, index_path = library
    index = LibraryIndex.load(index_path)
    for _url, entry in index.stories_in(root):
        entry.pop("abandoned_at", None)
    index.save()

    with _Locked(root / "Locked"):
        result = scan(root, index_path=index_path, clear_existing=True, abandoned_after_days=1)

    after = _entries(index_path, root)
    assert sorted(after) == ["In The Locked Folder", "Kept Because It Is There"], "saved, the deleted story pruned"
    assert result.error_files[0][0] == root / "Locked"


# ── An address given by hand ────────────────────────────────────


def test_an_address_given_by_hand_is_kept(library):
    """Review Ambiguous ties a file that names no story to one on a site.
    The file still names none, so a rescan listed it as unidentified
    again and the address was gone."""
    from ficary.library.review import promote_untrackable

    root, index_path = library
    (root / "Readable" / "No Address.txt").write_text("A story with nothing to say where it came from.", encoding="utf-8")
    scan(root, index_path=index_path, abandoned_after_days=0)
    index = LibraryIndex.load(index_path)
    relpath = str(Path("Readable") / "No Address.txt")
    assert promote_untrackable(index, root, relpath, "https://www.fanfiction.net/s/77/1/").ok
    index = LibraryIndex.load(index_path)
    for _url, entry in index.stories_in(root):
        if entry["relpath"] == relpath:
            entry["adult"] = True
    index.save()
    given_before = [url for url, entry in LibraryIndex.load(index_path).stories_in(root) if entry["relpath"] == relpath]
    assert len(given_before) == 1

    scan(root, index_path=index_path, clear_existing=True, abandoned_after_days=0)

    index = LibraryIndex.load(index_path)
    given = [(url, entry) for url, entry in index.stories_in(root) if entry["relpath"] == relpath]
    assert [url for url, _entry in given] == given_before
    assert given[0][1]["adult"] is True
    assert relpath not in [entry["relpath"] for entry in index.untrackable_in(root)], "not listed apart as well"


# ── Rescan from the Library menu, start to end ───────────────────


def _wait_until(condition, seconds: float = 30.0) -> bool:
    """Hand out what other threads have asked the window to do, until
    ``condition`` holds or ``seconds`` pass."""
    import wx

    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        wx.GetApp().ProcessPendingEvents()
        time.sleep(0.02)
    wx.GetApp().ProcessPendingEvents()
    return condition()


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="builds a real window (run under xvfb-run -a)")
def test_rescan_from_the_library_menu_keeps_marks_set_in_the_story_list(wx_app, tmp_path):
    """The real menu item, the real list, a real scan on its own thread,
    and the library index the program uses (a test's own, here)."""
    from ficary import gui
    from ficary import prefs as prefs_module

    root = (tmp_path / "lib").resolve()
    _book(root / "Fandom", 1, "Marked In The List")
    _book(root / "Fandom", 2, "Left As It Was")
    scan(root, abandoned_after_days=0)
    frame = gui.MainFrame()
    spoken: list = []
    frame._announce = spoken.append
    try:
        frame.prefs.set(prefs_module.KEY_LIBRARY_PATH, str(root))
        panel = frame.library_panel
        panel.reload()

        def the_marked_one():
            return next(row for row in panel._rows if row.title == "Marked In The List")

        panel._toggle_story_abandoned(the_marked_one())
        panel._toggle_story_adult(the_marked_one())
        marked = {url: entry for url, entry in LibraryIndex.load().stories_in(root)}
        assert any(entry.get("adult") and entry.get("abandoned_at") for entry in marked.values())

        frame._on_rescan_library_menu(None)
        assert _wait_until(lambda: not panel._rescan_running), "the rescan ended"

        after = {entry["title"]: entry for _url, entry in LibraryIndex.load().stories_in(root)}
        assert after["Marked In The List"]["adult"] is True
        assert after["Marked In The List"]["abandoned_at"]
        assert panel.count_ctrl.GetLabel() == "Rescan finished: 2 stories in the library."
        assert spoken[-1] == "Rescan finished: 2 stories in the library."
    finally:
        frame._clip_timer.Stop()
        frame.Destroy()
