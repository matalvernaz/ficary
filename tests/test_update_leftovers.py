"""Clearing out what an in-app update leaves behind.

Why this file exists: the Windows updater writes the new version's files over the old ones and deletes none, so a copy updated from 2.21.1 to 2.21.2 kept 65 MB of 2.21.1 that 2.21.2 no longer has. Each download now lists the files it puts in the program's own _internal folder, and carries a list of what every release before the lists had there. Once the next start has checked an update against its manifest, a file in _internal is deleted only when an earlier release's list names it and the new version's does not. This file holds the sweep to that: a file nobody's list names stays, wherever it is (a library someone chose inside _internal included), nothing beside ficary.exe (settings, the chapter cache, the add-ons, voices) is touched, a manifest that names too little cannot make the new version's own files look left over, a name that differs only in case is the same file, as on Windows, and no link is followed out of the folder. It also holds the build to writing the list as the last thing before the zip is made.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

import ficary
from ficary import self_update as su

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "build-windows.yml"
EARLIER_RELEASES_IN_THE_REPO = REPO_ROOT / "tools" / "program-files-before-lists.txt"
LIST_STEP = "List the program's own files"
ZIP_STEP = "Create portable zip"

VERSION = "2.0.0"
LISTS = "_internal/ficary-program-files"
OWN_LIST = f"{LISTS}/{VERSION}.txt"
EARLIER_LIST = f"{LISTS}/earlier-releases.txt"

# What the new version's build put in its folder, before its list was written.
NEW_BUILD = {
    "ficary.exe": b"exe 2",
    "ZipExtractor.exe": b"helper",
    "_internal/base_library.zip": b"standard library 2",
    "_internal/python312.dll": b"python",
    "_internal/wx/_core.pyd": b"wx core 2",
    "_internal/certifi/cacert.pem": b"certificates",
    "_internal/VCRUNTIME140.dll": b"runtime 2",
}

# What an earlier release had in _internal that the new version does not.
LEFT_BY_AN_EARLIER_RELEASE = {
    "_internal/numpy/_core/_multiarray_umath.pyd": b"numpy " * 1000,
    "_internal/numpy/linalg/_umath_linalg.pyd": b"numpy linalg",
    "_internal/wx/locale/de/LC_MESSAGES/wxstd.mo": b"German",
    "_internal/wx/_html.pyd": b"wx html",
    "_internal/MSVCP140.dll": b"runtime",
    "_internal/numpy-1.26.4.dist-info/METADATA": b"Name: numpy",
}

# The list of what releases before the lists had in _internal: the leftovers above, the files the new version shares with them, and files of releases this copy never had.
EARLIER_RELEASES = sorted(
    list(LEFT_BY_AN_EARLIER_RELEASE)
    + ["_internal/base_library.zip", "_internal/python312.dll", "_internal/wx/_core.pyd", "_internal/VCRUNTIME140.dll"]
    + ["_internal/python311.dll", "_internal/pandas/__init__.pyc"]
)

# Everything beside ficary.exe that is not the program: never touched, in a list or not.
USER_DATA = {
    "settings.ini": b"[ficary]",
    "cache/ao3/12345/chapter-1.html": b"<p>a chapter</p>",
    "neural/deps/torch/__init__.py": b"",
    "neural/py/python312.zip": b"PK",
    "booknlp_models/entities.model": b"weights",
    "piper_bin/piper.exe": b"voice",
    "update-journal.json": b"{}",
    "a file the user put here.txt": b"mine",
}

# What a person put inside _internal, which no release had: a library chosen there, and a note in a folder of leftovers.
STORY = "_internal/My stories/Fandom/a story.epub"
THEIRS_IN_INTERNAL = {
    STORY: b"a story",
    "_internal/numpy/a note of mine.txt": b"mine",
}


def put(folder, files):
    for name, data in files.items():
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def files_in(folder):
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file() or path.is_symlink())


def contents_of(folder):
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def manifest_of(files):
    return {name: {"size": len(data), "sha256": su.hashlib.sha256(data).hexdigest()} for name, data in files.items()}


def lines_of(text):
    return "".join(line + "\n" for line in text)


@pytest.fixture
def earlier_releases(tmp_path):
    """The list of what releases before the lists had, as the repo keeps it: a note at the top, then the names."""
    path = tmp_path / "program-files-before-lists.txt"
    path.write_text("# What every release before the lists had in _internal.\n" + lines_of(EARLIER_RELEASES), encoding="utf-8")
    return path


@pytest.fixture
def new_build(tmp_path, earlier_releases):
    """The new version as its build leaves it, its list written last, as build-windows.yml does: every file, by name."""
    build = tmp_path / "build"
    put(build, NEW_BUILD)
    su.write_program_file_list(build, VERSION, earlier_releases)
    return contents_of(build)


@pytest.fixture
def updated_copy(tmp_path, new_build):
    """A copy of an earlier release updated in place: the new version over the old one's files, the person's things beside it and in _internal."""
    install = tmp_path / "ficary"
    put(install, LEFT_BY_AN_EARLIER_RELEASE)
    put(install, {"_internal/python312.dll": b"python old", "_internal/wx/_core.pyd": b"wx core 1"})
    put(install, new_build)
    put(install, USER_DATA)
    put(install, THEIRS_IN_INTERNAL)
    return install


def sweep(install, files, version=VERSION):
    su._sweep_leftovers(install, manifest_of(files), version)


FOLDER_LINKS = ["symlink", "junction"]


def link_folder(kind, link, target):
    """Make link a way into target: a symbolic link, or a junction, which anyone on Windows may make, symbolic links or not."""
    if kind == "junction":
        if sys.platform != "win32":
            pytest.skip("junctions are Windows' own")
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
        return
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("this system does not allow symbolic links")


def old_list(install, version, names, names_itself=True):
    """A list as an older version would have left it in the lists folder: named for its version, naming itself, then the names given."""
    own_name = f"{LISTS}/{version}.txt"
    path = install / own_name
    path.write_text(lines_of(([own_name] if names_itself else []) + list(names)), encoding="utf-8")
    return path


class TestTheList:
    def test_names_every_file_the_build_put_in_internal_and_nothing_else(self, new_build):
        listed = new_build[OWN_LIST].decode("utf-8").splitlines()
        assert listed == sorted(name for name in new_build if name.startswith("_internal/"))

    def test_names_itself_and_the_earlier_releases_list(self, new_build):
        listed = new_build[OWN_LIST].decode("utf-8").splitlines()
        assert OWN_LIST in listed
        assert f"{LISTS}/earlier-releases.txt" in listed

    def test_carries_the_earlier_releases_list_as_the_repo_has_it(self, new_build, earlier_releases):
        assert new_build[f"{LISTS}/earlier-releases.txt"] == earlier_releases.read_bytes()

    def test_a_folder_without_internal_is_refused(self, tmp_path, earlier_releases):
        put(tmp_path / "not a build", {"ficary.exe": b"exe"})
        with pytest.raises(RuntimeError):
            su.write_program_file_list(tmp_path / "not a build", VERSION, earlier_releases)


class TestTheSweep:
    def test_what_an_earlier_release_left_goes(self, updated_copy, new_build):
        sweep(updated_copy, new_build)
        assert files_in(updated_copy) == sorted(set(new_build) | set(USER_DATA) | set(THEIRS_IN_INTERNAL))

    def test_the_new_version_and_the_persons_things_stay_as_they_were(self, updated_copy, new_build):
        sweep(updated_copy, new_build)
        for name, data in {**new_build, **USER_DATA, **THEIRS_IN_INTERNAL}.items():
            assert (updated_copy / name).read_bytes() == data, name

    def test_a_file_no_release_had_stays_even_among_leftovers(self, updated_copy, new_build):
        """A library chosen inside _internal, or a note in a folder of leftovers: no list names them."""
        sweep(updated_copy, new_build)
        assert (updated_copy / "_internal" / "My stories" / "Fandom" / "a story.epub").read_bytes() == b"a story"
        assert (updated_copy / "_internal" / "numpy" / "a note of mine.txt").read_bytes() == b"mine"
        assert not (updated_copy / "_internal" / "numpy" / "_core").exists()

    def test_folders_the_sweep_emptied_go_too(self, updated_copy, new_build):
        sweep(updated_copy, new_build)
        assert not (updated_copy / "_internal" / "numpy" / "linalg").exists()
        assert not (updated_copy / "_internal" / "wx" / "locale").exists()
        assert (updated_copy / "_internal" / "wx").is_dir(), "it still holds a file of the new version"
        assert (updated_copy / "_internal").is_dir()

    def test_an_empty_folder_it_did_not_empty_stays(self, updated_copy, new_build):
        (updated_copy / "_internal" / "an empty folder").mkdir()
        sweep(updated_copy, new_build)
        assert (updated_copy / "_internal" / "an empty folder").is_dir()

    def test_this_versions_files_stay_in_whatever_case_windows_kept(self, updated_copy, new_build):
        """Windows keeps the old name's case when the update writes over a file, so the lists and the folder can disagree in case alone."""
        (updated_copy / "_internal" / "python312.dll").rename(updated_copy / "_internal" / "PYTHON312.DLL")
        (updated_copy / "_internal" / "wx").rename(updated_copy / "_internal" / "WX")
        sweep(updated_copy, new_build)
        assert (updated_copy / "_internal" / "PYTHON312.DLL").read_bytes() == b"python"
        assert (updated_copy / "_internal" / "WX" / "_core.pyd").read_bytes() == b"wx core 2"

    def test_a_leftover_goes_only_under_the_name_a_list_gives_it(self, updated_copy, new_build):
        """The lists say wx/_html.pyd, the folder has WX/_html.pyd: on Windows the same file, but it is left rather than guessed at. No file has changed case across the releases so far."""
        (updated_copy / "_internal" / "wx").rename(updated_copy / "_internal" / "WX")
        sweep(updated_copy, new_build)
        assert (updated_copy / "_internal" / "WX" / "_html.pyd").read_bytes() == b"wx html"

    def test_in_a_folder_that_tells_case_apart_another_case_is_another_file(self, updated_copy, new_build):
        """Windows can set a folder to tell case apart (WSL does for the folders it makes): the person's _HTML.pyd beside the leftover _html.pyd is a file of their own. Skipped where the folder cannot hold both."""
        theirs = updated_copy / "_internal" / "wx" / "_HTML.pyd"
        try:
            with theirs.open("xb") as out:
                out.write(b"theirs")
        except FileExistsError:
            pytest.skip("this system's folders take _html.pyd and _HTML.pyd for one file")
        sweep(updated_copy, new_build)
        assert not (updated_copy / "_internal" / "wx" / "_html.pyd").exists()
        assert (updated_copy / "_internal" / "wx" / "_HTML.pyd").read_bytes() == b"theirs"

    def test_a_file_an_earlier_list_names_in_another_case_is_still_the_new_versions(self, updated_copy, new_build):
        """An earlier release had python312.dll as Python312.dll, and Windows kept that name when the new version wrote over it."""
        old_list(updated_copy, "1.0.0", ["_internal/Python312.dll"])
        (updated_copy / "_internal" / "python312.dll").rename(updated_copy / "_internal" / "Python312.dll")
        sweep(updated_copy, new_build)
        assert (updated_copy / "_internal" / "Python312.dll").read_bytes() == b"python"

    def test_a_name_windows_tells_apart_from_a_listed_one_is_another_file(self, updated_copy, new_build):
        """Windows compares names without case, but does not turn one letter into others: "libﬃ-8.dll" (a ligature) is not "libffi-8.dll", "straße.dll" is not "strasse.dll", and a Kelvin sign is not a K. str.casefold would make each pair one name."""
        old_list(updated_copy, "1.0.0", ["_internal/libffi-8.dll", "_internal/strasse.dll", "_internal/kernel.dll"])
        theirs = {"_internal/libﬃ-8.dll": b"one", "_internal/straße.dll": b"two", "_internal/\u212aernel.dll": b"three"}
        put(updated_copy, theirs)
        sweep(updated_copy, new_build)
        for name, data in theirs.items():
            assert (updated_copy / name).read_bytes() == data, name

    def test_a_listed_name_outside_plain_ascii_is_never_deleted(self, updated_copy, new_build):
        """No release has had one. For such a name, telling whether it is this version's file under another case would take more than A to Z in one case, so it is left."""
        old_list(updated_copy, "1.0.0", ["_internal/café/menu.dll"])
        put(updated_copy, {"_internal/café/menu.dll": b"menu"})
        sweep(updated_copy, new_build)
        assert (updated_copy / "_internal" / "café" / "menu.dll").read_bytes() == b"menu"

    def test_a_manifest_that_names_too_little_cannot_make_the_new_files_leftovers(self, updated_copy, new_build):
        """The manifest names the two lists and one file more: the list still says what this version is."""
        sweep(updated_copy, {name: new_build[name] for name in (OWN_LIST, EARLIER_LIST, "_internal/certifi/cacert.pem")})
        assert files_in(updated_copy) == sorted(set(new_build) | set(USER_DATA) | set(THEIRS_IN_INTERNAL))

    def test_a_list_that_names_too_little_cannot_either(self, updated_copy, new_build):
        """The download's manifest names a file its own list left out: the file is the new version's all the same."""
        own = updated_copy / OWN_LIST
        own.write_text(lines_of(line for line in own.read_text(encoding="utf-8").splitlines() if line != "_internal/python312.dll"), encoding="utf-8")
        files = {**new_build, OWN_LIST: own.read_bytes()}
        sweep(updated_copy, files)
        assert (updated_copy / "_internal" / "python312.dll").read_bytes() == b"python"

    def test_nothing_goes_without_this_versions_list(self, updated_copy, new_build):
        (updated_copy / OWN_LIST).unlink()
        before = files_in(updated_copy)
        sweep(updated_copy, new_build)
        assert files_in(updated_copy) == before

    def test_nothing_goes_when_the_manifest_does_not_name_this_versions_list(self, updated_copy, new_build):
        """The list was not checked against the download, so it is not taken at its word."""
        before = files_in(updated_copy)
        sweep(updated_copy, {name: data for name, data in new_build.items() if name != OWN_LIST})
        assert files_in(updated_copy) == before

    def test_the_running_version_says_which_list_is_its_own(self, updated_copy, new_build):
        before = files_in(updated_copy)
        sweep(updated_copy, new_build, version="2.0.1")
        assert files_in(updated_copy) == before

    def test_an_empty_manifest_deletes_nothing(self, updated_copy):
        before = files_in(updated_copy)
        su._sweep_leftovers(updated_copy, {}, VERSION)
        assert files_in(updated_copy) == before

    def test_no_internal_folder_is_nothing_to_do(self, tmp_path, new_build):
        install = tmp_path / "ficary"
        put(install, USER_DATA)
        sweep(install, new_build)
        assert files_in(install) == sorted(USER_DATA)

    def test_a_list_cannot_reach_beside_the_program(self, updated_copy, new_build):
        """A list is read only for names in _internal, and only files found in _internal are deleted."""
        old_list(updated_copy, "1.0.0", ["settings.ini", "_internal/../settings.ini", "_internal/../cache/ao3/12345/chapter-1.html"])
        sweep(updated_copy, new_build)
        for name, data in USER_DATA.items():
            assert (updated_copy / name).read_bytes() == data, name

    @pytest.mark.parametrize("kind", FOLDER_LINKS)
    def test_a_link_out_of_the_folder_is_not_followed(self, updated_copy, new_build, tmp_path, kind):
        """A leftover folder's name, linked to somewhere else: what is there is not the program's."""
        elsewhere = tmp_path / "elsewhere"
        put(elsewhere, {"linalg/_umath_linalg.pyd": b"keep me"})
        (updated_copy / "_internal" / "numpy" / "linalg" / "_umath_linalg.pyd").unlink()
        (updated_copy / "_internal" / "numpy" / "linalg").rmdir()
        link_folder(kind, updated_copy / "_internal" / "numpy" / "linalg", elsewhere / "linalg")
        sweep(updated_copy, new_build)
        assert (elsewhere / "linalg" / "_umath_linalg.pyd").read_bytes() == b"keep me"

    @pytest.mark.parametrize("kind", FOLDER_LINKS)
    def test_an_internal_folder_that_is_a_link_is_left_alone(self, tmp_path, new_build, kind):
        real = tmp_path / "real"
        put(real, {name.removeprefix("_internal/"): data for name, data in new_build.items() if name.startswith("_internal/")})
        put(real, {name.removeprefix("_internal/"): data for name, data in LEFT_BY_AN_EARLIER_RELEASE.items()})
        install = tmp_path / "ficary"
        put(install, {"ficary.exe": b"exe 2"})
        link_folder(kind, install / "_internal", real)
        sweep(install, new_build)
        assert (real / "numpy" / "linalg" / "_umath_linalg.pyd").exists()

    @pytest.mark.parametrize("kind", FOLDER_LINKS)
    def test_a_lists_folder_that_is_a_link_is_not_read(self, updated_copy, new_build, tmp_path, kind):
        old_list(updated_copy, "1.0.0", [STORY])
        elsewhere = tmp_path / "elsewhere"
        (updated_copy / LISTS).rename(elsewhere)
        link_folder(kind, updated_copy / LISTS, elsewhere)
        sweep(updated_copy, new_build)
        for name in [*LEFT_BY_AN_EARLIER_RELEASE, STORY]:
            assert (updated_copy / name).exists(), name

    def test_a_junction_out_of_the_folder_is_not_followed(self, updated_copy, new_build, monkeypatch):
        """On Windows os.walk goes into a junction, which is not a symbolic link to it. A leftover folder's name stands in for one here, so that a run without real junctions checks it too."""
        monkeypatch.setattr(su.os.path, "isjunction", lambda path: os.path.basename(path) == "linalg", raising=False)
        sweep(updated_copy, new_build)
        assert (updated_copy / "_internal" / "numpy" / "linalg" / "_umath_linalg.pyd").read_bytes() == b"numpy linalg"

    def test_a_lists_folder_that_is_a_junction_is_not_read(self, updated_copy, new_build, monkeypatch):
        old_list(updated_copy, "1.0.0", [STORY])
        monkeypatch.setattr(su.os.path, "isjunction", lambda path: os.path.basename(path) == "ficary-program-files", raising=False)
        before = files_in(updated_copy)
        sweep(updated_copy, new_build)
        assert files_in(updated_copy) == before

    def test_a_file_that_will_not_go_is_left_and_the_rest_still_go(self, updated_copy, new_build, monkeypatch, caplog):
        locked = updated_copy / "_internal" / "numpy" / "_core" / "_multiarray_umath.pyd"
        real_unlink = su.Path.unlink

        def unlink(path, *arguments, **options):
            if path == locked:
                raise PermissionError("in use")
            return real_unlink(path, *arguments, **options)

        monkeypatch.setattr(su.Path, "unlink", unlink)
        with caplog.at_level(logging.INFO, logger=su.logger.name):
            sweep(updated_copy, new_build)
        expected = set(new_build) | set(USER_DATA) | set(THEIRS_IN_INTERNAL) | {locked.relative_to(updated_copy).as_posix()}
        assert files_in(updated_copy) == sorted(expected)
        assert "1 could not be removed" in caplog.text


class TestWhichListsCount:
    """A list deletes what it names, so only a list an earlier Ficary is known to have written counts: one named for an older version that names itself, or the earlier releases' list the update brought and checked. Each test puts a list naming the person's story in _internal; only the first is one."""

    def test_an_older_versions_own_list_counts(self, updated_copy, new_build):
        old_list(updated_copy, "1.0.0", [STORY])
        sweep(updated_copy, new_build)
        assert not (updated_copy / STORY).exists()
        assert not (updated_copy / LISTS / "1.0.0.txt").exists()

    def test_one_that_does_not_name_itself_does_not(self, updated_copy, new_build):
        old_list(updated_copy, "1.0.0", [STORY], names_itself=False)
        sweep(updated_copy, new_build)
        assert (updated_copy / STORY).read_bytes() == b"a story"

    def test_one_named_for_a_later_version_does_not(self, updated_copy, new_build):
        """An update only ever goes forward, so no later version's list can be one an earlier Ficary left."""
        old_list(updated_copy, "2.0.1", [STORY])
        old_list(updated_copy, "3.0.0", [STORY])
        sweep(updated_copy, new_build)
        assert (updated_copy / STORY).read_bytes() == b"a story"

    def test_one_not_named_for_a_version_does_not(self, updated_copy, new_build):
        for name in ("notes", "1.0", "v1.0.0-beta", "1.0.0 copy", "earlier-releases-2"):
            (updated_copy / LISTS / f"{name}.txt").write_text(lines_of([f"{LISTS}/{name}.txt", STORY]), encoding="utf-8")
        sweep(updated_copy, new_build)
        assert (updated_copy / STORY).read_bytes() == b"a story"

    @pytest.mark.skipif(not hasattr(os, "symlink"), reason="needs symbolic links")
    def test_one_that_is_a_link_does_not(self, updated_copy, new_build, tmp_path):
        elsewhere = tmp_path / "elsewhere.txt"
        elsewhere.write_text(lines_of([f"{LISTS}/1.0.0.txt", STORY]), encoding="utf-8")
        try:
            (updated_copy / LISTS / "1.0.0.txt").symlink_to(elsewhere)
        except OSError:
            pytest.skip("this system does not allow symbolic links")
        sweep(updated_copy, new_build)
        assert (updated_copy / STORY).read_bytes() == b"a story"

    def test_the_earlier_releases_list_counts_only_when_the_update_checked_it(self, updated_copy, new_build):
        """It is there, but the manifest does not name it, so the update never compared it with the download."""
        sweep(updated_copy, {name: data for name, data in new_build.items() if name != EARLIER_LIST})
        for name, data in LEFT_BY_AN_EARLIER_RELEASE.items():
            assert (updated_copy / name).read_bytes() == data, name

    @pytest.mark.skipif(not hasattr(os, "symlink"), reason="needs symbolic links")
    def test_an_earlier_releases_list_that_is_a_link_does_not(self, updated_copy, new_build, tmp_path):
        elsewhere = tmp_path / "elsewhere.txt"
        elsewhere.write_bytes((updated_copy / EARLIER_LIST).read_bytes())
        (updated_copy / EARLIER_LIST).unlink()
        try:
            (updated_copy / EARLIER_LIST).symlink_to(elsewhere)
        except OSError:
            pytest.skip("this system does not allow symbolic links")
        sweep(updated_copy, new_build)
        for name, data in LEFT_BY_AN_EARLIER_RELEASE.items():
            assert (updated_copy / name).read_bytes() == data, name

    @pytest.mark.skipif(not hasattr(os, "symlink"), reason="needs symbolic links")
    def test_this_versions_list_as_a_link_is_no_list(self, updated_copy, new_build, tmp_path):
        elsewhere = tmp_path / "elsewhere.txt"
        elsewhere.write_bytes((updated_copy / OWN_LIST).read_bytes())
        (updated_copy / OWN_LIST).unlink()
        try:
            (updated_copy / OWN_LIST).symlink_to(elsewhere)
        except OSError:
            pytest.skip("this system does not allow symbolic links")
        before = files_in(updated_copy)
        sweep(updated_copy, new_build)
        assert files_in(updated_copy) == before


@pytest.fixture
def updated_from_a_listed_version(tmp_path, new_build, earlier_releases):
    """A copy of 1.9.0, which came with its own list, updated in place to the new version."""
    old_build = tmp_path / "old build"
    put(old_build, {"ficary.exe": b"exe 1", "_internal/python312.dll": b"python", "_internal/wx/_core.pyd": b"wx core 1", "_internal/only in 1.9/thing.pyd": b"old"})
    su.write_program_file_list(old_build, "1.9.0", earlier_releases)
    install = tmp_path / "ficary"
    put(install, contents_of(old_build))
    put(install, new_build)
    put(install, USER_DATA)
    return install


class TestFromOneListedVersionToTheNext:
    def test_its_files_the_new_version_lacks_go_and_so_does_its_list(self, updated_from_a_listed_version, new_build):
        sweep(updated_from_a_listed_version, new_build)
        assert files_in(updated_from_a_listed_version) == sorted(set(new_build) | set(USER_DATA))
        assert not (updated_from_a_listed_version / LISTS / "1.9.0.txt").exists()
        assert (updated_from_a_listed_version / LISTS / "earlier-releases.txt").exists()

    def test_nothing_goes_without_the_new_versions_list(self, updated_from_a_listed_version, new_build):
        """The older version's list alone does not say what the new version needs."""
        (updated_from_a_listed_version / OWN_LIST).unlink()
        before = files_in(updated_from_a_listed_version)
        sweep(updated_from_a_listed_version, new_build)
        assert files_in(updated_from_a_listed_version) == before

    def test_its_list_goes_last(self, updated_from_a_listed_version, new_build, monkeypatch):
        """Were the sweep cut short, the list would still be there to say what is left to clear."""
        deleted = []
        real_unlink = su.Path.unlink

        def unlink(path, *arguments, **options):
            deleted.append(path.name)
            return real_unlink(path, *arguments, **options)

        monkeypatch.setattr(su.Path, "unlink", unlink)
        sweep(updated_from_a_listed_version, new_build)
        assert deleted == ["thing.pyd", "1.9.0.txt"]


@pytest.fixture
def after_an_update(monkeypatch, tmp_path, new_build):
    """A copy just updated in place, with the journal the old version wrote before the update, as the next start finds it."""
    install = tmp_path / "install"
    put(install, LEFT_BY_AN_EARLIER_RELEASE)
    put(install, new_build)
    put(install, {name: data for name, data in USER_DATA.items() if name != "update-journal.json"})
    put(install, THEIRS_IN_INTERNAL)
    workdir = tmp_path / "ficary-update-test"
    workdir.mkdir()
    flat_zip = workdir / "ficary-flat.zip"
    with zipfile.ZipFile(flat_zip, "w") as archive:
        for name, data in new_build.items():
            archive.writestr(name, data)
    monkeypatch.setattr(su, "is_frozen", lambda: True)
    monkeypatch.setattr(su.sys, "executable", str(install / "ficary.exe"))
    monkeypatch.setattr(su, "__version__", VERSION)
    monkeypatch.setattr(su, "_TORN_REVERIFY_DELAY_S", 0)
    monkeypatch.setattr(su.sys, "platform", "win32")
    su._write_update_journal(f"v{VERSION}", flat_zip, su._flat_zip_manifest(flat_zip))
    return install


class TestAtTheNextStart:
    def test_a_verified_update_is_swept(self, after_an_update):
        assert su.pending_update_status() is None
        assert not (after_an_update / "_internal" / "numpy" / "_core").exists()
        assert (after_an_update / "_internal" / "numpy" / "a note of mine.txt").exists()
        assert (after_an_update / "settings.ini").exists()
        assert not su._journal_path().exists()

    def test_a_torn_update_is_not(self, after_an_update):
        """Some of the new version's files did not arrive: nothing is cleared until the update is whole."""
        (after_an_update / "_internal" / "wx" / "_core.pyd").write_bytes(b"half")
        assert su.pending_update_status()["state"] == "torn"
        assert (after_an_update / "_internal" / "numpy" / "linalg" / "_umath_linalg.pyd").exists()

    def test_an_update_not_yet_applied_is_not(self, after_an_update, new_build):
        su._write_update_journal("v2.1.0", after_an_update.parent / "ficary-update-test" / "ficary-flat.zip", manifest_of(new_build))
        data = su.json.loads(su._journal_path().read_text(encoding="utf-8"))
        data["started"] = 0
        su._journal_path().write_text(su.json.dumps(data), encoding="utf-8")
        assert su.pending_update_status()["state"] == "stale"
        assert (after_an_update / "_internal" / "numpy" / "linalg" / "_umath_linalg.pyd").exists()

    def test_not_on_a_mac(self, after_an_update, monkeypatch):
        """The Mac update replaces the whole app, so nothing is left to sweep, and nothing should be guessed at."""
        monkeypatch.setattr(su.sys, "platform", "darwin")
        assert su.pending_update_status() is None
        assert (after_an_update / "_internal" / "numpy" / "linalg" / "_umath_linalg.pyd").exists()

    def test_a_sweep_that_breaks_still_lets_the_start_finish(self, after_an_update, monkeypatch, caplog):
        def breaks(install_dir, manifest, version):
            raise RuntimeError("the disk went away")

        monkeypatch.setattr(su, "_sweep_leftovers", breaks)
        with caplog.at_level(logging.WARNING, logger=su.logger.name):
            assert su.pending_update_status() is None
        assert "Could not clear the files an earlier version left" in caplog.text
        assert not su._journal_path().exists()

    def test_a_sweep_cut_short_runs_again_at_the_next_start(self, after_an_update, monkeypatch):
        """Ficary closed in the middle of it: the journal is still there, so the next start sweeps again."""
        the_real_sweep = su._sweep_leftovers

        def cut_short(install_dir, manifest, version):
            raise SystemExit("closed")

        monkeypatch.setattr(su, "_sweep_leftovers", cut_short)
        with pytest.raises(SystemExit):
            su.pending_update_status()
        assert su._journal_path().exists()
        monkeypatch.setattr(su, "_sweep_leftovers", the_real_sweep)
        assert su.pending_update_status() is None
        assert not (after_an_update / "_internal" / "numpy" / "_core").exists()


class TestTheBuild:
    def steps(self):
        yaml = pytest.importorskip("yaml")
        return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["build"]["steps"]

    def place_of(self, steps, name):
        matching = [step for step in steps if step.get("name") == name]
        assert len(matching) == 1, f"expected one step named {name!r} in build-windows.yml"
        return steps.index(matching[0])

    def test_the_list_is_written_just_before_the_zip_is_made(self):
        """Nothing may go into the program's folder between the two, or the list would not name everything the download has."""
        steps = self.steps()
        assert self.place_of(steps, LIST_STEP) + 1 == self.place_of(steps, ZIP_STEP)

    def test_it_lists_the_folder_that_is_zipped(self):
        steps = self.steps()
        assert steps[self.place_of(steps, LIST_STEP)]["run"].strip() == "python tools/list_program_files.py dist/ficary"
        assert "-Path dist\\ficary " in steps[self.place_of(steps, ZIP_STEP)]["run"]

    def test_the_tool_writes_this_versions_list(self, tmp_path):
        build = tmp_path / "ficary"
        put(build, {"ficary.exe": b"exe", "_internal/python312.dll": b"python"})
        # This checkout's ficary, whichever one is installed.
        with_this_checkout = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
        subprocess.run([sys.executable, str(REPO_ROOT / "tools" / "list_program_files.py"), str(build)], check=True, capture_output=True, env=with_this_checkout)
        listed = (build / LISTS / f"{ficary.__version__}.txt").read_text(encoding="utf-8").splitlines()
        assert listed == sorted(["_internal/python312.dll", f"{LISTS}/earlier-releases.txt", f"{LISTS}/{ficary.__version__}.txt"])
        assert (build / LISTS / "earlier-releases.txt").read_bytes() == EARLIER_RELEASES_IN_THE_REPO.read_bytes()

    def test_the_earlier_releases_list_names_only_files_in_internal(self):
        names = [line for line in EARLIER_RELEASES_IN_THE_REPO.read_text(encoding="utf-8").splitlines() if line and not line.startswith("#")]
        assert names, "the list is empty"
        assert all(name.startswith("_internal/") for name in names)
        assert "_internal/base_library.zip" in names
