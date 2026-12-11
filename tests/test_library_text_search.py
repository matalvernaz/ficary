"""The library's story-text index and its search (ficary/library/text_search.py).

Matt, 2026-12-09: "Is there a way, and would it be worth it, to wire a find thing into the entire program including the cli?" The library's search is the reader's own Find run over every story in the library, with a word index that only narrows which chapters are looked in. These tests hold it to finding exactly what the reader finds in each story, opened the way the Library tab opens it, and to keeping itself current from the library's files without reading more of them than it must.
"""
from __future__ import annotations

import errno
import hashlib
import itertools
import os
import random
import re
import shutil
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest
import regex

from ficary.library import text_search
from ficary.library.index import LibraryIndex
from ficary.library.scanner import scan
from ficary.library.text_search import (
    COUNT_LIMIT,
    SCHEMA_VERSION,
    TEXT_VERSION,
    LibraryStory,
    SearchIndexDamaged,
    SearchIndexError,
    StoryTextIndex,
    chapter_text_for_find,
    default_db_path,
    using_index,
)
from ficary.reader.document import make_block
from ficary.reader.find import Place, find_all_in_story, find_in_story, row_label
from ficary.reader.source import ReaderSourceError
from ficary.text_find import LONGEST_SEARCH, FindOptions, Matcher, Search, TimeBudget, TookTooLong, flags_for

from .library_fixtures import fanficfare_epub, fichub_epub, ficary_epub, ficary_html, ficary_txt

URL = "https://archiveofourown.org/works/100"
OTHER_URL = "https://archiveofourown.org/works/200"


# ── helpers ──────────────────────────────────────────────────────


def _root(tmp_path: Path, name: str = "lib") -> Path:
    root = tmp_path / name
    root.mkdir(exist_ok=True)
    return root


def _key(root: Path) -> str:
    """The library as library-index.json names it."""
    return str(root.resolve())


def _add(root: Path, url: str, relpath: str, *, title: str = "A Story", author: str = "Someone") -> None:
    """List a story in the library index, as a scan would."""
    index = LibraryIndex.load()
    index.library_state(root)["stories"][url] = {"relpath": relpath, "title": title, "author": author}
    index.save()


def _drop(root: Path, url: str) -> None:
    index = LibraryIndex.load()
    index.remove(root, url)
    index.save()


def _write(root: Path, relpath: str, text: str) -> Path:
    path = root / relpath
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _story_file(*paragraphs: str) -> str:
    """A plain text story of one chapter."""
    return "Chapter 1\n\n" + "\n\n".join(paragraphs) + "\n"


def _search(query: str, *, roots=None, workers=None, **options):
    """Bring the index up to date and search it, as the command line does: the update's report and what was found."""
    library_index = LibraryIndex.load()

    def work(index: StoryTextIndex):
        report = index.bring_up_to_date(library_index, roots)
        return report, index.search(Search(query, FindOptions(**options)), library_index, report.roots, workers=workers)

    return using_index(work)


def _urls(found) -> list[str]:
    return [story.url for story in found]


def _library_story(root: Path, url: str) -> LibraryStory:
    return LibraryStory(_key(root), url, LibraryIndex.load().lookup_by_url(root, url))


def _reader_texts(story: LibraryStory) -> dict[int, str]:
    """Each chapter of ``story`` as the reader's Find searches it, worked out here the way reader/gui.py's ``_find_text_of`` does, not with the index's own helper: the block the text box shows, "" for a chapter that can't be read."""
    source = story.source()
    texts = {}
    for number in range(1, source.chapter_count() + 1):
        try:
            chapter = source.load_chapter(number)
        except Exception:  # noqa: BLE001 - as the reader passes over a chapter it can't read
            texts[number] = ""
        else:
            texts[number] = make_block(number, chapter.heading, chapter.text).text
    return texts


def _reader_finds(story: LibraryStory, search: Search):
    """What the reader's own Find finds in ``story``, opened as the Library tab opens it: how many matches (to COUNT_LIMIT), the first one, and the first three Find All rows with their words. None when nothing."""
    source = story.source()
    count = source.chapter_count()
    texts = _reader_texts(story)
    matcher = Matcher(search.query, search.options)
    matches = sum(matcher.count_in(texts[number], TimeBudget()) for number in texts)
    if not matches:
        return None
    first = find_in_story(matcher, TimeBudget(), chapter_count=count, text_of=texts.__getitem__, origin=Place(1, 0), forward=True)
    lines = find_all_in_story(matcher, TimeBudget(), chapter_count=count, text_of=texts.__getitem__, origin=Place(1, 0)).lines[:3]
    rows = [(line, row_label(source.chapter_heading(line.chapter), texts[line.chapter], line)) for line in lines]
    return min(matches, COUNT_LIMIT), first, rows


def _library_finds(story_matches):
    if story_matches is None:
        return None
    return story_matches.count, story_matches.first, [(row.line, row.label) for row in story_matches.rows]


def _stored_texts(url: str) -> list[str]:
    """The chapter texts the index keeps for ``url``."""
    with closing(sqlite3.connect(default_db_path())) as connection:
        rows = connection.execute(
            "SELECT c.text FROM chapters AS c JOIN stories AS s ON s.id = c.story WHERE s.url = ? ORDER BY c.number", (url,)
        ).fetchall()
    return [text_search._text_from_stored(row[0]) for row in rows]


def _chapters_with_word(word: str) -> list[int]:
    """The chapters the word index itself has ``word`` in, whatever the text says."""
    with closing(sqlite3.connect(default_db_path())) as connection:
        return [row[0] for row in connection.execute("SELECT rowid FROM words WHERE words MATCH ?", (f'"{word}"',))]


def _stories_kept(root: Path) -> int:
    with closing(sqlite3.connect(default_db_path())) as connection:
        return connection.execute("SELECT count(*) FROM stories WHERE root = ?", (_key(root),)).fetchone()[0]


def _finds_as_the_reader_does(root: Path, query: str, urls: list[str], **options) -> list:
    """Search ``query``: the stories found must be ``urls``, each found as the reader's own Find finds it, and in every other story of the library the reader must find nothing. Returns what was found."""
    search = Search(query, FindOptions(**options))
    _report, found = _search(query, **options)
    assert sorted(_urls(found)) == sorted(urls)
    by_url = {story.url: story for story in found}
    for url, _entry in LibraryIndex.load().stories_in(root):
        expected = _reader_finds(_library_story(root, url), search)
        assert (expected is not None) == (url in urls), url
        assert _library_finds(by_url.get(url)) == expected, url
    return found


def _handed_to_the_matcher(monkeypatch) -> list[str]:
    """The urls of the stories searches hand to the matcher from now on: a story the word index leaves out never gets there."""
    handed: list[str] = []
    real = text_search._match_story

    def spy(matcher, work, stop):
        handed.append(work.url)
        return real(matcher, work, stop)

    monkeypatch.setattr(text_search, "_match_story", spy)
    return handed


def _plan(query: str, **options):
    """The plan the index, as it stands, makes for ``query``."""
    with StoryTextIndex() as index:
        return text_search._plan_for(index._connection, Search(query, FindOptions(**options)))


def _groups_of(plan) -> list[list[str]]:
    """The groups of words ``plan`` asks the word index for, each the words in it."""
    if not plan.expression:
        return []
    return [[term[1:-1].replace('""', '"') for term in group.split(" OR ")] for group in plan.expression[1:-1].split(") AND (")]


def _calls(monkeypatch, *names: str) -> list[tuple[str, str]]:
    """Each call from now on of the lookups ``names``: the lookup's name and the word looked up."""
    calls: list[tuple[str, str]] = []
    for name in names:
        real = getattr(text_search, name)

        def spy(connection, token, *rest, _name=name, _real=real):
            calls.append((_name, token))
            return _real(connection, token, *rest)

        monkeypatch.setattr(text_search, name, spy)
    return calls


def _three_stories(root: Path, *texts: str) -> list[str]:
    """A story for each of ``texts``, and one more with nothing like them: their urls, that one's last."""
    urls = []
    for number, text in enumerate([*texts, "Nothing like that at all."]):
        _write(root, f"s{number}.txt", _story_file(text))
        urls.append(f"https://example.com/{number}")
        _add(root, urls[-1], f"s{number}.txt")
    _search("nothing")
    return urls


# ── the library finds what the reader finds ──────────────────────


OTHER_PROGRAMS_PAGE = """<html><head><title>Other Page</title></head><body>
<h1>Other Page</h1>
<h2>Chapter 1: The Lake</h2>
<p>A dragon rests by the lake. The dragon sleeps, and the text of chapter 1 ends.</p>
<p>Nothing else happens. Body.</p>
<h2>Chapter 2: The Keep</h2>
<p>The text of chapter 2 is short, with ſome old letters and a Ϲafé.</p>
</body></html>
"""

PARITY_SEARCHES = [
    Search("chapter"),
    Search("Chapter 2"),
    Search("text of chapter"),
    Search("THE TEXT"),
    Search("chapter 1."),
    Search("hapter 2. Th"),
    Search("Chapter", FindOptions(match_case=True)),
    Search("chapter", FindOptions(match_case=True)),
    Search("chapter", FindOptions(whole_word=True)),
    Search("hapte", FindOptions(whole_word=True)),
    Search(r"ch\w+ \d", FindOptions(regular_expression=True)),
    Search(r"^This", FindOptions(regular_expression=True)),
    Search(r"\.$", FindOptions(regular_expression=True)),
    Search("body"),
    Search("ody."),
    Search("some old"),
    Search("cafe"),
    Search("café"),
    Search("dragon"),
    Search("nothing like this anywhere"),
]


def test_the_library_finds_what_the_reader_finds_in_each_story(tmp_path):
    root = _root(tmp_path)
    ficary_epub(root, title="Alpha", url="https://www.fanfiction.net/s/1/1/", chapters=3, story_id=1)
    ficary_html(root, title="Beta", url="https://archiveofourown.org/works/2", story_id=2)
    ficary_txt(root, title="Gamma", url="https://archiveofourown.org/works/3", story_id=3)
    fanficfare_epub(root)
    fichub_epub(root)
    scan(root)
    _write(root, "other/page.html", OTHER_PROGRAMS_PAGE)
    _add(root, "https://example.com/other", "other/page.html", title="Other Page")
    _write(root, "other/notes.txt", "A dragon rests by the lake.\n\nThe Dragon sleeps. Chapter 2 of nothing.\n")
    _add(root, "https://example.com/notes", "other/notes.txt", title="Notes")
    stories = [LibraryStory(_key(root), url, entry) for url, entry in LibraryIndex.load().stories_in(root)]
    assert len(stories) == 7
    for search in PARITY_SEARCHES:
        _report, found = _search(search.query, **vars(search.options))
        by_url = {story.url: story for story in found}
        for story in stories:
            assert _library_finds(by_url.get(story.url)) == _reader_finds(story, search), (search, story.relpath)


def test_a_chapter_with_a_word_longer_than_the_word_index_keeps_is_still_searched(tmp_path):
    # FTS5 keeps the first 32,768 bytes of a word: a match past them, inside one 40,000-character word, isn't in the word index at all.
    root = _root(tmp_path)
    _write(root, "long.txt", _story_file("a" * 40_000 + "needle" + "b" * 10 + " after", "Nothing here."))
    _add(root, URL, "long.txt")
    _write(root, "short.txt", _story_file("No such thing here."))
    _add(root, OTHER_URL, "short.txt")
    _report, found = _search("needle")
    assert _urls(found) == [URL]
    assert _library_finds(found[0]) == _reader_finds(_library_story(root, URL), Search("needle"))
    # The end of the long word too, which a search's first word only has to end.
    _report, found = _search("bbbbbbbbbb after")
    assert _urls(found) == [URL]
    assert _library_finds(found[0]) == _reader_finds(_library_story(root, URL), Search("bbbbbbbbbb after"))


RUN = text_search.LONGEST_FOLDED_RUN


@pytest.mark.parametrize(
    "text, long",
    [
        pytest.param("", False, id="nothing"),
        pytest.param("a" * (RUN - 1), False, id="one short"),
        pytest.param("a" * RUN, True, id="at the start"),
        pytest.param("a" * (RUN - 1) + " ", False, id="one short before a space"),
        pytest.param("Before\n" + "a" * RUN, True, id="after a new line"),
        pytest.param("Before\n" + "a" * (RUN - 1) + " after", False, id="one short after a new line"),
        pytest.param("Before " + "a" * (RUN - 1) + "\u3000" + "a" * (RUN - 1), False, id="two short runs either side of a wide space"),
        pytest.param("Before\u0085" + "a" * RUN + " after", True, id="after a next-line character"),
        pytest.param("Before " + "a" * 40_000 + " after", True, id="far longer"),
    ],
)
def test_a_run_without_a_space_is_long_from_the_length_the_word_index_can_cut(text, long):
    assert text_search._has_long_run(text) is long
    assert long is any(len(run) >= RUN for run in regex.split(r"\s", text))


def test_a_chapter_of_long_runs_without_a_space_is_prepared_quickly():
    # Chinese and Japanese have no spaces, so a chapter of long paragraphs is a few long runs. Looking for a long run from every character of each took time with the square of its length: 1.7 s for a chapter of sixty 1,920-character paragraphs (measured 2026-12-10).
    text = ("\u4e00" * (RUN - 1000) + "\n") * 16
    started = time.perf_counter()
    prepared = text_search._prepared_chapter(1, "Chapter 1", text)
    took = time.perf_counter() - started
    assert prepared[2] is False
    assert took < 1.0


def test_a_search_for_a_word_longer_than_the_word_index_keeps_is_still_made(tmp_path):
    # 11,000 three-byte characters: the word index keeps the first 32,768 bytes of such a word, which ends in the middle of a character.
    root = _root(tmp_path)
    word = "\u4e00" * 11_000
    _write(root, "long.txt", _story_file(f"Before {word} after."))
    _add(root, URL, "long.txt")
    _write(root, "short.txt", _story_file("Nothing like it."))
    _add(root, OTHER_URL, "short.txt")
    # The one character alone reads the whole list of words, which must hold no word that was cut.
    for query in (word, f"{word} after", f"Before {word}", "一"):
        _report, found = _search(query)
        assert _urls(found) == [URL]
        assert _library_finds(found[0]) == _reader_finds(_library_story(root, URL), Search(query))


@pytest.fixture
def partners_afresh(monkeypatch):
    """Case partners worked out afresh in the test: whether to trust the regex library's list of cases not yet decided, and none yet matched by hand."""
    monkeypatch.setattr(text_search, "_case_list", text_search._UNDECIDED)
    monkeypatch.setattr(text_search, "_PARTNERS", {})


def _a_checked_release(monkeypatch) -> None:
    """Have the regex library installed say it is a release whose list of cases has been checked, whatever it is: the list is still checked against its matcher before it is used."""
    monkeypatch.setattr(regex, "__version__", sorted(text_search.VERIFIED_REGEX_RELEASES)[0])


def _matched_by_hand(monkeypatch) -> list[str]:
    """The characters whose case partners are found by matching from now on (not those already known)."""
    matched: list[str] = []
    real = text_search._partners_matched_by_hand

    def spy(character):
        if character not in text_search._PARTNERS:
            matched.append(character)
        return real(character)

    monkeypatch.setattr(text_search, "_partners_matched_by_hand", spy)
    return matched


def _list_asked(monkeypatch, change=None) -> list[int]:
    """The code points the regex library's list of cases is asked about from now on; ``change(code, cases)`` alters its answers."""
    asked: list[int] = []
    real = text_search._library_case_list()

    def listed(flags, code):
        asked.append(code)
        cases = real(flags, code)
        return change(code, cases) if change is not None else cases

    monkeypatch.setattr(text_search, "_library_case_list", lambda: listed)
    return asked


def test_case_is_asked_about_as_plain_text_is_matched_even_with_the_regex_library_set_to_fold_fully(monkeypatch, partners_afresh):
    # At the regex library's version 1, ignoring case, the ligature "\ufb05" matches "st" and "ST" too; plain text is matched at version 0, where it matches only itself and "\ufb06", and the word index must be asked about just those, whether they come from the library's list or from matching.
    monkeypatch.setattr(regex, "DEFAULT_VERSION", regex.VERSION1)
    _a_checked_release(monkeypatch)
    assert text_search.case_partners("\ufb05") == "\ufb05\ufb06"
    with text_search._PARTNERS_LOCK:
        assert text_search._trusted_case_list() is not None
        assert text_search._partners_matched_by_hand("\ufb05") == "\ufb05\ufb06"


def test_the_regex_librarys_own_list_of_cases_says_just_what_its_matcher_matches():
    # What VERIFIED_REGEX_RELEASES rests on, for the release installed when it is one of them: every character with more than one case matches by hand just what the list says; a sample of the rest match only themselves; each list starts with its character and names each other only both ways (the matcher's string searches ask it the other way round); and the check made before the list is used agrees. About 20 seconds.
    release = regex.__version__
    if release not in text_search.VERIFIED_REGEX_RELEASES:
        pytest.skip(f"regex {release} isn't in VERIFIED_REGEX_RELEASES: list it, and this test checks it.")
    listed = text_search._library_case_list()
    assert listed is not None
    flags = flags_for(FindOptions())
    codes = [code for code in range(0x110000) if not 0xD800 <= code <= 0xDFFF]
    every_character = "".join(chr(code) for code in codes)
    several = []
    odd = []
    for code in codes:
        cases = listed(flags, code)
        if not cases or cases[0] != code or None in cases or any(code not in listed(flags, other) for other in cases):
            odd.append(code)
        if len(cases) > 1:
            several.append(code)
    assert odd == []
    assert len(several) > 2900
    differ = [code for code in several if regex.compile(regex.escape(chr(code)), flags).findall(every_character) != sorted(chr(other) for other in listed(flags, code))]
    assert differ == []
    several_set = set(several)
    sample = random.Random(20261210).sample([code for code in codes if code not in several_set], 1500)
    not_alone = [code for code in sample if regex.compile(regex.escape(chr(code)), flags).findall(every_character) != [chr(code)]]
    assert not_alone == []
    assert text_search._case_list_agrees(listed)


def test_the_list_of_cases_is_checked_once_and_then_used(tmp_path, monkeypatch, partners_afresh):
    _a_checked_release(monkeypatch)
    checks = []
    real = text_search._case_list_agrees
    monkeypatch.setattr(text_search, "_case_list_agrees", lambda listed: checks.append(listed) or real(listed))
    asked = _list_asked(monkeypatch)
    matched = _matched_by_hand(monkeypatch)
    root = _root(tmp_path)
    _write(root, "story.txt", _story_file("A dragon rests.", "I rest too."))
    _add(root, URL, "story.txt")
    _finds_as_the_reader_does(root, "dragon", [URL])
    _finds_as_the_reader_does(root, "I rest", [URL])
    assert len(checks) == 1
    assert ord("I") in asked
    assert matched == []


def _dotted_and_dotless(root: Path) -> list[str]:
    """A story with "It was", one with "\u0131t was" (dotless i, which a case-insensitive capital I matches and the word index keeps as a letter of its own), and one with neither."""
    return _three_stories(root, "It was the dragon.", "\u0131t was the dragon.")


def test_on_a_regex_release_not_checked_case_partners_are_found_by_matching_and_the_search_still_narrows(tmp_path, monkeypatch, partners_afresh):
    monkeypatch.setattr(regex, "__version__", "2000.1.1")
    asked = _list_asked(monkeypatch)
    matched = _matched_by_hand(monkeypatch)
    root = _root(tmp_path)
    dotted, dotless, elsewhere = _dotted_and_dotless(root)
    assert _plan("It was").kind == "matching"
    handed = _handed_to_the_matcher(monkeypatch)
    _finds_as_the_reader_does(root, "It was", [dotted, dotless])
    assert elsewhere not in handed
    assert asked == []
    assert "I" in matched


@pytest.mark.parametrize("characters, narrows", [(64, True), (65, False)])
def test_on_a_regex_release_not_checked_a_search_with_more_new_characters_than_can_be_matched_quickly_isnt_narrowed(tmp_path, monkeypatch, partners_afresh, characters, narrows):
    monkeypatch.setattr(regex, "__version__", "2000.1.1")
    run = "".join(chr(0x4E00 + number) for number in range(characters))
    root = _root(tmp_path)
    story, elsewhere = _three_stories(root, f"Before {run} after.")
    matched = _matched_by_hand(monkeypatch)
    plan = _plan(run)
    assert plan.kind == ("matching" if narrows else "every chapter")
    assert len(matched) == (characters if narrows else 0)
    handed = _handed_to_the_matcher(monkeypatch)
    _finds_as_the_reader_does(root, run, [story])
    assert (elsewhere in handed) is not narrows


def test_without_the_regex_librarys_list_of_cases_partners_are_found_by_matching(tmp_path, monkeypatch, partners_afresh):
    _a_checked_release(monkeypatch)
    monkeypatch.setattr(text_search, "_library_case_list", lambda: None)
    matched = _matched_by_hand(monkeypatch)
    root = _root(tmp_path)
    dotted, dotless, elsewhere = _dotted_and_dotless(root)
    handed = _handed_to_the_matcher(monkeypatch)
    _finds_as_the_reader_does(root, "It was", [dotted, dotless])
    assert elsewhere not in handed
    assert "I" in matched


def test_a_list_of_cases_that_disagrees_with_the_matcher_isnt_trusted(tmp_path, monkeypatch, partners_afresh):
    # A list leaving dotless \u0131 out of capital I's cases, as no release does. Trusted, it would have "It was" looked up as it stands, and the word index would leave out "\u0131t was".
    _a_checked_release(monkeypatch)
    _list_asked(monkeypatch, change=lambda code, cases: [case for case in cases if not (code == ord("I") and case == 0x131)])
    matched = _matched_by_hand(monkeypatch)
    root = _root(tmp_path)
    dotted, dotless, _elsewhere = _dotted_and_dotless(root)
    _finds_as_the_reader_does(root, "It was", [dotted, dotless])
    assert "I" in matched


def test_a_list_of_cases_that_only_a_search_of_two_characters_disagrees_with_isnt_trusted(tmp_path, monkeypatch, partners_afresh):
    # The regex library compares one character with the text one way round, and a longer search the other way (its string searches), which agree only while its list of cases says the same both ways. Faked here, a release where they don't: one capital I matches I and i, as its list says, while "II" still matches dotless "ıı". Trusted, the list would have "It was" looked up as it stands, and the word index would leave out "ıt was", which Find matches.
    _a_checked_release(monkeypatch)
    _list_asked(monkeypatch, change=lambda code, cases: [case for case in cases if not (code == ord("I") and case == 0x131)])
    real = text_search.pattern_for
    monkeypatch.setattr(text_search, "pattern_for", lambda text, options: "(?-i:[Ii])" if text == "I" else real(text, options))
    matched = _matched_by_hand(monkeypatch)
    root = _root(tmp_path)
    dotted, dotless, _elsewhere = _dotted_and_dotless(root)
    _finds_as_the_reader_does(root, "It was", [dotted, dotless])
    assert "I" in matched


def test_a_case_the_word_index_folds_differently_is_still_found(tmp_path):
    # Georgian capitals: the regex library's case-insensitive matching says U+1C90 is the capital of U+10D0; SQLite's word index keeps them as different words.
    root = _root(tmp_path)
    _write(root, "georgian.txt", _story_file("Word ᲐᲑ here."))
    _add(root, URL, "georgian.txt")
    _report, found = _search("აბ")
    assert _urls(found) == [URL]
    _report, found = _search("აბ", match_case=True)
    assert found == []


@pytest.mark.parametrize("query, options, kind", [
    ("dragon", FindOptions(), "matching"),
    ("ragon res", FindOptions(), "matching"),
    ("Dragon sleeps", FindOptions(match_case=True), "matching"),
    # ſ, s and S all fold to s in the word index too.
    ("\u017fleeps", FindOptions(), "matching"),
    # A Georgian letter: its capital, which a case-insensitive search matches, the word index keeps as another word.
    ("\u10d0", FindOptions(), "every chapter"),
    ("\u10d0", FindOptions(match_case=True), "always searched"),
    # Cut at the capital I, whose partners include dotless \u0131, and at the Georgian letter: the rest is looked up.
    ("I rest", FindOptions(), "matching"),
    ("\u10d0 dragon", FindOptions(), "matching"),
    ("Igriffin", FindOptions(), "always searched"),
    ("griffin", FindOptions(), "always searched"),
    ("drag.n", FindOptions(regular_expression=True), "every chapter"),
    ("...", FindOptions(), "every chapter"),
    ("dragon \ud800", FindOptions(), "every chapter"),
], ids=["word", "pieces", "match case", "long s", "georgian", "georgian match case", "capital i", "georgian and a word", "capital i and no such word", "no such word", "regex", "no words", "half a pair"])
def test_which_chapters_the_word_index_lets_through(tmp_path, query, options, kind):
    root = _root(tmp_path)
    _write(root, "story.txt", _story_file("A dragon rests by the lake.", "The Dragon sleeps."))
    _add(root, URL, "story.txt")
    _search("dragon")
    with StoryTextIndex() as index:
        assert text_search._plan_for(index._connection, Search(query, options)).kind == kind


def test_one_thread_or_eight_find_the_same(tmp_path):
    root = _root(tmp_path)
    for number in range(12):
        _write(root, f"s{number}.txt", _story_file(*(["A dragon flies."] * (number + 1)), "The end."))
        _add(root, f"https://example.com/{number}", f"s{number}.txt", title=f"Story {number % 4}")
    _report, one = _search("dragon", workers=1)
    _report, eight = _search("dragon", workers=8)
    assert len(one) == 12
    assert one == eight
    # Most matches first, then by title.
    assert [story.count for story in one] == sorted((story.count for story in one), reverse=True)


def test_matches_in_one_paragraph_are_counted_and_listed_once(tmp_path):
    root = _root(tmp_path)
    _write(root, "twelve.txt", _story_file("dragon " * 12))
    _add(root, URL, "twelve.txt")
    _write(root, "many.txt", _story_file("dragon " * 1_500))
    _add(root, OTHER_URL, "many.txt")
    _report, found = _search("dragon")
    by_url = {story.url: story for story in found}
    assert by_url[URL].count == 12
    assert by_url[URL].count_in_words() == "12 matches"
    assert len(by_url[URL].rows) == 1
    assert by_url[OTHER_URL].count == COUNT_LIMIT
    assert by_url[OTHER_URL].count_in_words() == "1,000 or more matches"
    assert len(by_url[OTHER_URL].rows) == 1
    # Counted to the limit, the story's rows are still the reader's first three.
    for url in (URL, OTHER_URL):
        assert _library_finds(by_url[url]) == _reader_finds(_library_story(root, url), Search("dragon"))


def test_the_rows_of_a_story_with_a_thousand_matches_before_its_second_paragraph_are_still_found(tmp_path):
    root = _root(tmp_path)
    _write(root, "story.txt", _story_file("dragon " * 1_200, "One more dragon.", "And a dragon again.", "A last dragon."))
    _add(root, URL, "story.txt")
    _report, found = _search("dragon")
    assert len(found[0].rows) == 3
    assert _library_finds(found[0]) == _reader_finds(_library_story(root, URL), Search("dragon"))


@pytest.mark.parametrize("query, words, narrows", [
    ("zq", 1000, True),
    ("zq", 1001, False),
    ("xx zq", 1000, True),
    ("xx zq", 1001, False),
], ids=["one word, 1,000", "one word, 1,001", "last word, 1,000", "last word, 1,001"])
def test_a_piece_of_more_than_a_thousand_words_does_not_narrow_the_search(tmp_path, query, words, narrows):
    root = _root(tmp_path)
    _write(root, "words.txt", _story_file("xx " + " ".join(f"zq{number:04d}" for number in range(words))))
    _add(root, URL, "words.txt")
    _report, found = _search(query)
    assert _urls(found) == [URL]
    plan = _plan(query)
    assert ('"zq0000"' in plan.expression) is narrows
    if query == "zq":
        assert (plan.kind == plan.EVERY_CHAPTER) is not narrows


# ── a search cut where the word index folds otherwise ────────────


@pytest.mark.parametrize("query, texts, found", [
    # Dotless ı, which a case-insensitive capital I matches, is a letter of its own to the word index.
    ("It was", ["It was the dragon.", "ıt was the dragon."], [0, 1]),
    # Joined on at both ends of the part between the cuts.
    ("Idragon restsI", ["The ıdragon restsı here.", "A dragon rests."], [0]),
    # A part of one word, joined on at its end.
    ("dragonIs", ["The dragonıs sleep.", "A dragon is here."], [0]),
], ids=["it was", "both ends joined", "one word joined"])
def test_a_search_cut_where_the_word_index_folds_otherwise_finds_what_the_reader_finds(tmp_path, monkeypatch, query, texts, found):
    root = _root(tmp_path)
    urls = _three_stories(root, *texts)
    assert _plan(query).kind == "matching"
    handed = _handed_to_the_matcher(monkeypatch)
    _finds_as_the_reader_does(root, query, [urls[number] for number in found])
    assert urls[-1] not in handed


def test_a_part_repeated_thousands_of_times_is_looked_up_once(tmp_path, monkeypatch):
    query = "Idragon" * 2800
    assert len(query) <= LONGEST_SEARCH
    root = _root(tmp_path)
    story, elsewhere = _three_stories(root, "A dragon rests. " + query + " after.")
    containing = _calls(monkeypatch, "_terms_containing")
    assert _plan(query).kind == "matching"
    assert containing == [("_terms_containing", "dragon")]
    handed = _handed_to_the_matcher(monkeypatch)
    _finds_as_the_reader_does(root, query, [story])
    assert elsewhere not in handed


def test_a_group_of_words_two_lookups_find_is_kept_and_counted_once(tmp_path, monkeypatch):
    # "dragon" is the only word of this library that "dragon" ends or begins, so the first part's two lookups find the same group. Kept once, it leaves the second of two single words for the part after the cut.
    monkeypatch.setattr(text_search, "MOST_SINGLE_WORDS", 2)
    root = _root(tmp_path)
    _three_stories(root, "The dragon rests by the lake.")
    plan = _plan("dragon dragonIrests")
    assert plan.kind == "matching"
    assert _groups_of(plan) == [["dragon"], ["rests"]]


def test_a_search_cut_into_many_parts_reads_the_whole_list_of_words_no_more_than_four_times(tmp_path, monkeypatch):
    query = "I".join(["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "juliet", "kilo", "lima", "mike"])
    root = _root(tmp_path)
    story, elsewhere = _three_stories(root, "Said: " + query + ", and more.")
    scans = _calls(monkeypatch, "_terms_containing", "_terms_ending")
    assert _plan(query).kind == "matching"
    assert len(scans) == text_search.MOST_WORD_LIST_SCANS
    handed = _handed_to_the_matcher(monkeypatch)
    _finds_as_the_reader_does(root, query, [story])
    assert elsewhere not in handed


# ── what one search may ask of the word index ────────────────────


def test_a_search_looks_up_the_words_a_word_must_begin_no_more_than_thirty_two_times(tmp_path, monkeypatch):
    query = "I".join(f"dragon p{number:03d}" for number in range(40))
    root = _root(tmp_path)
    story, elsewhere = _three_stories(root, "So: " + query + " here.")
    starting = _calls(monkeypatch, "_terms_starting")
    assert _plan(query).kind == "matching"
    assert len(starting) == text_search.MOST_PREFIX_LOOKUPS
    handed = _handed_to_the_matcher(monkeypatch)
    _finds_as_the_reader_does(root, query, [story])
    assert elsewhere not in handed


def test_words_in_groups_stay_within_two_thousand_and_a_group_past_them_is_left_out_whole(tmp_path, monkeypatch):
    # Three last words that each begin about 801 words of the list: the third group doesn't fit.
    query = "x qaIx qbIx qc"
    root = _root(tmp_path)
    words = " ".join(f"{prefix}{number:03d}" for prefix in ("qa", "qb", "qc") for number in range(800))
    story, _words, elsewhere = _three_stories(root, f"So {query} here.", words)
    plan = _plan(query)
    assert plan.kind == "matching"
    groups = _groups_of(plan)
    assert sum(len(group) for group in groups if len(group) > 1) <= text_search.MOST_GROUPED_TERMS
    kept = {term for group in groups for term in group}
    assert {"qa000", "qa799", "qaix", "qb000", "qb799", "qbix"} <= kept
    assert not [term for term in kept if term.startswith("qc")]
    handed = _handed_to_the_matcher(monkeypatch)
    _finds_as_the_reader_does(root, query, [story])
    assert elsewhere not in handed


def test_a_search_asks_for_no_more_than_four_thousand_single_words(tmp_path, monkeypatch):
    words = ["".join(letters) for letters in itertools.islice(itertools.product("abcdefghijklmnopqrstuvwxyz", repeat=3), 4100)]
    query = " ".join(words)
    root = _root(tmp_path)
    story, elsewhere = _three_stories(root, query)
    plan = _plan(query, match_case=True)
    assert plan.kind == "matching"
    assert len([group for group in _groups_of(plan) if len(group) == 1]) == text_search.MOST_SINGLE_WORDS
    handed = _handed_to_the_matcher(monkeypatch)
    _finds_as_the_reader_does(root, query, [story], match_case=True)
    assert elsewhere not in handed


def test_a_group_of_words_with_more_bytes_than_a_search_may_keep_is_left_out_whole(tmp_path, monkeypatch):
    # 40 words of about 7,000 letters that begin "pz": 280,160 bytes, more than MOST_EXPANSION_BYTES.
    long_words = [f"pz{number:02d}" + "a" * 7000 for number in range(40)]
    root = _root(tmp_path)
    story, elsewhere = _three_stories(root, "A dragon " + " ".join(long_words) + " here.")
    plan = _plan("dragon pz")
    assert plan.kind == "matching"
    assert not [term for group in _groups_of(plan) for term in group if term.startswith("pz")]
    with StoryTextIndex() as index:
        assert text_search._terms_starting(index._connection, "pz", 280_000) is None
        assert len(text_search._terms_starting(index._connection, "pz", 290_000)) == 40
    handed = _handed_to_the_matcher(monkeypatch)
    _finds_as_the_reader_does(root, "dragon pz", [story])
    assert elsewhere not in handed


def test_the_bytes_of_words_a_search_keeps_are_counted_across_all_its_lookups(tmp_path, monkeypatch):
    # Two groups of about 150,000 bytes: each fits MOST_EXPANSION_BYTES alone, and not both. The second is left out whole.
    query = "dragon paIdragon pb"
    first_group = [f"pa{number:02d}" + "a" * 5996 for number in range(25)]
    second_group = [f"pb{number:02d}" + "b" * 5996 for number in range(25)]
    root = _root(tmp_path)
    story, elsewhere = _three_stories(root, f"So {query} here.\n\n" + " ".join(first_group) + "\n\n" + " ".join(second_group))
    plan = _plan(query)
    assert plan.kind == "matching"
    kept = {term for group in _groups_of(plan) for term in group}
    assert set(first_group) <= kept
    assert not [term for term in kept if term.startswith("pb")]
    handed = _handed_to_the_matcher(monkeypatch)
    _finds_as_the_reader_does(root, query, [story])
    assert elsewhere not in handed


def test_a_regular_expression_that_runs_away_stops_the_library_search_and_says_why(tmp_path, monkeypatch):
    monkeypatch.setattr(text_search, "STORY_TIME_LIMIT_SECONDS", 0.3)
    root = _root(tmp_path)
    _write(root, "story.txt", _story_file("a" * 40 + "!"))
    _add(root, URL, "story.txt")
    started = time.monotonic()
    with pytest.raises(TookTooLong, match=re.escape("matching took more than 0.3 seconds in one story without finishing. A regular expression that matches almost everything")):
        _search(r"(a|aa)+$", regular_expression=True)
    assert time.monotonic() - started < 10


def test_plain_text_that_runs_out_of_time_in_a_story_says_to_try_a_shorter_or_more_specific_search(tmp_path, monkeypatch):
    # No time at all, so the first story matched runs out of it before it starts.
    monkeypatch.setattr(text_search, "STORY_TIME_LIMIT_SECONDS", 0)
    root = _root(tmp_path)
    _write(root, "story.txt", _story_file("A cat sat."))
    _add(root, URL, "story.txt")
    with pytest.raises(TookTooLong, match=re.escape("The search stopped: matching took more than 0 seconds in one story without finishing. Try a shorter or more specific search.")):
        _search("cat")


def test_a_search_can_be_cancelled(tmp_path):
    root = _root(tmp_path)
    _write(root, "story.txt", _story_file("A dragon."))
    _add(root, URL, "story.txt")
    library_index = LibraryIndex.load()
    with StoryTextIndex() as index:
        with pytest.raises(text_search.SearchCancelled):
            index.bring_up_to_date(library_index, cancelled=lambda: True)
        report = index.bring_up_to_date(library_index)
        with pytest.raises(text_search.SearchCancelled):
            index.search(Search("dragon"), library_index, report.roots, cancelled=lambda: True)


def test_a_search_cancelled_while_it_is_planned_doesnt_go_on_to_ask_the_word_index(tmp_path, monkeypatch):
    root = _root(tmp_path)
    _write(root, "story.txt", _story_file("A dragon."))
    _add(root, URL, "story.txt")
    asked = []
    real = StoryTextIndex._fill_candidates
    monkeypatch.setattr(StoryTextIndex, "_fill_candidates", staticmethod(lambda connection, plan: asked.append(plan) or real(connection, plan)))
    library_index = LibraryIndex.load()
    with StoryTextIndex() as index:
        report = index.bring_up_to_date(library_index)
        with pytest.raises(text_search.SearchCancelled):
            index.search(Search("dragon"), library_index, report.roots, cancelled=lambda: True)
    assert asked == []


SLOW_STATEMENT = "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 3000000) SELECT count(*) FROM n"
"""Some millions of SQLite's steps, as a big word index search can take."""


def test_a_stop_while_the_word_index_is_asked_interrupts_what_it_is_doing(tmp_path, monkeypatch):
    root = _root(tmp_path)
    _write(root, "story.txt", _story_file("A dragon."))
    _add(root, URL, "story.txt")
    library_index = LibraryIndex.load()
    stopped = threading.Event()
    finished = []
    progress = []
    real = StoryTextIndex._fill_candidates

    def slow_candidates(connection, plan):
        plan = real(connection, plan)
        stopped.set()
        connection.execute(SLOW_STATEMENT).fetchone()
        finished.append(True)
        return plan

    monkeypatch.setattr(StoryTextIndex, "_fill_candidates", staticmethod(slow_candidates))
    with StoryTextIndex() as index:
        report = index.bring_up_to_date(library_index)
        with pytest.raises(text_search.SearchCancelled):
            index.search(Search("dragon"), library_index, report.roots, cancelled=stopped.is_set, progress=lambda done, total: progress.append(done))
        assert finished == []
        assert progress == []
        assert not index._connection.in_transaction
        # SQLite no longer asks: the next search, not stopped, runs to the end on the same connection.
        monkeypatch.setattr(StoryTextIndex, "_fill_candidates", staticmethod(real))
        assert _urls(index.search(Search("dragon"), library_index, report.roots)) == [URL]


def _word_count(word: str) -> int:
    with closing(sqlite3.connect(default_db_path())) as connection:
        chapters = connection.execute("SELECT count(*) FROM words WHERE words MATCH ?", (f'"{word}"',)).fetchone()[0]
        listed = connection.execute("SELECT count(*) FROM terms WHERE term = ?", (word,)).fetchone()[0]
    return chapters + listed


def test_a_stop_while_a_story_is_stored_keeps_the_stories_stored_before_and_nothing_of_that_one(tmp_path, monkeypatch):
    root = _root(tmp_path)
    words = " ".join(f"word{number}" for number in range(400))
    texts = ["An amber dragon.", f"A basalt dragon, and {words}.", "A cobalt dragon."]
    urls = []
    for number, text in enumerate(texts):
        _write(root, f"s{number}.txt", _story_file(text))
        urls.append(f"https://example.com/{number}")
        _add(root, urls[-1], f"s{number}.txt")
    # Asked every 500 steps: the second story's words, put in the list of words by one statement of thousands of steps at the end of its write, are where the stop lands, after everything else of it was written.
    monkeypatch.setattr(text_search, "PROGRESS_STEPS", 500)
    stopped = threading.Event()
    statements: list[str] = []
    stored = []
    real = StoryTextIndex._store_story

    def store(self, story, read, force):
        if story.url == urls[1]:
            stopped.set()
            self._connection.set_trace_callback(statements.append)
        stored.append(story.url)
        return real(self, story, read, force)

    monkeypatch.setattr(StoryTextIndex, "_store_story", store)
    library_index = LibraryIndex.load()
    with StoryTextIndex() as index:
        with pytest.raises(text_search.SearchCancelled):
            index.bring_up_to_date(library_index, cancelled=stopped.is_set)
        index._connection.set_trace_callback(None)
        assert stored == urls[:2]
        assert any(statement.startswith("INSERT INTO chapters") for statement in statements)
        assert any(statement.startswith("INSERT OR IGNORE INTO terms") for statement in statements)
        assert not index._connection.in_transaction
        assert _stories_kept(root) == 1
        assert _word_count("amber") == 2
        assert _word_count("basalt") == 0
        assert _word_count("word123") == 0
        with closing(sqlite3.connect(default_db_path())) as connection:
            assert connection.execute("SELECT count(*) FROM chapters").fetchone()[0] == 1
            connection.execute("INSERT INTO words (words) VALUES ('integrity-check')")
        # The same index, brought up to date again with nothing to stop it: it reads only what wasn't stored.
        monkeypatch.setattr(StoryTextIndex, "_store_story", real)
        report = index.bring_up_to_date(library_index)
        assert report.read == 2
        assert _urls(index.search(Search("word123"), library_index, report.roots)) == [urls[1]]


def test_a_stop_that_interrupts_the_rollback_too_leaves_no_transaction_open(tmp_path, monkeypatch):
    root = _root(tmp_path)
    urls = []
    for number, text in enumerate(["An amber dragon.", "A basalt dragon."]):
        _write(root, f"s{number}.txt", _story_file(text))
        urls.append(f"https://example.com/{number}")
        _add(root, urls[-1], f"s{number}.txt")
    # Asked at every step: the stop lands in the first SELECT of the second story's write, which SQLite doesn't roll back by itself, and again in the ROLLBACK.
    monkeypatch.setattr(text_search, "PROGRESS_STEPS", 1)
    stopped = threading.Event()
    real = StoryTextIndex._rows_for

    def rows_for(self, root_key, url):
        if url == urls[1] and self._connection.in_transaction:
            stopped.set()
        return real(self, root_key, url)

    monkeypatch.setattr(StoryTextIndex, "_rows_for", rows_for)
    library_index = LibraryIndex.load()
    with StoryTextIndex() as index:
        with pytest.raises(text_search.SearchCancelled):
            index.bring_up_to_date(library_index, cancelled=stopped.is_set)
        assert not index._connection.in_transaction
        report = index.bring_up_to_date(library_index)
    assert report.read == 1
    assert _stories_kept(root) == 2


def test_an_interrupted_statement_is_known_as_one_where_python_doesnt_name_sqlites_errors():
    # Python 3.10 has no sqlite_errorname: the name comes from SQLite's message, as it is for the other errors.
    error = sqlite3.OperationalError("interrupted")
    assert getattr(error, "sqlite_errorname", None) is None
    assert text_search._error_name(error) == "SQLITE_INTERRUPT"


def test_a_story_the_library_index_given_doesnt_list_isnt_searched(tmp_path):
    root = _root(tmp_path)
    _write(root, "one.txt", _story_file("A dragon."))
    _add(root, URL, "one.txt")
    # The library index as a search read it, before another story was added to the library and read into the index (by another copy of Ficary, or as it downloaded).
    read_before = LibraryIndex.load()
    _write(root, "two.txt", _story_file("Another dragon."))
    _add(root, OTHER_URL, "two.txt", title="Added Meanwhile")
    _search("dragon")
    with StoryTextIndex() as index:
        found = index.search(Search("dragon"), read_before, [_key(root)])
    assert _urls(found) == [URL]


def test_a_first_match_in_no_paragraph_is_said_as_a_blank_line_not_as_a_later_row(tmp_path):
    root = _root(tmp_path)
    _write(root, "story.txt", _story_file("A dragon here."))
    _add(root, URL, "story.txt")
    heading = _library_story(root, URL).source().chapter_heading(1)
    # The empty line after the heading, then the dragon: the first match is in no paragraph.
    _report, found = _search(r"^\n|dragon", regular_expression=True)
    [story] = found
    assert story.first_label == f"{heading}: blank line"
    [row] = story.rows
    assert row.line.match_start > story.first.start
    assert story.first_label != row.label
    _report, found = _search("dragon")
    [story] = found
    assert story.first_label == story.rows[0].label == f"{heading}: A dragon here."


def test_an_index_opened_only_if_it_is_there_is_never_made(tmp_path):
    # A folder name with characters a file address writes otherwise.
    path = tmp_path / "a b#c%d&e'f" / "library-find.db"
    with pytest.raises(SearchIndexError):
        StoryTextIndex(path, create=False)
    assert not path.exists()
    assert not path.parent.exists()
    StoryTextIndex(path).close()
    with StoryTextIndex(path, create=False) as index:
        assert index._connection.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone() == (SCHEMA_VERSION,)


class _SaysItIsThere(type(Path())):
    """A path that says it is there whether or not it is: the index deleted between a look at it and its opening."""

    def exists(self, *args, **kwargs) -> bool:
        return True


def test_a_downloaded_story_doesnt_make_the_index_again_when_it_was_deleted_a_moment_before(tmp_path, monkeypatch):
    from ficary.cli import _refresh_library_search_for

    root = _root(tmp_path)
    _write(root, "story.txt", _story_file("A dragon."))
    _add(root, URL, "story.txt")
    gone = default_db_path()
    assert not gone.exists()
    monkeypatch.setattr(text_search, "default_db_path", lambda: _SaysItIsThere(gone))
    _refresh_library_search_for(LibraryIndex.load(), root.resolve(), URL)
    assert not os.path.exists(gone)


@pytest.mark.skipif(not text_search.can_reset_damaged_index(), reason="SQLite's reset needs Python 3.12")
def test_a_stopped_search_never_empties_a_damaged_index(tmp_path):
    path = default_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"not a database at all " * 200)
    before = path.read_bytes()
    ran = []
    with pytest.raises(text_search.SearchCancelled):
        using_index(ran.append, cancelled=lambda: True)
    assert path.read_bytes() == before
    assert ran == []


@pytest.mark.skipif(not text_search.can_reset_damaged_index(), reason="SQLite's reset needs Python 3.12")
def test_a_search_stopped_while_a_damaged_index_is_emptied_doesnt_go_on_to_read_the_library(tmp_path):
    path = default_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"not a database at all " * 200)
    asked = []
    ran = []

    def cancelled() -> bool:
        # Not before the emptying, and stopped by the time it is done.
        asked.append(True)
        return len(asked) > 1

    with pytest.raises(text_search.SearchCancelled):
        using_index(ran.append, cancelled=cancelled)
    assert len(asked) == 2
    assert ran == []


# ── keeping current ──────────────────────────────────────────────


def test_the_first_search_reads_every_story_and_the_next_reads_none(tmp_path):
    root = _root(tmp_path)
    _write(root, "one.txt", _story_file("A dragon."))
    _add(root, URL, "one.txt")
    _write(root, "two.txt", _story_file("Another dragon."))
    _add(root, OTHER_URL, "two.txt")
    report, found = _search("dragon")
    assert (report.stories, report.read) == (2, 2)
    assert len(found) == 2
    report, found = _search("dragon")
    assert (report.stories, report.read) == (2, 0)
    assert len(found) == 2


def test_a_changed_story_is_read_again_and_its_old_words_are_gone_from_the_word_index(tmp_path):
    root = _root(tmp_path)
    path = _write(root, "story.txt", _story_file("A dragon rests by the lake."))
    _add(root, URL, "story.txt")
    _report, found = _search("dragon")
    assert _urls(found) == [URL]
    path.write_text(_story_file("A griffin rests by the sea, and more."), encoding="utf-8")
    report, found = _search("dragon")
    assert report.read == 1
    assert found == []
    assert _chapters_with_word("dragon") == []
    assert len(_chapters_with_word("griffin")) == 1
    _report, found = _search("griffin")
    assert _urls(found) == [URL]


def test_a_story_rewritten_in_place_at_the_same_size_is_read_again(tmp_path):
    root = _root(tmp_path)
    path = _write(root, "story.txt", _story_file("A dragon rests."))
    _add(root, URL, "story.txt")
    _search("dragon")
    later = path.stat().st_mtime_ns + 5_000_000_000
    path.write_text(_story_file("A griffin naps."), encoding="utf-8")
    os.utime(path, ns=(later, later))
    report, found = _search("griffin")
    assert report.read == 1
    assert _urls(found) == [URL]


@pytest.mark.skipif(os.name == "nt", reason="Windows keeps no change time, so a file rewritten in place with its time put back isn't noticed there (text_search._stamp)")
def test_a_story_rewritten_in_place_at_the_same_size_with_its_time_put_back_is_read_again(tmp_path):
    # Its size, modification time and number on the disk all as they were: only the time it last changed, which no program can put back, says it has.
    root = _root(tmp_path)
    path = _write(root, "story.txt", _story_file("A dragon rests."))
    _add(root, URL, "story.txt")
    _search("dragon")
    before = path.stat()
    path.write_text(_story_file("A wyvern rests."), encoding="utf-8")
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    after = path.stat()
    assert (after.st_size, after.st_mtime_ns, after.st_ino) == (before.st_size, before.st_mtime_ns, before.st_ino)
    assert after.st_ctime_ns != before.st_ctime_ns
    report, found = _search("wyvern")
    assert report.read == 1
    assert _urls(found) == [URL]
    _report, found = _search("dragon")
    assert found == []


@pytest.mark.parametrize("change_time_kept", [True, False], ids=["with its change time", "without it, as on Windows"])
def test_a_story_saved_over_by_a_new_file_of_the_same_size_with_its_time_put_back_is_read_again(tmp_path, monkeypatch, change_time_kept):
    # Written new and renamed into place, as most programs save: its number on the disk is another, even where its change time isn't kept.
    monkeypatch.setattr(text_search, "CHANGE_TIME_IS_KEPT", change_time_kept)
    root = _root(tmp_path)
    path = _write(root, "story.txt", _story_file("A dragon rests."))
    _add(root, URL, "story.txt")
    _search("dragon")
    before = path.stat()
    os.replace(_write(root, "story.txt.new", _story_file("A wyvern rests.")), path)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert (path.stat().st_size, path.stat().st_mtime_ns) == (before.st_size, before.st_mtime_ns)
    report, found = _search("wyvern")
    assert report.read == 1
    assert _urls(found) == [URL]
    _report, found = _search("dragon")
    assert found == []


def test_a_story_copied_to_a_new_place_is_found_there_without_being_read_again_and_stays_so(tmp_path):
    # A copy is another file on the disk: the index keeps its stamp once it has seen the bytes are the same, so the next search doesn't look at them again.
    root = _root(tmp_path)
    path = _write(root, "a/story.txt", _story_file("A dragon rests."))
    _add(root, URL, "a/story.txt")
    _search("dragon")
    copy = root / "b" / "story.txt"
    copy.parent.mkdir()
    copy.write_bytes(path.read_bytes())
    path.unlink()
    _add(root, URL, "b/story.txt")
    report, found = _search("dragon")
    assert (report.read, report.moved) == (0, 1)
    assert found[0].relpath == "b/story.txt"
    report, _found = _search("dragon")
    assert (report.read, report.moved) == (0, 0)


def test_a_story_only_touched_is_not_read_again(tmp_path):
    root = _root(tmp_path)
    path = _write(root, "story.txt", _story_file("A dragon rests."))
    _add(root, URL, "story.txt")
    _search("dragon")
    later = path.stat().st_mtime_ns + 5_000_000_000
    os.utime(path, ns=(later, later))
    report, found = _search("dragon")
    assert (report.read, report.moved) == (0, 1)
    assert _urls(found) == [URL]
    report, _found = _search("dragon")
    assert (report.read, report.moved) == (0, 0)


def test_reading_every_story_again_puts_right_the_text_an_older_reader_kept(tmp_path, monkeypatch):
    # What --populate-search is for: text kept by a reader that has changed since without TEXT_VERSION being bumped.
    root = _root(tmp_path)
    _write(root, "story.txt", _story_file("A dragon rests."))
    _add(root, URL, "story.txt")
    real = text_search._read_chapters
    with monkeypatch.context() as older_reader:
        older_reader.setattr(text_search, "_read_chapters", lambda story: [(number, heading, text.upper()) for number, heading, text in real(story)])
        _search("dragon")
    readers_text = list(_reader_texts(_library_story(root, URL)).values())
    assert _stored_texts(URL) != readers_text
    with StoryTextIndex() as index:
        assert index.bring_up_to_date(LibraryIndex.load(), force=True).read == 1
    assert _stored_texts(URL) == readers_text
    _report, found = _search("dragon", match_case=True)
    assert _urls(found) == [URL]


def test_a_new_title_reads_the_story_again(tmp_path):
    # A file from another program is read with the library's title as a hint, so its text can change with it.
    root = _root(tmp_path)
    _write(root, "bare.txt", "A dragon rests.\n\nThe dragon sleeps.\n")
    _add(root, URL, "bare.txt", title="First Name")
    report, found = _search("First Name")
    assert report.read == 1
    assert _urls(found) == [URL]
    _add(root, URL, "bare.txt", title="Second Name")
    report, found = _search("Second Name")
    assert report.read == 1
    assert _urls(found) == [URL]
    assert found[0].title == "Second Name"
    _report, found = _search("First Name")
    assert found == []


def test_a_moved_story_is_found_at_its_new_place_without_being_read_again(tmp_path, monkeypatch):
    root = _root(tmp_path)
    path = _write(root, "a/story.txt", "A dragon rests.\n\nThe dragon sleeps.\n")
    _add(root, URL, "a/story.txt")
    _search("dragon")
    (root / "b").mkdir()
    os.replace(path, root / "b" / "renamed.txt")
    _add(root, URL, "b/renamed.txt")
    reads = []
    real = text_search._read_chapters
    monkeypatch.setattr(text_search, "_read_chapters", lambda story: reads.append(story.relpath) or real(story))
    report, found = _search("dragon")
    assert reads == []
    assert (report.moved, report.read) == (1, 0)
    assert found[0].relpath == "b/renamed.txt"
    # What is kept is still what the reader reads from the new place.
    assert _stored_texts(URL) == list(_reader_texts(_library_story(root, URL)).values())


@pytest.mark.parametrize("change", ["text", "kind", "title"])
def test_a_move_noted_after_another_copy_read_the_story_again_leaves_what_that_copy_stored(tmp_path, monkeypatch, change):
    # This copy finds the same file at a new place and goes to note the move; meanwhile another copy, with a newer library, reads the story again at a third place, changed (its text, its kind of file, or its title). The move noted mustn't undo what the other copy stored.
    root = _root(tmp_path)
    first = _write(root, "a/story.txt", _story_file("A dragon rests."))
    _add(root, URL, "a/story.txt")
    _search("dragon")
    second = root / "b" / "story.txt"
    second.parent.mkdir()
    os.replace(first, second)
    _add(root, URL, "b/story.txt")
    older = LibraryIndex.load()
    third = root / "c" / ("story.html" if change == "kind" else "story.txt")
    real = StoryTextIndex._note_move

    def meanwhile(self, row, story, now):
        third.parent.mkdir()
        os.replace(second, third)
        if change == "text":
            third.write_text(_story_file("A griffin naps somewhere else."), encoding="utf-8")
        _add(root, URL, third.relative_to(root).as_posix(), title="Another Title" if change == "title" else "A Story")
        with StoryTextIndex() as other:
            assert other.bring_up_to_date(LibraryIndex.load()).read == 1
        real(self, row, story, now)

    monkeypatch.setattr(StoryTextIndex, "_note_move", meanwhile)
    with StoryTextIndex() as index:
        assert index.bring_up_to_date(older).moved == 1
    with closing(sqlite3.connect(default_db_path())) as connection:
        assert connection.execute("SELECT relpath FROM stories WHERE url = ?", (URL,)).fetchone() == (third.relative_to(root).as_posix(),)


@pytest.mark.parametrize(
    ("newer", "change_time_kept"),
    [("moved on", True), ("linked on", False), ("copied back", True)],
)
def test_a_move_noted_after_another_copy_noted_a_newer_one_leaves_the_newer_one(tmp_path, monkeypatch, newer, change_time_kept):
    # This copy finds the same file at a new place and goes to note the move; meanwhile another copy, with a newer library, notes a newer place without reading the story: the file moved on to a third place; a second name for the same file made at a third place (a hard link), which where the time a file last changed isn't kept (Windows) has the very stamp this copy compared, so that only its place tells the two apart; or a copy of the file put back at its old place, where only its stamp tells them apart. The move noted late mustn't undo the newer one: a search would name a place that is gone, or that the other copy's library doesn't list.
    monkeypatch.setattr(text_search, "CHANGE_TIME_IS_KEPT", change_time_kept)
    root = _root(tmp_path)
    first = _write(root, "a/story.txt", _story_file("A dragon rests."))
    _add(root, URL, "a/story.txt")
    _search("dragon")
    second = root / "b" / "story.txt"
    second.parent.mkdir()
    os.replace(first, second)
    _add(root, URL, "b/story.txt")
    older = LibraryIndex.load()
    newest = first if newer == "copied back" else root / "c" / "story.txt"
    real = StoryTextIndex._note_move
    others = []

    def meanwhile(self, row, story, now):
        if not others:
            others.append("the other copy")
            if newer == "moved on":
                newest.parent.mkdir()
                os.replace(second, newest)
            elif newer == "linked on":
                newest.parent.mkdir()
                os.link(second, newest)
            else:
                shutil.copy2(second, newest)
            _add(root, URL, newest.relative_to(root).as_posix())
            with StoryTextIndex() as other:
                report = other.bring_up_to_date(LibraryIndex.load())
            assert (report.moved, report.read) == (1, 0)
        real(self, row, story, now)

    monkeypatch.setattr(StoryTextIndex, "_note_move", meanwhile)
    with StoryTextIndex() as index:
        assert index.bring_up_to_date(older).moved == 1
        row = index._rows_for(_key(root), URL)
    assert row.relpath == newest.relative_to(root).as_posix()
    assert row.stamp == text_search._stamp(os.stat(newest))


def test_a_move_noted_after_the_file_at_the_new_place_went_again_leaves_the_story_where_it_is(tmp_path, monkeypatch):
    # This copy finds a copy of the story's file at a new place, where its library now lists it, and goes to note the move; meanwhile the copy is taken away again and the library lists the old place once more, where another copy finds the story unchanged and writes nothing. The index's row is as this copy compared it, but the file at the new place isn't: noted, a search would name a place that is gone, over a row that is still what is on disk.
    root = _root(tmp_path)
    first = _write(root, "a/story.txt", _story_file("A dragon rests."))
    _add(root, URL, "a/story.txt")
    _search("dragon")
    second = root / "b" / "story.txt"
    second.parent.mkdir()
    shutil.copy2(first, second)
    _add(root, URL, "b/story.txt")
    older = LibraryIndex.load()
    real = StoryTextIndex._note_move
    others = []

    def meanwhile(self, row, story, now):
        if not others:
            others.append("the other copy")
            second.unlink()
            _add(root, URL, "a/story.txt")
            with StoryTextIndex() as other:
                report = other.bring_up_to_date(LibraryIndex.load())
            assert (report.moved, report.read, report.missing) == (0, 0, 0)
        real(self, row, story, now)

    monkeypatch.setattr(StoryTextIndex, "_note_move", meanwhile)
    with StoryTextIndex() as index:
        assert index.bring_up_to_date(older).moved == 1
    with StoryTextIndex() as other:
        found = other.search(Search("dragon"), LibraryIndex.load(), [_key(root)])
    assert _urls(found) == [URL]
    assert found[0].relpath == "a/story.txt"


@pytest.mark.parametrize("change", ["title", "text"])
def test_a_move_noted_after_another_copy_read_the_story_again_at_its_old_place_leaves_what_that_copy_stored(tmp_path, monkeypatch, change):
    # This copy finds a copy of the story's file at a new place and goes to note the move; meanwhile another copy, whose library lists the story at its old place, reads it again there with the file's place and stamp as they were: the story listed under another title, or the file rewritten to the same size with its time put back where the time a file last changed isn't kept (Windows), and read again by --populate-search. Only what was read tells the rows apart. The move noted late mustn't put the other copy's text under a place whose file says something else.
    if change == "text":
        monkeypatch.setattr(text_search, "CHANGE_TIME_IS_KEPT", False)
    root = _root(tmp_path)
    first = _write(root, "a/story.txt", _story_file("A dragon rests."))
    _add(root, URL, "a/story.txt")
    _search("dragon")
    second = root / "b" / "story.txt"
    second.parent.mkdir()
    shutil.copy2(first, second)
    _add(root, URL, "b/story.txt")
    older = LibraryIndex.load()
    real = StoryTextIndex._note_move
    others = []

    def meanwhile(self, row, story, now):
        if not others:
            others.append("the other copy")
            if change == "text":
                before = os.stat(first)
                rewritten = first.read_bytes().replace(b"dragon", b"wyvern")
                with open(first, "r+b") as handle:
                    handle.write(rewritten)
                os.utime(first, ns=(before.st_atime_ns, before.st_mtime_ns))
                assert text_search._stamp(os.stat(first)) == text_search._stamp(before)
            _add(root, URL, "a/story.txt", title="Another Title" if change == "title" else "A Story")
            with StoryTextIndex() as other:
                assert other.bring_up_to_date(LibraryIndex.load(), force=change == "text").read == 1
        real(self, row, story, now)

    monkeypatch.setattr(StoryTextIndex, "_note_move", meanwhile)
    with StoryTextIndex() as index:
        assert index.bring_up_to_date(older).moved == 1
        row = index._rows_for(_key(root), URL)
    assert row.relpath == "a/story.txt"
    assert _stored_texts(URL) == list(_reader_texts(_library_story(root, URL)).values())


@pytest.mark.parametrize("listed", ["as here", "under another title"])
def test_a_story_read_before_its_file_changed_doesnt_overwrite_the_new_text_another_copy_stored(tmp_path, monkeypatch, listed):
    # This copy reads the story; before it stores what it read, the file is written again and another copy reads and stores the new text, its library listing the story as this copy's does or under another title. What this copy read is no longer on disk and the other copy's row is: stored over it, it would leave a search made straight after, without another look at the files, missing the new text.
    root = _root(tmp_path)
    path = _write(root, "story.txt", _story_file("A dragon rests."))
    _add(root, URL, "story.txt")
    library_index = LibraryIndex.load()
    real = StoryTextIndex._store_story
    others = []

    def meanwhile(self, story, read, force):
        if not others:
            others.append("the other copy")
            # Of another size: rewritten to the same size within one tick of the file system's clock, a file keeps its stamp.
            path.write_text(_story_file("A wyvern rests here now."), encoding="utf-8")
            _add(root, URL, "story.txt", title="Another Title" if listed == "under another title" else "A Story")
            with StoryTextIndex() as other:
                assert other.bring_up_to_date(LibraryIndex.load()).read == 1
        return real(self, story, read, force)

    monkeypatch.setattr(StoryTextIndex, "_store_story", meanwhile)
    with StoryTextIndex() as index:
        assert index.bring_up_to_date(library_index).read == 1
        found = index.search(Search("wyvern"), library_index, [_key(root)])
    assert _urls(found) == [URL]
    assert _stored_texts(URL) == list(_reader_texts(_library_story(root, URL)).values())


def test_a_story_read_before_its_file_moved_doesnt_undo_the_move_another_copy_noted(tmp_path, monkeypatch):
    # This copy reads the story again from scratch (--populate-search); before it stores what it read, the file is moved and another copy, with the newer library, notes the move without reading it. What this copy read is no longer on disk at its place, and the other copy's row is: stored over it, a search made straight after, without another look at the files, would name a place that is gone.
    root = _root(tmp_path)
    first = _write(root, "a/story.txt", _story_file("A dragon rests."))
    _add(root, URL, "a/story.txt")
    _search("dragon")
    library_index = LibraryIndex.load()
    second = root / "b" / "story.txt"
    real = StoryTextIndex._store_story
    others = []

    def meanwhile(self, story, read, force):
        if not others:
            others.append("the other copy")
            second.parent.mkdir()
            os.replace(first, second)
            _add(root, URL, "b/story.txt")
            with StoryTextIndex() as other:
                report = other.bring_up_to_date(LibraryIndex.load())
            assert (report.moved, report.read) == (1, 0)
        return real(self, story, read, force)

    monkeypatch.setattr(StoryTextIndex, "_store_story", meanwhile)
    with StoryTextIndex() as index:
        assert index.bring_up_to_date(library_index, force=True).read == 1
        found = index.search(Search("dragon"), LibraryIndex.load(), [_key(root)])
    assert _urls(found) == [URL]
    assert found[0].relpath == "b/story.txt"


def test_a_story_this_copy_couldnt_read_while_another_copy_stored_it_as_it_is_now_isnt_counted_unreadable(tmp_path, monkeypatch):
    # This copy's read of the story fails (the file half written, say); before it stores that, the file is written in full and another copy reads and stores it. This copy's failed read is dropped, so its report mustn't count the story as one that couldn't be read and isn't searched: the index has the other copy's text, and a search finds it.
    root = _root(tmp_path)
    path = _write(root, "story.txt", _story_file("A dragon rests."))
    _add(root, URL, "story.txt")
    library_index = LibraryIndex.load()
    real_read = text_search._read_chapters
    failed = []

    def half_written(story):
        if not failed:
            failed.append(story.relpath)
            raise ReaderSourceError("the file ends half way through")
        return real_read(story)

    monkeypatch.setattr(text_search, "_read_chapters", half_written)
    real_store = StoryTextIndex._store_story
    others = []

    def meanwhile(self, story, read, force):
        if not others:
            others.append("the other copy")
            # Of another size: rewritten to the same size within one tick of the file system's clock, a file keeps its stamp.
            path.write_text(_story_file("A wyvern rests here now."), encoding="utf-8")
            with StoryTextIndex() as other:
                assert other.bring_up_to_date(LibraryIndex.load()).read == 1
        return real_store(self, story, read, force)

    monkeypatch.setattr(StoryTextIndex, "_store_story", meanwhile)
    with StoryTextIndex() as index:
        report = index.bring_up_to_date(library_index)
        found = index.search(Search("wyvern"), library_index, [_key(root)])
    assert (report.read, report.unreadable, report.unreadable_now) == (1, 0, [])
    assert _urls(found) == [URL]


def test_a_story_another_copy_found_it_couldnt_read_just_before_this_one_is_counted_by_both(tmp_path, monkeypatch):
    # This copy reads a story the reader can't open; before it stores that, another copy reads the same file and stores the same. The index keeps what both read, so this copy counts the story as one that couldn't be read, as the other does.
    root = _root(tmp_path)
    (root / "story.epub").write_bytes(b"%PDF-1.4\n" + b"x" * 100)
    _add(root, URL, "story.epub")
    library_index = LibraryIndex.load()
    real_store = StoryTextIndex._store_story
    others = []

    def meanwhile(self, story, read, force):
        if not others:
            others.append("the other copy")
            with StoryTextIndex() as other:
                report = other.bring_up_to_date(LibraryIndex.load())
            assert (report.read, report.unreadable) == (1, 1)
        return real_store(self, story, read, force)

    monkeypatch.setattr(StoryTextIndex, "_store_story", meanwhile)
    with StoryTextIndex() as index:
        report = index.bring_up_to_date(library_index)
    assert (report.read, report.unreadable) == (1, 1)
    assert [relpath for relpath, _why in report.unreadable_now] == ["story.epub"]


@pytest.mark.parametrize("failing", ["this copy's read", "the other copy's read", "this copy's hash", "the other copy's hash"])
def test_of_two_reads_of_the_same_file_the_one_that_worked_is_kept_whichever_was_stored_first(tmp_path, monkeypatch, failing):
    # Two copies of Ficary read the same unchanged file at once, and one of them fails where the other doesn't: reading it (out of memory, say), or before that, taking its SHA-256 (an input/output error that passes). This copy starts first; the other reads, and stores what it read, before this copy stores. Whichever failed, the index keeps the read that worked: this copy doesn't count the story as one that couldn't be read, a search made straight after finds it, and so does one after the next look at the files, which reads nothing again. A read that failed is no match for one that worked, of the same bytes or of bytes it never got to see.
    root = _root(tmp_path)
    _write(root, "story.txt", _story_file("A dragon rests."))
    _add(root, URL, "story.txt")
    library_index = LibraryIndex.load()
    others = []
    failed = []

    def failing_once(step, real, error):
        def step_that_may_fail(*arguments):
            whose = "the other copy's" if others == ["reading"] else "this copy's"
            if not failed and failing == f"{whose} {step}":
                failed.append(failing)
                raise error
            return real(*arguments)
        return step_that_may_fail

    monkeypatch.setattr(text_search, "_sha256_of", failing_once("hash", text_search._sha256_of, OSError(errno.EIO, os.strerror(errno.EIO))))
    monkeypatch.setattr(text_search, "_read_chapters", failing_once("read", text_search._read_chapters, MemoryError()))
    real_store = StoryTextIndex._store_story

    def meanwhile(self, story, read, force):
        if not others:
            others.append("reading")
            with StoryTextIndex() as other:
                report = other.bring_up_to_date(LibraryIndex.load())
            others[:] = ["done"]
            assert (report.read, report.unreadable) == (1, 1 if failing.startswith("the other copy's") else 0)
        return real_store(self, story, read, force)

    monkeypatch.setattr(StoryTextIndex, "_store_story", meanwhile)
    with StoryTextIndex() as index:
        report = index.bring_up_to_date(library_index)
        found = index.search(Search("dragon"), library_index, [_key(root)])
    assert (failed, others) == ([failing], ["done"])
    assert (report.read, report.unreadable, report.unreadable_now) == (1, 0, [])
    assert _urls(found) == [URL]
    with StoryTextIndex() as later:
        report = later.bring_up_to_date(LibraryIndex.load())
        found = later.search(Search("dragon"), LibraryIndex.load(), [_key(root)])
    assert (report.read, report.unreadable) == (0, 0)
    assert _urls(found) == [URL]


def test_a_read_that_failed_on_bytes_a_working_read_never_saw_is_stored_though_the_stamp_is_the_same(tmp_path, monkeypatch):
    # Where the time a file last changed isn't kept (Windows), a file rewritten in place to the same size, its modified time put back, keeps its stamp. This copy looks first and finds the story new; before it takes the file's SHA-256, another copy stores a working read of it, and the file is rewritten so to bytes the reader can't open, which this copy then reads. Its failure is of bytes the working read never saw, so, as with any two reads of different bytes under one stamp, what was stored last stands: the index says what the file is now, and a search doesn't find the old text.
    monkeypatch.setattr(text_search, "CHANGE_TIME_IS_KEPT", False)
    root = _root(tmp_path)
    path = root / "story.epub"
    shutil.copyfile(ficary_epub(tmp_path), path)
    _add(root, URL, "story.epub")
    library_index = LibraryIndex.load()
    real_hash = text_search._sha256_of
    others = []

    def meanwhile(file_path):
        if not others:
            others.append("the other copy")
            with StoryTextIndex() as other:
                assert other.bring_up_to_date(LibraryIndex.load()).read == 1
                assert _urls(other.search(Search("text of chapter 1"), LibraryIndex.load(), [_key(root)])) == [URL]
            before = os.stat(path)
            unreadable = b"%PDF-1.4\n" + b"x" * (before.st_size - 9)
            with open(path, "r+b") as handle:
                handle.write(unreadable)
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
            assert text_search._stamp(os.stat(path)) == text_search._stamp(before)
        return real_hash(file_path)

    monkeypatch.setattr(text_search, "_sha256_of", meanwhile)
    with StoryTextIndex() as index:
        report = index.bring_up_to_date(library_index)
        found = index.search(Search("text of chapter 1"), library_index, [_key(root)])
    assert others
    assert (report.read, report.unreadable) == (1, 1)
    assert [relpath for relpath, _why in report.unreadable_now] == ["story.epub"]
    assert found == []


@pytest.mark.parametrize("relpath, title, why", [
    ("story.pdf", "A Story", "the reader doesn't open this kind of file"),
    ("story\udcff.txt", "A Story", "its address, place or title has a character the search can't store"),
    ("story.txt", "A \ud800 Story", "its address, place or title has a character the search can't store"),
])
def test_a_story_the_search_cant_take_is_counted_and_listed_with_why(tmp_path, relpath, title, why):
    # Every story counted as one that couldn't be read is listed when every story is read again, with why, so --populate-search can say which and why for each a search counted. A story the search can't take at all is listed every time. Its file isn't looked at, so none is written.
    root = _root(tmp_path)
    _add(root, URL, relpath, title=title)
    _write(root, "other.txt", _story_file("A dragon rests."))
    _add(root, OTHER_URL, "other.txt")
    library_index = LibraryIndex.load()
    with StoryTextIndex() as index:
        for force in (False, True):
            report = index.bring_up_to_date(library_index, force=force)
            assert (report.read, report.unreadable, report.unreadable_now) == (1, 1, [(relpath, why)])


@pytest.mark.parametrize("where", ["back at its place", "at a new place"])
def test_a_story_whose_file_was_missed_while_another_copy_stored_it_again_is_kept(tmp_path, monkeypatch, where):
    # This copy finds the file gone; before it takes the story out, another copy, with the newer library, has stored it: the file back at its place (as a program that takes the old file away before writing the new one leaves it for a moment), or moved to a new place, which the other copy notes. The row is what is on disk: taken out, a search made straight after, without another look at the files, would miss the story.
    root = _root(tmp_path)
    path = _write(root, "a/story.txt", _story_file("A dragon rests."))
    _add(root, URL, "a/story.txt")
    _search("dragon")
    newer = path if where == "back at its place" else root / "b" / "story.txt"
    if where == "back at its place":
        path.unlink()
    else:
        newer.parent.mkdir()
        os.replace(path, newer)
    library_index = LibraryIndex.load()
    real = StoryTextIndex._remove_story
    others = []

    def meanwhile(self, story_id, missing=None):
        if not others:
            others.append("the other copy")
            if where == "back at its place":
                _write(root, "a/story.txt", _story_file("A wyvern rests."))
            _add(root, URL, newer.relative_to(root).as_posix())
            with StoryTextIndex() as other:
                report = other.bring_up_to_date(LibraryIndex.load())
            assert (report.read, report.moved) == ((1, 0) if where == "back at its place" else (0, 1))
        real(self, story_id, missing)

    monkeypatch.setattr(StoryTextIndex, "_remove_story", meanwhile)
    with StoryTextIndex() as index:
        assert index.bring_up_to_date(library_index).missing == 1
        found = index.search(Search("wyvern" if where == "back at its place" else "dragon"), library_index, [_key(root)])
    assert _urls(found) == [URL]
    assert found[0].relpath == newer.relative_to(root).as_posix()


def test_a_story_whose_file_changes_while_it_is_read_is_read_again_next_time(tmp_path, monkeypatch):
    # The file is written again, the same bytes, while it is read: what was read can be half the old text, and the file then looks as it did but for its time.
    root = _root(tmp_path)
    path = _write(root, "story.txt", _story_file("A dragon rests by the lake.", "The dragon sleeps."))
    _add(root, URL, "story.txt")
    real = text_search._read_chapters

    def torn(story):
        chapters = real(story)
        later = path.stat().st_mtime_ns + 1_000_000_000
        os.utime(path, ns=(later, later))
        return [(number, heading, text[: len(text) // 2]) for number, heading, text in chapters]

    with monkeypatch.context() as tearing:
        tearing.setattr(text_search, "_read_chapters", torn)
        report, _found = _search("dragon")
        assert report.read == 1
    readers_text = list(_reader_texts(_library_story(root, URL)).values())
    # What was read is kept, for a search until the next look at the files, and marked to be read again then.
    assert _stored_texts(URL)
    assert _stored_texts(URL) != readers_text
    report, _found = _search("dragon")
    assert report.read == 1
    assert _stored_texts(URL) == readers_text


def test_a_chapter_with_half_a_pair_of_utf16_in_its_text_is_kept_and_its_words_found(tmp_path, monkeypatch):
    # Half of a pair that makes one character in UTF-16, alone, as a broken page can give the reader. SQLite can't take it, so the word index is given a space in its place.
    root = _root(tmp_path)
    _write(root, "story.txt", _story_file("A dragon rests."))
    _add(root, URL, "story.txt")
    real = text_search._read_chapters
    monkeypatch.setattr(text_search, "_read_chapters", lambda story: [(number, heading, text + " \ud800 griffin") for number, heading, text in real(story)])
    report, found = _search("griffin")
    assert report.read == 1
    assert _urls(found) == [URL]
    assert found[0].count == 1
    assert _stored_texts(URL)[0].endswith(" \ud800 griffin")


def test_a_different_file_of_the_same_size_and_time_at_a_new_place_is_read(tmp_path):
    root = _root(tmp_path)
    old = _write(root, "a/story.txt", _story_file("A dragon rests."))
    _add(root, URL, "a/story.txt")
    _search("dragon")
    new = _write(root, "b/story.txt", _story_file("A griffin naps."))
    assert new.stat().st_size == old.stat().st_size
    times = old.stat()
    os.utime(new, ns=(times.st_atime_ns, times.st_mtime_ns))
    old.unlink()
    _add(root, URL, "b/story.txt")
    report, found = _search("griffin")
    assert report.read == 1
    assert _urls(found) == [URL]
    _report, found = _search("dragon")
    assert found == []


def test_the_same_bytes_under_another_kind_of_file_are_read_again(tmp_path):
    # A text file shows its tags; a web page doesn't. The same bytes renamed from .txt to .html are a different story to the reader.
    root = _root(tmp_path)
    path = _write(root, "story.txt", "A <em>dragon</em> rests")
    _add(root, URL, "story.txt")
    search = Search("dragon rests")
    _report, found = _search(search.query)
    assert _library_finds(found[0] if found else None) == _reader_finds(_library_story(root, URL), search)
    assert found == []
    os.replace(path, root / "story.html")
    _add(root, URL, "story.html")
    report, found = _search(search.query)
    assert report.read == 1
    assert _urls(found) == [URL]
    assert _library_finds(found[0]) == _reader_finds(_library_story(root, URL), search)


def test_stories_gone_from_the_library_and_files_gone_from_disk_are_taken_out(tmp_path):
    root = _root(tmp_path)
    _write(root, "one.txt", _story_file("A dragon."))
    _add(root, URL, "one.txt")
    gone = _write(root, "two.txt", _story_file("Another dragon."))
    _add(root, OTHER_URL, "two.txt")
    _search("dragon")
    assert _stories_kept(root) == 2
    _drop(root, URL)
    gone.unlink()
    report, found = _search("dragon")
    assert (report.removed, report.missing) == (1, 1)
    assert found == []
    assert _stories_kept(root) == 0


def test_a_library_no_longer_listed_is_taken_out_when_every_library_is_brought_up_to_date(tmp_path):
    first = _root(tmp_path, "first")
    second = _root(tmp_path, "second")
    _write(first, "one.txt", _story_file("A dragon."))
    _add(first, URL, "one.txt")
    _write(second, "two.txt", _story_file("Another dragon."))
    _add(second, OTHER_URL, "two.txt")
    _search("dragon")
    assert (_stories_kept(first), _stories_kept(second)) == (1, 1)
    library_index = LibraryIndex.load()
    # No command forgets a library; the library index is changed by hand.
    del library_index._data["libraries"][_key(first)]
    library_index.save()
    report, found = _search("dragon")
    assert report.removed == 1
    assert _urls(found) == [OTHER_URL]
    assert (_stories_kept(first), _stories_kept(second)) == (0, 1)


def test_a_library_whose_folder_is_missing_is_left_as_it_is_and_not_searched(tmp_path):
    first = _root(tmp_path, "first")
    second = _root(tmp_path, "second")
    _write(first, "one.txt", _story_file("A dragon."))
    _add(first, URL, "one.txt")
    _write(second, "two.txt", _story_file("Another dragon."))
    _add(second, OTHER_URL, "two.txt")
    _search("dragon")
    first_key = _key(first)
    first.rename(tmp_path / "away")
    report, found = _search("dragon")
    assert report.missing_libraries == [first_key]
    assert _urls(found) == [OTHER_URL]
    assert _stories_kept(first) == 1
    (tmp_path / "away").rename(first)
    report, found = _search("dragon")
    assert report.read == 0
    assert len(found) == 2


def test_a_story_the_reader_cant_open_is_counted_and_read_again_once_it_changes(tmp_path, monkeypatch):
    root = _root(tmp_path)
    broken = root / "story.epub"
    # A PDF with the wrong name: the reader says what it is and doesn't open it. (Text in a file called .epub it reads as text.)
    broken.write_bytes(b"%PDF-1.4\n" + b"x" * 100)
    _add(root, URL, "story.epub")
    report, found = _search("chapter")
    assert (report.read, report.unreadable) == (1, 1)
    assert [relpath for relpath, _why in report.unreadable_now] == ["story.epub"]
    assert found == []
    real_hash = text_search._sha256_of
    hashed = []
    monkeypatch.setattr(text_search, "_sha256_of", lambda path: hashed.append(path) or real_hash(path))
    report, _found = _search("chapter")
    # Unchanged, it isn't read again, nor its SHA-256 taken, nor is it taken for a story that moved.
    assert (report.read, report.moved, report.unreadable, hashed) == (0, 0, 1, [])
    made = ficary_epub(_root(tmp_path, "made"), title="Mended")
    broken.write_bytes(made.read_bytes())
    report, found = _search("chapter")
    assert (report.read, report.unreadable) == (1, 0)
    assert _urls(found) == [URL]


def test_a_story_whose_file_couldnt_be_read_from_disk_is_read_again_at_the_next_look(tmp_path, monkeypatch):
    # GPT, 2026-12-10 (F11): the first look at the story's file fails before its SHA-256 is taken (an input/output error that passes), so it is counted as one that couldn't be read. Nothing about the file is known, so the next look reads it again, though the file hasn't changed, and the search finds it; after that it isn't read again. A file the reader can't make sense of isn't read again until it changes (the test above).
    root = _root(tmp_path)
    path = _write(root, "story.txt", _story_file("A dragon rests."))
    _add(root, URL, "story.txt")
    stamp = text_search._stamp(os.stat(path))
    real_hash = text_search._sha256_of
    failed = []

    def fails_once(file_path):
        if not failed:
            failed.append(file_path)
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        return real_hash(file_path)

    monkeypatch.setattr(text_search, "_sha256_of", fails_once)
    report, found = _search("dragon")
    assert failed
    assert (report.read, report.unreadable) == (1, 1)
    assert [relpath for relpath, _why in report.unreadable_now] == ["story.txt"]
    assert found == []
    report, found = _search("dragon")
    assert (report.read, report.unreadable) == (1, 0)
    assert _urls(found) == [URL]
    report, found = _search("dragon")
    assert (report.read, report.unreadable) == (0, 0)
    assert _urls(found) == [URL]
    assert text_search._stamp(os.stat(path)) == stamp


def test_the_same_story_in_two_libraries_is_two_stories(tmp_path):
    first = _root(tmp_path, "first")
    second = _root(tmp_path, "second")
    _write(first, "s.txt", _story_file("A dragon rests."))
    _add(first, URL, "s.txt")
    second_file = _write(second, "s.txt", _story_file("A griffin naps."))
    _add(second, URL, "s.txt")
    _report, found = _search("dragon", roots=[_key(first)])
    assert [(story.root, story.url) for story in found] == [(_key(first), URL)]
    _report, found = _search("griffin", roots=[_key(second)])
    assert [(story.root, story.url) for story in found] == [(_key(second), URL)]
    _report, found = _search("dragon", roots=[_key(second)])
    assert found == []
    # One copy read again leaves the other as it was.
    second_file.write_text(_story_file("A griffin naps by the sea."), encoding="utf-8")
    report, _found = _search("rests")
    assert report.read == 1
    _report, found = _search("dragon")
    assert [story.root for story in found] == [_key(first)]
    # One taken out of its library leaves the other.
    _drop(first, URL)
    _report, found = _search("a")
    assert [story.root for story in found] == [_key(second)]


def test_two_copies_of_ficary_reading_a_story_in_turn_leave_only_the_last_text(tmp_path):
    root = _root(tmp_path)
    path = _write(root, "story.txt", _story_file("A dragon."))
    _add(root, URL, "story.txt")
    library_index = LibraryIndex.load()
    with StoryTextIndex() as one, StoryTextIndex() as two:
        one.bring_up_to_date(library_index)
        path.write_text(_story_file("A griffin, now."), encoding="utf-8")
        two.bring_up_to_date(library_index)
        path.write_text(_story_file("A phoenix, rising later."), encoding="utf-8")
        # The words taken out are the ones really in the word index (the griffin, put there by the other copy), not the ones this copy put there itself.
        one.bring_up_to_date(library_index)
    assert _chapters_with_word("dragon") == []
    assert _chapters_with_word("griffin") == []
    assert len(_chapters_with_word("phoenix")) == 1
    _report, found = _search("phoenix")
    assert _urls(found) == [URL]


def test_a_search_reads_one_snapshot_whatever_another_copy_writes_meanwhile(tmp_path, monkeypatch):
    root = _root(tmp_path)
    _write(root, "one.txt", _story_file("A dragon rests."))
    _add(root, URL, "one.txt")
    changing = _write(root, "two.txt", _story_file("Another dragon rests."))
    _add(root, OTHER_URL, "two.txt")
    _search("dragon")
    real = StoryTextIndex._chapters_to_search
    fetched = []

    def meanwhile(connection, plan, story_id):
        if not fetched:
            # Another copy of Ficary reads the second story again, changed, and commits, after this search chose its chapters.
            changing.write_text(_story_file("Nothing of the kind here any more."), encoding="utf-8")
            with StoryTextIndex() as other:
                assert other.bring_up_to_date(LibraryIndex.load()).read == 1
        fetched.append(story_id)
        return real(connection, plan, story_id)

    monkeypatch.setattr(StoryTextIndex, "_chapters_to_search", staticmethod(meanwhile))
    library_index = LibraryIndex.load()
    with StoryTextIndex() as index:
        found = index.search(Search("dragon"), library_index, [_key(root)])
    assert sorted(_urls(found)) == sorted([URL, OTHER_URL])


# ── the database itself ──────────────────────────────────────────


@pytest.mark.parametrize("key, value", [("text_version", TEXT_VERSION), ("schema", SCHEMA_VERSION)], ids=["text version", "layout"])
def test_an_index_of_another_text_version_or_layout_is_built_again(tmp_path, key, value):
    root = _root(tmp_path)
    _write(root, "story.txt", _story_file("A dragon."))
    _add(root, URL, "story.txt")
    _search("dragon")
    with closing(sqlite3.connect(default_db_path())) as connection:
        connection.execute("UPDATE meta SET value = 'older' WHERE key = ?", (key,))
        connection.commit()
    report, found = _search("dragon")
    assert report.read == 1
    assert _urls(found) == [URL]
    with closing(sqlite3.connect(default_db_path())) as connection:
        assert connection.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone() == (value,)


@pytest.mark.skipif(not text_search.can_reset_damaged_index(), reason="SQLite's reset needs Python 3.12")
def test_a_file_that_isnt_a_database_is_emptied_in_place_and_built_again(tmp_path):
    root = _root(tmp_path)
    _write(root, "story.txt", _story_file("A dragon."))
    _add(root, URL, "story.txt")
    path = default_db_path()
    path.write_bytes(b"not a database at all " * 500)
    inode = path.stat().st_ino
    report, found = _search("dragon")
    assert report.read == 1
    assert _urls(found) == [URL]
    assert path.stat().st_ino == inode


@pytest.mark.skipif(not text_search.can_reset_damaged_index(), reason="SQLite's reset needs Python 3.12")
def test_a_damaged_database_is_emptied_in_place_while_another_connection_has_it_open(tmp_path):
    root = _root(tmp_path)
    _write(root, "story.txt", _story_file("A dragon."))
    _add(root, URL, "story.txt")
    _search("dragon")
    path = default_db_path()
    # Everything of the first page after its header: the list of tables.
    with open(path, "r+b") as file:
        file.seek(100)
        file.write(os.urandom(3996))
    other = sqlite3.connect(str(path), isolation_level=None)
    try:
        report, found = _search("dragon")
        assert report.read == 1
        assert _urls(found) == [URL]
        assert other.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone() == (text_search.SCHEMA_VERSION,)
    finally:
        other.close()


def test_a_damaged_index_this_python_cant_reset_is_reported_and_left_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(text_search, "can_reset_damaged_index", lambda: False)
    root = _root(tmp_path)
    _write(root, "story.txt", _story_file("A dragon."))
    _add(root, URL, "story.txt")
    path = default_db_path()
    garbage = b"not a database at all " * 500
    path.write_bytes(garbage)
    with pytest.raises(SearchIndexDamaged, match="Close every copy of Ficary, delete that file"):
        _search("dragon")
    assert path.read_bytes() == garbage


def test_a_busy_index_is_said_to_be_busy_and_nothing_is_reset(tmp_path, monkeypatch):
    monkeypatch.setattr(text_search, "BUSY_WAIT_MILLISECONDS", 100)
    root = _root(tmp_path)
    _write(root, "one.txt", _story_file("A dragon."))
    _add(root, URL, "one.txt")
    _search("dragon")
    _write(root, "two.txt", _story_file("Another dragon."))
    _add(root, OTHER_URL, "two.txt")
    blocker = sqlite3.connect(str(default_db_path()), isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")
    try:
        with pytest.raises(SearchIndexError, match="busy") as raised:
            _search("dragon")
        assert not isinstance(raised.value, SearchIndexDamaged)
    finally:
        blocker.execute("ROLLBACK")
        blocker.close()
    report, found = _search("dragon")
    # The first story was kept as it was: only the new one is read.
    assert report.read == 1
    assert len(found) == 2


def test_the_old_index_is_only_looked_at(tmp_path, monkeypatch):
    from ficary import portable

    old = portable.portable_root() / "library-search.db"
    old.write_bytes(b"an old index " * 100)
    assert "is no longer used" in text_search.old_index_note()
    assert str(old) in text_search.old_index_note()
    opened = []
    real_connect = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda database, *args, **kwargs: opened.append(str(database)) or real_connect(database, *args, **kwargs))
    root = _root(tmp_path)
    _write(root, "story.txt", _story_file("A dragon."))
    _add(root, URL, "story.txt")
    _search("dragon")
    assert opened
    assert not [name for name in opened if Path(name).name.startswith("library-search")]
    old.unlink()
    assert text_search.old_index_note() is None


# ── the reader's text, pinned ────────────────────────────────────


PINNED_READER_TEXT = {
    "Ficary's own book": "9ef6242d0044f2a2abc1bf62ae73f7025f16fdb3deb0330d56dd8e8c035d4da2",
    "another program's page": "dadb86f79572b671c0e842138a600786a57d412f02eea90bf9ff14322d6d67fd",
    "a text file": "457d96708bb349b92009a455f9146779159e39803833278c15d2dc117965689a",
    "a text file without a title": "d80da26a598cc3cdbbebd4085f414d0a23e492d87ec77456ebee4a9810cab73b",
}
"""SHA-256 of the reader's text (each chapter's heading and its text as Find searches it) of three stories, as TEXT_VERSION "1" kept it."""


def _reader_text_hash(story: LibraryStory) -> str:
    source = story.source()
    digest = hashlib.sha256()
    for number in range(1, source.chapter_count() + 1):
        digest.update(source.chapter_heading(number).encode("utf-8", "surrogatepass") + b"\0")
        digest.update(chapter_text_for_find(source, number).encode("utf-8", "surrogatepass") + b"\0")
    return digest.hexdigest()


def test_the_readers_text_of_a_story_is_still_what_the_index_was_built_with(tmp_path):
    root = _root(tmp_path)
    book = ficary_epub(root, title="Alpha", url="https://www.fanfiction.net/s/1/1/", chapters=3, story_id=1)
    _write(root, "other/page.html", OTHER_PROGRAMS_PAGE)
    _write(root, "other/notes.txt", "A dragon rests by the lake.\n\nChapter 2: Later\n\nThe Dragon sleeps.\n")
    _write(root, "other/bare.txt", "A dragon rests by the lake.\n\nThe Dragon sleeps.\n")
    stories = {
        "Ficary's own book": LibraryStory(_key(root), "https://www.fanfiction.net/s/1", {"relpath": book.name, "title": "Alpha", "author": "Test Author"}),
        "another program's page": LibraryStory(_key(root), "https://example.com/other", {"relpath": "other/page.html", "title": "Other Page"}),
        "a text file": LibraryStory(_key(root), "https://example.com/notes", {"relpath": "other/notes.txt", "title": "Notes"}),
        # Read as the Library tab reads it: titled "(untitled)", the hint the text's heading comes from.
        "a text file without a title": LibraryStory(_key(root), "https://example.com/bare", {"relpath": "other/bare.txt"}),
    }
    hashes = {name: _reader_text_hash(story) for name, story in stories.items()}
    assert hashes == PINNED_READER_TEXT, (
        "The reader's text of a story has changed, so every library's search index holds text the reader no longer shows. "
        "Bump TEXT_VERSION in ficary/library/text_search.py, which has every index read again on its next search, "
        f"then pin the new hashes here: {hashes!r}"
    )
