"""Base scraper with HTTP fetching, caching, and rate-limit handling."""

import contextvars
import json
import hashlib
import logging
import random
import re
import threading
import time
from urllib.parse import urlsplit
from pathlib import Path
from typing import Optional, Union

from bs4 import BeautifulSoup
from curl_cffi import requests as curl_requests

# Imported as names at module scope so a curl_cffi rename breaks at
# import time. Referencing them as attribute lookups inside an
# ``except`` clause instead means the lookup only runs while an
# exception is in flight — a missing name becomes an AttributeError
# that masks the network error and skips the retry entirely.
from curl_cffi.requests.exceptions import (
    ConnectionError as CurlConnectionError,
    Timeout as CurlTimeout,
)

from .logging_utils import record_transient_403, redact_headers, redact_url
from .models import Chapter, Story

logger = logging.getLogger(__name__)

_SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.\-]*://", re.I)


def ensure_scheme(url: str) -> str:
    """Prepend ``https://`` to a bare-host URL (``fanfiction.net/s/1``) so
    :func:`urlsplit` can populate the hostname. URLs that already carry a
    scheme, and bare ids / free text with no dotted host, pass through
    unchanged — preserving the FFN-fallback for bare numeric ids.
    """
    s = (url or "").strip()
    if not s or _SCHEME_RE.match(s):
        return s
    head = s.split("/", 1)[0]
    return f"https://{s}" if "." in head else s

BROWSERS = ["chrome", "chrome", "safari", "edge"]

# Rate-limit / retry tunables, centralised so they're easy to find.
INITIAL_BACKOFF_S = 30
"""Seconds to wait on the first 429/503 or connection-error retry."""

MAX_BACKOFF_S = 300
"""Upper bound on the doubling backoff — 5 min is long enough that any
server bucket has reset, short enough to not look hung."""

TIMEOUT_RETRY_SLEEP_S = 10
"""Fixed wait after a request-level timeout (not rate-limit) before retry."""

FORBIDDEN_QUICK_RETRY_S = 2
"""Initial wait on HTTP 403. Short because FFN's Cloudflare challenges
unknown fingerprints on first contact but its edge cache is populated
at the moment of the challenge — the retry almost always succeeds via
``cf-cache-status: HIT``, not by passing the challenge, so we just need
enough delay for the cache to be visible (2–4s with jitter). Longer
sleeps were pure wasted time per chapter."""

CONNECTION_ERROR_JITTER_S = 5
"""Extra random jitter (0..N seconds) added to the connection-error
backoff so concurrent workers don't retry in lockstep."""

FORBIDDEN_SLOW_RETRY_S = 30
"""Wait on the last two 403 retries, paired with a browser rotation —
gives Cloudflare fingerprints time to age out."""

TRANSIENT_PAGE_RETRY_S = 10
"""First wait after a site answers HTTP 200 with a page saying the
content is not there *yet* (FanFiction.net's "Chapter not found" for a
chapter its own chapter menu lists). Doubles per attempt up to
``TRANSIENT_PAGE_MAX_RETRY_S``."""

TRANSIENT_PAGE_MAX_RETRY_S = 60
"""Cap on the transient-page wait. FFN's own notice puts propagation at
"up to 15 minutes"; a library sweep cannot park on one chapter for that
long, so after roughly two minutes the story fails with a clear
message, stays queued, and the next run retries it."""

RATE_LIMIT_JITTER_FRAC = 0.1
"""Jitter added to each 429/503 backoff (fraction of the backoff)."""

AIMD_DECAY_FACTOR = 0.9
"""Per-success multiplicative decay toward ``delay_floor``. 10% per
chapter recovers from a rate-limit bump over ~20 fetches."""

AIMD_BUMP_FLOOR_S = 2.0
"""Minimum post-429 delay even when AIMD's current delay was zero —
'0 × 2 = 0' would otherwise strand us at floor=0 forever."""

BLOCK_CHECK_PREFIX_BYTES = 2000
"""How much of a response body to scan for Cloudflare/404 markers.
The challenge page always puts its signature in the first kilobyte;
AO3 has its own larger prefix (see ao3.py) for the adult-gate check."""

DIAGNOSTIC_BODY_PREFIX_BYTES = 300
"""How much of a non-200 body to emit in the debug diagnostic line.
Enough to catch Cloudflare challenge markers, Turnstile widgets, and
FFN's own denial templates without flooding the log."""

# Critical-CH client-hint values to match curl_cffi 0.15's "chrome"
# impersonation (Chrome 146 on macOS 10.15.7 Intel). Real Chrome sends
# the three low-entropy hints (``Sec-CH-UA``, ``-Mobile``, ``-Platform``)
# on every request and the high-entropy ones below only when a prior
# response advertised them via ``Accept-CH``. curl_cffi ships the low-
# entropy set but never answers ``Critical-CH``, so FFN's Cloudflare —
# which lists the full set in ``Critical-CH`` and challenges requests
# missing them — 403s every first contact. Sending the high-entropy
# hints proactively short-circuits the challenge.
#
# These values drift when curl_cffi bumps its Chrome target; update
# them to match when refreshing the dependency. Keep them in sync
# with the User-Agent curl_cffi injects (Chromium version + OS).
_CHROMIUM_CLIENT_HINTS = {
    "Sec-CH-UA-Bitness": '"64"',
    "Sec-CH-UA-Arch": '"x86"',
    "Sec-CH-UA-Full-Version": '"146.0.0.0"',
    "Sec-CH-UA-Model": '""',
    "Sec-CH-UA-Platform-Version": '"10.15.7"',
    "Sec-CH-UA-Full-Version-List": (
        '"Chromium";v="146.0.0.0", '
        '"Not-A.Brand";v="24.0.0.0", '
        '"Google Chrome";v="146.0.0.0"'
    ),
}


class RateLimitError(Exception):
    """Raised when rate-limit retries are exhausted."""


def _not_a_fanfiction_net_story(text: str) -> str:
    """Why ``text`` is not a FanFiction.net story, for the user.

    An address from a site Ficary does not support lands on the
    FanFiction.net adapter (it takes bare story numbers, so it is the
    fallback), and its message used to name FanFiction.net's address
    shape whatever site the address was from. For another site it now
    says Ficary does not download from it, and which sites it does.
    """
    candidate = text if "://" in text else "https://" + text
    try:
        host = (urlsplit(candidate).hostname or "").lower()
    except ValueError:
        host = ""
    if host and "." in host and " " not in host and not (
        host == "fanfiction.net" or host.endswith(".fanfiction.net")
    ):
        from .sites import supported_sites

        return (
            f"Ficary does not download from {host}. It works with: "
            + ", ".join(supported_sites()) + "."
        )
    return (
        f"Cannot parse story ID from: {text!r}\n"
        "Expected a URL like https://www.fanfiction.net/s/12345 or a numeric ID."
    )


class SignInRequiredError(RateLimitError):
    """The site answered 403 with its sign-in page: the page is only open
    to signed-in members, and retrying will not change that.

    A RateLimitError, so every caller that stops, reports and moves on
    for one does the same for this. It used to be one: after about a
    minute of retries and browser rotations, the user was told "Failed
    after 5 retries" and, on the command line, to slow down.
    """


_SIGN_IN_TITLE_RE = re.compile(r"\b(?:log\s*-?\s*in|sign\s*-?\s*in)\b", re.IGNORECASE)
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def _is_sign_in_page(resp) -> bool:
    """Whether a response is a site's sign-in page, judged by its title
    ("Log in | The Tickling Media Forum", "Sign In", "Login")."""
    try:
        match = _TITLE_RE.search(resp.text or "")
    except Exception:  # noqa: BLE001 - no text, no verdict
        return False
    return bool(match and _SIGN_IN_TITLE_RE.search(match.group(1)))


class StoryNotFoundError(Exception):
    """Raised when the story does not exist."""


class TransientPageError(ValueError):
    """The site answered HTTP 200 with a page saying the content is not
    available *yet* — a condition to retry, not a verdict.

    Raised by a scraper's :meth:`BaseScraper._check_for_transient`;
    the fetch loop retries with a growing wait and re-raises it with
    the attempt count once the budget is spent. Subclasses
    :class:`ValueError` so the download path's existing
    ``except ValueError`` reporting shows the message carried here
    instead of a generic parse failure.
    """


class CloudflareBlockError(Exception):
    """Raised when Cloudflare blocks the request."""


class CloudflareChallengeError(CloudflareBlockError):
    """Raised when Cloudflare served an *interactive* challenge
    (``cf-mitigated: challenge``) that HTTP/TLS impersonation cannot
    solve — the challenge is cleared only by executing Cloudflare's
    JavaScript, which ``curl_cffi`` does not do.

    Subclasses :class:`CloudflareBlockError` so every existing
    ``except CloudflareBlockError`` handler catches it; the actionable
    guidance (wait it out / supply a cf_clearance cookie + matching
    User-Agent / use --cf-solve) rides in the exception message.
    """


def _default_cache_dir() -> Optional[Path]:
    """Return the default chapter-cache dir, creating it if needed, or
    None when it can't be created.

    Returning None (rather than raising) lets ``BaseScraper.__init__``
    degrade to caching-off instead of blocking every download on a
    read-only or unwritable home — the cache is an optimisation, not a
    prerequisite for downloading.
    """
    # Frozen Windows builds keep their chapter cache inside the
    # portable folder so uninstall is still "delete the folder".
    try:
        from . import portable
        if portable.is_frozen():
            path = portable.cache_dir()
            path.mkdir(parents=True, exist_ok=True)
            return path
    except Exception:
        pass
    try:
        path = Path.home() / ".cache" / "ficary"
        path.mkdir(parents=True, exist_ok=True)
        return path
    except OSError as exc:
        logger.warning(
            "Chapter cache unavailable (%s); downloading with cache off", exc,
        )
        return None


class CookieAuthMixin:
    """Optional session-cookie auth for sites that gate content behind a
    login (webnovel paid chapters, AO3 restricted works).

    A subclass mixes this in *before* :class:`BaseScraper`, sets
    ``_auth_cookie_domain``, and forwards a ``session_cookie`` kwarg (a raw
    ``Cookie:`` header string copied from a logged-in browser) to
    ``super().__init__``. The parsed pairs are seeded onto every session the
    scraper builds — the main-thread session and every parallel worker — so
    the logged-in state isn't confined to the first request.

    Accepting the whole header verbatim (rather than named cookies) is
    forward-compatible: if a site renames or adds auth cookies, the user's
    pasted header still carries them.
    """

    _auth_cookie_domain = ""

    def __init__(self, *args, session_cookie: str = "",
                 session_user_agent: str = "", **kwargs):
        super().__init__(*args, **kwargs)
        self._auth_cookies = self._parse_cookie_header(session_cookie)
        # Optional browser User-Agent to pin alongside the cookies.
        # Cloudflare binds a cf_clearance cookie to the IP + User-Agent +
        # TLS fingerprint that solved the challenge, so a pasted clearance
        # cookie only validates when the UA matches the browser that
        # minted it. Empty = keep the impersonation profile's own UA,
        # which is correct for plain login cookies (Webnovel, etc.) that
        # aren't UA-bound.
        self._auth_user_agent = (session_user_agent or "").strip()
        if self._auth_cookies or self._auth_user_agent:
            self._apply_auth_cookies(self.session)

    @staticmethod
    def _parse_cookie_header(raw: str) -> list[tuple[str, str]]:
        """Parse ``a=1; b=2`` into ``[("a", "1"), ("b", "2")]``."""
        pairs = []
        for chunk in (raw or "").split(";"):
            chunk = chunk.strip()
            name, sep, value = chunk.partition("=")
            if sep and name.strip():
                pairs.append((name.strip(), value.strip()))
        return pairs

    def _apply_auth_cookies(self, sess) -> None:
        for name, value in self._auth_cookies:
            sess.cookies.set(
                name=name, value=value,
                domain=self._auth_cookie_domain, path="/",
            )
        ua = getattr(self, "_auth_user_agent", "")
        if ua:
            sess.headers["User-Agent"] = ua
            # Drop the canned Chromium client hints: they advertise a
            # fixed macOS/x86 Chrome build that would contradict a pasted
            # Windows/Linux UA and re-flag the request as inconsistent.
            # The cf_clearance cookie is what clears the challenge; the UA
            # just has to match the one that solved it.
            for hint in _CHROMIUM_CLIENT_HINTS:
                sess.headers.pop(hint, None)

    def _new_session(self, browser: Optional[str] = None):
        # Re-seed auth cookies onto every session the base class builds.
        # getattr guard: BaseScraper.__init__ builds the first session
        # before this mixin's __init__ has set the attribute.
        sess = super()._new_session(browser)
        if getattr(self, "_auth_cookies", None) or getattr(
            self, "_auth_user_agent", "",
        ):
            self._apply_auth_cookies(sess)
        return sess

    @property
    def has_auth(self) -> bool:
        return bool(getattr(self, "_auth_cookies", None))


def _normalise_chapter_title(title: str) -> str:
    """Fold a chapter title for comparison.

    Sites re-render the same title with different whitespace and case
    between the listing and the chapter page, and a numeric prefix
    ("3. Homecoming" vs "Homecoming") moves with the ordinal. Comparing
    the fuzzy form keeps a cosmetic difference from forcing a refetch
    of an entire story.
    """
    text = (title or "").strip().lower()
    text = re.sub(r"^\s*\d+\s*[.):-]\s*", "", text)
    return re.sub(r"\s+", " ", text)


def chapter_cache_key(chapter_url) -> Optional[str]:
    """A stable per-chapter cache stem derived from its canonical URL.

    Returns ``None`` when there is no URL to key on, which makes the
    caller fall back to the ordinal stem. The digest is short but wide
    enough that one story's chapters cannot collide, and it is stable
    across processes and releases — unlike ``hash()``.
    """
    url = (chapter_url or "").strip()
    if not url:
        return None
    digest = hashlib.sha1(
        url.encode("utf-8"), usedforsecurity=False,
    ).hexdigest()
    return f"chu_{digest[:16]}"


class BaseScraper:
    """Shared HTTP, retry, and cache logic for all site scrapers."""

    site_name = "unknown"

    _browser_fetch_challenge = False
    """When True, this scraper clears a Cloudflare interactive challenge by
    fetching the page in a real browser (see ``_browser_fetch`` /
    ``cf_solve.fetch``) rather than the in-process cookie-solver. Set on
    scrapers whose sites use the interactive challenge (AO3). It disables
    the old ``_invoke_cf_solver`` / ``_maybe_seed_cf_cookies`` path so the
    two don't both launch a browser for the same download."""

    response_encoding: Optional[str] = None
    """Force ``resp.text`` decoding to this codec instead of trusting
    the server's Content-Type header. Set on subclasses where the
    server lies about its charset — BDSM Library, for instance, sends
    ``Content-Type: text/html; charset=UTF-8`` but the actual bytes
    are Windows-1252, so smart quotes / em-dashes decode as U+FFFD
    replacements. Default ``None`` keeps the existing
    "trust the header" behaviour for every other site.
    """

    def __init_subclass__(cls, **kwargs):
        """Wrap each subclass's ``download`` method so every call runs
        inside a fresh :func:`~ficary.logging_utils.correlation_context`.

        Effect: every log line emitted during a story download is
        tagged with a short ``[dl-<id>]`` prefix that ties together
        the metadata fetch, per-chapter retries, rate-limit warnings,
        and cache writes for that one story. Concurrent downloads
        (library-wide update passes) stay distinguishable in the log
        without any callsite having to know the feature exists.

        Implementation detail: we wrap at class-definition time rather
        than at call time, so the site scrapers can keep overriding
        ``download`` directly without needing to cooperate with the
        correlation machinery. The wrapper is also idempotent — a
        subclass that inherits ``download`` from an intermediate
        subclass won't get wrapped twice.
        """
        super().__init_subclass__(**kwargs)
        fn = cls.__dict__.get("download")
        if fn is None or getattr(fn, "__ficary_cid_wrapped__", False):
            return

        from .logging_utils import correlation_context

        def wrapped(self, *args, **kw):
            with correlation_context():
                return fn(self, *args, **kw)

        wrapped.__name__ = fn.__name__
        wrapped.__qualname__ = fn.__qualname__
        wrapped.__doc__ = fn.__doc__
        wrapped.__wrapped__ = fn
        wrapped.__ficary_cid_wrapped__ = True
        cls.download = wrapped

    def __init__(
        self,
        delay_range: Optional[tuple[float, float]] = None,
        delay_floor: float = 0.0,
        delay_start: float = 0.0,
        delay_ceiling: float = 60.0,
        max_retries: int = 5,
        timeout: int = 30,
        cache_dir: Optional[Union[str, Path]] = None,
        use_cache: bool = True,
        chunk_size: int = 0,
        chunk_delay_range: tuple[float, float] = (60.0, 75.0),
        use_wayback: bool = False,
        concurrency: int = 1,
        cf_solve: bool = False,
    ) -> None:
        # Two rate-limit modes:
        #   * delay_range set → static random.uniform(*delay_range) between
        #     fetches. The CLI's --delay-min/--delay-max lands here.
        #   * delay_range None → AIMD: start at delay_start, decay 10% per
        #     successful fetch toward delay_floor, double on 429/503 up to
        #     delay_ceiling. Sites that don't rate-limit end up at floor=0.
        self.delay_range = delay_range
        self.delay_floor = max(0.0, float(delay_floor))
        self.delay_ceiling = max(self.delay_floor, float(delay_ceiling))
        self._current_delay = min(
            self.delay_ceiling,
            max(self.delay_floor, float(delay_start)),
        )
        self.max_retries = max_retries
        self.timeout = timeout
        # Resolve the cache dir defensively: a read-only or unwritable
        # home (locked-down machine, portable install on read-only
        # media) must NOT abort scraper construction and block all
        # downloads — the cache is an optimisation. On failure, degrade
        # to caching off. (_default_cache_dir returns None when it
        # can't create the root; an explicit cache_dir is trusted, with
        # per-story mkdir already guarded in _story_cache_dir.)
        resolved_cache_dir = None
        if use_cache:
            resolved_cache_dir = (
                Path(cache_dir) if cache_dir else _default_cache_dir()
            )
            if resolved_cache_dir is None:
                use_cache = False
        self.use_cache = use_cache
        self.cache_dir = resolved_cache_dir
        self.chunk_size = chunk_size
        self.chunk_delay_range = chunk_delay_range
        self.use_wayback = use_wayback
        # Opt-in Playwright-backed Cloudflare-challenge fallback. Off
        # by default because the dependency is heavy (~300MB browser
        # binary) and most 403s resolve via the built-in retry path.
        # When enabled, a persistent 403 triggers one real-browser
        # challenge pass whose solved cookies are injected into the
        # session and cached on disk for the ``COOKIE_CACHE_TTL_S``
        # window so subsequent fetches stay fast.
        self.cf_solve = bool(cf_solve)
        # Per-host attempt tracking so we don't re-invoke Playwright
        # on every 403 for the same host inside one process — the
        # solver is expensive. Values: True = solved successfully,
        # False = attempted and failed/bailed. Either way, once an
        # entry exists we don't retry the slow path in this process.
        self._cf_solve_host_state: dict[str, bool] = {}
        self._cf_solve_lock = threading.Lock()
        # Parallel chapter fetching. AIMD applies here too: we start at the
        # subclass's configured concurrency and halve it whenever a batch
        # trips a 429/503 (detected via `_current_delay` bumping up). FFN
        # stays at 1 — it captcha-bans on bulk, parallel or not.
        self.concurrency = max(1, int(concurrency))
        self._fetch_count = 0
        self._browser = "chrome"
        # curl_cffi sessions wrap a libcurl easy handle that is NOT safe to
        # share across threads. We keep one session per thread via
        # ``_tls.session`` so the same scraper can be reused by a
        # thread-pooled probe/download loop without races. ``self.session``
        # is the main-thread session and stays exposed for legacy callers
        # (and tests that monkey-patch it).
        self._tls = threading.local()
        # ``_state_lock`` guards the shared AIMD state (``_current_delay``,
        # ``_fetch_count``) and the ``_browser`` rotation. curl session
        # objects themselves are not shared, so they don't need the lock.
        self._state_lock = threading.Lock()
        self.session = self._new_session()
        self._tls.session = self.session

    def _new_session(self, browser: Optional[str] = None):
        """Construct a curl_cffi Session with the requested impersonation
        and any extra headers the profile needs to look like the real
        browser to a strict Cloudflare deployment (client hints).

        ``browser`` is snapshotted from ``self._browser`` under the
        state lock when omitted, so a concurrent ``_rotate_browser``
        can't half-mutate the new session into a "Safari fingerprint +
        Chromium client hints" mismatch that would scream "bot" at
        Cloudflare on first contact.
        """
        if browser is None:
            with self._state_lock:
                browser = self._browser
        sess = curl_requests.Session(impersonate=browser)
        if browser in ("chrome", "edge"):
            sess.headers.update(_CHROMIUM_CLIENT_HINTS)
        return sess

    def _session(self):
        """Return the curl_cffi session for the current thread, lazily
        created on first use. Worker threads in a shared-scraper probe/
        download pool call this instead of touching ``self.session``."""
        sess = getattr(self._tls, "session", None)
        if sess is None:
            sess = self._new_session()
            self._tls.session = sess
        return sess

    def _rotate_browser(self):
        """Pick a new impersonation profile (shared state) and swap out
        the *current thread's* session. Returns the new session so
        callers inside ``_fetch`` can rebind their local ``sess`` —
        previously the rotation only updated ``_tls.session``, so the
        in-flight retry loop kept hitting Cloudflare with the same
        flagged fingerprint and the rotation was effectively a no-op
        for the request that triggered it.

        Other threads keep their existing sessions until they naturally
        create a fresh one — rotating every thread in lockstep would
        throw away useful HTTP/2 connection reuse on threads that
        weren't rate-limited.
        """
        if getattr(self, "_auth_user_agent", ""):
            # A pinned browser UA means we're replaying a cf_clearance
            # cookie bound to a specific UA + TLS fingerprint. Rotating the
            # impersonation profile would change the JA3 and invalidate the
            # clearance, so hold the current session steady.
            return self._session()
        with self._state_lock:
            browser = random.choice(BROWSERS)
            self._browser = browser
        new_sess = self._new_session(browser)
        self._tls.session = new_sess
        if threading.current_thread() is threading.main_thread():
            self.session = new_sess
        logger.debug("Rotated to browser impersonation: %s", browser)
        return new_sess

    def _check_for_blocks(self, html: str) -> None:
        lower = html[:BLOCK_CHECK_PREFIX_BYTES].lower()
        if "just a moment" in lower and "cloudflare" in lower:
            raise CloudflareBlockError(
                "Cloudflare challenge detected. "
                "Try increasing delays or waiting before retrying."
            )

    def _check_for_transient(self, html: str, url: str) -> None:
        """Raise :class:`TransientPageError` if ``html`` is a 200 that
        says "not yet" rather than delivering the page.

        Runs in the fetch loop after :meth:`_check_for_blocks`, so a
        site adapter that recognises its own "try again shortly" page
        gets a retry with backoff instead of a parse failure that
        fails the whole story. The base class recognises nothing.
        """
        return None

    def _forbidden_page_problem(self, resp, url: str):
        """An error to raise at once for a 403 this site's page explains,
        or None to go on with the usual retries. A site whose refusal
        page says why (a paywall, an age gate) overrides this, so the
        user is told that instead of "Failed after N retries"."""
        return None

    def _log_fetch_diagnostic(self, resp, sess, label: str, url: str) -> None:
        """Emit a DEBUG line describing a response, for 403 root-causing.

        Captures the fields needed to tell apart cookie-jar drift,
        Cloudflare gating, and impersonation-profile mismatches:
        current browser profile, cookie-jar contents, response headers,
        and (for non-200s) a body prefix where CF challenge pages put
        their signature.
        """
        if not logger.isEnabledFor(logging.DEBUG):
            return
        # Redact before the dict ever reaches the formatter: Set-Cookie
        # lands here with a live session value, and a debug log routinely
        # gets pasted into a bug report.
        headers = redact_headers(getattr(resp, "headers", {}))
        # curl_cffi's Cookies object iterates as cookie names (strings),
        # not Cookie objects — the underlying jar is what holds Cookie
        # records with .name/.value/.domain. Use the jar for an accurate
        # picture of what the session will send back.
        try:
            jar_cookies = list(sess.cookies.jar)
            cookie_names = sorted({f"{c.name}@{c.domain}" for c in jar_cookies})
        except Exception:
            cookie_names = []
        body_prefix = ""
        if resp.status_code != 200:
            body_prefix = resp.text[:DIAGNOSTIC_BODY_PREFIX_BYTES].replace(
                "\n", " ",
            )
        logger.debug(
            "%s url=%s profile=%s status=%d jar=%s headers=%s body[:%d]=%r",
            label, redact_url(url), self._browser, resp.status_code,
            cookie_names, headers, DIAGNOSTIC_BODY_PREFIX_BYTES, body_prefix,
        )

    def _host_for_url(self, url: str) -> str:
        """Extract ``example.com`` from ``https://www.example.com/...``
        so the cf-solve state map keys by host the way the cookie jar
        does. Mirror the ``www.`` collapse the cookie cache uses."""
        from urllib.parse import urlparse
        host = (urlparse(url).hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        return host

    def _maybe_seed_cf_cookies(self, sess, url: str) -> bool:
        """Before invoking Playwright, try the on-disk cookie cache.

        A previous run — or a sibling worker thread in this run — may
        have already solved the challenge for this host; applying
        those cookies to the current session is a cheap disk read
        and avoids another Playwright launch.

        Intentionally re-reads the cache on *every* 403 rather than
        caching "already tried this host". Under concurrent library
        updates, worker A solves the challenge and persists cookies
        after worker B has already hit its first 403; B needs to be
        able to pick up A's freshly-written cookies on its next 403
        retry instead of being short-circuited by a per-session
        "already seeded" flag. The cost is one ~200-byte JSON read
        per 403, which is negligible against the retry-loop cost
        the seed avoids.
        """
        if not self.cf_solve or self._browser_fetch_challenge:
            return False
        host = self._host_for_url(url)
        if not host:
            return False
        try:
            from . import cf_solve
        except ImportError:
            return False
        cached = cf_solve.load_cached(host)
        if cached is None:
            return False
        cf_solve.inject_into_session(sess, cached)
        logger.info(
            "cf-solve: reused cached challenge cookies for %s", host,
        )
        return True

    def _invoke_cf_solver(self, sess, url: str) -> bool:
        """Run the Playwright-backed challenge solver for ``url``'s
        host and, on success, inject the cookies into ``sess``.

        Returns True when the caller should retry the current URL,
        False when the solver bailed (unavailable, already failed
        for this host, or raised). Errors are logged and swallowed so
        a solver failure never crashes the fetch loop — the caller
        falls back to the normal 403 retry behaviour.
        """
        if not self.cf_solve or self._browser_fetch_challenge:
            return False
        host = self._host_for_url(url)
        if not host:
            return False
        with self._cf_solve_lock:
            prior = self._cf_solve_host_state.get(host)
            if prior is not None:
                # Already tried once this process. True = succeeded
                # previously (cookies already in the jar, nothing to
                # do); False = failed and we don't retry.
                return False
            # Mark as in-flight so a concurrent worker that hits 403
            # at the same time doesn't also invoke Playwright. We'll
            # set the real outcome below.
            self._cf_solve_host_state[host] = False
        try:
            from . import cf_solve
        except ImportError:
            return False
        try:
            result = cf_solve.solve(url)
        except cf_solve.SolverUnavailable as exc:
            logger.warning(
                "cf-solve: Playwright unavailable (%s); "
                "falling back to normal 403 retries.", exc,
            )
            return False
        except Exception as exc:
            logger.warning(
                "cf-solve: solver failed for %s: %s", url, exc,
            )
            # Transient failure: clear the in-flight marker so a later 403
            # burst on the same host can attempt the solver again.
            with self._cf_solve_lock:
                self._cf_solve_host_state.pop(host, None)
            return False
        cf_solve.inject_into_session(sess, result)
        cf_solve.persist(host, result)
        with self._cf_solve_lock:
            self._cf_solve_host_state[host] = True
        logger.info(
            "cf-solve: solved Cloudflare challenge for %s; "
            "cookies persisted for next run.", host,
        )
        return True

    def _browser_fetch(self, url: str) -> str:
        """Fetch ``url`` through a real browser that the user uses to clear
        a Cloudflare interactive challenge, returning the page HTML.

        This is the robust path for sites behind the interactive
        ("verify you are human") challenge: the browser that passes the
        challenge fetches the bytes itself, so no cookie is handed to
        curl_cffi (Cloudflare binds cf_clearance to the browser's TLS
        fingerprint, which curl_cffi can't reproduce). Requires the
        ``cf-solve`` extra; raises :class:`CloudflareChallengeError` when
        it isn't available or the user doesn't complete the challenge, so
        callers can surface one clear message.
        """
        from . import cf_solve
        try:
            return cf_solve.fetch(url, log_callback=logger.info)
        except cf_solve.SolverUnavailable as exc:
            raise CloudflareChallengeError(
                f"{url} needs the Cloudflare challenge solver, which isn't "
                f"ready ({exc}). Install it from the Edit menu → Optional "
                "Features and fully restart ficary."
            ) from exc
        except Exception as exc:
            raise CloudflareChallengeError(
                f"Could not clear the Cloudflare challenge for {url}: {exc}"
            ) from exc

    def _try_wayback(self, url: str) -> Optional[str]:
        """Ask archive.org for the latest snapshot of `url` and return its
        HTML body, or None if nothing is archived. The Wayback toolbar
        gets injected into the page but the original DOM is preserved,
        so scraper selectors still match.
        """
        sess = self._session()
        try:
            avail = sess.get(
                f"https://archive.org/wayback/available?url={url}",
                timeout=self.timeout,
            )
            if avail.status_code != 200:
                return None
            data = avail.json()
            snap = (data.get("archived_snapshots") or {}).get("closest") or {}
            if not snap.get("available") or snap.get("status") != "200":
                return None
            snap_url = snap["url"]
            logger.info("Falling back to Wayback snapshot: %s", snap_url)
            page = sess.get(snap_url, timeout=self.timeout)
            if page.status_code == 200:
                return page.text
        except Exception as exc:
            logger.debug("Wayback fallback failed: %s", exc)
        return None

    def _fetch(self, url: str, session=None) -> str:
        """Fetch ``url`` with retry + rate-limit handling.

        Retry policy:
          * 200: success; on a success *after* a prior 429/503 we call
            ``_bump_delay_up`` so the AIMD delay reflects the new throttle.
          * 429/503: doubling backoff (``INITIAL_BACKOFF_S`` →
            ``MAX_BACKOFF_S``) with jitter, plus browser-impersonation
            rotation.
          * 404: raise ``StoryNotFoundError`` (with Wayback fallback if
            ``use_wayback``).
          * 403: short retry with browser rotation on the last two
            attempts — usually the site has fingerprinted us, and a
            fresh curl-cffi session fixes it.
          * Connection errors / timeouts: retry with the same doubling
            backoff as 429s.

        Args:
            url: Absolute URL to fetch.
            session: Optional per-request curl session. Parallel workers
                pass their own so they don't race on the shared one.

        Returns:
            The response body as text.

        Raises:
            RateLimitError: retries exhausted without a 200.
            StoryNotFoundError: upstream returned 404.
            CloudflareBlockError: a Cloudflare challenge page was served.
        """
        # User-typed URLs (GUI box, CLI arg) can arrive scheme-less.
        # libcurl guesses ``http://`` for those, and some hosts (FFN's
        # apex domain among them) never answer port 80 — the fetch
        # hangs to timeout on every attempt.
        url = ensure_scheme(url)
        sess = session if session is not None else self._session()
        backoff = INITIAL_BACKOFF_S
        hit_rate_limit = False
        last_was_403 = False
        # Snapshot of ``_current_delay`` taken when entering the
        # rate-limit branch. ``_bump_delay_up`` only bumps the shared
        # delay if the shared value is still ``delay_at_throttle`` on
        # success; this prevents a thundering-herd of parallel workers
        # each doubling the delay once for the same 429 window
        # (concurrency=5 would otherwise yield a 32× multiplication
        # before the first retry settled). ``None`` while no throttle
        # has been seen on this call.
        delay_at_throttle: Optional[float] = None
        # Seed cached Cloudflare cookies at most once per fetch. Re-seeding
        # the same on-disk cookie on every challenge just replays a
        # known-bad clearance and burns the whole retry budget in
        # milliseconds without ever rotating the browser profile or
        # invoking the Playwright solver (audit #7). After the one seed,
        # subsequent challenges fall through to rotation / the solver.
        seeded_cf_cookies = False
        # Whether any response in this fetch carried ``cf-mitigated:
        # challenge`` — Cloudflare's signal that it served an interactive
        # challenge. Impersonation can't clear one, so on exhaustion we
        # raise the actionable CloudflareChallengeError instead of the
        # generic RateLimitError, and we skip the futile slow-retry tier.
        saw_cf_challenge = False
        logged_cf_challenge = False
        # Backoff for a 200 whose body says the content is not there
        # yet (``_check_for_transient``); doubles per attempt.
        transient_wait = TRANSIENT_PAGE_RETRY_S
        transient_waited = 0.0
        transient_retries = 0
        for attempt in range(self.max_retries):
            try:
                resp = sess.get(url, timeout=self.timeout)
            except CurlConnectionError as exc:
                logger.warning(
                    "Connection error (attempt %d/%d): %s",
                    attempt + 1, self.max_retries, exc,
                )
                time.sleep(backoff + random.uniform(0, CONNECTION_ERROR_JITTER_S))
                backoff = min(backoff * 2, MAX_BACKOFF_S)
                continue
            except CurlTimeout:
                logger.warning(
                    "Request timed out (attempt %d/%d)",
                    attempt + 1, self.max_retries,
                )
                time.sleep(TIMEOUT_RETRY_SLEEP_S)
                continue
            except OSError as exc:
                # A low-level OS/socket handle failure from the transport
                # layer — notably Windows "[WinError 6] The handle is
                # invalid", observed on frozen builds when a per-thread
                # curl session's socket handle goes bad partway through a
                # library-update sweep. Left unhandled it propagates out
                # of _fetch and fails the probe/download for that one
                # story, even though a retry on a fresh session succeeds.
                # Rotate to a new session (a fresh handle clears the bad
                # one) and retry with the same backoff as a connection
                # error, so a transient handle glitch no longer silently
                # skips a story. After max_retries the loop falls through
                # to the retries-exhausted RateLimitError, which is a far
                # clearer report than a raw WinError.
                logger.warning(
                    "OS error on fetch (attempt %d/%d): %s",
                    attempt + 1, self.max_retries, exc,
                )
                try:
                    sess = self._rotate_browser()
                except Exception:
                    logger.debug(
                        "session rotation after OS error failed",
                        exc_info=True,
                    )
                time.sleep(backoff + random.uniform(0, CONNECTION_ERROR_JITTER_S))
                backoff = min(backoff * 2, MAX_BACKOFF_S)
                continue

            resp_headers = getattr(resp, "headers", None)
            if resp_headers is not None and (
                (resp_headers.get("cf-mitigated") or "").lower() == "challenge"
            ):
                saw_cf_challenge = True
                if not logged_cf_challenge:
                    logged_cf_challenge = True
                    logger.warning(
                        "Cloudflare interactive challenge (cf-mitigated: "
                        "challenge) on %s — browser impersonation can't "
                        "solve this; see the final error for options.",
                        self._host_for_url(url),
                    )
                # Scrapers that clear the challenge in a real browser
                # (``_browser_fetch``) shouldn't burn the retry budget on
                # curl attempts that can't pass it — bail now so the caller
                # hands off to the browser immediately.
                if self._browser_fetch_challenge:
                    break

            if resp.status_code == 200:
                # Force a non-default decoding codec on sites whose
                # Content-Type header lies (see ``response_encoding``
                # on :class:`BaseScraper`). Has to fire before any
                # ``resp.text`` access — curl_cffi memoises the
                # decoded text once requested.
                if self.response_encoding:
                    resp.encoding = self.response_encoding
                # ``_check_for_blocks`` raises if Cloudflare served the
                # "Just a moment…" challenge as HTTP 200 (the standard
                # CF interstitial shape). The retry loop is the right
                # place to handle it: the same browser-rotation /
                # cookie-cache strategy that resolves a 403 challenge
                # also resolves the 200 variant. Without this branch
                # one bad-fingerprint response killed the whole
                # download, even though the retry path was already
                # there for the 403 form of the same failure mode.
                # ``StoryNotFoundError`` and ``AO3LockedError`` (raised
                # by site-specific overrides of ``_check_for_blocks``)
                # remain terminal — those describe a definitive answer
                # from the site, not a fingerprint problem.
                try:
                    self._check_for_blocks(resp.text)
                except CloudflareBlockError:
                    self._log_fetch_diagnostic(
                        sess=sess, resp=resp, url=url,
                        label="200-cloudflare-challenge",
                    )
                    if attempt >= self.max_retries - 1:
                        raise
                    last_was_403 = True
                    # Match the 403 branch's shape: try the cookie cache
                    # first (cheap, often resolves the challenge in one
                    # retry without rotation) and only rotate the
                    # impersonation profile if seeding wasn't applicable
                    # or didn't help. The pre-fix version called
                    # ``_maybe_seed_cf_cookies(sess, url)`` and then
                    # immediately ``sess = self._rotate_browser()``,
                    # which clobbered the freshly-seeded cookies on a
                    # brand-new session — defeating the seeding path's
                    # whole purpose.
                    if not seeded_cf_cookies and self._maybe_seed_cf_cookies(sess, url):
                        seeded_cf_cookies = True
                        continue
                    wait = FORBIDDEN_QUICK_RETRY_S + random.uniform(
                        0, FORBIDDEN_QUICK_RETRY_S,
                    )
                    if attempt >= self.max_retries - 2:
                        sess = self._rotate_browser()
                        wait = FORBIDDEN_SLOW_RETRY_S
                    logger.warning(
                        "Cloudflare challenge served as HTTP 200, "
                        "retrying in %.0fs (attempt %d/%d)",
                        wait, attempt + 1, self.max_retries,
                    )
                    time.sleep(wait)
                    continue
                try:
                    self._check_for_transient(resp.text, url)
                except TransientPageError as exc:
                    if attempt >= self.max_retries - 1:
                        # Say so before raising. Everything above this
                        # point is a "retrying..." warning, so without
                        # this line the log's last word on a story that
                        # never came back is an optimistic "attempt
                        # 4/5" — indistinguishable from one that
                        # recovered on the attempt after it, since that
                        # path was silent too. The exception itself
                        # only ever reached the update window's status
                        # pane, which is gone once it closes.
                        logger.warning(
                            "Gave up on %s after %d attempts over %.0fs "
                            "— this chapter was not downloaded.",
                            url, self.max_retries, transient_waited,
                        )
                        raise TransientPageError(
                            f"{exc} Still the same answer after "
                            f"{self.max_retries} attempts over "
                            f"{transient_waited:.0f}s; the story stays "
                            "queued and the next update run retries it."
                        ) from exc
                    transient_retries = attempt + 1
                    logger.warning(
                        "%s Retrying in %.0fs (attempt %d/%d).",
                        exc, transient_wait, attempt + 1, self.max_retries,
                    )
                    time.sleep(transient_wait)
                    transient_waited += transient_wait
                    transient_wait = min(
                        transient_wait * 2, TRANSIENT_PAGE_MAX_RETRY_S,
                    )
                    continue
                if last_was_403:
                    self._log_fetch_diagnostic(
                        sess=sess, resp=resp, url=url,
                        label="200-after-403",
                    )
                    record_transient_403()
                if hit_rate_limit:
                    self._bump_delay_up(snapshot=delay_at_throttle)
                if transient_retries:
                    # The counterpart to the give-up line above: a
                    # recovery used to be silent, so a reader could not
                    # tell whether a story whose log ends mid-retry came
                    # back or died there.
                    logger.info(
                        "%s came back after %d retr%s (%.0fs).",
                        url, transient_retries,
                        "y" if transient_retries == 1 else "ies",
                        transient_waited,
                    )
                return resp.text

            if resp.status_code in (429, 503):
                hit_rate_limit = True
                if delay_at_throttle is None:
                    with self._state_lock:
                        delay_at_throttle = self._current_delay
                jitter = random.uniform(0, backoff * RATE_LIMIT_JITTER_FRAC)
                wait = backoff + jitter
                logger.warning(
                    "Rate limited (HTTP %d), waiting %.0fs (attempt %d/%d)",
                    resp.status_code, wait, attempt + 1, self.max_retries,
                )
                time.sleep(wait)
                backoff = min(backoff * 2, MAX_BACKOFF_S)
                sess = self._rotate_browser()
                continue

            if resp.status_code == 404:
                if self.use_wayback:
                    archived = self._try_wayback(url)
                    if archived:
                        return archived
                raise StoryNotFoundError(f"Not found: {url}")

            if resp.status_code == 403:
                self._log_fetch_diagnostic(
                    sess=sess, resp=resp, url=url, label="403",
                )
                if _is_sign_in_page(resp):
                    raise SignInRequiredError(
                        f"{url} is only open to members who are signed in "
                        "to the site: it answered with its sign-in page, "
                        "so retrying will not help."
                    )
                refusal = self._forbidden_page_problem(resp, url)
                if refusal is not None:
                    raise refusal
                last_was_403 = True
                # First 403: try the on-disk cookie cache (free) in
                # case a previous session already solved the challenge.
                # If that wasn't applicable or didn't help, invoke the
                # Playwright-backed solver when the caller opted in —
                # but only on the last retry so the cheap rotations
                # get a chance first.
                if not seeded_cf_cookies and self._maybe_seed_cf_cookies(sess, url):
                    seeded_cf_cookies = True
                    continue
                if (
                    self.cf_solve
                    and attempt >= self.max_retries - 2
                    and self._invoke_cf_solver(sess, url)
                ):
                    continue
                wait = FORBIDDEN_QUICK_RETRY_S + random.uniform(
                    0, FORBIDDEN_QUICK_RETRY_S,
                )
                # An interactive Cloudflare challenge can't be cleared by
                # rotating the impersonation profile, so the slow-retry
                # tier's 30s waits + rotation are pure waste against it.
                # Skip the escalation once we've seen cf-mitigated:
                # challenge and have no solver to fall back on. FFN's
                # edge-cache recovery happens on the quick tier (see
                # FORBIDDEN_QUICK_RETRY_S), so it's unaffected; with
                # --cf-solve on we keep the escalation so the solver still
                # fires at the ``max_retries - 2`` gate above.
                unsolvable_cf = saw_cf_challenge and not self.cf_solve
                if attempt >= self.max_retries - 2 and not unsolvable_cf:
                    sess = self._rotate_browser()
                    wait = FORBIDDEN_SLOW_RETRY_S
                # The first 403 is dominated by the "FFN behind Cloudflare
                # served from origin" pattern that resolves on the very next
                # request via the CF edge cache — the WARN-per-attempt
                # version of this path produced hundreds of warnings per
                # library update for issues the retry loop already handled
                # silently. Demote attempt 0 to DEBUG and let escalations
                # (attempt 1+, browser rotations, the slow-retry tier)
                # remain at WARNING so persistent failures still surface.
                # The aggregate count is reported at correlation-context
                # exit by :func:`record_transient_403`.
                if attempt == 0:
                    logger.debug(
                        "Forbidden (HTTP 403), retrying in %.0fs (attempt %d/%d)",
                        wait, attempt + 1, self.max_retries,
                    )
                else:
                    logger.warning(
                        "Forbidden (HTTP 403), retrying in %.0fs (attempt %d/%d)",
                        wait, attempt + 1, self.max_retries,
                    )
                time.sleep(wait)
                continue

            logger.warning(
                "Unexpected HTTP %d (attempt %d/%d)",
                resp.status_code, attempt + 1, self.max_retries,
            )
            time.sleep(backoff)
            backoff = min(backoff * 2, MAX_BACKOFF_S)

        if self.use_wayback:
            archived = self._try_wayback(url)
            if archived:
                logger.warning("Live site failed; served from Wayback.")
                return archived
        if saw_cf_challenge:
            raise CloudflareChallengeError(
                f"{url} is behind a Cloudflare interactive challenge "
                "(cf-mitigated: challenge) that browser impersonation "
                "cannot solve. This is usually a temporary 'shields up' "
                "state on the site (AO3 does this under load) — retrying "
                "later often just works. To download it now, either "
                "(1) copy a fresh cf_clearance cookie from a browser that "
                "just loaded the site AND that same browser's User-Agent, "
                "and pass both (for AO3: --ao3-cookie / --ao3-user-agent, "
                "or the AO3 cookie and AO3 User-Agent boxes on the Downloads "
                "tab of Edit > Preferences), or "
                "(2) run with --cf-solve to clear the challenge with a "
                "real browser window (install it from the Edit menu → "
                "Optional Features, then fully restart)."
            )
        raise RateLimitError(f"Failed after {self.max_retries} retries: {url}")

    def _delay(self, fetches: int = 1) -> None:
        """Sleep between fetches, honouring chunk pauses and AIMD decay.

        ``fetches`` is the number of HTTP requests the caller is about
        to issue (or just issued). In serial mode it's always 1; in
        ``_fetch_parallel`` the inter-batch ``_delay()`` is called once
        per batch but represents ``len(batch)`` fetches — passing the
        batch size keeps ``chunk_size`` measured in URLs rather than
        in batches (with ``concurrency=5``/``chunk_size=10`` the chunk
        pause used to fire every 50 chapters instead of every 10).
        """
        with self._state_lock:
            prev_count = self._fetch_count
            self._fetch_count = prev_count + fetches
            new_count = self._fetch_count
            # Chunk boundary: did adding ``fetches`` cross a multiple of
            # ``chunk_size``? (``prev_count // chunk_size < new_count //
            # chunk_size``.) Works for any batch size, not just one.
            chunk_hit = bool(
                self.chunk_size
                and (prev_count // self.chunk_size)
                < (new_count // self.chunk_size)
            )
            current = self._current_delay
            if not chunk_hit and self.delay_range is None:
                # AIMD: decay the shared counter *before* sleeping so
                # concurrent workers see the updated value immediately.
                self._current_delay = max(
                    self.delay_floor, current * AIMD_DECAY_FACTOR,
                )
        if chunk_hit:
            wait = random.uniform(*self.chunk_delay_range)
            logger.info(
                "Pausing %.0fs after %d chapters to stay under rate limits...",
                wait, self.chunk_size,
            )
            time.sleep(wait)
            return
        if self.delay_range is not None:
            time.sleep(random.uniform(*self.delay_range))
            return
        if current > 0:
            jitter = random.uniform(0, current * 0.2)
            time.sleep(current + jitter)

    def _bump_delay_up(self, snapshot: Optional[float] = None) -> None:
        """AIMD multiplicative increase after a rate-limit hit.

        ``snapshot`` is the value of ``_current_delay`` captured at the
        moment the throttle was observed. Each worker passes its own
        snapshot; the bump only fires if the shared delay still matches
        (i.e. nobody else has already doubled it for the same throttle
        window). Without this guard, N parallel workers each hitting a
        single 429 burst would each call ``_bump_delay_up`` on recovery
        and double the shared delay N times — concurrency=5 would
        produce a 32× delay multiplication and pin to ``delay_ceiling``
        from one rate-limit window.
        """
        if self.delay_range is not None:
            # Static-delay mode (--delay-min/--delay-max). _delay() ignores
            # _current_delay in that mode, so mutating it here would just
            # leave a stale value the user never observes — we'd report
            # "rate-limit recovery" while the real per-fetch delay stayed
            # exactly the same. No-op instead.
            return
        with self._state_lock:
            prev = self._current_delay
            if snapshot is not None and prev != snapshot:
                # A sibling worker already bumped the delay for this
                # throttle window — don't compound the increase.
                return
            new_delay = max(prev * 2, AIMD_BUMP_FLOOR_S)
            self._current_delay = min(self.delay_ceiling, new_delay)
            bumped = self._current_delay != prev
            current = self._current_delay
        if bumped:
            logger.info(
                "Rate-limit recovery: raising per-fetch delay %.1fs → %.1fs",
                prev, current,
            )

    def _fetch_parallel(self, urls: list[str]) -> list[str]:
        """Fetch a list of URLs concurrently, returning bodies in input order.

        Uses a thread pool sized to ``self.concurrency`` (each worker
        gets its own curl session so concurrent libcurl handles don't
        race). Falls through to sequential ``_fetch`` calls when
        concurrency is 1 or only one URL is provided, so subclasses
        can call this unconditionally.

        This is :meth:`_fetch_batches` run to the end: nothing is
        returned until every URL has been fetched, and a failure
        discards what was fetched before it. A caller with something to
        do per chapter (save it, report it) should walk
        ``_fetch_batches`` itself, as ``_materialise_chapters`` does.

        Args:
            urls: Chapter / resource URLs to fetch, in order.

        Returns:
            List of response bodies indexed parallel to ``urls``.
        """
        results: list[str] = []
        for batch in self._fetch_batches(urls):
            for body, error in batch:
                if error is not None:
                    raise error
                results.append(body)
        return results

    def _fetch_batches(self, urls: list[str]):
        """Fetch ``urls`` a batch at a time, handing each batch over as
        soon as it has settled.

        A generator. Each batch is a list of ``(body, error)`` pairs in
        the order of the URLs it covers, with exactly one of the two
        set. The next batch is not fetched until the caller asks for
        it, so whatever the caller does with a batch (parse it, save it
        to the cache, report it) happens before more requests go out.

        A batch holding an error is the last one: the caller is
        expected to raise that error, after keeping what the batch did
        deliver. Fetches that had already succeeded beside the failed
        one are handed over rather than thrown away, so a transient
        failure on one chapter doesn't multiply load on the server
        when the user retries.

        One generator covers the whole list, because the pacing
        between batches and the concurrency back-off both carry from
        one batch to the next.

        AIMD concurrency control: after each batch, compare the scraper's
        ``_current_delay`` to its value before the batch — if it rose,
        some request got a 429/503 and triggered ``_bump_delay_up``, so
        we halve the pool size for the next batch. This mirrors the
        per-request AIMD delay shape one layer up: multiplicative
        decrease on throttle, no explicit recovery (subsequent batches
        stay at the reduced concurrency until the scraper is re-created).
        FFN uses concurrency=1 regardless because it captcha-bans on
        bulk regardless of pacing.
        """
        if not urls:
            return
        if self.concurrency <= 1 or len(urls) == 1:
            # Sequential mode still has to honour the configured pacing
            # — this path is what FicWad / Royal Road / MediaMiner fall
            # back to when AIMD halves their concurrency to 1 after a
            # rate-limit response, and what runs whenever a user passes
            # ``--delay-min/--delay-max`` to those sites. Without the
            # ``_delay()`` here the scraper hammered upstream ignoring
            # the configured floor and the AIMD recovery never paced
            # anything. ``first`` skips the leading delay so the very
            # first call after metadata isn't double-throttled by the
            # caller's own pre-fetch wait.
            for idx, u in enumerate(urls):
                if idx > 0:
                    self._delay()
                try:
                    body = self._fetch(u)
                except Exception as exc:
                    yield [(None, exc)]
                    return
                yield [(body, None)]
            return

        import concurrent.futures

        concurrency = self.concurrency
        i = 0
        prev_batch_size = 0
        while i < len(urls):
            # Pace between batches so the AIMD floor still applies in
            # parallel mode. Per-request pacing inside a batch would
            # serialise the threads, defeating the whole point of
            # ``concurrency``; one ``_delay()`` between batches gives
            # the scraper a configurable cooldown without that cost.
            # Pass the *previous* batch size so chunk_size accounting
            # measures URLs rather than batches — otherwise concurrency=5
            # with chunk_size=10 only paused every 50 chapters.
            if i > 0:
                self._delay(fetches=prev_batch_size)
            batch = urls[i:i + concurrency]
            prev_batch_size = len(batch)
            with self._state_lock:
                delay_before = self._current_delay

            def fetch_one(url):
                # Reuse this worker thread's session (thread-local) rather
                # than minting a fresh one per chapter: the thread-local
                # gives the same per-worker isolation that keeps concurrent
                # libcurl handles from racing, while preserving HTTP
                # keep-alive / HTTP/2 reuse across the chapters this worker
                # handles — a per-call _new_session() forced a new TLS
                # handshake for every chapter (audit #5).
                session = self._session()
                return self._fetch(url, session=session)

            settled: list = [None] * len(batch)
            with concurrent.futures.ThreadPoolExecutor(
                max_workers=len(batch),
            ) as executor:
                # Each fetch runs in a copy of this thread's context, so
                # what it logs carries the story's correlation id, and
                # stays out of the status pane when this story's
                # problems are for the log file only
                # (``logging_utils.problems_for_the_log_only``). A pool
                # thread starts with an empty context otherwise.
                future_to_local = {
                    executor.submit(contextvars.copy_context().run, fetch_one, u): local_i
                    for local_i, u in enumerate(batch)
                }
                for future in concurrent.futures.as_completed(future_to_local):
                    local_i = future_to_local[future]
                    try:
                        settled[local_i] = (future.result(), None)
                    except BaseException as exc:
                        # One failed fetch does not throw away its
                        # siblings: the batch is handed over whole and
                        # the caller keeps what arrived.
                        settled[local_i] = (None, exc)
            # The pool is closed by now, so everything the caller does
            # with this batch runs on the caller's own thread.
            failed = any(error is not None for _body, error in settled)

            with self._state_lock:
                delay_after = self._current_delay
            if delay_after > delay_before and concurrency > 1:
                concurrency = max(1, concurrency // 2)
                logger.info(
                    "Parallel fetch backing off to concurrency=%d "
                    "after rate-limit response.", concurrency,
                )
            i += len(batch)

            yield settled
            if failed:
                return

    # ── Chapter orchestration ─────────────────────────────────────

    def _materialise_chapters(
        self,
        *,
        story_id,
        chapter_list,
        skip_chapters,
        chapter_spec,
        parse_chapter,
        progress_callback,
        total=None,
    ):
        """Walk ``chapter_list``, returning ``Chapter`` objects in order.

        Site scrapers whose chapter pages are each a separate fetch
        (FicWad, Royal Road, MediaMiner) used to open-code this loop —
        it's the same shape every time: honour ``skip_chapters`` /
        ``chapter_spec``, load what's cached, fetch the rest a batch at
        a time through ``_fetch_batches``, parse each batch through the
        site-specific body extractor, cache it and report it before the
        next batch is fetched. Consolidating it here
        means per-site changes (retry-on-parse-error, richer progress
        reporting, a different cache layout) land in one place.

        The helper is intentionally narrow: it doesn't do metadata,
        URL normalisation, or author-page handling. Scrapers whose
        chapter 1 body lives on the metadata page (FFN, TGStorytime,
        AO3) don't fit this shape — they handle ch1 directly from the
        already-fetched soup and would have to be re-architected to
        use the helper, which isn't worth the change.

        Args:
            story_id: Cache key passed to
                ``_load_chapter_cache`` / ``_save_chapter_cache``.
            chapter_list: Ordered list of ``{"url": str, "title": str}``
                dicts. List position (1-indexed) is the chapter number.
                Any other keys are ignored.
            skip_chapters: Chapters 1..``skip_chapters`` are dropped
                before fetching — the update-mode optimisation.
            chapter_spec: The ``--chapters`` range list, or ``None``
                to download everything. Forwarded to
                :func:`~ficary.models.chapter_in_spec`.
            parse_chapter: Callable ``(BeautifulSoup) -> str`` that
                pulls the chapter HTML out of a fetched page. Usually
                the scraper's ``_parse_chapter_html`` bound method.
            progress_callback: Optional
                ``(chap_num, total, title, from_cache)`` reporter.
            total: Chapter count used for progress display — a
                progress bar wants the real upstream count even when
                only a subset is being downloaded. Defaults to
                ``len(chapter_list)``.

        Returns:
            List of :class:`~ficary.models.Chapter` objects, ready to
            append to ``story.chapters`` in order.
        """
        from .models import chapter_in_spec

        if total is None:
            total = len(chapter_list)

        # The site's id for each chapter, where its list gives one.
        site_ids = {
            number: str(info["id"]) if info.get("id") not in (None, "") else ""
            for number, info in enumerate(chapter_list, 1)
        }

        # Build a plan so fetched and cached chapters can be stitched
        # back in one pass. Each entry is (number, title, cached_or_None).
        plan = []
        fetch_urls = []
        for number, info in enumerate(chapter_list, 1):
            if number <= skip_chapters:
                continue
            if not chapter_in_spec(number, chapter_spec):
                continue
            # Key the cache on the chapter's own URL, not its position
            # in the table of contents. An author inserting a chapter
            # renumbers everything after it, and an ordinal key then
            # served the previous occupant's body: A,B became A,B,B and
            # the new chapter was never fetched at all.
            key = chapter_cache_key(info.get("url"))
            cached = self._load_chapter_cache(story_id, number, cache_key=key)
            if cached is not None:
                plan.append((number, info["title"], cached, key))
            else:
                plan.append((number, info["title"], None, key))
                fetch_urls.append(info["url"])

        to_fetch = [entry for entry in plan if entry[2] is None]

        def chapters_as_they_arrive():
            """Yield the fetched chapters in order, a batch at a time,
            each one saved to the cache before it is handed over.

            Every chapter used to be fetched before any was saved or
            reported. A long story then showed nothing for minutes and
            printed every chapter line at once, and one chapter that
            failed near the end threw away all the others, so the next
            try started again from the first.
            """
            position = 0
            for batch in self._fetch_batches(fetch_urls):
                first_error = None
                ready = []
                for body, error in batch:
                    number, title, _cached, key = to_fetch[position]
                    position += 1
                    if error is not None:
                        if first_error is None:
                            first_error = error
                        continue
                    try:
                        html = parse_chapter(BeautifulSoup(body, "lxml"))
                    except Exception:
                        if first_error is None:
                            raise
                        # This chapter came after the one that failed
                        # and was only being kept for the next try. The
                        # failed fetch is the error to report, not this.
                        logger.debug(
                            "Chapter %s arrived beside a failed fetch but "
                            "could not be read; not kept for the next try.",
                            number, exc_info=True,
                        )
                        continue
                    chapter = Chapter(
                        number=number, title=title, html=html,
                        site_id=site_ids.get(number, ""),
                    )
                    self._save_chapter_cache(story_id, chapter, cache_key=key)
                    if first_error is None:
                        ready.append(chapter)
                # The unbroken run before any failure is handed over,
                # and so reported; what arrived after a failure waits in
                # the cache for the next try.
                yield from ready
                if first_error is not None:
                    raise first_error

        fetched = chapters_as_they_arrive()
        result = []
        try:
            for number, title, cached, key in plan:
                if cached is not None:
                    cached.site_id = site_ids.get(number, "")
                    result.append(cached)
                    if progress_callback:
                        progress_callback(number, total, cached.title, True)
                    continue
                chapter = next(fetched, None)
                if chapter is None:
                    raise RuntimeError(
                        f"{self.site_name}: fewer chapters came back than "
                        f"were asked for (stopped at chapter {number})."
                    )
                result.append(chapter)
                if progress_callback:
                    progress_callback(number, total, title, False)
        finally:
            # Stops the fetching if this loop ended early, for instance
            # because the progress callback raised to cancel.
            fetched.close()
        return result

    # ── Cache ─────────────────────────────────────────────────────

    def _story_cache_dir(self, story_id) -> Optional[Path]:
        if not self.use_cache:
            return None
        d = self.cache_dir / f"{self.site_name}_{story_id}"
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            # The cache is an optimisation; if the directory can't be
            # created (locked portable folder, sync client holding a
            # handle, permissions) the download must proceed uncached
            # rather than die.
            logger.warning("Chapter cache unavailable at %s: %s", d, exc)
            return None
        return d

    def _save_meta_cache(self, story_id, meta: dict) -> None:
        if not self.use_cache:
            return
        from .atomic import atomic_write_text
        cache_dir = self._story_cache_dir(story_id)
        if cache_dir is None:
            return
        path = cache_dir / "meta.json"
        # Atomic write prevents a half-written meta.json from looking
        # valid to ``_load_meta_cache`` — the corruption path below
        # would still catch it, but we'd lose the cached metadata
        # (and force an extra upstream request) on every subsequent
        # run until someone noticed.
        try:
            atomic_write_text(path, json.dumps(meta, ensure_ascii=False))
        except OSError as exc:
            logger.warning(
                "Meta cache write failed for %s (%s); download continues, "
                "metadata will refetch next run", path, exc,
            )

    def _load_meta_cache(self, story_id) -> Optional[dict]:
        if not self.use_cache:
            return None
        cache_dir = self._story_cache_dir(story_id)
        if cache_dir is None:
            return None
        path = cache_dir / "meta.json"
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                # A corrupt cache file truncated to ``null`` or ``[]``
                # would otherwise be returned as-is and crash callers
                # that ``meta.get(...)``.
                raise TypeError(f"expected JSON object, got {type(data).__name__}")
            return data
        except (ValueError, UnicodeDecodeError, OSError, TypeError,
                RecursionError) as exc:
            # RecursionError: json.loads on deeply-nested garbage
            # ("[" * 100000) blows the stack — a corrupt cache file must
            # still degrade to a refetch, never crash the download.
            logger.warning("Corrupt meta cache %s (%s); will refetch", path, exc)
            try:
                path.unlink(missing_ok=True)
            except OSError:
                logger.warning(
                    "Could not remove corrupt cache %s; refetch will still proceed",
                    path,
                )
            return None

    def _save_chapter_cache(self, story_id, chapter: Chapter, *,
                            cache_key: Optional[str] = None) -> None:
        """``cache_key`` overrides the default ordinal file stem. Sites
        whose chapter lists can mutate mid-list (Wattpad drafts, Webnovel
        catalog edits) key on the site's stable per-chapter id instead —
        an ordinal key silently serves the WRONG chapter after an
        insertion/deletion shifts every later position."""
        if not self.use_cache:
            return
        from .atomic import atomic_write_text
        # The cache file is JSON ({"title": ..., "html": ...}), not raw
        # HTML. The pre-2.4.4 ``.html`` extension was a labelling bug
        # that mis-classified the file for any external tool that walks
        # the cache by extension. Old caches with the ``.html`` name
        # are still picked up by ``_load_chapter_cache`` until a fresh
        # download replaces them.
        cache_dir = self._story_cache_dir(story_id)
        if cache_dir is None:
            return
        stem = cache_key or f"ch_{chapter.number:04d}"
        path = cache_dir / f"{stem}.json"
        # A failed cache write must never fail the download: the chapter
        # is already fetched and in memory, so the worst case of losing
        # the write is one re-download next run — versus losing the whole
        # story now. Observed in the wild as intermittent Windows
        # "[WinError 6] The handle is invalid" mid-update (a sync client
        # or AV invalidating handles under the cache dir), which killed
        # each affected story after all its chapters had downloaded.
        try:
            atomic_write_text(
                path,
                json.dumps({"title": chapter.title, "html": chapter.html}),
            )
        except OSError as exc:
            logger.warning(
                "Chapter cache write failed for %s (%s); download "
                "continues, chapter will refetch next run", path, exc,
            )

    def _load_chapter_cache(self, story_id, chap_num: int, *,
                            cache_key: Optional[str] = None,
                            expect_title: Optional[str] = None,
                            ) -> Optional[Chapter]:
        """Return the cached chapter, or ``None`` to fetch it.

        ``expect_title`` is the title the site's *current* chapter list
        gives this ordinal. Sites that number chapters by position and
        offer no stable per-chapter id (FFN and the erotica archives
        built the same way) cannot key the cache on anything better than
        the ordinal, so an author inserting a chapter silently shifts
        every later one and the ordinal would serve its predecessor's
        text. Comparing the title catches that shift: a mismatch is
        treated as a miss and the chapter is refetched.

        Pass ``None`` when the site publishes no title for this chapter.
        In particular do not pass a synthesised ``"Chapter N"``: it is
        derived from the ordinal, so it matches the cached placeholder
        whichever chapter moved, and the guard would do nothing while
        looking like it worked. Sites with neither titles nor stable
        chapter ids cannot detect an insertion at all; a fresh-copy
        re-download is the remedy there.
        """
        if not self.use_cache:
            return None
        cache_dir = self._story_cache_dir(story_id)
        if cache_dir is None:
            return None
        if cache_key is not None:
            # Id-keyed caches never had a legacy .html variant; a missing
            # file (including old ordinal-keyed leftovers) is simply a
            # miss — refetch is cheap relative to serving wrong content.
            path = cache_dir / f"{cache_key}.json"
            if not path.exists():
                return None
        else:
            # Prefer the new .json name; fall back to the legacy .html so
            # users don't lose their existing cache on the version where
            # the extension changed.
            path = cache_dir / f"ch_{chap_num:04d}.json"
            if not path.exists():
                legacy = cache_dir / f"ch_{chap_num:04d}.html"
                if not legacy.exists():
                    return None
                path = legacy
        # ``data`` may be a non-dict if a cache file got truncated to a
        # bare JSON literal (``null``, ``""``, ``[]``); guard with an
        # ``isinstance`` check so the subsequent ``data["title"]`` doesn't
        # leak a ``TypeError`` out of the cache load. Both ``KeyError``
        # (missing field) and ``TypeError`` (wrong shape) fall through
        # to the same corruption-handling branch.
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise TypeError(f"expected JSON object, got {type(data).__name__}")
            cached_title = data["title"]
            if (
                expect_title
                and cached_title
                and _normalise_chapter_title(cached_title)
                != _normalise_chapter_title(expect_title)
            ):
                logger.info(
                    "Chapter %d is now titled %r (cache holds %r); "
                    "refetching rather than serving the old text",
                    chap_num, expect_title, cached_title,
                )
                return None
            return Chapter(number=chap_num, title=cached_title, html=data["html"])
        except (ValueError, UnicodeDecodeError, OSError, KeyError, TypeError,
                RecursionError) as exc:
            # RecursionError: see _load_meta_cache — deeply-nested JSON
            # garbage must refetch, not crash.
            logger.warning("Corrupt chapter cache %s (%s); will refetch", path, exc)
            # ``missing_ok=True`` only suppresses FileNotFoundError; a
            # permission error on the unlink would otherwise escape
            # this handler and prevent the refetch the caller expects.
            try:
                path.unlink(missing_ok=True)
            except OSError:
                logger.warning(
                    "Could not remove corrupt cache %s; refetch will still proceed",
                    path,
                )
            return None

    def clean_cache(self, story_id) -> None:
        if not self.use_cache:
            return
        import shutil
        d = self.cache_dir / f"{self.site_name}_{story_id}"
        if d.exists():
            shutil.rmtree(d)
            logger.debug("Cleaned cache for story %s", story_id)

    # ── Abstract interface ────────────────────────────────────────
    #
    # Every site scraper must implement the three core methods
    # (``parse_story_id``, ``download``, ``get_chapter_count``). The
    # URL-classifier staticmethods default to False so callers can ask
    # "can this scraper handle a series URL?" uniformly without
    # isinstance checks — returning False means "no, hand this URL to
    # a different scraper".
    #
    # The optional bulk-scrape methods (``scrape_author_stories``,
    # ``scrape_author_works``, ``scrape_series_works``,
    # ``scrape_bookmark_works``) default to NotImplementedError so the
    # CLI and GUI catch the intent of an unsupported site call at the
    # call site rather than through an AttributeError that would mask
    # the real failure mode ("this site has no series concept").
    # Callers should gate on the matching ``is_*_url`` staticmethod
    # and only invoke the scrape method when the check returned True.

    @staticmethod
    def parse_story_id(url_or_id):
        """Return the site-specific story identifier for ``url_or_id``.

        Accepts either a full URL or a bare id (int or numeric string)
        and returns whatever shape this site uses as its canonical id —
        typically an int, but Literotica uses a slug string. Raises
        ``ValueError`` when the input can't be resolved.
        """
        raise NotImplementedError

    @classmethod
    def cache_key_for_url(cls, url_or_id):
        """Return the cache directory suffix this scraper writes for ``url_or_id``.

        The on-disk cache layout is ``<cache_root>/<site_name>_<key>/``,
        where ``<key>`` is whatever the scraper's ``download`` /
        ``_save_meta_cache`` chose to pass as ``story_id``. For most
        scrapers that's the ``parse_story_id`` return value verbatim.
        Scrapers that hash a tuple/slug into an int before writing
        (Chyoa, Literotica, MCStories, Lushstories, Nifty) override
        this to mirror that hash so :mod:`ficary.cache_doctor` can
        match cache directories against the library index without
        false-orphaning them all on every run.
        """
        return cls.parse_story_id(url_or_id)

    @staticmethod
    def is_author_url(url):
        """True if ``url`` is an author / user profile page on this site.

        Default implementation returns False — scrapers that want the
        CLI and GUI to offer "download all stories by this author"
        should override with a site-specific check and implement
        ``scrape_author_stories`` / ``scrape_author_works``.
        """
        return False

    @staticmethod
    def is_series_url(url):
        """True if ``url`` is a series / universe page grouping multiple
        stories. Default False — AO3, Literotica, and StoriesOnline
        override; the rest have no series concept. Override together
        with ``scrape_series_works``.
        """
        return False

    @staticmethod
    def is_bookmarks_url(url):
        """True if ``url`` is a user-bookmarks page. AO3 is currently
        the only site that exposes one. Override together with
        ``scrape_bookmark_works``.
        """
        return False

    @staticmethod
    def is_forum_url(url):
        """True if ``url`` is a forum section listing many story threads.

        Forum-backed sites publish their stories as threads inside a
        section rather than under an author, so "everything in here" is
        a section, not a person. Default False; The Mousepad overrides.
        Override together with :meth:`scrape_forum_works`.

        Must stay false for a *thread* URL even when the section id
        rides along in the query string, or pasting a single story would
        open the section picker instead of downloading it.
        """
        return False

    def download(
        self,
        url_or_id,
        progress_callback=None,
        skip_chapters=0,
        chapters=None,
    ):
        """Fetch and return a :class:`~ficary.models.Story` object.

        Args:
            url_or_id: Canonical story URL or bare id.
            progress_callback: Optional
                ``(chap_num, total, title, from_cache)`` reporter.
            skip_chapters: Update-mode optimisation — skip this many
                leading chapters.
            chapters: Chapter-range spec (a list of ``(lo, hi)``
                tuples) or None for "all".
        """
        raise NotImplementedError

    def get_chapter_count(self, url_or_id):
        """Return the current chapter count on the site in one cheap request.

        Used by update-mode to decide whether to fetch anything else.
        Subclasses must override with a site-specific implementation that
        does not pull full chapter bodies.

        The message matters: the update sweep catches this and prints
        nothing but ``str(exc)``, so a bare ``raise NotImplementedError``
        reaches the user as "probe failed:" with an empty reason. That
        is what a missing implementation looked like in the field —
        every story on the site silently un-updatable, with no clue why.
        """
        raise NotImplementedError(
            f"{self.site_name} can't report a chapter count, so stories "
            "from it can't be checked for updates. Re-download the story "
            "to pick up new chapters."
        )

    def probe_chapter_count(self, url_or_id):
        """:meth:`get_chapter_count` behind the scraper's pacing gate.

        Bulk probe sweeps (library update Phase 2) issue one request
        per story off this method, story after story on the same
        scraper. ``get_chapter_count`` alone bypasses ``_delay()`` —
        pacing only lives in the chapter/pagination paths — so a big
        sweep hits the site at connection speed. On FFN a few dozen
        unpaced probes are enough to flip Cloudflare into serving
        interactive challenges for the rest of the run, which no
        retry can pass. Single-story callers (GUI per-story check)
        keep calling :meth:`get_chapter_count` directly and skip the
        sleep.
        """
        self._delay()
        return self.get_chapter_count(url_or_id)

    lists_chapters = False
    """Whether :meth:`list_chapters` gives the site's chapter list. Checked before asking, so a site that can't list them costs no extra request."""

    def list_chapters(self, url_or_id):
        """The site's chapters in order, as :class:`~ficary.chapter_match.SiteChapter`, without their text, for a site that can list them that way; None for one that can't.

        An update matches a book's chapters against this list, so after a site has taken chapters down it adds only the ones the book lacks and keeps the rest (Matt's rule, 2026-11-24). Sites returning None are updated by position, as before.
        """
        return None

    def probe_chapter_list(self, url_or_id):
        """:meth:`list_chapters` behind the pacing gate, as :meth:`probe_chapter_count` is: a library update asks one story after another."""
        self._delay()
        return self.list_chapters(url_or_id)

    def scrape_author_stories(self, url):
        """Return ``(author_name, [story_url, ...])`` for an author page.

        Lightweight — yields just URLs so the CLI can feed them into
        :meth:`download` one-by-one. Scrapers that can't list an
        author's works raise ``NotImplementedError`` (the default).
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not support author-page scraping. "
            "Check is_author_url(url) before calling."
        )

    def scrape_author_works(self, url):
        """Return ``(author_name, [work_dict, ...])`` for an author page.

        Richer than ``scrape_author_stories`` — each dict carries
        title, word count, chapter count, rating, status, fandom,
        updated-date where the site exposes them. The GUI picker uses
        this to show a browsable list without a per-work fetch.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not support author-work listings. "
            "Check is_author_url(url) before calling."
        )

    def scrape_forum_works(self, url, progress=None):
        """Return ``(forum_name, [work_dict, ...])`` for a forum section.

        Same dict shape as :meth:`scrape_author_works`, so the GUI
        picker renders either without caring which it got.

        Listing a forum is a paged walk over thousands of threads rather
        than one page fetch, so ``progress`` (a one-argument callable
        taking a status line) reports each window as it lands. Callers
        must gate on :meth:`is_forum_url` first.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not support forum listings. "
            "Check is_forum_url(url) before calling."
        )

    def scrape_series_works(self, url):
        """Return ``(series_name, [work_url, ...])`` for a series page.

        Raises ``NotImplementedError`` for sites without a series
        concept. Callers must gate on ``is_series_url(url)`` first.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not support series scraping. "
            "Check is_series_url(url) before calling."
        )

    def scrape_bookmark_works(self, url):
        """Return ``(owner_name, [work_dict, ...])`` for a bookmarks page.

        AO3-specific at the moment. Other sites raise
        ``NotImplementedError`` — callers must gate on
        ``is_bookmarks_url(url)`` first.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not support bookmark scraping. "
            "Check is_bookmarks_url(url) before calling."
        )

    # ── List-page predicates and extractors (bulk import) ─────────
    #
    # The "Add from URL list" surface lets the user paste any list-shape
    # URL and pick which fics to download. Each scraper that supports
    # one of the list shapes overrides the matching ``is_*_url`` /
    # ``scrape_*_works`` pair below; the rest inherit these defaults
    # so the URL classifier can interrogate every site without
    # AttributeError.

    @staticmethod
    def is_search_url(url):
        """True if ``url`` is a search-results page on this site.

        Default False. AO3, FFN, and Royal Road override. The classifier
        uses raw URLs verbatim — site search-URL formats change often
        enough that rebuilding them from parsed components is fragile.
        """
        return False

    @staticmethod
    def is_tag_url(url):
        """True if ``url`` is a fandom/tag works listing.

        Default False. AO3 overrides; FFN's category pages are
        equivalent and could in theory implement this, but the
        category URL shape is verbose enough that the search surface
        works better for that site.
        """
        return False

    @staticmethod
    def is_community_url(url):
        """True if ``url`` is a multi-story community/group page.

        Default False. FFN's C2 communities override.
        """
        return False

    @staticmethod
    def is_reading_list_url(url):
        """True if ``url`` is a saved reading list a user assembled.

        Default False. Wattpad's reading-lists page overrides.
        """
        return False

    def scrape_search_works(self, url):
        """Walk ``url`` (a raw search-results page) and return
        ``(query_label, [work_dict, ...])``.

        ``query_label`` is the human-readable query string parsed back
        out of the URL where possible (e.g. the ``keywords=`` param)
        so the picker dialog can show "Search: harry/hermione" instead
        of an opaque slug. Implementations follow ``next``-link
        pagination until exhausted or a duplicate page is detected.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not support search-page scraping. "
            "Check is_search_url(url) before calling."
        )

    def scrape_tag_works(self, url):
        """Walk a fandom/tag works page and return
        ``(tag_label, [work_dict, ...])``.

        AO3-specific at the moment.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not support tag-page scraping. "
            "Check is_tag_url(url) before calling."
        )

    def scrape_community_works(self, url):
        """Walk a community/group multi-story page and return
        ``(community_name, [work_dict, ...])``.

        FFN's C2 communities are the only currently supported shape.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not support community scraping. "
            "Check is_community_url(url) before calling."
        )

    def scrape_reading_list_works(self, url):
        """Walk a user-assembled reading list and return
        ``(list_name, [work_dict, ...])``.

        Wattpad's reading lists are the only currently supported shape.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not support reading-list scraping. "
            "Check is_reading_list_url(url) before calling."
        )


# ── FFN ───────────────────────────────────────────────────────────

FFN_BASE = "https://www.fanfiction.net"

_FFN_RATING_ID_TO_LABEL = {
    "1": "K", "2": "K+", "3": "T", "4": "M",
}

_FFN_CHAP_SELECT_RE = re.compile(
    r'<select[^>]*\bid=["\']?chap_select["\']?[^>]*>(.*?)</select>',
    re.IGNORECASE | re.DOTALL,
)
_FFN_OPTION_RE = re.compile(r"<option\b", re.IGNORECASE)


_CHAPTER_TITLE_ORDINAL_RE = re.compile(
    r"^\s*(?:chapter\s+)?\d+\s*[.\-:)]\s*", re.IGNORECASE)


def _normalize_chapter_title(title: str) -> str:
    """Comparison form for chapter titles from different sources: FFN's
    dropdown renders "3. The Title" while FicHub's EPUB headings carry
    just "The Title" (entity-escaped, sometimes odd whitespace). Strips
    the leading ordinal, unescapes, NFC-normalizes, casefolds, and
    collapses whitespace so only a real title change reads as a
    mismatch."""
    import html as _html
    import unicodedata
    text = _CHAPTER_TITLE_ORDINAL_RE.sub("", _html.unescape(title or ""))
    text = unicodedata.normalize("NFC", text)
    return " ".join(text.casefold().split())


def _ffn_chapter_count_from_select(html: str) -> Optional[int]:
    """Cheap regex probe for FFN's chapter count.

    Scans for the ``chap_select`` dropdown and counts its ``<option>``
    tags. Returns ``None`` when the dropdown is absent so callers fall
    back to the full metadata parse — single-chapter works don't render
    a dropdown, and any future markup change should also degrade safely.
    """
    match = _FFN_CHAP_SELECT_RE.search(html)
    if not match:
        return None
    count = len(_FFN_OPTION_RE.findall(match.group(1)))
    return count if count > 0 else None


def _ffn_row_to_work(row, story_id, section):
    """Build a detailed work dict from an FFN author-page z-list row.

    The row carries data-* attributes we can lift without reparsing the
    meta text. Author name falls back to empty for own-stories rows —
    callers know the author from the page — and to the /u/ link text
    for favorites.
    """
    import datetime as _dt

    def _parse_epoch(val):
        if not val:
            return ""
        try:
            return _dt.datetime.fromtimestamp(
                int(val), tz=_dt.timezone.utc,
            ).strftime("%Y-%m-%d")
        except (TypeError, ValueError):
            return ""

    status_id = row.get("data-statusid") or ""
    status = "Complete" if status_id == "2" else "In-Progress"

    stitle = row.find("a", class_="stitle")
    title = row.get("data-title") or (
        stitle.get_text(" ", strip=True) if stitle else ""
    )

    author = ""
    if section == "favorites":
        u_tag = row.find("a", href=re.compile(r"^/u/\d+"))
        if u_tag:
            author = u_tag.get_text(strip=True)

    meta_text = ""
    meta_div = row.find("div", class_="z-padtop2")
    if meta_div:
        meta_text = meta_div.get_text(" ", strip=True)
    rating = ""
    if meta_text:
        m = re.search(r"Rated:\s*(\S+)", meta_text)
        if m:
            rating = m.group(1)
    if not rating:
        rating = _FFN_RATING_ID_TO_LABEL.get(row.get("data-ratingid", ""), "")

    # Summary lives in z-padtop with the meta div (z-padtop2) nested
    # inside it. Walk the top-level children and skip the meta div so
    # we get just the blurb text.
    summary = ""
    summary_div = row.find("div", class_="z-padtop")
    if summary_div:
        parts = []
        for child in summary_div.children:
            if getattr(child, "get", None) and "z-padtop2" in (
                child.get("class") or []
            ):
                continue
            if hasattr(child, "get_text"):
                text = child.get_text(" ", strip=True)
            else:
                text = str(child).strip()
            if text:
                parts.append(text)
        summary = " ".join(parts).strip()

    return {
        "title": title,
        "url": f"{FFN_BASE}/s/{story_id}",
        "author": author,
        "summary": summary,
        "words": row.get("data-wordcount", "") or "",
        "chapters": row.get("data-chapters", "") or "1",
        "rating": rating,
        "fandom": row.get("data-category", "") or "",
        "status": status,
        "updated": _parse_epoch(row.get("data-dateupdate")),
        "section": section,
    }


# Apex host preceded by a scheme but not a subdomain dot. The apex
# resolves to non-Cloudflare addresses that answer on neither port 80
# nor 443 — only ``www.fanfiction.net`` serves the site. The right-hand
# lookahead anchors on a host terminator (port/path/query/fragment or
# end) so we don't rewrite ``fanfiction.network`` or an embedded
# ``fanfiction.net`` inside a longer label / query string.
_FFN_APEX_RE = re.compile(r"(?<=://)fanfiction\.net(?=[:/?#]|$)", re.I)


_FFN_CHAPTER_NOT_FOUND = (
    "Chapter not found. Please check to see you are not using an outdated url."
)
"""Text of FFN's message panel for a chapter its own chapter menu lists
but one of its backends cannot serve yet. The same chapter URL was seen
answering with this page and, minutes later, with the chapter
(2026-09-16); the panel itself says new uploads take up to 15 minutes
to appear."""


def _ffn_page_message(soup) -> str:
    """What an FFN page without story text actually says: its message
    panel when there is one, else the title, else a text snippet."""
    texts: list[str] = []
    for panel in soup.find_all(
        ["div", "span"], class_=re.compile(r"^(?:panel_|gui_)"),
    ):
        text = panel.get_text(" ", strip=True)
        # A gui_* span sits inside its panel_* div; keep the outer text.
        if text and not any(text in seen for seen in texts):
            texts.append(text)
    if texts:
        return " | ".join(texts)[:400]
    if soup.title is not None and soup.title.get_text(strip=True):
        return soup.title.get_text(strip=True)[:400]
    return " ".join(soup.get_text(" ", strip=True).split())[:400] or "(empty page)"


class FFNScraper(BaseScraper):
    """Scraper for fanfiction.net."""

    site_name = "ffn"

    def _fetch(self, url: str, session=None) -> str:
        """Rewrite apex-host FFN URLs to ``www.`` before fetching.

        Pasted links and typed input often use the bare apex form
        (``fanfiction.net/~author``); fetching it hangs to timeout on
        every retry because the apex host is unreachable (see
        ``_FFN_APEX_RE``). Chapter URLs built internally from
        ``FFN_BASE`` already carry ``www.`` and pass through unchanged.
        """
        url = ensure_scheme(str(url))
        return super()._fetch(_FFN_APEX_RE.sub("www.fanfiction.net", url),
                              session=session)

    def __init__(self, use_fichub: bool = False, **kwargs):
        # A steady ~6s/chapter is the conservative default for FFN:
        # FanFicFare (the canonical FFN downloader) currently floors its
        # own `slow_down_sleep_time` at 12s and warns the site "is
        # blocking people more aggressively", so 6s is already on the
        # fast side of proven-safe. The limit is behavioural (request
        # speed + volume + fingerprint), not a quota — the real way to
        # go faster is FicHub's shared cache, see ``use_fichub``.
        self.use_fichub = bool(use_fichub)
        kwargs.setdefault("chunk_size", 0)
        kwargs.setdefault("delay_floor", 6.0)
        kwargs.setdefault("delay_start", 6.0)
        super().__init__(**kwargs)

    def _check_for_blocks(self, html):
        super()._check_for_blocks(html)
        # FFN's deleted-story page used to set ``<title>Story Not
        # Found</title>``; sometime before 2026 they started serving
        # the generic ``<title>FanFiction</title>`` with the message
        # inside a ``<div class=panel_warning>`` → ``<span
        # class='gui_warning'>Story Not Found</span>`` block instead.
        # Match either shape so deleted stories still raise cleanly
        # and library-update can stamp them as "definitively gone"
        # instead of looping on a parse failure forever.
        if "<title>Story Not Found</title>" in html:
            raise StoryNotFoundError("Story does not exist or has been removed.")
        if "panel_warning" in html and "Story Not Found" in html:
            raise StoryNotFoundError("Story does not exist or has been removed.")

    def _check_for_transient(self, html, url):
        # Chapter numbers come from FFN's own chapter menu, so "Chapter
        # not found" for one of them is the site lagging behind itself,
        # not a missing chapter. Left to the parser this failed the whole
        # story with "Could not find story text on page".
        if _FFN_CHAPTER_NOT_FOUND in html and "storytext" not in html:
            raise TransientPageError(
                f"FanFiction.net answered 'Chapter not found' for {url}, "
                "which it does for chapters that exist while an upload "
                "propagates (its notice says up to 15 minutes)."
            )

    @staticmethod
    def parse_story_id(url_or_id):
        text = str(url_or_id).strip()
        if text.isdigit():
            return int(text)
        match = re.search(r"fanfiction\.net/s/(\d+)", text)
        if match:
            return int(match.group(1))
        raise ValueError(_not_a_fanfiction_net_story(text))

    @staticmethod
    def _parse_metadata(soup):
        profile = soup.find("div", id="profile_top")
        if not profile:
            raise ValueError(
                "Could not find story profile. The page may be blocked or malformed."
            )

        title_tag = profile.find("b", class_="xcontrast_txt")
        title = title_tag.get_text(strip=True) if title_tag else "Unknown Title"

        author_tag = profile.find("a", class_="xcontrast_txt", href=re.compile(r"/u/"))
        author = author_tag.get_text(strip=True) if author_tag else "Unknown Author"
        author_url = ""
        if author_tag and author_tag.get("href"):
            author_url = FFN_BASE + author_tag["href"]

        # Category / fandom from breadcrumb links above the profile
        pre_links = soup.find(id="pre_story_links")
        category = ""
        if pre_links:
            cat_parts = [a.get_text(strip=True) for a in pre_links.find_all("a")]
            category = " > ".join(cat_parts) if cat_parts else ""

        summary_div = profile.find("div", class_="xcontrast_txt", style=True)
        summary = summary_div.get_text(strip=True) if summary_div else ""

        chap_select = soup.find("select", id="chap_select")
        if chap_select:
            options = chap_select.find_all("option")
            chapter_titles = {}
            for opt in options:
                # Guard against ``<option>`` entries without a numeric
                # ``value`` attribute. FFN serves the chapter dropdown
                # this way today, but during outages they've returned
                # the raw fallback page that contains a literal
                # ``<option>back to top</option>`` — which used to crash
                # the metadata parse with KeyError/ValueError before
                # the retry loop ever got a chance.
                raw_value = opt.get("value")
                if raw_value is None:
                    continue
                try:
                    num = int(raw_value)
                except (TypeError, ValueError):
                    continue
                label = opt.get_text(strip=True)
                cleaned = re.sub(r"^\d+\.\s*", "", label)
                chapter_titles[num] = cleaned if cleaned else f"Chapter {num}"
            num_chapters = len(chapter_titles) or 1
            if not chapter_titles:
                # Fallback when the dropdown was malformed — a single
                # chapter is the safe assumption (matches the no-select
                # branch below).
                chapter_titles = {1: title}
        else:
            num_chapters = 1
            chapter_titles = {1: title}

        cover_url = None
        cover_img = profile.find("img", class_="cimage")
        if cover_img:
            src = cover_img.get("data-original") or cover_img.get("src")
            if src:
                cover_url = src if src.startswith("http") else FFN_BASE + src

        extra = {}
        if cover_url:
            extra["cover_url"] = cover_url
        if category:
            extra["category"] = category

        meta_span = profile.find("span", class_="xgray")
        if meta_span:
            meta_text = meta_span.get_text()
            extra["raw"] = meta_text.strip()

            segments = [s.strip() for s in meta_text.split(" - ")]
            bare = []
            for seg in segments:
                if seg.startswith("Rated:"):
                    rated = seg.replace("Rated:", "").replace("Fiction", "").strip()
                    extra["rating"] = rated
                elif re.match(r"^(Words|Chapters|Reviews|Favs|Follows):", seg):
                    key, _, val = seg.partition(":")
                    extra[key.strip().lower()] = val.strip().rstrip()
                elif re.match(r"^(Updated|Published):", seg):
                    key, _, val = seg.partition(":")
                    extra[key.strip().lower()] = val.strip()
                elif re.match(r"^Status:", seg):
                    extra["status"] = seg.partition(":")[2].strip()
                elif re.match(r"^id:", seg):
                    pass
                else:
                    bare.append(seg)

            # FanFiction.net writes "Status: Complete" on a finished story
            # and nothing at all on one still being written, so a story
            # without it is in progress. Left out, the story's file had no
            # status and the library showed none (Matt, 2026-12-17).
            extra.setdefault("status", "In-Progress")

            if len(bare) >= 1:
                extra["language"] = bare[0]
            if len(bare) >= 2:
                extra["genre"] = bare[1]
            if len(bare) >= 3:
                extra["characters"] = bare[2]

            time_spans = meta_span.find_all("span", attrs={"data-xutime": True})
            # ``data-xutime`` is normally an integer epoch but FFN has
            # served the literal ``"0"`` and (during one outage) a
            # malformed value during outages. ``_safe_xutime`` returns
            # None on anything unparseable so a single bad span doesn't
            # abort the whole metadata read.
            def _safe_xutime(span):
                raw = span.get("data-xutime")
                if not raw:
                    return None
                try:
                    value = int(raw)
                except (TypeError, ValueError):
                    return None
                # FFN occasionally serves a literal ``"0"`` for a story
                # whose database row lacks the timestamp (early imports,
                # delete-then-restore, malformed export). Treat as missing
                # rather than rendering "Updated: 1 Jan 1970" downstream.
                if value <= 0:
                    return None
                return value
            if len(time_spans) >= 2:
                updated = _safe_xutime(time_spans[0])
                published = _safe_xutime(time_spans[1])
                if updated is not None:
                    extra["date_updated"] = updated
                if published is not None:
                    extra["date_published"] = published
            elif len(time_spans) == 1:
                published = _safe_xutime(time_spans[0])
                if published is not None:
                    extra["date_published"] = published

        return {
            "title": title,
            "author": author,
            "author_url": author_url,
            "summary": summary,
            "num_chapters": num_chapters,
            "chapter_titles": {str(k): v for k, v in chapter_titles.items()},
            "extra": extra,
        }

    @staticmethod
    def _parse_chapter_html(soup):
        storytext = soup.find("div", id="storytext")
        if not storytext:
            # A 200 without ``div#storytext`` is a Cloudflare interstitial
            # or one of FFN's own message panels. Log what the page *says*:
            # its first 400 characters were the panel's stylesheet and
            # told a maintainer nothing.
            logger.warning(
                "FFN page returned 200 but had no #storytext; the page "
                "says: %s", _ffn_page_message(soup),
            )
            raise ValueError("Could not find story text on page.")
        return storytext.decode_contents()

    @staticmethod
    def is_author_url(url):
        """Return True if the URL is an FFN author page.

        Accepts both the canonical form (/u/<id>[/<name>]) and the
        short vanity form (/~<name>), which FFN redirects to /u/<id>/<name>.
        """
        return bool(
            re.search(r"fanfiction\.net/(?:u/\d+|~[\w.-]+)", str(url))
        )

    @staticmethod
    def is_search_url(url):
        """Return True if the URL is an FFN search results page.

        FFN's search lives at ``/search/?...`` with a ``keywords=``
        query param plus zero or more filter params. The path
        segment is the most reliable anchor — query strings vary
        wildly between the form-submitted shape and the "load more"
        shape.
        """
        return bool(
            re.search(r"fanfiction\.net/search/?\?", str(url))
        )

    @staticmethod
    def is_community_url(url):
        """Return True if the URL is an FFN C2 community page.

        URL shape: ``/community/<slug>/<id>/...``. We accept the bare
        community root and any sub-page (Stories tab is the default).
        """
        return bool(
            re.search(r"fanfiction\.net/community/[^/]+/\d+", str(url))
        )

    def scrape_author_stories(self, url):
        """Fetch an FFN author page and return (author_name, [story_urls]).

        FFN author pages have separate sections: #st_inside (the author's
        own stories), #fs_inside (favourite stories), and #fa (favourite
        authors). Scope the search to the own-stories section so we don't
        accidentally download the author's favourites — a recurring
        complaint in the downloader community.
        """
        html = self._fetch(url)
        soup = BeautifulSoup(html, "lxml")

        author_name = "Unknown Author"
        title_tag = soup.find("title")
        if title_tag:
            title_text = title_tag.get_text(strip=True)
            if "|" in title_text:
                author_name = title_text.split("|")[0].strip()

        # Preferred: scope to the own-stories container.
        own_container = soup.find("div", id="st_inside")
        container = own_container or soup

        seen_ids = set()
        story_urls = []
        for a_tag in container.find_all("a", href=re.compile(r"^/s/\d+")):
            match = re.search(r"/s/(\d+)", a_tag["href"])
            if match:
                story_id = match.group(1)
                if story_id not in seen_ids:
                    seen_ids.add(story_id)
                    story_urls.append(f"{FFN_BASE}/s/{story_id}")

        return author_name, story_urls

    def scrape_author_works(self, url, *, include_favorites=False, only_favorites=False):
        """Fetch an FFN author page and return (author_name, [work_dict]).

        Each dict has keys: title, url, author, words, chapters, rating,
        fandom, status, updated (YYYY-MM-DD from data-dateupdate), section
        ("own" or "favorites"). FFN's author-page rows carry these as
        data-* attributes — no extra HTTP calls.

        When include_favorites is True, rows from #fs_inside are appended
        after the author's own stories, tagged with section="favorites";
        a story the author wrote and favourited is listed once, as theirs.
        With only_favorites, the favourites alone, that story included
        (a story's Author's Favourites list left it out).
        """
        html = self._fetch(url)
        soup = BeautifulSoup(html, "lxml")

        author_name = "Unknown Author"
        title_tag = soup.find("title")
        if title_tag:
            title_text = title_tag.get_text(strip=True)
            if "|" in title_text:
                author_name = title_text.split("|")[0].strip()

        if only_favorites:
            sections = [("fs_inside", "favorites")]
        else:
            sections = [("st_inside", "own")]
            if include_favorites:
                sections.append(("fs_inside", "favorites"))

        works = []
        seen_ids = set()
        for container_id, section in sections:
            container = soup.find("div", id=container_id)
            if not container:
                continue
            for row in container.find_all("div", class_="z-list"):
                story_id = row.get("data-storyid")
                if not story_id or story_id in seen_ids:
                    continue
                seen_ids.add(story_id)
                works.append(_ffn_row_to_work(row, story_id, section))
        return author_name, works

    def scrape_search_works(self, url):
        """Walk an FFN search results URL and return
        ``(query_label, [work_dict, ...])``.

        Pagination is via ``ppage=N`` (FFN's quirky parameter name —
        not ``page``). The user's pasted URL is preserved verbatim
        and ``ppage`` is appended/replaced; that way every filter the
        user picked through the form (genre/rating/etc.) survives.
        ``query_label`` falls back to ``keywords=`` when present so
        the picker dialog can show the search term.
        """
        from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

        from .search import _parse_results

        parts = urlsplit(url)
        params = parse_qs(parts.query)
        label = params.get("keywords", [""])[0]
        works = []
        seen = set()
        page = 1
        max_pages = 200

        while page <= max_pages:
            params["ppage"] = [str(page)]
            page_url = urlunsplit((
                parts.scheme, parts.netloc, parts.path,
                urlencode(params, doseq=True), parts.fragment,
            ))
            html = self._fetch(page_url)
            page_results = _parse_results(html)
            new_on_page = 0
            for r in page_results:
                m = re.search(r"/s/(\d+)", r.get("url", ""))
                if not m:
                    continue
                sid = m.group(1)
                if sid in seen:
                    continue
                seen.add(sid)
                r.setdefault("section", "search")
                r.setdefault("updated", "")
                works.append(r)
                new_on_page += 1
            if new_on_page == 0:
                break
            page += 1
            self._delay()

        return label or "Search results", works

    def scrape_community_works(self, url):
        """Walk an FFN C2 community URL and return
        ``(community_name, [work_dict, ...])``.

        FFN's community pages reuse the same ``z-list`` row markup
        as the search results, so :func:`_parse_results` parses
        each page the same way.
        """
        from .search import _parse_results

        community_name = ""
        works = []
        seen = set()
        page = 1
        max_pages = 200

        while page <= max_pages:
            sep = "&" if "?" in url else "?"
            page_url = f"{url}{sep}p={page}"
            html = self._fetch(page_url)
            if page == 1:
                soup = BeautifulSoup(html, "lxml")
                title = soup.find("title")
                if title:
                    text = title.get_text(strip=True)
                    if "|" in text:
                        community_name = text.split("|", 1)[0].strip()
            page_results = _parse_results(html)
            new_on_page = 0
            for r in page_results:
                m = re.search(r"/s/(\d+)", r.get("url", ""))
                if not m:
                    continue
                sid = m.group(1)
                if sid in seen:
                    continue
                seen.add(sid)
                r.setdefault("section", "community")
                r.setdefault("updated", "")
                works.append(r)
                new_on_page += 1
            if new_on_page == 0:
                break
            page += 1
            self._delay()

        return community_name or "Community", works

    def get_chapter_count(self, url_or_id):
        story_id = self.parse_story_id(url_or_id)
        page = self._fetch(f"{FFN_BASE}/s/{story_id}/1")
        count = _ffn_chapter_count_from_select(page)
        if count is not None:
            return count
        # Fallback: full soup parse. Reached when chap_select is absent
        # (single-chapter work) or FFN changes the markup.
        soup = BeautifulSoup(page, "lxml")
        meta = self._parse_metadata(soup)
        return meta["num_chapters"]

    def _complete_from_ffn(self, story, story_url, chapters, progress_callback) -> bool:
        """Top up a FicHub-sourced story with chapters newer than its cache.

        FicHub's cached copy can lag the source by a few chapters. This
        makes one cheap FFN metadata request to learn the current
        chapter count and titles, then fetches *only* the chapters FFN
        has beyond what FicHub provided (honouring a ``chapters`` spec
        when given) via the normal rate-limited path.

        Returns True when the FicHub copy is usable (topped up in place
        as needed); False when FFN's chapter list no longer lines up
        with FicHub's snapshot (deletion or mid-list insertion) — the
        caller must discard the fast copy and scrape directly, because
        positional identity is broken and a tail top-up would build a
        silently wrong book.

        Best-effort otherwise: if FFN is unreachable, blocked, or
        returns unparseable markup, the FicHub chapters are kept as-is
        and the gap is logged — the fast path still succeeds when FFN is
        down or actively hostile, which is the whole point of preferring
        FicHub in the first place.
        """
        from .models import chapter_in_spec

        have = {chapter.number for chapter in story.chapters}
        try:
            page = self._fetch(f"{story_url}/1")
            meta = self._parse_metadata(BeautifulSoup(page, "lxml"))
        except (StoryNotFoundError, RateLimitError, CloudflareBlockError,
                ValueError) as exc:
            logger.info(
                "Couldn't verify FicHub freshness against FFN (%s); keeping "
                "FicHub's %d chapter(s).", exc, len(story.chapters),
            )
            return True

        ffn_count = meta["num_chapters"]
        chapter_titles = meta["chapter_titles"]

        # The top-up only works when FFN strictly APPENDED since FicHub's
        # snapshot. A deletion (FicHub has more than FFN) or a mid-list
        # insertion (counts look append-like but every title shifted)
        # means positional identity is broken — fetching just the tail
        # would export duplicated content under two numbers and never
        # fetch the inserted chapter. FFN's chapter-title map is already
        # in hand from the metadata fetch, so fingerprint every ordinal
        # FicHub gave us; any mismatch discards the fast copy in favour
        # of a direct scrape (false positives just cost speed, never
        # correctness).
        if len(have) > ffn_count or (have and max(have) > ffn_count):
            logger.info(
                "FicHub has %d chapter(s) but FFN shows %d — chapter list "
                "shrank; discarding the FicHub copy and scraping directly.",
                len(have), ffn_count,
            )
            return False
        for chapter in story.chapters:
            ffn_title = chapter_titles.get(str(chapter.number), "")
            if not ffn_title or not chapter.title:
                continue
            if _normalize_chapter_title(ffn_title) != _normalize_chapter_title(chapter.title):
                logger.info(
                    "FicHub chapter %d title %r doesn't match FFN's %r — "
                    "chapter list shifted; discarding the FicHub copy and "
                    "scraping directly.",
                    chapter.number, chapter.title, ffn_title,
                )
                return False

        missing = [
            number for number in range(1, ffn_count + 1)
            if number not in have and chapter_in_spec(number, chapters)
        ]
        if not missing:
            logger.info("FicHub copy is current with FFN (%d chapters).", ffn_count)
            return True

        logger.info(
            "FicHub had %d chapter(s); FFN shows %d — fetching %d newer "
            "chapter(s) directly.", len(have), ffn_count, len(missing),
        )
        fetched = 0
        for chap_num in missing:
            self._delay()
            try:
                chap_page = self._fetch(f"{story_url}/{chap_num}")
                html = self._parse_chapter_html(BeautifulSoup(chap_page, "lxml"))
            except (StoryNotFoundError, RateLimitError, CloudflareBlockError,
                    ValueError) as exc:
                logger.warning(
                    "Failed to fetch new chapter %d from FFN (%s); keeping the "
                    "%d chapter(s) gathered so far.",
                    chap_num, exc, len(story.chapters),
                )
                break
            title = chapter_titles.get(str(chap_num), f"Chapter {chap_num}")
            chapter = Chapter(number=chap_num, title=title, html=html)
            story.chapters.append(chapter)
            self._save_chapter_cache(story.id, chapter)
            fetched += 1
            if progress_callback:
                progress_callback(chap_num, ffn_count, title, False)

        story.chapters.sort(key=lambda chapter: chapter.number)
        # Only claim FFN's count/status once the story is fully caught
        # up; a tail that broke early would otherwise overstate it.
        if fetched == len(missing):
            story.metadata["chapters"] = str(ffn_count)
            status = (meta.get("extra") or {}).get("status")
            if status:
                story.metadata["status"] = status
        return True

    def download(self, url_or_id, progress_callback=None, skip_chapters=0, chapters=None):
        """Download a story. If skip_chapters > 0, only fetch metadata
        and chapters beyond that count (for update mode).
        If chapters is a list of (lo, hi) tuples, only fetch chapters
        that fall inside one of the ranges."""
        from .models import chapter_in_spec

        story_id = self.parse_story_id(url_or_id)
        story_url = f"{FFN_BASE}/s/{story_id}"

        # FicHub fast-path: on a full download, pull the bulk of the fic
        # from FicHub's shared cache in one request instead of the
        # per-chapter rate-limited crawl, then top up with any chapters
        # FFN has published since FicHub last refreshed (see
        # ``_complete_from_ffn``) so a stale cache doesn't cost the
        # newest chapters. Skipped for updates (skip_chapters > 0) —
        # those go straight to the source. A FicHub miss/error returns
        # None and we fall through to a direct scrape.
        if self.use_fichub and skip_chapters == 0:
            from . import fichub
            fast = fichub.fetch_story(
                story_url,
                chapters=chapters,
                progress_callback=progress_callback,
            )
            if fast is not None:
                if self._complete_from_ffn(
                    fast, story_url, chapters, progress_callback,
                ):
                    return fast
                # Count regression or shifted titles: FicHub's snapshot
                # no longer lines up with FFN's chapter list — a tail
                # top-up would produce a silently wrong book.
            else:
                logger.info(
                    "FicHub had no usable copy of FFN %s; scraping directly.",
                    story_id,
                )

        ch1_url = f"{story_url}/1"
        logger.info("Fetching FFN story %s metadata...", story_id)
        page = self._fetch(ch1_url)
        soup = BeautifulSoup(page, "lxml")

        meta = self._parse_metadata(soup)
        num_chapters = meta["num_chapters"]
        chapter_titles = meta["chapter_titles"]
        self._save_meta_cache(story_id, meta)
        logger.info(
            "Downloading FFN %s: %r by %s (%d chapters)",
            story_id, meta["title"], meta["author"], num_chapters,
        )

        story = Story(
            id=story_id,
            title=meta["title"],
            author=meta["author"],
            summary=meta["summary"],
            url=story_url,
            author_url=meta.get("author_url", ""),
            metadata=meta["extra"],
        )

        if skip_chapters >= num_chapters:
            return story  # nothing new

        # Chapter 1 — always parsed from the metadata page we already have
        if skip_chapters < 1 and chapter_in_spec(1, chapters):
            html = self._parse_chapter_html(soup)
            ch1_title = chapter_titles.get("1", "Chapter 1")
            ch1 = Chapter(number=1, title=ch1_title, html=html)
            self._save_chapter_cache(story_id, ch1)
            story.chapters.append(ch1)
            if progress_callback:
                progress_callback(1, num_chapters, ch1_title, False)

        for chap_num in range(max(2, skip_chapters + 1), num_chapters + 1):
            if not chapter_in_spec(chap_num, chapters):
                continue
            # ``chapter_titles.get`` without the placeholder: the
            # cache guard needs the site's real title, and a synthesised
            # "Chapter N" is derived from the ordinal, so it would match
            # the cached placeholder no matter which chapter moved.
            site_title = chapter_titles.get(str(chap_num))
            ch_title = site_title or f"Chapter {chap_num}"

            cached = self._load_chapter_cache(
                story_id, chap_num, expect_title=site_title,
            )
            if cached is not None:
                story.chapters.append(cached)
                if progress_callback:
                    progress_callback(chap_num, num_chapters, cached.title, True)
                continue

            self._delay()
            url = f"{story_url}/{chap_num}"
            logger.debug("Fetching chapter %d/%d", chap_num, num_chapters)
            page = self._fetch(url)
            soup = BeautifulSoup(page, "lxml")
            html = self._parse_chapter_html(soup)

            ch = Chapter(number=chap_num, title=ch_title, html=html)
            self._save_chapter_cache(story_id, ch)
            story.chapters.append(ch)
            if progress_callback:
                progress_callback(chap_num, num_chapters, ch_title, False)

        return story
