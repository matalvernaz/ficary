"""An HTML story's title, author and fandom are read with their character references decoded.

The metadata at the top of an HTML story is HTML, so an apostrophe in its title is ``&#39;`` or ``&#x27;`` in the file. The reader stripped the tags from each value but left the references in, so the library stored "Firebird&#39;s Fury" and the story list read it out that way (Matt, 2026-12-01). Stories already in the index are put right when it is loaded, with no rescan.
"""

from __future__ import annotations

import json
from pathlib import Path

from ficary.library.index import LibraryIndex
from ficary.updater import extract_metadata

from .library_fixtures import ficary_html

TITLE = "Someone's Fury: Book III of the \"Bird\" Trilogy"
AUTHOR = "A. N. O'Author & Friend"
FANDOM = "Harry Potter & the Rest"


def test_ficarys_own_html_export_reads_back_as_written(tmp_path):
    """Ficary writes the table with Python's escape: ``&#x27;``, ``&quot;``, ``&amp;``."""
    path = Path(ficary_html(tmp_path, title=TITLE, author=AUTHOR, fandom=FANDOM))
    written = path.read_text(encoding="utf-8")
    assert "&#x27;" in written and "&amp;" in written
    metadata = extract_metadata(path)
    assert metadata.title == TITLE
    assert metadata.author == AUTHOR
    assert metadata.fandoms == [FANDOM]


def test_another_downloaders_decimal_references_are_decoded(tmp_path):
    """Other downloaders, and FanFiction.net itself, write an apostrophe as ``&#39;``."""
    path = tmp_path / "story.html"
    path.write_text(
        "<html><body><table>"
        "<tr><th>Title</th><td>Firebird&#39;s Fury: Book III</td></tr>"
        "<tr><th>Author</th><td><a href=\"https://www.fanfiction.net/u/1/\">Someone&#39;s Pen</a></td></tr>"
        "<tr><th>Category</th><td>Harry Potter</td></tr>"
        "<tr><th>Source</th><td>https://www.fanfiction.net/s/123/1/</td></tr>"
        "</table></body></html>",
        encoding="utf-8",
    )
    metadata = extract_metadata(path)
    assert metadata.title == "Firebird's Fury: Book III"
    assert metadata.author == "Someone's Pen"


def test_paragraph_labels_are_decoded_too(tmp_path):
    path = tmp_path / "story.html"
    path.write_text(
        "<html><body>"
        "<p>Title: Rock &amp; Roll&#39;s Last Stand</p>"
        "<p>Author: Someone</p>"
        "<p>https://www.fanfiction.net/s/456/1/</p>"
        "</body></html>",
        encoding="utf-8",
    )
    assert extract_metadata(path).title == "Rock & Roll's Last Stand"


def test_text_that_looks_like_a_tag_once_decoded_stays_text(tmp_path):
    """Tags come off first, so an escaped ``<b>`` in a title is kept as the words it is."""
    path = tmp_path / "story.html"
    path.write_text(
        "<html><body><table>"
        "<tr><th>Title</th><td>The &lt;b&gt; Tag <i>and</i> Me</td></tr>"
        "</table></body></html>",
        encoding="utf-8",
    )
    assert extract_metadata(path).title == "The <b> Tag and Me"


def test_stories_already_indexed_are_put_right_when_the_index_loads(tmp_path):
    index_path = tmp_path / "library-index.json"
    root = str(tmp_path / "library")
    index_path.write_text(json.dumps({
        "version": 1,
        "libraries": {
            root: {
                "last_scan": "2026-11-30T00:00:00Z",
                "stories": {
                    "https://www.fanfiction.net/s/123/1/": {
                        "relpath": "Harry Potter/Firebird's Fury.html",
                        "title": "Firebird&#39;s Fury: Book III",
                        "author": "Someone&#x27;s Pen",
                        "fandoms": ["Harry Potter &amp; the Rest"],
                        "adapter": "ffn",
                        "format": "html",
                        "adult": True,
                    },
                },
                "untrackable": [
                    {"relpath": "Misc/Old.html", "title": "Old &amp; Odd", "author": "Unknown"},
                ],
            },
        },
    }), encoding="utf-8")
    index = LibraryIndex.load(index_path)
    # The index files each story under its canonical address.
    (entry,) = index._data["libraries"][root]["stories"].values()
    assert entry["title"] == "Firebird's Fury: Book III"
    assert entry["author"] == "Someone's Pen"
    assert entry["fandoms"] == ["Harry Potter & the Rest"]
    # Nothing else about the entry changes.
    assert entry["relpath"] == "Harry Potter/Firebird's Fury.html"
    assert entry["adult"] is True
    assert index._data["libraries"][root]["untrackable"][0]["title"] == "Old & Odd"

    # Saved, it stays put right.
    index.save()
    saved = json.loads(index_path.read_text(encoding="utf-8"))
    (saved_entry,) = saved["libraries"][root]["stories"].values()
    assert saved_entry["title"] == "Firebird's Fury: Book III"


def test_a_title_with_a_plain_ampersand_is_left_alone(tmp_path):
    index_path = tmp_path / "library-index.json"
    root = str(tmp_path / "library")
    index_path.write_text(json.dumps({
        "version": 1,
        "libraries": {root: {"stories": {"https://archiveofourown.org/works/1": {"relpath": "a.epub", "title": "Bread & Butter", "author": "AT&T Fan"}}}},
    }), encoding="utf-8")
    (entry,) = LibraryIndex.load(index_path)._data["libraries"][root]["stories"].values()
    assert entry["title"] == "Bread & Butter"
    assert entry["author"] == "AT&T Fan"


def _an_index_holding(tmp_path, title: str, *, marked: bool) -> tuple:
    index_path = tmp_path / "library-index.json"
    root = str(tmp_path / "library")
    raw = {
        "version": 1,
        "libraries": {root: {"stories": {"https://archiveofourown.org/works/1": {"relpath": "a.epub", "title": title, "author": "Someone"}}}},
    }
    if marked:
        raw["character_references_decoded"] = True
    index_path.write_text(json.dumps(raw), encoding="utf-8")
    return index_path, root


def _title_after_loading(index_path, root) -> str:
    (entry,) = LibraryIndex.load(index_path)._data["libraries"][root]["stories"].values()
    return entry["title"]


def test_an_ampersand_before_letters_is_not_taken_for_a_reference(tmp_path):
    """html.unescape also decodes some names with no semicolon, as browsers do: "&not", "&reg", "&para". A title read from an EPUB is plain text, and was turned into "Love¬hing" (found in review, 2026-12-01)."""
    for title in ("Love&nothing", "Sirius&regulus", "Lost&paradise"):
        index_path, root = _an_index_holding(tmp_path, title, marked=False)
        assert _title_after_loading(index_path, root) == title


def test_the_details_are_decoded_once_and_the_index_marked(tmp_path):
    """Decoded on every load, a title whose own words hold a reference ("Love&amp;nothing", read correctly from its file now) lost a little more each time."""
    index_path, root = _an_index_holding(tmp_path, "Firebird&#39;s Fury", marked=False)
    index = LibraryIndex.load(index_path)
    index.save()
    saved = json.loads(index_path.read_text(encoding="utf-8"))
    assert saved["character_references_decoded"] is True
    (entry,) = saved["libraries"][root]["stories"].values()
    assert entry["title"] == "Firebird's Fury"

    index_path, root = _an_index_holding(tmp_path, "Love&amp;nothing", marked=True)
    assert _title_after_loading(index_path, root) == "Love&amp;nothing"


def test_a_new_index_is_marked_from_the_start(tmp_path):
    """Nothing in it was stored before details were decoded."""
    index_path = tmp_path / "library-index.json"
    index = LibraryIndex.load(index_path)
    index.save()
    assert json.loads(index_path.read_text(encoding="utf-8"))["character_references_decoded"] is True
