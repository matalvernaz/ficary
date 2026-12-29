"""Closing notes that are split over several sections with dividers
between them, met in a 90-chapter book that kept most of its notes.

Under each chapter its author wrote answers to reviewers, a list of
other stories, sometimes a joke scene, and last a cheerful line with
their name, every one of them between dividers of its own. The
stripper looked only at what follows the last divider, which held no
stock phrase, and left the lot.

The lines in these tests are made up, in the shapes the lines had in
that book and in others the first version of this went wrong on.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from ficary import exporters, note_strip, tts
from ficary.exporters import strip_note_paragraphs
from ficary.file_story import load_story_from_file
from ficary.models import Chapter, Story
from ficary.author_signs import NO_SIGNS, AuthorSigns, learn_author_signs
from ficary.note_sections import NoteRules
from tests.test_note_strip import _llm_config, _stub_the_ai

AUTHOR = "LanternKeeper88"
CHEER = "Stay warm! Stay well! Keep the lamps lit!"

SCENE = [
    '"Did we come at a bad time?" the rider asked.',
    "Mira looked down at the map on her knee.",
    "The cart rattled on towards the north.",
    '"Not at all," said Tobin, and stood up.',
    "Nobody at the fire moved, and outside the hills went by.",
    '"Tobin, the bridge is out," Mira said.',
]
LAST_LINE = "Then the lamp went out."
REPLIES = [
    "And done! Hope you liked the chase.",
    "QuietOtter: Thank you! I had fun with it.",
    "marsh_fan: No, the bridge comes later.",
    "Guest: Sorry about the wait.",
]
OTHER_STORIES = ["If you want more to read, check out my other stories.", "Read them and tell me what you think."]
SIGN_OFF = [CHEER, AUTHOR]


def _html(*sections: list[str], divider: str = "<hr/>") -> str:
    """A chapter of ``sections``, with a ``divider`` between them."""
    return divider.join(
        "".join(f"<p>{line}</p>" for line in section) for section in sections
    )


def _story_part() -> list[str]:
    return [*SCENE * 6, LAST_LINE]


def _kept(html: str) -> list[str]:
    """The text of each paragraph left in ``html``."""
    from bs4 import BeautifulSoup

    return [tag.get_text(" ", strip=True) for tag in BeautifulSoup(html, "html.parser").find_all("p")]


def _signed_chapters(count: int) -> list[SimpleNamespace]:
    """``count`` chapters the author signed off, each with its own end."""
    return [
        SimpleNamespace(html=_html([*SCENE, f"The clock struck {n} and was still."], SIGN_OFF))
        for n in range(1, count + 1)
    ]


def _signs() -> AuthorSigns:
    return learn_author_signs(AUTHOR, _signed_chapters(3))


# ── What the author's sign-off is ─────────────────────────────────


def test_the_line_that_keeps_standing_with_the_name_is_part_of_the_sign_off():
    signs = _signs()

    assert signs.signs(AUTHOR)
    assert signs.signs("STAY WARM, stay well; keep the lamps lit")
    assert not signs.signs("The clock struck 2 and was still.")


def test_a_line_that_stood_with_the_name_only_twice_is_not():
    assert not learn_author_signs(AUTHOR, _signed_chapters(2)).signs(CHEER)


def test_a_letter_signed_by_a_character_teaches_nothing():
    letter = _html(_story_part(), ["I shall wait for you at the bridge.", "Tobin"])

    signs = learn_author_signs("Tobin", [SimpleNamespace(html=letter)] * 4)

    assert not signs.signs("Tobin")
    assert not signs.signs("I shall wait for you at the bridge.")


# ── Closing notes ─────────────────────────────────────────────────


@pytest.mark.parametrize("divider", ["<hr/>", "<p>.</p>", "<p>* * *</p>"])
def test_every_section_of_the_closing_notes_goes(divider):
    html = _html(_story_part(), REPLIES, OTHER_STORIES, SIGN_OFF, divider=divider)

    kept = _kept(strip_note_paragraphs(html, signs=_signs()))

    assert [line for line in kept if any(c.isalnum() for c in line)] == _story_part()


def test_a_section_that_only_says_i_goes_when_a_note_is_above_it():
    remark = ["I had a cold all week."]

    kept = _kept(strip_note_paragraphs(_html(_story_part(), REPLIES, remark, SIGN_OFF), signs=_signs()))

    assert kept == _story_part()


def test_a_section_that_only_says_i_stays_when_only_story_is_above_it():
    remark = ["You never knew with the bridge."]

    kept = _kept(strip_note_paragraphs(_html(_story_part(), remark, SIGN_OFF), signs=_signs()))

    assert kept == [*_story_part(), *remark]


def test_a_section_nothing_vouches_for_stays_when_only_story_is_above_it():
    quiet_scene = ["The snow fell on the empty bridge.", "In the morning the tracks were gone."]

    kept = _kept(strip_note_paragraphs(_html(_story_part(), quiet_scene, SIGN_OFF), signs=_signs()))

    assert kept == [*_story_part(), *quiet_scene]


@pytest.mark.parametrize("omake", [
    ["Omake: the bridge again", "Tobin fell in the river, and then fell in once more."],
    ["Tobin: You're sitting on my hat.", "Mira: I am not.", "Tobin: You are, though."],
    ["Omake: the long way round", *["Tobin fell in the river, and then he fell in once more."] * 20],
])
def test_a_joke_scene_among_the_notes_stays_and_the_notes_round_it_go(omake):
    html = _html(_story_part(), REPLIES, omake, SIGN_OFF)

    assert _kept(strip_note_paragraphs(html, signs=_signs())) == [*_story_part(), *omake]


# ── Story that looks a little like a note ─────────────────────────


@pytest.mark.parametrize("last_scene", [
    pytest.param(
        ["They were starting the next chapter of our lives, she thought.", "It was the last chapter of a long war."],
        id="the next chapter of our lives",
    ),
    pytest.param(
        ["Hours since the first bell: 55", "Defenders still standing: 11,666", "Gates holding: 3 of 9", "Fires: 12"],
        id="a table of how the battle stands",
    ),
    pytest.param(
        ["K: Do you hear me?", "S: No.", "T: I hear you both."],
        id="three minds with a letter each for a name",
    ),
    pytest.param(
        ["Harbour: I have you in sight.", "Lightship: Thank you.", "Harbour: You are drifting.", "Lightship: I know.",
         "Harbour: Are you holed?", "Lightship: Yes."],
        id="two ships talking",
    ),
])
def test_a_last_scene_is_not_taken_for_a_note(last_scene):
    kept = _kept(strip_note_paragraphs(_html(_story_part(), last_scene), signs=_signs()))

    assert kept == [*_story_part(), *last_scene]


@pytest.mark.parametrize("paragraphs", [4, 12])
def test_a_quiet_last_scene_stays_when_the_note_shares_its_section(paragraphs):
    quiet_scene = ["That evening they put the house up on the shore and nobody spoke for a long while."] * paragraphs
    note = "That's chapter 3 over! This chapter was the longest one yet, thanks to my beta reader."

    kept = _kept(strip_note_paragraphs(_html(_story_part(), [*quiet_scene, note]), signs=_signs()))

    assert kept == [*_story_part(), *quiet_scene]


def test_a_list_nothing_marks_as_the_authors_stays_and_the_notes_round_it_go():
    """It may be a count of votes, and it may be a poem."""
    votes = ["Owl: 95", "Otter: 98"]
    note = "Keep voting, it will close after the next chapter is up."

    for section in (votes, [*votes, note], [note, *votes]):
        kept = _kept(strip_note_paragraphs(_html(_story_part(), REPLIES, section, SIGN_OFF), signs=_signs()))
        assert kept == [*_story_part(), *votes]


@pytest.mark.parametrize("second", [
    pytest.param(["The canon waved him in.", "Chapter 3", "He knew the room."], id="its heading"),
    pytest.param(["Chapter 3: The Bridge", "The bard knew the readers of his songs by name."], id="its heading and a word"),
    pytest.param(["The patron of the inn waved him in to meet the canon.", "He knew the room."], id="a patron"),
])
def test_a_second_chapter_in_the_same_post_is_not_a_note(second):

    kept = _kept(strip_note_paragraphs(_html(_story_part(), second), signs=_signs()))

    assert kept == [*_story_part(), *second]


MESSAGES = ["Mum: Are you coming home tonight?", "Dad: I saved you some dinner.", "Aunt Jo: Sorry, love. Call me."]
CHAT = [
    "NightOwl7: Are you still up there?", "lamp_kid: I am, and I can see you.",
    "NightOwl7: Then put your lamp out.", "lamp_kid: You put yours out first.",
]
LAST_SHORT_SCENE = ["Under the lake, the drowned bell rang once.", "Nobody was there to hear it."]


@pytest.mark.parametrize("recheck", [False, True])
@pytest.mark.parametrize("after_the_scene", [[], [SIGN_OFF]], ids=["at the very end", "over the sign-off"])
@pytest.mark.parametrize("messages", [MESSAGES, CHAT], ids=["messages", "a chat"])
def test_messages_between_people_in_the_story_are_not_answers_to_reviewers(messages, after_the_scene, recheck):
    html = _html(_story_part(), messages, *after_the_scene)

    kept = _kept(strip_note_paragraphs(html, structural=not recheck, signs=_signs(), recheck=recheck))

    assert kept == [*_story_part(), *messages]


@pytest.mark.parametrize("recheck", [False, True])
@pytest.mark.parametrize("scene", [LAST_SHORT_SCENE, MESSAGES], ids=["a scene", "messages"])
def test_a_last_scene_set_among_the_notes_stays_and_the_notes_round_it_go(scene, recheck):
    html = _html(_story_part(), REPLIES, scene, SIGN_OFF)

    kept = _kept(strip_note_paragraphs(html, structural=not recheck, signs=_signs(), recheck=recheck))

    assert kept == [*_story_part(), *scene]


def test_one_line_of_story_over_the_sign_off_stays():
    line = "The letter on the table was addressed to her, in her dead brother's hand."

    assert _kept(strip_note_paragraphs(_html(_story_part(), [line, *SIGN_OFF]), signs=_signs())) == [*_story_part(), line]


def test_a_word_of_the_story_that_is_also_the_pen_name_signs_nothing():
    scene = ["She finally found the word she wanted.", "Hope"]
    chapters = [SimpleNamespace(html=_html(_story_part(), scene)), *[SimpleNamespace(html=_html(_story_part()))] * 5]

    kept = _kept(strip_note_paragraphs(chapters[0].html, signs=learn_author_signs("Hope", chapters)))

    assert kept == [*_story_part(), *scene]


@pytest.mark.parametrize("closing", [
    pytest.param(["Thank you to all who favorited and followed.", "Now,", "(1) Owl", "(2) Otter", "Which of them would you pick?"],
                 id="a question with a list in it"),
    pytest.param(["Note to my readers:", "Just to clear a few things up:", "The bridge is out, and I am not sorry."], id="a note to readers"),
    pytest.param(["Stay warn! Stay well! Keep the lamps lit!", AUTHOR], id="a typo in the sign-off"),
    pytest.param(["Also, join my server.", "It has a thousand people in it already!", "Discord link: lamps"], id="an aside"),
    pytest.param(["QuietOtter: It was a vote.", "Marlow: Nobody does.", "ichika aono: You will see it soon enough."], id="answers without an I"),
    pytest.param(
        ["QuietOtter: It was a vote.", "Marlow: Nobody does, if you ask me.", "ichika aono: You will see it soon enough.",
         "Thank you for the reviews!"],
        id="answers over a thank you",
    ),
])
def test_what_the_author_says_without_an_i_goes_with_the_rest(closing):
    html = _html(_story_part(), closing, SIGN_OFF)

    assert _kept(strip_note_paragraphs(html, signs=_signs())) == _story_part()


# ── Opening notes ─────────────────────────────────────────────────


def test_a_short_note_about_the_chapter_above_the_first_divider_goes():
    note = ["NOTE:-", "This chapter has been edited, please go through it again."]

    assert _kept(strip_note_paragraphs(_html(note, _story_part()), signs=_signs())) == _story_part()


@pytest.mark.parametrize("note", [
    pytest.param("TW: there is a drowning in this chapter.", id="a warning"),
    pytest.param("This chapter is dedicated to the ferrymen.", id="a dedication"),
    pytest.param("Please read the author's note at the end.", id="where to read on"),
    pytest.param("Thanks go to Marlow for polishing this chapter.", id="a thank you"),
    pytest.param("THE PREVIOUS CHAPTER HAS CHANGED, YOU SHOULD READ IT AGAIN.", id="capitals"),
])
def test_what_only_an_author_says_of_a_chapter_goes_from_above_it(note):
    assert _kept(strip_note_paragraphs(_html([note], _story_part()), signs=_signs())) == _story_part()


@pytest.mark.parametrize("recheck", [False, True])
def test_a_first_scene_that_speaks_of_a_chapter_stays(recheck):
    scene = ["Nobody knew how this chapter would end.", "The harbour was dark."]

    kept = _kept(strip_note_paragraphs(_html(scene, _story_part()), structural=not recheck, signs=_signs(), recheck=recheck))

    assert kept == [*scene, *_story_part()]


def test_what_the_author_goes_on_to_say_under_an_opening_note_goes():
    note = ["This chapter has been edited.", "I hope it reads better now."]

    assert _kept(strip_note_paragraphs(_html(note, _story_part()), signs=_signs())) == _story_part()


def test_an_opening_note_ends_at_the_first_line_of_story():
    above = ["This chapter has been edited for clarity.", "The bell rang twice before dawn.", "This chapter has been reposted."]

    assert _kept(strip_note_paragraphs(_html(above, _story_part()), signs=_signs())) == [*above[1:], *_story_part()]


def test_an_opening_note_that_shares_its_paragraph_with_a_scene_stays():
    both = "Mind how you go, there is a drowning in this chapter.<br/>The harbour was dark."

    assert "harbour was dark" in strip_note_paragraphs(_html([both], _story_part()), signs=_signs())


def test_a_scene_that_opens_this_chapter_of_a_life_stays():
    scene = ["This chapter of his life had begun with a bridge."]

    assert _kept(strip_note_paragraphs(_html(scene, _story_part()), signs=_signs())) == [*scene, *_story_part()]


@pytest.mark.parametrize("under_the_note", [
    pytest.param(["The Lamplighter's Round", "Light the lamps<br/>Light them all<br/>Down the harbour wall"], id="a song in one piece"),
    pytest.param(["Light the lamps", "Light them all", "Down the harbour wall"], id="a song, a line to a paragraph"),
    pytest.param(["The harbour was dark.", "Nobody had lit the lamps."], id="the first scene"),
])
def test_what_stands_under_the_opening_note_stays(under_the_note):
    note = "Mind how you go, there is a drowning in this chapter."
    html = _html([note, *under_the_note], _story_part())

    kept = _kept(strip_note_paragraphs(html, signs=_signs()))

    assert kept == [line for line in _kept(html) if line != note]


def test_a_story_told_in_the_first_person_may_open_on_this_chapter():
    opening = ["This chapter was rewritten nine times, and my editor hated it.", "By dusk my brother was gone."]
    told = ["I looked down at the map on my knee.", *_story_part(), "I put it away.", "My hands shook."]
    html = _html(opening, told)

    kept = _kept(strip_note_paragraphs(html, signs=learn_author_signs(AUTHOR, [SimpleNamespace(html=_html(["I ran."] * 9))])))

    assert kept == [*opening, *told]


# ── Books already saved, and audiobooks ───────────────────────────


def _book(html: str) -> Story:
    chapters = [Chapter(number=n, title=f"Part {n}", html=html) for n in range(1, 5)]
    return Story(
        id=7, title="The Lamplighter", author=AUTHOR, summary="A bridge.",
        url="https://www.fanfiction.net/s/999007", chapters=chapters,
        metadata={"status": "Complete"},
    )


def test_a_chapter_read_back_is_left_alone_unless_it_is_being_rechecked():
    html = _html(_story_part(), REPLIES, SIGN_OFF)

    assert strip_note_paragraphs(html, structural=False, signs=_signs()).count("<p>") == html.count("<p>")
    assert _kept(strip_note_paragraphs(html, structural=False, signs=_signs(), recheck=True)) == _story_part()


def test_a_recheck_does_not_go_by_one_stock_phrase():
    """The real note is gone already, and the last scene is last now."""
    scene = ["He left a review of the inn on the door, thanks for reading it."]
    html = _html(_story_part(), scene)

    assert _kept(strip_note_paragraphs(html, structural=False, signs=NO_SIGNS, recheck=True)) == [*_story_part(), *scene]


def test_removing_notes_from_a_saved_book_takes_what_the_ai_did_not_flag(monkeypatch, tmp_path):
    saved = exporters.export_html(_book(_html(_story_part(), REPLIES, OTHER_STORIES, SIGN_OFF)), str(tmp_path))
    _stub_the_ai(monkeypatch, tmp_path, flag_first=False)

    note_strip.remove_notes_from_file(saved, llm_config=_llm_config())

    for chapter in load_story_from_file(saved).chapters:
        assert _kept(chapter.html) == _story_part()


def test_an_audiobook_does_not_read_the_notes_out():
    html = _html(_story_part(), SIGN_OFF)

    spoken = tts._html_to_audiobook_text(html, strip_notes=True, note_rules=NoteRules(signs=_signs()))

    assert LAST_LINE in spoken
    assert CHEER not in spoken
