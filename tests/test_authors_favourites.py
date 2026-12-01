"""A story's menu shows its author's favourites, and opens its file in the system's own program.

Matt, 2026-12-01: "The context menu for books ... should also have open the file in your browser, and it'd be cool to see if that author favourited stories, or whatever the associated website does with that." He chose to hand the file to the system rather than to a browser ("What if I had an epub reader"), and favourites on every site that has them: FanFiction.net's Favorite Stories, AO3's bookmarks, Royal Road's Favorites tab and Wattpad's reading lists. The author's page comes from the story's own file first, and from its page on the site otherwise.
"""

from __future__ import annotations

import os
import threading
import types
from pathlib import Path

import pytest

from ficary import author_favourites
from ficary.exporters import export_epub, export_html
from ficary.royalroad import RoyalRoadScraper
from ficary.wattpad import WattpadScraper

from .library_fixtures import _story

AUTHOR_PAGE = "https://www.fanfiction.net/u/777/Someone-Writes"

needs_display = pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="builds real windows (run under xvfb-run -a)")


# Which sites

@pytest.mark.parametrize("url, site", [
    ("https://www.fanfiction.net/s/123/1/A-Story", "ffn"),
    ("https://m.fanfiction.net/s/123/1/", "ffn"),
    ("https://archiveofourown.org/works/456", "ao3"),
    ("https://www.royalroad.com/fiction/789/a-story", "royalroad"),
    ("https://www.wattpad.com/story/1011-a-story", "wattpad"),
    ("https://www.literotica.com/s/a-story", None),
    ("https://example.org/fanfiction.net/s/1", None),
    ("not an address", None),
])
def test_only_sites_that_keep_favourites_have_them(url, site):
    assert author_favourites.site_of(url) == site


# The author's page, from the story's own file

def story_by_someone(**changes):
    story = _story(**changes)
    story.author_url = AUTHOR_PAGE
    return story


def test_ficarys_html_links_the_author(tmp_path):
    path = Path(export_html(story_by_someone(), str(tmp_path)))
    assert author_favourites.author_url_from_file(path) == AUTHOR_PAGE


def test_ficarys_classic_html_links_the_author_too(tmp_path):
    path = Path(export_html(story_by_someone(), str(tmp_path), html_style="classic"))
    assert author_favourites.author_url_from_file(path) == AUTHOR_PAGE


def test_ficarys_epub_links_the_author_on_its_title_page(tmp_path):
    path = Path(export_epub(story_by_someone(), str(tmp_path)))
    assert author_favourites.author_url_from_file(path) == AUTHOR_PAGE


def test_a_file_without_the_link_says_nothing(tmp_path):
    path = Path(export_html(_story(), str(tmp_path)))
    assert author_favourites.author_url_from_file(path) == ""
    assert author_favourites.author_url_from_file(tmp_path / "gone.html") == ""
    broken = tmp_path / "broken.epub"
    broken.write_bytes(b"not a zip")
    assert author_favourites.author_url_from_file(broken) == ""


# Where each site keeps them

def test_where_each_site_keeps_an_authors_favourites():
    assert author_favourites.favourites_address("ao3", "https://archiveofourown.org/users/Someone/pseuds/Pen") == "https://archiveofourown.org/users/Someone/bookmarks"
    assert author_favourites.favourites_address("royalroad", "https://www.royalroad.com/profile/10") == "https://www.royalroad.com/profile/10/favorites"
    assert author_favourites.favourites_address("ffn", AUTHOR_PAGE) == AUTHOR_PAGE
    assert author_favourites.favourites_address("wattpad", "https://www.wattpad.com/user/Someone") == "https://www.wattpad.com/user/Someone"
    assert author_favourites.favourites_address("ao3", "https://example.org/nobody") == ""


# Royal Road's Favorites tab

ROYAL_ROAD_FAVOURITES = """<html><head><title>Owner's Favorites | Royal Road</title></head><body>
<div class="mt-overlay-3">
  <img src="x.png" class="cover" alt="First Favourite">
  <div class="mt-overlay"><h2>First Favourite<br /><small class="font-white">by Another Writer</small><br /><small class="font-white">2.7k pages</small><br /></h2>
  <div class="mt-info"><div class="fiction-description"><p>A story someone else wrote.</p></div>
  <a class="btn btn-default btn-outline" href="/fiction/25137/first-favourite">View Page</a></div></div>
</div>
<div class="mt-overlay-3">
  <div class="mt-overlay"><h2>Second Favourite<br /><small class="font-white">by Third Writer</small><br /><small class="font-white">STUB</small><br /><small class="font-white">120 pages</small><br /></h2>
  <div class="mt-info"><div class="fiction-description"><p>Another.</p></div>
  <a class="btn btn-default btn-outline" href="/fiction/14950/second-favourite">View Page</a></div></div>
</div>
</body></html>"""


def test_royal_roads_favourites_are_read_with_each_storys_own_author(monkeypatch):
    scraper = RoyalRoadScraper()
    asked = []
    monkeypatch.setattr(scraper, "_fetch", lambda url, **options: asked.append(url) or ROYAL_ROAD_FAVOURITES)
    owner, works = scraper.scrape_favorite_works("https://www.royalroad.com/profile/10")
    assert asked == ["https://www.royalroad.com/profile/10/favorites"]
    assert owner == "Owner"
    assert [(work["title"], work["author"], work["url"], work["section"]) for work in works] == [
        ("First Favourite", "Another Writer", "https://www.royalroad.com/fiction/25137", "favorites"),
        ("Second Favourite", "Third Writer", "https://www.royalroad.com/fiction/14950", "favorites"),
    ]
    assert works[1]["status"] == "Stub"


def test_royal_roads_favourites_are_read_from_every_page(monkeypatch):
    """The tab holds a dozen stories to a page, and only the first page was read (found in review, checked on a real profile, 2026-12-01)."""
    pagination = (
        '<ul class="pagination justify-content-center">'
        '<li class="page-active"><a data-page="1" href="/profile/10/favorites?page=1">1</a></li>'
        '<li><a data-page="2" href="/profile/10/favorites?page=2">2</a></li>'
        '<li><a data-page="2" href="/profile/10/favorites?page=2">Last »</a></li></ul>'
    )
    first = ROYAL_ROAD_FAVOURITES.replace("</body>", pagination + "</body>")
    second = ROYAL_ROAD_FAVOURITES.replace("/fiction/25137/first-favourite", "/fiction/777/on-page-two").replace("First Favourite", "On Page Two")
    pages = {
        "https://www.royalroad.com/profile/10/favorites": first,
        "https://www.royalroad.com/profile/10/favorites?page=2": second,
    }
    scraper = RoyalRoadScraper()
    asked = []
    monkeypatch.setattr(scraper, "_fetch", lambda url, **options: asked.append(url) or pages[url])
    _owner, works = scraper.scrape_favorite_works("https://www.royalroad.com/profile/10")
    assert asked == list(pages)
    # The second page's own story, and not the one both pages share twice.
    assert [work["title"] for work in works] == ["First Favourite", "Second Favourite", "On Page Two"]


def test_royal_roads_own_stories_are_still_the_owners(monkeypatch):
    scraper = RoyalRoadScraper()
    page = ROYAL_ROAD_FAVOURITES.replace("Owner's Favorites", "Owner's Fictions")
    asked = []
    monkeypatch.setattr(scraper, "_fetch", lambda url, **options: asked.append(url) or page)
    owner, works = scraper.scrape_author_works("https://www.royalroad.com/profile/10/fictions")
    assert asked == ["https://www.royalroad.com/profile/10/fictions"]
    assert {work["author"] for work in works} == {"Owner"}
    assert {work["section"] for work in works} == {"own"}


# Wattpad's reading lists

def test_wattpads_reading_lists_are_read_page_by_page(monkeypatch):
    scraper = WattpadScraper()
    pages = {
        "https://www.wattpad.com/api/v3/users/Someone/lists?limit=50": {
            "lists": [{"id": 1, "name": "Favourites", "numStories": 19}, {"id": 2, "name": "Later", "numStories": 3}],
            "nextUrl": "https://www.wattpad.com/api/v3/users/Someone/lists?limit=50&offset=50",
        },
        "https://www.wattpad.com/api/v3/users/Someone/lists?limit=50&offset=50": {
            "lists": [{"id": 2, "name": "Later", "numStories": 3}, {"id": 3, "name": "No count"}],
        },
    }
    monkeypatch.setattr(scraper, "_api_get_json", lambda url: pages[url])
    user, lists = scraper.scrape_user_reading_lists("https://www.wattpad.com/user/Someone")
    assert user == "Someone"
    assert lists == [
        {"id": 1, "name": "Favourites", "count": 19, "url": "https://www.wattpad.com/list/1"},
        {"id": 2, "name": "Later", "count": 3, "url": "https://www.wattpad.com/list/2"},
        {"id": 3, "name": "No count", "count": None, "url": "https://www.wattpad.com/list/3"},
    ]


# Handing the file to the system

def test_the_file_is_handed_to_the_system_on_windows(monkeypatch, tmp_path):
    from ficary.library import browser

    opened = []
    monkeypatch.setattr(browser.sys, "platform", "win32")
    monkeypatch.setattr(browser.os, "startfile", lambda path, *verb: opened.append((path, verb)), raising=False)
    browser.open_in_default_program(tmp_path / "story.epub")
    assert opened == [(str(tmp_path / "story.epub"), ())]


def test_with_no_program_for_the_kind_windows_asks_which(monkeypatch, tmp_path):
    from ficary.library import browser

    opened = []

    def startfile(path, *verb):
        opened.append(verb)
        if not verb:
            error = OSError("No application is associated with the specified file for this operation")
            error.winerror = 1155
            raise error

    monkeypatch.setattr(browser.sys, "platform", "win32")
    monkeypatch.setattr(browser.os, "startfile", startfile, raising=False)
    browser.open_in_default_program(tmp_path / "story.epub")
    assert opened == [(), ("openas",)]


def test_another_windows_failure_is_said_not_turned_into_open_with(monkeypatch, tmp_path):
    """Only "no program for this kind" gets Windows' Open with question: a file that can't be opened for another reason is said to be so."""
    from ficary.library import browser

    tried = []

    def startfile(path, *verb):
        tried.append(verb)
        if not verb:
            error = OSError("Access is denied")
            error.winerror = 5
            raise error

    monkeypatch.setattr(browser.sys, "platform", "win32")
    monkeypatch.setattr(browser.os, "startfile", startfile, raising=False)
    with pytest.raises(OSError):
        browser.open_in_default_program(tmp_path / "story.epub")
    assert tried == [()]


@pytest.mark.parametrize("platform, program", [("darwin", "open"), ("linux", "xdg-open")])
def test_elsewhere_the_systems_own_opener_is_asked(monkeypatch, tmp_path, platform, program):
    from ficary.library import browser

    started = []
    monkeypatch.setattr(browser.sys, "platform", platform)
    monkeypatch.setattr(browser.subprocess, "Popen", lambda command: started.append(command))
    browser.open_in_default_program(tmp_path / "story.html")
    assert started == [[program, str(tmp_path / "story.html")]]


# The main window's lists

@pytest.fixture
def main(wx_app, monkeypatch):
    from ficary import gui

    frame = gui.MainFrame()
    frame.said = []
    monkeypatch.setattr(frame, "_log", frame.said.append)
    frame.replied = []
    monkeypatch.setattr("ficary.announce.announce", frame.replied.append)
    frame.pickers = []
    monkeypatch.setattr(frame, "_open_picker", lambda title, works, on_ok: (frame.pickers.append((title, works)), on_ok([])))
    yield frame
    frame._clip_timer.Stop()
    frame.Destroy()


def pump(rounds=10):
    import wx

    for _ in range(rounds):
        wx.Yield()


def run_picker(main, url, scraper, kind):
    """``_run_picker_download`` on its worker thread, as it runs; returns what it answered."""
    answer = []
    worker = threading.Thread(target=lambda: answer.append(main._run_picker_download(url, scraper, kind=kind)))
    worker.start()
    for _ in range(200):
        pump(2)
        if not worker.is_alive():
            break
        worker.join(0.01)
    assert not worker.is_alive()
    return answer[0]


FFN_AUTHOR_PAGE_HTML = """<html><head><title>Someone | FanFiction</title></head><body>
<div id="st_inside">
  <div class="z-list mystories" data-storyid="1" data-title="Own"><a class="stitle" href="/s/1/1">Own</a></div>
  <div class="z-list mystories" data-storyid="3" data-title="Own and Liked"><a class="stitle" href="/s/3/1">Own and Liked</a></div>
</div>
<div id="fs_inside">
  <div class="z-list" data-storyid="2" data-title="Liked"><a class="stitle" href="/s/2/1">Liked</a><a href="/u/9">Another</a></div>
  <div class="z-list" data-storyid="3" data-title="Own and Liked"><a class="stitle" href="/s/3/1">Own and Liked</a><a href="/u/777">Someone</a></div>
</div>
</body></html>"""


@needs_display
def test_ffn_favourites_are_the_author_pages_favourites_section(main, monkeypatch):
    """The real scraper on a page where one story is both the author's and a favourite: read with the author's own stories first, it was left out of the favourites (found in review, 2026-12-01)."""
    from ficary.scraper import FFNScraper

    scraper = FFNScraper(use_cache=False)
    monkeypatch.setattr(scraper, "_fetch", lambda url, **options: FFN_AUTHOR_PAGE_HTML)
    assert run_picker(main, AUTHOR_PAGE, scraper, "favourites") is None
    [(title, works)] = main.pickers
    assert title == "Favourite stories of Someone"
    assert [work["title"] for work in works] == ["Liked", "Own and Liked"]


@needs_display
def test_royal_road_favourites_open_the_list(main):
    works = [{"title": "Liked", "url": "https://www.royalroad.com/fiction/2", "section": "favorites"}]
    scraper = types.SimpleNamespace(scrape_favorite_works=lambda url: ("Owner", works))
    assert run_picker(main, "https://www.royalroad.com/profile/10/favorites", scraper, "rr_favourites") is None
    assert main.pickers == [("Favourites of Owner", works)]


@needs_display
def test_a_wattpad_author_with_one_reading_list_goes_straight_to_it(main, monkeypatch):
    works = [{"title": "Listed", "url": "https://www.wattpad.com/story/5", "section": "reading_list"}]
    scraper = types.SimpleNamespace(
        scrape_user_reading_lists=lambda url: ("Someone", [{"id": 1, "name": "Faves", "count": 1, "url": "https://www.wattpad.com/list/1"}]),
        scrape_reading_list_works=lambda url: ("Faves", works),
    )
    monkeypatch.setattr(main, "_ask_reading_list", lambda owner, lists: pytest.fail("asked with only one list"))
    assert run_picker(main, "https://www.wattpad.com/user/Someone", scraper, "wattpad_lists") is None
    assert main.pickers == [("Reading list: Faves", works)]


@needs_display
def test_a_wattpad_author_with_several_lists_is_asked_which(main, monkeypatch):
    lists = [
        {"id": 1, "name": "Faves", "count": 1, "url": "https://www.wattpad.com/list/1"},
        {"id": 2, "name": "Later", "count": 2, "url": "https://www.wattpad.com/list/2"},
    ]
    read = []
    scraper = types.SimpleNamespace(
        scrape_user_reading_lists=lambda url: ("Someone", lists),
        scrape_reading_list_works=lambda url: read.append(url) or ("Later", [{"title": "L", "url": "https://www.wattpad.com/story/6"}]),
    )
    monkeypatch.setattr(main, "_ask_reading_list", lambda owner, choices: choices[1])
    assert run_picker(main, "https://www.wattpad.com/user/Someone", scraper, "wattpad_lists") is None
    assert read == ["https://www.wattpad.com/list/2"]
    monkeypatch.setattr(main, "_ask_reading_list", lambda owner, choices: None)
    assert run_picker(main, "https://www.wattpad.com/user/Someone", scraper, "wattpad_lists") == "No reading list chosen; nothing listed."


@needs_display
def test_an_author_with_no_favourites_says_so(main):
    scraper = types.SimpleNamespace(scrape_favorite_works=lambda url: ("Owner", []))
    assert run_picker(main, "https://www.royalroad.com/profile/10/favorites", scraper, "rr_favourites") == "No stories found in the author's favourites."
    lists_scraper = types.SimpleNamespace(scrape_user_reading_lists=lambda url: ("Someone", []))
    assert run_picker(main, "https://www.wattpad.com/user/Someone", lists_scraper, "wattpad_lists") == "Someone has no public reading lists."
    assert main.pickers == []


# Author's Favourites from the story menu, through the main window

STORY = "https://www.fanfiction.net/s/123/1/"


def favourites_worker(main, monkeypatch, *, file_says, site_says="", picker_answers=None):
    asked = {}
    monkeypatch.setattr(main, "_scraper_for", lambda url, **options: asked.setdefault("scraper", options) or "the scraper")
    monkeypatch.setattr(author_favourites, "author_url_from_file", lambda path: file_says)
    monkeypatch.setattr(author_favourites, "author_url_from_site", lambda url, scraper: asked.setdefault("site", url) and site_says)

    def picker(url, scraper, *, kind, params=None):
        asked["picker"] = (url, kind)
        return picker_answers

    monkeypatch.setattr(main, "_run_picker_download", picker)
    main._set_busy(True, kind="download")
    main._run_authors_favourites(STORY, "/tmp/story.html", "A Story", main._snapshot_download_params())
    return asked


@needs_display
def test_the_authors_page_comes_from_the_file_first(main, monkeypatch):
    asked = favourites_worker(main, monkeypatch, file_says=AUTHOR_PAGE)
    assert "site" not in asked
    assert asked["picker"] == (AUTHOR_PAGE, "favourites")
    assert asked["scraper"]["use_fichub"] is False


@needs_display
def test_a_link_in_the_file_to_another_sites_page_is_passed_over_for_the_sites(main, monkeypatch):
    """A file made by another program, or a story moved, can link the author somewhere else; that page has no favourites to list here (found in review, 2026-12-01)."""
    asked = favourites_worker(main, monkeypatch, file_says="https://archiveofourown.org/users/Someone", site_says=AUTHOR_PAGE)
    assert asked["site"] == STORY
    assert asked["picker"] == (AUTHOR_PAGE, "favourites")


@needs_display
def test_the_site_is_asked_when_the_file_has_no_link(main, monkeypatch):
    asked = favourites_worker(main, monkeypatch, file_says="", site_says=AUTHOR_PAGE)
    assert asked["site"] == STORY
    assert asked["picker"] == (AUTHOR_PAGE, "favourites")


@needs_display
def test_no_author_found_is_said_and_frees_the_app(main, monkeypatch):
    asked = favourites_worker(main, monkeypatch, file_says="", site_says="")
    assert "picker" not in asked
    assert main.replied == ["Could not find who wrote “A Story” on its site."]
    assert not main._global_busy


@needs_display
def test_why_nothing_was_listed_is_said(main, monkeypatch):
    favourites_worker(main, monkeypatch, file_says=AUTHOR_PAGE, picker_answers="No stories found in the author's favourite stories.")
    assert main.replied == ["No stories found in the author's favourite stories."]
    assert not main._global_busy


@needs_display
def test_a_batch_the_list_started_keeps_the_app_busy(main, monkeypatch):
    def picker(url, scraper, *, kind, params=None):
        main._picker_transferred_busy = True

    monkeypatch.setattr(main, "_scraper_for", lambda url, **options: None)
    monkeypatch.setattr(author_favourites, "author_url_from_file", lambda path: AUTHOR_PAGE)
    monkeypatch.setattr(main, "_run_picker_download", picker)
    main._set_busy(True, kind="download")
    main._run_authors_favourites(STORY, "/tmp/story.html", "A Story", main._snapshot_download_params())
    assert main._global_busy
    assert main._picker_transferred_busy is False
    main._set_busy(False)


@needs_display
def test_it_waits_while_a_batch_runs(main, monkeypatch):
    started = []
    monkeypatch.setattr(main, "_run_authors_favourites", lambda *args: started.append(args))
    main._set_busy(True, kind="download")
    main._show_authors_favourites(STORY, "/tmp/story.html", "A Story")
    assert started == []
    assert main.replied == ["Busy with another search or batch. Wait for it to finish, then try again."]
    main._set_busy(False)
    main._show_authors_favourites(STORY, "/tmp/story.html", "A Story")
    for _ in range(50):
        if started:
            break
        threading.Event().wait(0.02)
    assert started and started[0][:3] == (STORY, "/tmp/story.html", "A Story")
