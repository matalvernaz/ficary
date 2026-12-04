"""Webnovel (webnovel.com) scraper.

webnovel.com — Cloudary / China Literature's English web-novel platform —
serves chapter text through a JSON API rather than in page HTML:

* ``go/pcm/chapter/getContent?bookId=<id>&chapterId=0&...`` — book metadata
  (``data.bookInfo``).
* ``go/pcm/chapter/getContent?bookId=<id>&chapterId=<cid>&...`` — one
  chapter (``data.chapterInfo`` with a ``contents`` paragraph list and an
  ``isAuth`` flag).
* ``book/<id>/catalog`` — an HTML page; the only place the full ordered
  chapter list (with chapter ids) is exposed.

Every API call needs a ``_csrfToken`` query parameter whose value the
server hands out as a cookie on any page load, so we prime it once.

Lock / paywall model
    ``chapterInfo.isAuth`` is the authoritative readable flag: ``1`` means
    the current session may read the chapter, ``0`` means it's locked
    behind coins / fast-pass. A locked chapter STILL returns a few teaser
    paragraphs in ``contents``, so content-presence is NOT a reliable lock
    test — we key off ``isAuth`` only. Logged out, only free chapters are
    ``isAuth==1``; with a logged-in session cookie, chapters the account
    has unlocked also come back ``isAuth==1``. We never spend coins — a
    locked chapter degrades to a placeholder stub, the same way the
    Wattpad scraper handles Paid-Stories parts.

Request shapes were cross-checked against lightnovel-crawler's
``sources/en/w/webnovel.py`` (github.com/lncrawl/lightnovel-crawler) and
verified live 2026-06-22. These endpoints are undocumented and drift, so
the fixture-backed tests pin the response shape this parser expects.
"""

import json
import logging
import re
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from .models import Chapter, Story, chapter_in_spec
from .scraper import BaseScraper, CookieAuthMixin, StoryNotFoundError

logger = logging.getLogger(__name__)

WN_BASE = "https://www.webnovel.com"
WN_CONTENT_API = f"{WN_BASE}/go/pcm/chapter/getContent"

# Constant query params the content API expects. encryptType=3 selects the
# plaintext response variant (no client-side decryption); _fsae=0 is the
# anti-bot telemetry flag the web client always sends as 0. Cross-checked
# against lightnovel-crawler; verified live 2026-06-22.
_API_ENCRYPT_TYPE = 3
_API_FSAE = 0

# webnovel.com/book/<id> or /book/<slug>_<id>; the numeric tail is the
# bookId in both shapes.
_WN_BOOK_RE = re.compile(r"webnovel\.com/book/(?:[^/?#]*_)?(\d+)", re.I)

# bookInfo.actionStatus → human status. 50 == finished (verified on a
# completed title); 30 == still updating. Unknown values fall through to
# the universal "In-Progress" default rather than guess "Complete".
_ACTION_STATUS = {30: "In-Progress", 50: "Complete"}

# chapterInfo.isAuth value that means the current session may read the body.
_AUTH_READABLE = 1

LOCKED_ANSWERS_BEFORE_GIVING_UP = 10
"""How many locked chapters in a row a signed-in download asks the site about before it stops asking.

Signed in, a chapter the catalog shows locked may still be readable, since the account may have bought it, so it is asked about. Accounts buy chapters in reading order, so a run of locked answers means the account's bought chapters have ended, and every later locked chapter is stubbed without a request. Asking about all of them cost 45 minutes on every library update for a book 3,190 paid chapters ahead (Shadow Slave, Matt's log, 2026-12-02 and 12-03), at about 0.85 seconds a chapter, to learn that none were readable. The cost of stopping: a chapter bought out of order, past ten unbought ones, is stubbed like the rest."""

_SIGNED_IN_USER_RE = re.compile(r"g_data\.login\.user\s*=\s*")
"""Where a webnovel.com page says who is signed in. Every page carries ``g_data.login.user= {...}`` in a script; signed out, its ``guid`` and ``userId`` are 0 (the catalog page, seen 2026-12-04)."""

_LOCKED_NOTICE = (
    '<p class="webnovel-locked-notice"><em>'
    "This chapter is locked behind webnovel.com's coins / fast-pass "
    "paywall and was not downloaded. Unlock it in a logged-in browser "
    "and supply that session cookie to fetch it."
    "</em></p>"
)

_WS_RE = re.compile(r"\s+")


def is_locked_stub(html: str) -> bool:
    """True when a chapter body IS the locked-placeholder stub (whole-body
    comparison, not substring — a real chapter that merely quotes the
    notice text must not be mistaken for a stub). Update flows use this to
    refetch stub ordinals once the user has unlocked them; without it the
    stub merges into the export, counts as an existing chapter, and is
    never fetched again."""
    if "webnovel-locked-notice" not in html:
        return False
    return _WS_RE.sub(" ", html).strip() == _WS_RE.sub(" ", _LOCKED_NOTICE).strip()

# webnovel injects an anti-piracy boilerplate into some chapter bodies:
# a "Find authorized novels in Webnovel … for visiting." sentence and/or a
# ``<pirate>…</pirate>`` wrapper. Strip both — the Royal Road scraper does
# the equivalent for its injected anti-theft paragraphs.
_PIRATE_RE = re.compile(
    r"<pirate>.*?</pirate>"
    r"|Find authorized novels in Webnovel.*?for visiting\.",
    re.I | re.S,
)


class WebnovelLockedStoryError(Exception):
    """Raised when every requested chapter is behind the paywall."""


class WebnovelScraper(CookieAuthMixin, BaseScraper):
    """Scraper for webnovel.com books.

    Optional ``session_cookie`` (a logged-in browser ``Cookie:`` header,
    handled by :class:`CookieAuthMixin`) unlocks chapters the account has
    purchased; without it only free chapters read.
    """

    site_name = "webnovel"
    _auth_cookie_domain = ".webnovel.com"

    def __init__(self, session_cookie: str = "", **kwargs):
        # New site: stay polite and serial until parallel fetches are
        # confirmed not to trip webnovel's bot protection.
        kwargs.setdefault("delay_floor", 0.5)
        kwargs.setdefault("delay_start", 0.5)
        kwargs.setdefault("concurrency", 1)
        super().__init__(session_cookie=session_cookie, **kwargs)
        self._csrf_token = ""
        self._csrf_primed = False

    # ── URL parsing ───────────────────────────────────────────────

    @staticmethod
    def parse_story_id(url_or_id):
        text = str(url_or_id).strip()
        if text.isdigit():
            return int(text)
        match = _WN_BOOK_RE.search(text)
        if match:
            return int(match.group(1))
        raise ValueError(
            f"Cannot parse webnovel book ID from: {url_or_id!r}\n"
            "Expected https://www.webnovel.com/book/<id> "
            "(or /book/<slug>_<id>) or a bare numeric ID."
        )

    # ── CSRF + API ────────────────────────────────────────────────

    def _csrf_cookie(self) -> str:
        for cookie in list(self._session().cookies.jar):
            if cookie.name == "_csrfToken":
                return cookie.value or ""
        return ""

    def _ensure_csrf(self) -> str:
        """Return the ``_csrfToken``, priming it once by loading a webnovel
        page so the server sets the cookie. Re-primable: callers clear
        ``_csrf_primed`` to force a refresh after a token rejection."""
        if self._csrf_primed and self._csrf_token:
            return self._csrf_token
        self._fetch(f"{WN_BASE}/stories/novel")
        self._csrf_token = self._csrf_cookie()
        self._csrf_primed = True
        return self._csrf_token

    def _api_get_content(self, book_id, chapter_id) -> dict:
        """Call getContent for ``(book_id, chapter_id)`` and return the
        ``data`` object. ``chapterId=0`` returns book metadata. Re-primes
        the CSRF token once and retries on a non-zero response code so a
        mid-download token rotation self-heals.
        """
        for attempt in (1, 2):
            token = self._ensure_csrf()
            params = urlencode({
                "_csrfToken": token,
                "bookId": book_id,
                "chapterId": chapter_id,
                "encryptType": _API_ENCRYPT_TYPE,
                "_fsae": _API_FSAE,
            })
            body = self._fetch(f"{WN_CONTENT_API}?{params}")
            try:
                payload = json.loads(body)
            except ValueError as exc:
                raise ValueError(
                    f"webnovel returned non-JSON for book {book_id} "
                    f"chapter {chapter_id}: {body[:200]!r}"
                ) from exc
            data = payload.get("data")
            if payload.get("code") == 0 and isinstance(data, dict):
                return data
            # code != 0 is a genuine error (bad book / stale token), not a
            # lock — locked chapters still return code 0. Re-prime once.
            if attempt == 1:
                logger.debug(
                    "webnovel API code=%s (%s); re-priming csrf token",
                    payload.get("code"), payload.get("msg"),
                )
                self._csrf_primed = False
                continue
            raise StoryNotFoundError(
                f"webnovel API error for book {book_id} "
                f"(code={payload.get('code')}, msg={payload.get('msg')!r})"
            )
        raise StoryNotFoundError(f"webnovel API gave no data for book {book_id}.")

    # ── Metadata / catalog ────────────────────────────────────────

    @staticmethod
    def _build_metadata(book_info: dict) -> dict:
        """Translate webnovel's ``bookInfo`` into our Story/meta shape."""
        title = book_info.get("bookName") or "Untitled"
        author = book_info.get("authorName") or ""
        if not author:
            items = book_info.get("authorItems") or []
            author = ", ".join(x.get("name") for x in items if x.get("name"))
        summary = (book_info.get("description") or "").strip()

        extra = {}
        book_id = book_info.get("bookId")
        if book_id:
            extra["cover_url"] = (
                f"https://book-pic.webnovel.com/bookcover/{book_id}"
            )
        status = _ACTION_STATUS.get(book_info.get("actionStatus"))
        if status:
            extra["status"] = status
        if book_info.get("categoryName"):
            extra["genre"] = book_info["categoryName"]
        total = book_info.get("totalChapterNum")
        if total:
            extra["num_chapters"] = int(total)

        return {
            "title": title,
            "author": author or "Unknown Author",
            "author_url": "",
            "summary": summary,
            "extra": extra,
        }

    @staticmethod
    def _parse_catalog(html: str) -> list[dict]:
        """Return an ordered list of ``{id, title, locked}`` chapter dicts
        from the ``/catalog`` HTML page.

        ``locked`` reflects the lock icon webnovel renders on coin /
        fast-pass chapters — a cheap hint used to skip a doomed request
        when logged out. ``isAuth`` from getContent stays authoritative.
        """
        soup = BeautifulSoup(html, "lxml")
        chapters = []
        for volume in soup.select(".j_catalog_list .volume-item"):
            for li in volume.select("li"):
                cid = li.get("data-report-cid")
                anchor = li.find("a", href=True)
                if not cid or not anchor:
                    continue
                title = (
                    anchor.get("title") or anchor.get_text(strip=True) or ""
                ).strip()
                chapters.append({
                    "id": cid,
                    "title": title,
                    "locked": anchor.select_one("svg._icon") is not None,
                })
        return chapters

    @staticmethod
    def _page_says_signed_in(html: str) -> "bool | None":
        """Whether the webnovel.com page ``html`` was drawn for a signed-in session: True or False, or None when the page doesn't say in a form this understands.

        A saved cookie isn't the same as being signed in: webnovel.com sign-ins run out, and the page then draws for a signed-out visitor. The page's own user block says which (see ``_SIGNED_IN_USER_RE``).

        Only a page drawn for someone signed out has been seen (2026-12-04); that a signed-in one names its account there is assumed. So what this says changes only what a download says about itself, never what it asks the site for."""
        found = _SIGNED_IN_USER_RE.search(html or "")
        if found is None:
            return None
        try:
            user, _end = json.JSONDecoder().raw_decode(html, found.end())
        except ValueError:
            return None
        if not isinstance(user, dict):
            return None
        ids = []
        for key in ("guid", "userId"):
            value = user.get(key)
            # A bool is an int in Python, and isn't an id here.
            if type(value) is int:
                ids.append(value)
            elif isinstance(value, str) and value.isdigit():
                ids.append(int(value))
        if not ids:
            return None
        return any(number > 0 for number in ids)

    # ── Chapter content ───────────────────────────────────────────

    @classmethod
    def _format_paragraph(cls, text: str) -> str:
        """Wrap one paragraph of chapter text in ``<p>``, escaping stray
        angle brackets when the text isn't already HTML, and stripping
        webnovel's injected anti-piracy boilerplate. Mirrors
        lightnovel-crawler's ``_format_content``.
        """
        if not text:
            return ""
        # Strip injected boilerplate from the raw text first: a paragraph
        # that is nothing but boilerplate collapses to "" instead of a
        # stray empty <p></p>, and the <pirate> wrapper is removed before
        # the escaping below would turn its angle brackets into entities.
        text = _PIRATE_RE.sub("", text)
        if not text.strip():
            return ""
        if "<p>" in text or "</p>" in text:
            return text.strip()  # already HTML (isRichFormat); don't re-wrap
        text = text.replace("\r", "")
        text = text.replace("<", "&lt;").replace(">", "&gt;")
        text = "</p><p>".join(
            line.strip() for line in text.split("\n") if line.strip()
        )
        return f"<p>{text}</p>".strip()

    @classmethod
    def _chapter_html(cls, chapter_info: dict) -> str:
        """Assemble raw chapter HTML from a chapterInfo dict, or "" when no
        readable body is present."""
        contents = chapter_info.get("contents")
        if contents:
            paragraphs = [
                cls._format_paragraph(p.get("content", "")) for p in contents
            ]
        else:
            paragraphs = [cls._format_paragraph(chapter_info.get("content", ""))]
        return "".join(p for p in paragraphs if p)

    def _fetch_chapter(self, book_id, chapter_id) -> tuple[str, bool]:
        """Return ``(html, is_locked)`` for one chapter. A locked chapter
        (``isAuth != 1``) or one that returns no body degrades to the
        placeholder stub."""
        data = self._api_get_content(book_id, chapter_id)
        info = data.get("chapterInfo") or {}
        if info.get("isAuth") != _AUTH_READABLE:
            return _LOCKED_NOTICE, True
        html = self._chapter_html(info)
        if not html:
            return _LOCKED_NOTICE, True
        return html, False

    # ── Public API ────────────────────────────────────────────────

    def get_chapter_count(self, url_or_id):
        book_id = self.parse_story_id(url_or_id)
        data = self._api_get_content(book_id, 0)
        total = (data.get("bookInfo") or {}).get("totalChapterNum")
        if total:
            return int(total)
        # Fall back to the catalog when the count field is absent.
        html = self._fetch(f"{WN_BASE}/book/{book_id}/catalog")
        return len(self._parse_catalog(html))

    def download(self, url_or_id, progress_callback=None, skip_chapters=0, chapters=None):
        book_id = self.parse_story_id(url_or_id)
        book_url = f"{WN_BASE}/book/{book_id}"
        logger.info("Fetching webnovel book %s...", book_id)

        meta_data = self._api_get_content(book_id, 0)
        book_info = meta_data.get("bookInfo") or {}
        if not book_info.get("bookName"):
            raise StoryNotFoundError(f"webnovel book {book_id} not found.")
        meta = self._build_metadata(book_info)

        catalog_html = self._fetch(f"{book_url}/catalog")
        chapter_list = self._parse_catalog(catalog_html)
        if not chapter_list:
            raise StoryNotFoundError(
                f"No chapters found in webnovel catalog for book {book_id}."
            )
        num_chapters = len(chapter_list)
        meta["extra"]["num_chapters"] = num_chapters
        self._save_meta_cache(book_id, {**meta, "num_chapters": num_chapters})

        story = Story(
            id=book_id,
            title=meta["title"],
            author=meta["author"],
            summary=meta["summary"],
            url=book_url,
            author_url=meta.get("author_url", ""),
            metadata=meta["extra"],
        )

        if skip_chapters >= num_chapters:
            return story  # update mode: nothing new

        # Whether chapters the catalog shows locked are worth asking about:
        # signed out, they can't be read, so they are stubbed without a
        # request.
        ask_about_locked = self.has_auth
        # Whether the catalog was drawn for someone signed out although a
        # cookie is saved, which is what a sign-in that has run out looks
        # like. It only changes what is said about the download (see
        # _page_says_signed_in): locked chapters are asked about all the
        # same, and LOCKED_ANSWERS_BEFORE_GIVING_UP bounds what that costs
        # if the sign-in has indeed run out.
        page_said_signed_out = self.has_auth and self._page_says_signed_in(catalog_html) is False
        # Whether the account could read a chapter the catalog showed
        # locked, which says its sign-in works whatever the page said.
        read_a_locked_chapter = False
        locked_count = 0
        # Signed in, asking stops after a run of locked answers (see
        # LOCKED_ANSWERS_BEFORE_GIVING_UP); these say how that went.
        locked_answers_in_a_row = 0
        stopped_asking = False
        for idx, entry in enumerate(chapter_list, 1):
            if idx <= skip_chapters or not chapter_in_spec(idx, chapters):
                continue
            title = entry["title"] or f"Chapter {idx}"

            # Keyed on the stable chapter id, not the catalog ordinal: a
            # chapter inserted/removed mid-catalog shifts every later
            # position, and an ordinal-keyed cache then silently serves
            # the wrong body (the known Wattpad bug class). Old
            # ordinal-keyed entries miss and refetch.
            cached = self._load_chapter_cache(
                book_id, idx, cache_key=f"wnch_{entry['id']}")
            if cached is not None:
                cached = Chapter(number=idx, title=title, html=cached.html)
                story.chapters.append(cached)
                if progress_callback:
                    progress_callback(idx, num_chapters, cached.title, True)
                continue

            # Logged out, a catalog-locked chapter can't be read — stub it
            # without spending a request. Logged in, try it, since the
            # account may have unlocked it, until a run of locked answers
            # says the account's unlocked chapters have ended.
            if entry["locked"] and (not ask_about_locked or stopped_asking):
                html, is_locked = _LOCKED_NOTICE, True
            else:
                self._delay()
                html, is_locked = self._fetch_chapter(book_id, entry["id"])
                if is_locked:
                    locked_answers_in_a_row += 1
                else:
                    locked_answers_in_a_row = 0
                    if entry["locked"]:
                        read_a_locked_chapter = True
                if ask_about_locked and not stopped_asking and locked_answers_in_a_row >= LOCKED_ANSWERS_BEFORE_GIVING_UP:
                    stopped_asking = True
                    logger.info(
                        "webnovel: the signed-in account could read none of %d chapters in a row "
                        "of book %s, up to chapter %d; the later locked chapters are stubbed without asking.",
                        locked_answers_in_a_row, book_id, idx,
                    )
            if is_locked:
                locked_count += 1

            chapter = Chapter(number=idx, title=title, html=html)
            # Never cache a stub: a later authenticated run (after the user
            # unlocks the chapter) should fetch the real body.
            if not is_locked:
                self._save_chapter_cache(
                    book_id, chapter, cache_key=f"wnch_{entry['id']}")
            story.chapters.append(chapter)
            if progress_callback:
                progress_callback(idx, num_chapters, title, False)

        sign_in_may_have_lapsed = page_said_signed_out and not read_a_locked_chapter
        if locked_count and locked_count == len(story.chapters):
            raise WebnovelLockedStoryError(
                self._all_locked_message(
                    locked_count,
                    sign_in_may_have_lapsed=sign_in_may_have_lapsed,
                    stopped_asking=stopped_asking,
                )
            )
        if sign_in_may_have_lapsed and locked_count:
            logger.warning(
                "webnovel.com showed book %s to this download as it does to someone "
                "signed out, although a Webnovel cookie is saved, and the account "
                "could read none of its locked chapters: the saved sign-in may have run out.",
                book_id,
            )
        return story

    def _all_locked_message(self, locked_count: int, *, sign_in_may_have_lapsed: bool, stopped_asking: bool) -> str:
        """Why a download that found only locked chapters got none, and what would get them, for whoever is signed in or not."""
        paywalled = f"All {locked_count:,} requested chapters are locked behind webnovel.com's paywall."
        if not self.has_auth:
            return (
                f"{paywalled} Supply a logged-in session cookie "
                "(--webnovel-cookie) to fetch chapters you've unlocked, or "
                "use --chapters to grab the free early chapters."
            )
        if sign_in_may_have_lapsed:
            return (
                f"{paywalled} webnovel.com showed the book to this download as it "
                "does to someone signed out, so the saved Webnovel sign-in may have "
                "run out. If it has, sign in to webnovel.com in a browser and save "
                "its cookie again (Webnovel.com cookie in Preferences, or "
                "--webnovel-cookie) to fetch the chapters the account has unlocked."
            )
        if stopped_asking:
            return (
                f"{paywalled} The signed-in account could read none of the first "
                f"{LOCKED_ANSWERS_BEFORE_GIVING_UP}, so the rest weren't asked about."
            )
        return f"{paywalled} The signed-in account hasn't unlocked them."
