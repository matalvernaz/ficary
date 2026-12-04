"""A story's summary is read back from its file, for the story list's Summary box.

Matt asked (2026-12-04) for "an easy way to read summaries of stories in your library while browsing through". The summary is in every file Ficary writes, and in the files other downloaders write, in a different shape for each; these pin each shape, and that what a scan records is what the story list reads for a story recorded before summaries were kept.
"""

import zipfile
from pathlib import Path

import pytest

from ficary.exporters import HTML_STYLE_CLASSIC, export_epub, export_html, export_txt
from ficary.library.index import LibraryIndex
from ficary.library.scanner import scan
from ficary.models import Chapter, Story
from ficary.updater import extract_metadata, extract_summary

SUMMARY = (
	"After the war, Hermione takes a job at the Department of Mysteries & finds a door that \"shouldn't\" exist.\n\n"
	"Slow burn <3, found family, and <one> very long footnote about Floo regulation."
)


def make_story(summary=SUMMARY, story_id=4242):
	story = Story(
		id=story_id, title="The Long Road Home", author="Someone Writes",
		summary=summary, url=f"https://www.fanfiction.net/s/{story_id}/1/",
	)
	story.metadata = {"status": "In-Progress", "category": "Harry Potter", "rating": "T", "updated": "2026-11-20"}
	story.chapters = [
		Chapter(number=number, title=f"Chapter {number}", html=f"<p>Text of chapter {number}.</p>")
		for number in (1, 2, 3)
	]
	return story


@pytest.mark.parametrize("export", [
	pytest.param(lambda story, folder: export_html(story, str(folder)), id="html"),
	pytest.param(lambda story, folder: export_html(story, str(folder), html_style=HTML_STYLE_CLASSIC), id="html-classic"),
	pytest.param(lambda story, folder: export_epub(story, str(folder)), id="epub"),
	pytest.param(lambda story, folder: export_txt(story, str(folder)), id="txt"),
])
def test_ficarys_own_files_give_their_summary_back_whole(tmp_path, export):
	"""Ampersands, quotation marks, a "<" that isn't a tag, and the blank line between two paragraphs all survive the round trip."""
	path = Path(export(make_story(), tmp_path))
	assert extract_summary(path) == SUMMARY
	assert extract_metadata(path).summary == SUMMARY


@pytest.mark.parametrize("export", [
	pytest.param(lambda story, folder: export_html(story, str(folder)), id="html"),
	pytest.param(lambda story, folder: export_epub(story, str(folder)), id="epub"),
	pytest.param(lambda story, folder: export_txt(story, str(folder)), id="txt"),
])
def test_a_story_with_no_summary_has_none(tmp_path, export):
	path = Path(export(make_story(summary=""), tmp_path))
	assert extract_summary(path) is None
	assert extract_metadata(path).summary is None


def html_file(tmp_path, body):
	path = tmp_path / "story.html"
	path.write_text(f"<html><head><title>A Story</title></head><body>{body}</body></html>", encoding="utf-8")
	return path


def test_ao3s_own_download(tmp_path):
	path = html_file(tmp_path, (
		'<div id="preface"><div class="meta"><dl class="tags"><dt>Rating:</dt><dd>Teen</dd></dl>'
		"<h1>A Story</h1><p>Summary</p>\n"
		'<blockquote class="userstuff">\n<p>First paragraph &amp; more.</p>\n<p>Second <i>one</i>.</p>\n</blockquote>\n'
		"<p>Notes</p>\n<blockquote class=\"userstuff\"><p>Not the summary.</p></blockquote></div></div>"
	))
	assert extract_summary(path) == "First paragraph & more.\n\nSecond one."


def test_fanficfare_title_page(tmp_path):
	path = html_file(tmp_path, (
		"<div class='titlepage'><b>Category:</b> Worm<br />"
		"<b>Summary:</b> Taylor gets a different power.<br />"
		"<b>Status:</b> In-Progress<br /></div>"
	))
	assert extract_summary(path) == "Taylor gets a different power."


def test_ficlab_lower_case_table(tmp_path):
	path = html_file(tmp_path, "<table><tr><th>summary</th><td>Zuko opens a tea shop.</td></tr></table>")
	assert extract_summary(path) == "Zuko opens a tea shop."


def test_definition_pair(tmp_path):
	path = html_file(tmp_path, "<dl><dt>Summary:</dt><dd>Two thieves, one cathedral.</dd></dl>")
	assert extract_summary(path) == "Two thieves, one cathedral."


def test_a_summary_after_a_big_picture_is_still_found(tmp_path):
	"""FicLab writes the cover into the file ahead of its details, as hundreds of KB of base64 (see updater._metadata_head)."""
	picture = "A" * 300_000
	path = html_file(tmp_path, (
		f'<img src="data:image/jpeg;base64,{picture}"/>'
		"<table><tr><th>summary</th><td>Found after the cover.</td></tr></table>"
	))
	assert extract_summary(path) == "Found after the cover."


def epub_with_description(tmp_path, description, name="book.epub"):
	"""A minimal EPUB whose only summary is its package's description, as FanFicFare and FicHub write them."""
	path = tmp_path / name
	package = (
		'<?xml version="1.0" encoding="utf-8"?>'
		'<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
		'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
		"<dc:title>A Book</dc:title>"
		f"<dc:description>{description}</dc:description>"
		"</metadata><manifest/><spine/></package>"
	)
	container = (
		'<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
		'<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>'
	)
	with zipfile.ZipFile(path, "w") as book:
		book.writestr("mimetype", "application/epub+zip")
		book.writestr("META-INF/container.xml", container)
		book.writestr("OEBPS/content.opf", package)
	return path


def test_epub_description_given_as_html(tmp_path):
	# Escaped in the package file, as FanFicFare writes it: HTML once read.
	path = epub_with_description(tmp_path, "&lt;p&gt;One &amp;amp; two.&lt;/p&gt;&lt;p&gt;Three.&lt;/p&gt;")
	assert extract_summary(path) == "One & two.\n\nThree."


def test_epub_description_given_as_plain_text(tmp_path):
	path = epub_with_description(tmp_path, "Slow burn &lt;3 and tea.")
	assert extract_summary(path) == "Slow burn <3 and tea."


def test_a_file_that_cannot_be_read_says_so(tmp_path):
	with pytest.raises(OSError):
		extract_summary(tmp_path / "gone.epub")
	with pytest.raises(OSError):
		extract_summary(tmp_path / "gone.html")


def test_a_broken_epub_has_no_summary_rather_than_an_error(tmp_path):
	path = tmp_path / "broken.epub"
	path.write_bytes(b"not a zip at all")
	assert extract_summary(path) is None


# What a scan records

def test_a_scan_records_the_summary_and_an_empty_one_for_a_story_without(tmp_path, monkeypatch):
	from ficary import portable

	monkeypatch.setattr(portable, "_cached_root", tmp_path / "data")
	(tmp_path / "data").mkdir()
	library = tmp_path / "Library"
	library.mkdir()
	export_html(make_story(story_id=1), str(library))
	without = make_story(summary="", story_id=2)
	without.title = "No Summary Here"
	export_epub(without, str(library))
	scan(library)
	entries = dict(LibraryIndex.load().stories_in(library))
	assert entries["https://www.fanfiction.net/s/1"]["summary"] == SUMMARY
	assert entries["https://www.fanfiction.net/s/2"]["summary"] == ""


def test_a_new_summary_replaces_the_old_on_the_next_record(tmp_path, monkeypatch):
	"""Like the date a story was updated, the summary is read from the file every time, never kept from the entry before (index.KEPT_ACROSS_RESCANS)."""
	from ficary import portable

	monkeypatch.setattr(portable, "_cached_root", tmp_path / "data")
	(tmp_path / "data").mkdir()
	library = tmp_path / "Library"
	library.mkdir()
	export_html(make_story(story_id=1), str(library))
	scan(library)
	export_html(make_story(summary="The author rewrote it.", story_id=1), str(library))
	scan(library)
	entries = dict(LibraryIndex.load().stories_in(library))
	assert entries["https://www.fanfiction.net/s/1"]["summary"] == "The author rewrote it."


def test_re_export_keeps_the_summary(tmp_path):
	"""Re-export rebuilt the story from its file with an empty summary, so the new file had none, and nor did the Summary box once it was indexed."""
	pytest.importorskip("wx")
	from ficary.library.browser import _reexport_file

	original = Path(export_html(make_story(), str(tmp_path)))
	out_dir = tmp_path / "again"
	out_dir.mkdir()

	again = Path(_reexport_file(original, "epub", str(out_dir)))

	assert extract_summary(again) == SUMMARY
