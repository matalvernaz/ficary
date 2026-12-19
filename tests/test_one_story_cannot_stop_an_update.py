"""One story's error is that story's, whatever kind of error it is.

Matt, 2026-12-18: a library update reached the adult folder, asked about two of its nine stories, and ended with "Update failed: <ProtocolError for www.tapatalk.com/groups/themousepad/mobiquo/mobiquo.php: 403 Forbidden>". No summary, the other seven never asked about, and nothing of it in the log file. The check of a story caught the errors a site's code is expected to raise and no others, so one from ``xmlrpc.client`` left the whole run.

Now any error from checking a story is reported on that story's line, its traceback goes to the log file, and the update goes on. And an update that does stop on an error says so with the traceback in the log file.
"""

from __future__ import annotations

import logging
import types
import xmlrpc.client
from pathlib import Path

import pytest

from ficary import cli

REFUSED = "<ProtocolError for www.tapatalk.com/groups/themousepad/mobiquo/mobiquo.php: 403 Forbidden>"


def refused() -> Exception:
    """The very error of Matt's log."""
    return xmlrpc.client.ProtocolError("www.tapatalk.com/groups/themousepad/mobiquo/mobiquo.php", 403, "Forbidden", {})


class SiteClass:
    site_name = "one-story-site"


def site_answering(*answers):
    """A site whose chapter counts are ``answers`` in turn; an exception among them is raised."""
    waiting = iter(answers)

    def count(url):
        given = next(waiting)
        if isinstance(given, Exception):
            raise given
        return given

    return types.SimpleNamespace(site_name=SiteClass.site_name, concurrency=1, probe_chapter_count=count, get_chapter_count=count)


def queue(count: int) -> list[dict]:
    return [
        {"path": Path(f"/tmp/story-{number}.epub"), "rel": f"story-{number}.epub", "url": f"https://example.invalid/s/{number}", "local": 5, "title": f"Story {number}"}
        for number in range(1, count + 1)
    ]


def check(monkeypatch, site, stories) -> tuple[int, list[str]]:
    monkeypatch.setattr(cli, "_build_scraper", lambda url, args: site)
    monkeypatch.setattr(cli, "_detect_site", lambda url: SiteClass)
    lines: list[str] = []
    code = cli._run_update_queue(
        stories, types.SimpleNamespace(dry_run=True, format="html"), workers=1,
        skipped_count=0, label="Library update", progress=lines.append,
    )
    return code, lines


def test_an_error_no_site_is_expected_to_raise_is_that_storys_failure(monkeypatch):
    code, lines = check(monkeypatch, site_answering(refused(), 5, 9), queue(3))
    assert code == 1
    assert f'  1 of 3: "Story 1", could not be checked: ProtocolError: {REFUSED}' in lines
    assert '  2 of 3: "Story 2", up to date, 5 chapters' in lines
    assert '  3 of 3: "Story 3", 4 new chapters, 9 on the site' in lines
    assert "Dry run — would update 1, 1 up to date, 1 failed, 0 skipped." in lines
    assert "Failed:" in lines and "  Story 1" in lines


def test_an_error_with_nothing_to_say_is_named_by_its_kind(monkeypatch):
    """A line that ended "could not be checked:" would say something went wrong and keep back the only part that helps."""
    code, lines = check(monkeypatch, site_answering(KeyError(), 5), queue(2))
    assert '  1 of 2: "Story 1", could not be checked: KeyError' in lines
    assert '  2 of 2: "Story 2", up to date, 5 chapters' in lines


def test_its_traceback_goes_to_the_log_file_and_not_the_status_pane(monkeypatch, caplog):
    """The log file is where to find which code raised it. A traceback in the status pane is forty lines for a screen reader, and the story's own line already says what went wrong: the record is marked as shown, which the pane leaves out."""
    with caplog.at_level(logging.WARNING, logger="ficary.cli"):
        check(monkeypatch, site_answering(refused(), 5), queue(2))
    (record,) = [record for record in caplog.records if "story-1.epub" in record.getMessage() and record.exc_info]
    assert record.exc_info[0] is xmlrpc.client.ProtocolError
    assert record.ui_already_emitted is True


def test_the_story_is_not_recorded_as_checked(monkeypatch):
    """It got no answer, so the next update asks again."""
    site = site_answering(refused(), 5)
    monkeypatch.setattr(cli, "_build_scraper", lambda url, args: site)
    monkeypatch.setattr(cli, "_detect_site", lambda url: SiteClass)
    recorded: list[str] = []
    cli._run_update_queue(
        queue(2), types.SimpleNamespace(dry_run=True, format="html"), workers=1,
        skipped_count=0, label="Library update", progress=lambda line: None,
        on_probe_complete=lambda url, count=None: recorded.append(url),
    )
    assert recorded == ["https://example.invalid/s/2"]


# ── An update that does stop ─────────────────────────────────────


@pytest.fixture
def jobs():
    pytest.importorskip("wx")
    from ficary.library.jobs import LibraryJobs

    posted: list[str] = []
    library = LibraryJobs(types.SimpleNamespace(_log_as_is=posted.append), prefs=None)
    library.posted = posted
    return library


def raised(error: Exception) -> Exception:
    """``error`` as it is once raised, with its traceback."""
    try:
        raise error
    except Exception as caught:  # noqa: BLE001
        return caught


def test_an_update_that_stops_on_an_error_leaves_the_traceback_in_the_log_file(jobs, caplog):
    """The pane's "Update failed" line was all there was, and the log file had nothing of it."""
    with caplog.at_level(logging.ERROR, logger="ficary.library.jobs"):
        jobs._say_the_update_failed("Update failed", raised(RuntimeError("the index is locked")), root=Path("/library"), hide_adult=False)
    assert jobs.posted == ["Update failed: the index is locked"]
    (record,) = caplog.records
    assert record.getMessage() == "Update failed: the index is locked"
    assert record.exc_info[0] is RuntimeError
    assert record.ui_already_emitted is True, "the pane has its own line; the traceback is for the file"
