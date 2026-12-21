"""The ``--remove-notes`` command line mode: strip author's notes from
already-saved books with the AI, in place.

The AI itself is stubbed (through ``note_strip.remove_notes_from_file``),
so these exercise the CLI's wiring — the no-model guard, one call per
file, the exit code — not the removal, which ``test_note_strip`` covers.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from ficary import cli, note_strip


MODEL_CONFIG = {
    "provider": "anthropic", "model": "claude-sonnet-5-5",
    "api_key": "k", "endpoint": "",
}


def _a_book(tmp_path: Path, name: str = "Book.epub") -> Path:
    p = tmp_path / name
    p.write_text("not really an epub", encoding="utf-8")
    return p


def _with_model(monkeypatch):
    monkeypatch.setattr(
        cli, "_llm_config_from_prefs_and_args", lambda args: dict(MODEL_CONFIG),
    )


def _fake_result(path: Path, summary="AI note check: 2 checked, notes removed from 1."):
    return SimpleNamespace(
        path=path, backup=path.with_name(path.name + ".bak"),
        chapters=2, summary=summary,
    )


def test_remove_notes_errors_without_a_model(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        cli, "_llm_config_from_prefs_and_args",
        lambda args: {"provider": "ollama", "model": ""},
    )
    called = []
    monkeypatch.setattr(note_strip, "remove_notes_from_file", lambda *a, **k: called.append(a))

    with pytest.raises(SystemExit) as exc:
        cli.main(["--remove-notes", str(_a_book(tmp_path))])

    assert exc.value.code == 1
    assert "no AI model is set" in capsys.readouterr().err
    assert called == []  # nothing was touched


def test_remove_notes_runs_once_per_file(tmp_path, monkeypatch, capsys):
    _with_model(monkeypatch)
    seen = []

    def fake(path, *, llm_config, make_backup, note_progress=None):
        seen.append((Path(path), make_backup))
        return _fake_result(Path(path))

    monkeypatch.setattr(note_strip, "remove_notes_from_file", fake)
    a, b = _a_book(tmp_path, "A.epub"), _a_book(tmp_path, "B.html")

    with pytest.raises(SystemExit) as exc:
        cli.main(["--remove-notes", str(a), str(b)])

    assert exc.value.code == 0
    assert seen == [(a, True), (b, True)]
    out = capsys.readouterr().out
    assert "notes removed from 1" in out
    assert "Original kept as A.epub.bak." in out


def test_no_backup_flag_is_passed_through(tmp_path, monkeypatch):
    _with_model(monkeypatch)
    seen = []
    monkeypatch.setattr(
        note_strip, "remove_notes_from_file",
        lambda path, *, llm_config, make_backup, note_progress=None: (
            seen.append(make_backup) or _fake_result(Path(path))
        ),
    )
    with pytest.raises(SystemExit) as exc:
        cli.main(["--remove-notes", str(_a_book(tmp_path)), "--no-backup"])

    assert exc.value.code == 0
    assert seen == [False]


def test_a_failed_file_is_reported_and_exits_nonzero(tmp_path, monkeypatch, capsys):
    _with_model(monkeypatch)
    good = _a_book(tmp_path, "Good.epub")
    bad = _a_book(tmp_path, "Bad.epub")

    def fake(path, *, llm_config, make_backup, note_progress=None):
        if Path(path).name == "Bad.epub":
            raise note_strip.NoteRemovalError("The AI did not answer.")
        return _fake_result(Path(path))

    monkeypatch.setattr(note_strip, "remove_notes_from_file", fake)

    with pytest.raises(SystemExit) as exc:
        cli.main(["--remove-notes", str(good), str(bad)])

    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "The AI did not answer." in err


def test_a_missing_file_is_reported(tmp_path, monkeypatch, capsys):
    _with_model(monkeypatch)
    monkeypatch.setattr(
        note_strip, "remove_notes_from_file",
        lambda *a, **k: pytest.fail("should not be called for a missing file"),
    )
    with pytest.raises(SystemExit) as exc:
        cli.main(["--remove-notes", str(tmp_path / "nope.epub")])

    assert exc.value.code == 1
    assert "is not a file" in capsys.readouterr().err
