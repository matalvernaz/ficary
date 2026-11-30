"""Stop during the AI author's-note check stops the download.

The check asks a model about one chapter at a time while a book is
being saved, which for a long book is minutes, on the user's key.
Stop ended a download between chapters while they arrived, but once
every chapter was in, the check went on to the last chapter and the
book was saved whatever was pressed. Asked for 2026-11-30: Stop there
does what it does while chapters arrive. The book is not written, so
an update leaves the old file as it was, and the chapters and the
model's answers so far are kept, so trying again carries on without
paying for those answers twice.

Stop is asked before each chapter is put to the check and once after
the last. A book saved without the check is quick, and Stop is not
asked about it.
"""

from __future__ import annotations

import inspect
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from ficary import activity, attribution, cli, exporters

from .test_llm_note_check_failures import (  # noqa: F401  (cache_root is a fixture)
    all_false_reply,
    cache_root,
    cached_entries,
    make_story,
    ollama_config,
)
from .test_where_the_ai_note_check_has_got_to import LongChapterSite
from .test_which_story_is_updating import (
    download_params,
    logged,
    needs_display,
    plug_in,
    stories,
    update,
)


@pytest.fixture(autouse=True)
def no_sentences_left_over():
    activity.reset()
    yield
    activity.reset()


@pytest.fixture
def model(monkeypatch):
    """Stands in for the model, which says no paragraph is a note.
    ``stop_on_call`` is the call (1 for the first) during which Stop is
    pressed, by running ``press_stop``."""
    asked = SimpleNamespace(calls=0, stop_on_call=None, press_stop=lambda: None, stopped=False)

    def answer(**request):
        asked.calls += 1
        if asked.calls == asked.stop_on_call:
            asked.stopped = True
            asked.press_stop()
        return all_false_reply()

    monkeypatch.setattr(attribution, "_llm_call", answer)
    return asked


# ── Every kind of book ───────────────────────────────────────────


@pytest.mark.parametrize("kind", sorted(exporters.EXPORTERS))
class TestEveryKindOfBook:
    def write(self, kind, story, folder, model, **options):
        return exporters.EXPORTERS[kind](
            story, output_dir=str(folder), strip_notes=True,
            llm_config=ollama_config(), should_stop=lambda: model.stopped,
            **options,
        )

    def test_stop_during_a_chapters_check_writes_nothing_and_asks_no_more(self, kind, tmp_path, cache_root, model):
        model.stop_on_call = 1

        with pytest.raises(exporters.ExportStopped) as stopped:
            self.write(kind, make_story(3), tmp_path, model)

        assert model.calls == 1, "chapters 2 and 3 were not put to the model"
        assert list(tmp_path.iterdir()) == [cache_root] or not any(path.is_file() for path in tmp_path.iterdir())
        assert "before chapter 2 of 3" in str(stopped.value)
        assert "Nothing was saved" in str(stopped.value)

    def test_the_answers_given_before_stop_are_kept(self, kind, tmp_path, cache_root, model):
        model.stop_on_call = 2

        with pytest.raises(exporters.ExportStopped):
            self.write(kind, make_story(3), tmp_path, model)

        assert len(cached_entries(cache_root)) == 2

    def test_stop_during_the_last_chapters_check_still_writes_nothing(self, kind, tmp_path, cache_root, model):
        model.stop_on_call = 3

        with pytest.raises(exporters.ExportStopped) as stopped:
            self.write(kind, make_story(3), tmp_path, model)

        assert model.calls == 3
        assert not any(path.is_file() for path in tmp_path.iterdir())
        assert "after its last chapter" in str(stopped.value)

    def test_an_update_stopped_leaves_the_old_book_as_it_was(self, kind, tmp_path, cache_root, model):
        old_book = tmp_path / f"The Book.{kind}"
        old_book.write_bytes(b"the book before the update")
        model.stop_on_call = 1

        with pytest.raises(exporters.ExportStopped):
            self.write(kind, make_story(3), tmp_path, model, output_path=old_book)

        assert old_book.read_bytes() == b"the book before the update"

    def test_without_stop_the_book_is_written_as_before(self, kind, tmp_path, cache_root, model):
        path = self.write(kind, make_story(3), tmp_path, model)

        assert Path(path).is_file()
        assert model.calls == 3

    def test_a_book_saved_without_the_check_is_not_stopped(self, kind, tmp_path):
        """Quick to write, and Stop is not asked about it."""
        asked: list = []

        path = exporters.EXPORTERS[kind](
            make_story(3), output_dir=str(tmp_path), strip_notes=True, llm_config=None,
            should_stop=lambda: asked.append(True) or True,
        )

        assert Path(path).is_file()
        assert asked == []

    def test_it_is_taken_by_name_and_done_without(self, kind):
        stop = inspect.signature(exporters.EXPORTERS[kind]).parameters["should_stop"]

        assert stop.kind is inspect.Parameter.KEYWORD_ONLY
        assert stop.default is None


# ── A library update ─────────────────────────────────────────────


def test_an_update_stopped_during_the_check_leaves_its_file_and_says_so(tmp_path, monkeypatch, cache_root, model):
    """The update's Cancel button, and the main window's Stop while an
    update runs, both set the update's cancel event."""
    def the_old_book(path):
        chapter = make_story(1).chapters[0]
        chapter.from_existing_file = True
        return [chapter]

    cancel = threading.Event()
    model.stop_on_call = 1
    model.press_stop = cancel.set
    monkeypatch.setattr(cli, "read_chapters", the_old_book)
    monkeypatch.setattr(cli, "_merge_chapter_lists", lambda old, new: (list(old) + list(new), 0))
    monkeypatch.setattr(cli, "_llm_strip_notes_config", lambda args: ollama_config())
    site = LongChapterSite(chapters=4)
    plug_in(monkeypatch, site)
    queue = stories(tmp_path, "First Story")

    lines = update(queue, site, cancel=cancel, strip_notes=True)

    assert model.calls == 1, "chapters 3 and 4 were not put to the model"
    assert Path(queue[0]["path"]).read_bytes() == b"the book before the update"
    assert any('Stopped part-way through "First Story"; its file was not changed.' in line for line in lines), lines


# ── The main window ──────────────────────────────────────────────


@needs_display
class TestTheMainWindow:
    @pytest.fixture
    def window(self, wx_app, monkeypatch):
        from ficary import gui

        frame = gui.MainFrame()
        monkeypatch.setattr(frame, "_auto_index_download", lambda path: None)
        with frame._log_lock:
            frame._log_queue.clear()
        yield frame
        frame._clip_timer.Stop()
        frame.Destroy()

    def test_stop_during_the_check_stops_the_download_and_writes_nothing(self, window, tmp_path, cache_root, model):
        from dataclasses import replace

        from ficary.download_queue import DownloadCancelled

        old_book = tmp_path / "T.epub"
        old_book.write_bytes(b"the book before the update")
        params = replace(
            download_params(window, llm_strip_notes=True, llm_render_config=ollama_config()),
            strip_notes=True,
        )

        def press_stop():
            window._stop_generation += 1

        model.stop_on_call = 1
        model.press_stop = press_stop

        with activity.Job("Downloading from Royal Road.") as job:
            with pytest.raises(DownloadCancelled):
                window._export_story(
                    make_story(3), params, update_path=old_book,
                    job=job, doing="Downloading from Royal Road",
                )

        assert model.calls == 1
        assert old_book.read_bytes() == b"the book before the update"
        assert "Stopped during the AI check for author's notes, before chapter 2 of 3." in logged(window)

    def test_without_stop_the_window_saves_as_before(self, window, tmp_path, cache_root, model):
        from dataclasses import replace

        params = replace(
            download_params(window, llm_strip_notes=True, llm_render_config=ollama_config()),
            strip_notes=True,
        )

        with activity.Job("Downloading from Royal Road.") as job:
            path = window._export_story(
                make_story(2), params, update_path=tmp_path / "T.epub",
                job=job, doing="Downloading from Royal Road",
            )

        assert Path(path).is_file()
        assert model.calls == 2
