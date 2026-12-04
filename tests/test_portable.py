"""Tests for the portable-build path resolver."""
from __future__ import annotations

from pathlib import Path
from unittest import mock

import pytest

from ficary import portable


@pytest.fixture(autouse=True)
def reset_cache():
    """portable_root() caches on first call — clear between tests so
    each test sees a fresh resolution. setup_env() changes the
    environment itself, so the environment is put back afterwards too."""
    import os

    saved = dict(os.environ)
    for name in portable.HOME_BOOKKEEPING_VARIABLES:
        os.environ.pop(name, None)
    portable._cached_root = None
    portable._env_set = False
    yield
    portable._cached_root = None
    portable._env_set = False
    os.environ.clear()
    os.environ.update(saved)


def test_not_frozen_uses_home_dotdir(monkeypatch, tmp_path):
    monkeypatch.setattr(portable, "is_frozen", lambda: False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    root = portable.portable_root()
    assert root == tmp_path / ".ficary"
    assert root.exists()


def test_frozen_writable_exe_dir_wins(monkeypatch, tmp_path):
    exe_dir = tmp_path / "ficary"
    exe_dir.mkdir()
    monkeypatch.setattr(portable, "is_frozen", lambda: True)
    monkeypatch.setattr(portable, "_exe_dir", lambda: exe_dir)
    root = portable.portable_root()
    assert root == exe_dir


def test_frozen_system_protected_exe_falls_back(monkeypatch, tmp_path):
    """If the exe dir is inside a Windows system-protected root (e.g.
    Program Files), fall back to %LOCALAPPDATA% so the app can still
    save settings."""
    fake_exe_dir = tmp_path / "program-files" / "ficary"
    fallback = tmp_path / "local-appdata" / "ficary"

    monkeypatch.setattr(portable, "is_frozen", lambda: True)
    monkeypatch.setattr(portable, "_exe_dir", lambda: fake_exe_dir)
    monkeypatch.setattr(
        portable, "_is_system_protected",
        lambda p: p == fake_exe_dir,
    )
    monkeypatch.setattr(portable, "_fallback_root", lambda: fallback)

    root = portable.portable_root()
    assert root == fallback
    assert fallback.exists()


def test_frozen_ordinary_location_never_falls_back(monkeypatch, tmp_path):
    """Regression: a portable install in Downloads/Desktop/Tools must
    always use the exe dir, even if a write probe would transiently
    fail (AV scan, OneDrive sync, post-update handle residue). Silent
    fallback created a ghost %LOCALAPPDATA%\\ficary\\ folder next to
    the real install — we no longer probe, we check the path."""
    exe_dir = tmp_path / "Downloads" / "ficary"
    exe_dir.mkdir(parents=True)
    fallback = tmp_path / "local-appdata" / "ficary"

    monkeypatch.setattr(portable, "is_frozen", lambda: True)
    monkeypatch.setattr(portable, "_exe_dir", lambda: exe_dir)
    monkeypatch.setattr(portable, "_fallback_root", lambda: fallback)

    root = portable.portable_root()
    assert root == exe_dir
    assert not fallback.exists()


def test_subpaths_rooted_at_portable_root(monkeypatch, tmp_path):
    monkeypatch.setattr(portable, "is_frozen", lambda: True)
    monkeypatch.setattr(portable, "_exe_dir", lambda: tmp_path)
    assert portable.settings_file() == tmp_path / "settings.ini"
    assert portable.cache_dir() == tmp_path / "cache"
    assert portable.neural_dir() == tmp_path / "neural"
    assert portable.booknlp_home() == tmp_path


def test_setup_env_redirects_home_when_frozen(monkeypatch, tmp_path):
    monkeypatch.setattr(portable, "is_frozen", lambda: True)
    monkeypatch.setattr(portable, "_exe_dir", lambda: tmp_path)
    monkeypatch.setenv("HOME", "/original-home")
    monkeypatch.setenv("USERPROFILE", r"C:\Users\Original")
    monkeypatch.setattr(portable.sys, "platform", "win32")

    portable.setup_env()

    import os
    assert os.environ["HOME"] == str(tmp_path)
    # USERPROFILE is only overridden on Windows (to make
    # os.path.expanduser("~") resolve to the portable root for
    # libraries like BookNLP that hardcode "~/booknlp_models").
    assert os.environ["USERPROFILE"] == str(tmp_path)


def test_setup_env_keeps_the_home_it_moved_for_programs_that_need_it(monkeypatch, tmp_path):
    """Claude Code keeps its sign-in in the person's home folder; started
    with the portable folder as home it said "Not logged in" (Matt,
    2026-12-04)."""
    monkeypatch.setattr(portable, "is_frozen", lambda: True)
    monkeypatch.setattr(portable, "_exe_dir", lambda: tmp_path)
    monkeypatch.setattr(portable.sys, "platform", "win32")
    monkeypatch.setenv("HOME", "/original-home")
    monkeypatch.setenv("USERPROFILE", r"C:\Users\Original")

    portable.setup_env()

    assert portable.home_variables_for_programs() == {
        "HOME": "/original-home", "USERPROFILE": r"C:\Users\Original",
    }
    assert portable.real_home() == Path(r"C:\Users\Original")


def test_a_home_variable_that_was_not_set_stays_unset(monkeypatch, tmp_path):
    monkeypatch.setattr(portable, "is_frozen", lambda: True)
    monkeypatch.setattr(portable, "_exe_dir", lambda: tmp_path)
    monkeypatch.setattr(portable.sys, "platform", "win32")
    monkeypatch.delenv("HOME", raising=False)
    monkeypatch.setenv("USERPROFILE", r"C:\Users\Original")

    portable.setup_env()

    assert portable.home_variables_for_programs() == {
        "HOME": None, "USERPROFILE": r"C:\Users\Original",
    }


def test_a_ficary_started_by_this_one_keeps_what_this_one_kept(monkeypatch, tmp_path):
    """The updater starts the new version with the old one's environment,
    home already moved: the moved values must not pass for the real ones."""
    import os

    monkeypatch.setattr(portable, "is_frozen", lambda: True)
    monkeypatch.setattr(portable, "_exe_dir", lambda: tmp_path)
    monkeypatch.setattr(portable.sys, "platform", "win32")
    monkeypatch.setenv("HOME", "/original-home")
    monkeypatch.setenv("USERPROFILE", r"C:\Users\Original")
    portable.setup_env()
    started_with = dict(os.environ)

    portable._env_set = False
    os.environ.clear()
    os.environ.update(started_with)
    portable.setup_env()

    assert os.environ["USERPROFILE"] == str(tmp_path)
    assert portable.home_variables_for_programs()["USERPROFILE"] == r"C:\Users\Original"


def test_a_home_an_older_ficary_moved_is_asked_of_the_system(monkeypatch, tmp_path):
    """Started by a version from before the home was kept, Ficary finds
    its own folder as home, and nothing kept to say what it was."""
    monkeypatch.setattr(portable, "is_frozen", lambda: True)
    monkeypatch.setattr(portable, "_exe_dir", lambda: tmp_path)
    monkeypatch.setattr(portable.sys, "platform", "win32")
    monkeypatch.setattr(portable, "_home_from_the_system", lambda: r"C:\Users\Real")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))

    portable.setup_env()

    assert portable.home_variables_for_programs() == {
        "HOME": None, "USERPROFILE": r"C:\Users\Real",
    }


def test_nothing_is_put_back_when_nothing_was_moved(monkeypatch, tmp_path):
    monkeypatch.setattr(portable, "is_frozen", lambda: False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    portable.setup_env()
    assert portable.home_variables_for_programs() == {}
    assert portable.real_home() == tmp_path


@pytest.mark.skipif(portable.sys.platform != "win32", reason="Windows' known folders")
def test_windows_says_where_the_profile_folder_is():
    import os

    assert os.path.normcase(portable._windows_profile_folder()) == os.path.normcase(
        os.path.expanduser("~")
    )


def test_setup_env_leaves_home_alone_when_not_frozen(monkeypatch, tmp_path):
    """Pip-installed / dev users' HOME must not be rewritten."""
    monkeypatch.setattr(portable, "is_frozen", lambda: False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    portable.setup_env()
    import os
    # The env var is left exactly as the user had it — we didn't touch it.
    assert os.environ["HOME"] == str(tmp_path)


def test_setup_env_creates_standard_subdirs(monkeypatch, tmp_path):
    monkeypatch.setattr(portable, "is_frozen", lambda: True)
    monkeypatch.setattr(portable, "_exe_dir", lambda: tmp_path)
    portable.setup_env()
    for sub in ("cache", "neural"):
        assert (tmp_path / sub).is_dir()
    # booknlp_models is intentionally NOT pre-created — BookNLP makes
    # it on first download so users who never run neural attribution
    # don't end up with a mystery empty folder.
    assert not (tmp_path / "booknlp_models").exists()


def test_setup_env_is_idempotent(monkeypatch, tmp_path):
    """Repeated calls must not repeatedly mutate the environment — the
    module is imported from multiple places indirectly."""
    monkeypatch.setattr(portable, "is_frozen", lambda: True)
    monkeypatch.setattr(portable, "_exe_dir", lambda: tmp_path)
    portable.setup_env()
    portable.setup_env()  # second call is a no-op
    # _env_set flag is the proof we short-circuit
    assert portable._env_set is True
