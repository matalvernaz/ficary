"""Three faults of author's-note stripping, all met in one 35-chapter
book downloaded with the AI note check on:

* Under each chapter's title the author wrote a second line naming the
  chapter again and saying what happens in it: "Chapter N Summary: ..."
  in the early chapters, plain "Chapter Twenty: <a sentence>" from the
  twentieth on. It is too long to be taken for a title, so the built-in
  pass left it, and without the word "Summary" the model took it in one
  chapter of fourteen.
* The epilogue opens with a time skip, a joke of the narrator's about
  the number of years, and a second time skip. The model flagged the
  joke and the second time skip as an author's note, and the sweep to
  the top of the chapter took the first. The story lost its time skip.
* "To Be Concluded…" closed the last chapter but one. The built-in
  pass knew "To be continued", and neither when written with the
  one-character ellipsis.

The lines in these tests are made up, in the shapes the book's lines had.
"""

from __future__ import annotations

import json

import pytest

from ficary import attribution, exporters
from ficary.exporters import strip_note_paragraphs
from tests.test_llm_an_strip import _cloud_llm_config, _isolate_cache_dir, _stub_llm

STORY = [
    '"Did we come at a bad time?" the rider asked.',
    "Mira looked down at the map on her knee.",
    "The cart rattled on towards the north.",
    '"Not at all," said the keeper, and stood up.',
    "Nobody at the fire moved.",
    "Outside, the hills went by.",
]


def _chapter(*opening: str, closing: tuple[str, ...] = ()) -> str:
    """A chapter of ``opening`` lines, six lines of story, and ``closing`` lines."""
    return "".join(f"<p>{line}</p>" for line in (*opening, *STORY, *closing))


def _kept(html: str) -> list[str]:
    """The text of each paragraph left in ``html``."""
    from bs4 import BeautifulSoup

    return [tag.get_text(" ", strip=True) for tag in BeautifulSoup(html, "html.parser").find_all("p")]


# ── The banner said again ──────────────────────────────────────────────


class TestTheBannerSaidAgain:
    def test_what_happens_in_the_chapter_goes_with_its_banner(self):
        html = _chapter(
            "The Long Road Home",
            "Chapter Twenty: The Bridge at Low Water",
            "Chapter Twenty: The riders reach the river and find the bridge gone, and then they have to decide who swims.",
        )
        assert _kept(strip_note_paragraphs(html)) == STORY

    def test_a_line_labelled_summary_goes_too(self):
        html = _chapter(
            "The Long Road Home",
            "Chapter Two",
            "Chapter Two Summary: Mira and the keeper try to make their way to the coast.",
        )
        assert _kept(strip_note_paragraphs(html)) == STORY

    def test_a_number_written_with_a_hyphen_or_past_thirty(self):
        """"Twenty-One" must not be cut at its hyphen, and the banner's own
        test knows no number past thirty, so the two lines are matched on
        their words up to the colon."""
        for name in ("Chapter Twenty-One", "Chapter Thirty One", "Chapter 21"):
            html = _chapter(
                f"{name}: Lessons and Letters",
                f"{name}: Term starts and the work piles up on everybody.",
            )
            assert _kept(strip_note_paragraphs(html)) == STORY, name

    def test_a_dash_does_for_the_colon(self):
        html = _chapter("Chapter Nine - Claws", "Chapter Nine - The keeper's cat proves a point.")
        assert _kept(strip_note_paragraphs(html)) == STORY

    def test_a_line_of_story_that_opens_with_the_chapters_name_stays(self):
        """No colon or dash after the name: it is a sentence."""
        line = "Chapter Three of my new life began badly."
        html = _chapter("Chapter Three", line)
        assert _kept(strip_note_paragraphs(html)) == [line, *STORY]

    def test_another_chapters_name_stays(self):
        line = "Chapter Four: what the masons had carved over the door."
        html = _chapter("Chapter Three: The Vault", line)
        assert _kept(strip_note_paragraphs(html)) == [line, *STORY]

    def test_the_banner_written_out_twice_stays(self):
        """Nothing is added after the name, so it is not the line this
        rule is about, and what it is cannot be told."""
        html = _chapter("Chapter Three: The Vault", "Chapter Three")
        assert _kept(strip_note_paragraphs(html)) == ["Chapter Three", *STORY]

    def test_a_shared_name_that_does_not_say_which_chapter_is_not_enough(self):
        """The banner "1 - Chapter One" and a story told as a numbered
        list share "1" before their first colon or dash. That is not the
        chapter's name."""
        line = "1: the first thing she did was count the doors."
        html = _chapter("1 - Chapter One", line)
        assert _kept(strip_note_paragraphs(html)) == [line, *STORY]

    def test_a_block_holding_the_chapter_stays(self):
        html = (
            "<p>Chapter Three</p>"
            "<div>Chapter Three: the vault.<p>The door stood open.</p></div>"
            + "".join(f"<p>{line}</p>" for line in STORY)
        )
        assert "The door stood open." in strip_note_paragraphs(html)

    def test_a_chapter_title_read_aloud_stays(self):
        line = '"Chapter One: The Road Out," read the keeper.'
        html = _chapter("Chapter One", line)
        assert _kept(strip_note_paragraphs(html)) == [line, *STORY]

    def test_a_paragraph_is_not_a_line(self):
        long_one = "Chapter Three: " + " ".join(["word"] * 61)
        html = _chapter("Chapter Three", long_one)
        assert _kept(strip_note_paragraphs(html)) == [long_one, *STORY]
        sixty = "Chapter Three: " + " ".join(["word"] * 58)
        assert _kept(strip_note_paragraphs(_chapter("Chapter Three", sixty))) == STORY

    def test_only_the_line_right_under_the_banner_is_looked_at(self):
        line = "Chapter Three: a heading somebody in the story wrote down."
        html = _chapter("Chapter Three", "The vault door stood open.", line)
        assert _kept(strip_note_paragraphs(html)) == ["The vault door stood open.", line, *STORY]

    def test_a_block_of_lines_under_the_banner_stays(self):
        """Only a plain one-line paragraph is taken. A block with line
        breaks in it may be the chapter itself."""
        html = (
            "<p>Chapter Three</p>"
            "<p>Chapter Three: the vault.<br/>The door stood open.<br/>Nobody spoke.</p>"
            + "".join(f"<p>{line}</p>" for line in STORY)
        )
        assert "The door stood open." in strip_note_paragraphs(html)

    def test_a_chapter_read_back_from_a_saved_book_is_left_alone(self):
        """Rules that go by position are for a chapter as it was
        downloaded. In a saved one the banner has gone already."""
        line = "Chapter Twenty: The riders reach the river and find the bridge gone."
        html = _chapter("Chapter Twenty: The Bridge at Low Water", line)
        assert line in _kept(strip_note_paragraphs(html, structural=False))

    def test_an_audiobook_does_not_read_the_line_out(self):
        from ficary import tts

        line = "Chapter Twenty: The riders reach the river and find the bridge gone."
        html = _chapter("Chapter Twenty: The Bridge at Low Water", line, closing=("To Be Concluded…",))
        spoken = tts._html_to_audiobook_text(html, strip_notes=True)
        assert "The riders reach the river" not in spoken
        assert "Concluded" not in spoken
        assert "Outside, the hills went by." in spoken

    def test_the_name_of_a_chapter_line(self):
        assert exporters._chapter_label("Chapter Twenty: The Bridge") == "chapter twenty"
        assert exporters._chapter_label("Chapter  Twenty Summary : The riders reach the river") == "chapter twenty"
        assert exporters._chapter_label("Chapter Twenty-One — Lessons") == "chapter twenty-one"
        assert exporters._chapter_label("Chapter Nine - Claws") == "chapter nine"
        assert exporters._chapter_label("Chapter Two") == "chapter two"
        assert exporters._chapter_label("") == ""


# ── To be concluded ────────────────────────────────────────────────────


class TestToBeConcluded:
    def test_to_be_concluded_ends_a_chapter(self):
        html = _chapter(closing=("To Be Concluded…",))
        assert _kept(strip_note_paragraphs(html)) == STORY

    def test_what_follows_it_goes_too(self):
        html = _chapter(closing=("To be concluded.", "One more chapter and then I can sleep. Thanks, all."))
        assert _kept(strip_note_paragraphs(html)) == STORY

    def test_to_be_continued_with_the_one_character_ellipsis(self):
        html = _chapter(closing=("To be continued…",))
        assert _kept(strip_note_paragraphs(html)) == STORY

    def test_a_sentence_that_opens_with_the_words_stays(self):
        line = "To be concluded by morning, the treaty needed one more signature."
        html = _chapter(closing=(line,))
        assert _kept(strip_note_paragraphs(html)) == [*STORY, line]


# ── A line that moves the story on in time ─────────────────────────────

EPILOGUE_OPENING = [
    "Nineteen Years Later...",
    'Hold on. Nineteen? Why nineteen? Do these things not go by round numbers, like "ten" or "twenty"?',
    "Far be it from me to break with custom.",
    "Fifteen years later...",
]


def _epilogue_paragraphs(count: int = 58) -> list[str]:
    """The epilogue's four opening lines and enough story after them to
    make a chapter of ``count`` paragraphs, none of it dialogue."""
    story = [f"Mira walked on through the new town (story-line-{number})." for number in range(5, count + 1)]
    return [*EPILOGUE_OPENING, *story]


class TestTimeSkipLines:
    @pytest.mark.parametrize("line", [
        "Fifteen years later...",
        "Nineteen Years Later...",
        "Three seconds later -",
        "Later that night…",
        "Meanwhile…",
        "A few days later",
        "Twenty-five years earlier.",
        "* Two hours later *",
        "Half an hour later",
        "Years later...",
        "The next morning",
        "10 years ago",
        "One hundred and twenty five thousand years later",
    ])
    def test_these_move_the_story_on_in_time(self, line):
        assert attribution.is_time_skip_line(line)

    @pytest.mark.parametrize("line", [
        "See you two weeks later!",
        "“Two days ago.”",
        '"Later that night," she said.',
        "He should have listened to her years ago.",
        "The next morning I felt terrible. My head hurt.",
        "Later",
        "Two years later, everything had changed and nobody remembered why.",
        "Update: two weeks later than promised.",
        "",
    ])
    def test_these_do_not(self, line):
        assert not attribution.is_time_skip_line(line)

    def test_a_run_of_flags_that_takes_in_a_time_skip_goes_whole(self):
        paragraphs = _epilogue_paragraphs()
        assert attribution.drop_an_flag_runs_on_time_skips({1, 2, 3}, paragraphs) == set()

    def test_the_run_goes_whichever_end_of_it_the_time_skip_is_at(self):
        paragraphs = _epilogue_paragraphs()
        assert attribution.drop_an_flag_runs_on_time_skips({0, 1, 2}, paragraphs) == set()

    def test_flags_elsewhere_in_the_chapter_stand(self):
        paragraphs = _epilogue_paragraphs()
        assert attribution.drop_an_flag_runs_on_time_skips({1, 2, 3, 40, 57}, paragraphs) == {40, 57}

    def test_only_the_run_the_time_skip_is_in_goes(self):
        """Paragraph 2 is not flagged, so 1 is a run of its own."""
        paragraphs = _epilogue_paragraphs()
        assert attribution.drop_an_flag_runs_on_time_skips({1, 3}, paragraphs) == {1}

    def test_flags_with_no_time_skip_among_them_stand(self):
        paragraphs = _epilogue_paragraphs()
        assert attribution.drop_an_flag_runs_on_time_skips({1, 2}, paragraphs) == {1, 2}

    def test_the_set_handed_in_is_not_changed_and_a_flag_past_the_end_is_left(self):
        paragraphs = _epilogue_paragraphs()
        flags = {3, 99}
        assert attribution.drop_an_flag_runs_on_time_skips(flags, paragraphs) == {99}
        assert flags == {3, 99}

    def test_a_sweep_to_the_top_does_not_take_a_time_skip(self):
        """Two flags near the top would sweep everything above them.
        Above them here is "Nineteen Years Later...", so no sweep is
        made and the two flags stand as they were."""
        paragraphs = _epilogue_paragraphs()
        assert attribution.expand_an_block({1, 2}, len(paragraphs), paragraphs) == {1, 2}

    def test_a_sweep_over_notes_is_still_made(self):
        paragraphs = [
            "The Long Road Home",
            "by Someone Writes",
            "Chapter Thirty Four: And the Last Gate Comes Down at Last",
            "Standard Disclaimer: The Long Road Home and all its people are the property of others.",
            "Chapter Thirty Four: It is time for Mira to walk through.",
            *[f"Mira walked on (story-line-{number})." for number in range(6, 61)],
        ]
        assert attribution.expand_an_block({1, 3, 4}, len(paragraphs), paragraphs) == {0, 1, 2, 3, 4}


class TestTheEpilogueThroughTheExport:
    """The model's answer for such an epilogue, put through the export."""

    def _html(self, paragraphs):
        return "".join(f"<p>{paragraph}</p>" for paragraph in paragraphs)

    def _answer(self, paragraphs, flagged_numbers):
        return json.dumps({str(number): number in flagged_numbers for number in range(1, len(paragraphs) + 1)})

    def test_the_epilogue_keeps_its_opening(self, tmp_path, monkeypatch):
        _isolate_cache_dir(monkeypatch, tmp_path)
        paragraphs = _epilogue_paragraphs()
        calls = _stub_llm(monkeypatch, [self._answer(paragraphs, {2, 3, 4})])
        said = []

        out = exporters.strip_an_via_llm(
            self._html(paragraphs), llm_config=_cloud_llm_config(),
            site_name="ffn", story_id=1, chapter_number=35, progress=said.append,
        )

        assert len(calls) == 1
        assert _kept(out) == paragraphs
        assert any("left 3 flagged paragraph(s) in place" in line for line in said), said

    def test_an_answer_already_saved_is_put_right_without_asking_again(self, tmp_path, monkeypatch):
        """The model's flags are saved as it gave them, so a book it was
        asked about before this change comes out right the next time,
        from the saved answer."""
        cache_root = _isolate_cache_dir(monkeypatch, tmp_path)
        paragraphs = _epilogue_paragraphs()
        calls = _stub_llm(monkeypatch, [self._answer(paragraphs, {2, 3, 4})])
        arguments = dict(llm_config=_cloud_llm_config(), site_name="ffn", story_id=1, chapter_number=35)

        exporters.strip_an_via_llm(self._html(paragraphs), **arguments)
        saved = json.loads(next(cache_root.iterdir()).read_text(encoding="utf-8"))
        assert [entry["flags"] for entry in saved.values()] == [[1, 2, 3]]

        again = exporters.strip_an_via_llm(self._html(paragraphs), **arguments)
        assert len(calls) == 1, "the saved answer was used"
        assert _kept(again) == paragraphs

    def test_notes_at_the_top_with_no_time_skip_still_go(self, tmp_path, monkeypatch):
        _isolate_cache_dir(monkeypatch, tmp_path)
        paragraphs = [
            "Thanks to everyone who reviewed the last chapter.",
            "I own nothing, as ever.",
            *[f"Mira walked on (story-line-{number})." for number in range(3, 61)],
        ]
        _stub_llm(monkeypatch, [self._answer(paragraphs, {1, 2})])

        out = exporters.strip_an_via_llm(
            self._html(paragraphs), llm_config=_cloud_llm_config(),
            site_name="ffn", story_id=1, chapter_number=1,
        )

        assert _kept(out) == paragraphs[2:]

    def test_the_audiobook_text_gets_the_same_treatment(self, monkeypatch):
        from ficary import tts

        paragraphs = _epilogue_paragraphs()
        text = "\n\n".join(paragraphs)
        monkeypatch.setattr(
            attribution, "classify_authors_notes_via_llm",
            lambda *_args, **_kwargs: {1, 2, 3},
        )

        assert tts._llm_strip_an_paragraphs(text, llm_config=_cloud_llm_config()) == text
