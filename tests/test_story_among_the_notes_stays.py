"""Pieces of story that stand right beside an author's note, and in it.

Each was lost to an earlier version of the pass that takes out closing
notes in several sections (``ficary.note_sections``). Some stories end
on a few short lines, a letter or a page of a log, set among the notes
or over the author's name with no divider between.
"""

from __future__ import annotations

from html import unescape
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup

from ficary.author_signs import learn_author_signs
from ficary.exporters import strip_note_paragraphs
from ficary.note_text import _paragraph_lines
from tests.test_notes_in_several_sections import (
    AUTHOR,
    REPLIES,
    SIGN_OFF,
    _html,
    _kept,
    _signs,
    _story_part,
)

LETTER = ["My darling, I will not be coming home.", "Do not wait for me by the bridge."]
THOUGHT = ["I should have stayed with you, she thought."]
THOUGHT_TURNED_ROUND = ["I should have stayed with you, thought Mira."]
SHORT_LINES = ["The lamp died.", "Nobody came.", "Mira wept."]
ONE_WORD_LINES = ["Gone.", "Everything.", "Forever."]
LOG = ["Day 40: The last lamp has gone out.", "Day 41: The water reached the door."]
MESSAGES = ["Mum: Dinner is on the table.", "Dad: Bring some milk home."]
JAPANESE = ["鐘は湖の底で一度だけ鳴った。", "誰もそれを聞かなかった。"]
FOUR_VOICES = [*MESSAGES, "Jo: The bell is ringing.", "Ben: Nobody can find the key."]
A_COUNCIL = ["Ayes: 7", "Noes: 2", "The council voted to drown the valley.", "Mira closed the ledger."]
A_BATTLE = ["The field was counted at dusk.", "Dead: 171", "Missing: 175", "So the bridge was held."]
A_WARD = ["[The ward has fallen.]", "[All defenders are dead.]"]
SNAKES = ["~Open for me.~", "~Never again.~"]
MINDS = ["&lt;Can you hear me?&gt;", "&lt;Always.&gt;"]
A_WHISPER = ["_The lamp is gone._"]
A_POEM = ["Light the lamps;", "light them all,", "down the harbour wall"]
A_SIGN_ON_A_DOOR = ["The sign over the door read:", "NO LAMPS"]
A_CANON = ["The canon inspected the reviewers before mass."]
A_BLANK_CHAPTER = ["The next chapter was blank.", "She shut the book and blew out the lamp.", "Outside, the river kept rising."]
TWO_CHAPTERS = ["The next chapter was blank.", "Chapter 9 had been torn out.", "She shut the book."]
THE_MAYORS_NOTICE = ["Please review the ledger before noon, the mayor wrote.", "The clerk folded it."]

SCENES = pytest.mark.parametrize("scene", [
    pytest.param(LETTER, id="a letter"),
    pytest.param(THOUGHT, id="a thought"),
    pytest.param(THOUGHT_TURNED_ROUND, id="a thought turned round"),
    pytest.param(SHORT_LINES, id="short lines"),
    pytest.param(ONE_WORD_LINES, id="one word to a line"),
    pytest.param(LOG, id="a log"),
    pytest.param(MESSAGES, id="messages"),
    pytest.param(JAPANESE, id="Japanese"),
    pytest.param(FOUR_VOICES, id="four voices"),
    pytest.param(A_COUNCIL, id="a vote in council"),
    pytest.param(A_BATTLE, id="a count of the dead"),
    pytest.param(A_WARD, id="what a ward says"),
    pytest.param(SNAKES, id="snakes talking"),
    pytest.param(MINDS, id="minds talking"),
    pytest.param(A_WHISPER, id="a whisper"),
    pytest.param(A_POEM, id="a poem"),
    pytest.param(A_SIGN_ON_A_DOOR, id="a sign on a door"),
])
RECHECK = pytest.mark.parametrize("recheck", [False, True], ids=["fresh", "saved"])


def _read(lines: list[str]) -> list[str]:
    """``lines`` as a reader sees them."""
    return list(map(unescape, lines))


def _stripped(html: str, recheck: bool) -> list[str]:
    return _kept(strip_note_paragraphs(html, structural=not recheck, signs=_signs(), recheck=recheck))


@RECHECK
@SCENES
def test_it_stays_between_two_notes(scene, recheck):
    assert _stripped(_html(_story_part(), REPLIES, scene, SIGN_OFF), recheck) == [*_story_part(), *_read(scene)]


@RECHECK
@pytest.mark.parametrize("where", [
    pytest.param([REPLIES, ["{}"], SIGN_OFF], id="between two notes"),
    pytest.param([["{}", *SIGN_OFF]], id="over the sign-off"),
    pytest.param([REPLIES, ["Hope you liked this chapter!", "{}"], SIGN_OFF], id="under a note"),
])
def test_a_picture_stays(where, recheck):
    picture = '<img alt="a map" src="map.png"/>'
    html = _html(_story_part(), *where).replace("{}", picture)

    stripped = strip_note_paragraphs(html, structural=not recheck, signs=_signs(), recheck=recheck)

    assert picture in stripped
    assert _kept(stripped) == [*_story_part(), ""]


@RECHECK
def test_words_that_stand_in_a_wrapper_beside_its_paragraphs_are_seen(recheck):
    wrapper = '<div>"Wait!"<br/>"The bridge is gone!"<p>Hope you liked this chapter!</p></div>'
    html = f"{_html(_story_part())}<hr/>{wrapper}"

    assert "The bridge is gone!" in strip_note_paragraphs(html, structural=not recheck, signs=_signs(), recheck=recheck)


@RECHECK
@pytest.mark.parametrize("scene", [
    pytest.param(A_CANON, id="a canon"),
    pytest.param(["The canon waved him in.", "He knew the room."], id="a canon in a scene"),
    pytest.param(A_BLANK_CHAPTER, id="a blank chapter"),
    pytest.param(A_BLANK_CHAPTER[:1], id="a blank chapter alone"),
    pytest.param(TWO_CHAPTERS, id="two chapters of a book"),
    pytest.param(THE_MAYORS_NOTICE, id="please review"),
])
def test_a_scene_that_uses_a_word_of_the_authors_stays_between_two_notes(scene, recheck):
    assert _stripped(_html(_story_part(), REPLIES, scene, SIGN_OFF), recheck) == [*_story_part(), *scene]


@RECHECK
@pytest.mark.parametrize("under", [[], [SIGN_OFF]], ids=["at the very end", "over the sign-off"])
def test_what_may_be_story_under_a_note_stays_when_the_note_goes(under, recheck):
    line = "Then the bell rang a second time."
    html = _html(_story_part(), [REPLIES[0], line], *under)

    stripped = strip_note_paragraphs(html, structural=not recheck, signs=_signs(), recheck=recheck)

    assert _kept(stripped) == [*_story_part(), line]
    assert "<hr/><p>Then the bell" in stripped


@RECHECK
@SCENES
def test_it_stays_over_the_sign_off_with_no_divider_between(scene, recheck):
    assert _stripped(_html(_story_part(), [*scene, *SIGN_OFF]), recheck) == [*_story_part(), *_read(scene)]


@RECHECK
def test_words_with_two_meanings_do_not_make_a_note(recheck):
    assert _stripped(_html(_story_part(), A_CANON), recheck) == [*_story_part(), *A_CANON]


@RECHECK
@pytest.mark.parametrize("both", [
    ["The drowned bell rang once under the lake.", "Thanks for reading!"],
    ["Hope you liked this chapter!", "Then the bell rang a second time."],
], ids=["the scene first", "the note first"])
@pytest.mark.parametrize("sign_off", [[SIGN_OFF], []], ids=["over the sign-off", "at the very end"])
def test_a_paragraph_that_holds_a_scene_and_a_note_stays_whole(both, sign_off, recheck):
    kept = _stripped(_html(_story_part(), ["<br/>".join(both)], *sign_off), recheck)

    assert kept == [*_story_part(), " ".join(both)]


def test_a_section_under_one_whose_note_stays_is_not_taken():
    both = "The drowned bell rang once.<br/>Hope you liked this chapter!"
    line = "You never knew with the bell."

    assert _stripped(_html(_story_part(), [both], [line], SIGN_OFF), recheck=False)[-1] == line


@RECHECK
def test_a_long_line_over_a_note_is_no_aside_of_the_authors(recheck):
    scene = "That evening they put the house up on the shore, and nobody spoke for a long while after the lamp was lit."
    section = ["You never knew with the shore.", scene, "Read and review!"]

    assert _stripped(_html(_story_part(), section, SIGN_OFF), recheck) == [*_story_part(), *section[:2]]


def test_a_wrapper_comes_apart_into_its_lines():
    wrapper = BeautifulSoup("<div>one<p>two</p><p>th<b>r</b>ee<br/>four</p>five<style>p {}</style></div>", "html.parser").div

    assert [line for line in _paragraph_lines(wrapper) if line] == ["one", "two", "three", "four", "five"]


def test_an_omake_that_closes_the_chapter_stays_whatever_it_says():
    omake = ["Omake: the parish bulletin", "Please review the ledger before noon, the mayor wrote.", "The clerk folded it."]

    assert _stripped(_html(_story_part(), omake), recheck=False) == [*_story_part(), *omake]


def test_a_story_told_to_you_is_not_the_author_talking():
    told = ["You look down at the map on your knee.", "Your lamp is out.", "The hills go by, and you count them."]
    chapters = [
        SimpleNamespace(html=_html([*told, f"You hear the clock strike {n}.", f"You count to {n}."], SIGN_OFF))
        for n in range(1, 5)
    ]

    kept = _kept(strip_note_paragraphs(
        _html(told * 5, [*told, *SIGN_OFF]), signs=learn_author_signs(AUTHOR, chapters),
    ))

    assert kept == told * 6


@RECHECK
@pytest.mark.parametrize("scene", [
    pytest.param(["The canon waved him in.", "You never knew with him."], id="a canon"),
    pytest.param(["You never knew with books.", "You opened one at chapter 9, and it was blank."], id="a chapter"),
])
def test_one_word_of_the_authors_and_a_you_close_no_chapter(scene, recheck):
    assert _stripped(_html(_story_part(), scene), recheck) == [*_story_part(), *scene]


def test_a_title_over_the_sign_off_stays():
    title = ["The Canon of the Lake"]

    assert _stripped(_html(_story_part(), title, SIGN_OFF), recheck=False) == [*_story_part(), *title]


@pytest.mark.parametrize("note, under", [
    pytest.param(["Next chapter: The drowned bell rings."], [SIGN_OFF], id="what is to come"),
    pytest.param(["I will post the next chapter on Friday. Chapter 9 is half done."], [], id="the author says I"),
])
def test_what_an_author_says_of_a_chapter_goes(note, under):
    assert _stripped(_html(_story_part(), note, *under), recheck=True) == _story_part()


def test_next_chapter_under_the_last_divider_goes_and_the_scene_over_it_stays():
    scene, promise = "Outside, the river kept rising.", "The next chapter will be up on Friday."

    assert _stripped(_html(_story_part(), [promise]), recheck=False) == _story_part()
    assert _stripped(_html(_story_part(), [scene, promise]), recheck=False) == [*_story_part(), scene]


@RECHECK
def test_a_note_with_one_sign_goes_from_over_a_line_of_story_when_the_author_says_i(recheck):
    line = "Then the bell rang a second time."

    kept = _stripped(_html(_story_part(), ["Sorry for the late update, I was ill.", line], SIGN_OFF), recheck)

    assert kept == [*_story_part(), line]


@RECHECK
def test_only_the_paragraph_that_holds_story_as_well_stays(recheck):
    both = "Hope you liked this chapter!<br/>Then the bell rang a second time."

    kept = _stripped(_html(_story_part(), ["Read and review!", both]), recheck)

    assert kept == [*_story_part(), "Hope you liked this chapter! Then the bell rang a second time."]


@pytest.mark.parametrize("line", ["End Notes", "NOTE:-"])
def test_the_head_of_a_note_goes_with_it(line):
    assert _stripped(_html(_story_part(), [line, "Read and review!"], SIGN_OFF), recheck=False) == _story_part()
    assert _stripped(_html(_story_part(), ["Read and review!", line], SIGN_OFF), recheck=False) == _story_part()


def test_the_first_answer_goes_with_the_rest_when_only_the_others_say_i():
    answers = ["marsh_fan: The bridge comes later.", "QuietOtter: I had fun with it.", "Guest: Sorry about the wait."]

    assert _stripped(_html(_story_part(), answers, SIGN_OFF), recheck=False) == _story_part()
