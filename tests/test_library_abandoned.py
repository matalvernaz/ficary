"""Tests for the abandoned-WIP detection + skip mechanism.

Covers the three public operations:

* :func:`ficary.library.mark_abandoned` — auto-sweep criteria
  (WIP + no update on its site for the threshold) and the
  sticky-marking invariant.
* :func:`ficary.library.revive_abandoned` — single-URL and whole-
  root clears.
* :func:`ficary.library.list_abandoned` — the read-back surface
  the CLI and GUI both render.

Plus the integration with ``build_refresh_queue`` (abandoned
entries drop out of the probe queue) and with the scanner
(``abandoned_after_days`` runs the sweep inline at scan time).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from ficary.library import (
    list_abandoned,
    mark_abandoned,
    mark_abandoned_urls,
    revive_abandoned,
)
from ficary.library.index import LibraryIndex
from ficary.library.refresh import build_refresh_queue
from ficary.library.scanner import scan

from .library_fixtures import ficary_epub


def _idx_path(tmp_path: Path) -> Path:
    return tmp_path / "idx.json"


def _age_file(path: Path, days: float) -> None:
    """Backdate both access and modification times so the mtime-
    based abandoned check sees the file as stale. Same pattern as
    the stale-complete gate tests use."""
    current = path.stat().st_mtime
    target = current - days * 86400
    os.utime(path, (target, target))


# ── mark_abandoned ───────────────────────────────────────────────


def test_mark_abandoned_marks_stale_wip(tmp_path: Path):
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(
        lib, title="Stale WIP",
        url="https://www.fanfiction.net/s/1/1/",
        status="In-Progress",
        updated=_days_ago(800),
    )
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)

    idx = LibraryIndex.load(_idx_path(tmp_path))
    report = mark_abandoned(idx, lib, days=365)
    idx.save()

    assert report.newly_marked_count == 1
    assert report.kept_complete == 0
    assert report.kept_fresh == 0
    reloaded = LibraryIndex.load(_idx_path(tmp_path))
    [(_url, entry)] = list(reloaded.stories_in(lib))
    assert entry.get("abandoned_at")


def test_mark_abandoned_leaves_complete_alone(tmp_path: Path):
    """Complete fics are the stale-complete feature's domain. A
    completed work is by definition not abandoned — the author
    finished it. Regression guard so a careless threshold doesn't
    mark finished fics as abandoned."""
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(
        lib, title="Old Complete",
        url="https://www.fanfiction.net/s/2/1/",
        status="Complete",
        updated=_days_ago(800),
    )
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)

    idx = LibraryIndex.load(_idx_path(tmp_path))
    report = mark_abandoned(idx, lib, days=365)
    assert report.newly_marked_count == 0
    assert report.kept_complete == 1


def test_mark_abandoned_leaves_fresh_wip_alone(tmp_path: Path):
    """A WIP that updated on its site lately stays active. The
    threshold is about authors who walked away."""
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(
        lib, title="Fresh WIP",
        url="https://www.fanfiction.net/s/3/1/",
        status="In-Progress",
        updated=_days_ago(30),
    )
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)

    idx = LibraryIndex.load(_idx_path(tmp_path))
    report = mark_abandoned(idx, lib, days=365)
    assert report.newly_marked_count == 0
    assert report.kept_fresh == 1


def test_mark_abandoned_sticky_does_not_rewrite(tmp_path: Path):
    """Re-running the sweep must not bump the ``abandoned_at``
    timestamp on already-marked entries — otherwise every scan
    would lose the original mark date, which is the only signal a
    user has for "when did I declare this dead"."""
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(
        lib, title="Sticky",
        url="https://www.fanfiction.net/s/4/1/",
        status="In-Progress",
        updated=_days_ago(800),
    )
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)

    idx = LibraryIndex.load(_idx_path(tmp_path))
    first = mark_abandoned(idx, lib, days=365)
    idx.save()
    first_stamp = [
        e["abandoned_at"] for _u, e in LibraryIndex.load(_idx_path(tmp_path)).stories_in(lib)
    ][0]

    idx2 = LibraryIndex.load(_idx_path(tmp_path))
    second = mark_abandoned(idx2, lib, days=365)
    assert second.newly_marked_count == 0
    assert second.already_marked == 1
    second_stamp = [
        e["abandoned_at"] for _u, e in LibraryIndex.load(_idx_path(tmp_path)).stories_in(lib)
    ][0]
    assert first_stamp == second_stamp


def test_mark_abandoned_rejects_non_positive_days(tmp_path: Path):
    lib = tmp_path / "lib"
    lib.mkdir()
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)
    idx = LibraryIndex.load(_idx_path(tmp_path))
    with pytest.raises(ValueError):
        mark_abandoned(idx, lib, days=0)
    with pytest.raises(ValueError):
        mark_abandoned(idx, lib, days=-1)


# ── mark_abandoned_urls (manual, per-story) ──────────────────────


def test_mark_abandoned_urls_marks_named_story_only(tmp_path: Path):
    """The manual per-URL mark stamps exactly the named story and
    leaves the rest of the library untouched — the browser's Mark
    Abandoned button relies on this.

    Like ``revive_abandoned``, matching is by the index's canonical URL
    key (the scanner canonicalises ``/s/10/1/`` → ``/s/10``); the GUI
    always passes keys it read from the index, so that's what the test
    uses too."""
    lib = tmp_path / "lib"
    lib.mkdir()
    wip = ficary_epub(
        lib, title="Live WIP", url="https://www.fanfiction.net/s/10/1/",
        status="In-Progress",
    )
    other = ficary_epub(
        lib, title="Other WIP", url="https://www.fanfiction.net/s/11/1/",
        status="In-Progress",
    )
    # Both fresh on disk — the auto-sweep would mark neither.
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)
    idx = LibraryIndex.load(_idx_path(tmp_path))
    by_title = {e.get("title"): u for u, e in idx.stories_in(lib)}
    target = by_title["Live WIP"]
    untouched = by_title["Other WIP"]

    report = mark_abandoned_urls(idx, [target])
    idx.save()

    assert [u for u, _ in report.newly_marked] == [target]
    reloaded = LibraryIndex.load(_idx_path(tmp_path))
    by_url = dict(reloaded.stories_in(lib))
    assert by_url[target].get("abandoned_at")
    assert "abandoned_at" not in by_url[untouched]
    assert wip.exists() and other.exists()  # never touches files


def test_mark_abandoned_urls_bypasses_status_and_mtime(tmp_path: Path):
    """Manual abandon is a deliberate override: unlike the auto-sweep it
    marks a Complete, freshly-downloaded story if the user asks, since
    the point is to retire something the heuristics would never catch."""
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(
        lib, title="Fresh Complete",
        url="https://www.fanfiction.net/s/12/1/", status="Complete",
    )
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)
    idx = LibraryIndex.load(_idx_path(tmp_path))
    [(target, _entry)] = list(idx.stories_in(lib))

    report = mark_abandoned_urls(idx, [target])
    assert report.newly_marked_count == 1

    # Idempotent: a second manual mark reports already-marked, no restamp.
    first_stamp = dict(idx.stories_in(lib))[target]["abandoned_at"]
    report2 = mark_abandoned_urls(idx, [target])
    assert report2.newly_marked == []
    assert report2.already_marked == 1
    assert dict(idx.stories_in(lib))[target]["abandoned_at"] == first_stamp


def test_mark_abandoned_urls_empty_is_noop(tmp_path: Path):
    lib = tmp_path / "lib"
    lib.mkdir()
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)
    idx = LibraryIndex.load(_idx_path(tmp_path))
    report = mark_abandoned_urls(idx, [])
    assert report.newly_marked == [] and report.already_marked == 0


# ── revive_abandoned ─────────────────────────────────────────────


def test_revive_abandoned_single_url(tmp_path: Path):
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(
        lib, title="Back from dead",
        url="https://www.fanfiction.net/s/10/1/",
        status="In-Progress",
        updated=_days_ago(800),
    )
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)
    idx = LibraryIndex.load(_idx_path(tmp_path))
    mark_abandoned(idx, lib, days=365)
    idx.save()

    idx2 = LibraryIndex.load(_idx_path(tmp_path))
    report = revive_abandoned(idx2, urls=["https://www.fanfiction.net/s/10"])
    assert len(report.revived) == 1
    assert not report.missing
    idx2.save()

    reloaded = LibraryIndex.load(_idx_path(tmp_path))
    [(_url, entry)] = list(reloaded.stories_in(lib))
    assert "abandoned_at" not in entry


def test_revive_abandoned_all_in_root(tmp_path: Path):
    """Revive-everything clears every flag in one pass — the "I
    changed my mind, start probing all my WIPs again" escape hatch."""
    lib = tmp_path / "lib"
    lib.mkdir()
    for n in (20, 21, 22):
        ficary_epub(
            lib, title=f"WIP {n}",
            url=f"https://www.fanfiction.net/s/{n}/1/",
            status="In-Progress",
            story_id=n,
            updated=_days_ago(800),
        )
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)

    idx = LibraryIndex.load(_idx_path(tmp_path))
    mark_abandoned(idx, lib, days=365)
    idx.save()

    idx2 = LibraryIndex.load(_idx_path(tmp_path))
    report = revive_abandoned(idx2, urls=None, roots=[lib], revive_all=True)
    assert len(report.revived) == 3
    idx2.save()
    reloaded = LibraryIndex.load(_idx_path(tmp_path))
    for _url, entry in reloaded.stories_in(lib):
        assert "abandoned_at" not in entry


def test_revive_abandoned_missing_url_is_reported(tmp_path: Path):
    """A URL the user typoed or one that was already revived comes
    back in ``missing`` so the CLI can tell the user it had no
    effect, rather than silently succeeding."""
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(
        lib, title="Only story",
        url="https://www.fanfiction.net/s/30/1/",
    )
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)
    idx = LibraryIndex.load(_idx_path(tmp_path))
    report = revive_abandoned(
        idx, urls=["https://www.fanfiction.net/s/99999"],
    )
    assert report.revived == []
    assert "https://www.fanfiction.net/s/99999" in report.missing


# ── list_abandoned ──────────────────────────────────────────────


def test_list_abandoned_sorted_newest_first(tmp_path: Path):
    lib = tmp_path / "lib"
    lib.mkdir()
    for n in (40, 41):
        ficary_epub(
            lib, title=f"Dead WIP {n}",
            url=f"https://www.fanfiction.net/s/{n}/1/",
            status="In-Progress",
            story_id=n,
            updated=_days_ago(800),
        )
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)

    idx = LibraryIndex.load(_idx_path(tmp_path))
    # Pin two distinct abandoned_at stamps by calling mark_abandoned
    # twice with different epoch times.
    mark_abandoned(idx, lib, days=365, now_epoch=1_700_000_000.0)
    # Force the second mark to be visibly later by rewriting one
    # entry's stamp directly — the helper won't re-stamp an already-
    # marked entry (the sticky invariant).
    reloaded = LibraryIndex.load(_idx_path(tmp_path))
    story_entries = list(reloaded.stories_in(lib))
    story_entries[0][1]["abandoned_at"] = "2020-01-01T00:00:00Z"
    story_entries[1][1]["abandoned_at"] = "2024-01-01T00:00:00Z"
    reloaded.save()

    rows = list_abandoned(LibraryIndex.load(_idx_path(tmp_path)))
    assert len(rows) == 2
    # Newest first
    assert rows[0].abandoned_at.startswith("2024")
    assert rows[1].abandoned_at.startswith("2020")


def test_list_abandoned_empty_library(tmp_path: Path):
    lib = tmp_path / "lib"
    lib.mkdir()
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)
    assert list_abandoned(LibraryIndex.load(_idx_path(tmp_path))) == []


# ── integration: build_refresh_queue skips abandoned ───────────


def test_refresh_queue_skips_abandoned_entries(tmp_path: Path):
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(
        lib, title="Dead",
        url="https://www.fanfiction.net/s/50/1/",
        status="In-Progress",
        updated=_days_ago(800),
    )
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)
    idx = LibraryIndex.load(_idx_path(tmp_path))
    mark_abandoned(idx, lib, days=365)
    idx.save()

    messages: list[str] = []
    queue, skipped = build_refresh_queue(
        lib,
        index_path=_idx_path(tmp_path),
        progress=messages.append,
    )
    assert queue == []
    assert len(skipped) == 1
    assert any("abandoned" in m for m in messages)


def test_refresh_queue_honours_skip_abandoned_false(tmp_path: Path):
    """When a caller explicitly opts out (revive-on-the-fly flow,
    say, for a one-time forced recheck), abandoned entries should
    still land in the probe queue."""
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(
        lib, title="Forced recheck",
        url="https://www.fanfiction.net/s/51/1/",
        status="In-Progress",
        updated=_days_ago(800),
    )
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)
    idx = LibraryIndex.load(_idx_path(tmp_path))
    mark_abandoned(idx, lib, days=365)
    idx.save()

    queue, skipped = build_refresh_queue(
        lib,
        index_path=_idx_path(tmp_path),
        skip_abandoned=False,
    )
    assert len(queue) == 1


# ── integration: scan marks when abandoned_after_days > 0 ─


def test_scan_auto_marks_when_threshold_given(tmp_path: Path):
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(
        lib, title="Aged WIP",
        url="https://www.fanfiction.net/s/60/1/",
        status="In-Progress",
        updated=_days_ago(800),
    )

    result = scan(
        lib,
        index_path=_idx_path(tmp_path),
        abandoned_after_days=365,
    )
    assert result.newly_abandoned == 1
    reloaded = LibraryIndex.load(_idx_path(tmp_path))
    [(_url, entry)] = list(reloaded.stories_in(lib))
    assert entry.get("abandoned_at")


def test_scan_does_not_mark_when_threshold_zero(tmp_path: Path):
    """``abandoned_after_days=0`` explicitly disables the sweep,
    even if the pref would have enabled it. Lets a script pass 0
    to override a user's prefs for one specific scan."""
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(
        lib, title="Not swept",
        url="https://www.fanfiction.net/s/61/1/",
        status="In-Progress",
        updated=_days_ago(800),
    )

    result = scan(
        lib,
        index_path=_idx_path(tmp_path),
        abandoned_after_days=0,
    )
    assert result.newly_abandoned == 0


def test_scan_reads_pref_when_no_override(tmp_path: Path, monkeypatch):
    """With ``abandoned_after_days=None`` (default), the sweep
    threshold comes from the Library setting. Scanner must call Prefs()
    lazily so headless tests can inject a fake."""
    from ficary.library import scanner as _scanner

    class _FakePrefs:
        def get(self, key, default=None):
            return "365"

    monkeypatch.setattr(
        "ficary.prefs.Prefs", _FakePrefs, raising=False,
    )

    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(
        lib, title="Pref-driven",
        url="https://www.fanfiction.net/s/62/1/",
        status="In-Progress",
        updated=_days_ago(800),
    )

    result = _scanner.scan(lib, index_path=_idx_path(tmp_path))
    assert result.newly_abandoned == 1
    assert result.abandoned_after_days == 365


def test_the_command_line_scan_says_the_wait_it_marked_by(tmp_path: Path, monkeypatch, capsys):
    """With no --abandoned-after-days it goes by the Library setting, and
    said "over None days" (the review panel, 2026-12-17)."""
    import argparse

    from ficary import cli

    class _FakePrefs:
        def get(self, key, default=None):
            return "365"

    monkeypatch.setattr("ficary.prefs.Prefs", _FakePrefs, raising=False)
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(lib, title="Pref-driven", url="https://www.fanfiction.net/s/62/1/", status="In-Progress", updated=_days_ago(800))

    with pytest.raises(SystemExit):
        cli._handle_scan_library(argparse.Namespace(scan_library=str(lib), clear_library=False, abandoned_after_days=None, recursive=True))

    assert "(no update on their site in over 365 days)" in capsys.readouterr().out


def test_scan_with_the_setting_off_marks_nothing(tmp_path: Path, monkeypatch):
    from ficary.library import scanner as _scanner

    class _FakePrefs:
        def get(self, key, default=None):
            return "0"

    monkeypatch.setattr("ficary.prefs.Prefs", _FakePrefs, raising=False)
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(lib, title="Setting off", url="https://www.fanfiction.net/s/63/1/", status="In-Progress", updated=_days_ago(800))

    result = _scanner.scan(lib, index_path=_idx_path(tmp_path))

    assert result.newly_abandoned == 0


# ── a story revived by hand stays off the list ─


def _one_marked_story(tmp_path: Path, *, updated: str = "2015-03-01"):
    """A library of one unfinished story, quiet since ``updated``, marked
    abandoned. Returns (lib, index, entry)."""
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(lib, title="Quiet", url="https://www.fanfiction.net/s/80/1/", status="In-Progress")
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)
    idx = LibraryIndex.load(_idx_path(tmp_path))
    [(url, entry)] = list(idx.stories_in(lib))
    entry["story_updated"] = updated
    report = mark_abandoned(idx, lib, days=365)
    assert report.newly_marked_count == 1
    return lib, idx, url, entry


def test_a_story_revived_by_hand_is_not_marked_again(tmp_path: Path):
    """Matt (2026-12-17): reviving a story by hand sticks. Without it the
    next sweep put an old story straight back on the list."""
    lib, idx, url, entry = _one_marked_story(tmp_path)

    revive_abandoned(idx, urls=[url], roots=[lib])
    report = mark_abandoned(idx, lib, days=365)

    assert entry.get("revived_at")
    assert not entry.get("abandoned_at")
    assert report.newly_marked_count == 0
    assert report.kept_revived == 1


def test_revive_all_sticks_too(tmp_path: Path):
    lib, idx, _url, entry = _one_marked_story(tmp_path)

    revive_abandoned(idx, roots=[lib], revive_all=True)

    assert entry.get("revived_at")
    assert mark_abandoned(idx, lib, days=365).newly_marked_count == 0


def test_a_story_the_check_found_new_chapters_for_may_go_back_on_the_list(tmp_path: Path):
    """The check of abandoned stories takes a story with new chapters off
    the list, not by hand: once the chapters are saved its date is new,
    and after another long silence the sweep may mark it again."""
    lib, idx, url, entry = _one_marked_story(tmp_path)

    revive_abandoned(idx, urls=[url], roots=[lib], by_hand=False)

    assert not entry.get("abandoned_at")
    assert "revived_at" not in entry
    assert mark_abandoned(idx, lib, days=365).newly_marked_count == 1


def test_marking_by_hand_undoes_a_revive(tmp_path: Path):
    lib, idx, url, entry = _one_marked_story(tmp_path)
    revive_abandoned(idx, urls=[url], roots=[lib])

    mark_abandoned_urls(idx, [url], roots=[lib])
    revive_abandoned(idx, urls=[url], roots=[lib], by_hand=False)

    assert "revived_at" not in entry
    assert mark_abandoned(idx, lib, days=365).newly_marked_count == 1


def test_a_revive_is_kept_across_a_rescan(tmp_path: Path):
    lib, idx, url, entry = _one_marked_story(tmp_path)
    revive_abandoned(idx, urls=[url], roots=[lib])
    idx.save()

    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)

    [(_url, rescanned)] = list(LibraryIndex.load(_idx_path(tmp_path)).stories_in(lib))
    assert rescanned.get("revived_at")


# ── what the sweep leaves alone, and what it reads ─


def test_a_story_with_new_chapters_waiting_is_not_marked(tmp_path: Path):
    """The check found more chapters on the site than the file has: the
    author is writing again, though the file's date is still old."""
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(lib, title="Waking up", url="https://www.fanfiction.net/s/81/1/", status="In-Progress")
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)
    idx = LibraryIndex.load(_idx_path(tmp_path))
    [(_url, entry)] = list(idx.stories_in(lib))
    entry["story_updated"] = "2015-03-01"
    entry["chapter_count"] = 2
    entry["remote_chapter_count"] = 3

    report = mark_abandoned(idx, lib, days=365)

    assert report.newly_marked_count == 0
    assert report.kept_fresh == 1


def test_the_sweep_reads_only_the_files_of_stories_it_is_about_to_mark(tmp_path: Path, monkeypatch):
    """It runs at every hourly round of the check for new chapters.
    Reading every story's file for its status each time read the whole
    library."""
    from ficary.library import abandoned as abandoned_module

    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(lib, title="Fresh", url="https://www.fanfiction.net/s/82/1/", status="In-Progress")
    ficary_epub(lib, title="Old", url="https://www.fanfiction.net/s/83/1/", status="In-Progress", story_id=83)
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)
    idx = LibraryIndex.load(_idx_path(tmp_path))
    entries = dict(idx.stories_in(lib))
    entries["https://www.fanfiction.net/s/82"]["story_updated"] = _days_ago(3)
    entries["https://www.fanfiction.net/s/83"]["story_updated"] = "2015-03-01"
    read = []
    real_extract_status = abandoned_module.extract_status
    monkeypatch.setattr(abandoned_module, "extract_status", lambda path: read.append(Path(path).name) or real_extract_status(path))

    report = mark_abandoned(idx, lib, days=365)

    assert report.newly_marked_count == 1
    assert len(read) == 1 and read[0].startswith("Old")


# ── the sweep in one call, and the check's age filter ─


def test_mark_quiet_stories_marks_saves_and_names_them(tmp_path: Path):
    from ficary.library.abandoned import mark_quiet_stories

    lib, idx, _url, entry = _one_marked_story(tmp_path)
    revive_abandoned(idx, roots=[lib], revive_all=True, by_hand=False)
    idx.save()

    marked = mark_quiet_stories([lib], 365, index_path=_idx_path(tmp_path))

    assert [(root, title) for root, _url, title in marked] == [(lib.resolve(), "Quiet")]
    [(_url, saved)] = list(LibraryIndex.load(_idx_path(tmp_path)).stories_in(lib))
    assert saved.get("abandoned_at")


def test_mark_quiet_stories_saves_onto_what_another_writer_saved_meanwhile(tmp_path: Path, monkeypatch):
    """A library update stamps what it has checked while the sweep runs.
    The index then refuses the sweep's save rather than overwrite theirs;
    the sweep marks again on their copy (the review panel, 2026-12-17)."""
    from ficary.library import abandoned

    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(lib, title="Quiet", url="https://www.fanfiction.net/s/80/1/", status="In-Progress", updated=_days_ago(800))
    ficary_epub(lib, title="Busy", url="https://www.fanfiction.net/s/81/1/", status="In-Progress", updated=_days_ago(3), story_id=81)
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)
    real_mark = abandoned.mark_abandoned
    calls = []

    def mark_while_another_saves(index, root, days, **options):
        calls.append(True)
        if len(calls) == 1:
            other = LibraryIndex.load(_idx_path(tmp_path))
            for url, entry in other.stories_in(root):
                if entry["title"] == "Busy":
                    entry["last_probed"] = "2026-12-17T10:00:00+00:00"
            other.save()
        return real_mark(index, root, days, **options)

    monkeypatch.setattr(abandoned, "mark_abandoned", mark_while_another_saves)

    marked = abandoned.mark_quiet_stories([lib], 730, index_path=_idx_path(tmp_path))

    assert [title for _root, _url, title in marked] == ["Quiet"]
    assert len(calls) == 2
    entries = {entry["title"]: entry for _url, entry in LibraryIndex.load(_idx_path(tmp_path)).stories_in(lib)}
    assert entries["Quiet"].get("abandoned_at")
    assert entries["Busy"].get("last_probed") == "2026-12-17T10:00:00+00:00"


def test_mark_quiet_stories_does_nothing_with_the_setting_off(tmp_path: Path, monkeypatch):
    from ficary.library.abandoned import mark_quiet_stories

    monkeypatch.setattr(LibraryIndex, "load", lambda *args, **kwargs: pytest.fail("the index was read"))

    assert mark_quiet_stories([tmp_path], 0) == []


def test_the_check_chooses_marked_stories_by_when_they_last_updated(tmp_path: Path):
    """Matt (2026-12-17): "a filter on that, so you can change how much
    of the abandoned library is checked based on how long it's been"."""
    from datetime import date

    from ficary.library.abandoned import abandoned_to_check

    lib = tmp_path / "lib"
    lib.mkdir()
    for number in range(90, 95):
        ficary_epub(lib, title=f"Story {number}", url=f"https://www.fanfiction.net/s/{number}/1/", status="In-Progress", story_id=number)
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)
    idx = LibraryIndex.load(_idx_path(tmp_path))
    entries = dict(idx.stories_in(lib))
    base = "https://www.fanfiction.net/s/"
    entries[base + "90"].update(story_updated="2024-12-17", abandoned_at="2026-12-17T00:00:00Z")   # 2 years
    entries[base + "91"].update(story_updated="2021-12-17", abandoned_at="2026-12-17T00:00:00Z")   # 5 years to the day
    entries[base + "92"].update(story_updated="2011-06-05", abandoned_at="2026-12-17T00:00:00Z")   # 15 years
    entries[base + "93"].update(story_updated=None, abandoned_at="2026-12-17T00:00:00Z")           # no date
    entries[base + "94"].update(story_updated="2011-06-05")                                        # not on the list
    today = date(2026, 12, 17)

    def chosen(years):
        return {url.rsplit("/", 1)[-1] for url in abandoned_to_check(idx, lib, within_years=years, today=today)}

    assert chosen(3) == {"90"}
    assert chosen(5) == {"90", "91"}
    assert chosen(10) == {"90", "91"}
    assert chosen(None) == {"90", "91", "92", "93"}


def test_the_sweep_line_names_one_story_and_counts_more(tmp_path: Path):
    from ficary.library.abandoned import marked_quiet_line

    one = marked_quiet_line([(tmp_path, "u1", "Ninth Life")], 730)
    many = marked_quiet_line([(tmp_path, "u1", "A"), (tmp_path, "u2", "B")], 400)

    assert one.startswith("Marked “Ninth Life” abandoned: no update on its site in over 2 years.")
    assert many.startswith("Marked 2 stories abandoned: no update on their site in over 400 days.")
    assert "Check Abandoned Stories for Updates" in one and "Check Abandoned Stories for Updates" in many


# ── the sweep's clock: the story's own last update, not the file ─


def _days_ago(days: int) -> str:
    """The date ``days`` days before today, as the index writes it."""
    from datetime import date, timedelta
    return (date.today() - timedelta(days=days)).isoformat()


def test_mark_abandoned_goes_by_when_the_story_last_updated(tmp_path: Path):
    """A story last updated years ago, in a file written today. The
    file is new because something rewrote it (a fresh copy, copying the
    library to another drive), not because the story moved. The sweep
    went by the file's time and never marked such stories: in Matt's
    library, WIPs last updated in 2011 were still being checked."""
    lib = tmp_path / "lib"
    lib.mkdir()
    ficary_epub(
        lib, title="Quiet since 2015",
        url="https://www.fanfiction.net/s/70/1/",
        status="In-Progress",
    )
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)
    idx = LibraryIndex.load(_idx_path(tmp_path))
    [(_url, entry)] = list(idx.stories_in(lib))
    entry["story_updated"] = "2015-03-01"

    report = mark_abandoned(idx, lib, days=365)

    assert report.newly_marked_count == 1
    assert entry.get("abandoned_at")


def test_mark_abandoned_keeps_a_story_that_updated_lately_in_an_old_file(tmp_path: Path):
    """The other way round: the story updated on its site last week, and
    its file's modified time is old (a copy that kept an old time). It is
    not abandoned."""
    lib = tmp_path / "lib"
    lib.mkdir()
    path = ficary_epub(
        lib, title="Updated last week",
        url="https://www.fanfiction.net/s/71/1/",
        status="In-Progress",
    )
    _age_file(path, days=800)
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)
    idx = LibraryIndex.load(_idx_path(tmp_path))
    [(_url, entry)] = list(idx.stories_in(lib))
    entry["story_updated"] = _days_ago(7)

    report = mark_abandoned(idx, lib, days=365)

    assert report.newly_marked_count == 0
    assert report.kept_fresh == 1
    assert not entry.get("abandoned_at")


def test_mark_abandoned_leaves_a_story_with_no_date_alone(tmp_path: Path):
    """No date in the file: how long the story has been quiet isn't
    known, and the file's own modified time is the clock that kept
    stories quiet for years off the list (a fresh copy resets it), so it
    isn't used either way. The review panel, 2026-12-17."""
    lib = tmp_path / "lib"
    lib.mkdir()
    path = ficary_epub(
        lib, title="No date",
        url="https://www.fanfiction.net/s/72/1/",
        status="In-Progress",
    )
    _age_file(path, days=800)
    scan(lib, index_path=_idx_path(tmp_path), abandoned_after_days=0)
    idx = LibraryIndex.load(_idx_path(tmp_path))
    [(_url, entry)] = list(idx.stories_in(lib))
    assert not entry.get("story_updated")

    report = mark_abandoned(idx, lib, days=365)

    assert report.newly_marked_count == 0
    assert report.kept_undated == 1
