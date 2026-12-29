"""Phrases that authors use and stories use too.

Each line here stood for a whole last scene between two notes, and an
earlier version of ``ficary.fic_talk`` took it for the author's because
of one phrase in it. Lines like these turn up in the middle of real
chapters.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from ficary.author_signs import AuthorSigns, learn_author_signs
from ficary.exporters import strip_note_paragraphs
from ficary.fic_talk import fic_talk, may_be_fic_talk, what_only_an_author_says
from tests.test_notes_in_several_sections import (
    REPLIES,
    SIGN_OFF,
    _html,
    _kept,
    _signs,
    _story_part,
)

RECHECK = pytest.mark.parametrize("recheck", [False, True], ids=["fresh", "saved"])
ORDINARY_LINES = [
    "The captain posted 12 men at gate 3.",
    "The clerk sat down to update the ledger.",
    "The general rode out for the review.",
    "Posted on May 25, 2011:",
    "The bulletin posted on 12/9/2020 named who had favorited and followed the account.",
    "This chapter was the one about the flood.",
    "Another Chapter had been sent to hold the bridge.",
    "Mira was writing fanfiction again.",
    "The fictional ferryman bowed to nobody.",
    "It was fiction from end to end.",
    "A discordant bell answered from the lake.",
    "Team 10 followed the lamp down to the shore.",
    "A one-shot wand lay broken on the sill.",
    "But the scandal, dear readers, had only begun.",
    "The column left the readers of the Gazette with a cliffhanger.",
    "No letter came with the next update from the front.",
    "The mayor\'s disclaimer was carved in stone.",
    "A few old fishermen subscribed to that belief.",
    "The council put it off until next spring.",
    "The scroll read Mira/Naomi and nothing else.",
    "Tobin had been her favorite follower of the old king.",
    "So ended the Gazette\'s letter to its dear readers.",
    "Dear readers, the scandal had only begun.",
    "The last nail went in and... done! The boat would float.",
]
ONLY_AN_AUTHOR = [
    "Read and review!",
    "Favorite, Follow and Review!",
    "91 Follows and 59 favs! awesome!",
    "KEEP VOTING: otter or owl?",
    "And... DONE!",
    "AND… Cut! Chapter 44 is done.",
    "Dearest readers!",
    "Thanks to Naomi for beta-reading.",
    "Link: discord . gg / jtAxRnH",
    "Thanks to everyone who favorited and followed.",
    "NOTE: THIS CHAPTER HAS SEVERAL NEW SCENES.",
    "This chapter is dedicated to the lifeboat crews.",
    "P a treon: ww w. p a treon LanternKeeper",
    "And that\'s it for this chapter.",
]


def _stripped(html: str, recheck: bool, signs: AuthorSigns | None = None) -> list[str]:
    return _kept(strip_note_paragraphs(
        html, structural=not recheck, recheck=recheck, signs=signs or _signs(),
    ))


@RECHECK
@pytest.mark.parametrize("line", ORDINARY_LINES)
def test_an_ordinary_line_among_the_notes_stays(line, recheck):
    assert _stripped(_html(_story_part(), REPLIES, [line], SIGN_OFF), recheck) == [*_story_part(), line]
    assert _stripped(_html(_story_part(), [line], REPLIES, SIGN_OFF), recheck) == [*_story_part(), line]


@RECHECK
@pytest.mark.parametrize("line", ONLY_AN_AUTHOR)
def test_a_line_only_an_author_writes_goes_with_the_notes(line, recheck):
    assert _stripped(_html(_story_part(), [line], SIGN_OFF), recheck) == _story_part()


@RECHECK
@pytest.mark.parametrize("line", [
    "\u2018I will not be coming home,\u2019 Mira said.",
    "'I will not be coming home,' Mira said.",
    "Mira said, 'I'm not coming home, and you know it.'",
    "Mira said, \u2018I\u2019m not coming home, and you know it.\u2019",
    "\u2018I will not be coming home",
])
def test_speech_in_single_quotation_marks_is_not_the_author(line, recheck):
    assert _stripped(_html(_story_part(), REPLIES, [line], SIGN_OFF), recheck) == [*_story_part(), line]


def test_an_apostrophe_opens_no_speech():
    signs = AuthorSigns(narrator_says_i_or_you=False)

    assert signs.is_author_talking("The readers' votes surprised me, and the owls' did too.")


@RECHECK
@pytest.mark.parametrize("line", [
    "This chapter was dedicated to the dead.",
    "The monks never got to update this chapter.",
    "This chapter ended well, thanks to Mira.",
])
def test_a_first_scene_about_a_chapter_stays(line, recheck):
    assert _stripped(_html([line], _story_part()), recheck) == [line, *_story_part()]


def test_a_phrase_beside_a_bold_paragraph_does_not_cost_the_wrapper():
    wrapper = (
        "<div><strong>The mayor's disclaimer was carved in stone.</strong>"
        "<p><strong>Rain blurred the last line.</strong></p></div>"
    )

    assert "Rain blurred" in strip_note_paragraphs(f"{wrapper}<hr/><p>The stone was gone.</p>")


@RECHECK
def test_a_heading_is_no_signature(recheck):
    chapter = "<h2>Hope</h2>" + "<p>Mira walked on.</p>" * 5
    signs = learn_author_signs("Hope", [SimpleNamespace(html=chapter)] * 3)
    html = "<p>Mira found the word she wanted.</p><hr/><p>Hope</p>"

    assert not signs.sign_offs
    assert _stripped(html, recheck, signs)[-1] == "Hope"


def test_a_story_told_as_i_keeps_what_is_over_its_first_divider():
    note = "This chapter has been edited."
    told_as_i = AuthorSigns(narrator_says_i_or_you=True)

    assert _stripped(_html([note], _story_part()), recheck=True, signs=told_as_i)[0] == note


def test_under_the_last_divider_any_talk_of_the_story_goes_with_the_stock_phrase():
    section = ["The lamp died.", "The fic has three parts left.", "Next update on Friday."]

    assert _stripped(_html(_story_part(), section), recheck=False) == [*_story_part(), section[0]]


def test_a_heading_and_a_chapter_nobody_says_i_beside_prove_nothing():
    signs = _signs()

    assert not may_be_fic_talk("Chapter 3: The Bridge", signs)
    assert not fic_talk("The next chapter was blank.", signs)
    assert fic_talk("I will post the next chapter on Friday.", signs)


def test_a_character_may_say_what_only_an_author_writes():
    assert not what_only_an_author_says("\"Read and review!\" the captain called.")
