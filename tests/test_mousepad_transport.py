"""How Ficary asks The Mousepad's board for anything, and what it raises when the board doesn't answer.

Matt, 2026-12-18: a library update stopped at the adult folder with "Update failed: <ProtocolError for www.tapatalk.com/groups/themousepad/mobiquo/mobiquo.php: 403 Forbidden>". Cloudflare had begun answering Python's own HTTP client, which carried the requests then, with its interactive challenge. That night the old way was refused 12 times of 13 (four of them in his log) and the same request through curl_cffi, with the app's User-Agent, was answered 7 times of 7; a browser's User-Agent was challenged both times it was tried.

So the requests go through curl_cffi now, and what goes wrong is raised as an error an update expects: the challenge as the Cloudflare challenge it is, the rest as a ValueError with a sentence for the user. ``xmlrpc.client``'s own errors are none of the types an update catches, which is how one story's refusal ended the whole update.

Nothing here touches the network: ``curl_requests.post`` is replaced with a board that gives scripted answers.
"""

from __future__ import annotations

import logging
import types
import xmlrpc.client

import pytest
from curl_cffi.requests.exceptions import ConnectionError as CurlConnectionError
from curl_cffi.requests.exceptions import Timeout as CurlTimeout

from ficary import cli
from ficary.erotica import mousepad, tapatalk
from ficary.jobs import DownloadJob
from ficary.logging_utils import is_detail_for_the_log
from ficary.scraper import CloudflareChallengeError, RateLimitError


def answer(status: int, body: bytes = b"", headers: dict | None = None):
    """An HTTP answer as ``mobiquo_call`` reads one."""
    return types.SimpleNamespace(status_code=status, headers=headers or {}, content=body)


def reply(value):
    """The board's XML-RPC reply carrying ``value``."""
    return answer(200, xmlrpc.client.dumps((value,), methodresponse=True).encode("utf-8"), {"content-type": "text/xml;charset=UTF-8"})


def challenge():
    """Cloudflare's interactive challenge, as it was served that night."""
    return answer(
        403,
        b'<!DOCTYPE html><html lang="en-US"><head><title>Just a moment...</title>',
        {"cf-mitigated": "challenge", "server": "cloudflare", "content-type": "text/html; charset=UTF-8"},
    )


class Board:
    """Stands in for ``curl_requests.post``: gives its scripted answers in turn, or raises them, and keeps what was asked. Asked more often than scripted, it fails the test."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked: list[dict] = []

    def __call__(self, url, **options):
        self.asked.append({"url": url, **options})
        assert self.answers, "asked more often than expected"
        given = self.answers.pop(0)
        if isinstance(given, Exception):
            raise given
        return given


@pytest.fixture
def board(monkeypatch):
    """``board(answers...)`` puts a :class:`Board` in place of the network. No waiting between attempts."""
    monkeypatch.setattr(tapatalk, "_RETRY_DELAY_S", 0)

    def plug(*answers) -> Board:
        fake = Board(*answers)
        monkeypatch.setattr(tapatalk.curl_requests, "post", fake)
        return fake

    return plug


# ── The request ──────────────────────────────────────────────────


def test_the_request_is_the_apps_with_a_browsers_handshake(board):
    """What was measured to be answered: curl_cffi's Chrome handshake, the app's User-Agent, an XML body. Python's own handshake was challenged with the same headers, and a browser's User-Agent with the same handshake."""
    fake = board(reply({"total_post_num": 3}))
    assert tapatalk.mobiquo_call("get_thread", "197281", 0, 49, True) == {"total_post_num": 3}
    (asked,) = fake.asked
    assert asked["url"] == "https://www.tapatalk.com/groups/themousepad/mobiquo/mobiquo.php"
    assert asked["impersonate"] == "chrome"
    assert asked["headers"] == {"User-Agent": "Tapatalk/8.9.9", "Content-Type": "text/xml"}
    assert asked["timeout"] == tapatalk.REQUEST_TIMEOUT_S
    params, method = xmlrpc.client.loads(asked["data"])
    assert method == "get_thread"
    assert params == ("197281", 0, 49, True)


def test_text_and_dates_arrive_wrapped_as_they_always_did(board):
    """The callers unwrap ``Binary`` and ``DateTime`` themselves (``decode_value``, ``iso_datetime``); plain strings in their place would be read wrongly."""
    board(reply({
        "topic_title": xmlrpc.client.Binary("A Day at the Beach".encode("utf-8")),
        "post_time": xmlrpc.client.DateTime("20260709T15:46:58"),
    }))
    thread = tapatalk.mobiquo_call("get_thread", "1", 0, 49, True)
    assert isinstance(thread["topic_title"], xmlrpc.client.Binary)
    assert tapatalk.decode_value(thread["topic_title"]) == "A Day at the Beach"
    assert tapatalk.iso_datetime(thread["post_time"]) == "2026-07-09T15:46:58"


def test_a_list_comes_back_as_a_list(board):
    """``get_forum`` answers with a list, which the forum walk takes as it is."""
    board(reply([{"forum_id": "72"}, {"forum_id": "94"}]))
    assert tapatalk.mobiquo_call("get_forum") == [{"forum_id": "72"}, {"forum_id": "94"}]


# ── Cloudflare's browser check ───────────────────────────────────


def test_cloudflares_browser_check_is_raised_as_that_and_not_asked_again(board):
    """A challenge is served to the client, so a second request gets the same; and an update counts these to stop asking a site that challenges everything."""
    fake = board(challenge())
    with pytest.raises(CloudflareChallengeError) as raised:
        tapatalk.mobiquo_call("get_thread", "1", 0, 49, True)
    assert len(fake.asked) == 1
    said = str(raised.value)
    assert said == "The Mousepad's site (Tapatalk) answered with Cloudflare's browser check, which Ficary can't pass. It may answer again later."


def test_the_check_page_served_as_a_normal_answer_is_still_the_check(board):
    board(answer(200, b"<!DOCTYPE html><html><head><title>Just a moment...</title></head><body>cloudflare</body></html>"))
    with pytest.raises(CloudflareChallengeError):
        tapatalk.mobiquo_call("get_config")


# ── Everything else that can go wrong ────────────────────────────


def test_what_it_raises_is_what_an_update_expects():
    """An update reports a ValueError for the one story and goes on to the next."""
    assert issubclass(tapatalk.TapatalkError, ValueError)


def test_an_error_from_the_site_is_tried_once_more(board):
    fake = board(answer(502, b"Bad gateway"), reply({"total_post_num": 1}))
    assert tapatalk.mobiquo_call("get_thread", "1", 0, 49, True) == {"total_post_num": 1}
    assert len(fake.asked) == 2


def test_an_error_both_times_says_which(board):
    fake = board(answer(500), answer(500))
    with pytest.raises(tapatalk.TapatalkError) as raised:
        tapatalk.mobiquo_call("get_thread", "1", 0, 49, True)
    assert str(raised.value) == "The Mousepad's site (Tapatalk) answered with an error (HTTP 500)."
    assert len(fake.asked) == 2


@pytest.mark.parametrize("status", [429, 503])
def test_being_turned_away_is_a_rate_limit(board, status):
    board(answer(status), answer(status))
    with pytest.raises(RateLimitError, match=f"turning requests away for now \\(HTTP {status}\\)"):
        tapatalk.mobiquo_call("get_config")


def test_no_answer_in_time_says_so(board):
    fake = board(CurlTimeout("Operation timed out after 25001 milliseconds"), CurlTimeout("again"))
    with pytest.raises(tapatalk.TapatalkError) as raised:
        tapatalk.mobiquo_call("get_config")
    assert str(raised.value) == "The Mousepad's site (Tapatalk) did not answer within 25 seconds."
    assert len(fake.asked) == 2


def test_no_connection_says_so_without_curls_own_words(board):
    """curl's message is a paragraph with an address to read about its error codes. It goes to the log; the user gets a sentence."""
    board(
        CurlConnectionError("Failed to perform, curl: (6) Could not resolve host: www.tapatalk.com. See https://curl.se/libcurl/c/libcurl-errors.html"),
        OSError("[WinError 6] The handle is invalid"),
    )
    with pytest.raises(tapatalk.TapatalkError) as raised:
        tapatalk.mobiquo_call("get_config")
    assert str(raised.value) == "Ficary could not connect to The Mousepad's site (Tapatalk)."
    assert isinstance(raised.value.__cause__, OSError)


def test_a_connection_that_comes_back_is_no_failure(board):
    fake = board(CurlConnectionError("reset"), reply({"api_level": "4"}))
    assert tapatalk.mobiquo_call("get_config") == {"api_level": "4"}
    assert len(fake.asked) == 2


def test_a_fault_from_the_board_is_its_answer_and_not_asked_again(board):
    fault = xmlrpc.client.dumps(xmlrpc.client.Fault(7, "The requested topic\n does not exist."), methodresponse=True).encode("utf-8")
    fake = board(answer(200, fault))
    with pytest.raises(tapatalk.TapatalkError) as raised:
        tapatalk.mobiquo_call("get_thread", "1", 0, 49, True)
    assert str(raised.value) == "The Mousepad's site (Tapatalk) refused the request: The requested topic does not exist."
    assert len(fake.asked) == 1


def test_an_answer_that_is_not_the_boards_is_tried_again_then_said(board):
    fake = board(answer(200, b"<html><body>Maintenance</body></html>"), answer(200, b""))
    with pytest.raises(tapatalk.TapatalkError) as raised:
        tapatalk.mobiquo_call("get_config")
    assert str(raised.value) == "The Mousepad's site (Tapatalk) gave an answer Ficary could not read."
    assert len(fake.asked) == 2


def test_each_failed_attempt_is_a_detail_for_the_log(board, caplog):
    """The caller reports the failure that counts, naming the story it was for. The attempts were two lines of "mobiquo get_thread attempt 1/2 failed" per story in the status pane."""
    board(answer(500), answer(500))
    with caplog.at_level(logging.WARNING, logger="ficary.erotica.tapatalk"):
        with pytest.raises(tapatalk.TapatalkError):
            tapatalk.mobiquo_call("get_thread", "1", 0, 49, True)
    attempts = [record for record in caplog.records if "attempt" in record.getMessage()]
    assert [record.getMessage().split(":")[0] for record in attempts] == [
        "mobiquo get_thread attempt 1/2 failed", "mobiquo get_thread attempt 2/2 failed",
    ]
    assert all(is_detail_for_the_log(record) for record in attempts)


# ── In an update ─────────────────────────────────────────────────


def test_a_board_that_challenges_every_request_does_not_stop_the_update(board, monkeypatch, tmp_path):
    """Matt's log, with the real scraper: nine Mousepad stories to check and the board challenging every request. The update ended there with "Update failed". Now each story asked about gets its line, the update stops asking after three, and it ends with its summary."""
    fake = board(challenge(), challenge(), challenge())
    monkeypatch.setattr(mousepad.MousepadScraper, "_delay", lambda self, fetches=1: None)
    queue = []
    for number in range(1, 10):
        path = tmp_path / f"story-{number}.html"
        path.write_bytes(b"the book")
        queue.append({
            "path": path, "rel": path.name, "url": tapatalk.topic_url(197000 + number),
            "local": 3, "title": f"Story {number}",
        })
    lines: list[str] = []
    code = cli._run_update_queue(
        queue, DownloadJob(dry_run=True, skip_complete=False), workers=1,
        skipped_count=0, label="Library update", progress=lines.append,
    )
    assert code == 1
    assert len(fake.asked) == 3, "the site is left alone once it has challenged three stories running"
    assert (
        '  1 of 9: "Story 1", could not be checked: The Mousepad\'s site (Tapatalk) answered with '
        "Cloudflare's browser check, which Ficary can't pass. It may answer again later."
    ) in lines
    assert any("skipped 6 remaining probe(s) without contacting the site" in line for line in lines)
    assert any(line.startswith("Dry run — would update 0, 0 up to date, 3 failed") for line in lines)
