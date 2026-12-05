"""Ficary's log file goes on taking lines when it can't be moved aside or written to.

Two copies of Ficary were writing to one log (Matt, 2026-12-05). Windows won't rename a file another program has open, so once the log was full the standard handler's rollover failed on every line: the line was lost, a traceback took its place in the status pane, and every failed try moved the older copies along and deleted the oldest. ``LogFile`` moves the full file aside first and the older copies along only once that has worked, keeps writing to the same file while it can't, tries again a minute later, and tells the status pane once.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

import pytest

from ficary import logging_utils
from ficary.logging_utils import (
    LOG_FILE_NOT_MOVED_ASIDE,
    LOG_FILE_NOT_WRITTEN,
    OLD_LOGS_NOT_MOVED_ALONG,
    LogFile,
)

# Small enough that a few lines fill the file.
MAX_BYTES = 400
IN_USE = "The process cannot access the file because it is being used by another process"


class Clock:
    """Stands in for ``time.monotonic``: moves only when told to."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def wait(self, seconds):
        self.now += seconds


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def log_path(tmp_path):
    return tmp_path / "ficary.log"


@pytest.fixture
def handler(log_path, clock, caplog):
    """A ``LogFile`` on the root logger, as the main window puts it there, with the older copies already in place."""
    for number, text in ((1, "first older copy\n"), (2, "second older copy\n"), (3, "third older copy\n")):
        Path(f"{log_path}.{number}").write_text(text, encoding="utf-8")
    log_file = LogFile(log_path, max_bytes=MAX_BYTES, backup_count=3, clock=clock)
    log_file.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    caplog.set_level(logging.DEBUG)
    root.addHandler(log_file)
    yield log_file
    root.removeHandler(log_file)
    log_file.close()


def write_lines(count, start=0):
    logger = logging.getLogger("ficary.test_log_file")
    for number in range(start, start + count):
        logger.info("line %03d of what Ficary was doing, long enough to fill the file quickly", number)


def older_copies(log_path):
    return [Path(f"{log_path}.{number}").read_text(encoding="utf-8") if Path(f"{log_path}.{number}").exists() else None for number in (1, 2, 3)]


def told(caplog, text_start):
    return [record for record in caplog.records if record.name == "ficary.logging_utils" and record.getMessage().startswith(text_start)]


def refuse_to_move(monkeypatch, log_path, refusals):
    """Windows' answer for a file another program has open, for the log file itself; ``refusals`` counts the tries."""
    real_rename = os.rename

    def rename(source, destination):
        if os.fspath(source) == os.fspath(log_path):
            refusals.append(destination)
            raise PermissionError(13, IN_USE)
        return real_rename(source, destination)

    monkeypatch.setattr(logging_utils.os, "rename", rename)


def test_a_full_file_that_cannot_be_moved_goes_on_taking_every_line(handler, log_path, monkeypatch, capsys):
    refusals = []
    refuse_to_move(monkeypatch, log_path, refusals)
    write_lines(20)
    text = log_path.read_text(encoding="utf-8")
    assert refusals
    assert all(f"line {number:03d} " in text for number in range(20))
    assert log_path.stat().st_size > MAX_BYTES
    # No traceback for any line: the status pane got them all.
    assert "Logging error" not in capsys.readouterr().err


def test_a_refused_move_leaves_the_older_copies_alone(handler, log_path, monkeypatch):
    refusals = []
    refuse_to_move(monkeypatch, log_path, refusals)
    write_lines(20)
    assert refusals
    assert older_copies(log_path) == ["first older copy\n", "second older copy\n", "third older copy\n"]


def test_the_status_pane_is_told_once_what_happened_and_what_to_do(handler, log_path, monkeypatch, clock, caplog):
    refusals = []
    refuse_to_move(monkeypatch, log_path, refusals)
    write_lines(20)
    clock.wait(61)
    write_lines(5, start=20)
    notes = told(caplog, "A new log file could not be started")
    assert len(refusals) == 2
    assert len(notes) == 1
    assert notes[0].levelno == logging.WARNING
    assert notes[0].getMessage() == LOG_FILE_NOT_MOVED_ASIDE.format(path=handler.baseFilename, reason=IN_USE)
    # The note is in the file too, where it explains the file's size.
    assert "A new log file could not be started" in log_path.read_text(encoding="utf-8")


def test_the_move_waits_a_minute_between_tries(handler, log_path, monkeypatch, clock):
    refusals = []
    refuse_to_move(monkeypatch, log_path, refusals)
    write_lines(20)
    assert len(refusals) == 1
    clock.wait(59)
    write_lines(20, start=20)
    assert len(refusals) == 1
    clock.wait(2)
    write_lines(1, start=40)
    assert len(refusals) == 2


def test_once_it_can_be_moved_the_full_file_becomes_the_first_older_copy(handler, log_path, monkeypatch, clock):
    refusals = []
    refuse_to_move(monkeypatch, log_path, refusals)
    write_lines(20)
    monkeypatch.undo()
    clock.wait(61)
    write_lines(1, start=20)
    first, second, third = older_copies(log_path)
    assert all(f"line {number:03d} " in first for number in range(20))
    assert (second, third) == ("first older copy\n", "second older copy\n")
    new = log_path.read_text(encoding="utf-8")
    assert "line 020 " in new
    assert "line 019 " not in new
    assert not list(log_path.parent.glob("ficary.log.rotating-*"))


def test_the_trouble_is_told_again_if_it_comes_back_after_clearing(handler, log_path, monkeypatch, clock, caplog):
    refusals = []
    refuse_to_move(monkeypatch, log_path, refusals)
    write_lines(20)
    monkeypatch.undo()
    clock.wait(61)
    write_lines(1, start=20)
    cleared = told(caplog, "A new log file was started")
    assert len(cleared) == 1
    assert cleared[0].levelno == logging.DEBUG
    refuse_to_move(monkeypatch, log_path, refusals)
    write_lines(20, start=21)
    assert len(told(caplog, "A new log file could not be started")) == 2


def test_a_file_that_moves_rotates_as_the_standard_handler_does(handler, log_path, caplog):
    write_lines(40)
    first, second, third = older_copies(log_path)
    assert first is not None and "line" in first
    assert log_path.stat().st_size <= MAX_BYTES
    assert not told(caplog, "A new log file could not be started")
    assert not list(log_path.parent.glob("ficary.log.rotating-*"))


class BrokenStream:
    """A log file on a network drive that has gone: every write fails."""

    def __init__(self):
        self.closed = False

    def write(self, text):
        raise OSError(59, "An unexpected network error occurred")

    def flush(self):
        raise OSError(59, "An unexpected network error occurred")

    def tell(self):
        return 0

    def close(self):
        self.closed = True


def test_a_file_that_cannot_be_written_is_told_once_and_left_alone_for_a_minute(handler, log_path, monkeypatch, clock, capsys, caplog):
    opened = []
    real_open = handler._open

    def broken_open():
        opened.append("open")
        return BrokenStream()

    handler.stream.close()
    handler.stream = None
    monkeypatch.setattr(handler, "_open", broken_open)
    write_lines(10)
    notes = told(caplog, "The log file")
    assert len(notes) == 1
    assert notes[0].getMessage() == LOG_FILE_NOT_WRITTEN.format(path=handler.baseFilename, reason="An unexpected network error occurred")
    assert len(opened) == 1
    assert "Logging error" not in capsys.readouterr().err
    # A minute later it is tried again, and writes once it can.
    monkeypatch.setattr(handler, "_open", real_open)
    clock.wait(61)
    write_lines(1, start=10)
    assert "line 010 " in log_path.read_text(encoding="utf-8")
    assert len(told(caplog, "The log file could be written to again")) == 1


def test_older_copies_that_cannot_be_moved_leave_the_full_file_taking_lines(handler, log_path, monkeypatch, clock, caplog):
    """An old log held open by a viewer: the full file goes back where it was, as when it can't be moved aside, instead of a stray file being left behind at every try."""
    real_replace = os.replace
    tries = []

    def replace(source, destination):
        if os.fspath(destination) == f"{log_path}.2":
            tries.append(destination)
            raise PermissionError(13, IN_USE)
        return real_replace(source, destination)

    monkeypatch.setattr(logging_utils.os, "replace", replace)
    write_lines(20)
    assert len(tries) == 1
    assert not list(log_path.parent.glob("ficary.log.rotating-*"))
    text = log_path.read_text(encoding="utf-8")
    assert all(f"line {number:03d} " in text for number in range(20))
    notes = told(caplog, "A new log file could not be started, because its older copies")
    assert len(notes) == 1
    assert notes[0].getMessage() == OLD_LOGS_NOT_MOVED_ALONG.format(reason=IN_USE, kept=handler.baseFilename)
    # Only the oldest copy can have gone, as it does at any new file.
    kept_copies = [copy for copy in older_copies(log_path) if copy is not None]
    assert "first older copy\n" in kept_copies and "second older copy\n" in kept_copies
    # Once the old log is let go, a minute later the new file is started as usual.
    monkeypatch.undo()
    clock.wait(61)
    write_lines(1, start=20)
    first, second, third = older_copies(log_path)
    assert all(f"line {number:03d} " in first for number in range(20))
    assert (second, third) == ("first older copy\n", "second older copy\n")
    assert "line 020 " in log_path.read_text(encoding="utf-8")


def test_a_mistake_in_a_log_call_is_still_shown_as_the_standard_handler_shows_it(log_path, clock, capsys):
    # A logger of its own: pytest's own log capture fails a test on a mistaken log call.
    log_file = LogFile(log_path, max_bytes=MAX_BYTES, backup_count=3, clock=clock)
    logger = logging.getLogger("ficary.test_log_file.mistake")
    logger.addHandler(log_file)
    logger.propagate = False
    try:
        logger.error("%d stories", "not a number")
    finally:
        logger.removeHandler(log_file)
        log_file.close()
    assert "Logging error" in capsys.readouterr().err


@pytest.mark.skipif(not os.environ.get("DISPLAY") and sys.platform != "win32", reason="builds the main window (run under xvfb-run -a)")
def test_the_main_window_writes_its_log_file_through_log_file(wx_app):
    pytest.importorskip("wx")
    from ficary import gui

    frame = gui.MainFrame()
    try:
        frame._set_log_to_file(True)
        log_file = frame._file_log_handler
        assert isinstance(log_file, LogFile)
        assert (log_file.maxBytes, log_file.backupCount) == (gui._LOG_FILE_MAX_BYTES, gui._LOG_FILE_BACKUPS)
    finally:
        frame._set_log_to_file(False)
        frame.Destroy()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' refusal to rename a file another handle has open is the question")
def test_on_windows_two_copies_writing_one_log(tmp_path, clock, capsys):
    """Two handlers on one file stand in for two copies of Ficary: Windows itself refuses the move while the other has the file open."""
    log_path = tmp_path / "ficary.log"
    Path(f"{log_path}.1").write_text("first older copy\n", encoding="utf-8")
    first_copy = LogFile(log_path, max_bytes=MAX_BYTES, backup_count=3, clock=clock)
    second_copy = LogFile(log_path, max_bytes=10 ** 9, backup_count=3, clock=clock)
    first_logger = logging.getLogger("ficary.test_log_file.first_copy")
    second_logger = logging.getLogger("ficary.test_log_file.second_copy")
    for logger, log_file in ((first_logger, first_copy), (second_logger, second_copy)):
        logger.addHandler(log_file)
        logger.propagate = False
        logger.setLevel(logging.INFO)
    try:
        for number in range(20):
            first_logger.info("first copy, line %03d, long enough to fill the file quickly", number)
            second_logger.info("second copy, line %03d, long enough to fill the file quickly", number)
        text = log_path.read_text(encoding="utf-8")
        assert all(f"first copy, line {number:03d}" in text for number in range(20))
        assert all(f"second copy, line {number:03d}" in text for number in range(20))
        assert Path(f"{log_path}.1").read_text(encoding="utf-8") == "first older copy\n"
        assert "Logging error" not in capsys.readouterr().err
        # The second copy closes: a minute later the first starts a new file.
        second_logger.removeHandler(second_copy)
        second_copy.close()
        clock.wait(61)
        first_logger.info("first copy, the line after the other closed")
        assert "first copy, line 019" in Path(f"{log_path}.1").read_text(encoding="utf-8")
        assert Path(f"{log_path}.2").read_text(encoding="utf-8") == "first older copy\n"
        assert "the line after the other closed" in log_path.read_text(encoding="utf-8")
    finally:
        for logger, log_file in ((first_logger, first_copy), (second_logger, second_copy)):
            logger.removeHandler(log_file)
            log_file.close()
