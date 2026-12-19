"""Cross-cutting logging helpers.

Correlation IDs
===============

A library-wide update run produces thousands of log lines from every
scraper, the cache, the exporter, and the library refresh code —
interleaved if anything runs concurrently (AO3's bookmark pagination,
the parallel probe pool in ``--update-all``). Debugging "why did these
seven stories fail last night?" used to mean grepping a timestamp
range and eyeballing which lines went with which story.

This module adds a per-download correlation ID so every log line
emitted while working on a single story carries the same short tag.
A caller wrapping the download in :func:`correlation_context` gets
output like::

    [dl-a83f4c21] Fetching FFN story 12345 metadata...
    [dl-a83f4c21] Downloading FFN 12345: 'Some Title' by X (12 chapters)
    [dl-a83f4c21] Rate limited (HTTP 429), waiting 37s (attempt 1/5)

It's a pure-addition feature: scrapers keep using
``logging.getLogger(__name__)`` unchanged, and when no context is
active the tag simply doesn't appear. The filter is installed on the
``ficary`` package logger at import time, so any child logger picks
it up automatically. That's important — I'm not going to touch every
``logger.info`` call in the scraper modules just to wire this up.

Implementation notes:

* Uses ``contextvars`` so concurrent threads each see their own
  correlation ID. The parallel chapter fetcher in ``BaseScraper``
  inherits the parent's context under Python's default ``copy_context``
  behaviour, so chapter logs end up tagged with the same story ID as
  the metadata fetch that kicked them off — which is what we want.
* Short IDs (8 hex chars) are long enough for a library update pass
  of a few hundred stories to avoid birthday collisions and short
  enough not to wreck the log layout.
"""

from __future__ import annotations

import contextlib
import contextvars
import io
import logging
import logging.handlers
import os
import sys
import threading
import time
import uuid
from typing import Callable, Generator, Optional

_current_cid: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "ficary_correlation_id", default=None,
)

# Per-correlation-context tally of 403s that the scraper retry loop
# resolved without intervention. Stored as a single-element list so
# the scraper can mutate the count via the helper below without
# having to ``set`` the contextvar (which would create a new binding
# inside child contexts and lose the outer count).
_transient_403_count: contextvars.ContextVar[Optional[list[int]]] = contextvars.ContextVar(
    "ficary_transient_403_count", default=None,
)

_FILTER_INSTALLED = False


def new_correlation_id() -> str:
    """Return a fresh 8-hex-character correlation id.

    Short enough to keep log lines scannable, long enough (~2^32 values)
    that a realistic library-update run won't hit a collision."""
    return uuid.uuid4().hex[:8]


def current_correlation_id() -> Optional[str]:
    """Return the correlation id active on the current context, or
    ``None`` when no :func:`correlation_context` is open. Exposed so
    callers can propagate the id to non-logging surfaces — progress
    callbacks, GUI status panes, crash reports."""
    return _current_cid.get()


@contextlib.contextmanager
def correlation_context(
    cid: Optional[str] = None,
) -> Generator[str, None, None]:
    """Run a block with a correlation id active on the current context.

    Every ``logger.info`` / ``logger.warning`` / etc. from any
    ``ficary.*`` module inside the block has the id prepended, so a
    library update run can filter "all lines for story X" from an
    interleaved log by grepping the id. Returns the id so the caller
    can embed it in progress updates or error surfaces.

    When ``cid`` is omitted, a fresh id is generated — pass an explicit
    one if the caller already knows it (e.g. when resuming a download
    and wanting its logs to line up with the original session).

    On exit, if the scraper's retry loop quietly resolved any 403s
    inside this context, an INFO-level summary line is emitted. The
    per-attempt logs themselves are demoted to DEBUG so the noisy
    "first request 403'd, second succeeded" pattern (typical for FFN
    behind Cloudflare) doesn't drown out real warnings, but the
    aggregate is still surfaced for diagnostics.
    """
    if cid is None:
        cid = new_correlation_id()
    counter: list[int] = [0]
    cid_token = _current_cid.set(cid)
    counter_token = _transient_403_count.set(counter)
    try:
        yield cid
    finally:
        if counter[0] > 0:
            logging.getLogger("ficary").info(
                "Resolved %d transient 403 retr%s during this session",
                counter[0],
                "y" if counter[0] == 1 else "ies",
            )
        _current_cid.reset(cid_token)
        _transient_403_count.reset(counter_token)


def record_transient_403() -> None:
    """Increment the active correlation context's transient-403 tally.

    Called by the scraper retry loop whenever a fetch that previously
    hit a 403 ultimately returned 200. Silently no-ops outside a
    :func:`correlation_context` (e.g. ad-hoc fetches in tests), so
    callers don't need to gate on context presence.
    """
    counter = _transient_403_count.get()
    if counter is not None:
        counter[0] += 1


# Header names whose values carry credentials or a session. Diagnostic
# logging keeps the header *name* (knowing the server set a cookie is
# half the answer when root-causing a 403) and drops the value.
SENSITIVE_HEADERS = frozenset({
    "authorization",
    "cookie",
    "proxy-authorization",
    "set-cookie",
    "www-authenticate",
    "x-api-key",
    "x-auth-token",
    "x-csrf-token",
})

# Query parameters that carry a credential in a URL. Sites hand these
# out in redirect chains, and a URL goes into every diagnostic line.
SENSITIVE_QUERY_PARAMS = frozenset({
    "access_token",
    "api_key",
    "apikey",
    "auth",
    "key",
    "password",
    "pw",
    "secret",
    "session",
    "sessionid",
    "sig",
    "signature",
    "token",
})

REDACTED = "<redacted>"


def redact_headers(headers) -> dict:
    """Return ``headers`` with credential-bearing values replaced.

    Debug fetch diagnostics dump the whole response header map so a
    403 can be traced to cookie-jar drift or a Cloudflare challenge.
    ``Set-Cookie`` sits in that map with a live session value, so an
    unredacted dump puts the reader's authenticated session into a log
    file that then gets attached to a bug report. Cookie *names* stay
    readable — for a ``Set-Cookie`` the name before ``=`` is kept and
    only its value is dropped.
    """
    try:
        items = list(headers.items())
    except Exception:
        return {}
    cleaned = {}
    for name, value in items:
        if str(name).lower() not in SENSITIVE_HEADERS:
            cleaned[name] = value
            continue
        text = str(value)
        if "=" in text:
            cookie_name = text.split("=", 1)[0].strip()
            # Only treat it as a name when it looks like a cookie key,
            # not an auth scheme carrying base64 padding.
            if cookie_name and " " not in cookie_name:
                cleaned[name] = f"{cookie_name}={REDACTED}"
                continue
        cleaned[name] = REDACTED
    return cleaned


def redact_url(url: str) -> str:
    """Return ``url`` with credential query parameters and userinfo masked.

    Keeps the scheme, host and path intact so the line still says which
    request it describes.
    """
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    try:
        parts = urlsplit(str(url))
    except (ValueError, TypeError):
        return REDACTED
    netloc = parts.netloc
    if "@" in netloc:
        netloc = f"{REDACTED}@{netloc.rsplit('@', 1)[1]}"
    query = parts.query
    if query:
        pairs = parse_qsl(query, keep_blank_values=True)
        if pairs:
            query = urlencode([
                (k, REDACTED if k.lower() in SENSITIVE_QUERY_PARAMS else v)
                for k, v in pairs
            ])
    return urlunsplit((parts.scheme, netloc, parts.path, query, parts.fragment))


def _correlation_record_factory(_default_factory=None):
    """Wrap the current :func:`logging.getLogRecordFactory` so every
    record for an ``ficary.*`` logger gets the active correlation id
    prepended.

    A ``LogRecordFactory`` runs for every ``logging.log*`` call
    regardless of which logger emits it, which is exactly what we
    need — attaching a :class:`logging.Filter` to the ``ficary``
    logger would *not* run for records emitted by child loggers
    (filters only run on the originating logger unless also
    attached to a handler, and ficary ships no handlers of its own).

    We guard on ``record.name`` so third-party libraries' log lines
    aren't tagged with our correlation id.
    """
    base = _default_factory or logging.getLogRecordFactory()

    def factory(*args, **kwargs):
        record = base(*args, **kwargs)
        cid = _current_cid.get()
        if (
            cid
            and isinstance(record.name, str)
            and record.name.startswith("ficary")
            and isinstance(record.msg, str)
            and not record.msg.startswith("[dl-")
        ):
            record.msg = f"[dl-{cid}] {record.msg}"
        return record

    return factory


def install_correlation_filter() -> None:
    """Install the correlation LogRecordFactory.

    Idempotent — safe to call multiple times. Called automatically
    from ``ficary/__init__.py`` so the filter is active from the
    first import; no caller needs to remember to switch it on.
    """
    global _FILTER_INSTALLED
    if _FILTER_INSTALLED:
        return
    logging.setLogRecordFactory(_correlation_record_factory())
    _FILTER_INSTALLED = True


class LoggingStream(io.TextIOBase):
    """A write-only text stream that turns each complete line into a
    log record.

    Installed as ``sys.stdout``/``sys.stderr`` in the desktop app once
    it has detached from its console (see
    :func:`ficary.entrypoint._quiet_std_streams`). The command-line
    helpers the GUI shares report some things with ``print``; with the
    console gone those writes raised ``OSError`` and the messages were
    lost. Through this stream they become log records, which the GUI's
    status pane and log file already display.

    ``fileno`` reports the descriptor the stream stands in for (by then
    pointed at the null device), so a subprocess handed ``sys.stdout``
    inherits something writable rather than failing to start.

    Re-entrancy: a logging handler that fails writes its complaint to
    ``sys.stderr`` — this object. A thread-local guard turns such
    nested writes into no-ops instead of a recursion.
    """

    def __init__(self, logger_name: str, level: int, *, fd: Optional[int] = None):
        super().__init__()
        self._logger = logging.getLogger(logger_name)
        self._level = level
        self._fd = fd
        self._buffer = ""
        self._lock = threading.Lock()
        self._local = threading.local()

    # ── io.TextIOBase surface ───────────────────────────────

    def writable(self) -> bool:
        return True

    def readable(self) -> bool:
        return False

    def seekable(self) -> bool:
        return False

    def isatty(self) -> bool:
        return False

    @property
    def encoding(self) -> str:
        return "utf-8"

    def fileno(self) -> int:
        if self._fd is None:
            raise io.UnsupportedOperation("fileno")
        return self._fd

    def write(self, text) -> int:
        if not isinstance(text, str):
            text = str(text)
        if getattr(self._local, "emitting", False):
            return len(text)
        with self._lock:
            self._buffer += text
            lines = self._buffer.split("\n")
            self._buffer = lines.pop()
        for line in lines:
            self._emit(line)
        return len(text)

    def flush(self) -> None:
        with self._lock:
            pending, self._buffer = self._buffer, ""
        if pending:
            self._emit(pending)

    def close(self) -> None:
        # The process-wide std streams are never really closed; a caller
        # that does so should not lose the last unterminated line.
        self.flush()

    # ── Internals ───────────────────────────────────────────

    def _emit(self, line: str) -> None:
        line = line.rstrip("\r")
        if not line.strip():
            return
        self._local.emitting = True
        try:
            self._logger.log(self._level, "%s", line)
        except Exception:
            pass
        finally:
            self._local.emitting = False


# ── Details for the log, not for the person watching ─────────────

# ``extra`` for a log call whose line is a detail for whoever reads the
# log afterwards and not news for the person watching: which program
# answered a request, how fast, on which sign-in. The log file takes it
# like any other record. The main window's status log never shows it.
# A command-line run has no log file, so its terminal shows it when
# ``--verbose`` asks for the detail and leaves it out otherwise.
#
# Not the same as ``ui_already_emitted``, which marks a line the person
# has already been shown some other way, and which the terminal
# therefore never prints again, verbose or not.
DETAIL_FOR_THE_LOG = {"detail_for_the_log": True}


def is_detail_for_the_log(record: logging.LogRecord) -> bool:
    """Whether ``record`` was logged with :data:`DETAIL_FOR_THE_LOG`."""
    return bool(getattr(record, "detail_for_the_log", False))


# ── Problems kept out of the status pane ─────────────────────────

# Set while a library update works on a story whose problems the main
# window is not to show: an adult story while Show adult is unticked
# (Matt, 2026-12-18: "the errors for them shouldn't show either. They
# should be logged but not shown in the status window"). The update's
# own lines are held back where they are written; this is for what the
# site's code logs meanwhile, which reaches the pane on its own through
# the root logger ("Forbidden (HTTP 403), retrying...", with the site's
# name or the story's address in some of them).
_problems_for_the_log_only: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "ficary_problems_for_the_log_only", default=False,
)


@contextlib.contextmanager
def problems_for_the_log_only(on: bool = True) -> Generator[None, None, None]:
    """Run a block whose warnings and errors go to the log file and not
    to the main window's status pane. With ``on`` false it changes
    nothing, so a caller needn't write the block twice.

    It holds for the thread that opened it and for the chapter fetches
    :meth:`ficary.scraper.BaseScraper._fetch_parallel` starts from that
    thread, which copy its context."""
    if not on:
        yield
        return
    token = _problems_for_the_log_only.set(True)
    try:
        yield
    finally:
        _problems_for_the_log_only.reset(token)


def is_problem_for_the_log_only(record: logging.LogRecord) -> bool:
    """Whether the status pane is to leave ``record`` out: a warning or
    worse, logged inside :func:`problems_for_the_log_only`. Asked by the
    pane's handler as the record is logged, on the thread logging it."""
    return record.levelno >= logging.WARNING and _problems_for_the_log_only.get()


# What the status pane is told, once each time the trouble starts. Both
# say what went wrong and what to do about it.
LOG_FILE_NOT_MOVED_ASIDE = (
    "A new log file could not be started, because {path} could not be moved aside ({reason}). "
    "Another copy of Ficary, or another program, probably has it open. "
    "Lines go on into the same file, and a new one is tried again every minute, so closing the other copy is all it takes."
)
OLD_LOGS_NOT_MOVED_ALONG = (
    "A new log file could not be started, because its older copies could not be moved along ({reason}). "
    "Nothing is lost: the latest lines are in {kept}. "
    "A new one is tried again every minute, so closing whatever has an old log open is all it takes."
)
LOG_FILE_NOT_WRITTEN = (
    "The log file {path} could not be written to ({reason}), so lines are left out of it for now. "
    "Ficary tries it again every minute; check that its folder can be reached, or choose another in Preferences."
)


class LogFile(logging.handlers.RotatingFileHandler):
    """Ficary's log file: a ``RotatingFileHandler`` that goes on logging when the file can't be moved aside or written to.

    Windows won't rename a file another program has open. With two copies of Ficary writing to one log (Matt, 2026-12-05), the standard handler's rollover failed on every line once the file was full: each line was lost, and a traceback took its place in the status pane, for over an hour. Every failed try also moved the older copies along and deleted the oldest, before finding the file couldn't be moved.

    Here the full file is moved aside under a name of its own first, and the older copies are moved along only once that has worked: the order concurrent-log-handler uses. When the file can't be moved, lines go on into it, the move is tried again a minute later, and the status pane is told once. A file that can't be written to at all (its network drive gone) is told once as well, and tried again a minute later, instead of a traceback for every line.
    """

    TRY_AGAIN_AFTER_S = 60.0

    def __init__(self, filename, *, max_bytes: int, backup_count: int, encoding: str = "utf-8", clock: Callable[[], float] = time.monotonic):
        super().__init__(filename, maxBytes=max_bytes, backupCount=backup_count, encoding=encoding)
        self._clock = clock
        # While these are set, a rollover or a write waits until the time they hold.
        self._no_rollover_until: Optional[float] = None
        self._no_writing_until: Optional[float] = None
        # Each trouble is told once, until it clears.
        self._troubles_told: set[str] = set()
        # What to tell, held until this handler's lock is let go: telling is logging, which comes back here.
        self._to_tell: list[tuple[int, str]] = []
        self._failed_while_writing = False

    def handle(self, record):
        handled = super().handle(record)
        self._tell_what_is_held()
        return handled

    def emit(self, record):
        # A file that couldn't be written to is left alone until it is tried again.
        if self._no_writing_until is not None:
            if self._clock() < self._no_writing_until:
                return
            self._no_writing_until = None
        self._failed_while_writing = False
        super().emit(record)
        if not self._failed_while_writing:
            self._clear_troubles(("write",), "The log file could be written to again.")

    def shouldRollover(self, record):
        if self._no_rollover_until is not None and self._clock() < self._no_rollover_until:
            return False
        return super().shouldRollover(record)

    def doRollover(self):
        if self.stream:
            self.stream.close()
            self.stream = None
        if self.backupCount > 0 and self._start_a_new_file():
            self._no_rollover_until = None
            self._clear_troubles(("move aside", "move along"), "A new log file was started.")
        if not self.delay:
            self.stream = self._open()

    def handleError(self, record):
        trouble = sys.exc_info()[1]
        self._failed_while_writing = True
        # Anything but the file's own trouble is a mistake in a log call, shown as the standard handler shows it.
        if not isinstance(trouble, OSError):
            super().handleError(record)
            return
        # The file is opened afresh when it is tried again, which is what finds a network drive that has come back.
        stream = self.stream
        self.stream = None
        if stream is not None:
            try:
                stream.close()
            except Exception:  # noqa: BLE001 - closing a file that can't be written can fail the same way
                pass
        self._no_writing_until = self._clock() + self.TRY_AGAIN_AFTER_S
        self._tell_once("write", logging.WARNING, LOG_FILE_NOT_WRITTEN.format(path=self.baseFilename, reason=_reason(trouble)))

    def _start_a_new_file(self) -> bool:
        """Move the full file aside under a name of its own, which tests whether it can be moved at all, then the older copies along, the oldest dropped, and the full file to ``.1``. Returns whether that all happened; when it didn't, the full file is back where it was and lines go on into it."""
        moved_aside = f"{self.baseFilename}.rotating-{uuid.uuid4().hex[:8]}"
        try:
            os.rename(self.baseFilename, moved_aside)
        except FileNotFoundError:
            # Nothing to move: the new file is simply opened.
            return True
        except OSError as trouble:
            self._try_again_later("move aside", LOG_FILE_NOT_MOVED_ASIDE.format(path=self.baseFilename, reason=_reason(trouble)))
            return False
        try:
            for number in range(self.backupCount - 1, 0, -1):
                newer = self.rotation_filename(f"{self.baseFilename}.{number}")
                older = self.rotation_filename(f"{self.baseFilename}.{number + 1}")
                if os.path.exists(newer):
                    os.replace(newer, older)
            os.replace(moved_aside, self.rotation_filename(f"{self.baseFilename}.1"))
        except OSError as trouble:
            # The full file goes back where it was, so that lines go on into it rather than a new file being left behind each time this fails.
            kept = moved_aside
            try:
                os.rename(moved_aside, self.baseFilename)
                kept = self.baseFilename
            except OSError:
                # Something has made a new file in its place meanwhile: the full one keeps the name it was moved to.
                pass
            self._try_again_later("move along", OLD_LOGS_NOT_MOVED_ALONG.format(reason=_reason(trouble), kept=kept))
            return False
        return True

    def _try_again_later(self, trouble: str, text: str) -> None:
        self._no_rollover_until = self._clock() + self.TRY_AGAIN_AFTER_S
        self._tell_once(trouble, logging.WARNING, text)

    def _tell_once(self, trouble: str, level: int, text: str) -> None:
        if trouble in self._troubles_told:
            return
        self._troubles_told.add(trouble)
        self._to_tell.append((level, text))

    def _clear_troubles(self, troubles: tuple[str, ...], text: str) -> None:
        """The troubles are over: said in the log file only, and each is told again if it comes back."""
        cleared = self._troubles_told.intersection(troubles)
        if not cleared:
            return
        self._troubles_told.difference_update(cleared)
        self._to_tell.append((logging.DEBUG, text))

    def _tell_what_is_held(self) -> None:
        if not self._to_tell:
            return
        self.acquire()
        try:
            held = self._to_tell
            self._to_tell = []
        finally:
            self.release()
        for level, text in held:
            logging.getLogger(__name__).log(level, "%s", text)


def _reason(trouble: OSError) -> str:
    """What the system said, without the error number in front: "The process cannot access the file because it is being used by another process"."""
    return trouble.strerror or str(trouble)
