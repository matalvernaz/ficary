"""Tests for the Royal Road search: the addresses it asks for, what it reads off the pages, and how it gets a page past Cloudflare.

They exist because a search that wasn't a title search usually ended at "HTTP 403" in the Windows download (2026-12-05), and looking into that turned up a form whose filters the site had stopped taking notice of. What each test pins was checked against royalroad.com that day: a list is narrowed by ``genre=`` and takes no notice of tags; warnings go as ``tagsAdd``; ``orderBy=pages``, ``minWords`` and four old tags do nothing; and a request that looks like Chrome 146 or Safari gets through where one that looks like Chrome 152 is challenged about four times in ten.

The fixtures named ``royalroad_best_rated``, ``royalroad_best_rated_page_2``, ``royalroad_trending`` and ``royalroad_complete_list`` are the site's own pages from that day, cut down to their first three cards and their row of page numbers.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

import pytest
from curl_cffi.requests.exceptions import ImpersonateError

from ficary import search
from ficary.search import (
    RR_GENRES,
    RR_LISTS,
    RR_SEARCH_NOT_A_LIST,
    SearchPage,
    _build_rr_search_url,
    _parse_rr_page,
    fetch_until_limit,
    rr_search_notes,
    search_royalroad,
)

FIXTURES = Path(__file__).parent / "fixtures"
SEARCH = "https://www.royalroad.com/fictions/search?"


def read_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def parameters_of(url: str) -> list[str]:
    """The ``name=value`` pieces of an address, in order."""
    return url.split("?", 1)[1].split("&") if "?" in url else []


# ── Addresses: the search ─────────────────────────────────────────


def test_a_title_search_asks_for_exactly_the_address_it_always_did():
    """Saved-search watches run a title search and compare what comes back with last time, so this address must not move."""
    assert _build_rr_search_url("dungeon", {}) == SEARCH + "title=dungeon"
    assert _build_rr_search_url("dungeon", {}, page=2) == SEARCH + "title=dungeon&page=2"


def test_warnings_are_sent_as_tags_which_is_what_the_site_reads():
    """``warningsAdd`` came back as the unfiltered list; ``tagsAdd=sexuality`` narrowed it."""
    url = _build_rr_search_url("", {"warnings": "Sexual Content, Profanity"})
    assert parameters_of(url) == ["tagsAdd=sexuality", "tagsAdd=profanity"]
    assert "warningsAdd" not in url


def test_a_warning_by_its_old_name_becomes_the_one_that_replaced_it():
    """``tagsAdd=gore`` came back as the unfiltered list: the site calls it graphic_violence now."""
    url = _build_rr_search_url("", {"warnings": "Gore, Traumatising Content, AI-Assisted Content"})
    assert parameters_of(url) == [
        "tagsAdd=graphic_violence", "tagsAdd=sensitive", "tagsAdd=ai_assisted",
    ]


def test_sorting_by_pages_uses_the_name_the_site_knows():
    """``orderBy=pages`` came back in the default order; ``orderBy=length`` came back longest first."""
    assert parameters_of(_build_rr_search_url("", {"order_by": "pages"})) == ["orderBy=length"]


@pytest.mark.parametrize(
    "name, value",
    [
        ("rating", "rating"),
        ("last update", "last_update"),
        ("release date", "release_date"),
        ("followers", "followers"),
        ("views", "views"),
        ("author", "author"),
    ],
)
def test_each_sort_the_site_offers_can_be_asked_for(name, value):
    assert parameters_of(_build_rr_search_url("", {"order_by": name})) == [f"orderBy={value}"]


def test_a_sort_that_is_not_one_is_refused_by_name():
    """It used to be left out without a word, and the results came back in the default order."""
    with pytest.raises(ValueError) as refused:
        _build_rr_search_url("x", {"order_by": "pagez"})
    assert "'pagez' is not one of Royal Road's sorts" in str(refused.value)
    assert "popularity" in str(refused.value)


def test_complete_is_still_taken_for_the_completed_status():
    """The command line's --status is shared with sites that say "complete"."""
    assert parameters_of(_build_rr_search_url("", {"status": "complete"})) == ["status=COMPLETED"]
    assert parameters_of(_build_rr_search_url("", {"status": "Inactive"})) == ["status=INACTIVE"]


def test_in_progress_is_taken_for_the_ongoing_status():
    """The command line's --status is documented as "in-progress, complete", and Royal Road calls the first of them ongoing. It used to be left out of the search without a word."""
    assert parameters_of(_build_rr_search_url("", {"status": "in-progress"})) == ["status=ONGOING"]


def test_a_status_that_is_not_one_is_refused_by_name():
    with pytest.raises(ValueError) as refused:
        _build_rr_search_url("x", {"status": "finished"})
    assert "'finished' is not one of Royal Road's statuses" in str(refused.value)


def test_a_bound_in_words_is_sent_as_pages():
    """``minWords`` came back as the unfiltered list; ``minPages`` narrowed it. 275 words to the page is the site's own rate."""
    url = _build_rr_search_url("", {"min_words": "50000", "max_words": "500000"})
    # 50,000 words is 181.8 pages, so 182; 500,000 is 1,818.2, so 1,818.
    assert parameters_of(url) == ["minPages=182", "maxPages=1818"]
    assert "Words" not in url


def test_given_words_and_pages_the_tighter_bound_wins():
    url = _build_rr_search_url(
        "", {"min_words": "50000", "min_pages": "200", "max_words": "500000", "max_pages": "1000"},
    )
    assert parameters_of(url) == ["minPages=200", "maxPages=1000"]


def test_the_romance_genre_is_the_genre_and_not_the_subplot_tag():
    """The site split them: ``romance_main`` is the genre and ``romance`` is the Romance Subplot tag."""
    assert parameters_of(_build_rr_search_url("", {"genre": "Romance"})) == ["tagsAdd=romance_main"]
    assert parameters_of(_build_rr_search_url("", {"tags_picked": "Romance Subplot"})) == ["tagsAdd=romance"]


def test_a_tag_by_its_old_name_becomes_the_one_that_replaced_it():
    assert parameters_of(_build_rr_search_url("", {"tags_picked": "Harem"})) == ["tagsAdd=harem"]
    assert parameters_of(_build_rr_search_url("", {"tags_picked": "Multiple Lovers"})) == ["tagsAdd=harem"]


@pytest.mark.parametrize(
    "tag, nearest",
    [
        ("Xianxia", "Cultivation"),
        ("dungeon", "Dungeon Core or Dungeon Crawler"),
        ("Military", "War and Military"),
        ("Hero", None),
    ],
)
@pytest.mark.parametrize("field", ["tags_picked", "tags"])
def test_a_tag_the_site_has_dropped_is_refused_with_the_nearest_it_has(field, tag, nearest):
    """Each came back as the unfiltered list, so the search would have looked as if it had worked."""
    with pytest.raises(ValueError) as refused:
        _build_rr_search_url("", {field: f"LitRPG, {tag}"})
    message = str(refused.value)
    assert f"Royal Road no longer has a {tag.title()} tag." in message
    if nearest:
        assert f"The nearest it has now is {nearest}." in message
    assert "Take it out of the tags" in message


def test_a_genre_typed_among_the_tags_counts():
    """The form's Genre box holds one, and a second genre saved by the older form is kept among the tags."""
    url = _build_rr_search_url("", {"genre": "Fantasy", "tags_picked": "Sci-fi, LitRPG, fantasy"})
    assert parameters_of(url) == ["tagsAdd=fantasy", "tagsAdd=sci_fi", "tagsAdd=litrpg"]


def test_the_genre_box_left_on_any_asks_for_no_genre():
    assert _build_rr_search_url("dungeon", {"genre": "any"}) == SEARCH + "title=dungeon"


def test_a_slug_the_tables_do_not_know_is_passed_on_as_typed():
    """So a tag the site adds later can be used before the tables learn it."""
    assert parameters_of(_build_rr_search_url("", {"tags": "brand_new_tag"})) == ["tagsAdd=brand_new_tag"]


# ── Addresses: the lists ──────────────────────────────────────────


@pytest.mark.parametrize(
    "name, slug",
    [
        ("Best Rated", "best-rated"),
        ("Trending", "trending"),
        ("Ongoing Fictions", "active-popular"),
        ("Complete", "complete"),
        ("Popular This Week", "weekly-popular"),
        ("Latest Updates", "latest-updates"),
        ("Newest Fictions", "new"),
        ("Rising Stars", "rising-stars"),
        ("Writathon", "writathon"),
    ],
)
def test_each_list_has_its_own_address(name, slug):
    assert _build_rr_search_url("", {"list": name}) == f"https://www.royalroad.com/fictions/{slug}"
    assert RR_LISTS[name] == slug


def test_the_lists_are_the_ones_the_site_has_and_no_others():
    assert list(RR_LISTS)[0] == RR_SEARCH_NOT_A_LIST
    assert RR_LISTS[RR_SEARCH_NOT_A_LIST] is None
    assert len(RR_LISTS) == 10


@pytest.mark.parametrize(
    "old_name, slug",
    [
        ("best rated", "best-rated"),
        ("active popular", "active-popular"),
        ("weekly popular", "weekly-popular"),
        ("new releases", "new"),
        ("rising stars", "rising-stars"),
    ],
)
def test_a_list_by_the_name_an_earlier_version_used_still_works(old_name, slug):
    assert _build_rr_search_url("", {"list": old_name}) == f"https://www.royalroad.com/fictions/{slug}"


def test_search_as_a_list_name_still_means_no_list():
    assert _build_rr_search_url("dungeon", {"list": "search"}) == SEARCH + "title=dungeon"


def test_the_list_the_site_dropped_is_refused_with_the_nearest_it_has():
    """/fictions/monthly-popular is an HTTP 404 now."""
    with pytest.raises(ValueError) as refused:
        _build_rr_search_url("", {"list": "monthly popular"})
    assert str(refused.value) == (
        "Royal Road no longer has a monthly popular list. "
        "The nearest it has now is Popular This Week."
    )


def test_a_list_that_is_not_one_is_refused_instead_of_searched_without():
    with pytest.raises(ValueError) as refused:
        _build_rr_search_url("", {"list": "trendy"})
    assert "'trendy' is not one of Royal Road's lists" in str(refused.value)


def test_a_list_is_narrowed_by_genre_the_way_the_site_does_it():
    """A list given ``tagsAdd=fantasy`` came back unchanged; given ``genre=horror`` it came back as horror."""
    url = _build_rr_search_url("", {"list": "Best Rated", "genre": "Horror"})
    assert url == "https://www.royalroad.com/fictions/best-rated?genre=horror"
    assert "tagsAdd" not in url


def test_a_list_takes_the_genre_from_the_older_comma_list_too():
    """The command line's --rr-genres."""
    url = _build_rr_search_url("", {"list": "Rising Stars", "genres": "Fantasy"}, page=3)
    assert url == "https://www.royalroad.com/fictions/rising-stars?page=3&genre=fantasy"


def test_a_list_asked_for_two_genres_is_refused():
    with pytest.raises(ValueError) as refused:
        _build_rr_search_url("", {"list": "Trending", "genres": "Fantasy, Horror"})
    assert "take one genre at a time, and 2 were given (fantasy, horror)" in str(refused.value)


def test_a_list_leaves_out_what_it_would_take_no_notice_of():
    filters = {
        "list": "Trending", "genre": "Fantasy", "tags_picked": "LitRPG",
        "warnings": "Profanity", "status": "ongoing", "min_words": "1000",
    }
    assert _build_rr_search_url("", filters) == "https://www.royalroad.com/fictions/trending?genre=fantasy"
    assert rr_search_notes("", filters) == [
        "Royal Road's lists take a genre and nothing else, so these are not used: "
        "status, tags_picked, warnings, min_words."
    ]


def test_a_title_with_a_list_is_a_title_search_and_says_so():
    filters = {"list": "Rising Stars"}
    assert _build_rr_search_url("chickens", filters) == SEARCH + "title=chickens"
    assert rr_search_notes("chickens", filters) == [
        "Royal Road's lists can't be searched by title, so this is a title search "
        "and the Rising Stars list is not used."
    ]


def test_a_search_that_uses_everything_has_nothing_to_say():
    assert rr_search_notes("dungeon", {"status": "ongoing"}) == []
    assert rr_search_notes("", {"list": "Trending", "genre": "Fantasy"}) == []
    assert rr_search_notes("", {}) == []


def test_the_genres_are_the_sixteen_the_lists_offer():
    assert len(RR_GENRES) == 16
    assert RR_GENRES["Thriller"] == "thriller"


# ── What is read off the pages ────────────────────────────────────


def test_a_row_says_how_readers_rated_the_story():
    """The stars were on every card and the Rating column said "?"."""
    rows, _has_a_later_page = _parse_rr_page(read_fixture("royalroad_best_rated.html"))
    assert [(row["title"], row["rating"]) for row in rows] == [
        ("Mother of Learning", "4.83 stars"),
        ("Throne of Time [Magical Academy, Time Loop, Mystery]", "4.84 stars"),
        ("The Perfect Run", "4.8 stars"),
    ]


def test_a_story_with_too_few_ratings_has_none_shown():
    rows = search._parse_rr_results(read_fixture("royalroad_search.html"))
    ratings = {row["title"]: row["rating"] for row in rows}
    assert ratings["Dragon?"] == "3.86 stars"
    assert ratings["The Good Lich"] == ""
    assert "?" not in ratings.values()


def test_the_complete_list_shows_its_stories_as_complete():
    """Its cards leave the status label off, and every row said In-Progress."""
    page = read_fixture("royalroad_complete_list.html")
    rows, _has_a_later_page = _parse_rr_page(page, every_story_is_complete=True)
    assert [row["status"] for row in rows] == ["Complete", "Complete", "Complete"]
    # No row is sent off to have its status looked up either.
    assert not any(row["_stubbed_unknown"] for row in rows)


def test_a_page_says_whether_the_site_has_another_after_it():
    _rows, best_rated_has_more = _parse_rr_page(read_fixture("royalroad_best_rated.html"))
    _rows, trending_has_more = _parse_rr_page(read_fixture("royalroad_trending.html"))
    assert best_rated_has_more is True
    # Trending is one page of fifty, with no row of page numbers.
    assert trending_has_more is False


def test_page_one_sent_again_is_not_taken_for_page_two():
    """Asked for page 2 of Trending the site sends page 1 again, and Load More added the same fifty stories a second time."""
    rows, has_a_later_page = _parse_rr_page(read_fixture("royalroad_trending.html"), page=2)
    assert rows == []
    assert has_a_later_page is False
    rows, has_a_later_page = _parse_rr_page(read_fixture("royalroad_best_rated.html"), page=2)
    assert rows == []


def test_a_real_second_page_is_read():
    rows, has_a_later_page = _parse_rr_page(read_fixture("royalroad_best_rated_page_2.html"), page=2)
    assert [row["title"] for row in rows] == [
        "Lost and Found (Warhammer 40k SI)", "Metaworld HopeCore", "Phantom Star",
    ]
    assert has_a_later_page is True


# ── Getting a page past Cloudflare ────────────────────────────────

# What the site sent on 2026-12-05 when it challenged a request.
CHALLENGE_PAGE = (
    '<!DOCTYPE html><html lang="en-US"><head><title>Just a moment...</title>'
    '<meta http-equiv="Content-Type" content="text/html; charset=UTF-8">'
    '<meta name="robots" content="noindex,nofollow"></head>'
    '<body><script src="https://challenges.cloudflare.com/x.js"></script></body></html>'
)


class Answer:
    """One answer from the site, with the parts the search reads."""

    def __init__(self, status_code=200, text="", headers=None):
        self.status_code = status_code
        self.text = text
        self.headers = headers or {}


def challenge() -> Answer:
    return Answer(403, CHALLENGE_PAGE, {"cf-mitigated": "challenge", "server": "cloudflare"})


def page(name: str) -> Answer:
    return Answer(200, read_fixture(name), {"server": "cloudflare"})


class Connection:
    """Stands in for one curl_cffi Session: a connection made as one browser."""

    def __init__(self, site, browser):
        self.site = site
        self.browser = browser
        self.headers = {}
        self.asked = []

    def get(self, url, timeout=None):
        # curl_cffi takes any browser name when the session is made and
        # refuses an unknown one here, at the first request.
        if self.browser in self.site.unknown_browsers:
            raise ImpersonateError(f"Impersonating {self.browser} is not supported")
        self.asked.append(url)
        self.site.asked.append((self.browser, url))
        answer = self.site.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


class Site:
    """Stands in for curl_cffi's Session class and the site behind it: every call makes a new connection, and the answers are handed out in order whichever connection asks."""

    def __init__(self, answers, unknown_browsers=()):
        self.answers = list(answers)
        self.unknown_browsers = set(unknown_browsers)
        self.connections = []
        self.asked = []

    def __call__(self, impersonate=None, **_options):
        connection = Connection(self, impersonate)
        self.connections.append(connection)
        return connection

    @property
    def browsers(self) -> list:
        """Which browser each request was made as, in order."""
        return [browser for browser, _url in self.asked]


@pytest.fixture(autouse=True)
def a_fresh_start(monkeypatch):
    """No connection kept from an earlier test, no browser remembered, and no real waiting. Returns the list the waits are noted in."""
    search._forget_rr_connection()
    monkeypatch.setattr(search, "_rr_browser_that_last_got_through", None)
    waits = []
    monkeypatch.setattr(search.time, "sleep", waits.append)
    return waits


def serve(monkeypatch, answers, unknown_browsers=()) -> Site:
    site = Site(answers, unknown_browsers)
    monkeypatch.setattr(search.curl_requests, "Session", site)
    return site


def test_the_search_asks_as_the_browser_measured_to_get_through(monkeypatch):
    """Plain "chrome" is Chrome 152 in the curl_cffi the Windows download carries, and that was challenged 15 times in 39."""
    site = serve(monkeypatch, [page("royalroad_best_rated.html")])
    rows = search_royalroad("", list="Best Rated")
    assert site.asked == [("chrome146", "https://www.royalroad.com/fictions/best-rated")]
    assert [row["title"] for row in rows][0] == "Mother of Learning"


def test_no_client_hint_headers_are_added(monkeypatch):
    """A request carrying Chrome's extra client hints was challenged 5 times in 5."""
    site = serve(monkeypatch, [page("royalroad_best_rated.html")])
    search_royalroad("", list="Best Rated")
    assert site.connections[0].headers == {}


def test_a_challenged_search_tries_again_on_a_new_connection(monkeypatch, a_fresh_start):
    """It used to stop at the first challenge: "Royal Road search failed (HTTP 403)"."""
    site = serve(monkeypatch, [challenge(), page("royalroad_best_rated.html")])
    rows = search_royalroad("", list="Best Rated")
    assert len(rows) == 3
    # A new connection, because asking again on the challenged one was challenged again 9 times in 14.
    assert len(site.connections) == 2
    assert site.browsers == ["chrome146", "safari"]
    assert a_fresh_start == [0.5]


def test_a_challenge_sent_with_a_200_is_still_a_challenge(monkeypatch):
    site = serve(monkeypatch, [Answer(200, CHALLENGE_PAGE), page("royalroad_best_rated.html")])
    assert len(search_royalroad("", list="Best Rated")) == 3
    assert len(site.connections) == 2


def test_a_search_challenged_every_time_says_so_in_plain_words(monkeypatch, a_fresh_start):
    site = serve(monkeypatch, [challenge() for _try in range(5)])
    with pytest.raises(RuntimeError) as failed:
        search_royalroad("dungeon")
    assert str(failed.value) == (
        "Royal Road's Cloudflare check turned the search away 5 times running (HTTP 403). "
        "It usually lets up within a minute or two: search again then."
    )
    assert site.browsers == ["chrome146", "safari", "chrome146", "chrome", "safari"]
    assert len(site.connections) == 5
    # What a search that never gets through costs in waiting.
    assert a_fresh_start == [0.5, 1.0, 2.0, 3.0]
    assert sum(a_fresh_start) == 6.5


def test_a_browser_this_curl_cffi_does_not_know_is_passed_over(monkeypatch, a_fresh_start):
    """curl_cffi before 0.15 has no chrome146."""
    site = serve(monkeypatch, [page("royalroad_best_rated.html")], unknown_browsers={"chrome146"})
    assert len(search_royalroad("", list="Best Rated")) == 3
    assert site.browsers == ["safari"]
    assert a_fresh_start == []


def test_the_site_not_answering_is_tried_again_too(monkeypatch):
    site = serve(monkeypatch, [OSError("Connection reset"), page("royalroad_best_rated.html")])
    assert len(search_royalroad("", list="Best Rated")) == 3
    assert len(site.connections) == 2


# ── Answers that are not the check ────────────────────────────────

# What Cloudflare sends when it turns a browser away outright and makes no check of it.
TURNED_AWAY = "error code: 1010"


def test_an_answer_that_is_neither_the_page_nor_a_challenge_is_named(monkeypatch, a_fresh_start):
    """A site that is down has answered by the second time. It used to be asked five times, as every browser in the chain."""
    site = serve(monkeypatch, [Answer(503, "busy") for _try in range(5)])
    with pytest.raises(RuntimeError) as failed:
        search_royalroad("dungeon")
    assert str(failed.value) == (
        "Royal Road search failed after 2 tries: the last answer was HTTP 503. "
        "Search again in a minute or two."
    )
    assert len(site.asked) == 2
    assert a_fresh_start == [0.5]


def test_a_refusal_that_is_not_the_check_gets_one_more_try_as_another_browser(monkeypatch, a_fresh_start):
    """Cloudflare can turn a browser away with a plain 403, and the next browser may be let in."""
    site = serve(monkeypatch, [Answer(403, TURNED_AWAY), page("royalroad_best_rated.html")])
    assert len(search_royalroad("", list="Best Rated")) == 3
    assert site.browsers == ["chrome146", "safari"]
    assert len(site.connections) == 2
    assert a_fresh_start == [0.5]


def test_a_site_that_says_no_twice_is_not_asked_a_third_time(monkeypatch, a_fresh_start):
    """Every refusal used to be taken for the check and asked for again as the next browser, five times over, whatever the site had said."""
    site = serve(monkeypatch, [Answer(403, TURNED_AWAY) for _try in range(5)])
    with pytest.raises(RuntimeError) as failed:
        search_royalroad("dungeon")
    assert str(failed.value) == (
        "Royal Road search failed after 2 tries: the last answer was HTTP 403. "
        "Search again in a minute or two."
    )
    assert len(site.asked) == 2
    assert a_fresh_start == [0.5]


def test_the_site_not_answering_twice_ends_the_search(monkeypatch, a_fresh_start):
    """Each try waits up to 30 seconds for an answer, so five of them were two and a half minutes of nothing."""
    site = serve(monkeypatch, [OSError("Connection timed out") for _try in range(5)])
    with pytest.raises(RuntimeError) as failed:
        search_royalroad("dungeon")
    assert "failed after 2 tries: the last answer was no answer (Connection timed out)" in str(failed.value)
    assert len(site.asked) == 2
    assert a_fresh_start == [0.5]


def test_one_answer_that_is_not_the_check_does_not_end_a_search_the_check_is_holding_up(monkeypatch):
    site = serve(monkeypatch, [challenge(), Answer(503, "busy"), challenge(), page("royalroad_best_rated.html")])
    assert len(search_royalroad("", list="Best Rated")) == 3
    assert len(site.asked) == 4


def test_the_second_answer_that_is_not_the_check_ends_the_search_wherever_it_comes(monkeypatch):
    site = serve(monkeypatch, [Answer(503, "busy"), challenge(), OSError("Connection reset"), page("royalroad_best_rated.html")])
    with pytest.raises(RuntimeError) as failed:
        search_royalroad("", list="Best Rated")
    assert "failed after 3 tries: the last answer was no answer (Connection reset)" in str(failed.value)
    assert len(site.asked) == 3


def test_the_check_sent_without_its_header_is_still_the_check(monkeypatch, a_fresh_start):
    """The page is the check's own, so it is worth every browser in the chain, whatever the status and with or without the header."""
    site = serve(monkeypatch, [Answer(403, CHALLENGE_PAGE) for _try in range(5)])
    with pytest.raises(RuntimeError) as failed:
        search_royalroad("dungeon")
    assert "Royal Road's Cloudflare check turned the search away 5 times running" in str(failed.value)
    assert len(site.asked) == 5
    assert a_fresh_start == [0.5, 1.0, 2.0, 3.0]


def test_the_check_is_known_by_its_header_whatever_page_comes_with_it(monkeypatch):
    """The header is what Cloudflare says to go by. The words on its page are its own to change."""
    answers = [Answer(403, "<html><title>One moment, please</title></html>", {"cf-mitigated": "challenge"}) for _try in range(5)]
    site = serve(monkeypatch, answers)
    with pytest.raises(RuntimeError) as failed:
        search_royalroad("dungeon")
    assert "Royal Road's Cloudflare check turned the search away 5 times running" in str(failed.value)
    assert len(site.asked) == 5


@pytest.mark.parametrize("opening", ["<!-- scripts from cdnjs.cloudflare.com -->", "<!-- Just a moment: a story's title -->"])
def test_a_page_that_only_mentions_the_check_is_the_page(monkeypatch, opening):
    """The check's page says both, "Just a moment" and Cloudflare. A page of results can say either: Royal Road's pages load scripts from Cloudflare's servers, and a story can be called anything."""
    site = serve(monkeypatch, [Answer(200, opening + read_fixture("royalroad_best_rated.html"))])
    assert len(search_royalroad("", list="Best Rated")) == 3
    assert len(site.asked) == 1


def test_told_to_slow_down_the_search_ends_there_and_says_how_long_for(monkeypatch, a_fresh_start, caplog):
    """A 429 was asked for again four more times, half a second later as the next browser: the one thing it says not to do."""
    site = serve(monkeypatch, [Answer(429, "Too many requests", {"retry-after": "120"})] + [page("royalroad_best_rated.html")])
    with caplog.at_level(logging.WARNING, logger="ficary.search"):
        with pytest.raises(RuntimeError) as failed:
            search_royalroad("", list="Best Rated")
    assert str(failed.value) == (
        "Royal Road says it is getting too many requests from here (HTTP 429). "
        "Wait 2 minutes before searching again."
    )
    assert len(site.asked) == 1
    assert a_fresh_start == []
    assert [record.getMessage() for record in caplog.records] == [
        "Royal Road search: HTTP 429 for https://www.royalroad.com/fictions/best-rated (wait asked for: 2 minutes)",
    ]


@pytest.mark.parametrize(
    "retry_after, said",
    [
        ("1", "1 second"),
        ("30", "30 seconds"),
        ("89", "89 seconds"),
        # Rounded up, so the time said is never shorter than the time asked.
        ("90", "2 minutes"),
        ("121", "3 minutes"),
        ("7140", "119 minutes"),
        ("7200", "2 hours"),
        ("7201", "3 hours"),
        # No time named: no header, a wait of nothing, or what is no number of seconds (the header may hold a date).
        (None, "a few minutes"),
        ("0", "a few minutes"),
        ("-5", "a few minutes"),
        ("Wed, 21 Oct 2026 07:28:00 GMT", "a few minutes"),
        ("\N{SUPERSCRIPT TWO}", "a few minutes"),
    ],
)
def test_the_wait_a_429_asks_for_is_said_in_words(monkeypatch, retry_after, said):
    headers = {} if retry_after is None else {"retry-after": retry_after}
    serve(monkeypatch, [Answer(429, "", headers)])
    with pytest.raises(RuntimeError) as failed:
        search_royalroad("dungeon")
    assert str(failed.value).endswith(f"Wait {said} before searching again.")


def test_told_to_slow_down_is_not_taken_for_the_check_however_it_is_dressed(monkeypatch):
    """Cloudflare can make its check the answer to too many requests. The 429 is what counts."""
    site = serve(monkeypatch, [Answer(429, CHALLENGE_PAGE, {"cf-mitigated": "challenge"}), page("royalroad_best_rated.html")])
    with pytest.raises(RuntimeError) as failed:
        search_royalroad("", list="Best Rated")
    assert "HTTP 429" in str(failed.value)
    assert len(site.asked) == 1


def test_a_later_page_told_to_slow_down_ends_there_and_keeps_no_connection(monkeypatch):
    site = serve(monkeypatch, [page("royalroad_best_rated.html"), Answer(429, "", {"retry-after": "30"}), page("royalroad_best_rated_page_2.html")])
    with pytest.raises(RuntimeError) as failed:
        fetch_until_limit(search_royalroad, "", limit=6, list="Best Rated")
    assert "Wait 30 seconds before searching again." in str(failed.value)
    assert len(site.asked) == 2
    assert len(site.connections) == 1
    assert getattr(search._rr_this_thread, "session", None) is None


def test_a_page_the_site_does_not_have_is_not_asked_for_again(monkeypatch, a_fresh_start):
    site = serve(monkeypatch, [Answer(404, "Not found")])
    with pytest.raises(RuntimeError) as failed:
        search_royalroad("", list="Best Rated")
    assert "HTTP 404" in str(failed.value)
    assert len(site.asked) == 1
    assert a_fresh_start == []


def test_the_pages_of_one_search_share_the_connection_that_got_through(monkeypatch):
    """Each page used to open a connection of its own, and each new connection is another chance of a challenge."""
    site = serve(monkeypatch, [
        challenge(), page("royalroad_best_rated.html"), page("royalroad_best_rated_page_2.html"),
    ])
    rows, next_page = fetch_until_limit(search_royalroad, "", limit=6, list="Best Rated")
    assert len(rows) == 6
    assert next_page == 3
    assert len(site.connections) == 2
    assert site.connections[1].asked == [
        "https://www.royalroad.com/fictions/best-rated",
        "https://www.royalroad.com/fictions/best-rated?page=2",
    ]


def test_a_kept_connection_that_gets_challenged_is_dropped_for_a_new_one(monkeypatch):
    site = serve(monkeypatch, [
        page("royalroad_best_rated.html"), challenge(), page("royalroad_best_rated_page_2.html"),
    ])
    rows, _next_page = fetch_until_limit(search_royalroad, "", limit=6, list="Best Rated")
    assert len(rows) == 6
    assert len(site.connections) == 2
    assert len(site.connections[0].asked) == 2
    assert site.connections[1].asked == ["https://www.royalroad.com/fictions/best-rated?page=2"]


def test_a_later_page_challenged_on_every_try_waits_before_each_new_connection(monkeypatch, a_fresh_start):
    """The kept connection is a sixth try, and the last two tries used to run back to back with no wait between them."""
    site = serve(monkeypatch, [page("royalroad_best_rated.html")] + [challenge() for _try in range(6)])
    with pytest.raises(RuntimeError) as failed:
        fetch_until_limit(search_royalroad, "", limit=6, list="Best Rated")
    assert "turned the search away 6 times running" in str(failed.value)
    assert len(site.connections) == 6
    assert a_fresh_start == [0.5, 0.5, 1.0, 2.0, 3.0]


def test_another_search_running_at_the_same_time_has_its_own_connection(monkeypatch):
    """The search form runs each search on a thread of its own, and a curl_cffi session is not for sharing between threads."""
    site = serve(monkeypatch, [page("royalroad_best_rated.html"), page("royalroad_trending.html")])
    search_royalroad("", list="Best Rated")
    other = threading.Thread(target=search_royalroad, args=("",), kwargs={"list": "Trending"})
    other.start()
    other.join()
    assert len(site.connections) == 2


def test_the_browser_that_got_through_goes_first_next_time(monkeypatch):
    site = serve(monkeypatch, [challenge(), page("royalroad_best_rated.html"), page("royalroad_trending.html")])
    search_royalroad("", list="Best Rated")
    # The next search, as the form runs it: on another thread, so with no connection kept.
    other = threading.Thread(target=search_royalroad, args=("",), kwargs={"list": "Trending"})
    other.start()
    other.join()
    assert site.browsers == ["chrome146", "safari", "safari"]
    assert search._rr_browsers_to_try() == ["safari", "chrome146", "safari", "chrome146", "chrome"]


def test_every_refusal_is_written_to_the_log(monkeypatch, caplog):
    """The search form's own messages never reach the log file, so a search that failed on someone's machine left nothing to go on."""
    serve(monkeypatch, [challenge(), page("royalroad_best_rated.html")])
    with caplog.at_level(logging.DEBUG, logger="ficary.search"):
        search_royalroad("", list="Best Rated")
    lines = [(record.levelname, record.getMessage()) for record in caplog.records]
    assert lines == [
        # The address of every search is kept for the Debug level, which goes to the log file only: anything at Info or above is shown in the status pane as well.
        ("DEBUG", "Royal Road search: https://www.royalroad.com/fictions/best-rated"),
        (
            "WARNING",
            "Royal Road search: a Cloudflare challenge (HTTP 403) on try 1 of 5, as chrome146, "
            "for https://www.royalroad.com/fictions/best-rated",
        ),
        ("INFO", "Royal Road search: got through on try 2, as safari."),
    ]


# ── The rows a search hands back ──────────────────────────────────


def test_a_list_of_one_page_says_there_is_no_more(monkeypatch):
    """So Load More is switched off instead of adding the same stories again."""
    serve(monkeypatch, [page("royalroad_trending.html")])
    rows = search_royalroad("", list="Trending")
    assert isinstance(rows, SearchPage)
    assert rows.exhausted is True
    assert len(rows) == 3


def test_a_list_with_more_pages_says_so(monkeypatch):
    serve(monkeypatch, [page("royalroad_best_rated.html")])
    assert search_royalroad("", list="Best Rated").exhausted is False


def test_the_complete_list_is_read_as_the_complete_list(monkeypatch):
    serve(monkeypatch, [page("royalroad_complete_list.html")])
    rows = search_royalroad("", list="complete")
    assert {row["status"] for row in rows} == {"Complete"}


def test_a_title_search_with_a_list_named_is_not_read_as_that_list(monkeypatch):
    """A title wins over a list, so the page that comes back is the search's, labels and all."""
    serve(monkeypatch, [page("royalroad_complete_list.html")])
    rows = search_royalroad("learning", list="complete")
    assert {row["status"] for row in rows} == {"In-Progress"}


STUBBED_LISTING = """
<div class="fiction-list-item">
  <h2 class="fiction-title"><a href="/fiction/1/one">One</a></h2>
  <span class="label">Original</span><span class="label">STUB</span>
</div>
<div class="fiction-list-item">
  <h2 class="fiction-title"><a href="/fiction/2/two">Two</a></h2>
  <span class="label">Original</span><span class="label">STUB</span>
</div>
<div class="fiction-list-item">
  <h2 class="fiction-title"><a href="/fiction/3/three">Three</a></h2>
  <span class="label">Original</span><span class="label">STUB</span>
</div>
"""
STORY_PAGE = '<html><body><span class="label">Original</span><span class="label">COMPLETED</span></body></html>'


def test_stubbed_stories_get_their_status_over_the_same_connection(monkeypatch):
    site = serve(monkeypatch, [Answer(200, STUBBED_LISTING), Answer(200, STORY_PAGE), Answer(200, STORY_PAGE), Answer(200, STORY_PAGE)])
    rows = search_royalroad("stub")
    assert [row["status"] for row in rows] == ["Complete (Stubbed)"] * 3
    assert len(site.connections) == 1
    assert len(site.asked) == 4


def test_the_status_lookups_stop_at_the_first_one_the_site_refuses(monkeypatch, a_fresh_start, caplog):
    """They are a nicety. The listing has arrived, so it is shown, and nothing waits or reconnects for them."""
    site = serve(monkeypatch, [Answer(200, STUBBED_LISTING), Answer(200, STORY_PAGE), challenge()])
    with caplog.at_level(logging.INFO, logger="ficary.search"):
        rows = search_royalroad("stub")
    assert [row["status"] for row in rows] == ["Complete (Stubbed)", "Stubbed", "Stubbed"]
    assert not any("_stubbed_unknown" in row for row in rows)
    # The third story's page was never asked for.
    assert len(site.asked) == 3
    assert len(site.connections) == 1
    assert a_fresh_start == []
    assert "Royal Road search: 2 stubbed stories left as Stubbed, the site having stopped answering for their own pages." in [
        record.getMessage() for record in caplog.records
    ]


# The same three stubbed stories on a page that is not the last: the row of page numbers under them offers a second.
STUBBED_LISTING_WITH_A_PAGE_AFTER_IT = STUBBED_LISTING + (
    '<ul class="pagination"><li class="page-active"><a data-page="1" href="/fictions/search?title=stub&amp;page=1">1</a></li>'
    '<li><a data-page="2" href="/fictions/search?title=stub&amp;page=2">2</a></li></ul>'
)


@pytest.mark.parametrize(
    "told_to_slow_down, wait_in_the_log",
    [
        pytest.param(Answer(429, "Too many requests", {"retry-after": "120"}), "2 minutes", id="plainly"),
        # Cloudflare can make its check the answer to too many requests. The 429 is what counts.
        pytest.param(Answer(429, CHALLENGE_PAGE, {"cf-mitigated": "challenge"}), "none named", id="dressed as the check"),
    ],
)
def test_told_to_slow_down_on_a_storys_own_page_nothing_more_is_asked_for(monkeypatch, a_fresh_start, caplog, told_to_slow_down, wait_in_the_log):
    """The stories' own pages stopped being asked for, and then the next page of results was asked for straight away: one more request of a site that had just said it was getting too many, and a refusal of that one threw away the results already got."""
    site = serve(monkeypatch, [
        Answer(200, STUBBED_LISTING_WITH_A_PAGE_AFTER_IT), Answer(200, STORY_PAGE), told_to_slow_down, page("royalroad_best_rated_page_2.html"),
    ])
    with caplog.at_level(logging.WARNING, logger="ficary.search"):
        rows, next_page = fetch_until_limit(search_royalroad, "stub", limit=6)
    # The page of results and the first two stories' own pages. Not the third story's, and not the second page of results.
    assert [url for _browser, url in site.asked] == [
        "https://www.royalroad.com/fictions/search?title=stub",
        "https://www.royalroad.com/fiction/1/one",
        "https://www.royalroad.com/fiction/2/two",
    ]
    # What had come is kept, and the second page is still there to be asked for later.
    assert [row["status"] for row in rows] == ["Complete (Stubbed)", "Stubbed", "Stubbed"]
    assert next_page == 2
    assert not rows.exhausted
    assert a_fresh_start == []
    assert [record.getMessage() for record in caplog.records] == [
        f"Royal Road search: HTTP 429 for https://www.royalroad.com/fiction/2/two (wait asked for: {wait_in_the_log})",
    ]


@pytest.mark.parametrize(
    "refused",
    [
        pytest.param(challenge(), id="the check"),
        pytest.param(Answer(403, TURNED_AWAY), id="turned away"),
        pytest.param(OSError("Connection timed out"), id="no answer"),
    ],
)
def test_a_storys_own_page_refused_any_other_way_leaves_the_next_page_to_be_asked_for(monkeypatch, refused):
    """Only being told to slow down ends the asking. Any other refusal of a story's own page ends those lookups, and the results go on."""
    site = serve(monkeypatch, [
        Answer(200, STUBBED_LISTING_WITH_A_PAGE_AFTER_IT), Answer(200, STORY_PAGE), refused, page("royalroad_best_rated_page_2.html"),
    ])
    rows, next_page = fetch_until_limit(search_royalroad, "stub", limit=6)
    assert [row["status"] for row in rows[:3]] == ["Complete (Stubbed)", "Stubbed", "Stubbed"]
    assert len(rows) == 6
    assert next_page == 3
    assert [url for _browser, url in site.asked][-1] == "https://www.royalroad.com/fictions/search?title=stub&page=2"


@pytest.mark.parametrize(
    "label_on_the_last_storys_page, status",
    [
        ("COMPLETED", "Complete (Stubbed)"),
        ("ONGOING", "In-Progress (Stubbed)"),
        ("HIATUS", "Hiatus (Stubbed)"),
        # A page that says nothing of whether the story is finished.
        ("STUB", "Stubbed"),
    ],
)
def test_stories_whose_own_pages_all_came_leave_the_next_page_to_be_asked_for(monkeypatch, label_on_the_last_storys_page, status):
    """Whatever a story's own page says, it is not that the site asked for a wait."""
    last_storys_page = Answer(200, STORY_PAGE.replace("COMPLETED", label_on_the_last_storys_page))
    site = serve(monkeypatch, [
        Answer(200, STUBBED_LISTING_WITH_A_PAGE_AFTER_IT), Answer(200, STORY_PAGE), Answer(200, STORY_PAGE), last_storys_page, page("royalroad_best_rated_page_2.html"),
    ])
    rows, next_page = fetch_until_limit(search_royalroad, "stub", limit=6)
    assert [row["status"] for row in rows[:3]] == ["Complete (Stubbed)", "Complete (Stubbed)", status]
    assert len(rows) == 6
    assert next_page == 3
    assert len(site.asked) == 5


@pytest.mark.parametrize("rows_on_the_page", [1, 0])
def test_a_page_that_says_the_site_asked_for_a_wait_is_the_last_one_asked_for(rows_on_the_page):
    """The other half of the same rule, and for any site: a search that was told to wait while it put a page together says so on the page, and the pages after it are left for the next time more is asked for. A page with nothing on it says it as well as any."""
    asked_for = []

    def search_fn(query, page=1):
        asked_for.append(page)
        rows = [{"url": f"https://example.org/{page}/{number}", "title": "A story"} for number in range(rows_on_the_page)]
        return SearchPage(rows, asked_to_wait=page == 2)

    rows, next_page = fetch_until_limit(search_fn, "anything", limit=10)
    assert asked_for == [1, 2]
    assert len(rows) == 2 * rows_on_the_page
    assert next_page == 3
    assert not rows.exhausted


def test_a_search_that_hands_back_plain_lists_is_paged_as_it_was():
    """Most sites' searches hand back a plain list, which says nothing of a wait."""
    asked_for = []

    def search_fn(query, page=1):
        asked_for.append(page)
        return [{"url": f"https://example.org/{page}", "title": "A story"}] if page < 3 else []

    rows, next_page = fetch_until_limit(search_fn, "anything", limit=10)
    assert asked_for == [1, 2, 3]
    assert len(rows) == 2
    assert next_page == 4
    assert rows.exhausted


def test_a_page_says_nothing_of_a_wait_unless_it_is_told_to():
    assert SearchPage([]).asked_to_wait is False
    assert SearchPage([], exhausted=True).asked_to_wait is False
    assert SearchPage([], asked_to_wait=True).asked_to_wait is True
    assert SearchPage([], asked_to_wait=True).exhausted is False


# ── The command line ──────────────────────────────────────────────


def run_the_command_line(monkeypatch, capsys, arguments):
    """What a Royal Road search from the command line prints, with its prompt answered q: what went to the screen, what went to the error stream, and the exit status."""
    from ficary import cli

    monkeypatch.setattr("builtins.input", lambda _prompt="": "q")
    # The fixtures hold three stories each, so three is all that is asked for: more would send it after page 2.
    args = cli._build_parser().parse_args(["--site", "royalroad", "--limit", "3"] + arguments)
    with pytest.raises(SystemExit) as stopped:
        cli._handle_search(args)
    captured = capsys.readouterr()
    return captured.out, captured.err, stopped.value.code


def test_the_command_line_says_what_a_list_will_not_use(monkeypatch, capsys):
    """It used to send the tags along, get the whole list back, and print it as if the tags had counted."""
    site = serve(monkeypatch, [page("royalroad_trending.html")])
    printed, _errors, status = run_the_command_line(
        monkeypatch, capsys, ["--rr-list", "trending", "--rr-genres", "Fantasy", "--rr-tags", "progression"],
    )
    assert site.asked == [("chrome146", "https://www.royalroad.com/fictions/trending?genre=fantasy")]
    assert "Royal Road's lists take a genre and nothing else, so these are not used: tags." in printed.splitlines()
    assert status == 0


def test_the_command_line_says_when_a_title_search_runs_instead_of_the_list(monkeypatch, capsys):
    """Its help used to say the opposite, that the query was ignored."""
    site = serve(monkeypatch, [page("royalroad_best_rated.html")])
    printed, _errors, _status = run_the_command_line(
        monkeypatch, capsys, ["--search", "chickens", "--rr-list", "rising stars"],
    )
    assert site.asked == [("chrome146", SEARCH + "title=chickens")]
    assert (
        "Royal Road's lists can't be searched by title, so this is a title search "
        "and the Rising Stars list is not used."
    ) in printed.splitlines()


def test_the_command_line_has_nothing_to_add_to_a_plain_search(monkeypatch, capsys):
    serve(monkeypatch, [page("royalroad_best_rated.html")])
    printed, _errors, _status = run_the_command_line(monkeypatch, capsys, ["--search", "learning"])
    assert printed.splitlines()[:3] == ["Searching royalroad.com for: learning", "", "   1. Mother of Learning"]


def test_the_command_line_prints_how_readers_rated_each_story(monkeypatch, capsys):
    serve(monkeypatch, [page("royalroad_best_rated.html")])
    printed, _errors, _status = run_the_command_line(monkeypatch, capsys, ["--rr-list", "best rated"])
    assert "Rated 4.83 stars" in printed
    assert "Rated ?" not in printed


def test_the_command_line_refuses_the_list_the_site_dropped_without_asking_for_it(monkeypatch, capsys):
    site = serve(monkeypatch, [])
    printed, errors, status = run_the_command_line(monkeypatch, capsys, ["--rr-list", "monthly popular"])
    assert errors.strip() == (
        "Error: Royal Road no longer has a monthly popular list. "
        "The nearest it has now is Popular This Week."
    )
    assert site.asked == []
    assert status == 1


def test_the_command_line_status_in_progress_reaches_the_site(monkeypatch, capsys):
    site = serve(monkeypatch, [page("royalroad_best_rated.html")])
    run_the_command_line(monkeypatch, capsys, ["--search", "learning", "--status", "in-progress"])
    assert site.asked == [("chrome146", SEARCH + "title=learning&status=ONGOING")]
