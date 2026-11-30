"""A story's word count is read back out of its file and kept in the
library index, so the story list's Details box can show it.

Every file Ficary writes carries a "Words" field in its metadata block.
Nothing read it back.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ficary.exporters import export_epub, export_html, export_txt
from ficary.models import Chapter, Story
from ficary.updater import _word_count_from, extract_metadata


def _story(words: int = 1234) -> Story:
    story = Story(
        id=7, title="Counted", author="Someone", summary="",
        url="https://www.fanfiction.net/s/7/1/",
    )
    story.metadata = {"status": "Complete", "category": "Original"}
    story.chapters = [Chapter(number=1, title="One", html="<p>" + "word " * words + "</p>")]
    return story


@pytest.mark.parametrize("exporter", [export_epub, export_html, export_txt])
def test_the_word_count_comes_back_out_of_each_kind_of_file(tmp_path, exporter):
    path = Path(exporter(_story(), str(tmp_path)))

    assert extract_metadata(path).words == 1234


def test_a_sites_own_figure_is_the_one_read_back(tmp_path):
    """The exporters write the site's count when it gives one, since that
    takes in what was not downloaded."""
    story = _story()
    story.metadata["words"] = "36,000"

    path = Path(export_html(story, str(tmp_path)))

    assert extract_metadata(path).words == 36000


@pytest.mark.parametrize(("written", "number"), [
    ("36,000", 36000),
    ("36000", 36000),
    ("1,234,567", 1234567),
    ("36.000", 36000),
    ("36,000 words", 36000),
    # A space between the thousands, as French and a good many other
    # languages write them, plain or of the kind that does not break.
    ("36 000", 36000),
    ("36\u00a0000", 36000),
    ("1 234 567 words", 1234567),
    # Digits of another script are digits.
    ("\u0663\u0666\u0660\u0660\u0660", 36000),
    ("about 5k", None),
    ("", None),
    (None, None),
])
def test_the_number_in_a_words_field(written, number):
    assert _word_count_from(written) == number


@pytest.mark.parametrize("written", [
    # Not whole numbers. Taking the full stop or the comma out of these
    # made 15 of one and a half.
    "1.5", "36.5", "1,5", "1,234.5", "1.234,5", "36,00", "12k", "-5",
    # A number that goes wrong part of the way along is not the part
    # before it went wrong: these gave 1, 1234, 36 and 1234.
    "1 234,567", "1 234 56", "36 0000", "1,234 567",
    # Python calls this a digit and will not make a number of it.
    "\u00b2",
    # More digits than Python will make a number of.
    "9" * 5000,
])
def test_a_words_field_that_is_not_a_whole_number_gives_no_count_and_no_error(written):
    """The field is someone else's text: a site's, or a file's that
    Ficary did not write. Nothing in it may stop the file being read."""
    assert _word_count_from(written) is None


def test_a_file_with_no_words_field_has_no_word_count(tmp_path):
    path = tmp_path / "Bare.html"
    path.write_text(
        "<html><body><p>Title: Bare</p><p>Author: Someone</p>"
        '<div class="chapter"><p>One line.</p></div></body></html>',
        encoding="utf-8",
    )

    assert extract_metadata(path).words is None


def test_a_story_whose_words_field_is_nonsense_is_still_indexed(tmp_path):
    """A field that could not be read stopped the whole file being read:
    the scan counted the story as an error and left it out of the list."""
    from ficary.library.index import LibraryIndex
    from ficary.library.scanner import scan

    library = tmp_path / "lib"
    library.mkdir()
    story = _story()
    story.metadata["words"] = "\u00b2"
    export_html(story, str(library))

    result = scan(library)

    assert result.errors == 0, result.error_files
    entries = [entry for _url, entry in LibraryIndex.load().stories_in(library)]
    assert [(entry["title"], entry["word_count"]) for entry in entries] == [("Counted", None)]


def test_a_scan_puts_the_word_count_in_the_index(tmp_path, monkeypatch):
    from ficary.library.index import LibraryIndex
    from ficary.library.scanner import scan

    library = tmp_path / "lib"
    library.mkdir()
    export_epub(_story(), str(library))

    scan(library)

    entries = [entry for _url, entry in LibraryIndex.load().stories_in(library)]
    assert [entry.get("word_count") for entry in entries] == [1234]
