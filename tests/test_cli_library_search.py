"""The command line's library search (--library-search, --populate-search) and --find-in: the reader's Find, from the command line.

Matt, 2026-12-09: "Is there a way, and would it be worth it, to wire a find thing into the entire program including the cli?"
"""
from __future__ import annotations

import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from ficary import cli, portable
from ficary.library import text_search
from ficary.library.index import LibraryIndex
from ficary.library.text_search import default_db_path

from .library_fixtures import ficary_epub

URL = "https://archiveofourown.org/works/100"
OTHER_URL = "https://archiveofourown.org/works/200"


def _root(tmp_path: Path, name: str = "lib") -> Path:
    root = tmp_path / name
    root.mkdir(exist_ok=True)
    return root


def _key(root: Path) -> str:
    return str(root.resolve())


def _add(root: Path, url: str, relpath: str, *, title: str = "A Story", author: str = "Someone") -> None:
    index = LibraryIndex.load()
    index.library_state(root)["stories"][url] = {"relpath": relpath, "title": title, "author": author}
    index.save()


def _write(root: Path, relpath: str, text: str) -> Path:
    path = root / relpath
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _story_file(*paragraphs: str) -> str:
    return "Chapter 1\n\n" + "\n\n".join(paragraphs) + "\n"


def _run(capsys, *arguments: str) -> tuple[int, list[str], str]:
    """Run the command line: its exit code, what it printed, line by line, and what it said on stderr."""
    with pytest.raises(SystemExit) as exit_info:
        cli.main(list(arguments))
    printed = capsys.readouterr()
    return exit_info.value.code, printed.out.splitlines(), printed.err


@pytest.fixture
def two_stories(tmp_path):
    root = _root(tmp_path)
    _write(root, "one.txt", _story_file("A dragon rests.", "The dragon sleeps.", "Nothing more."))
    _add(root, URL, "one.txt", title="One Title")
    _write(root, "two.txt", _story_file("A dragon, a Dragon.", "Another dragon.", "Yet a dragon.", "A last dragon.", "The end."))
    _add(root, OTHER_URL, "two.txt", title="Two Title", author="")
    return root


# ── --library-search ─────────────────────────────────────────────


def test_each_story_is_listed_with_how_many_matches_and_its_first_paragraphs(capsys, two_stories):
    code, printed, said = _run(capsys, "--library-search", "dragon")
    assert code == 0
    assert printed == [
        f"Library: {_key(two_stories)}",
        "  Two Title: 5 matches",
        "    two.txt",
        "    Chapter 1: A dragon, a Dragon.",
        "    Chapter 1: Another dragon.",
        "    Chapter 1: Yet a dragon.",
        "  One Title — Someone: 2 matches",
        "    one.txt",
        "    Chapter 1: A dragon rests.",
        "    Chapter 1: The dragon sleeps.",
        "",
        "2 stories match.",
    ]
    assert "Read 2 stories into the search index." in said
    # The next search reads nothing again.
    code, printed, said = _run(capsys, "--library-search", "dragon")
    assert code == 0
    assert "Read" not in said


def test_the_find_options_are_the_readers(capsys, two_stories):
    code, printed, _said = _run(capsys, "--library-search", "Dragon", "--match-case")
    assert code == 0
    assert printed[1:3] == ["  Two Title: 1 match", "    two.txt"]
    assert printed[-1] == "1 story matches."
    code, printed, _said = _run(capsys, "--library-search", "drag", "--whole-word")
    assert code == 1
    # ^ and $ at the ends of each paragraph.
    code, printed, _said = _run(capsys, "--library-search", r"dragon (rests|sleeps)\.$|^yet", "--regex")
    assert code == 0
    assert "  One Title — Someone: 2 matches" in printed
    assert "  Two Title: 1 match" in printed


def test_nothing_found_exits_1_and_the_old_syntax_is_explained(capsys, two_stories):
    code, printed, _said = _run(capsys, "--library-search", "griffin")
    assert code == 1
    assert printed == ["Nothing in the library matches 'griffin'."]
    code, printed, _said = _run(capsys, "--library-search", "dragon*")
    assert code == 1
    assert printed[0] == "Nothing in the library matches 'dragon*'."
    assert "no longer use the old search syntax" in printed[1]
    code, printed, _said = _run(capsys, "--library-search", "dragon OR griffin")
    assert code == 1
    assert "no longer use the old search syntax" in printed[1]


@pytest.mark.parametrize("arguments, said", [
    (["--library-search", "   "], "needs something to search for"),
    (["--library-search", "(", "--regex"], "isn't a regular expression Ficary can search with"),
    (["--library-search", "a" * 20_001], "That search is 20,001 characters long, and Find takes up to 20,000."),
])
def test_a_search_that_cant_be_made_exits_1(capsys, two_stories, arguments, said):
    code, printed, error = _run(capsys, *arguments)
    assert code == 1
    assert said in error
    # Nothing was read for it.
    assert not default_db_path().exists()


def test_the_limit_caps_how_many_stories_are_shown(capsys, two_stories):
    code, printed, _said = _run(capsys, "--library-search", "dragon", "--library-search-limit", "1")
    assert code == 0
    assert "  Two Title: 5 matches" in printed
    assert not [line for line in printed if "One Title" in line]
    assert printed[-1] == "2 stories match; only the 1 story with the most matches is shown (--library-search-limit)."


def test_matches_in_one_paragraph_show_once(capsys, tmp_path):
    root = _root(tmp_path)
    _write(root, "twelve.txt", _story_file("dragon " * 12))
    _add(root, URL, "twelve.txt", title="Twelve")
    _write(root, "many.txt", _story_file("dragon " * 1_500))
    _add(root, OTHER_URL, "many.txt", title="Many")
    code, printed, _said = _run(capsys, "--library-search", "dragon")
    assert code == 0
    many = printed.index("  Many — Someone: 1,000 or more matches")
    twelve = printed.index("  Twelve — Someone: 12 matches")
    # Its place, then one paragraph each.
    assert printed[many + 3] == "  Twelve — Someone: 12 matches"
    assert printed[twelve + 1] == "    twelve.txt"
    assert printed[twelve + 2].startswith("    Chapter 1: dragon dragon")
    assert printed[twelve + 3] == ""


def test_one_library_can_be_searched(capsys, tmp_path, two_stories):
    other = _root(tmp_path, "other")
    _write(other, "three.txt", _story_file("A dragon in another library."))
    _add(other, "https://example.com/3", "three.txt", title="Three")
    code, printed, _said = _run(capsys, "--library-search", "dragon", "--library-dir", str(other))
    assert code == 0
    assert printed[0] == f"Library: {_key(other)}"
    assert printed[-1] == "1 story matches."
    code, printed, _said = _run(capsys, "--library-search", "dragon")
    assert code == 0
    assert printed[-1] == "3 stories match."
    nowhere = _root(tmp_path, "nowhere")
    code, _printed, said = _run(capsys, "--library-search", "dragon", "--library-dir", str(nowhere))
    assert code == 1
    assert f"no library is indexed at {_key(nowhere)}" in said


def test_stories_in_several_libraries_are_listed_most_matches_first(capsys, tmp_path):
    # The library listed first has the story with fewer matches: the other library's still comes first, and each library is said where its stories start.
    first = _root(tmp_path, "first")
    _write(first, "one.txt", _story_file("A dragon rests."))
    _add(first, URL, "one.txt", title="One Title")
    second = _root(tmp_path, "second")
    _write(second, "two.txt", _story_file("A dragon, a dragon.", "Another dragon.", "Yet a dragon.", "A last dragon."))
    _add(second, OTHER_URL, "two.txt", title="Two Title")
    code, printed, _said = _run(capsys, "--library-search", "dragon")
    assert code == 0
    assert printed == [
        f"Library: {_key(second)}",
        "  Two Title — Someone: 5 matches",
        "    two.txt",
        "    Chapter 1: A dragon, a dragon.",
        "    Chapter 1: Another dragon.",
        "    Chapter 1: Yet a dragon.",
        "",
        f"Library: {_key(first)}",
        "  One Title — Someone: 1 match",
        "    one.txt",
        "    Chapter 1: A dragon rests.",
        "",
        "2 stories match.",
    ]


def test_a_story_whose_file_isnt_where_the_library_says_but_is_still_where_it_was_is_found_there(capsys, tmp_path):
    # The library lists the story at a place with no file, while its file is still, unchanged, where the search index found it: the story is searched there, and what is said on stderr doesn't claim it wasn't.
    root = _root(tmp_path)
    _write(root, "a/story.txt", _story_file("A dragon rests."))
    _add(root, URL, "a/story.txt", title="One Title")
    code, _printed, _said = _run(capsys, "--library-search", "dragon")
    assert code == 0
    _add(root, URL, "b/story.txt", title="One Title")
    code, printed, said = _run(capsys, "--library-search", "dragon")
    assert code == 0
    assert printed == [
        f"Library: {_key(root)}",
        "  One Title — Someone: 1 match",
        "    a/story.txt",
        "    Chapter 1: A dragon rests.",
        "",
        "1 story matches.",
    ]
    assert said.splitlines() == ["1 story had no file where the library says. --library-doctor DIR looks into that."]


def test_a_story_that_couldnt_be_read_is_said_with_where_to_find_out_why(capsys, two_stories):
    (two_stories / "bad.epub").write_bytes(b"%PDF-1.4\n" + b"x" * 100)
    _add(two_stories, "https://example.com/bad", "bad.epub", title="Bad")
    code, _printed, said = _run(capsys, "--library-search", "dragon")
    assert code == 0
    assert said.splitlines() == [
        "Read 3 stories into the search index.",
        "1 story couldn't be read. --populate-search DIR tries them again and says why.",
    ]


def test_a_story_found_unreadable_that_another_copy_reads_meanwhile_is_found_and_isnt_said_to_be_left_out(capsys, monkeypatch, tmp_path):
    # The search index holds a story as a file that couldn't be read, and the file has moved. This search finds the same bytes at the new place, so counts the story as one that couldn't be read; before it notes the move, the file there is replaced by one that can be read, and another copy of Ficary reads it. The note is given up and the search finds the other copy's text, so the line on stderr says only what this look at the files found, not that the story wasn't searched.
    root = _root(tmp_path)
    (root / "a").mkdir()
    (root / "a" / "story.epub").write_bytes(b"%PDF-1.4\n" + b"x" * 100)
    _add(root, URL, "a/story.epub", title="One Title")
    code, _printed, _said = _run(capsys, "--library-search", "text of chapter 1")
    assert code == 1
    with closing(sqlite3.connect(default_db_path())) as connection:
        assert connection.execute("SELECT relpath, readable FROM stories").fetchall() == [("a/story.epub", 0)]
    (root / "b").mkdir()
    os.replace(root / "a" / "story.epub", root / "b" / "story.epub")
    _add(root, URL, "b/story.epub", title="One Title")
    readable = ficary_epub(tmp_path)
    real_note = text_search.StoryTextIndex._note_move
    others = []

    def meanwhile(self, row, story, now):
        if not others:
            others.append("the other copy")
            shutil.copyfile(readable, root / "b" / "story.epub")
            with text_search.StoryTextIndex() as other:
                report = other.bring_up_to_date(LibraryIndex.load())
            assert (report.read, report.unreadable) == (1, 0)
        return real_note(self, row, story, now)

    monkeypatch.setattr(text_search.StoryTextIndex, "_note_move", meanwhile)
    code, printed, said = _run(capsys, "--library-search", "text of chapter 1")
    assert others
    assert code == 0
    assert printed[:3] == [f"Library: {_key(root)}", "  One Title — Someone: 1 match", "    b/story.epub"]
    assert said.splitlines() == ["1 story couldn't be read. --populate-search DIR tries them again and says why."]


def test_progress_is_said_every_50_stories_while_reading(capsys, tmp_path):
    root = _root(tmp_path)
    for number in range(51):
        _write(root, f"s{number}.txt", _story_file(f"Story {number} has a dragon."))
        _add(root, f"https://example.com/{number}", f"s{number}.txt", title=f"Story {number}")
    code, _printed, said = _run(capsys, "--library-search", "dragon")
    assert code == 0
    assert "Reading stories for the search: 50 of 51 checked, 50 read." in said
    assert "Read 51 stories into the search index." in said


# ── --populate-search ────────────────────────────────────────────


def test_populate_search_reads_every_story_again_and_lists_the_unreadable(capsys, two_stories):
    (two_stories / "bad.epub").write_bytes(b"%PDF-1.4\n" + b"x" * 100)
    _add(two_stories, "https://example.com/bad", "bad.epub", title="Bad")
    code, printed, _said = _run(capsys, "--populate-search", str(two_stories))
    assert code == 0
    assert printed[0] == f"Reading every story in {_key(two_stories)} for the library's search..."
    assert printed[1] == "Read 3 stories (2 chapters)."
    assert printed[2] == "1 story couldn't be read:"
    assert printed[3].startswith("  bad.epub: ")
    # Read again every time it is asked.
    code, printed, _said = _run(capsys, "--populate-search", str(two_stories))
    assert printed[1] == "Read 3 stories (2 chapters)."


def test_populate_search_lists_a_story_whose_place_has_half_a_utf16_pair_in_it(capsys, two_stories):
    # A file name that isn't UTF-8 comes into the library with half a UTF-16 pair in its place, which the search can't store and no console prints: it is listed with that half written out as \udcff.
    _add(two_stories, "https://example.com/odd", "odd\udcff.txt", title="Odd")
    code, printed, _said = _run(capsys, "--populate-search", str(two_stories))
    assert code == 0
    assert printed[1:] == [
        "Read 2 stories (2 chapters).",
        "1 story couldn't be read:",
        "  odd\\udcff.txt: its address, place or title has a character the search can't store",
    ]


def test_populate_search_says_how_far_it_has_got_every_fifty_stories(capsys, tmp_path):
    root = _root(tmp_path)
    for number in range(51):
        _write(root, f"s{number}.txt", _story_file(f"Story {number}."))
        _add(root, f"https://example.com/{number}", f"s{number}.txt")
    code, printed, _said = _run(capsys, "--populate-search", str(root))
    assert code == 0
    assert printed[1:] == ["  50 of 51 stories read.", "Read 51 stories (51 chapters)."]


def test_populate_search_needs_an_indexed_library(capsys, tmp_path):
    folder = _root(tmp_path, "unscanned")
    code, _printed, said = _run(capsys, "--populate-search", str(folder))
    assert code == 1
    assert "no library is indexed at" in said


# ── the old index ────────────────────────────────────────────────


def test_neither_command_opens_the_old_index_and_both_say_it_can_go(capsys, monkeypatch, two_stories):
    old = portable.portable_root() / "library-search.db"
    old.write_bytes(b"an old index " * 100)
    Path(f"{old}-wal").write_bytes(b"its write-ahead log")
    Path(f"{old}-shm").write_bytes(b"its shared memory")
    before = {path.name: path.read_bytes() for path in portable.portable_root().iterdir() if path.name.startswith("library-search")}
    opened = []
    real_connect = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda database, *args, **kwargs: opened.append(str(database)) or real_connect(database, *args, **kwargs))
    for arguments in (["--library-search", "dragon"], ["--populate-search", str(two_stories)]):
        code, _printed, said = _run(capsys, *arguments)
        assert code == 0
        assert f"The old library search index, {old} " in said
        assert "is no longer used. It can be deleted" in said
    assert opened
    assert not [name for name in opened if Path(name).name.startswith("library-search")]
    after = {path.name: path.read_bytes() for path in portable.portable_root().iterdir() if path.name.startswith("library-search")}
    assert after == before


# ── --find-in ────────────────────────────────────────────────────


def test_find_in_lists_every_paragraph_with_a_match(capsys, tmp_path):
    path = _write(tmp_path, "story.txt", "Chapter 1: The Lake\n\nA dragon rests by the lake.\n\nNothing.\n\nChapter 2: The Keep\n\nThe dragon, the Dragon.\n")
    code, printed, _said = _run(capsys, "--find-in", str(path), "dragon")
    assert code == 0
    assert printed == [
        "Chapter 1: The Lake: A dragon rests by the lake.",
        "Chapter 2: The Keep: The dragon, the Dragon.",
        "2 paragraphs.",
    ]
    code, printed, _said = _run(capsys, "--find-in", str(path), "Dragon", "--match-case")
    assert printed == ["Chapter 2: The Keep: The dragon, the Dragon.", "1 paragraph."]
    code, printed, _said = _run(capsys, "--find-in", str(path), "lake", "--whole-word")
    assert printed == ["Chapter 1: The Lake", "Chapter 1: The Lake: A dragon rests by the lake.", "2 paragraphs."]
    code, printed, _said = _run(capsys, "--find-in", str(path), "griffin")
    assert code == 1
    assert printed == ["Not found."]


@pytest.mark.parametrize("arguments, said", [
    (["dragon", "--regex"], None),
    (["(", "--regex"], "isn't a regular expression Ficary can search with"),
    (["  "], "needs something to search for"),
    (["a" * 1_001, "--regex"], "Find takes regular expressions of up to 1,000"),
])
def test_find_in_says_what_is_wrong(capsys, tmp_path, arguments, said):
    path = _write(tmp_path, "story.txt", "A dragon.\n")
    code, _printed, error = _run(capsys, "--find-in", str(path), *arguments)
    if said is None:
        assert code == 0
    else:
        assert code == 1
        assert said in error


def test_find_in_a_file_that_isnt_there(capsys, tmp_path):
    code, _printed, error = _run(capsys, "--find-in", str(tmp_path / "missing.txt"), "dragon")
    assert code == 1
    assert "is not a file" in error


# ── after --update-library ───────────────────────────────────────


def test_an_updated_story_is_read_into_an_index_there_already(tmp_path):
    root = _root(tmp_path)
    path = _write(root, "story.txt", _story_file("A dragon."))
    _add(root, URL, "story.txt")
    cli._refresh_library_search_for(LibraryIndex.load(), root.resolve(), URL)
    # Nobody has searched yet: no index is made for it.
    assert not default_db_path().exists()
    with text_search.StoryTextIndex() as index:
        index.bring_up_to_date(LibraryIndex.load())
    path.write_text(_story_file("A griffin, now, instead."), encoding="utf-8")
    cli._refresh_library_search_for(LibraryIndex.load(), root.resolve(), URL)
    with text_search.StoryTextIndex() as index:
        assert index.bring_up_to_date(LibraryIndex.load()).read == 0
