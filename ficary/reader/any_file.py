"""Reads a story file into sections for the reader, whatever program made it: web pages saved by other downloaders, plain text files, and EPUB books from anywhere.

Matt, 2026-12-07: "it can't put files in the reader unless they've been downloaded by ficary because it can't figure out chapter blocks ... The reader should be able to figure out and read any format in the library. Like paperback". Ficary's own books are still read by :func:`ficary.updater.read_chapters`, which knows their exact layout and stays strict, because a story update relies on it refusing anything else (it re-downloads instead). Everything it refuses comes here, and so does an EPUB book with pages in its reading order that Ficary never writes, since that reader reads only chapter_N pages. Here a file is read the way Paperback reads a book: from the file's own structure (its headings, its table of contents, its "Chapter 12" lines), never from one program's layout.

What his library held on 2026-12-07, and so what this was measured against: 850 web pages, 493 of them Ficary's own; 329 from a downloader that writes "Title:" and "Author:" paragraphs and then an h2 for each chapter; 19 from FanFiction Downloader ("*Chapter 1*: Title" in an h2); 4 from FicLab (an h1 for each chapter, after Table of Contents, Copyright Information and Summary sections); 2 of AO3's own downloads; one each from FicHub, flagfic and an eFiction archive's printable page (chapter titles in a ``div class="chaptertitle"``); and 6 plain text files in the old Windows encoding, marking chapters with lines such as "Chapter 1: Title", "Chapter 1" and "Epilogue".

The reader shows a story as sections: a heading line, then the section's text, its paragraphs separated by a blank line (the layout the reader's text box, its paragraph moves and its voice all expect). Headings are shown as the file gives them. What comes before the first chapter and is only about the story (a title page of "Title:" and "Author:" lines, a table of contents, a copyright notice, a summary page) is left out, the same as for Ficary's own books, whose title page the reader has never shown. It is left out only on evidence: details under the labels title pages use, the story's own title, author or chapter names, web addresses. A section that could as well be the first chapter ("Silence", or a chapter written as a script) is kept, since dropping it would lose a chapter. That also keeps section 5 the story's chapter 5, so a place saved in a story still lands in the same chapter once Ficary downloads the story again in its own format.

Nothing here touches wx.
"""
from __future__ import annotations

import codecs
import logging
import math
import posixpath
import re
import warnings
import zipfile
import zlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
from urllib.parse import unquote

from bs4 import BeautifulSoup, Tag
from bs4.element import CData, NavigableString, PreformattedString

from .document import WINDOW_CHARACTERS

logger = logging.getLogger(__name__)


SECTION_CHARACTERS = WINDOW_CHARACTERS // 2
"""The longest a section may be before it is cut into parts. The reader loads whole sections around the reading position (see document.py), so a file with no chapters at all would otherwise go into the text box in one piece, and Windows' text box takes seconds to lay out a few million characters. Half a window leaves room for the sections on either side of the one being read."""

SCENE_BREAK = "* * *"
"""What a horizontal rule in a web page becomes: the same line Ficary's own books show for one."""

LONGEST_HEADING = 200
"""A heading longer than this many characters is not taken as one. Broken markup can leave a whole chapter inside an unclosed heading tag, and its text then belongs in the story, not on one heading line."""

FRONT_MATTER_SHARE = 0.6
"""How much of what comes before the first chapter must be details about the story (labelled lines, contents lines, a byline, the title) for it to be left out as a title page. FanFicFare's and the other downloaders' title pages are almost all labelled lines; an author's foreword is almost none."""

HTML_SUFFIXES = {".html", ".htm", ".xhtml", ".xht", ".shtml"}
"""Suffixes of files read as web pages, unless what is in them is plainly not one."""

LARGEST_FILE = 64 * 1024 * 1024
"""The biggest web page or text file the reader opens, in bytes. The biggest file in a library of 859 stories was 13 MB. Laying out a web page takes about ten times its size in memory (a 6.8 MB page took 71 MB), so a file far bigger than any story is refused rather than risk running the computer out of memory."""

LARGEST_EPUB = 512 * 1024 * 1024
"""The most an EPUB book may unpack to, pictures and all, in bytes. The reader of Ficary's own books unpacks every file in a book at once. A zip says how big each of its files is unpacked, and unpacking stops there, so a small zip made to unpack to gigabytes is caught before anything is unpacked."""

LARGEST_EPUB_PAGE = 32 * 1024 * 1024
"""The biggest a single page of an EPUB book may be, unpacked, in bytes."""

LARGEST_EPUB_PAGES = LARGEST_FILE
"""The most all the pages of an EPUB book may come to, unpacked, in bytes: what the reader lays out at once to find the chapters, so the same as the biggest web page it opens."""


class StoryFileError(Exception):
    """The file can't be read as a story. The message names the file and says why, and what to do where there is something to do."""


@dataclass
class Section:
    """One stretch of a story as the reader shows it: its heading line, then its text, paragraphs separated by a blank line."""

    heading: str
    text: str


@dataclass
class StoryFile:
    """What was read from a file: the story's title and author as the file gives them ("" where it doesn't), its sections in order, and what was left out ahead of them as being only about the story."""

    title: str
    author: str
    sections: list[Section]
    left_out: list[Section] = field(default_factory=list)


def read_story_file(path, *, title: str = "") -> StoryFile:
    """Read ``path`` into sections, working out what kind of file it is from what is in it as well as its name. ``title`` is the story's title where the caller knows it (the library does), which helps recognise a title page.

    Raises :class:`StoryFileError` for a file that isn't a story the reader can show, and OSError when the file can't be read at all."""
    path = Path(path)
    check_size(path)
    raw = path.read_bytes()
    kind = _kind_of(path, raw)
    if kind == "epub":
        story = _read_epub(path, title_hint=title)
    elif kind == "html":
        markup = decode_text(raw, declared=_declared_encoding(raw))
        story = _read_html(markup, fallback_title=path.stem, title_hint=title)
    elif kind == "text":
        story = _read_text(decode_text(raw), fallback_title=path.stem, title_hint=title)
    else:
        raise StoryFileError(
            f"{path.name} is {kind}, which the reader can't open. "
            "It opens web pages, EPUB books and plain text files."
        )

    if not story.sections:
        story.sections = _what_to_show_without_a_story(path, story.left_out)
    story.sections = _with_placeholder_headings_replaced(story.sections)
    story.sections = split_long_sections(story.sections)
    return story


_PLACEHOLDER_HEADINGS = frozenset({"None", "null", "undefined"})
"""What a program wrote as the heading of a chapter with no title of its own when it printed an empty value instead of leaving the title out, as Python ("None") or JavaScript ("null", "undefined") spells one. FicHub heads each such chapter "None"."""


def _with_placeholder_headings_replaced(sections: list[Section]) -> list[Section]:
    """``sections`` with each heading that is only a placeholder ("None") replaced by the chapter's number, "Chapter 3", which is what the site calls a chapter with no title."""
    for number, section in enumerate(sections, start=1):
        if section.heading.strip() in _PLACEHOLDER_HEADINGS:
            section.heading = f"Chapter {number}"
    return sections


def check_size(path) -> None:
    """Refuse, with :class:`StoryFileError`, a file too big for the reader to open safely, before anything reads all of it: a web page or text file bigger than LARGEST_FILE, or a zip (an EPUB book) whose files unpack to more than LARGEST_EPUB. Raises OSError when the file can't be read at all."""
    path = Path(path)
    with open(path, "rb") as file:
        start = file.read(4)
    if start == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(path) as archive:
                unpacked = sum(info.file_size for info in archive.infolist())
        except zipfile.BadZipFile:
            # The readers say what is wrong with a damaged zip.
            return
        if unpacked > LARGEST_EPUB:
            raise StoryFileError(
                f"{path.name} unpacks to {_megabytes(unpacked)}, more than the reader opens ({_megabytes(LARGEST_EPUB)})."
            )
        return
    size = path.stat().st_size
    if size > LARGEST_FILE:
        raise StoryFileError(f"{path.name} is {_megabytes(size)}, more than the reader opens ({_megabytes(LARGEST_FILE)}).")


def _megabytes(size: int) -> str:
    """``size`` in megabytes as a person reads it: whole megabytes when it is a whole number of them, as the limits are, else rounded up to a tenth, so a file just over a limit never reads as the limit itself."""
    tenths = math.ceil(size * 10 / (1024 * 1024))
    if tenths % 10 == 0:
        return f"{tenths // 10} MB"
    return f"{tenths / 10:.1f} MB"


def _what_to_show_without_a_story(path: Path, left_out: list[Section]) -> list[Section]:
    """What to show of a file that turned out to be all title page: chapters named but none with any text (a download that kept only its chapters' names) is refused with what to do about it; any other text is shown as it is rather than refused, since it is all the file has."""
    named_chapters = [section for section in left_out if _CHAPTER_LIKE_HEADING.match(section.heading)]
    if named_chapters and not any(section.text.strip() for section in named_chapters):
        raise StoryFileError(
            f"{path.name} has the names of its chapters but none of their text, so there is nothing to read. "
            "If Ficary keeps this story up to date, Update with Fresh Copy in the Library tab downloads it again."
        )
    with_text = [section for section in left_out if section.text.strip()]
    if not with_text:
        raise StoryFileError(f"{path.name} has no story text in it to read.")
    return with_text


# What kind of file

def _kind_of(path: Path, raw: bytes) -> str:
    """"epub", "html" or "text" for a file the reader can read; otherwise a few words saying what the file is ("a PDF"), for the message that says it can't."""
    if raw.startswith(b"PK\x03\x04"):
        return _kind_of_zip(path)
    if raw.startswith(b"%PDF"):
        return "a PDF"
    if raw.startswith(b"{\\rtf"):
        return "an RTF document"
    if raw.startswith(b"\xd0\xcf\x11\xe0"):
        return "an old-style Word document"
    if raw[60:68] in (b"BOOKMOBI", b"TEXtREAd"):
        return "a Kindle book"
    head = raw[:8192]
    has_byte_order_mark = head.startswith((codecs.BOM_UTF8, codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    # Text never has NUL bytes in it, unless it is UTF-16, which says so with its byte order mark.
    if b"\x00" in head and not has_byte_order_mark:
        return "not a text file"
    head_text = decode_text(head)
    if _MARKUP_START.search(head_text):
        return "html"
    if path.suffix.lower() in HTML_SUFFIXES and "<" in head_text:
        return "html"
    return "text"


_MARKUP_START = re.compile(r"<(?:!doctype\s+html|html|head|body|p|div|br|h[1-6]|meta|title)\b", re.IGNORECASE)
"""A tag only a web page starts with or is made of. A text file that merely mentions "<3" or "<sigh>" has none of these."""


def _kind_of_zip(path: Path) -> str:
    """A zip file: an EPUB book, or what else it is for the message saying the reader can't open it."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            if "META-INF/container.xml" in names:
                return "epub"
            mimetype = archive.read("mimetype").decode("ascii", "replace").strip() if "mimetype" in names else ""
    except (zipfile.BadZipFile, OSError, KeyError):
        return "a damaged zip file"
    if mimetype == "application/epub+zip":
        return "epub"
    if "word/document.xml" in names:
        return "a Word document"
    if mimetype.startswith("application/vnd.oasis.opendocument"):
        return "an OpenDocument file"
    return "a zip file"


# Decoding

def decode_text(raw: bytes, declared: Optional[str] = None) -> str:
    """The text of ``raw``: by its byte order mark where it has one, else as UTF-8 when it is valid UTF-8, else in the encoding the file declares, else in the old Windows encoding. Every text file in Matt's library is in that last one (2026-12-07), and so are most text files written on Windows before UTF-8 took over; reading one as UTF-8 turns every curly quote into a replacement character."""
    for mark, encoding in (
        (codecs.BOM_UTF32_LE, "utf-32"),
        (codecs.BOM_UTF32_BE, "utf-32"),
        (codecs.BOM_UTF8, "utf-8-sig"),
        (codecs.BOM_UTF16_LE, "utf-16"),
        (codecs.BOM_UTF16_BE, "utf-16"),
    ):
        if raw.startswith(mark):
            return raw.decode(encoding, errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    encoding = _usable_encoding(declared)
    return raw.decode(encoding, errors="replace")


def _usable_encoding(declared: Optional[str]) -> str:
    """The encoding to read a file in that isn't UTF-8: the one it declares, unless that is unknown, or is UTF-8 (which it just turned out not to be), or is Latin-1 or ASCII. Browsers read those two as the Windows encoding, which has the curly quotes and dashes in the bytes Latin-1 leaves as control characters, and so does this."""
    if not declared:
        return "cp1252"
    try:
        name = codecs.lookup(declared).name
    except LookupError:
        return "cp1252"
    if name in ("utf-8", "latin-1", "iso8859-1", "ascii", "utf-16", "utf-32"):
        return "cp1252"
    return name


_DECLARED_ENCODING = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([A-Za-z0-9_.:-]+)|<\?xml[^>]+encoding\s*=\s*["']([A-Za-z0-9_.:-]+)""", re.IGNORECASE)


def _declared_encoding(raw: bytes) -> Optional[str]:
    """The encoding a web page says it is in, from its meta tag or XML declaration, or None."""
    found = _DECLARED_ENCODING.search(raw[:4096])
    if found is None:
        return None
    named = found.group(1) or found.group(2)
    return named.decode("ascii", "replace")


# Web pages

BLOCK_ELEMENTS = frozenset({
    "address", "article", "aside", "blockquote", "body", "caption", "center", "dd", "details",
    "dialog", "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2",
    "h3", "h4", "h5", "h6", "header", "hgroup", "html", "legend", "li", "main", "nav", "ol", "p",
    "pre", "section", "summary", "table", "tbody", "tfoot", "thead", "tr", "ul",
})
"""Elements that stand on lines of their own: what is in one is a paragraph apart from what is around it. Paperback's list, with a few more an older page uses."""

SKIPPED_ELEMENTS = frozenset({
    "head", "title", "script", "style", "noscript", "template", "svg", "math", "iframe", "object",
    "embed", "audio", "video", "canvas", "map", "select", "button", "input", "textarea", "option",
})
"""Elements whose content is never story text: what the page runs, how it looks, and form controls."""

_CHAPTER_TITLE_CLASSES = frozenset({"chaptertitle", "chapter-title", "chapter_title"})
"""Classes an element has when it holds a chapter's title without being a heading: an eFiction archive's printable page puts each chapter's title in a ``div class="chaptertitle"``."""

_PAGE_NAVIGATION_CLASSES = frozenset({"chapter_nav", "toplink"})
"""Classes of the links for getting about a saved page, which would otherwise read as part of a chapter: FicHub puts "Next Chapter" and "Table of Contents" before each chapter, an eFiction archive "Back to index" after each."""

_SITE_FOOTER_IDS = frozenset({"foot_c", "archivedat"})
"""Ids of a site's own footer, after the last chapter: flagfic's copyright line and an eFiction archive's "Archived at". Read on, they would end the story's last chapter."""

_WHITESPACE = re.compile(r"\s+")
_LINE_ENDINGS = re.compile(r"\r\n?")
_SPACES = re.compile(r"[^\S\n]+")
_BLANK_LINE_RUNS = re.compile(r"\n{3,}")
_SOFT_HYPHEN = "\u00ad"


def _read_html(markup: str, *, fallback_title: str, title_hint: str) -> StoryFile:
    """Sections from one web page."""
    soup = _parse_html(markup)
    title = title_hint or _html_title(soup) or fallback_title
    author = _html_author(soup)
    _remove_what_is_not_the_story(soup)
    body = soup.body or soup
    headings = choose_section_headings(_heading_candidates([body]))
    builder = _SectionBuilder()
    builder.walk(body, headings)
    sections = _named_sections(builder.finish(), title)
    sections = _without_byline_in_headings(sections, author)
    sections, left_out = _without_front_matter(sections, title=title, author=author)
    sections = _split_by_chapter_lines_if_unsplit(sections, title)
    return StoryFile(title=title, author=author, sections=sections, left_out=left_out)


def _parse_html(markup: str) -> BeautifulSoup:
    """The page parsed by lxml, which is quick and forgiving of the broken markup old downloaders wrote (Python's own parser if lxml is missing). Its warning about XHTML parsed as HTML is about pages like EPUB chapters, which read the same either way."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            return BeautifulSoup(markup, "lxml")
        except Exception:  # noqa: BLE001 - bs4 raises FeatureNotFound without lxml; any other parser failure gets a second try too
            return BeautifulSoup(markup, "html.parser")


def _html_title(soup: BeautifulSoup) -> str:
    """The story's title as the page gives it: its one h1, which downloaders give the title alone, else its title element."""
    level_one = soup.find_all("h1", limit=2)
    if len(level_one) == 1:
        text = clean_heading(level_one[0].get_text(" "))
        if text:
            return text
    if soup.title is not None:
        return clean_heading(soup.title.get_text(" "))
    return ""


def _html_author(soup: BeautifulSoup) -> str:
    """The author a page names in its meta tag or in a link marked as the author's, or ""."""
    meta = soup.find("meta", attrs={"name": re.compile(r"^author$", re.IGNORECASE)})
    if meta is not None and meta.get("content", "").strip():
        return meta["content"].strip()
    link = soup.find("a", attrs={"rel": "author"})
    if link is not None:
        return clean_heading(link.get_text(" "))
    # eFiction archives link the author's name, in the "Title by Someone" line at the top of the page, to the author's page.
    link = soup.find("a", href=re.compile(r"(?:^|/)viewuser\.php\?uid=\d+"))
    if link is not None:
        return clean_heading(link.get_text(" "))
    # FicHub marks the name in its "by Someone" heading. Only a name, not a whole note someone's page marked the same way.
    marked = soup.find(class_="author")
    if marked is not None:
        name = clean_heading(marked.get_text(" "))
        if 0 < len(name) <= 100:
            return name
    return ""


def _without_byline_in_headings(sections: list[Section], author: str) -> list[Section]:
    """``sections`` with the author's byline taken off the end of their headings: eFiction archives head every chapter "The Inn by Someone"."""
    if not author:
        return sections
    byline = re.compile(r"\s+by\s+" + re.escape(author) + r"\s*$", re.IGNORECASE)
    for section in sections:
        without = byline.sub("", section.heading)
        if without.strip():
            section.heading = without
    return sections


def _remove_what_is_not_the_story(soup: BeautifulSoup) -> None:
    """Take out of the page what isn't part of the story and would otherwise be read as if it were: hidden elements, the links for getting about the page, a site's footer, and AO3's title page."""
    # AO3's own download: the work's title page (rating, tags, title, byline, summary and notes) is the div#preface ahead of div#chapters. Its byline and summary are prose, so the test for a title page made of details wouldn't catch it.
    if soup.find("div", id="chapters") is not None:
        preface = soup.find("div", id="preface")
        if preface is not None:
            preface.decompose()
    doomed = []
    for element in soup.find_all(True):
        if _is_hidden(element) or _is_page_navigation(element) or element.get("id") in _SITE_FOOTER_IDS:
            doomed.append(element)
    # FicHub ends its page with a link back to its table of contents.
    doomed.extend(soup.find_all("a", href="#contents-list"))
    for element in doomed:
        # One already taken out with an element around it has nothing left to take.
        if element.decomposed:
            continue
        element.decompose()


def _is_hidden(element: Tag) -> bool:
    """Whether a page hides ``element`` from sighted readers in its own markup."""
    if element.has_attr("hidden"):
        return True
    style = element.get("style", "")
    return bool(style) and bool(re.search(r"display\s*:\s*none|visibility\s*:\s*hidden", style, re.IGNORECASE))


def _is_page_navigation(element: Tag) -> bool:
    """Whether ``element`` is links for getting about the page rather than part of the story."""
    if element.name == "nav" or element.get("role") == "navigation":
        return True
    classes = {name.casefold() for name in element.get("class", [])}
    return bool(classes & _PAGE_NAVIGATION_CLASSES)


def _heading_level(element: Tag) -> Optional[int]:
    """How deep a heading ``element`` is (1 for an h1), or None when it isn't one. A chapter-title div counts as an h2."""
    name = element.name
    if len(name) == 2 and name[0] == "h" and name[1] in "123456":
        return int(name[1])
    classes = {value.casefold() for value in element.get("class", [])}
    if classes & _CHAPTER_TITLE_CLASSES:
        return 2
    return None


@dataclass
class HeadingCandidate:
    """A heading found in a page: the element, how deep a heading it is, and its text as the reader would show it."""

    element: Tag
    level: int
    text: str


def _heading_candidates(roots: list[Tag]) -> list[HeadingCandidate]:
    """Every heading under ``roots``, in the order they come, that could start a section: one with text, not too long to be a heading, and not inside another heading."""
    candidates = []
    seen = set()
    for root in roots:
        for element in root.find_all(_looks_like_a_heading):
            # A heading inside another (an h2 in a chapter-title div) is the same heading.
            if any(id(parent) in seen for parent in element.parents):
                continue
            text = clean_heading(element.get_text(" "))
            if not text or len(text) > LONGEST_HEADING:
                continue
            seen.add(id(element))
            candidates.append(HeadingCandidate(element=element, level=_heading_level(element), text=text))
    return candidates


def _looks_like_a_heading(element: Tag) -> bool:
    return _heading_level(element) is not None


_NUMBER_WORDS = (
    r"one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
    r"sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred"
)
_ROMAN = r"(?=[ivxlcdm])m{0,3}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})\b"
"""A Roman numeral written the usual way ("XII", "iv"), as a whole word, so the letters of a word such as "Civil" aren't taken for one."""

_NUMBER = rf"(?:\d{{1,4}}|{_ROMAN}|(?:{_NUMBER_WORDS})(?:[\s-]+(?:{_NUMBER_WORDS}))*\b)"
"""A chapter number as authors write one: digits, a Roman numeral, or words ("Twenty-One")."""

_LABEL_GAP = r"(?:\.?\s+|\.?(?=\d)|\.)"
"""What comes between "Chapter" or "Ch" and its number: a space, a full stop, or nothing before digits ("Chapter 3", "Ch.3", "Chapter12"). Without it, "Child" would be "Ch" and the numeral "ild"."""

_STRUCTURAL_WORDS = r"prologue|epilogue|interlude|prelude|afterword|foreword|intermission|introduction|preface"

_CHAPTER_LIKE_HEADING = re.compile(
    rf"^(?:(?:chapter|chap|ch|part|book|volume){_LABEL_GAP}{_NUMBER}|(?:{_STRUCTURAL_WORDS})\b|\d{{1,4}}\s*[.:)-]?(?:\s|$)|{_ROMAN}\s*[.:)-]?\s*$|(?:{_NUMBER_WORDS})\s*$)",
    re.IGNORECASE,
)
"""A heading that names a chapter: "Chapter 3", "Prologue", "12. The Inn", "XII", "Seven"."""


def choose_section_headings(candidates: list[HeadingCandidate]) -> dict[int, str]:
    """Which headings start a section, as element id to heading text.

    The level that has the most headings naming a chapter ("Chapter 3", "Prologue") is the chapter level, and failing any, the level with the most headings; that level and every one above it start sections. Most downloaders put each chapter in an h2 under the story's title in an h1, so the h1 starts the title page and each h2 a chapter. FicLab puts each chapter in an h1 and has one h2, inside its summary page, which stays inside it. Headings below the chapter level (an author's own subheadings) stay inside their chapter."""
    if not candidates:
        return {}
    counts = Counter(candidate.level for candidate in candidates)
    chapter_like = Counter(candidate.level for candidate in candidates if _CHAPTER_LIKE_HEADING.match(candidate.text))
    if chapter_like and max(chapter_like.values()) >= 2:
        chapter_level = max(chapter_like, key=lambda level: (chapter_like[level], -level))
    else:
        chapter_level = max(counts, key=lambda level: (counts[level], -level))
    return {id(candidate.element): candidate.text for candidate in candidates if candidate.level <= chapter_level}


_STARRED_LABEL = re.compile(r"^\*(?P<label>[^*]+)\*(?=\s*[:.\-–—]|\s*$)")
"""FanFiction Downloader's "*Chapter 1*: Title", whose stars a screen reader reads out as "star"."""

_REPEATED_TITLE = re.compile(r"^(?P<label>.+?)\s*[:.\-–—]\s*(?P<title>.+)$")


def clean_heading(text: str) -> str:
    """A heading's text as the reader shows it: on one line, without FanFiction Downloader's stars, and said once where a site gave a chapter only its number ("Chapter 1: Chapter 1" is "Chapter 1")."""
    text = _WHITESPACE.sub(" ", text.replace(_SOFT_HYPHEN, "")).strip()
    text = _STARRED_LABEL.sub(lambda found: found.group("label").strip(), text)
    repeated = _REPEATED_TITLE.match(text)
    if repeated and repeated.group("label").casefold() == repeated.group("title").casefold():
        text = repeated.group("label")
    return text


class _TextWriter:
    """Turns the text and elements of a stretch of a page, as they come, into paragraphs: what is in a block element becomes a paragraph of its own, a line break a new line within one, runs of spaces one space, and a horizontal rule a scene break."""

    def __init__(self):
        self.paragraphs: list[str] = []
        self._pieces: list[str] = []
        self._preformatted = 0

    def add_text(self, text: str) -> None:
        text = text.replace(_SOFT_HYPHEN, "")
        if self._preformatted:
            self._pieces.append(_LINE_ENDINGS.sub("\n", text))
        else:
            self._pieces.append(_WHITESPACE.sub(" ", text))

    def open_element(self, name: str) -> None:
        if name == "br":
            self._pieces.append("\n")
        elif name == "hr":
            self.end_paragraph()
            self.paragraphs.append(SCENE_BREAK)
        elif name == "pre":
            self.end_paragraph()
            self._preformatted += 1
        # A definition carries on the line its term started ("Rating: Mature"), as AO3 writes its details.
        elif name in BLOCK_ELEMENTS and name != "dd":
            self.end_paragraph()

    def close_element(self, name: str) -> None:
        if name == "pre":
            self.end_paragraph()
            self._preformatted = max(0, self._preformatted - 1)
        elif name in ("td", "th"):
            # Each cell of a table row on a line of its own.
            self._pieces.append("\n")
        elif name == "dt":
            self._pieces.append(" ")
        elif name in BLOCK_ELEMENTS:
            self.end_paragraph()

    def end_paragraph(self) -> None:
        if not self._pieces:
            return
        joined = "".join(self._pieces)
        self._pieces = []
        if self._preformatted:
            lines = [line.rstrip() for line in joined.split("\n")]
        else:
            lines = [_SPACES.sub(" ", line).strip() for line in joined.split("\n")]
        paragraph = "\n".join(lines).strip("\n")
        paragraph = _BLANK_LINE_RUNS.sub("\n\n", paragraph)
        if paragraph.strip():
            self.paragraphs.append(paragraph)

    def finish(self) -> str:
        self.end_paragraph()
        return "\n\n".join(self.paragraphs)


class _SectionBuilder:
    """Walks one or more pages in order, starting a new section at each chosen heading, and collects each section's heading and text. The stretch before the first heading has None for a heading."""

    def __init__(self):
        self._sections: list[tuple[Optional[str], str]] = []
        self._heading: Optional[str] = None
        self._writer = _TextWriter()

    def start_section(self, heading: str) -> None:
        self._sections.append((self._heading, self._writer.finish()))
        self._heading = heading
        self._writer = _TextWriter()

    def walk(self, root: Tag, headings: dict[int, str], *, extra_splits: Optional[dict[int, str]] = None) -> None:
        """Write out everything under ``root``. ``headings`` are the headings that start sections (element id to heading text); the heading's own text is not written into the section, since it is the section's heading. ``extra_splits`` start a section just before an element that stays in it (where an EPUB's table of contents points)."""
        writer_stack = [(root, False)]
        while writer_stack:
            node, closing = writer_stack.pop()
            if closing:
                self._writer.close_element(node.name)
                continue
            if isinstance(node, NavigableString):
                # Comments, the doctype and processing instructions are not text; CDATA is.
                if isinstance(node, PreformattedString) and not isinstance(node, CData):
                    continue
                self._writer.add_text(str(node))
                continue
            if not isinstance(node, Tag) or node.name in SKIPPED_ELEMENTS:
                continue
            if extra_splits and id(node) in extra_splits:
                self.start_section(extra_splits[id(node)])
            heading = headings.get(id(node))
            if heading is not None:
                self.start_section(heading)
                continue
            self._writer.open_element(node.name)
            writer_stack.append((node, True))
            # Children go on the stack last first, so the first comes off first.
            writer_stack.extend((child, False) for child in reversed(node.contents))

    def finish(self) -> list[tuple[Optional[str], str]]:
        self._sections.append((self._heading, self._writer.finish()))
        return self._sections


def _named_sections(found: list[tuple[Optional[str], str]], title: str) -> list[Section]:
    """Sections from (heading, text) pairs. The stretch before the first heading, when it has text, is headed by the story's title; when it has none, it is no section at all."""
    sections = []
    for heading, text in found:
        if heading is None:
            if not text.strip():
                continue
            heading = title
        sections.append(Section(heading=heading, text=text))
    return sections


# What comes before the first chapter

_FRONT_MATTER_HEADINGS = frozenset({
    "table of contents", "contents", "toc", "copyright", "copyright information", "copyright notice",
    "summary", "cover", "title page", "story information", "story info", "story details", "metadata",
    "about this story",
})
"""Headings of a downloader's pages about the story, ahead of its first chapter: FicLab's Table of Contents, Copyright Information and Summary, flagfic's Copyright, Table of Contents and Summary, FanFicFare's Title Page. Only names no story would give its first chapter: "About" or "Details" could be one."""

_DETAIL_LABELS = frozenset({
    "title", "author", "authors", "rating", "rated", "words", "word count", "length", "chapters", "summary",
    "description", "status", "published", "posted", "updated", "last updated", "completed", "complete",
    "downloaded", "packaged", "category", "categories", "genre", "genres", "character", "characters",
    "pairing", "pairings", "relationship", "relationships", "fandom", "fandoms", "universe", "crossover",
    "language", "source", "original source", "url", "story url", "author url", "link", "story link",
    "storylink", "authorlink", "story", "content", "warning", "warnings", "archive warning",
    "archive warnings", "tags", "additional tags", "series", "collections", "challenges", "story notes",
    "reviews", "favs", "favorites", "favourites", "follows", "kudos", "hits", "bookmarks", "comments",
    "read", "read count", "stats", "id", "ficlab id", "publisher", "site", "date", "created",
})
"""The labels of the details on a story's title page ("Rating: T"), as downloaders and archives write them: those on the title pages of a real library of 859 stories, and those of FanFicFare, AO3, FicHub and eFiction. A labelled line counts as a detail only under one of these, so the lines of a chapter written as a script or a chat ("Anna: Hello there.") stay story."""

_LABEL_LINE = re.compile(r"^(?P<label>[^\W\d_][\w'’ /&().-]{0,30}):(?:\s|$)")
"""A labelled line: "Title: ...", "Rating:", "Last updated: ...", "Words: 98542", "Anna: Hello there."."""

_CONTENTS_LINE = re.compile(r"^(?:\d{1,4}[.)]|[•·*-])\s+(?P<name>\S.*)$")
"""A line of a table of contents, or of a list: "12. The Inn", "• Chapter 3"."""

_BYLINE = re.compile(r"^by\s+(?P<name>[^.!?\"“”]{1,60})$", re.IGNORECASE)
"""A byline, "by Someone"; a sentence ("By morning, it had gone.") has its full stop."""

_ADDRESS_LINE = re.compile(r"^(?:https?://|www\.)\S+$", re.IGNORECASE)

_SEPARATOR_LINE = re.compile(r"^([-=_*~#+.])\1{3,}$")

_TITLE_AND_BYLINE = re.compile(r"^[^.!?\"“”]{1,100}\sby\s[^.!?\"“”]{1,60}$", re.IGNORECASE)
"""A title followed by its byline, "Moss and Stone by Wren Fallow"; a sentence ("It was written by her.") has its full stop."""


def _without_front_matter(sections: list[Section], *, title: str, author: str = "") -> tuple[list[Section], list[Section]]:
    """``sections`` split at the first one that is part of the story: what comes before it and is only about the story (a title page, a table of contents, a copyright notice, a summary page, or nothing at all), which is left out, and the story from there on, empty sections and afterwords included. A section is left out only on evidence that it is about the story; one that could be either is story, since leaving out a chapter would lose it and shift every chapter after it."""
    # The names of the file's sections, so a list of them ahead of the first chapter is known for a table of contents even with no numbers or bullets in front of its lines.
    section_names = frozenset(_folded_name(section.heading) for section in sections)
    for index, section in enumerate(sections):
        if not _is_front_matter(section, title=title, author=author, section_names=section_names):
            return sections[index:], sections[:index]
    return [], sections


def _folded_name(text: str) -> str:
    """``text`` as names are compared: without the spaces and colon around it, in one case."""
    return text.strip().rstrip(":").strip().casefold()


def _is_front_matter(section: Section, *, title: str, author: str, section_names: frozenset[str] = frozenset()) -> bool:
    heading = _folded_name(section.heading)
    if not section.text.strip():
        return True
    # A chapter is the story, however short ("Prologue", "Chapter 1").
    if _CHAPTER_LIKE_HEADING.match(section.heading.strip()):
        return False
    if heading in _FRONT_MATTER_HEADINGS:
        return True
    # FicHub heads its title page with the byline, "by Someone".
    if author and heading == "by " + _folded_name(author):
        return True
    # A section headed by the story's title is where a title page is: the stretch before a file's first heading, or a page whose heading is the title.
    title_page = bool(title) and heading == _folded_name(title)
    return _is_details_about_the_story(section.text, title=title, author=author, section_names=section_names, title_page=title_page)


def _is_details_about_the_story(text: str, *, title: str = "", author: str = "", section_names: frozenset[str] = frozenset(), title_page: bool = False) -> bool:
    """Whether ``text`` is about the story rather than story: mostly details only a title page has (see :func:`_is_detail`), or, on a ``title_page``, nothing but one short line (the title, as a text file starts). A paragraph that runs on over several lines counts once, as the labelled line it starts with, so a summary wrapped over five lines is one detail, not one detail and four lines of story. Separators, scene breaks and lines of dashes, count for nothing either way."""
    entries = [entry for entry in _entries(text) if not _is_separator(entry)]
    if not entries:
        return True
    if title_page and len(entries) == 1 and len(entries[0]) <= 100 and not entries[0].rstrip().endswith((".", "!", "?", '"', "”")):
        return True
    title_folded = _folded_name(title)
    author_folded = _folded_name(author)
    details = 0
    for entry in entries:
        if _is_detail(entry, title_folded=title_folded, author_folded=author_folded, section_names=section_names, title_page=title_page):
            details += 1
    return details >= FRONT_MATTER_SHARE * len(entries)


def _entries(text: str) -> list[str]:
    """The separate things in ``text``: each paragraph, and within a paragraph each labelled line and the lines that run on from it."""
    entries = []
    for paragraph in re.split(r"\n\s*\n", text):
        current: list[str] = []
        for line in paragraph.split("\n"):
            line = line.strip()
            if not line:
                continue
            if current and (_LABEL_LINE.match(line) or _CONTENTS_LINE.match(line) or _ADDRESS_LINE.match(line)):
                entries.append(" ".join(current))
                current = []
            current.append(line)
        if current:
            entries.append(" ".join(current))
    return entries


def _is_detail(entry: str, *, title_folded: str, author_folded: str, section_names: frozenset[str] = frozenset(), title_page: bool = False) -> bool:
    """Whether ``entry`` is something only a page about the story has: a line under a label title pages use ("Rating: T"), a web address, a line of a table of contents naming one of the file's sections, the story's title or its author, or a byline. Whatever could as well be a line of the story counts as story."""
    folded = _WHITESPACE.sub(" ", entry).strip().casefold()
    label = _LABEL_LINE.match(entry)
    if label and _WHITESPACE.sub(" ", label.group("label")).strip().casefold() in _DETAIL_LABELS:
        return True
    if _ADDRESS_LINE.match(entry):
        return True
    # A table of contents: the names of the file's sections ("Chapter 3", "Summary"), or of pages about the story ("Cover"), numbered or not, with or without the author's byline after them as eFiction lists them.
    contents = _CONTENTS_LINE.match(entry)
    if _names_a_section(entry, section_names, author_folded) or (contents and _names_a_section(contents.group("name"), section_names, author_folded)):
        return True
    if title_folded and (folded == title_folded or folded.startswith(title_folded + " by ")):
        return True
    if author_folded and folded == author_folded:
        return True
    # A byline: the author's, anywhere; anyone's on a title page, where the author isn't always known.
    byline = _BYLINE.match(entry)
    if byline and (title_page or (author_folded and _folded_name(byline.group("name")) == author_folded)):
        return True
    # A title and its byline run together, as a text file's first two lines are read ("Moss and Stone" then "by Wren Fallow"). Only on a title page, since in a chapter "Stand by Me" is as likely to be the story's own line.
    if title_page and _TITLE_AND_BYLINE.match(entry):
        return True
    return False


def _is_separator(entry: str) -> bool:
    """Whether ``entry`` only separates things: a scene break, as a rule in a web page is read, or a line of dashes, equals signs or the like."""
    return entry == SCENE_BREAK or bool(_SEPARATOR_LINE.match(entry))


def _names_a_section(text: str, section_names: frozenset[str], author_folded: str) -> bool:
    name = _folded_name(text)
    if author_folded and name.endswith(" by " + author_folded):
        name = name[: -len(" by " + author_folded)].strip()
    return name in section_names or name in _FRONT_MATTER_HEADINGS


# Chapter lines in text

_CHAPTER_LINE = re.compile(
    rf"^(?:chapter|chap|ch){_LABEL_GAP}(?P<number>{_NUMBER})(?P<rest>.*)$",
    re.IGNORECASE,
)
_PART_LINE = re.compile(rf"^(?:part|book|volume)\s+(?P<number>{_NUMBER})(?P<rest>.*)$", re.IGNORECASE)
_STRUCTURAL_LINE = re.compile(rf"^(?:{_STRUCTURAL_WORDS}|author'?s note)(?P<rest>.*)$", re.IGNORECASE)

LONGEST_CHAPTER_LINE = 100
"""A line longer than this is a sentence, not a chapter's heading."""

_WORD_VALUES = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_ROMAN_VALUES = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}
_ROMAN_NUMERAL = re.compile(r"m{0,3}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})")


def chapter_number(written: str) -> Optional[int]:
    """The value of a chapter number as written: "12", "XII", "Twelve", "Twenty-One". None when it isn't one."""
    written = written.strip().casefold()
    if written.isdigit():
        return int(written)
    if re.fullmatch(r"[ivxlcdm]+", written):
        # Only a numeral in its proper form: "Chapter Did" is no chapter 1001.
        if not _ROMAN_NUMERAL.fullmatch(written):
            return None
        total = 0
        previous = 0
        for letter in reversed(written):
            value = _ROMAN_VALUES[letter]
            if value < previous:
                total -= value
            else:
                total += value
                previous = value
        return total
    total = 0
    for word in re.split(r"[\s-]+", written):
        if word == "hundred":
            total = max(total, 1) * 100
        elif word in _WORD_VALUES:
            total += _WORD_VALUES[word]
        else:
            return None
    return total or None


def _rest_is_a_title(rest: str, *, allow_plain_words: bool) -> bool:
    """Whether what follows "Chapter 12" on a line makes it a heading: nothing, or a separator and a title (": The Inn", " - The Inn"), or, where ``allow_plain_words``, a title after a space that starts with a capital or digit ("Chapter 12 The Inn"). "Chapter 12 was the worst" is a sentence."""
    if not rest.strip():
        return True
    if re.match(r"^\s*[:.\-–—~|)\]]", rest):
        return True
    # A dash that a conversion to plain ASCII turned into a question mark, or that a wrong guess at the file's encoding turned into a replacement character: "Chapter 11 ? The Inn". One standing alone between spaces is never a question.
    if re.match(r"^\s+[?\ufffd]\s+\S", rest):
        return True
    return allow_plain_words and bool(re.match(r"^\s+[A-Z0-9\"'“‘(\[]", rest))


@dataclass
class _ChapterLine:
    index: int
    heading: str
    number: Optional[int]


def _chapter_lines(lines: list[str]) -> list[_ChapterLine]:
    """The lines of a text that head a chapter. "Chapter" lines count only while their numbers don't go down (one can come in two parts), starting again from 1 for a new book or part, so a line that only looks like one in the middle of the story isn't taken for one."""
    found = []
    last_number = 0
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or len(stripped) > LONGEST_CHAPTER_LINE:
            continue
        chapter = _CHAPTER_LINE.match(stripped)
        if chapter and _rest_is_a_title(chapter.group("rest"), allow_plain_words=True):
            number = chapter_number(chapter.group("number"))
            if number is None:
                continue
            if number < last_number and number != 1:
                continue
            last_number = number
            found.append(_ChapterLine(index=index, heading=clean_heading(stripped), number=number))
            continue
        part = _PART_LINE.match(stripped) or _STRUCTURAL_LINE.match(stripped)
        if part and _rest_is_a_title(part.group("rest"), allow_plain_words=part.re is _STRUCTURAL_LINE):
            found.append(_ChapterLine(index=index, heading=clean_heading(stripped), number=None))
    return found


def _sections_from_lines(lines: list[str], heading_lines: list[_ChapterLine], title: str) -> list[Section]:
    """Sections of a text split at its chapter lines, each line becoming its section's heading. What comes before the first is headed by the story's title."""
    sections = []
    starts = [line.index for line in heading_lines]
    before_first = _tidy_text(lines[: starts[0]]) if starts else _tidy_text(lines)
    if before_first:
        sections.append(Section(heading=title, text=before_first))
    for position, heading_line in enumerate(heading_lines):
        end = starts[position + 1] if position + 1 < len(starts) else len(lines)
        sections.append(Section(heading=heading_line.heading, text=_tidy_text(lines[heading_line.index + 1:end])))
    return sections


def _tidy_text(lines: list[str]) -> str:
    """Lines of a text as the reader shows them: each without the spaces around it, and no more than one blank line in a row. Lines stay as the file breaks them; a text wrapped at 80 columns stays wrapped, as Paperback shows it."""
    tidied = []
    blank_before = True
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if not blank_before:
                tidied.append("")
            blank_before = True
            continue
        tidied.append(stripped)
        blank_before = False
    while tidied and not tidied[-1]:
        tidied.pop()
    return "\n".join(tidied)


def _split_by_chapter_lines_if_unsplit(sections: list[Section], title: str) -> list[Section]:
    """A page whose chapters have no headings of their own, only lines such as "Chapter 12" in bold: when the page made a single section, look for chapter lines in it."""
    if len(sections) != 1:
        return sections
    lines = sections[0].text.split("\n")
    heading_lines = _chapter_lines(lines)
    if not heading_lines:
        return sections
    found = _sections_from_lines(lines, heading_lines, sections[0].heading)
    story, _left_out = _without_front_matter(found, title=title)
    return story or sections


# Text files

_FICARY_TEXT_RULE = re.compile(r"^={60}$")
_FICARY_TEXT_HEADING = re.compile(r"^--- (?P<heading>.+) ---$")


def _read_text(text: str, *, fallback_title: str, title_hint: str) -> StoryFile:
    """Sections from a plain text file: Ficary's own text books by their "--- Chapter 1 ---" lines, any other by its chapter lines, and one with neither as a single section."""
    text = _LINE_ENDINGS.sub("\n", text).replace(_SOFT_HYPHEN, "")
    lines = text.split("\n")
    title = title_hint or _labelled_value(lines, "title") or fallback_title
    author = _labelled_value(lines, "author")
    ficary_sections = _ficary_text_sections(lines)
    if ficary_sections is not None:
        # Exactly its chapters: the details above its rule are already left out.
        return StoryFile(title=title, author=author, sections=ficary_sections)
    heading_lines = _chapter_lines(lines)
    sections = _sections_from_lines(lines, heading_lines, title)
    sections, left_out = _without_front_matter(sections, title=title, author=author)
    return StoryFile(title=title, author=author, sections=sections, left_out=left_out)


def _labelled_value(lines: list[str], label: str) -> str:
    """The value of a "Title: ..." line among the first lines of a text, or ""."""
    for line in lines[:40]:
        found = re.match(rf"^\s*{label}\s*:\s*(?P<value>.+?)\s*$", line, re.IGNORECASE)
        if found:
            return found.group("value")
    return ""


def _ficary_text_sections(lines: list[str]) -> Optional[list[Section]]:
    """Sections of a text book Ficary wrote: its details starting with "Title:", a rule of 60 equals signs, then each chapter after a "--- Chapter 3. The Inn ---" line, the heading the reader shows for it in Ficary's other formats. None for any other text."""
    first_line = next((line.strip() for line in lines if line.strip()), "")
    if not first_line.startswith("Title:"):
        return None
    rule = next((index for index, line in enumerate(lines) if _FICARY_TEXT_RULE.match(line.strip())), None)
    if rule is None:
        return None
    starts = [index for index in range(rule + 1, len(lines)) if _FICARY_TEXT_HEADING.match(lines[index].strip())]
    if not starts:
        return None
    sections = []
    for position, start in enumerate(starts):
        end = starts[position + 1] if position + 1 < len(starts) else len(lines)
        heading = _FICARY_TEXT_HEADING.match(lines[start].strip()).group("heading")
        sections.append(Section(heading=heading, text=_tidy_text(lines[start + 1:end])))
    return sections


# EPUB books

def _read_epub(path: Path, *, title_hint: str) -> StoryFile:
    """Sections from an EPUB book made by any program: its pages in reading order, split where its table of contents points, or at its headings when it has no usable table of contents."""
    try:
        with zipfile.ZipFile(path) as archive:
            # Bit 0 of a zip file's flags says it is locked with a password. An EPUB book never should be, and reading such a file without the password fails.
            if any(info.flag_bits & 0x1 for info in archive.infolist()):
                raise StoryFileError(
                    f"{path.name} is locked with a password, so its text can't be read. A copy without the password opens."
                )
            return _read_epub_archive(archive, path, title_hint=title_hint)
    except (zipfile.BadZipFile, EOFError, zlib.error, NotImplementedError) as error:
        # The zip, or a file in it, is cut short or spoilt: its checksum doesn't match, it won't unpack, or it is packed in a way zip readers don't know.
        raise StoryFileError(f"{path.name} is a damaged EPUB book: {error}") from error


def _read_epub_archive(archive: zipfile.ZipFile, path: Path, *, title_hint: str) -> StoryFile:
    package_path = _epub_package_path(archive, path)
    try:
        package = _parse_xml(archive.read(package_path))
    except KeyError:
        package = None
    if package is None:
        raise StoryFileError(f"{path.name} is an EPUB book without its index file, or with one that can't be read.")
    package_folder = posixpath.dirname(package_path)
    manifest = _epub_manifest(package, package_folder)
    spine = _epub_spine(package, manifest)
    if not spine:
        raise StoryFileError(f"{path.name} is an EPUB book with no pages listed in it.")
    locked = _locked_files(archive)
    if any(page_path in locked for page_path in spine):
        raise StoryFileError(
            f"{path.name} is an EPUB book locked with DRM, so its text can't be read. "
            "A copy of the book without DRM opens."
        )
    title = title_hint or _epub_metadata(package, "title") or path.stem
    author = _epub_metadata(package, "creator")
    contents = _epub_contents(archive, package, manifest)
    pages = []
    unpacked = 0
    for page_path in spine:
        try:
            info = archive.getinfo(page_path)
        except KeyError:
            # Said in the status pane, as the reader's other replies are, so a gap in the story isn't a mystery.
            logger.warning("%s is missing a page it lists, %s, so that part of the book can't be shown.", path.name, page_path)
            continue
        unpacked += info.file_size
        if info.file_size > LARGEST_EPUB_PAGE or unpacked > LARGEST_EPUB_PAGES:
            raise StoryFileError(
                f"{path.name} has pages too big for the reader to open: one is {_megabytes(info.file_size)} unpacked "
                f"and they come to at least {_megabytes(unpacked)}, and the reader opens pages up to {_megabytes(LARGEST_EPUB_PAGE)} "
                f"each and {_megabytes(LARGEST_EPUB_PAGES)} in all."
            )
        raw = archive.read(info)
        soup = _parse_html(decode_text(raw, declared=_declared_encoding(raw)))
        _remove_what_is_not_the_story(soup)
        pages.append((page_path, soup.body or soup))
    builder = _SectionBuilder()
    targets = {page_path: [] for page_path, _body in pages}
    for label, page_path, fragment in contents:
        if page_path in targets:
            targets[page_path].append((label, fragment))
    if any(targets.values()):
        for page_path, body in pages:
            splits: dict[int, str] = {}
            anchors = _anchors_in(body) if any(fragment for _label, fragment in targets[page_path]) else {}
            for label, fragment in targets[page_path]:
                anchor = anchors.get(fragment) if fragment else None
                if anchor is None:
                    builder.start_section(label)
                else:
                    splits[id(anchor)] = label
            builder.walk(body, {}, extra_splits=splits)
        found = [(heading, _without_repeated_heading(heading, text)) for heading, text in builder.finish()]
    else:
        headings = choose_section_headings(_heading_candidates([body for _path, body in pages]))
        for _page_path, body in pages:
            builder.walk(body, headings)
        found = builder.finish()
    sections = _named_sections(found, title)
    sections, left_out = _without_front_matter(sections, title=title, author=author)
    sections = _split_by_chapter_lines_if_unsplit(sections, title)
    return StoryFile(title=title, author=author, sections=sections, left_out=left_out)


_FICARY_EPUB_PAGE = re.compile(r"^(?:chapter_\d+|title|nav)\.xhtml$", re.IGNORECASE)
"""The pages Ficary's EPUB books have had in their reading order since its first release: the contents page, the title page and a page for each chapter."""


def has_pages_ficary_never_writes(path) -> bool:
    """Whether the EPUB book at ``path`` has a page in its reading order that Ficary's own books never have. The reader of Ficary's own books reads their chapter_N.xhtml pages and nothing else, so a book from another program that names some of its pages that way, and the rest its own way, would lose the rest. False when the book can't be looked into, so that reader says what is wrong with it."""
    path = Path(path)
    try:
        with zipfile.ZipFile(path) as archive:
            package_path = _epub_package_path(archive, path)
            package = _parse_xml(archive.read(package_path))
    except (StoryFileError, KeyError, OSError, zipfile.BadZipFile, EOFError, zlib.error, RuntimeError, NotImplementedError):
        # RuntimeError: a file in the zip is locked with a password. NotImplementedError: it is packed in a way zip readers don't know.
        return False
    if package is None:
        return False
    spine = _epub_spine(package, _epub_manifest(package, posixpath.dirname(package_path)))
    return any(not _FICARY_EPUB_PAGE.match(posixpath.basename(page)) for page in spine)


def _parse_xml(data: bytes):
    """An XML document from an EPUB, parsed without fetching or expanding anything it refers to, or None when nothing can be made of it."""
    from lxml import etree

    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=True, load_dtd=False)
    try:
        return etree.fromstring(data, parser=parser)
    except etree.XMLSyntaxError:
        return None


def _local(element) -> str:
    """An XML element's name without its namespace."""
    tag = element.tag
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _children(element, name: str):
    return [child for child in element.iter() if _local(child) == name]


def _epub_package_path(archive: zipfile.ZipFile, path: Path) -> str:
    try:
        container = _parse_xml(archive.read("META-INF/container.xml"))
    except KeyError:
        container = None
    if container is None:
        raise StoryFileError(f"{path.name} is an EPUB book without the file that says where its index is, or with one that can't be read.")
    for rootfile in _children(container, "rootfile"):
        full_path = rootfile.get("full-path")
        if full_path:
            return full_path
    raise StoryFileError(f"{path.name} is an EPUB book that doesn't say where its index is.")


def _epub_manifest(package, package_folder: str) -> dict[str, dict]:
    """The book's files by id: where each is in the zip, its media type and properties."""
    manifest = {}
    for item in _children(package, "item"):
        identifier = item.get("id")
        href = item.get("href")
        if not identifier or not href:
            continue
        manifest[identifier] = {
            "path": posixpath.normpath(posixpath.join(package_folder, unquote(href))),
            "media_type": item.get("media-type", ""),
            "properties": (item.get("properties") or "").split(),
        }
    return manifest


def _epub_spine(package, manifest: dict[str, dict]) -> list[str]:
    """The book's pages in reading order, as paths in the zip."""
    pages = []
    for reference in _children(package, "itemref"):
        item = manifest.get(reference.get("idref", ""))
        if item is not None:
            pages.append(item["path"])
    return pages


def _locked_files(archive: zipfile.ZipFile) -> set[str]:
    """The files of an EPUB book that are encrypted, as paths in the zip. Many books encrypt only their fonts, so that they can't be lifted out, which leaves the text readable; a book locked with DRM has its pages encrypted, and they can't be read without the shop's key."""
    try:
        encryption = _parse_xml(archive.read("META-INF/encryption.xml"))
    except KeyError:
        return set()
    if encryption is None:
        return set()
    locked = set()
    for reference in _children(encryption, "CipherReference"):
        uri = reference.get("URI")
        if uri:
            locked.add(posixpath.normpath(unquote(uri)))
    return locked


def _epub_metadata(package, name: str) -> str:
    for element in _children(package, name):
        text = (element.text or "").strip()
        if text:
            return text
    return ""


def _epub_contents(archive: zipfile.ZipFile, package, manifest: dict[str, dict]) -> list[tuple[str, str, Optional[str]]]:
    """The book's table of contents, flattened in order: each entry's label, the page it points to and the id in that page, if any. From the EPUB 3 navigation page where there is one, else the EPUB 2 NCX file."""
    navigation = next((item for item in manifest.values() if "nav" in item["properties"]), None)
    if navigation is not None:
        entries = _contents_from_navigation(archive, navigation["path"])
        if entries:
            return entries
    spine = next((element for element in package.iter() if _local(element) == "spine"), None)
    ncx_id = spine.get("toc") if spine is not None else None
    ncx = manifest.get(ncx_id or "") or next(
        (item for item in manifest.values() if item["media_type"] == "application/x-dtbncx+xml"), None
    )
    if ncx is not None:
        return _contents_from_ncx(archive, ncx["path"])
    return []


def _split_reference(reference: str, relative_to: str) -> tuple[str, Optional[str]]:
    """A link in a table of contents as the zip path of the page it points to and the id after its #. The link is split at its # before it is decoded, since a page with a # in its name is linked with %23 in its place."""
    target, _hash, fragment = reference.partition("#")
    target = unquote(target)
    fragment = unquote(fragment)
    page = posixpath.normpath(posixpath.join(posixpath.dirname(relative_to), target)) if target else relative_to
    return page, (fragment or None)


def _contents_from_navigation(archive: zipfile.ZipFile, navigation_path: str) -> list[tuple[str, str, Optional[str]]]:
    try:
        soup = _parse_html(decode_text(archive.read(navigation_path)))
    except KeyError:
        return []
    table = None
    for nav in soup.find_all("nav"):
        kinds = (nav.get("epub:type") or nav.get("type") or nav.get("role") or "").split()
        if "toc" in kinds or "doc-toc" in kinds:
            table = nav
            break
    if table is None:
        table = soup.find("nav")
    if table is None:
        return []
    entries = []
    for link in table.find_all("a", href=True):
        label = clean_heading(link.get_text(" "))
        if label:
            page, fragment = _split_reference(link["href"], navigation_path)
            entries.append((label, page, fragment))
    return entries


def _contents_from_ncx(archive: zipfile.ZipFile, ncx_path: str) -> list[tuple[str, str, Optional[str]]]:
    try:
        ncx = _parse_xml(archive.read(ncx_path))
    except KeyError:
        return []
    if ncx is None:
        return []
    entries = []
    for point in _children(ncx, "navPoint"):
        label_element = next((element for element in point.iter() if _local(element) == "text"), None)
        content = next((element for element in point if _local(element) == "content"), None)
        if label_element is None or content is None or not content.get("src"):
            continue
        label = clean_heading(label_element.text or "")
        if label:
            page, fragment = _split_reference(content.get("src"), ncx_path)
            entries.append((label, page, fragment))
    return entries


def _anchors_in(body: Tag) -> dict[str, Tag]:
    """What a link can point to in ``body``: each element by its id, and each old-style anchor, <a name>, by its name where no element has that id; the first of each. Made once for a page, so a table of contents with an entry for each of hundreds of chapters in one page doesn't search the page once for every entry."""
    by_id: dict[str, Tag] = {}
    by_name: dict[str, Tag] = {}
    for element in body.find_all(True):
        identifier = element.get("id")
        if identifier and identifier not in by_id:
            by_id[identifier] = element
        if element.name == "a":
            name = element.get("name")
            if name and name not in by_name:
                by_name[name] = element
    return {**by_name, **by_id}


def _without_repeated_heading(heading: Optional[str], text: str) -> str:
    """A section's text without a first paragraph that only repeats its heading: a book's page usually starts with the heading its table of contents gives it."""
    if heading is None:
        return text
    first, _separator, rest = text.partition("\n\n")
    if clean_heading(first).casefold() == heading.casefold():
        return rest
    return text


# Sections too long to load at once

def split_long_sections(sections: list[Section], limit: int = SECTION_CHARACTERS) -> list[Section]:
    """``sections`` with any longer than ``limit`` cut into nearly equal parts at paragraph breaks, each headed "<heading>, part 2 of 3". The cut always falls in the same places for the same file, since a saved place is a section's number and an offset into it."""
    result = []
    for section in sections:
        if len(section.text) <= limit:
            result.append(section)
            continue
        pieces = _cut(section.text, limit)
        for number, piece in enumerate(pieces, start=1):
            result.append(Section(heading=f"{section.heading}, part {number} of {len(pieces)}", text=piece))
    return result


def _cut(text: str, limit: int) -> list[str]:
    """``text`` in nearly equal pieces no longer than ``limit``, each cut at a paragraph break where there is one in reach, else a line break, else a space."""
    piece_count = -(-len(text) // limit)
    target = -(-len(text) // piece_count)
    pieces = []
    start = 0
    while len(text) - start > limit:
        end = _cut_point(text, start, start + target, start + limit)
        pieces.append(text[start:end].strip("\n"))
        start = end
        while start < len(text) and text[start] in "\n ":
            start += 1
    pieces.append(text[start:].strip("\n"))
    return [piece for piece in pieces if piece]


def _cut_point(text: str, start: int, target: int, latest: int) -> int:
    """Where to end a piece that starts at ``start``: the break nearest ``target`` but no later than ``latest``, a paragraph break first, then a line break, then a space; at ``latest`` itself if there is none."""
    for mark in ("\n\n", "\n", " "):
        before = text.rfind(mark, start + 1, target)
        after = text.find(mark, target, latest)
        choices = [point for point in (before, after) if point != -1]
        if choices:
            return min(choices, key=lambda point: abs(point - target))
    return latest
