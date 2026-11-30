"""Which chapter the AI author's-note check is on, said in the status bar.

The check asks a model about one chapter at a time, and can take ten
seconds or more for each. Its line for every chapter was taken out of
the status log, where a book's worth of them buried the story's name.
What was left was one sentence in the status bar, "checking for
author's notes, then saving", which then sat there unchanged for as
long as the check took: six and a half minutes for a book of 35 chapters.
Reported 2026-11-30: "It just sits on that one line for a long time",
with nothing to say what it was doing.

The status bar now says which chapter the check is on, as it does for
the chapters of a download, and goes back to what it said before once
the check is over. Nothing is added to the status log and nothing is
spoken: a line or a spoken word for every chapter is what was taken
out.
"""

from __future__ import annotations

import inspect
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from ficary import activity, attribution, cli, exporters, tts
from ficary.models import Chapter, Story

from .test_llm_note_check_failures import (  # noqa: F401  (cache_root is a fixture)
    ANTHROPIC_OUT_OF_CREDIT_BODY,
    all_false_reply,
    anthropic_config,
    cache_root,
    make_story,
    ollama_config,
    refuse_every_request,
)
from .test_which_story_is_updating import (
    TitledSite,
    download_params,
    logged,
    needs_display,
    plug_in,
    stories,
    update,
)


@pytest.fixture
def model(monkeypatch):
    """Stands in for the model. It says no paragraph is a note, and keeps what the status bar said each time it was asked."""
    asked = SimpleNamespace(status_bar_said=[])

    def answer(**request):
        asked.status_bar_said.append(activity.current())
        return all_false_reply()

    monkeypatch.setattr(attribution, "_llm_call", answer)
    return asked


@pytest.fixture(autouse=True)
def no_sentences_left_over():
    activity.reset()
    yield
    activity.reset()


# ── Every kind of book ───────────────────────────────────────────


@pytest.mark.parametrize("kind", sorted(exporters.EXPORTERS))
class TestEveryKindOfBook:
    def told_while_writing(self, kind, story, folder, config) -> list:
        """Write ``story`` as a book of ``kind`` and return what the listener was told, in order."""
        told: list = []
        exporters.EXPORTERS[kind](
            story, output_dir=str(folder), strip_notes=True, llm_config=config,
            note_progress=lambda current, total: told.append((current, total)),
        )
        return told

    def test_each_chapter_is_said_as_it_is_put_to_the_check_and_then_that_it_is_over(self, kind, tmp_path, cache_root, model):
        told = self.told_while_writing(kind, make_story(3), tmp_path, ollama_config())

        assert told == [(1, 3), (2, 3), (3, 3), (None, 3)]

    def test_chapters_read_back_from_the_books_own_file_are_not_said(self, kind, tmp_path, cache_root, model):
        """An update puts only its new chapters to the check. The place said is the chapter's place in the whole book."""
        story = make_story(4)
        story.chapters[0].from_existing_file = True
        story.chapters[1].from_existing_file = True

        told = self.told_while_writing(kind, story, tmp_path, ollama_config())

        assert told == [(3, 4), (4, 4), (None, 4)]

    def test_a_check_given_up_part_way_is_said_to_be_over_there_and_then(self, kind, tmp_path, cache_root, monkeypatch):
        """An account out of credit ends the check at the first chapter. "Checking chapter 1" must not go on being said while the other three are written, which on a long book is most of the time it takes."""
        refuse_every_request(monkeypatch, 400, ANTHROPIC_OUT_OF_CREDIT_BODY)
        happened: list = []
        write_a_chapter = exporters._prepare_chapter_html_with_llm_fallback

        def noting(*arguments, **options):
            happened.append(f"chapter {options['chapter_number']} written")
            return write_a_chapter(*arguments, **options)

        monkeypatch.setattr(exporters, "_prepare_chapter_html_with_llm_fallback", noting)
        exporters.EXPORTERS[kind](
            make_story(4), output_dir=str(tmp_path), strip_notes=True, llm_config=anthropic_config(),
            note_progress=lambda current, total: happened.append((current, total)),
        )

        assert happened == [
            (1, 4), "chapter 1 written",
            (None, 4), "chapter 2 written", "chapter 3 written", "chapter 4 written",
        ]

    def test_with_no_check_asked_for_nothing_is_said(self, kind, tmp_path):
        assert self.told_while_writing(kind, make_story(3), tmp_path, None) == []

    def test_a_listener_that_fails_does_not_fail_the_book(self, kind, tmp_path, cache_root, model):
        def breaks(current, total):
            raise RuntimeError("the window has gone")

        path = exporters.EXPORTERS[kind](
            make_story(2), output_dir=str(tmp_path), strip_notes=True,
            llm_config=ollama_config(), note_progress=breaks,
        )

        assert Path(path).exists()
        assert len(model.status_bar_said) == 2, "and the check went on"

    def test_it_is_taken_by_name_and_done_without(self, kind):
        """Every caller reaches the exporters through one table, so one that did not take the listener would fail every book of its kind."""
        listener = inspect.signature(exporters.EXPORTERS[kind]).parameters["note_progress"]

        assert listener.kind is inspect.Parameter.KEYWORD_ONLY
        assert listener.default is None


# ── An audiobook ─────────────────────────────────────────────────


def audio_story(chapter_count: int):
    story = make_story(chapter_count)
    return SimpleNamespace(
        id="t", title="T", author="A", url="https://example.invalid",
        metadata={}, chapters=story.chapters,
    )


class TestAnAudiobook:
    """An audiobook's chapters are all checked before any is read aloud."""

    def test_each_chapter_is_said_and_it_is_over_before_the_next_slow_thing_starts(self, monkeypatch, model):
        told: list = []
        told_by_the_time_voices_are_worked_out: list = []
        work_out_the_voices = tts._segment_chapter_text

        def noting(text):
            if not told_by_the_time_voices_are_worked_out:
                told_by_the_time_voices_are_worked_out.extend(told)
            return work_out_the_voices(text)

        monkeypatch.setattr(tts, "_check_ffmpeg", lambda *a, **k: None)
        monkeypatch.setattr(tts, "_generate_audiobook_inner", lambda **kwargs: Path("/tmp/x.m4b"))
        monkeypatch.setattr(tts, "_segment_chapter_text", noting)

        tts.generate_audiobook(
            audio_story(3), "/tmp", strip_notes=True, attribution_backend="builtin",
            llm_an_config=ollama_config(),
            note_progress=lambda current, total: told.append((current, total)),
        )

        assert told == [(1, 3), (2, 3), (3, 3), (None, 3)]
        # Working out who speaks each line can take minutes of its own.
        assert told_by_the_time_voices_are_worked_out == told

    def test_a_listener_that_fails_does_not_fail_the_audiobook(self, monkeypatch, model):
        def breaks(current, total):
            raise RuntimeError("the window has gone")

        monkeypatch.setattr(tts, "_check_ffmpeg", lambda *a, **k: None)
        monkeypatch.setattr(tts, "_generate_audiobook_inner", lambda **kwargs: Path("/tmp/x.m4b"))

        made = tts.generate_audiobook(
            audio_story(2), "/tmp", strip_notes=True, attribution_backend="builtin",
            llm_an_config=ollama_config(), note_progress=breaks,
        )

        assert made == Path("/tmp/x.m4b")


# ── A library update ─────────────────────────────────────────────


class LongChapterSite(TitledSite):
    """A site whose chapters are long enough for the model to be asked about them."""

    def download(self, url, progress_callback=None, skip_chapters=0, chapters=None):
        story = Story(id=self.parse_story_id(url), title="The site's title", author="Nobody", summary="", url=url)
        for chapter in make_story(self.chapters).chapters[skip_chapters:]:
            story.chapters.append(chapter)
            if progress_callback:
                progress_callback(chapter.number, self.chapters, chapter.title, False)
        return story


def test_an_update_says_which_new_chapter_is_being_checked_and_then_saving(tmp_path, monkeypatch, cache_root, model):
    def the_old_book(path):
        chapter = make_story(1).chapters[0]
        chapter.from_existing_file = True
        return [chapter]

    said_when_the_check_is_summed_up: list = []
    sum_up = exporters._report_note_check

    def noting(note_check, progress):
        said_when_the_check_is_summed_up.append(activity.current())
        return sum_up(note_check, progress)

    monkeypatch.setattr(cli, "read_chapters", the_old_book)
    monkeypatch.setattr(cli, "_merge_chapter_lists", lambda old, new: (list(old) + list(new), 0))
    monkeypatch.setattr(cli, "_llm_strip_notes_config", lambda args: ollama_config())
    monkeypatch.setattr(exporters, "_report_note_check", noting)
    site = LongChapterSite(chapters=4)
    plug_in(monkeypatch, site)

    lines = update(stories(tmp_path, "First Story"), site, strip_notes=True)

    updating = 'Updating 1 of 1: "First Story"'
    assert model.status_bar_said == [
        f"{updating}, checking chapter 2 of 4 for author's notes.",
        f"{updating}, checking chapter 3 of 4 for author's notes.",
        f"{updating}, checking chapter 4 of 4 for author's notes.",
    ]
    assert said_when_the_check_is_summed_up == [f"{updating}, saving."]
    assert not any("checking chapter" in line for line in lines), "none of it in the status pane"


# ── The main window ──────────────────────────────────────────────


@needs_display
class TestTheMainWindow:
    @pytest.fixture
    def window(self, wx_app, monkeypatch):
        from ficary import gui

        frame = gui.MainFrame()
        frame.spoken = []
        monkeypatch.setattr(frame, "_auto_index_download", lambda path: None)
        monkeypatch.setattr(frame, "_announce", frame.spoken.append)
        with frame._log_lock:
            frame._log_queue.clear()
        yield frame
        frame._clip_timer.Stop()
        frame.Destroy()

    def with_the_check_on(self, window, kind="epub", **changes):
        params = download_params(
            window, fmt=kind, llm_strip_notes=True, llm_render_config=ollama_config(),
        )
        return replace(params, strip_notes=True, **changes)

    def test_the_bar_says_which_chapter_is_being_checked_and_then_saving(self, window, tmp_path, cache_root, model):
        with activity.Job("Downloading from Royal Road.") as job:
            window._export_story(
                make_story(3), self.with_the_check_on(window), update_path=tmp_path / "T.epub",
                job=job, doing="Downloading from Royal Road",
            )
            said_afterwards = activity.current()

        assert model.status_bar_said == [
            "Downloading from Royal Road, checking chapter 1 of 3 for author's notes.",
            "Downloading from Royal Road, checking chapter 2 of 3 for author's notes.",
            "Downloading from Royal Road, checking chapter 3 of 3 for author's notes.",
        ]
        assert said_afterwards == "Downloading from Royal Road, saving."

    def test_none_of_it_is_spoken_or_added_to_the_status_log(self, window, tmp_path, cache_root, model):
        with activity.Job("Downloading from Royal Road.") as job:
            window._export_story(
                make_story(3), self.with_the_check_on(window), update_path=tmp_path / "T.epub",
                job=job, doing="Downloading from Royal Road",
            )

        assert window.spoken == []
        assert "checking chapter" not in logged(window)

    def test_the_one_line_in_the_status_log_says_where_to_look(self, window, tmp_path, cache_root, model):
        """Someone reading the log, and not the status bar, saw one line and then nothing for minutes."""
        with activity.Job("Downloading from Royal Road.") as job:
            window._export_story(
                make_story(1), self.with_the_check_on(window), update_path=tmp_path / "T.epub",
                job=job, doing="Downloading from Royal Road",
            )

        assert "  AI A/N check: ollama/llama3.1:8b, one call per chapter. The status bar says which chapter it is on.\n" in logged(window)

    def test_an_audiobooks_check_is_said_and_then_the_sentence_is_its_own_again(self, window, monkeypatch, tmp_path, model):
        said_when_the_reading_starts: list = []

        def read_aloud(**kwargs):
            said_when_the_reading_starts.append(activity.current())
            return tmp_path / "T.m4b"

        monkeypatch.setattr(tts, "_check_ffmpeg", lambda *a, **k: None)
        monkeypatch.setattr(tts, "_generate_audiobook_inner", read_aloud)

        window._export_story(
            audio_story(2), self.with_the_check_on(window, "audio", raw_output_dir=str(tmp_path)),
        )

        making = 'Making the audiobook of "T"'
        assert model.status_bar_said == [
            f"{making}, checking chapter 1 of 2 for author's notes.",
            f"{making}, checking chapter 2 of 2 for author's notes.",
        ]
        assert said_when_the_reading_starts == [f"{making}."]
