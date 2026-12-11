"""The word index only ever narrows a library search to the chapters that could hold a match, never to fewer (ficary/library/text_search.py, ``_plan_for``).

Texts and searches are drawn from the characters where SQLite's word index and the regex library's matching could see text differently: ſ and ς, which SQLite folds to s and σ; Georgian, Cherokee and Deseret capitals, which the regex library pairs with their small letters and SQLite may not; combining accents, which SQLite takes out of a word; the underscore, a word character to the regex library and not to SQLite; ², digits, a private-use character and characters outside the Basic Multilingual Plane; punctuation, spaces and line breaks. A search is usually a piece cut from a chapter at random places, its case changed at random.
"""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

import pytest

hypothesis = pytest.importorskip("hypothesis")
from hypothesis import HealthCheck, assume, given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from ficary.library import text_search  # noqa: E402
from ficary.library.text_search import LibraryStory, StoryTextIndex  # noqa: E402
from ficary.text_find import FindOptions, Matcher, Search, TimeBudget  # noqa: E402

ALPHABET = [
    "a", "b", "s", "S", "ſ", "k", "K", "K", "i", "I", "İ", "ı", "ß", "ẞ",
    "σ", "ς", "Σ",
    # Georgian small and capital letters.
    "ა", "Ა", "ბ", "Ბ",
    # A Cherokee capital and its small letter.
    "Ꭰ", "ꭰ",
    "e", "é", "́", "̈",
    "_", "²", "0", "7",
    "",
    # Outside the Basic Multilingual Plane: a mathematical bold A, an emoji, and a Deseret capital and its small letter.
    "\U0001d400", "\U0001f600", "\U00010400", "\U00010428",
    "-", ".", "'", ",", " ", " ", "\n", "\t",
]

TEXTS = st.text(alphabet=st.sampled_from(ALPHABET), min_size=1, max_size=40)


def _recased(character: str, how: str) -> str:
    if how == "upper":
        changed = character.upper()
    elif how == "lower":
        changed = character.lower()
    else:
        return character
    # "ß".upper() is "SS": a search changed that way would be another length, which no simple case change is.
    return changed if len(changed) == 1 else character


@st.composite
def libraries_and_searches(draw):
    chapters = draw(st.lists(TEXTS, min_size=1, max_size=3))
    if draw(st.integers(0, 4)) == 0:
        query = draw(TEXTS)
    else:
        chapter = draw(st.sampled_from(chapters))
        start = draw(st.integers(0, len(chapter) - 1))
        end = draw(st.integers(start + 1, len(chapter)))
        piece = chapter[start:end]
        hows = draw(st.lists(st.sampled_from(["same", "upper", "lower"]), min_size=len(piece), max_size=len(piece)))
        query = "".join(_recased(character, how) for character, how in zip(piece, hows))
    assume(query.strip())
    options = FindOptions(match_case=draw(st.booleans()), whole_word=draw(st.booleans()))
    return chapters, Search(query, options)


@settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(libraries_and_searches())
def test_the_word_index_never_leaves_out_a_chapter_with_a_match(case):
    chapters, search = case
    folder = Path(tempfile.mkdtemp(prefix="ficary-superset-"))
    try:
        with StoryTextIndex(folder / "index.db") as index:
            story = LibraryStory("/library", "https://example.com/1", {"relpath": "story.txt", "title": "T"})
            read = text_search._ReadStory(
                size=1, mtime_ns=1, change_ns=1, file_id="1", sha256="x", readable=True,
                chapters=[text_search._prepared_chapter(number, "Heading", text) for number, text in enumerate(chapters, start=1)],
            )
            index._store_story(story, read, force=True)
            with index._snapshot() as connection:
                plan = index._fill_candidates(connection, text_search._plan_for(connection, search))
                stored = connection.execute("SELECT id, text FROM chapters ORDER BY number").fetchall()
                candidates = {row[0] for row in connection.execute("SELECT id FROM temp.candidates")}
        matcher = Matcher(search.query, search.options)
        hypothesis.event(f"plan: {plan.kind}")
        for chapter_id, text in stored:
            if matcher.first_in(text_search._text_from_stored(text), TimeBudget()) is not None:
                hypothesis.event("a chapter matched")
                assert plan.kind == plan.EVERY_CHAPTER or chapter_id in candidates, (search, plan)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
