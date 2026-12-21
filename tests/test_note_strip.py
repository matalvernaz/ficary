"""Removing author's notes from a book already saved in the library.

These drive :func:`ficary.note_strip.remove_notes_from_file` end to end
with the AI call stubbed out, so no network round-trip happens: a saved
EPUB (or HTML) is read back, its flagged note dropped, and the file
written again in place with the original kept beside it as a ``.bak``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from ficary import attribution, exporters, note_strip
from ficary.models import Chapter, Story
from ficary.note_strip import NoteRemovalError, remove_notes_from_file


# ── Helpers ───────────────────────────────────────────────────────


# Deliberately carries no "A/N:" label, so the cheap built-in pass leaves
# it and the AI is what has to catch it — the whole point of the feature.
NOTE_TEXT = "So that's chapter one, hope you all enjoyed it, drop a review and I'll see you next week!"


def _story_with_a_note() -> Story:
    """A one-chapter story whose first paragraph is an author's note and
    whose rest is plain story, big enough to pass the AI pass's
    four-paragraph floor."""
    paragraphs = [
        NOTE_TEXT,
        "Ring the bell, said the smith, and the mountain answered.",
        "She turned the ring over, reading the words cut inside it.",
        "They walked on until the road forked at the broken tower.",
        "Night came down, and with it the first of the cold rain.",
        "In the morning the valley was gone, and the sea in its place.",
    ]
    html = "".join(f"<p>{p}</p>" for p in paragraphs)
    return Story(
        id=0, title="Ring Maker", author="A Smith",
        summary="A ring, a road.", url="https://www.fanfiction.net/s/999001",
        chapters=[Chapter(number=1, title="One", html=html)],
        metadata={"status": "Complete", "rating": "T", "updated": "2020-01-15"},
    )


def _saved_epub(tmp_path: Path) -> Path:
    """Write the story out as an EPUB with its note still in it (no
    stripping), the way a download that never removed notes would."""
    return Path(exporters.export_epub(_story_with_a_note(), str(tmp_path)))


def _llm_config() -> dict:
    return {"provider": "ollama", "model": "llama3.1:8b", "api_key": "", "endpoint": ""}


def _stub_the_ai(monkeypatch, tmp_path, *, flag_first=True):
    """Stub the model so it flags the first paragraph (the note) and the
    connection probe so it passes, and point the per-story cache at a
    throwaway folder. Returns the list the stub records calls in."""
    cache_root = tmp_path / "llm_an"

    def fake_cache_path(site_name, story_id):
        cache_root.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", str(story_id))
        return cache_root / f"{site_name}_{safe}.json"

    monkeypatch.setattr(exporters, "_llm_an_cache_path", fake_cache_path)

    calls: list[dict] = []

    def fake_call(*, provider, model, system_prompt, user_prompt, **_kw):
        calls.append({"model": model, "user_prompt": user_prompt})
        # Count the numbered paragraphs the prompt listed; answer true for
        # the first only, false for the rest.
        count = len(re.findall(r"^\s*\d+[.):]", user_prompt, re.MULTILINE)) or 6
        answer = {str(i): (i == 1 and flag_first) for i in range(1, count + 1)}
        return json.dumps(answer)

    monkeypatch.setattr(attribution, "_llm_call", fake_call)
    monkeypatch.setattr(
        attribution, "probe_llm_endpoint",
        lambda **_kw: attribution.LLMProbeResult(ok=True, detail=""),
    )
    return calls


def _text_of(path: Path) -> str:
    from ficary.updater import read_chapters

    return "\n".join(ch.html for ch in read_chapters(path))


# ── The thing works ───────────────────────────────────────────────


def test_removes_the_note_and_keeps_the_story(monkeypatch, tmp_path):
    _stub_the_ai(monkeypatch, tmp_path)
    epub = _saved_epub(tmp_path)
    assert NOTE_TEXT in _text_of(epub)  # the note is there to start with

    result = remove_notes_from_file(epub, llm_config=_llm_config())

    cleaned = _text_of(epub)
    assert NOTE_TEXT not in cleaned
    assert "the mountain answered" in cleaned  # the story stayed
    assert result.chapters == 1
    assert result.path == epub


def test_the_backup_is_the_untouched_original(monkeypatch, tmp_path):
    _stub_the_ai(monkeypatch, tmp_path)
    epub = _saved_epub(tmp_path)
    original_bytes = epub.read_bytes()  # the book as it was, note and all

    result = remove_notes_from_file(epub, llm_config=_llm_config())

    assert result.backup == epub.with_name(epub.name + ".bak")
    assert result.backup.exists()
    assert result.backup.read_bytes() == original_bytes  # byte-for-byte the original
    assert epub.read_bytes() != original_bytes  # the book itself did change


def test_a_second_run_does_not_clobber_the_first_backup(monkeypatch, tmp_path):
    _stub_the_ai(monkeypatch, tmp_path)
    epub = _saved_epub(tmp_path)
    original_bytes = epub.read_bytes()

    first = remove_notes_from_file(epub, llm_config=_llm_config())
    # The book now has no note; a second run's backup would be this
    # stripped copy if it clobbered the first.
    remove_notes_from_file(epub, llm_config=_llm_config())

    assert first.backup.read_bytes() == original_bytes


def test_no_backup_when_make_backup_is_off(monkeypatch, tmp_path):
    _stub_the_ai(monkeypatch, tmp_path)
    epub = _saved_epub(tmp_path)

    result = remove_notes_from_file(epub, llm_config=_llm_config(), make_backup=False)

    assert result.backup is None
    assert not epub.with_name(epub.name + ".bak").exists()
    assert NOTE_TEXT not in _text_of(epub)


def test_the_updated_date_survives_the_rewrite(monkeypatch, tmp_path):
    from ficary.updater import extract_metadata

    _stub_the_ai(monkeypatch, tmp_path)
    epub = _saved_epub(tmp_path)
    assert extract_metadata(epub).updated == "2020-01-15"

    remove_notes_from_file(epub, llm_config=_llm_config())

    # The library's abandoned check reads this back out of the file; a
    # re-render that dropped it would make the story look undated.
    assert extract_metadata(epub).updated == "2020-01-15"


def test_an_html_file_with_a_htm_name_is_rewritten_in_place(monkeypatch, tmp_path):
    _stub_the_ai(monkeypatch, tmp_path)
    html = Path(exporters.export_html(_story_with_a_note(), str(tmp_path)))
    htm = html.with_suffix(".htm")
    html.rename(htm)

    result = remove_notes_from_file(htm, llm_config=_llm_config())

    assert result.path == htm
    assert htm.exists()
    assert not htm.with_suffix(".html").exists()  # no stray .html beside it
    assert NOTE_TEXT not in htm.read_text(encoding="utf-8")


def test_the_result_carries_the_ai_note_check_summary(monkeypatch, tmp_path):
    _stub_the_ai(monkeypatch, tmp_path)
    epub = _saved_epub(tmp_path)

    result = remove_notes_from_file(epub, llm_config=_llm_config())

    assert result.summary is not None
    assert "AI note check" in result.summary


# ── Refusals leave the book untouched ─────────────────────────────


def test_no_model_configured_raises_and_changes_nothing(monkeypatch, tmp_path):
    _stub_the_ai(monkeypatch, tmp_path)
    epub = _saved_epub(tmp_path)
    before = epub.read_bytes()

    with pytest.raises(NoteRemovalError):
        remove_notes_from_file(epub, llm_config={"provider": "ollama", "model": ""})

    assert epub.read_bytes() == before
    assert not epub.with_name(epub.name + ".bak").exists()


def test_the_ai_being_unreachable_leaves_the_book_as_it_was(monkeypatch, tmp_path):
    _stub_the_ai(monkeypatch, tmp_path)
    monkeypatch.setattr(
        attribution, "probe_llm_endpoint",
        lambda **_kw: attribution.LLMProbeResult(ok=False, detail="Ollama is off."),
    )
    epub = _saved_epub(tmp_path)
    before = epub.read_bytes()

    with pytest.raises(NoteRemovalError, match="Ollama is off"):
        remove_notes_from_file(epub, llm_config=_llm_config())

    assert epub.read_bytes() == before
    assert not epub.with_name(epub.name + ".bak").exists()


def test_plain_text_cannot_have_notes_removed_this_way(monkeypatch, tmp_path):
    from ficary.updater import ChaptersNotReadableError

    _stub_the_ai(monkeypatch, tmp_path)
    txt = tmp_path / "story.txt"
    txt.write_text("Title: X\n\nsome text\n", encoding="utf-8")

    with pytest.raises(ChaptersNotReadableError):
        remove_notes_from_file(txt, llm_config=_llm_config())

    assert not note_strip.supported(txt)


def test_supported_formats(tmp_path):
    assert note_strip.supported(tmp_path / "a.epub")
    assert note_strip.supported(tmp_path / "a.html")
    assert note_strip.supported(tmp_path / "a.HTM")
    assert not note_strip.supported(tmp_path / "a.txt")
    assert not note_strip.supported(tmp_path / "a.pdf")


# ── The saved-file loader recovers the story id and metadata ──────


def test_the_loader_recovers_the_site_story_id(tmp_path):
    from ficary.file_story import load_story_from_file

    epub = _saved_epub(tmp_path)
    story = load_story_from_file(epub)
    # fanfiction.net/s/999001 — the id a download would file the cache
    # under, so a second pass costs no tokens.
    assert str(story.id) == "999001"
    assert story.metadata.get("updated") == "2020-01-15"
    assert story.metadata.get("status") == "Complete"
