"""An author's favourites, as each site keeps them, for the library's Author's Favourites: FanFiction.net's Favorite Stories, AO3's public bookmarks, Royal Road's Favorites tab and Wattpad's reading lists.

Matt asked for it on 2026-12-01 ("it'd be cool to see if that author favourited stories, or whatever the associated website does with that"). Checked that day: a FanFiction.net author page lists the author's Favorite Stories (Ficary already read them, as a section of the author's list), AO3 keeps public bookmarks, every Royal Road profile has a public Favorites tab, and Wattpad has no favourites but public reading lists.

The author's page comes from the story's own file when it can, where Ficary writes the author's name as a link to it, and from the story's page on its site otherwise. Nothing here touches the window.
"""

from __future__ import annotations

import html
import re
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

# The sites with favourites, by the short names the window uses: the
# domain the story's address must be on, and what the site calls them.
_SITES = {
    "ffn": (("fanfiction.net",), "Favorite Stories"),
    "ao3": (("archiveofourown.org", "ao3.org"), "bookmarks"),
    "royalroad": (("royalroad.com",), "Favorites"),
    "wattpad": (("wattpad.com",), "reading lists"),
}

# How the window's list downloads are told what kind of list each is.
PICKER_KIND = {
    "ffn": "favourites",
    "ao3": "bookmarks",
    "royalroad": "rr_favourites",
    "wattpad": "wattpad_lists",
}

# The author's name as a link, in the details at the top of a story Ficary
# saved: a table row (HTML, and an EPUB's title page) or a paragraph (the
# classic HTML layout).
_AUTHOR_LINK_RE = re.compile(
    r'(?:<th[^>]*>\s*Author\s*</th>\s*<td[^>]*>|<p[^>]*>\s*Author:\s*)\s*<a\s+href="([^"]+)"',
    re.IGNORECASE,
)
# How much of the start of a file is read for it: the details are at the top.
_HEAD_CHARACTERS = 200_000


def site_of(story_url: str) -> str | None:
    """The short name of the site ``story_url`` is on when it is one that keeps favourites ("ffn", "ao3", "royalroad", "wattpad"), else None."""
    try:
        host = (urlsplit(str(story_url)).hostname or "").lower()
    except ValueError:
        return None
    for site, (domains, _name) in _SITES.items():
        if any(host == domain or host.endswith("." + domain) for domain in domains):
            return site
    return None


def favourites_name(site: str) -> str:
    """What ``site`` calls an author's favourites."""
    return _SITES[site][1]


def author_url_from_file(path) -> str:
    """The author's page as the story's file links it, or "" when it doesn't (a file from another downloader, or one saved without the address)."""
    path = Path(path)
    try:
        if path.suffix.lower() == ".epub":
            text = _epub_title_page(path)
        else:
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                text = handle.read(_HEAD_CHARACTERS)
    except (OSError, zipfile.BadZipFile):
        return ""
    match = _AUTHOR_LINK_RE.search(text or "")
    return html.unescape(match.group(1)).strip() if match else ""


def _epub_title_page(path: Path) -> str:
    """The start of an EPUB's title page, where Ficary writes the story's details."""
    with zipfile.ZipFile(path) as book:
        for name in book.namelist():
            if Path(name).name.lower().startswith("title") and name.lower().endswith((".xhtml", ".html", ".htm")):
                return book.read(name).decode("utf-8", errors="replace")[:_HEAD_CHARACTERS]
    return ""


def author_url_from_site(story_url: str, scraper) -> str:
    """The author's page, read from the story's page on its site: one request, through ``scraper`` (the site's, with any sign-in it has)."""
    from bs4 import BeautifulSoup

    site = site_of(story_url)
    story_id = scraper.parse_story_id(story_url) if site in ("ffn", "ao3", "royalroad") else None
    if site == "ffn":
        from .scraper import FFN_BASE, FFNScraper

        page = scraper._fetch(f"{FFN_BASE}/s/{story_id}/1")
        return FFNScraper._parse_metadata(BeautifulSoup(page, "lxml")).get("author_url", "")
    if site == "ao3":
        from .ao3 import AO3_BASE, AO3Scraper

        page = scraper._fetch_html(f"{AO3_BASE}/works/{story_id}?view_adult=true")
        return AO3Scraper._parse_metadata(BeautifulSoup(page, "lxml")).get("author_url", "")
    if site == "royalroad":
        from .royalroad import RR_BASE, RoyalRoadScraper

        page = scraper._fetch(f"{RR_BASE}/fiction/{story_id}")
        return RoyalRoadScraper._parse_metadata(BeautifulSoup(page, "lxml")).get("author_url", "")
    if site == "wattpad":
        story = scraper._fetch_story_page_meta(scraper._resolve_story_id(story_url))
        return scraper._build_metadata(story).get("author_url", "")
    return ""


def favourites_address(site: str, author_url: str) -> str:
    """The page an author's favourites are read from, given their page on ``site``; "" when ``author_url`` isn't one."""
    if site == "ao3":
        match = re.search(r"(?:archiveofourown|ao3)\.org/users/([^/?#]+)", author_url)
        return f"https://archiveofourown.org/users/{match.group(1)}/bookmarks" if match else ""
    if site == "royalroad":
        from .royalroad import RoyalRoadScraper

        profile = RoyalRoadScraper.profile_url(author_url)
        return f"{profile}/favorites" if profile else ""
    # FanFiction.net keeps them in a section of the author's own page, and
    # Wattpad's reading lists hang off the user's page.
    return author_url
