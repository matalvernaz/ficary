"""A new download is sorted into the folder its fandom's stories are already in, whatever that folder is called.

A story is sorted into a folder named after its fandom as the site names it. A library sorted by hand names its folders its own way, so one fandom's stories can all be in a folder of another name. The next download of that fandom then found no folder of the site's name, asked to make one, and a second folder for the fandom appeared beside the first (2026-12-05: "it created a folder for a fandom I already have a folder for").

The library's index holds every story's fandom and the folder it is in, so the folder is looked up there. The example all through is the stories FanFiction.net files under "A Song of Ice and Fire", kept in a folder called "Game of Thrones".

The numbers in some of these are a real library's: 819 stories, where one fandom's seven stories were all in a folder of a shorter name, and another folder held 413 stories under its own name with 5 under the longer name another site gives that fandom.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from ficary import cli
from ficary import prefs as _p
from ficary.library.fandom_folders import (
    ONE_STORY_IN_THIS_MANY,
    STORIES_THAT_SHOW_IT_WAS_MEANT,
    fandoms_of,
    folder_a_fandom_is_kept_in,
    folders_that_are_no_fandoms,
    is_a_file_of,
    one_name_is_within_the_other,
    path_a_story_is_at,
    top_folder_of,
)
from ficary.library.index import SCHEMA_VERSION, LibraryIndex, default_index_path
from ficary.models import Story

FANDOM = "A Song of Ice and Fire"
FOLDER = "Game of Thrones"
# What another site calls the same fandom: its name, then who wrote it.
FANDOM_ELSEWHERE = "A Song of Ice and Fire - George R. R. Martin"


def kept(relpath: str, *fandoms: str) -> dict:
    """One story as the index holds it."""
    return {"relpath": relpath, "fandoms": list(fandoms)}


def stories(how_many: int, folder: str, fandom: str) -> list:
    """That many stories of one fandom in one folder. Each file is named after its fandom, less the characters no file on Windows may have in its name: FanFiction.net's trail, "Books > Harry Potter", has one."""
    name = re.sub(r'[<>:"/\\|?*]', "_", fandom)
    return [kept(f"{folder}/{name} {number}.html", fandom) for number in range(how_many)]


def folder_for(fandom: str, entries: list, *, gone: tuple = (), no_file_at: tuple = ()) -> str | None:
    """The folder ``fandom`` is kept in, in a library whose leftover folders have the usual names, where the folders in ``gone`` are no longer there, with all that was in them, and the paths in ``no_file_at`` hold no file any more."""
    return folder_a_fandom_is_kept_in(
        fandom,
        entries,
        not_fandom_folders=folders_that_are_no_fandoms("misc", "Adult", "Original Works"),
        is_a_file=lambda relpath: relpath not in no_file_at and top_folder_of(relpath) not in gone,
    )


# ── Which folder ──────────────────────────────────────────────────


def test_the_folder_that_holds_the_fandoms_stories_is_found():
    """A FanFiction.net story's file names the site's whole trail, and one saved from FicHub names the fandom alone. Both are the same fandom."""
    entries = [
        kept(f"{FOLDER}/one.html", f"Books > {FANDOM}"),
        kept(f"{FOLDER}/two.html", FANDOM),
        kept("Harry Potter/three.html", "Books > Harry Potter"),
    ]
    assert folder_for(FANDOM, entries) == FOLDER


def test_a_fandom_the_library_has_no_stories_of_has_no_folder():
    assert folder_for(FANDOM, stories(40, "Harry Potter", "Harry Potter")) is None
    assert folder_for(FANDOM, []) is None


@pytest.mark.parametrize("leftovers", ["misc", "Misc", "Adult", "Original Works", "unsorted", "Downloads", "Favourites", "To read"])
def test_the_folder_for_leftovers_is_never_a_fandoms_folder(leftovers):
    assert folder_for(FANDOM, stories(6, leftovers, FANDOM)) is None


def test_the_librarys_own_names_for_its_leftover_folders_are_left_out():
    """The three are named in the settings, and can be called anything."""
    named_in_the_settings = folders_that_are_no_fandoms("Everything Else", None, "My own stories")
    for folder in ("Everything Else", "everything else", "My own stories"):
        found = folder_a_fandom_is_kept_in(FANDOM, stories(6, folder, FANDOM), not_fandom_folders=named_in_the_settings, is_a_file=lambda relpath: True)
        assert found is None, folder
    # Given as they are written, they are known whatever their capitals.
    as_written = folder_a_fandom_is_kept_in(FANDOM, stories(6, "everything else", FANDOM), not_fandom_folders=["Everything Else"], is_a_file=lambda relpath: True)
    assert as_written is None


def test_a_story_in_the_librarys_own_folder_names_no_folder():
    assert folder_for(FANDOM, [kept("one.html", FANDOM), kept("two.html", FANDOM)]) is None


def test_of_two_folders_the_one_with_more_of_its_stories_is_the_one():
    entries = stories(3, "Westeros", FANDOM) + stories(5, FOLDER, FANDOM)
    assert folder_for(FANDOM, entries) == FOLDER
    assert folder_for(FANDOM, list(reversed(entries))) == FOLDER


def test_two_folders_with_as_many_give_the_same_answer_every_time():
    entries = stories(2, "Westeros", FANDOM) + stories(2, FOLDER, FANDOM)
    assert folder_for(FANDOM, entries) == FOLDER
    assert folder_for(FANDOM, list(reversed(entries))) == FOLDER
    # By name as a person reads it: a folder without its capital is not put after every folder with one.
    without_its_capital = stories(2, "Westeros", FANDOM) + stories(2, FOLDER.lower(), FANDOM)
    assert folder_for(FANDOM, without_its_capital) == FOLDER.lower()


def test_a_folder_that_is_no_longer_there_is_passed_over():
    """The index can be older than the folders: one renamed or taken away since the last scan is still named in it."""
    entries = stories(2, "Westeros", FANDOM) + stories(5, FOLDER, FANDOM)
    assert folder_for(FANDOM, entries, gone=(FOLDER,)) == "Westeros"
    assert folder_for(FANDOM, entries, gone=(FOLDER, "Westeros")) is None


# ── An index older than the files ─────────────────────────────────


def moved(from_folder: str, to_folder: str, how_many: int, fandom: str = FANDOM) -> list:
    """Stories the index first saw in one folder and a later reading found in another: it keeps the first place, and lists the second as a copy."""
    return [
        {"relpath": f"{from_folder}/{number}.html", "duplicate_relpaths": [f"{to_folder}/{number}.html"], "fandoms": [fandom]}
        for number in range(how_many)
    ]


def paths_in(folder: str, entries: list) -> tuple:
    """The first place of each of ``entries`` that is in ``folder``."""
    return tuple(entry["relpath"] for entry in entries if entry["relpath"].startswith(folder + "/"))


def test_stories_that_are_no_longer_where_the_index_has_them_do_not_count():
    """Both of a fandom's stories are moved out of a folder by hand and the folder is left where it is. The index still has them there, and the next download went back to the folder they were taken out of, with no question asked."""
    entries = stories(2, FOLDER, FANDOM) + stories(3, FOLDER, "Harry Potter")
    assert folder_for(FANDOM, entries) == FOLDER
    assert folder_for(FANDOM, entries, no_file_at=paths_in(FOLDER, stories(2, FOLDER, FANDOM))) is None


def test_what_is_left_of_a_fandom_in_a_folder_has_to_be_enough_by_itself():
    entries = stories(6, FOLDER, FANDOM)
    every_path = paths_in(FOLDER, entries)
    assert folder_for(FANDOM, entries, no_file_at=every_path[2:]) == FOLDER
    # One story left, in a folder of another name: one is a stray.
    assert folder_for(FANDOM, entries, no_file_at=every_path[1:]) is None


def test_the_folder_the_stories_are_in_now_wins_over_the_one_the_index_has_more_in():
    entries = stories(5, "Westeros", FANDOM) + stories(2, FOLDER, FANDOM)
    assert folder_for(FANDOM, entries) == "Westeros"
    assert folder_for(FANDOM, entries, no_file_at=paths_in("Westeros", entries)) == FOLDER


def test_a_story_moved_by_hand_counts_where_a_later_reading_found_it():
    """A reading of the library that finds a story it knows at another path keeps the old path and lists the new one as a copy. So this is what the index holds for a folder that was sorted out by hand and read in again."""
    entries = moved("Westeros", FOLDER, 2)
    assert folder_for(FANDOM, entries, no_file_at=paths_in("Westeros", entries)) == FOLDER
    assert path_a_story_is_at(entries[0], lambda relpath: relpath.startswith(FOLDER)) == f"{FOLDER}/0.html"


def test_a_copy_does_not_count_while_the_story_is_still_at_its_first_place():
    entries = moved("Westeros", FOLDER, 2)
    assert folder_for(FANDOM, entries) == "Westeros"
    assert path_a_story_is_at(entries[0], lambda relpath: True) == "Westeros/0.html"


def test_a_story_at_none_of_its_places_is_at_none():
    entries = moved("Westeros", FOLDER, 2)
    assert path_a_story_is_at(entries[0], lambda relpath: False) is None
    assert folder_for(FANDOM, entries, no_file_at=paths_in("Westeros", entries) + (f"{FOLDER}/0.html", f"{FOLDER}/1.html")) is None


def test_copies_of_the_wrong_shape_are_passed_over():
    there = lambda relpath: True  # noqa: E731
    assert path_a_story_is_at({"relpath": None, "duplicate_relpaths": "a/b.html"}, there) is None
    assert path_a_story_is_at({"relpath": 5, "duplicate_relpaths": [None, 5, f"{FOLDER}/a.html"]}, there) == f"{FOLDER}/a.html"
    assert path_a_story_is_at({}, there) is None


def test_only_the_files_of_the_fandom_asked_about_are_looked_for():
    """A library can hold thousands of stories on a disk that is slow to ask. And a copy is asked about only when the first place holds no file."""
    entries = stories(2, FOLDER, FANDOM) + moved("Westeros", FOLDER, 1) + stories(40, "Harry Potter", "Harry Potter") + moved("Old", "New", 3, fandom="Harry Potter")
    asked = []

    def noting(relpath: str) -> bool:
        asked.append(relpath)
        return not relpath.startswith("Westeros/")

    found = folder_a_fandom_is_kept_in(
        FANDOM, entries, not_fandom_folders=folders_that_are_no_fandoms(), is_a_file=noting,
    )
    assert found == FOLDER
    assert asked == [f"{FOLDER}/{FANDOM} 0.html", f"{FOLDER}/{FANDOM} 1.html", "Westeros/0.html", f"{FOLDER}/0.html"]


def test_other_fandoms_stories_are_counted_where_the_index_has_them():
    """Their files are not looked for, so one that has gone still makes its old folder look fuller. That leans toward asking: here the two stories are one in five, where a fresh index would make them the whole folder."""
    entries = stories(2, FOLDER, FANDOM) + stories(8, FOLDER, "Harry Potter")
    gone = paths_in(FOLDER, stories(8, FOLDER, "Harry Potter"))
    assert folder_for(FANDOM, entries, no_file_at=gone) is None


def test_a_path_leads_to_a_file_of_the_library_or_to_none(tmp_path):
    library = tmp_path / "library"
    (library / FOLDER / "deeper").mkdir(parents=True)
    (library / FOLDER / "one.html").write_bytes(b"")
    (library / FOLDER / "deeper" / "two.html").write_bytes(b"")
    (tmp_path / "outside.html").write_bytes(b"")
    assert is_a_file_of(library, f"{FOLDER}/one.html")
    # Windows writes the index's paths with a backslash.
    assert is_a_file_of(library, f"{FOLDER}\\one.html")
    assert is_a_file_of(library, f"{FOLDER}\\deeper/two.html")
    assert not is_a_file_of(library, f"{FOLDER}/three.html")
    # A folder is no file.
    assert not is_a_file_of(library, FOLDER)
    assert not is_a_file_of(library, f"{FOLDER}/deeper")
    assert not is_a_file_of(library, "")
    # What is outside the library says nothing about its folders, however the path gets there.
    assert (library / ".." / "outside.html").is_file()
    assert not is_a_file_of(library, "../outside.html")
    assert not is_a_file_of(library, f"{FOLDER}/../../outside.html")
    assert not is_a_file_of(library, f"./{FOLDER}/one.html")
    assert not is_a_file_of(library, str(tmp_path / "outside.html"))


@pytest.mark.parametrize(
    "written",
    [
        pytest.param("/{folder}/one.html", id="starts at the root"),
        pytest.param("\\{folder}\\one.html", id="starts at the root, with backslashes"),
        pytest.param("//{folder}/one.html", id="starts with two slashes"),
        pytest.param("{folder}//one.html", id="two slashes together"),
        pytest.param("{folder}\\/one.html", id="a backslash and a slash together"),
        pytest.param("{folder}/one.html/", id="ends in a slash"),
    ],
)
def test_a_path_with_nothing_between_two_slashes_is_no_file_of_the_library(tmp_path, written):
    """A scan writes a story's path as names with one slash between them, from the library's folder down. A path that starts at the root, or has nothing between two slashes, is not one a scan wrote. With the empty part dropped it would lead to a file inside the library, at a place the index never named."""
    library = tmp_path / "library"
    (library / FOLDER).mkdir(parents=True)
    (library / FOLDER / "one.html").write_bytes(b"")
    assert is_a_file_of(library, f"{FOLDER}/one.html")
    assert not is_a_file_of(library, written.format(folder=FOLDER))


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(PermissionError(13, "Permission denied"), id="may not be read"),
        # What Python before 3.13 raises for a path with a character no path can hold.
        pytest.param(ValueError("embedded null byte"), id="no path at all"),
    ],
)
def test_a_file_that_cannot_be_looked_at_is_not_there(tmp_path, monkeypatch, error):
    """Looking can fail for a reason that is none of the lookup's business. That is one story not counted, and not the end of the lookup."""
    library = tmp_path / "library"
    (library / FOLDER).mkdir(parents=True)
    (library / FOLDER / "one.html").write_bytes(b"")
    assert is_a_file_of(library, f"{FOLDER}/one.html")

    def cannot(self, **_options):
        raise error

    monkeypatch.setattr(Path, "is_file", cannot)
    assert not is_a_file_of(library, f"{FOLDER}/one.html")


# ── One story is not enough, unless the names agree ───────────────


def test_one_stray_story_in_another_fandoms_folder_is_not_enough():
    """A story saved into the wrong folder once would otherwise take every later story of its fandom there with it, with no question asked."""
    entries = stories(500, "Harry Potter", "Harry Potter") + stories(1, "Harry Potter", FANDOM)
    assert folder_for(FANDOM, entries) is None


def test_one_story_alone_in_a_folder_is_not_enough_either():
    assert STORIES_THAT_SHOW_IT_WAS_MEANT == 2
    assert folder_for(FANDOM, stories(1, FOLDER, FANDOM)) is None
    assert folder_for(FANDOM, stories(2, FOLDER, FANDOM)) == FOLDER


def test_a_few_stories_under_another_sites_name_for_the_folders_fandom_are_found():
    """The real library's numbers. Five in four hundred and eighteen is no fair part of the folder; the two names say it is the same fandom."""
    entries = stories(413, FANDOM, FANDOM) + stories(5, FANDOM, FANDOM_ELSEWHERE)
    assert folder_for(FANDOM_ELSEWHERE, entries) == FANDOM


def test_one_story_is_enough_when_the_names_agree():
    """The real library again: one story under the other site's name, among forty-seven under the folder's."""
    entries = stories(47, FANDOM, FANDOM) + stories(1, FANDOM, FANDOM_ELSEWHERE)
    assert folder_for(FANDOM_ELSEWHERE, entries) == FANDOM


def test_names_that_agree_are_not_enough_with_no_story_of_the_fandom_there():
    """The folder is found from where the fandom's stories are. Its name alone finds nothing."""
    assert folder_for(FANDOM_ELSEWHERE, stories(47, FANDOM, FANDOM)) is None


@pytest.mark.parametrize("folder, fandom", [
    ("Game of Thrones", "Game of Thrones (TV)"),
    ("A Song of Ice and Fire", "A Song of Ice and Fire - George R. R. Martin"),
    ("Lord of the Rings", "The Lord of the Rings - J. R. R. Tolkien"),
    ("Sherlock Holmes and friends", "Sherlock Holmes"),
    ("fate_stay night", "Fate/stay night"),
    ("STAR WARS", "Star Wars: The Clone Wars"),
])
def test_one_name_is_the_other_with_words_added(folder, fandom):
    assert one_name_is_within_the_other(folder, fandom)
    assert one_name_is_within_the_other(fandom, folder)


@pytest.mark.parametrize("folder, fandom", [
    ("Star Wars", "Star Trek"),
    ("It", "Italy"),
    ("Game of Thrones", "A Song of Ice and Fire"),
    ("Wars Star", "Star Wars"),
    ("Star and Wars", "Star Wars"),
    ("", "Star Wars"),
    ("...", "Star Wars"),
])
def test_names_that_only_look_alike_do_not_agree(folder, fandom):
    assert not one_name_is_within_the_other(folder, fandom)
    assert not one_name_is_within_the_other(fandom, folder)


# ── A fair part of the folder ─────────────────────────────────────


def test_a_shelf_that_holds_a_few_is_not_the_fandoms_folder():
    """Without this, the first download of a fandom with two stories on a shelf of somebody's best went in with them, with no question asked."""
    shelf = [kept(f"Bedtime reading/{number}.html", f"Fandom {number}") for number in range(9)]
    assert folder_for(FANDOM, shelf + stories(2, "Bedtime reading", FANDOM)) is None


def test_one_story_in_four_is_a_fair_part():
    assert ONE_STORY_IN_THIS_MANY == 4
    others = [kept(f"Shelf/{number}.html", f"Fandom {number}") for number in range(6)]
    assert folder_for(FANDOM, others + stories(2, "Shelf", FANDOM)) == "Shelf"
    one_more = others + [kept("Shelf/extra.html", "One more fandom")]
    assert folder_for(FANDOM, one_more + stories(2, "Shelf", FANDOM)) is None


def test_fandoms_kept_together_each_have_the_folder():
    """A folder for a whole setting, with three fandoms in it and none of them most of it."""
    entries = stories(10, "Marvel", "Avengers") + stories(8, "Marvel", "Spider-Man") + stories(7, "Marvel", "X-Men")
    assert folder_for("Avengers", entries) == "Marvel"
    assert folder_for("Spider-Man", entries) == "Marvel"
    assert folder_for("X-Men", entries) == "Marvel"


def test_stories_under_the_folders_own_name_count_as_what_the_folder_holds():
    """A file that names no fandom is given its folder's name by the scan, and so is every story from a site that calls the fandom what the folder is called. Nothing in the index tells the two apart, so both are counted: one story among them is a stray, and a fair part of them is not."""
    entries = stories(20, FOLDER, FOLDER)
    assert folder_for(FANDOM, entries + stories(1, FOLDER, FANDOM)) is None
    assert folder_for(FANDOM, entries + stories(6, FOLDER, FANDOM)) is None
    assert folder_for(FANDOM, entries + stories(7, FOLDER, FANDOM)) == FOLDER


def test_a_crossover_is_not_a_story_of_the_fandom():
    """Crossovers are kept with the crossovers, wherever that is."""
    entries = [
        kept("Mixed/one.html", f"Books > {FANDOM} + Harry Potter Crossover"),
        kept("Mixed/two.html", f"{FANDOM} - George R. R. Martin / Harry Potter - J. K. Rowling"),
        kept("Mixed/three.html", FANDOM, "Harry Potter"),
    ]
    assert folder_for(FANDOM, entries) is None


def test_crossovers_in_a_folder_are_no_part_of_what_it_holds():
    """The real library keeps a hundred crossovers in its biggest fandom's folder. They don't make the fandom a smaller part of it."""
    crossovers = [kept(f"{FOLDER}/crossover {number}.html", f"Books > Harry Potter + {FANDOM} Crossover") for number in range(100)]
    assert folder_for(FANDOM, crossovers + stories(2, FOLDER, FANDOM)) == FOLDER


def test_the_fandom_is_matched_whatever_its_capitals():
    assert folder_for(FANDOM.upper(), stories(2, FOLDER, FANDOM.lower())) == FOLDER
    assert folder_for(FANDOM.lower(), stories(2, FOLDER, FANDOM)) == FOLDER


def test_a_path_written_with_either_slash_names_its_folder():
    """Windows writes the index's paths with a backslash."""
    assert top_folder_of(f"{FOLDER}\\one.html") == FOLDER
    assert top_folder_of(f"{FOLDER}/deeper/one.html") == FOLDER
    assert top_folder_of("one.html") is None
    assert folder_for(FANDOM, [kept(f"{FOLDER}\\one.html", FANDOM), kept(f"{FOLDER}\\two.html", FANDOM)]) == FOLDER


def test_a_path_no_scan_writes_is_in_no_folder():
    """One that starts at the root, one that ends in a slash, one with nothing between two slashes. With the empty part dropped each would name a folder the index never said the story was in."""
    assert top_folder_of(f"/{FOLDER}/one.html") is None
    assert top_folder_of(f"\\{FOLDER}\\one.html") is None
    assert top_folder_of(f"{FOLDER}/one.html/") is None
    assert top_folder_of(f"{FOLDER}//one.html") is None
    assert top_folder_of("") is None


def test_an_entry_of_the_wrong_shape_is_passed_over():
    entries = [{}, {"relpath": None, "fandoms": [FANDOM]}, {"relpath": f"{FOLDER}/a.html", "fandoms": None}, {"relpath": f"{FOLDER}/b.html", "fandoms": [5, None]}]
    assert folder_for(FANDOM, entries + entries) is None
    assert fandoms_of({"fandoms": [f"Books > {FANDOM}", 5]}) == [FANDOM]
    # And what is no entry at all does not spoil the entries beside it.
    assert folder_for(FANDOM, [None, "a story", 5] + stories(2, FOLDER, FANDOM)) == FOLDER
    # Nor does an entry whose path is no path a scan writes, whichever fandom it is of. It is in no folder, so it adds nothing to one. Seven stories of another fandom in this folder would make two too small a part of it.
    of_another_fandom = [kept(f"{FOLDER}//{number}.html", "Harry Potter") for number in range(7)]
    assert folder_for(FANDOM, of_another_fandom + stories(2, FOLDER, FANDOM)) == FOLDER
    # And two of this fandom in it would make the folder the fandom's own.
    of_this_fandom = [kept(f"/{FOLDER}/c.html", FANDOM), kept(f"{FOLDER}/d.html/", FANDOM), kept("", FANDOM)]
    assert folder_for(FANDOM, of_this_fandom) is None


# ── Where a new story is sorted ───────────────────────────────────


def library_with(tmp_path, entries: list, folders: tuple = (FOLDER,), no_file_at: tuple = ()) -> Path:
    """A library folder with ``folders`` in it, and Ficary's own index file holding ``entries`` for it. Every story whose folder is one of them has its file where the index has it, and at each place the index lists a copy, but for the paths in ``no_file_at``."""
    library = tmp_path / "library"
    library.mkdir()
    for folder in folders:
        (library / folder).mkdir()
    for entry in entries:
        for place in [entry.get("relpath")] + list(entry.get("duplicate_relpaths") or []):
            # Either slash divides a path in the index: Windows writes a backslash.
            parts = re.split(r"[\\/]", place)
            if parts[0] in folders and place not in no_file_at:
                library.joinpath(*parts).parent.mkdir(parents=True, exist_ok=True)
                library.joinpath(*parts).write_bytes(b"")
    in_the_index = {f"https://www.fanfiction.net/s/{number}": entry for number, entry in enumerate(entries, start=1)}
    whole_index = {"version": SCHEMA_VERSION, "libraries": {str(library.resolve()): {"last_scan": None, "stories": in_the_index, "untrackable": []}}}
    default_index_path().write_text(json.dumps(whole_index), encoding="utf-8")
    return library


def sorting_into(library: Path, template: str = "{fandom}/{title} - {author}.{ext}", misc: str = "misc", adult: str = "Adult", original: str = "Original Works") -> SimpleNamespace:
    """What a download is told about the library it is sorted into."""
    return SimpleNamespace(
        output=str(library), format="html", _library_autosort=True, _library_template=template,
        _library_misc=misc, _library_adult=adult, _library_original=original,
    )


def a_story(category: str | None = f"Books > {FANDOM}", url: str = "https://www.fanfiction.net/s/999/1/A-Story") -> Story:
    story = Story(id=999, title="A Story", author="Someone", summary="", url=url)
    if category is not None:
        story.metadata["category"] = category
    story.metadata["rating"] = "T"
    return story


SIX_OF_THE_FANDOM = [kept(f"{FOLDER}/{number}.html", f"Books > {FANDOM}") for number in range(6)]


def test_a_new_story_is_sorted_into_the_folder_its_fandom_is_already_in(tmp_path, caplog):
    library = library_with(tmp_path, SIX_OF_THE_FANDOM)
    with caplog.at_level(logging.INFO, logger="ficary.cli"):
        assert cli._library_subdir_for(a_story(), sorting_into(library)) == Path(FOLDER)
    # Said where it is seen: in the status pane, and in the log file.
    assert [record.getMessage() for record in caplog.records] == [
        '"A Story" goes in the Game of Thrones folder, with the library\'s other A Song of Ice and Fire stories.',
    ]


def test_a_story_from_fichub_which_names_the_fandom_alone_goes_there_too(tmp_path):
    library = library_with(tmp_path, SIX_OF_THE_FANDOM)
    assert cli._library_subdir_for(a_story(category=FANDOM), sorting_into(library)) == Path(FOLDER)


def test_an_index_from_before_names_were_decoded_is_read_the_same(tmp_path):
    """Before 2.21.0 the index kept FanFiction.net's trail as the file writes it, "Books &gt; A Song of Ice and Fire", and it is put right as it is read. The real library's index was in that state."""
    as_stored_then = [kept(f"{FOLDER}\\{number}.html", f"Books &gt; {FANDOM}") for number in range(4)]
    as_stored_then += [kept(f"{FOLDER}\\fichub {number}.html", FANDOM) for number in range(3)]
    library = library_with(tmp_path, as_stored_then)
    assert cli._library_subdir_for(a_story(), sorting_into(library)) == Path(FOLDER)


def test_the_fandoms_own_folder_is_used_when_it_is_there(tmp_path, monkeypatch):
    """A folder of the site's name is where the story goes, as before, and the index is not read to find that out."""
    library = library_with(tmp_path, SIX_OF_THE_FANDOM, folders=(FOLDER, FANDOM))
    real_load = LibraryIndex.load
    read = []

    def noting(cls, path=None):
        read.append(path)
        return real_load(path)

    monkeypatch.setattr(LibraryIndex, "load", classmethod(noting))
    assert cli._library_subdir_for(a_story(), sorting_into(library)) == Path(FANDOM)
    assert read == []


def test_a_folder_the_index_remembers_and_the_library_no_longer_has_is_not_chosen(tmp_path):
    library = library_with(tmp_path, stories(6, "Westeros", FANDOM), folders=("Harry Potter",))
    assert cli._library_subdir_for(a_story(), sorting_into(library)) == Path(FANDOM)


@pytest.mark.parametrize("leading_out", ["..", "."])
def test_a_path_that_leads_out_of_the_library_names_no_folder_of_it(tmp_path, leading_out):
    """The folder's name comes from the index's paths, and the index can have been edited by hand or damaged. A story is never saved outside the library on its say, nor loose in the library's own folder. The files are really there, at the places those paths lead to, so it is not for want of a file that they do not count."""
    entries = stories(6, leading_out, FANDOM)
    library = library_with(tmp_path, entries, folders=("Harry Potter",))
    for entry in entries:
        (library / entry["relpath"]).write_bytes(b"")
        assert (library / entry["relpath"]).is_file()
        assert not is_a_file_of(library, entry["relpath"])
    assert cli._library_subdir_for(a_story(), sorting_into(library)) == Path(FANDOM)


@pytest.mark.parametrize("slash", ["/", "\\"])
def test_a_path_that_starts_at_the_root_names_no_folder_of_the_library(tmp_path, slash):
    """No scan writes a path that starts at the root, so an index that holds one was edited by hand or damaged. Read with its first slash dropped, each of these would lead to a file in the fandom's folder, and the files are really there, so it is not for want of a file that they do not count."""
    entries = [kept(f"{slash}{FOLDER}{slash}{number}.html", f"Books > {FANDOM}") for number in range(6)]
    library = library_with(tmp_path, entries)
    for number in range(6):
        (library / FOLDER / f"{number}.html").write_bytes(b"")
    assert cli._library_subdir_for(a_story(), sorting_into(library)) == Path(FANDOM)


@pytest.mark.parametrize("named", ["misc", "adult", "original"])
def test_stories_in_a_leftover_folder_of_the_librarys_own_naming_do_not_make_it_the_fandoms(tmp_path, named):
    """The real library has stories of one fandom in its misc folder, from before that fandom had a folder."""
    library = library_with(tmp_path, stories(6, "Everything else", FANDOM), folders=("Everything else",))
    args = sorting_into(library, **{named: "Everything else"})
    assert cli._library_subdir_for(a_story(), args) == Path(FANDOM)


def test_a_fandom_new_to_the_library_is_still_given_a_folder_of_its_own_name(tmp_path, caplog):
    library = library_with(tmp_path, stories(40, "Harry Potter", "Books > Harry Potter"), folders=("Harry Potter",))
    with caplog.at_level(logging.INFO, logger="ficary.cli"):
        assert cli._library_subdir_for(a_story(), sorting_into(library)) == Path(FANDOM)
    assert caplog.records == []


def test_a_crossover_still_goes_to_the_misc_folder(tmp_path):
    crossovers = [kept(f"{FOLDER}/{number}.html", f"Books > {FANDOM} + Harry Potter Crossover") for number in range(6)]
    library = library_with(tmp_path, crossovers + SIX_OF_THE_FANDOM)
    story = a_story(category=f"Books > {FANDOM} + Harry Potter Crossover")
    assert cli._library_subdir_for(story, sorting_into(library)) == Path("misc")


def test_an_original_story_still_goes_to_the_original_works_folder(tmp_path):
    """Its folder is named in the settings, not found: stories recorded under that name in some other folder don't move it."""
    library = library_with(tmp_path, stories(6, "Web serials", "Original Works"), folders=("Web serials",))
    story = a_story(category=None, url="https://www.royalroad.com/fiction/12345/a-story")
    assert cli._library_subdir_for(story, sorting_into(library)) == Path("Original Works")


def test_an_adult_story_still_goes_to_the_adult_folder(tmp_path):
    library = library_with(tmp_path, stories(6, "Shelf", "Adult"), folders=("Shelf",))
    story = a_story(category="romance", url="https://www.literotica.com/s/a-story")
    assert cli._library_subdir_for(story, sorting_into(library)) == Path("Adult")


def test_a_template_with_folders_under_the_fandom_keeps_them(tmp_path):
    library = library_with(tmp_path, SIX_OF_THE_FANDOM)
    args = sorting_into(library, template="{fandom}/{author}/{title}.{ext}")
    assert cli._library_subdir_for(a_story(), args) == Path(FOLDER, "Someone")


def test_a_template_that_does_not_start_with_the_fandom_is_left_alone(tmp_path):
    """There the first part of a story's path is not its fandom's folder, so the index has nothing to say about fandom folders."""
    by_rating = [kept(f"T/{FOLDER}/{number}.html", f"Books > {FANDOM}") for number in range(6)]
    library = library_with(tmp_path, by_rating, folders=("T",))
    args = sorting_into(library, template="{rating}/{fandom}/{title}.{ext}")
    assert cli._library_subdir_for(a_story(), args) == Path("T", FANDOM)
    for_grown_ups = a_story()
    for_grown_ups.metadata["rating"] = "M"
    assert cli._library_subdir_for(for_grown_ups, args) == Path("M", FANDOM)


def test_a_template_with_no_folders_is_left_alone(tmp_path):
    library = library_with(tmp_path, SIX_OF_THE_FANDOM)
    args = sorting_into(library, template="{fandom} - {title}.{ext}")
    assert cli._library_subdir_for(a_story(), args) == Path(".")
    assert cli._library_subdir_for(a_story(), sorting_into(library, template="{fandom}")) == Path(".")


def test_an_index_that_cannot_be_read_does_not_stop_the_download(tmp_path, monkeypatch):
    library = library_with(tmp_path, SIX_OF_THE_FANDOM)

    def unreadable(cls, path=None):
        raise OSError("the index is on a drive that has gone")

    monkeypatch.setattr(LibraryIndex, "load", classmethod(unreadable))
    assert cli._library_subdir_for(a_story(), sorting_into(library)) == Path(FANDOM)


def test_a_library_that_was_never_scanned_sorts_by_the_sites_name(tmp_path):
    """The other library is a copy of the first, file for file, that the index has never been shown. What the index holds for one library says nothing about another."""
    library = library_with(tmp_path, SIX_OF_THE_FANDOM)
    another = tmp_path / "another library"
    (another / FOLDER).mkdir(parents=True)
    for entry in SIX_OF_THE_FANDOM:
        (another / entry["relpath"]).write_bytes(b"")
    assert cli._library_subdir_for(a_story(), sorting_into(another)) == Path(FANDOM)
    assert cli._library_subdir_for(a_story(), sorting_into(library)) == Path(FOLDER)


def test_what_the_lookup_looked_at_is_written_to_the_log(tmp_path, caplog):
    """The download this decides is on somebody else's computer, and a lookup that finds nothing changes nothing that can be seen. The log file says what it had to go on."""
    library = library_with(tmp_path, SIX_OF_THE_FANDOM)
    another = tmp_path / "another library"
    another.mkdir()
    with caplog.at_level(logging.DEBUG, logger="ficary.cli"):
        cli._library_subdir_for(a_story(), sorting_into(library))
        cli._library_subdir_for(a_story(), sorting_into(another))
    looked = [record.getMessage() for record in caplog.records if record.levelno == logging.DEBUG]
    assert looked == [
        "Fandom folder lookup for A Song of Ice and Fire: the index has 6 stories for this library, and 0 of the places it has for this fandom's stories hold no file now; kept in Game of Thrones.",
        "Fandom folder lookup for A Song of Ice and Fire: the index has 0 stories for this library, and 0 of the places it has for this fandom's stories hold no file now; kept in no folder.",
    ]


def test_stories_moved_out_since_the_last_scan_send_nothing_back_to_their_old_folder(tmp_path, caplog):
    """The folder is still there and the index still has six stories in it, and not one of the files is. The story is sorted by the site's name, which is where the main window asks before it makes a folder, and the log says why."""
    moved_out = tuple(entry["relpath"] for entry in SIX_OF_THE_FANDOM)
    library = library_with(tmp_path, SIX_OF_THE_FANDOM, no_file_at=moved_out)
    assert (library / FOLDER).is_dir()
    with caplog.at_level(logging.DEBUG, logger="ficary.cli"):
        assert cli._library_subdir_for(a_story(), sorting_into(library)) == Path(FANDOM)
    assert [record.getMessage() for record in caplog.records] == [
        "Fandom folder lookup for A Song of Ice and Fire: the index has 6 stories for this library, and 6 of the places it has for this fandom's stories hold no file now; kept in no folder.",
    ]


def test_stories_moved_by_hand_and_read_in_again_are_followed_to_where_they_are(tmp_path):
    """Sorted out by hand from one folder into another, then read in again: the index keeps each story's old path and lists the new one as a copy. The old folder is still there, with other things in it."""
    entries = moved("Westeros", FOLDER, 3) + stories(2, "Westeros", "Harry Potter")
    library = library_with(tmp_path, entries, folders=("Westeros", FOLDER), no_file_at=paths_in("Westeros", moved("Westeros", FOLDER, 3)))
    assert cli._library_subdir_for(a_story(), sorting_into(library)) == Path(FOLDER)


def test_with_no_index_at_all_a_story_is_sorted_by_the_sites_name(tmp_path):
    library = tmp_path / "library"
    (library / FOLDER).mkdir(parents=True)
    assert not default_index_path().exists()
    assert cli._library_subdir_for(a_story(), sorting_into(library)) == Path(FANDOM)
    # Looking did not make an index file, which the next scan would take for a library with nothing in it.
    assert not default_index_path().exists()


# ── The main window ───────────────────────────────────────────────


@pytest.fixture
def main_window(wx_app, monkeypatch):
    """The main window, with the questions it asks about a new fandom folder kept in ``asked`` and answered yes."""
    if not os.environ.get("DISPLAY"):
        pytest.skip("the main window needs a display (run under xvfb-run -a)")
    from ficary.gui import MainFrame

    frame = MainFrame()
    frame.asked = []

    def ask(fandom_key, target):
        frame.asked.append(fandom_key)
        return True

    monkeypatch.setattr(frame, "_ask_create_fandom_folder", ask)
    yield frame
    frame.Destroy()


def saving_into(frame, monkeypatch, library: Path):
    """The settings of a download whose Save to folder is the library."""
    real_get = frame.prefs.get
    answers = {_p.KEY_LIBRARY_PATH: str(library), _p.KEY_LIBRARY_MISC_FOLDER: "misc"}
    monkeypatch.setattr(frame.prefs, "get", lambda key, default=None: answers[key] if key in answers else real_get(key, default))
    return replace(frame._snapshot_download_params(), raw_output_dir=str(library), fmt="html")


def test_the_main_window_saves_with_the_fandoms_other_stories_and_asks_nothing(main_window, tmp_path, monkeypatch):
    """It asked "Create folder 'A Song of Ice and Fire' for this fandom?", and Yes made the second folder."""
    library = library_with(tmp_path, SIX_OF_THE_FANDOM)
    params = saving_into(main_window, monkeypatch, library)
    assert Path(main_window._resolve_output_dir(a_story(), params)) == library / FOLDER
    assert main_window.asked == []
    assert sorted(folder.name for folder in library.iterdir()) == [FOLDER]


def test_the_main_window_still_asks_before_making_a_folder_for_a_new_fandom(main_window, tmp_path, monkeypatch):
    library = library_with(tmp_path, stories(40, "Harry Potter", "Books > Harry Potter"), folders=("Harry Potter",))
    params = saving_into(main_window, monkeypatch, library)
    assert Path(main_window._resolve_output_dir(a_story(), params)) == library / FANDOM
    assert main_window.asked == [FANDOM]
    assert (library / FANDOM).is_dir()
