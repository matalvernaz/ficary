"""Tests that the reader opens story files from any program, in the layouts found in a real library: web pages from other downloaders, plain text files, and EPUB books Ficary didn't make. Every story here is made up."""
from __future__ import annotations

import logging
import zipfile
from pathlib import Path
from urllib.parse import quote

import pytest

from ficary import updater
from ficary.reader import any_file
from ficary.reader.any_file import Section, StoryFileError, read_story_file, split_long_sections
from ficary.reader.source import ReaderChapter, ReaderSourceError, StorySource
from tests.library_fixtures import ficary_epub, ficary_html, ficary_txt


def _write(tmp_path: Path, name: str, content: str, encoding: str = "utf-8") -> Path:
    path = tmp_path / name
    path.write_bytes(content.encode(encoding))
    return path


def _headings(story) -> list[str]:
    return [section.heading for section in story.sections]


def _all_text(story) -> str:
    return "\n\n".join(section.text for section in story.sections)


# Web pages from other downloaders

TITLE_AND_AUTHOR_PAGE = """<html><head><title>Lanterns Over the Marsh</title>
<meta http-equiv="Content-Type" content="text/html; charset=utf-8"></head><body>
<p>Title: Lanterns Over the Marsh</p>
<p>Author: <a href="https://example.org/u/1/">Wren Fallow</a></p>
<p>Category: Original</p>
<p>Genre: Adventure</p>
<p>Summary: Two lamplighters cross the marsh at night and find the lights have moved. Nobody believes them.</p>
<p>Rating: T</p>
<p>Chapters: 2</p>
<p>Words: 1,234</p>
<p>Published: 2020-01-02</p>
<p><a href="https://example.org/s/1/1">https://example.org/s/1/1</a></p>
<h2>Chapter 1: The Wrong Bank</h2>
<div class="storytext" id="storytext"><p>The first lantern was where it always was.</p><p>The second was not.</p></div>
<h2>Chapter 2: Reeds</h2>
<div class="storytext" id="storytext"><p>They waded in up to their knees.</p></div>
</body></html>"""


def test_a_page_with_a_title_page_of_details_opens_at_its_first_chapter(tmp_path):
    story = read_story_file(_write(tmp_path, "lanterns.html", TITLE_AND_AUTHOR_PAGE))

    assert story.title == "Lanterns Over the Marsh"
    assert _headings(story) == ["Chapter 1: The Wrong Bank", "Chapter 2: Reeds"]
    assert story.sections[0].text == "The first lantern was where it always was.\n\nThe second was not."
    assert "Genre" not in _all_text(story)


def test_a_title_starting_with_letters_that_look_like_a_chapter_number_is_still_a_title(tmp_path):
    """"Child" is "Ch" and Roman-numeral letters; the page's title page must not be taken for a chapter because of it."""
    page = TITLE_AND_AUTHOR_PAGE.replace("Lanterns Over the Marsh", "Child of Embers")

    story = read_story_file(_write(tmp_path, "child.html", page))

    assert _headings(story) == ["Chapter 1: The Wrong Bank", "Chapter 2: Reeds"]


@pytest.mark.parametrize("heading, names_a_chapter", [
    ("Chapter 3", True), ("Chapter XII: The Inn", True), ("Ch.3", True), ("Ch. 3", True), ("Chapter12", True),
    ("CHAPTER TWENTY-ONE", True), ("Part II", True), ("XIV", True), ("Seven", True), ("Prologue", True), ("12. The Inn", True),
    ("Child of Embers", False), ("Chi Energy", False), ("Chill", False), ("Civil Twilight", False), ("Mild", False), ("Vivid", False), ("Partial Eclipse", False),
])
def test_what_counts_as_a_heading_that_names_a_chapter(heading, names_a_chapter):
    assert bool(any_file._CHAPTER_LIKE_HEADING.match(heading)) == names_a_chapter


FANFICTION_DOWNLOADER_PAGE = """<html><head><meta name="author" content="Wren Fallow">
<title>Harbour Lights: Chapter 1</title></head><body>
<div style="text-align: center"><h1>Harbour Lights</h1></div>
<b>Title:</b> Harbour Lights<br>
<b>Author:</b> Wren Fallow<br>
<b>Words:</b> 98542<br>
<b>Summary:</b> A short summary that runs on for a while about boats.<br>
<!--CHAPTER START-->
<h2 class="chapterffdl">*Chapter 1*: Chapter 1</h2>
<p>The tide came in.</p>
<h2 class="chapterffdl">*Chapter 2*: The Breakwater</h2>
<p>The tide went out.</p>
</body></html>"""


def test_a_fanfiction_downloader_page_loses_its_stars_and_doubled_chapter_names(tmp_path):
    story = read_story_file(_write(tmp_path, "harbour.html", FANFICTION_DOWNLOADER_PAGE))

    assert _headings(story) == ["Chapter 1", "Chapter 2: The Breakwater"]
    assert story.author == "Wren Fallow"


FICLAB_PAGE = """<!DOCTYPE html><html><head><title>Cold Iron</title><style>body {}</style></head>
<body class="serif">
<div id="menu"><ul id="menu-icon-box"><li id="menu-a-plus" class="menu-icon-item">A</li>
<li id="menu-a-minus" class="menu-icon-item">A</li></ul>
<ul id="menu-toc"><li><a href="#cover">Cover</a></li><li><a href="#copyright">Copyright Information</a></li>
<li><a href="#summary">Summary</a></li><li><a href="#c1">Chapter 1</a></li><li><a href="#c2">Chapter 2</a></li></ul></div>
<h1>Table of Contents</h1>
<p><a href="#cover">Cover</a></p><p><a href="#copyright">Copyright Information</a></p><p><a href="#summary">Summary</a></p>
<p><a href="#c1">Chapter 1</a></p><p><a href="#c2">Chapter 2</a></p>
<h1 id="copyright">Copyright Information</h1>
<p>This story was downloaded by a program on a date.</p>
<p>The content of this file is the property of its author.</p>
<p>ID: abc/def</p>
<h1 id="summary">Summary</h1>
<p>title Cold Iron</p><p>author Wren Fallow</p><p>https://example.org/s/2/</p>
<h2>Description</h2><p>A smith refuses a commission.</p>
<h1 id="c1">Chapter 1</h1>
<p>The forge was cold.</p><p>Nobody came.</p>
<h1 id="c2">Chapter 2</h1>
<p>Somebody came.</p>
</body></html>"""


def test_a_ficlab_page_leaves_out_its_menu_contents_copyright_and_summary(tmp_path):
    story = read_story_file(_write(tmp_path, "cold iron.html", FICLAB_PAGE))

    assert _headings(story) == ["Chapter 1", "Chapter 2"]
    assert story.sections[0].text == "The forge was cold.\n\nNobody came."


AO3_PAGE = """<!DOCTYPE html><html><head><title>Paper Boats - Wren Fallow - Original Work</title></head><body>
<div id="preface">
<p class="message"><b>Paper Boats</b><br>Posted originally on the Archive.</p>
<div class="meta"><dl class="tags"><dt>Rating:</dt><dd>General Audiences</dd></dl>
<h1>Paper Boats</h1><div class="byline">by <a rel="author" href="https://example.org/users/wren">Wren Fallow</a></div>
<p>Summary</p><blockquote class="userstuff"><p>Folding boats, a long afternoon, a river that will not stay still.</p></blockquote></div>
</div>
<div id="chapters" class="userstuff">
<div class="meta group"><h2 class="heading">Chapter 1: Folding</h2></div>
<div class="userstuff"><p>She folded the first boat badly.</p></div>
<div class="meta group"><h2 class="heading">Chapter 2: Launching</h2></div>
<div class="userstuff"><p>It sank.</p></div>
</div>
<div id="afterword"><div class="meta"><h2>Afterword</h2><p>Thanks for reading.</p></div></div>
</body></html>"""


def test_an_ao3_page_leaves_out_its_title_page_and_keeps_its_afterword(tmp_path):
    story = read_story_file(_write(tmp_path, "paper boats.html", AO3_PAGE))

    assert _headings(story) == ["Chapter 1: Folding", "Chapter 2: Launching", "Afterword"]
    assert "General Audiences" not in _all_text(story)
    assert story.author == "Wren Fallow"


FICHUB_PAGE = """<!doctype html><html lang="en"><head><title>Saltwater Clocks by wfallow</title></head><body>
<h1><span class="title">Saltwater Clocks</span></h1>
<h2>by <span class="author">wfallow</span></h2>
<div><p>Clocks that run on the tide, and the one that stopped.</p></div>
<p>Original source: <a href="https://example.org/s/3/">https://example.org/s/3/</a></p>
<p>Chapters: 2</p>
<p>Words: 4000</p>
<nav id="contents-list"><ol><li><a href="#chapter-1">None</a></li><li><a href="#chapter-2">None</a></li></ol></nav>
<section id="chapter-1"><h2>None</h2><p>The clock struck low tide.</p><a href="#contents-list">Back to contents</a></section>
<section id="chapter-2"><h2>None</h2><p>The clock stopped.</p><a href="#contents-list">Back to contents</a></section>
</body></html>"""


def test_fichub_chapters_headed_none_are_called_by_their_numbers(tmp_path):
    story = read_story_file(_write(tmp_path, "saltwater.html", FICHUB_PAGE))

    assert _headings(story) == ["Chapter 1", "Chapter 2"]
    assert story.sections[0].text == "The clock struck low tide."
    assert story.author == "wfallow"


EFICTION_PAGE = """<html><head><meta http-equiv="Content-Type" content="text/html; charset=ISO-8859-1">
<title>Archive :: Glass Orchard</title></head><body>
<div id="pagetitle"><a href="viewstory.php?sid=4">Glass Orchard</a> by <a href="viewuser.php?uid=77">Wren Fallow</a></div>
<div class="content"><span class="label">Summary: </span>Trees made of glass and the one gardener allowed near them.<br>
<span class="label">Rated:</span> T<br><span class="label">Categories:</span> Original<br></div>
<div class='chaptertitle'><a name='1'></a>First Frost by Wren Fallow</div>
<div class='chapter'><p>The first tree cracked in the night.</p></div>
<div class='chaptertitle'><a name='2'></a>Stand by Me by Wren Fallow</div>
<div class='chapter'><p>She stood by it until morning.</p></div>
</body></html>"""


def test_an_efiction_archive_page_takes_the_byline_off_its_chapter_titles(tmp_path):
    story = read_story_file(_write(tmp_path, "glass orchard.html", EFICTION_PAGE, encoding="cp1252"))

    assert story.author == "Wren Fallow"
    assert _headings(story) == ["First Frost", "Stand by Me"]


def test_a_page_with_chapter_lines_but_no_headings_is_split_at_them(tmp_path):
    page = (
        "<html><body><p><b>Chapter 1</b></p><p>Rain on the roof.</p>"
        "<p><b>Chapter 2 - The Leak</b></p><p>Rain in the kitchen.</p></body></html>"
    )

    story = read_story_file(_write(tmp_path, "rain.html", page))

    assert _headings(story) == ["Chapter 1", "Chapter 2 - The Leak"]
    assert _all_text(story) == "Rain on the roof.\n\nRain in the kitchen."


def test_paragraphs_inside_wrapping_divs_stay_separate_paragraphs(tmp_path):
    page = (
        "<html><body><div class='a'><div class='b'><h2>One</h2><div><p>First.</p><p>Second.</p></div>"
        "<div>Third, in a div.</div>Fourth, loose.<br>Fifth, after a break.<p>Sixth, in its own.</p>Seventh, loose again.</div></div></body></html>"
    )

    story = read_story_file(_write(tmp_path, "wrapped.html", page))

    assert story.sections[0].text == (
        "First.\n\nSecond.\n\nThird, in a div.\n\nFourth, loose.\nFifth, after a break.\n\nSixth, in its own.\n\nSeventh, loose again."
    )


def test_a_scene_break_rule_is_said_as_a_break(tmp_path):
    page = "<html><body><h2>One</h2><p>Before.</p><hr><p>After.</p></body></html>"

    story = read_story_file(_write(tmp_path, "break.html", page))

    assert story.sections[0].text == "Before.\n\n* * *\n\nAfter."


def test_hidden_text_and_navigation_links_are_left_out(tmp_path):
    page = (
        "<html><body><nav>Home | Next</nav><h2>One</h2><p>Seen.</p>"
        "<p style='display: none'>Hidden.</p><div hidden>Also hidden.</div>"
        "<div class='chapter_nav'>Previous chapter</div><script>var x = 1;</script></body></html>"
    )

    story = read_story_file(_write(tmp_path, "hidden.html", page))

    assert _all_text(story) == "Seen."


def test_a_page_in_windows_1252_that_says_it_is_latin_1_keeps_its_curly_quotes(tmp_path):
    page = (
        "<html><head><meta charset='iso-8859-1'></head><body><h2>One</h2>"
        "<p>“Don’t,” she said — twice.</p></body></html>"
    )

    story = read_story_file(_write(tmp_path, "quotes.html", page, encoding="cp1252"))

    assert story.sections[0].text == "“Don’t,” she said — twice."


def test_a_short_first_chapter_without_a_chapter_name_is_not_taken_for_a_title_page(tmp_path):
    page = "<html><body><h2>Before</h2><p>Snow fell.</p><h2>After</h2><p>It melted.</p><p>The river rose.</p></body></html>"

    story = read_story_file(_write(tmp_path, "snow.html", page))

    assert _headings(story) == ["Before", "After"]


def test_a_one_sentence_opening_before_the_first_heading_is_kept(tmp_path):
    """Where a title page would be, a lone short line counts as the story's title, but a sentence is story."""
    page = "<html><body><p>Snow fell.</p><h2>Chapter 1</h2><p>It melted.</p><h2>Chapter 2</h2><p>The river rose.</p></body></html>"

    story = read_story_file(_write(tmp_path, "snow.html", page))

    assert len(story.sections) == 3
    assert story.sections[0].text == "Snow fell."


def test_chapters_are_split_where_headings_name_them_even_when_scene_headings_outnumber_them(tmp_path):
    page = (
        "<html><body><h2>Chapter 1</h2><h3>Morning</h3><p>A.</p><h3>Noon</h3><p>B.</p><h3>Night</h3><p>C.</p>"
        "<h2>Chapter 2</h2><h3>Dawn</h3><p>D.</p></body></html>"
    )

    story = read_story_file(_write(tmp_path, "scenes.html", page))

    assert _headings(story) == ["Chapter 1", "Chapter 2"]
    assert story.sections[0].text == "Morning\n\nA.\n\nNoon\n\nB.\n\nNight\n\nC."


def test_headings_split_at_the_level_that_names_the_chapters(tmp_path):
    page = (
        "<html><body><h1>Book One</h1><h2>Chapter 1</h2><p>A.</p><h3>Scene</h3><p>B.</p>"
        "<h2>Chapter 2</h2><p>C.</p></body></html>"
    )

    story = read_story_file(_write(tmp_path, "levels.html", page))

    assert _headings(story) == ["Chapter 1", "Chapter 2"]
    # The author's own subheading stays in its chapter, as part of the story.
    assert story.sections[0].text == "A.\n\nScene\n\nB."


# What is left out before the first chapter, and what is kept

@pytest.mark.parametrize("first_chapter", [
    # A short chapter with a name that isn't a chapter number, and one short line.
    "<h2>Silence</h2><p>Nothing moved</p>",
    # A chapter written as a script, every line under a speaker's name.
    "<h2>Rehearsal</h2><p>ANNA: You're late.</p><p>BEN: The bus was.</p><p>ANNA: Again?</p>",
    # A chapter named with "by", like a byline.
    "<h2>By the Sea</h2><p>The tide came in.</p>",
    # Chapters named like a downloader's pages about the story.
    "<h2>Information</h2><p>The spy read the file twice.</p>",
    "<h2>About</h2><p>About noon, the bell rang.</p>",
    # Every line starting with "By", as bylines do.
    "<h2>Morning</h2><p>By dawn the snow had gone.</p><p>By noon, so had she.</p>",
    # A poem whose lines read like a title and its byline.
    "<h2>Waiting</h2><p>We waited by the door</p><p>She sat by the fire</p>",
    # A list, numbered like a table of contents.
    "<h2>Packing</h2><p>1. Rope</p><p>2. Lamp</p><p>3. Bread</p>",
])
def test_a_first_chapter_that_only_looks_like_a_page_about_the_story_is_kept(tmp_path, first_chapter):
    page = f'<html><head><meta name="author" content="Wren Fallow"></head><body>{first_chapter}<h2>Later</h2><p>Then the next thing happened.</p></body></html>'

    story = read_story_file(_write(tmp_path, "story.html", page))

    assert len(story.sections) == 2
    assert story.sections[1].heading == "Later"


def test_a_title_page_with_rules_between_its_details_is_left_out(tmp_path):
    page = (
        "<html><body><p>Title: Moss and Stone</p><hr><p>Rating: T</p><hr><p>Words: 5</p><hr>"
        "<h2>Chapter 1</h2><p>Green.</p><h2>Chapter 2</h2><p>Grey.</p></body></html>"
    )

    story = read_story_file(_write(tmp_path, "moss.html", page))

    assert _headings(story) == ["Chapter 1", "Chapter 2"]


def test_a_text_files_title_page_with_ruled_lines_between_its_details_is_left_out(tmp_path):
    text = (
        "Title: Moss and Stone\n\n==========\n\nAuthor: Wren Fallow\n\n==========\n\nRating: T\n\n==========\n\n"
        "Chapter 1: Moss\n\nGreen.\n\nChapter 2: Stone\n\nGrey.\n"
    )

    story = read_story_file(_write(tmp_path, "moss.txt", text))

    assert _headings(story) == ["Chapter 1: Moss", "Chapter 2: Stone"]


# Plain text files

def test_a_text_file_is_split_at_its_chapter_lines(tmp_path):
    text = (
        "Moss and Stone\nby Wren Fallow\n\n"
        "Prologue\n\nBefore anything.\n\n"
        "Chapter 1: Moss\n\nGreen.\n\n"
        "CHAPTER TWO\n\nGrey.\n\n"
        "Ch. 3 - Stone\n\nHard.\n\n"
        "Epilogue\n\nAfter everything.\n"
    )

    story = read_story_file(_write(tmp_path, "moss.txt", text))

    assert _headings(story) == ["Prologue", "Chapter 1: Moss", "CHAPTER TWO", "Ch. 3 - Stone", "Epilogue"]
    assert story.sections[2].text == "Grey."


def test_a_text_files_title_byline_and_source_lines_are_left_out(tmp_path):
    text = (
        "Moss and Stone\nby Wren Fallow\nSource: https://example.org/s/9/\n\n"
        "Chapter 1: Moss\n\nGreen.\n\nChapter 2: Stone\n\nGrey.\n"
    )

    story = read_story_file(_write(tmp_path, "Moss and Stone - Wren Fallow.txt", text))

    assert _headings(story) == ["Chapter 1: Moss", "Chapter 2: Stone"]


def test_a_sentence_that_starts_with_chapter_is_not_a_heading(tmp_path):
    text = (
        "Chapter 1\n\nShe read the book.\n\n"
        "Chapter 12 was the worst part of it.\n\n"
        "Chapter 2\n\nShe read another.\n"
    )

    story = read_story_file(_write(tmp_path, "book.txt", text))

    assert _headings(story) == ["Chapter 1", "Chapter 2"]
    assert "Chapter 12 was the worst part of it." in story.sections[0].text


def test_a_chapter_line_numbered_lower_than_the_last_is_story_not_a_heading(tmp_path):
    text = (
        "Chapter 1\n\nOne.\n\nChapter 2\n\nTwo.\n\nChapter 3\n\nThree.\n\n"
        "Chapter 2\n\nShe said that, reading aloud.\n\nChapter 4\n\nFour.\n"
    )

    story = read_story_file(_write(tmp_path, "count.txt", text))

    assert _headings(story) == ["Chapter 1", "Chapter 2", "Chapter 3", "Chapter 4"]


def test_a_new_book_can_start_its_chapters_again_from_one(tmp_path):
    text = "Chapter 1\n\nA.\n\nChapter 2\n\nB.\n\nBook Two\n\nChapter 1\n\nC.\n"

    story = read_story_file(_write(tmp_path, "books.txt", text))

    assert _headings(story) == ["Chapter 1", "Chapter 2", "Book Two", "Chapter 1"]


def test_a_chapter_line_whose_dash_was_lost_as_a_question_mark_is_still_a_heading(tmp_path):
    text = "Chapter 11 ? The Mill\n\nFlour.\n\nChapter 12 ? The Weir\n\nWater.\n"

    story = read_story_file(_write(tmp_path, "mill.txt", text))

    assert _headings(story) == ["Chapter 11 ? The Mill", "Chapter 12 ? The Weir"]


def test_a_text_file_in_windows_1252_reads_its_curly_quotes(tmp_path):
    text = "Chapter 1\r\n\r\n“Hello,” she said. It’s cold.\r\n"

    story = read_story_file(_write(tmp_path, "cold.txt", text, encoding="cp1252"))

    assert story.sections[0].text == "“Hello,” she said. It’s cold."


def test_a_text_file_without_chapter_lines_is_one_section_named_by_its_title(tmp_path):
    text = "It was a short story.\n\nIt ended here.\n"

    story = read_story_file(_write(tmp_path, "Brief Thing.txt", text))

    assert _headings(story) == ["Brief Thing"]
    assert story.sections[0].text == "It was a short story.\n\nIt ended here."


def test_ficarys_own_text_book_opens_by_its_chapter_lines(tmp_path):
    path = ficary_txt(tmp_path, chapters=3)

    source = StorySource.from_file(path, title="The Sample Fic", author="Test Author")

    assert source.chapter_count() == 3
    assert source.chapter_heading(2) == "Chapter 2"
    assert source.load_chapter(2).text == "This is the text of chapter 2."


# A long section is cut into parts

def test_a_section_longer_than_the_limit_is_cut_at_paragraph_breaks():
    paragraphs = [f"Paragraph {number} " + "word " * 10 for number in range(1, 21)]
    text = "\n\n".join(paragraph.strip() for paragraph in paragraphs)

    parts = split_long_sections([Section(heading="Long", text=text)], limit=300)

    assert [part.heading for part in parts] == [f"Long, part {number} of {len(parts)}" for number in range(1, len(parts) + 1)]
    assert len(parts) > 1
    assert all(len(part.text) <= 300 for part in parts)
    assert "\n\n".join(part.text for part in parts) == text


def test_a_section_under_the_limit_is_left_whole():
    section = Section(heading="Short", text="Just this.")

    assert split_long_sections([section], limit=300) == [section]


# Files the reader can't read

def test_a_page_with_chapter_names_and_no_text_says_to_download_it_again(tmp_path):
    page = (
        "<html><body><p>Title: Empty Rooms</p><p>Author: Wren Fallow</p>"
        "<h2>Chapter 1</h2><h2>Chapter 2</h2><h2>Chapter 3</h2></body></html>"
    )

    with pytest.raises(StoryFileError, match="names of its chapters but none of their text"):
        read_story_file(_write(tmp_path, "empty rooms.html", page))


@pytest.mark.parametrize("name, content, kind", [
    ("story.pdf", b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj", "a PDF"),
    ("story.rtf", b"{\\rtf1\\ansi Hello}", "an RTF document"),
    ("story.bin", b"\x00\x01\x02binary\x00stuff", "not a text file"),
])
def test_a_file_that_is_not_a_story_says_what_it_is(tmp_path, name, content, kind):
    path = tmp_path / name
    path.write_bytes(content)

    with pytest.raises(StoryFileError, match=kind):
        read_story_file(path)


def test_a_word_document_says_what_it_is(tmp_path):
    path = tmp_path / "story.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", "<document/>")

    with pytest.raises(StoryFileError, match="a Word document"):
        read_story_file(path)


def test_an_empty_file_has_no_story_to_read(tmp_path):
    with pytest.raises(StoryFileError, match="no story text"):
        read_story_file(_write(tmp_path, "nothing.txt", "\n\n  \n"))


def test_the_reader_says_why_it_cant_open_a_file_rather_than_failing(tmp_path):
    path = tmp_path / "scan.pdf"
    path.write_bytes(b"%PDF-1.7 not a story")

    with pytest.raises(ReaderSourceError, match="scan.pdf is a PDF, which the reader can't open"):
        StorySource.from_file(path)


# EPUB books from other programs

def _epub(path: Path, *, pages: dict[str, str | bytes], spine: list[str], ncx: str = "", other_files: dict[str, str] | None = None, missing: tuple[str, ...] = ()) -> Path:
    """An EPUB as other programs write one: pages under OEBPS named their way, not Ficary's chapter_N.xhtml, with an NCX and/or a navigation page ("nav.xhtml") for its contents. ``other_files`` are put in the zip as they are, by their paths in it. Pages named in ``missing`` are listed in the book but left out of the zip."""
    manifest = []
    for name in pages:
        properties = ' properties="nav"' if name == "nav.xhtml" else ""
        manifest.append(f'<item id="{name}" href="{quote(name)}" media-type="application/xhtml+xml"{properties}/>')
    if ncx:
        manifest.append('<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>')
    spine_items = "".join(f'<itemref idref="{name}"/>' for name in spine)
    spine_toc = ' toc="ncx"' if ncx else ""
    package = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Kettle Weather</dc:title>'
        '<dc:creator>Wren Fallow</dc:creator><dc:identifier id="id">made-up</dc:identifier></metadata>'
        f'<manifest>{"".join(manifest)}</manifest><spine{spine_toc}>{spine_items}</spine></package>'
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        archive.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        archive.writestr("OEBPS/content.opf", package)
        if ncx:
            archive.writestr("OEBPS/toc.ncx", ncx)
        for name, page in pages.items():
            if name not in missing:
                archive.writestr(f"OEBPS/{name}", page)
        for name, content in (other_files or {}).items():
            archive.writestr(name, content)
    return path


def _page(body: str) -> str:
    return f'<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>x</title></head><body>{body}</body></html>'


def _ncx(points: list[tuple[str, str]]) -> str:
    nav_points = "".join(
        f'<navPoint id="p{number}" playOrder="{number}"><navLabel><text>{label}</text></navLabel><content src="{source}"/></navPoint>'
        for number, (label, source) in enumerate(points, start=1)
    )
    return f'<?xml version="1.0" encoding="utf-8"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><navMap>{nav_points}</navMap></ncx>'


def test_an_epub_from_another_program_opens_at_its_first_chapter_by_its_contents(tmp_path):
    pages = {
        "title_page.xhtml": _page("<h3>Kettle Weather</h3><p>by Wren Fallow</p><p>Rating: G</p><p>Words: 500</p>"),
        "file0001.xhtml": _page("<h2>The Kettle</h2><p>It boiled.</p>"),
        "file0002.xhtml": _page("<h2>The Weather</h2><p>It rained.</p>"),
    }
    ncx = _ncx([("Title Page", "title_page.xhtml"), ("The Kettle", "file0001.xhtml"), ("The Weather", "file0002.xhtml")])
    path = _epub(tmp_path / "kettle.epub", pages=pages, spine=list(pages), ncx=ncx)

    story = read_story_file(path)

    assert story.title == "Kettle Weather"
    assert story.author == "Wren Fallow"
    assert _headings(story) == ["The Kettle", "The Weather"]
    assert story.sections[0].text == "It boiled."


def test_an_epub_whose_pages_have_no_headings_takes_its_chapter_names_from_its_contents(tmp_path):
    pages = {"file0001.xhtml": _page("<p>It boiled.</p>"), "file0002.xhtml": _page("<p>It rained.</p>")}
    ncx = _ncx([("One", "file0001.xhtml"), ("Two", "file0002.xhtml")])
    path = _epub(tmp_path / "plain pages.epub", pages=pages, spine=list(pages), ncx=ncx)

    story = read_story_file(path)

    assert _headings(story) == ["One", "Two"]
    assert story.sections[1].text == "It rained."


def test_an_epub_with_several_chapters_in_one_page_is_split_where_its_contents_point(tmp_path):
    pages = {
        "nav.xhtml": _page(
            '<nav xmlns:epub="http://www.idpf.org/2007/ops" epub:type="toc"><ol>'
            '<li><a href="text.xhtml#one">One</a></li><li><a href="text.xhtml#two">Two</a></li></ol></nav>'
        ),
        "text.xhtml": _page('<p id="one">First chapter.</p><p>Still first.</p><p id="two">Second chapter.</p>'),
    }
    path = _epub(tmp_path / "joined.epub", pages=pages, spine=["text.xhtml"])

    story = read_story_file(path)

    assert _headings(story) == ["One", "Two"]
    assert story.sections[0].text == "First chapter.\n\nStill first."
    assert story.sections[1].text == "Second chapter."


def test_an_epub_page_with_a_hash_in_its_name_is_split_where_its_contents_point(tmp_path):
    pages = {
        "nav.xhtml": _page(
            '<nav xmlns:epub="http://www.idpf.org/2007/ops" epub:type="toc"><ol>'
            '<li><a href="part%231.xhtml#start">One</a></li><li><a href="part%231.xhtml#later">Two</a></li></ol></nav>'
        ),
        "part#1.xhtml": _page('<p id="start">First chapter.</p><p id="later">Second chapter.</p>'),
    }
    path = _epub(tmp_path / "hash.epub", pages=pages, spine=["part#1.xhtml"])

    story = read_story_file(path)

    assert _headings(story) == ["One", "Two"]
    assert story.sections[0].text == "First chapter."


def test_an_epub_without_contents_is_split_by_its_headings(tmp_path):
    pages = {
        "a.xhtml": _page("<h1>Chapter 1</h1><p>Alpha.</p>"),
        "b.xhtml": _page("<h1>Chapter 2</h1><p>Beta.</p>"),
    }
    path = _epub(tmp_path / "bare.epub", pages=pages, spine=list(pages))

    story = read_story_file(path)

    assert _headings(story) == ["Chapter 1", "Chapter 2"]


def test_an_epub_page_is_read_in_the_encoding_it_declares(tmp_path):
    page = '<?xml version="1.0" encoding="windows-1251"?><html xmlns="http://www.w3.org/1999/xhtml"><body><h2>Глава 1</h2><p>Привет, мир.</p></body></html>'
    path = _epub(tmp_path / "cyrillic.epub", pages={"file0001.xhtml": page.encode("cp1251")}, spine=["file0001.xhtml"])

    story = read_story_file(path)

    assert story.sections[0].text == "Привет, мир."


def _encryption(algorithm: str, *uris: str) -> str:
    """META-INF/encryption.xml saying ``uris`` are encrypted with ``algorithm``."""
    entries = "".join(
        '<enc:EncryptedData xmlns:enc="http://www.w3.org/2001/04/xmlenc#">'
        f'<enc:EncryptionMethod Algorithm="{algorithm}"/>'
        f'<enc:CipherData><enc:CipherReference URI="{uri}"/></enc:CipherData></enc:EncryptedData>'
        for uri in uris
    )
    return f'<?xml version="1.0"?><encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container">{entries}</encryption>'


def test_an_epub_locked_with_drm_says_so_rather_than_showing_scrambled_text(tmp_path):
    pages = {"file0001.xhtml": "\x8f\x02 scrambled bytes \x91"}
    locked = _encryption("http://www.w3.org/2001/04/xmlenc#aes128-cbc", "OEBPS/file0001.xhtml")
    path = _epub(tmp_path / "locked.epub", pages=pages, spine=list(pages), other_files={"META-INF/encryption.xml": locked})

    with pytest.raises(StoryFileError, match="locked with DRM"):
        read_story_file(path)


def test_an_epub_with_only_its_fonts_scrambled_opens(tmp_path):
    pages = {"file0001.xhtml": _page("<h2>Chapter 1</h2><p>Plain text.</p>")}
    fonts = _encryption("http://www.idpf.org/2008/embedding", "OEBPS/fonts/serif.otf")
    path = _epub(tmp_path / "fonts.epub", pages=pages, spine=list(pages), other_files={"META-INF/encryption.xml": fonts})

    story = read_story_file(path)

    assert story.sections[0].text == "Plain text."


def test_an_epub_with_a_corrupt_page_says_it_is_damaged(tmp_path):
    pages = {"file0001.xhtml": _page("<h2>Chapter 1</h2><p>UNSPOILED-TEXT-MARKER</p>")}
    path = _epub(tmp_path / "corrupt.epub", pages=pages, spine=list(pages))
    # The page is stored compressed; spoil the zip by rewriting it with the page stored as it is, then changing its bytes so its checksum no longer matches.
    with zipfile.ZipFile(path) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    path.write_bytes(path.read_bytes().replace(b"UNSPOILED-TEXT-MARKER", b"SPOILED!-TEXT-MARKER!"))

    with pytest.raises(StoryFileError, match="damaged EPUB"):
        read_story_file(path)


def test_an_epub_missing_its_package_file_says_so(tmp_path):
    path = tmp_path / "no index.epub"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr(
            "META-INF/container.xml",
            '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="OEBPS/content.opf"/></rootfiles></container>',
        )

    with pytest.raises(StoryFileError, match="without its index file"):
        read_story_file(path)


def test_a_damaged_epub_says_so(tmp_path):
    path = tmp_path / "broken.epub"
    path.write_bytes(b"PK\x03\x04 this is not really a zip")

    with pytest.raises(StoryFileError, match="damaged"):
        read_story_file(path)


def test_an_epub_missing_a_page_it_lists_says_so_and_shows_the_rest(tmp_path, caplog):
    pages = {
        "file0001.xhtml": _page("<h2>Chapter 1</h2><p>Alpha.</p>"),
        "file0002.xhtml": _page("<h2>Chapter 2</h2><p>Beta.</p>"),
        "file0003.xhtml": _page("<h2>Chapter 3</h2><p>Gamma.</p>"),
    }
    path = _epub(tmp_path / "gap.epub", pages=pages, spine=list(pages), missing=("file0002.xhtml",))

    with caplog.at_level(logging.WARNING, logger="ficary.reader.any_file"):
        story = read_story_file(path)

    assert _headings(story) == ["Chapter 1", "Chapter 3"]
    assert "gap.epub is missing a page it lists, OEBPS/file0002.xhtml" in caplog.text


def test_an_epub_is_split_at_old_style_named_anchors_and_at_ids_first(tmp_path):
    pages = {
        "nav.xhtml": _page(
            '<nav xmlns:epub="http://www.idpf.org/2007/ops" epub:type="toc"><ol>'
            '<li><a href="text.xhtml#one">One</a></li><li><a href="text.xhtml#two">Two</a></li>'
            '<li><a href="text.xhtml#three">Three</a></li></ol></nav>'
        ),
        # "two" is only an old-style anchor. "three" is both: an anchor too early, and the element with that id, which is what a link means.
        "text.xhtml": _page(
            '<p id="one">First chapter.</p><a name="two"></a><p>Second chapter.</p>'
            '<a name="three"></a><p>Still second.</p><p id="three">Third chapter.</p>'
        ),
    }
    path = _epub(tmp_path / "anchors.epub", pages=pages, spine=["text.xhtml"])

    story = read_story_file(path)

    assert _headings(story) == ["One", "Two", "Three"]
    assert story.sections[1].text == "Second chapter.\n\nStill second."
    assert story.sections[2].text == "Third chapter."


def test_an_epub_from_another_program_with_some_pages_named_like_ficarys_is_read_whole(tmp_path):
    pages = {
        "chapter_1.xhtml": _page("<h2>Chapter 1</h2><p>Alpha.</p>"),
        "chapter_2.xhtml": _page("<h2>Chapter 2</h2><p>Beta.</p>"),
        "finale.xhtml": _page("<h2>Finale</h2><p>Omega.</p>"),
    }
    ncx = _ncx([("Chapter 1", "chapter_1.xhtml"), ("Chapter 2", "chapter_2.xhtml"), ("Finale", "finale.xhtml")])
    path = _epub(tmp_path / "mixed.epub", pages=pages, spine=list(pages), ncx=ncx)

    source = StorySource.from_file(path)

    assert source.chapter_count() == 3
    assert source.chapter_heading(3) == "Finale"
    assert source.load_chapter(3).text == "Omega."


def _lock_with_a_password(path: Path, member: str) -> None:
    """Mark ``member`` of the zip at ``path`` as locked with a password, as a zip tool's encryption does, without scrambling it: reading it then asks for a password."""
    data = bytearray(path.read_bytes())
    name = member.encode()
    # Each file's local header, then its entry in the central directory: where its flags are, where its name's length is, and where its name starts.
    for signature, flags_at, name_length_at, name_at in ((b"PK\x03\x04", 6, 26, 30), (b"PK\x01\x02", 8, 28, 46)):
        start = data.find(signature)
        while start != -1:
            name_length = int.from_bytes(data[start + name_length_at:start + name_length_at + 2], "little")
            if bytes(data[start + name_at:start + name_at + name_length]) == name:
                data[start + flags_at] |= 0x01
            start = data.find(signature, start + 4)
    path.write_bytes(bytes(data))


def test_an_epub_locked_with_a_password_says_so(tmp_path):
    pages = {"file0001.xhtml": _page("<h2>Chapter 1</h2><p>Alpha.</p>")}
    path = _epub(tmp_path / "password.epub", pages=pages, spine=list(pages))
    _lock_with_a_password(path, "OEBPS/content.opf")

    with pytest.raises(ReaderSourceError, match="password.epub is locked with a password, so its text can't be read"):
        StorySource.from_file(path)


def test_a_failure_looking_into_an_epub_is_said_not_raised(tmp_path, monkeypatch):
    pages = {"file0001.xhtml": _page("<h2>Chapter 1</h2><p>Alpha.</p>")}
    path = _epub(tmp_path / "odd.epub", pages=pages, spine=list(pages))

    def fails(*args, **kwargs):
        raise ValueError("something unforeseen")

    monkeypatch.setattr(any_file, "has_pages_ficary_never_writes", fails)

    with pytest.raises(ReaderSourceError, match="Can't read odd.epub: something unforeseen"):
        StorySource.from_file(path)


# Files too big to open

def test_a_web_page_too_big_to_open_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(any_file, "LARGEST_FILE", 100)
    path = _write(tmp_path, "huge.html", "<html><body>" + "<p>Word.</p>" * 50 + "</body></html>")

    with pytest.raises(StoryFileError, match="huge.html is .* more than the reader opens"):
        read_story_file(path)


def test_a_file_just_over_the_limit_says_how_far_over(tmp_path, monkeypatch):
    monkeypatch.setattr(any_file, "LARGEST_FILE", 1024 * 1024)
    path = tmp_path / "just over.txt"
    path.write_bytes(b"a" * (1024 * 1024 + 1))

    with pytest.raises(StoryFileError, match=r"just over.txt is 1\.1 MB, more than the reader opens \(1 MB\)"):
        read_story_file(path)


def test_an_epub_that_unpacks_to_more_than_the_reader_opens_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(any_file, "LARGEST_EPUB", 2000)
    pages = {"file0001.xhtml": _page("<h2>Chapter 1</h2><p>" + "Word. " * 1000 + "</p>")}
    path = _epub(tmp_path / "bomb.epub", pages=pages, spine=list(pages))

    with pytest.raises(StoryFileError, match="bomb.epub unpacks to .* more than the reader opens"):
        read_story_file(path)


def test_an_epub_with_one_page_too_big_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(any_file, "LARGEST_EPUB_PAGE", 2000)
    pages = {
        "file0001.xhtml": _page("<h2>Chapter 1</h2><p>Short.</p>"),
        "file0002.xhtml": _page("<h2>Chapter 2</h2><p>" + "Word. " * 1000 + "</p>"),
    }
    path = _epub(tmp_path / "big page.epub", pages=pages, spine=list(pages))

    with pytest.raises(StoryFileError, match="pages too big for the reader"):
        read_story_file(path)


def test_an_epub_whose_pages_come_to_too_much_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(any_file, "LARGEST_EPUB_PAGES", 3000)
    pages = {f"file000{number}.xhtml": _page(f"<h2>Chapter {number}</h2><p>" + "Word. " * 200 + "</p>") for number in range(1, 4)}
    path = _epub(tmp_path / "many pages.epub", pages=pages, spine=list(pages))

    with pytest.raises(StoryFileError, match="pages too big for the reader"):
        read_story_file(path)


def test_a_ficary_epub_too_big_to_open_is_refused_before_it_is_unpacked(tmp_path, monkeypatch):
    path = ficary_epub(tmp_path, chapters=2)
    monkeypatch.setattr(any_file, "LARGEST_EPUB", 100)

    def must_not_be_used(*args, **kwargs):
        raise AssertionError("the book was unpacked")

    monkeypatch.setattr(updater, "read_chapters", must_not_be_used)

    with pytest.raises(ReaderSourceError, match="more than the reader opens"):
        StorySource.from_file(path)


# How the reader takes what was read

def test_the_reader_shows_another_programs_file_with_its_own_headings(tmp_path):
    path = _write(tmp_path, "lanterns.html", TITLE_AND_AUTHOR_PAGE)

    source = StorySource.from_file(path)

    assert source.title == "Lanterns Over the Marsh"
    assert source.story_key == str(path.resolve())
    assert source.chapter_count() == 2
    assert source.chapter_heading(2) == "Chapter 2: Reeds"
    chapter = source.load_chapter(2)
    assert chapter == ReaderChapter(number=2, heading="Chapter 2: Reeds", text="They waded in up to their knees.")


def test_the_library_title_and_address_win_over_what_the_file_says(tmp_path):
    path = _write(tmp_path, "lanterns.html", TITLE_AND_AUTHOR_PAGE)

    source = StorySource.from_file(
        path, url="https://www.fanfiction.net/s/1/1/", title="Library Title", author="Library Author",
    )

    assert source.title == "Library Title"
    assert source.author == "Library Author"
    assert source.story_key == "https://www.fanfiction.net/s/1"


@pytest.mark.parametrize("make", [ficary_epub, ficary_html])
def test_ficarys_own_books_are_still_read_by_their_chapters(tmp_path, make, monkeypatch):
    path = make(tmp_path, chapters=2)

    def must_not_be_used(*args, **kwargs):
        raise AssertionError("Ficary's own book was read as another program's file")

    monkeypatch.setattr(any_file, "read_story_file", must_not_be_used)
    source = StorySource.from_file(path)

    assert source.chapter_count() == 2
    assert source.load_chapter(1).text == "This is the text of chapter 1."
