"""Tapatalk Groups (mobiquo) XML-RPC client for The Mousepad.

Tapatalk-hosted phpBB boards front their HTML pages with a Cloudflare
JS challenge, so ordinary scraping is a non-starter. Their own mobile
app, however, talks XML-RPC to ``/groups/<group>/mobiquo/mobiquo.php``
and that endpoint answers guests directly — full forum tree, windowed
topic listings, and windowed thread bodies with per-post author ids.
Everything ficary needs rides those three methods:

* ``get_topic(forum_id, start, end)`` — topic listing, newest activity
  first. The server honours the offset but caps each response at
  :data:`TOPIC_WINDOW` rows.
* ``get_thread(topic_id, start, end, return_html)`` — post bodies as
  HTML, windowed the same way.
* ``get_config`` — reachability probe (used by tests/doctor only).

The native ``search`` method is deliberately NOT used: as deployed on
tapatalk.com it ignores its offset parameter and returns at most the
five newest matches, so query searches instead title-filter the topic
listing (the standard pattern for erotica adapters without a real
search API).

The requests go out through curl_cffi, as every other site's do, with
the app's User-Agent. Until December 2026 they went through
``xmlrpc.client``'s own transport; Cloudflare then began answering
Python's HTTP client with its interactive challenge (403,
``cf-mitigated: challenge``) whatever User-Agent it sent, and a
browser's User-Agent on this endpoint the same, while a browser's TLS
handshake carrying the app's User-Agent is answered as before
(measured 2026-12-18). ``xmlrpc.client`` still writes the request body
and reads the reply, so the values callers get are unchanged.

Text fields come back base64-wrapped (``xmlrpc.client.Binary``) and
dates as ``xmlrpc.client.DateTime`` in a compact ``YYYYMMDDTHH:MM:SS``
form; :func:`decode_value` / :func:`iso_datetime` normalise both.
"""

import logging
import time
import xmlrpc.client
from xml.parsers.expat import ExpatError

from curl_cffi import CurlError
from curl_cffi import requests as curl_requests

# By name at module scope, as in ``ficary.scraper``: a curl_cffi rename
# then breaks at import, not inside an ``except`` clause while a network
# error is in flight.
from curl_cffi.requests.exceptions import Timeout as CurlTimeout

from ..logging_utils import DETAIL_FOR_THE_LOG
from ..scraper import CloudflareChallengeError, RateLimitError

logger = logging.getLogger(__name__)

MOUSEPAD_GROUP = "themousepad"
MOUSEPAD_BASE = f"https://www.tapatalk.com/groups/{MOUSEPAD_GROUP}"

# What the board is called in a message for the user.
SITE_SHOWN_AS = "The Mousepad's site (Tapatalk)"

# The app's UA. Cloudflare answers the endpoint's guests only when the
# request carries it: a browser's UA gets the interactive challenge.
TAPATALK_USER_AGENT = "Tapatalk/8.9.9"

# The TLS handshake curl_cffi makes for the request. Python's own gets
# the interactive challenge, with the app's UA or without it.
IMPERSONATE = "chrome"

REQUEST_TIMEOUT_S = 25

# Server-side response caps observed on tapatalk.com (July 2026):
# get_topic honours its start offset but never returns more than 50
# rows per call; get_thread windows behave the same way.
TOPIC_WINDOW = 50
THREAD_WINDOW = 50

_ATTEMPTS = 2
_RETRY_DELAY_S = 2.0

# How much of a reply is searched for Cloudflare's challenge page, which
# puts its title in the first kilobyte.
_CHALLENGE_PREFIX_BYTES = 2048


class TapatalkError(ValueError):
    """The board gave no answer that can be used: the connection failed,
    it answered with an HTTP error or with something that isn't XML-RPC,
    or its API reported a fault.

    A ValueError because that is what an update takes for "this story
    could not be checked, and here is why": the story gets its line and
    the update goes on to the next (``cli._run_update_queue``,
    ``cli._download_one``). ``xmlrpc.client``'s own errors, which this
    replaces, are none of the types an update expects, and one of them
    ended a whole library update (Matt's log, 2026-12-18).
    """


class _TryAgain(Exception):
    """One attempt failed in a way a second attempt may not. Carries the
    error to raise if the last attempt fails the same way."""

    def __init__(self, problem: Exception):
        super().__init__(str(problem))
        self.problem = problem


def mobiquo_url(group: str = MOUSEPAD_GROUP) -> str:
    return f"https://www.tapatalk.com/groups/{group}/mobiquo/mobiquo.php"


def _is_cloudflare_challenge(response) -> bool:
    """Whether ``response`` is Cloudflare's interactive challenge in
    place of the board's answer: its header says so, or the page is the
    challenge page (it has been served as a 200 on other sites)."""
    headers = getattr(response, "headers", None)
    if headers is not None and (headers.get("cf-mitigated") or "").lower() == "challenge":
        return True
    start = (response.content or b"")[:_CHALLENGE_PREFIX_BYTES].lower()
    return b"just a moment" in start and b"cloudflare" in start


def _ask_once(method: str, params: tuple, group: str):
    """Send one mobiquo request and return its answer, unwrapped as
    ``xmlrpc.client.ServerProxy`` unwraps it. Raises :class:`_TryAgain`
    for a failure worth one more attempt, and the final error for one
    that isn't."""
    body = xmlrpc.client.dumps(params, methodname=method).encode("utf-8", "xmlcharrefreplace")
    try:
        # One request, one connection: nothing is shared, so the search
        # fan-out's worker threads and a download can call at once.
        response = curl_requests.post(
            mobiquo_url(group),
            data=body,
            headers={"User-Agent": TAPATALK_USER_AGENT, "Content-Type": "text/xml"},
            impersonate=IMPERSONATE,
            timeout=REQUEST_TIMEOUT_S,
        )
    except CurlTimeout as exc:
        raise _TryAgain(TapatalkError(
            f"{SITE_SHOWN_AS} did not answer within {REQUEST_TIMEOUT_S} seconds."
        )) from exc
    except (CurlError, OSError) as exc:
        logger.debug("mobiquo %s: the request failed", method, exc_info=True)
        raise _TryAgain(TapatalkError(
            f"Ficary could not connect to {SITE_SHOWN_AS}."
        )) from exc

    if _is_cloudflare_challenge(response):
        # Not tried again: the challenge is served to the client, not to
        # the request, and an update counts these to stop asking a site
        # that challenges every request (``cli._CF_BREAKER_THRESHOLD``).
        raise CloudflareChallengeError(
            f"{SITE_SHOWN_AS} answered with Cloudflare's browser check, "
            "which Ficary can't pass. It may answer again later."
        )
    status = response.status_code
    if status in (429, 503):
        raise _TryAgain(RateLimitError(
            f"{SITE_SHOWN_AS} is turning requests away for now (HTTP {status}). "
            "Try again later."
        ))
    if status != 200:
        raise _TryAgain(TapatalkError(
            f"{SITE_SHOWN_AS} answered with an error (HTTP {status})."
        ))
    try:
        answer, _method = xmlrpc.client.loads(response.content)
    except xmlrpc.client.Fault as fault:
        # The board's own answer to the request, which asking again
        # would not change.
        reason = " ".join(str(fault.faultString or "").split()) or f"fault {fault.faultCode}"
        raise TapatalkError(f"{SITE_SHOWN_AS} refused the request: {reason}") from fault
    except (ExpatError, xmlrpc.client.Error, ValueError, LookupError) as exc:
        raise _TryAgain(TapatalkError(
            f"{SITE_SHOWN_AS} gave an answer Ficary could not read."
        )) from exc
    return answer[0] if len(answer) == 1 else answer


def mobiquo_call(method: str, *params, group: str = MOUSEPAD_GROUP):
    """Invoke one mobiquo XML-RPC method as a guest and return the raw
    response struct.

    Safe to use from the search fan-out's worker threads and a download
    running at the same time: each call makes its own connection. A
    failure that may pass (no connection, a timeout, an HTTP error, an
    unreadable reply) gets one more attempt.

    Raises :class:`~ficary.scraper.CloudflareChallengeError` when
    Cloudflare asks for a browser check, :class:`~ficary.scraper.RateLimitError`
    when the site turns requests away (429, 503), and
    :class:`TapatalkError` for everything else, a fault the board's API
    reports included. Each message is a sentence for the user.
    """
    for attempt in range(1, _ATTEMPTS + 1):
        try:
            return _ask_once(method, params, group)
        except _TryAgain as again:
            # A detail for the log: the caller reports the failure that
            # counts, the last one, and names the story it was for.
            logger.warning(
                "mobiquo %s attempt %d/%d failed: %s (%s)",
                method, attempt, _ATTEMPTS, again.problem, again.__cause__ or "no more is known",
                extra=DETAIL_FOR_THE_LOG,
            )
            if attempt >= _ATTEMPTS:
                raise again.problem from again.__cause__
            time.sleep(_RETRY_DELAY_S)
    raise AssertionError("unreachable: the loop returns or raises")  # pragma: no cover


def decode_value(value) -> str:
    """Unwrap mobiquo's base64 ``Binary`` text fields to ``str``;
    everything else passes through ``str()`` untouched semantics-wise."""
    if isinstance(value, xmlrpc.client.Binary):
        return value.data.decode("utf-8", "replace")
    if value is None:
        return ""
    return str(value)


def iso_datetime(value) -> str:
    """Normalise a mobiquo date to sortable ISO-8601, or ``""``.

    Accepts ``xmlrpc.client.DateTime`` (compact ``20260709T15:46:58``
    form, sometimes with a ``+00:00`` suffix) or a pre-decoded string.
    Output shape ``YYYY-MM-DDTHH:MM:SS`` sorts lexicographically and
    slices to a display date with ``[:10]``.
    """
    if isinstance(value, xmlrpc.client.DateTime):
        raw = value.value
    else:
        raw = decode_value(value)
    raw = raw.strip()
    if len(raw) >= 8 and raw[:8].isdigit():
        date = f"{raw[0:4]}-{raw[4:6]}-{raw[6:8]}"
        time_part = raw[9:17] if len(raw) >= 17 and raw[8] == "T" else ""
        return f"{date}T{time_part}" if time_part else date
    return ""


def topic_url(topic_id) -> str:
    """Canonical story URL for a Mousepad topic. The phpBB
    ``viewtopic.php?t=N`` form is stable and slug-free, so it survives
    topic renames and round-trips through the scraper's URL parser."""
    return f"{MOUSEPAD_BASE}/viewtopic.php?t={int(str(topic_id))}"
