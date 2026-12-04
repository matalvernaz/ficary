"""Tests for the webnovel.com scraper.

No network: parsing methods run against saved fixtures, and the download
path is driven with ``_fetch`` / ``_api_get_content`` monkeypatched. The
fixtures mirror the live API shapes verified 2026-06-22.
"""

import json
from pathlib import Path

import pytest

from ficary.webnovel import (
    WebnovelLockedStoryError,
    WebnovelScraper,
    _LOCKED_NOTICE,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _load_json(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _load_text(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def meta_data():
    return _load_json("webnovel_meta.json")["data"]


@pytest.fixture(scope="session")
def free_info():
    return _load_json("webnovel_chapter_free.json")["data"]["chapterInfo"]


@pytest.fixture(scope="session")
def locked_info():
    return _load_json("webnovel_chapter_locked.json")["data"]["chapterInfo"]


@pytest.fixture(scope="session")
def catalog_html():
    return _load_text("webnovel_catalog.html")


def _scraper(**kwargs):
    """A network-free scraper instance (no disk cache)."""
    kwargs.setdefault("use_cache", False)
    return WebnovelScraper(**kwargs)


class TestURLParsing:
    def test_bare_numeric_id(self):
        assert WebnovelScraper.parse_story_id("7931338406001705") == 7931338406001705

    def test_book_url_with_slug(self):
        assert WebnovelScraper.parse_story_id(
            "https://www.webnovel.com/book/release-that-witch_7931338406001705"
        ) == 7931338406001705

    def test_book_url_without_slug(self):
        assert WebnovelScraper.parse_story_id(
            "https://www.webnovel.com/book/7931338406001705"
        ) == 7931338406001705

    def test_mobile_subdomain(self):
        assert WebnovelScraper.parse_story_id(
            "m.webnovel.com/book/7931338406001705"
        ) == 7931338406001705

    def test_scheme_optional(self):
        assert WebnovelScraper.parse_story_id(
            "webnovel.com/book/7931338406001705"
        ) == 7931338406001705

    def test_rejects_non_webnovel(self):
        with pytest.raises(ValueError):
            WebnovelScraper.parse_story_id("https://example.com/book/abc")


class TestMetadata:
    def test_build_metadata(self, meta_data):
        meta = WebnovelScraper._build_metadata(meta_data["bookInfo"])
        assert meta["title"] == "Release That Witch"
        assert meta["author"] == "Second Eye"
        assert "honorable prince" in meta["summary"]
        assert meta["extra"]["status"] == "Complete"
        assert meta["extra"]["genre"] == "Fantasy"
        assert meta["extra"]["num_chapters"] == 4
        assert meta["extra"]["cover_url"] == (
            "https://book-pic.webnovel.com/bookcover/7931338406001705"
        )

    def test_author_falls_back_to_items(self):
        meta = WebnovelScraper._build_metadata(
            {"bookName": "X", "authorItems": [{"name": "A"}, {"name": "B"}]}
        )
        assert meta["author"] == "A, B"

    def test_unknown_action_status_is_in_progress_default(self):
        # An unrecognised actionStatus must not be mislabelled "Complete".
        meta = WebnovelScraper._build_metadata(
            {"bookName": "X", "actionStatus": 999}
        )
        assert meta["extra"].get("status") is None


class TestCatalogParsing:
    def test_parses_all_chapters_in_order(self, catalog_html):
        chapters = WebnovelScraper._parse_catalog(catalog_html)
        assert [c["title"] for c in chapters] == [
            "Becoming a Prince", "The Castle", "Witches", "A Family Letter",
        ]

    def test_chapter_ids_extracted(self, catalog_html):
        chapters = WebnovelScraper._parse_catalog(catalog_html)
        assert chapters[0]["id"] == "21399558403711764"

    def test_lock_flag_from_svg_icon(self, catalog_html):
        chapters = WebnovelScraper._parse_catalog(catalog_html)
        assert [c["locked"] for c in chapters] == [False, False, False, True]


class TestChapterFormatting:
    def test_plain_text_wrapped_in_paragraph(self):
        assert WebnovelScraper._format_paragraph("Hello world.") == "<p>Hello world.</p>"

    def test_angle_brackets_escaped(self):
        out = WebnovelScraper._format_paragraph("a < b > c")
        assert "&lt;" in out and "&gt;" in out and "<p>" in out

    def test_anti_piracy_line_stripped(self):
        out = WebnovelScraper._format_paragraph(
            "Find authorized novels in Webnovel, better experience, please click for visiting."
        )
        assert out == ""

    def test_chapter_html_joins_paragraphs(self, free_info):
        html = WebnovelScraper._chapter_html(free_info)
        assert html.count("<p>") == 2  # 2 real paragraphs; piracy line stripped
        assert "Cheng Yan felt" in html
        assert "Find authorized novels" not in html


class TestLockDetection:
    def test_free_chapter_returns_real_html(self, free_info):
        s = _scraper()
        s._api_get_content = lambda book_id, cid: {"chapterInfo": free_info}
        html, locked = s._fetch_chapter(7931338406001705, "21399558403711764")
        assert not locked
        assert "Cheng Yan felt" in html

    def test_locked_chapter_returns_stub(self, locked_info):
        s = _scraper()
        s._api_get_content = lambda book_id, cid: {"chapterInfo": locked_info}
        html, locked = s._fetch_chapter(7931338406001705, "21417334739406411")
        assert locked
        assert html == _LOCKED_NOTICE
        # The teaser body must NOT leak into the chapter.
        assert "firewood burned" not in html


class TestCookieSeeding:
    def test_parse_cookie_header(self):
        pairs = WebnovelScraper._parse_cookie_header("userId=42; ticket=abc;  empty ")
        assert pairs == [("userId", "42"), ("ticket", "abc")]

    def test_no_cookie_means_no_auth(self):
        s = _scraper()
        assert s._auth_cookies == []

    def test_cookies_seeded_into_session(self):
        s = _scraper(session_cookie="userId=42; ticket=abc")
        names = {c.name: c.value for c in s.session.cookies.jar}
        assert names.get("userId") == "42"
        assert names.get("ticket") == "abc"

    def test_new_session_reseeds_cookies(self):
        s = _scraper(session_cookie="userId=42")
        worker = s._new_session()
        assert any(c.name == "userId" for c in worker.cookies.jar)


class _DownloadHarness:
    """Drive download() offline by faking the two network surfaces."""

    def __init__(self, scraper, catalog_html, meta_data, free_info, locked_info):
        self.scraper = scraper
        self.api_calls = []
        scraper._fetch = self._fetch
        scraper._api_get_content = self._api
        self._catalog = catalog_html
        self._meta = meta_data
        self._free = free_info
        self._locked = locked_info
        # The catalog marks "21417334739406411" locked.
        self._locked_cid = "21417334739406411"

    def _fetch(self, url):
        if url.endswith("/catalog"):
            return self._catalog
        raise AssertionError(f"unexpected _fetch: {url}")

    def _api(self, book_id, chapter_id):
        self.api_calls.append(chapter_id)
        if chapter_id == 0:
            return self._meta
        info = self._locked if str(chapter_id) == self._locked_cid else self._free
        return {"chapterInfo": info}


class TestDownloadOffline:
    def test_logged_out_stubs_locked_without_api_call(
        self, catalog_html, meta_data, free_info, locked_info,
    ):
        s = _scraper()
        h = _DownloadHarness(s, catalog_html, meta_data, free_info, locked_info)
        story = s.download("https://www.webnovel.com/book/7931338406001705")

        assert story.title == "Release That Witch"
        assert len(story.chapters) == 4
        assert story.chapters[3].html == _LOCKED_NOTICE
        assert "Cheng Yan felt" in story.chapters[0].html
        # Logged out: the locked chapter must be stubbed WITHOUT a request.
        assert "21417334739406411" not in [str(c) for c in h.api_calls]
        # Metadata (chapterId 0) + 3 free chapters were fetched.
        assert h.api_calls.count(0) == 1

    def test_authed_attempts_locked_chapter(
        self, catalog_html, meta_data, free_info, locked_info,
    ):
        s = _scraper(session_cookie="userId=42")
        h = _DownloadHarness(s, catalog_html, meta_data, free_info, locked_info)
        story = s.download("https://www.webnovel.com/book/7931338406001705")

        # Logged in: it DOES request the catalog-locked chapter (the account
        # might have unlocked it); here the fixture says isAuth=0 so it's
        # still stubbed.
        assert "21417334739406411" in [str(c) for c in h.api_calls]
        assert story.chapters[3].html == _LOCKED_NOTICE

    def test_all_locked_raises(
        self, catalog_html, meta_data, free_info, locked_info,
    ):
        s = _scraper()
        h = _DownloadHarness(s, catalog_html, meta_data, free_info, locked_info)
        with pytest.raises(WebnovelLockedStoryError) as exc:
            # skip the 3 free chapters; only the locked chapter 4 remains.
            s.download(
                "https://www.webnovel.com/book/7931338406001705",
                skip_chapters=3,
            )
        assert "--webnovel-cookie" in str(exc.value)


# ── Signed in or not, and when to stop asking about locked chapters ──
#
# A saved cookie made every library update ask webnovel.com about each of
# Shadow Slave's 3,190 paid chapters, one at a time, for 45 minutes, before
# failing as paywalled (Matt's log, 2026-12-02 and 12-03). These pin what
# stops that: a signed-in account stops being asked after a run of locked
# answers. A page drawn for a signed-out visitor although a cookie is
# saved, as when the sign-in has run out, changes only what is said: a
# page drawn for a signed-in account hasn't been seen, so taking every
# page for signed out must never stop chapters the account bought.

from ficary.webnovel import LOCKED_ANSWERS_BEFORE_GIVING_UP  # noqa: E402

_SIGNED_OUT_BLOCK = (
    '<script>g_data=g_data||{},g_data.login={},g_data.login.statusCode="-1",'
    'g_data.login.user= {"avatar":"","nickName":"","guid":0,"status":-1,'
    '"role":0,"userId":0}</script>'
)
# Made up to the signed-out block's shape: a page drawn for a signed-in
# account hasn't been seen.
_SIGNED_IN_BLOCK = (
    '<script>g_data=g_data||{},g_data.login={},g_data.login.statusCode="0",'
    'g_data.login.user= {"avatar":"","nickName":"Reader","guid":4012345678,'
    '"status":1,"role":0,"userId":4012345678}</script>'
)


def _catalog(free: int, locked: int, login_block: str = "") -> str:
    """A catalog page with ``free`` chapters and then ``locked`` ones, chapter ids 1 upwards, drawn the way webnovel.com draws them."""
    items = []
    for number in range(1, free + locked + 1):
        lock = '<svg class="_icon"><use xlink:href="#i-lock"></use></svg>' if number > free else ""
        items.append(
            f'<li data-report-cid="{number}"><a href="/book/1/{number}/c" '
            f'title="Chapter {number}">Chapter {number}{lock}</a></li>'
        )
    return (
        '<div class="j_catalog_list"><div class="volume-item"><h4>Volume 1</h4><ol>'
        + "".join(items)
        + "</ol></div></div>"
        + login_block
    )


class _Book:
    """A book whose catalog is ``_catalog(...)``, and whose API answers readable for the chapter ids in ``readable`` and locked for every other."""

    def __init__(self, scraper, catalog, meta_data, free_info, locked_info, readable=()):
        self.asked = []
        self._catalog = catalog
        self._meta = meta_data
        self._free = free_info
        self._locked = locked_info
        self._readable = {str(number) for number in readable}
        scraper._fetch = self._fetch
        scraper._api_get_content = self._api
        # No pause between requests: the pacing isn't what's tested.
        scraper._delay = lambda: None

    def _fetch(self, url):
        if url.endswith("/catalog"):
            return self._catalog
        raise AssertionError(f"unexpected _fetch: {url}")

    def _api(self, book_id, chapter_id):
        if chapter_id == 0:
            return self._meta
        self.asked.append(int(chapter_id))
        info = self._free if str(chapter_id) in self._readable else self._locked
        return {"chapterInfo": info}


class TestSignedIn:
    def test_signed_out_page(self):
        assert WebnovelScraper._page_says_signed_in(_SIGNED_OUT_BLOCK) is False

    def test_signed_in_page(self):
        assert WebnovelScraper._page_says_signed_in(_SIGNED_IN_BLOCK) is True

    def test_page_without_the_block_does_not_say(self, catalog_html):
        assert WebnovelScraper._page_says_signed_in(catalog_html) is None
        assert WebnovelScraper._page_says_signed_in("") is None

    def test_broken_block_does_not_say(self):
        assert WebnovelScraper._page_says_signed_in("g_data.login.user= {not json") is None

    def test_block_without_ids_does_not_say(self):
        assert WebnovelScraper._page_says_signed_in('g_data.login.user= {"nickName":"x"}') is None

    def test_id_as_text(self):
        assert WebnovelScraper._page_says_signed_in('g_data.login.user= {"userId":"42"}') is True

    def test_true_is_not_an_id(self):
        assert WebnovelScraper._page_says_signed_in('g_data.login.user= {"guid":true}') is None

    def test_the_real_signed_out_catalog_page_shape(self):
        # Cut from the Shadow Slave catalog page as webnovel.com drew it
        # for a signed-out visitor on 2026-12-04, nested in its script.
        page = (
            '<script nonce="d2Vibm92ZWw=">g_data=g_data||{},g_data.login={},'
            'g_data.login.statusCode="-1",g_data.login.user= {"avatar":"",'
            '"nickName":"","userName":"","authorName":"","penName":"","guid":0,'
            '"status":-1,"role":0,"gender":0,"SS":0,"expiringTime":0,"email":"",'
            '"membershipClaimStatus":false,"membershipType":0,"userId":0}</script>'
        )
        assert WebnovelScraper._page_says_signed_in(page) is False


class TestStopAskingAboutLockedChapters:
    def test_signed_in_account_with_nothing_bought_is_asked_about_ten(
        self, meta_data, free_info, locked_info,
    ):
        s = _scraper(session_cookie="userId=42")
        book = _Book(s, _catalog(3, 60, _SIGNED_IN_BLOCK), meta_data, free_info, locked_info)
        with pytest.raises(WebnovelLockedStoryError) as exc:
            s.download("https://www.webnovel.com/book/1", skip_chapters=3)
        assert book.asked == list(range(4, 4 + LOCKED_ANSWERS_BEFORE_GIVING_UP))
        message = str(exc.value)
        assert "All 60 requested chapters" in message
        assert f"none of the first {LOCKED_ANSWERS_BEFORE_GIVING_UP}" in message
        # Signed in already: being told to supply a cookie is no help.
        assert "Supply" not in message
        assert "--webnovel-cookie" not in message

    def test_bought_chapters_then_a_locked_run(
        self, meta_data, free_info, locked_info,
    ):
        s = _scraper(session_cookie="userId=42")
        bought = range(4, 16)
        book = _Book(s, _catalog(3, 60, _SIGNED_IN_BLOCK), meta_data, free_info, locked_info, readable=bought)
        story = s.download("https://www.webnovel.com/book/1", skip_chapters=3)
        last_asked = 15 + LOCKED_ANSWERS_BEFORE_GIVING_UP
        assert book.asked == list(range(4, last_asked + 1))
        assert len(story.chapters) == 60
        readable = [chapter.number for chapter in story.chapters if chapter.html != _LOCKED_NOTICE]
        assert readable == list(bought)
        assert all(chapter.html == _LOCKED_NOTICE for chapter in story.chapters if chapter.number > 15)

    def test_a_short_locked_gap_does_not_stop_the_asking(
        self, meta_data, free_info, locked_info,
    ):
        s = _scraper(session_cookie="userId=42")
        gap = LOCKED_ANSWERS_BEFORE_GIVING_UP - 1
        # Bought 4 to 6, then a gap one short of the limit, then 3 more.
        after_gap = range(7 + gap, 10 + gap)
        bought = [*range(4, 7), *after_gap]
        book = _Book(s, _catalog(3, 60, _SIGNED_IN_BLOCK), meta_data, free_info, locked_info, readable=bought)
        story = s.download("https://www.webnovel.com/book/1", skip_chapters=3)
        readable = [chapter.number for chapter in story.chapters if chapter.html != _LOCKED_NOTICE]
        assert readable == bought
        # After the last bought chapter, ten more were asked about, then no more.
        assert book.asked[-1] == after_gap[-1] + LOCKED_ANSWERS_BEFORE_GIVING_UP

    def test_page_that_does_not_say_is_treated_as_signed_in(
        self, meta_data, free_info, locked_info,
    ):
        s = _scraper(session_cookie="userId=42")
        book = _Book(s, _catalog(3, 30), meta_data, free_info, locked_info, readable=[4])
        story = s.download("https://www.webnovel.com/book/1", skip_chapters=3)
        assert book.asked[0] == 4
        assert story.chapters[0].html != _LOCKED_NOTICE
        assert len(book.asked) == 1 + LOCKED_ANSWERS_BEFORE_GIVING_UP

    def test_a_page_that_does_not_say_is_not_taken_for_signed_out(
        self, meta_data, free_info, locked_info,
    ):
        """The page may stop carrying the block, or change its shape: that says nothing about the sign-in."""
        s = _scraper(session_cookie="userId=42")
        _Book(s, _catalog(3, 60), meta_data, free_info, locked_info)
        with pytest.raises(WebnovelLockedStoryError) as exc:
            s.download("https://www.webnovel.com/book/1", skip_chapters=3)
        message = str(exc.value)
        assert "may have run out" not in message
        assert f"none of the first {LOCKED_ANSWERS_BEFORE_GIVING_UP}" in message

    def test_a_page_drawn_for_someone_signed_out_still_has_locked_chapters_asked_about(
        self, meta_data, free_info, locked_info,
    ):
        """Asked about up to the limit, as for any sign-in, and the error says the sign-in may have run out and how to save it again."""
        s = _scraper(session_cookie="userId=42")
        book = _Book(s, _catalog(3, 60, _SIGNED_OUT_BLOCK), meta_data, free_info, locked_info)
        with pytest.raises(WebnovelLockedStoryError) as exc:
            s.download("https://www.webnovel.com/book/1", skip_chapters=3)
        assert book.asked == list(range(4, 4 + LOCKED_ANSWERS_BEFORE_GIVING_UP))
        message = str(exc.value)
        assert "may have run out" in message
        assert "Preferences" in message

    def test_a_page_that_says_signed_out_does_not_stop_a_sign_in_that_works(
        self, meta_data, free_info, locked_info, caplog,
    ):
        """If the page's word is wrong for a signed-in account, the account's chapters still come, and nothing says the sign-in has run out."""
        s = _scraper(session_cookie="userId=42")
        bought = range(4, 9)
        book = _Book(s, _catalog(3, 30, _SIGNED_OUT_BLOCK), meta_data, free_info, locked_info, readable=bought)
        with caplog.at_level("WARNING", logger="ficary.webnovel"):
            story = s.download("https://www.webnovel.com/book/1", skip_chapters=3)
        readable = [chapter.number for chapter in story.chapters if chapter.html != _LOCKED_NOTICE]
        assert readable == list(bought)
        assert book.asked == list(range(4, 9 + LOCKED_ANSWERS_BEFORE_GIVING_UP))
        assert "may have run out" not in caplog.text

    def test_a_sign_in_that_may_have_run_out_is_logged_when_free_chapters_came(
        self, meta_data, free_info, locked_info, caplog,
    ):
        """No error to say it in when a free chapter came, so the log says it."""
        s = _scraper(session_cookie="userId=42")
        book = _Book(s, _catalog(3, 30, _SIGNED_OUT_BLOCK), meta_data, free_info, locked_info, readable=[3])
        with caplog.at_level("WARNING", logger="ficary.webnovel"):
            story = s.download("https://www.webnovel.com/book/1", skip_chapters=2)
        assert story.chapters[0].html != _LOCKED_NOTICE
        assert "may have run out" in caplog.text

    def test_free_chapters_are_still_fetched_after_asking_stops(
        self, meta_data, free_info, locked_info,
    ):
        # A free chapter (no lock in the catalog) past the point where
        # asking stopped is still fetched: it's free, not a guess.
        s = _scraper(session_cookie="userId=42")
        catalog = _catalog(3, 30, _SIGNED_IN_BLOCK).replace(
            'title="Chapter 25">Chapter 25<svg class="_icon"><use xlink:href="#i-lock"></use></svg>',
            'title="Chapter 25">Chapter 25',
        )
        book = _Book(s, catalog, meta_data, free_info, locked_info, readable=[25])
        story = s.download("https://www.webnovel.com/book/1", skip_chapters=3)
        assert 25 in book.asked
        assert story.chapters[25 - 4].html != _LOCKED_NOTICE

    def test_logged_out_message_unchanged(
        self, meta_data, free_info, locked_info,
    ):
        s = _scraper()
        book = _Book(s, _catalog(3, 60, _SIGNED_OUT_BLOCK), meta_data, free_info, locked_info)
        with pytest.raises(WebnovelLockedStoryError) as exc:
            s.download("https://www.webnovel.com/book/1", skip_chapters=3)
        assert book.asked == []
        assert "--webnovel-cookie" in str(exc.value)
