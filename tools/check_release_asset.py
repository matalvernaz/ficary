#!/usr/bin/env python3
"""check_release_asset.py: checks with GitHub that a release carries a file, whole, and byte for byte the same as the copy here.

Why this exists: the Windows download carries ffmpeg, which is under the GPL, so its release carries ffmpeg's source too, as ficary-ffmpeg-source.tar. build-windows.yml puts the source up first and runs this before the download goes up, so the download is only published once GitHub really has the source beside it. It asks GitHub instead of trusting the upload step, because the upload step can succeed without the release holding this build's source: on a rerun it leaves a source an earlier run put there alone (letting it replace that one would mean deleting it and uploading it again while the earlier download is still up), and an upload that broke off can leave a file of the same name that is not whole.

Usage:
    check_release_asset.py <owner/repository> <tag> <file>

The file on the release has the same name as the one given here. Needs GH_TOKEN (the workflow's own token will do). Exits 0 when the release's copy is whole and has the same SHA-256 as this one, and 1, saying why, when it does not.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

API_ADDRESS = "https://api.github.com"
# GitHub can be a moment behind an upload that has just finished, and its API now and then answers with an error of its own, so a check that fails is asked again a few times before it counts.
ATTEMPTS = 4
SECONDS_BETWEEN_ATTEMPTS = 10


def sha256_of(path: Path) -> str:
    """The SHA-256 of a file, read a piece at a time."""
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for piece in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(piece)
    return digest.hexdigest()


def problem_with(assets: list[dict], name: str, expected_sha256: str) -> str | None:
    """What is wrong with the release's copy of a file, given the release's files as GitHub's API describes them. None when the copy is whole and its SHA-256 is the expected one."""
    matching = [asset for asset in assets if asset.get("name") == name]
    if not matching:
        names = sorted(str(asset.get("name")) for asset in assets)
        return f"the release has no file named {name} (its files: {', '.join(names) or 'none'})"
    asset = matching[0]

    # A file whose upload has not finished, or broke off, is in some state other than "uploaded".
    state = asset.get("state")
    if state != "uploaded":
        return f"the release's {name} is not a whole upload (GitHub gives its state as {state!r})"

    # GitHub works out the SHA-256 of every file uploaded to a release and gives it as the file's digest.
    expected_digest = f"sha256:{expected_sha256}"
    digest = asset.get("digest")
    if digest != expected_digest:
        return f"the release's {name} is not the file this build has: GitHub gives its digest as {digest!r}, and this build's is {expected_digest!r}"
    return None


def release_assets(repository: str, tag: str, token: str) -> list[dict]:
    """The files on the release for a tag, as GitHub's API describes them."""
    address = f"{API_ADDRESS}/repos/{repository}/releases/tags/{urllib.parse.quote(tag, safe='')}"
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    request = urllib.request.Request(address, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        release = json.load(response)
    return release.get("assets", [])


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Checks with GitHub that a release carries a file, whole and the same as the copy here.")
    parser.add_argument("repository", help="owner/name, as GitHub gives it in GITHUB_REPOSITORY")
    parser.add_argument("tag", help="the release's tag, as GitHub gives it in GITHUB_REF_NAME")
    parser.add_argument("file", type=Path, help="the copy here; the file on the release has the same name")
    options = parser.parse_args(arguments)

    # The token and the copy here come first: without either there is nothing to ask.
    token = os.environ.get("GH_TOKEN", "")
    if not token:
        print("GH_TOKEN is not set. Give the step the workflow's own token, as env: GH_TOKEN: ${{ github.token }}, and run it again.", file=sys.stderr)
        return 1
    if not options.file.is_file():
        print(f"There is no {options.file} here to compare the release's copy with. The step that makes or fetches it should come before this one.", file=sys.stderr)
        return 1
    name = options.file.name
    expected_sha256 = sha256_of(options.file)
    # Each line is flushed as it is printed, so that the log shows it in its place among the error output.
    print(f"{name} here has SHA-256 {expected_sha256}. Asking GitHub about the copy on the {options.tag} release of {options.repository}.", flush=True)

    # Ask a few times before giving up: see ATTEMPTS.
    problem = None
    for attempt in range(1, ATTEMPTS + 1):
        try:
            assets = release_assets(options.repository, options.tag, token)
            problem = problem_with(assets, name, expected_sha256)
        except (OSError, http.client.HTTPException, ValueError) as error:
            problem = f"the release could not be read from GitHub ({error})"
        if problem is None:
            print(f"The {options.tag} release has {name}, whole, and it is the same file as this build's.", flush=True)
            return 0
        print(f"Try {attempt} of {ATTEMPTS}: {problem}.", flush=True)
        if attempt < ATTEMPTS:
            time.sleep(SECONDS_BETWEEN_ATTEMPTS)

    print(f"The {options.tag} release does not carry {name} as this build made it, so nothing that depends on it is published from this run. If an earlier run left a broken or different {name} on the release, delete the files that depend on it from the release first (for ficary-ffmpeg-source.tar, that is every download: ficary-portable.zip, ficary-linux-x86_64.tar.gz and ficary-macos-arm64.zip), then {name} itself, and run all three builds again.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
