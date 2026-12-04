"""tools/check_release_asset.py, the check that holds back the Windows download until its release has the source of its ffmpeg.

Why this file exists: build-windows.yml runs the check between putting the source up and putting the download up, and that only ever happens for a release. A check that let everything through would show nowhere until a release went out without its source. So what it lets through is held here, with GitHub's answers made up.
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import urllib.error
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "tools" / "check_release_asset.py"
specification = importlib.util.spec_from_file_location("check_release_asset", SCRIPT)
check_release_asset = importlib.util.module_from_spec(specification)
specification.loader.exec_module(check_release_asset)

NAME = "ficary-ffmpeg-source.tar"
REPOSITORY = "matalvernaz/ficary"
TAG = "v9.9.9"


@pytest.fixture
def copy_here(tmp_path):
    """A small stand-in for the source this build packed."""
    path = tmp_path / NAME
    path.write_bytes(b"the source, in miniature\n" * 1000)
    return path


def digest_of(path):
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def sha256_of(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def asset(name=NAME, state="uploaded", digest=None):
    """One file on a release, as GitHub's API describes it."""
    return {"name": name, "state": state, "digest": digest}


class TestWhatCountsAsThere:
    def test_a_whole_copy_of_the_same_file_passes(self, copy_here):
        assets = [asset(name="ficary-portable.zip", digest="sha256:" + "0" * 64), asset(digest=digest_of(copy_here))]
        assert check_release_asset.problem_with(assets, NAME, sha256_of(copy_here)) is None

    def test_a_release_without_the_file_fails(self, copy_here):
        problem = check_release_asset.problem_with([asset(name="ficary-portable.zip")], NAME, sha256_of(copy_here))
        assert problem is not None and "no file named" in problem

    def test_a_release_with_no_files_at_all_fails(self, copy_here):
        assert check_release_asset.problem_with([], NAME, sha256_of(copy_here)) is not None

    def test_an_upload_that_is_not_whole_fails_even_with_the_right_digest(self, copy_here):
        """The digest alone does not say the file can be downloaded."""
        problem = check_release_asset.problem_with([asset(state="open", digest=digest_of(copy_here))], NAME, sha256_of(copy_here))
        assert problem is not None and "not a whole upload" in problem

    def test_a_different_file_of_the_same_name_fails(self, copy_here):
        """What an earlier run at another commit would have left."""
        problem = check_release_asset.problem_with([asset(digest="sha256:" + "1" * 64)], NAME, sha256_of(copy_here))
        assert problem is not None and "not the file this build has" in problem

    def test_a_copy_without_a_digest_fails(self, copy_here):
        """With no digest there is no telling what the file is, so it does not count."""
        assert check_release_asset.problem_with([asset(digest=None)], NAME, sha256_of(copy_here)) is not None

    def test_another_file_with_the_right_digest_does_not_count(self, copy_here):
        assets = [asset(name="ficary-ffmpeg-source (1).tar", digest=digest_of(copy_here))]
        assert check_release_asset.problem_with(assets, NAME, sha256_of(copy_here)) is not None


class TestTheRun:
    """main(), with GitHub's answers made up and no waiting between tries."""

    @pytest.fixture(autouse=True)
    def no_waiting(self, monkeypatch):
        monkeypatch.setattr(check_release_asset.time, "sleep", lambda seconds: None)
        monkeypatch.setenv("GH_TOKEN", "the workflow's token")

    @staticmethod
    def github_answers(monkeypatch, *answers):
        """Makes each ask of GitHub get the next of these answers (the last one again once they run out): a list of files, or an error to raise."""
        asked = []

        def answer(repository, tag, token):
            asked.append((repository, tag, token))
            reply = answers[min(len(asked), len(answers)) - 1]
            if isinstance(reply, Exception):
                raise reply
            return reply

        monkeypatch.setattr(check_release_asset, "release_assets", answer)
        return asked

    def test_passes_when_the_release_has_the_file(self, monkeypatch, copy_here):
        asked = self.github_answers(monkeypatch, [asset(digest=digest_of(copy_here))])
        assert check_release_asset.main([REPOSITORY, TAG, str(copy_here)]) == 0
        assert asked == [(REPOSITORY, TAG, "the workflow's token")]

    def test_fails_when_the_file_never_turns_up(self, monkeypatch, copy_here):
        asked = self.github_answers(monkeypatch, [asset(name="ficary-portable.zip")])
        assert check_release_asset.main([REPOSITORY, TAG, str(copy_here)]) == 1
        assert len(asked) == check_release_asset.ATTEMPTS

    def test_fails_when_the_release_has_a_different_file(self, monkeypatch, copy_here):
        self.github_answers(monkeypatch, [asset(digest="sha256:" + "1" * 64)])
        assert check_release_asset.main([REPOSITORY, TAG, str(copy_here)]) == 1

    def test_waits_for_an_upload_github_has_not_finished(self, monkeypatch, copy_here):
        asked = self.github_answers(monkeypatch, [asset(state="open", digest=None)], [asset(digest=digest_of(copy_here))])
        assert check_release_asset.main([REPOSITORY, TAG, str(copy_here)]) == 0
        assert len(asked) == 2

    def test_asks_again_after_an_error_from_github(self, monkeypatch, copy_here):
        bad_gateway = urllib.error.HTTPError("https://api.github.com", 502, "Bad Gateway", {}, None)
        asked = self.github_answers(monkeypatch, bad_gateway, ConnectionResetError("reset by peer"), [asset(digest=digest_of(copy_here))])
        assert check_release_asset.main([REPOSITORY, TAG, str(copy_here)]) == 0
        assert len(asked) == 3

    def test_fails_when_github_never_answers(self, monkeypatch, copy_here):
        asked = self.github_answers(monkeypatch, urllib.error.URLError("no route to host"))
        assert check_release_asset.main([REPOSITORY, TAG, str(copy_here)]) == 1
        assert len(asked) == check_release_asset.ATTEMPTS

    def test_fails_without_a_token(self, monkeypatch, copy_here):
        monkeypatch.delenv("GH_TOKEN")
        asked = self.github_answers(monkeypatch, [asset(digest=digest_of(copy_here))])
        assert check_release_asset.main([REPOSITORY, TAG, str(copy_here)]) == 1
        assert asked == []

    def test_fails_without_the_copy_here(self, monkeypatch, tmp_path):
        asked = self.github_answers(monkeypatch, [asset()])
        assert check_release_asset.main([REPOSITORY, TAG, str(tmp_path / NAME)]) == 1
        assert asked == []


def test_github_is_asked_about_the_release_for_the_tag(monkeypatch):
    """The one part that talks to GitHub, with the answer made up: which release it asks about, with which token, and what it takes from the answer."""
    requests = []

    def open_address(request, timeout):
        requests.append(request)
        answer = {"tag_name": TAG, "assets": [asset(digest="sha256:" + "2" * 64)]}
        return io.BytesIO(json.dumps(answer).encode("utf-8"))

    monkeypatch.setattr(check_release_asset.urllib.request, "urlopen", open_address)
    assets = check_release_asset.release_assets(REPOSITORY, TAG, "the workflow's token")
    assert assets == [asset(digest="sha256:" + "2" * 64)]
    assert len(requests) == 1
    assert requests[0].full_url == f"https://api.github.com/repos/{REPOSITORY}/releases/tags/{TAG}"
    assert requests[0].get_header("Authorization") == "Bearer the workflow's token"
