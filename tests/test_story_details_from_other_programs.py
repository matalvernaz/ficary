"""Story files saved by other programs are listed with the details those programs wrote.

Matt's library has stories saved by FicLab and by the FanFiction Downloader (FFDL) as well as by Ficary (2026-12-01). Three things in them were read wrong:

* FicLab writes the story's cover into the file, as hundreds of KB of base64 text, ahead of its table of details, and the reader only looked at the first 64 KB. All 18 FicLab files in the library were listed under their first chapter's heading ("Chapter 1", "1. The Ritual") with no author, updated date, status or rating. The 10 that were Literotica series, whose address only the table gives, were not in the story list at all.
* FicLab writes its dates as "August 5th, 2022" and FanFiction.net's ratings as "Fiction T".
* FFDL calls the updated date "Last updated" and writes it month first, 03/26/2021, so the 18 of its files that give one had none.
* AO3's own download keeps its dates in one Stats field, and FLAG, FicLab's forerunner, in a sentence; neither was read.
"""

from __future__ import annotations

from pathlib import Path

from ficary.library.identifier import identify
from ficary.library.index import LibraryIndex
from ficary.library.scanner import scan
from ficary.updater import _normalize_date, extract_metadata

COVER = "data:image/jpeg;base64," + "/9j/4AAQSkZJRgABAQAAAQABAAD" * 10_000
"""270 KB of picture; the covers in Matt's FicLab files are 240 to 660 KB."""


def _ficlab_html(
    *, title: str, author: str, source: str, updated: str, rating: str, tags: str,
    chapters: int = 3,
) -> str:
    """A story as FicLab 1.0 saves it: cover, contents, copyright page, the table of details, then the chapters."""
    contents = "".join(
        f'<li><a href="#nav_part_{n + 2}">Chapter {n}</a></li>' for n in range(1, chapters + 1)
    )
    chapter_pages = "".join(
        f'<article><h1 id="title">Chapter {n}</h1><section><p>Chapter {n} text.</p></section></article>\n'
        for n in range(1, chapters + 1)
    )
    return f"""<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" lang="eng">
  <head>
    <meta charset="UTF-8" />
    <title>{title}</title>
    <style>h1 {{ border-bottom: 4px double; }}</style>
  </head>
  <body class="serif paragraph-space paragraph-indent"><a name="nav_cover" id="nav_cover"></a>
    <div id="cover"><img src="{COVER}" alt="Cover image" /></div>
    <div id="toc">
      <h1>Table of Contents</h1>
      <ul>
        <li><a href="#nav_cover">Cover</a></li>
        <li><a href="#nav_part_1">Copyright Information</a></li>
        <li><a href="#nav_part_2">Summary</a></li>
        {contents}
      </ul>
    </div><a name="nav_part_1" id="nav_part_1"></a>
    <article>
      <h1 id="title">Copyright Information</h1>
      <section>
        <p>This ebook was automatically created by <a href="https://www.ficlab.com/">FicLab</a> v1.0.113 on June 4th, 2026, based on content retrieved from <a href="{source}">{source}</a>.</p>
      </section>
    </article><a name="nav_part_2" id="nav_part_2"></a>
    <article>
      <h1 id="title">Summary</h1>
      <section>
        <table>
          <tbody>
            <tr><th>title</th><td>{title}</td></tr>
            <tr><th>author</th><td>{author}</td></tr>
            <tr><th>source</th><td><a href="{source}">{source}</a></td></tr>
            <tr><th>published</th><td>April 8th, 2018</td></tr>
            <tr><th>updated</th><td>{updated}</td></tr>
            <tr><th>words</th><td>105,011</td></tr>
            <tr><th>chapters</th><td>{chapters}</td></tr>
            <tr><th>status</th><td>In-Progress</td></tr>
            <tr><th>rating</th><td>{rating}</td></tr>
            <tr><th>tags</th><td>{tags}</td></tr>
          </tbody>
        </table>
      </section>
    </article>
    {chapter_pages}
  </body>
</html>
"""


def _light_in_the_dark(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "A Light in the Dark.html"
    path.write_text(
        _ficlab_html(
            title="A Light in the Dark", author="Kagemaru Raiden",
            source="https://www.fanfiction.net/s/12896962/", updated="August 5th, 2022",
            rating="Fiction T", tags="Books, Fanfiction, In-Progress, Worm",
        ),
        encoding="utf-8",
    )
    return path


def test_a_ficlab_storys_details_after_its_cover_are_read(tmp_path):
    path = _light_in_the_dark(tmp_path)
    # The case that was missed: the table starts past the first 64 KB.
    assert path.read_text(encoding="utf-8").index("<th>title</th>") > 65536
    metadata = extract_metadata(path)
    assert metadata.title == "A Light in the Dark"  # was "Chapter 1"
    assert metadata.author == "Kagemaru Raiden"  # was none
    assert metadata.source_url == "https://www.fanfiction.net/s/12896962/"
    assert metadata.updated == "2022-08-05"
    assert metadata.status == "In-Progress"
    assert metadata.rating == "T"
    assert metadata.words == 105011
    assert metadata.chapter_count == 3


def test_a_crossover_in_the_tags_after_a_cover_is_the_fandom(tmp_path):
    path = tmp_path / "The AI in the Airing Cupboard.html"
    path.write_text(
        _ficlab_html(
            title="The AI in the Airing Cupboard", author="Marvel God",
            source="https://www.fanfiction.net/s/14527203/", updated="December 15th, 2025",
            rating="Fiction K",
            tags="Comfort, Drama, Fanfiction, Harry P., Harry Potter + Avengers Crossover, In-Progress",
        ),
        encoding="utf-8",
    )
    metadata = extract_metadata(path)
    assert metadata.fandoms == ["Harry Potter + Avengers Crossover"]
    assert metadata.rating == "K"


def test_a_literotica_series_saved_by_ficlab_is_tied_to_its_story(tmp_path):
    """The series address is in FicLab's table and nowhere a story address is looked for elsewhere."""
    root = tmp_path / "adult"
    root.mkdir()
    path = root / "Becoming Hers.html"
    path.write_text(
        _ficlab_html(
            title="Becoming Hers", author="lovedapussymm",
            source="https://www.literotica.com/series/se/493676093", updated="January 19th, 2024",
            rating="18+", tags="Erotica, In-Progress",
        ),
        encoding="utf-8",
    )
    candidate = identify(
        path, extract_metadata(path), root=root, adult_folder="Adult", original_folder="Original Works",
    )
    assert candidate.is_trackable
    assert candidate.adapter_name == "literotica"
    assert candidate.metadata.title == "Becoming Hers"
    assert candidate.metadata.author == "lovedapussymm"
    assert candidate.metadata.rating == "18+"


def test_reading_the_folder_again_puts_right_a_story_listed_under_its_first_chapter(tmp_path):
    """What Matt does after updating: the scan rewrites the details and keeps the rest."""
    root = tmp_path / "library"
    _light_in_the_dark(root / "Worm")
    index_file = tmp_path / "library-index.json"
    index = LibraryIndex.load(index_file)
    # The entry 2.21.0 and earlier made of the file.
    index.library_state(root)["stories"]["https://www.fanfiction.net/s/12896962"] = {
        "relpath": str(Path("Worm") / "A Light in the Dark.html"),
        "title": "Chapter 1",
        "author": None,
        "fandoms": ["Worm"],
        "rating": None,
        "status": None,
        "adapter": "ffn",
        "format": "html",
        "confidence": "high",
        "chapter_count": 3,
        "story_updated": None,
        "added_at": "2022-08-21T00:00:00Z",
    }
    index.save()

    scan(root, index_path=index_file, abandoned_after_days=0)

    entry = LibraryIndex.load(index_file).lookup_by_url(root, "https://www.fanfiction.net/s/12896962")
    assert entry["title"] == "A Light in the Dark"
    assert entry["author"] == "Kagemaru Raiden"
    assert entry["fandoms"] == ["Worm"]
    assert entry["story_updated"] == "2022-08-05"
    assert entry["status"] == "In-Progress"
    assert entry["rating"] == "T"
    assert entry["added_at"] == "2022-08-21T00:00:00Z"


def test_ffdls_last_updated_date_is_read(tmp_path):
    path = tmp_path / "Basilisk-born.html"
    path.write_text(
        """<html>
	<head>
		<meta name="author" content="Ebenbild">
		<title>Ebenbild: Basilisk-born</title>
	</head>
	<body>
		<b>Story:</b> Basilisk-born<br>
		<b>Storylink:</b> <a href="https://www.fanfiction.net/s/10709411/1/">https://www.fanfiction.net/s/10709411/1/</a><br/>
		<b>Category:</b> Harry Potter<br>
		<b>Author:</b> Ebenbild<br/>
		<b>Last updated:</b> 03/26/2021<br/>
		<b>Rating:</b> T<br/>
		<b>Status:</b> In Progress<br/>
		<b>Content:</b> Chapter 1 to 2 of 2 chapters<br/>
		<!--CHAPTERAREA START-->
		<h2 class=chapterffdl>*Chapter 1*: One</h2>
		<h2 class=chapterffdl>*Chapter 2*: Two</h2>
	</body>
</html>""",
        encoding="utf-8",
    )
    metadata = extract_metadata(path)
    assert metadata.updated == "2021-03-26"
    assert metadata.title == "Basilisk-born"
    assert metadata.author == "Ebenbild"


def test_an_ffdl_file_with_its_date_left_empty_has_none(tmp_path):
    path = tmp_path / "Midnight Sun.html"
    path.write_text(
        "<html><body>"
        "<b>Story:</b> Harry Potter and the Midnight Sun.<br>"
        '<b>Storylink:</b> <a href="http://ficwad.com/story/77238">http://ficwad.com/story/77238</a><br/>'
        "<b>Author:</b> Vanir<br/>"
        "<b>Last updated:</b> <br/>"
        "<b>Words:</b> 0<br/>"
        "</body></html>",
        encoding="utf-8",
    )
    assert extract_metadata(path).updated is None


def _ao3_download(stats: str) -> str:
    """The top of a work as AO3's own Download > HTML saves it."""
    return f"""<html><head><title>The Last Prayer - GraeFoxx - Naruto</title></head><body>
<div id="preface">
<p class="message"><b>The Last Prayer</b><br/>
Posted originally on the <a href="http://archiveofourown.org/">Archive of Our Own</a>
at <a href="http://archiveofourown.org/works/18163346">http://archiveofourown.org/works/18163346</a>.</p>
<div class="meta">
<dl class="tags">
<dt>Rating:</dt><dd><a href="http://archiveofourown.org/tags/Explicit">Explicit</a></dd>
<dt>Fandom:</dt><dd><a href="http://archiveofourown.org/tags/Naruto">Naruto</a></dd>
<dt>Stats:</dt>
<dd>
{stats}
</dd>
</dl>
<h1>The Last Prayer</h1>
</div></div></body></html>"""


def test_ao3s_own_download_gives_its_updated_date(tmp_path):
    path = tmp_path / "The Last Prayer.html"
    path.write_text(
        _ao3_download("Published: 2019-03-19\nUpdated: 2024-01-17\nWords: 588,850\nChapters: 43/?"),
        encoding="utf-8",
    )
    assert extract_metadata(path).updated == "2024-01-17"


def test_a_finished_ao3_work_gives_the_day_it_was_completed(tmp_path):
    path = tmp_path / "Moebius Past.html"
    path.write_text(
        _ao3_download(
            "        Published: 2020-02-23\n          Completed: 2023-11-16\n"
            "        Words: 406,321\n        Chapters: 26/26"
        ),
        encoding="utf-8",
    )
    assert extract_metadata(path).updated == "2023-11-16"


def test_an_ao3_work_published_once_has_no_updated_date(tmp_path):
    """Published is when it came out, not when it last changed: a work never updated keeps the column empty, as before."""
    path = tmp_path / "One Shot.html"
    path.write_text(_ao3_download("Published: 2019-03-19\nWords: 2,000\nChapters: 1/1"), encoding="utf-8")
    assert extract_metadata(path).updated is None


def test_flags_updated_date_is_read(tmp_path):
    path = tmp_path / "The Queen who fell to Earth.html"
    path.write_text(
        "<html><head><title>FLAG :: The Queen who fell to Earth by Bobmin356</title></head><body>"
        '<h1>The Queen who fell to Earth by <span id="crAuthor">Bobmin356</span></h1>'
        "<p>This story was first published on <span id=\"crDatePublished\">November 28th, 2011</span>, "
        "and was last updated on <span id=\"crDateUpdated\">March 26th, 2012</span>.</p>"
        "<p>Source: https://www.fanfiction.net/s/7591040/1/</p>"
        "</body></html>",
        encoding="utf-8",
    )
    metadata = extract_metadata(path)
    assert metadata.updated == "2012-03-26"
    assert metadata.title == "The Queen who fell to Earth"
    assert metadata.author == "Bobmin356"


def test_dates_as_other_programs_write_them():
    assert _normalize_date("August 5th, 2022") == "2022-08-05"
    assert _normalize_date("May 1st, 2026") == "2026-05-01"
    assert _normalize_date("June 2nd, 2026") == "2026-06-02"
    assert _normalize_date("March 23rd, 2025") == "2025-03-23"
    assert _normalize_date("21st March 2025") == "2025-03-21"
    assert _normalize_date("12/09/2021") == "2021-12-09"
    assert _normalize_date("1/8/2023") == "2023-01-08"  # FanFiction.net's own, without the zeros
    # Day first: there is no 26th month, so it is left blank, not guessed at.
    assert _normalize_date("26/03/2021") is None
    # A title that only looks like a date is still not one.
    assert _normalize_date("The 5th Wave") is None


def test_a_rating_that_only_starts_with_fiction_is_kept():
    """Only FanFiction.net's own ratings lose the word."""
    from ficary.updater import _FFN_RATING_WORD_RE

    assert _FFN_RATING_WORD_RE.sub("", "Fiction M") == "M"
    assert _FFN_RATING_WORD_RE.sub("", "Fiction K+") == "K+"
    assert _FFN_RATING_WORD_RE.sub("", "Fiction Mature") == "Fiction Mature"
