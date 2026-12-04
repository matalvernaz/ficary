"""The Linux and Mac downloads' own ffmpeg, and the build steps that pack it and check it.

Why this file exists: up to 2.21.2 the Linux download took a stock ffmpeg from BtbN's builds at every release, and the Mac download took one from osxexperts.net, a single small server that renamed its files with each ffmpeg release and refused the 2.21.2 build; neither had its source beside it. Both downloads now carry a pair Ficary builds itself, from the recipe the Windows pair comes from (tools/ffmpeg), kept in tools/vendor/<target>, pinned in the workflow that builds the download, and published with its source. As for Windows (test_windows_build_contents.py), four places have to agree: the recipe, the programs, the pins and tools/vendor/README.md. The three pairs also have to be one ffmpeg, built from one recipe, so that what a download can do does not depend on which machine it is for. The build's checks only protect a release when they run on the right files at the right moment, so their places in the builds are held here too.

Whether the programs can do Ficary's jobs is test_ffmpeg_does_every_job.py's business, not this file's: build-ffmpeg.yml runs it where each pair was built, and each release build runs it on the pair in its bundle.
"""
from __future__ import annotations

import hashlib
import os
import re
import shlex
import shutil
import subprocess
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from .test_mac_build_compares_programs import a_program
from .test_windows_build_contents import (
    HOW_TO_VENDOR,
    RELEASE_ONLY,
    SOURCE_BUNDLE,
    SOURCE_CHECK,
    SOURCE_FETCH,
    SOURCE_UPLOAD,
    parts_a_program_was_built_with,
    parts_the_recipe_asks_for,
    recipe_setting,
    step_named,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
VENDOR = REPO_ROOT / "tools" / "vendor"
PROGRAMS = ("ffmpeg", "ffprobe")
VERIFY_STEP = "Verify the vendored ffmpeg and ffprobe"
JOBS_STEP = "Run every job Ficary gives ffmpeg, with the bundled pair"


@dataclass(frozen=True)
class Download:
    # build.sh's name for the pair, which is also its folder in tools/vendor.
    target: str
    # The workflow that builds the download.
    workflow: str
    # How that workflow's machine works out a SHA-256.
    sha256_command: str
    # The step that runs PyInstaller, and the folder it leaves the program in.
    pack_step: str
    bundle: str
    # The download itself, as the workflow puts it up.
    package: str
    # The first four bytes of a program for that machine, and the machine as the program names it: an ELF file's e_machine at byte 18, or a Mach-O file's cputype at byte 4.
    magic: bytes
    machine_offset: int
    machine_format: str
    machine: int

    @property
    def folder(self):
        return VENDOR / self.target


LINUX = Download("linux-x86_64", "build-linux.yml", "sha256sum", "Build executable", "dist/ficary", "dist/ficary-linux-x86_64.tar.gz", b"\x7fELF", 18, "<H", 0x3E)
MAC = Download("macos-arm64", "build-macos.yml", "shasum -a 256", "Build app bundle", "dist/ficary.app", "dist/ficary-macos-arm64.zip", b"\xcf\xfa\xed\xfe", 4, "<I", 0x0100000C)
DOWNLOADS = [pytest.param(LINUX, id="linux"), pytest.param(MAC, id="mac")]
WORKFLOW_NAMES = ["build-windows.yml", "build-linux.yml", "build-macos.yml"]


def workflow(name):
    yaml = pytest.importorskip("yaml")
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def build_steps(download):
    return workflow(download.workflow)["jobs"]["build"]["steps"]


def place_of(steps, name, workflow_name):
    return steps.index(step_named(steps, name, workflow_name))


def packing_command(download):
    """The PyInstaller command, as one line."""
    script = step_named(build_steps(download), download.pack_step, download.workflow)["run"]
    return " ".join(script.replace("\\\n", " ").split())


def sha256_of(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def a_made_up(download, program, copy):
    """A made-up program for run_the_jobs_step, the vendored copy or the bundle's. On Linux it is the text alone: PyInstaller bundles a program as it is. On the Mac it is a Mach-O program around the text, and the two copies carry different signatures: PyInstaller signs every program it bundles again, and on macOS 27 codesign writes a smaller signature than the pair carries."""
    if download is not MAC:
        return program.encode()
    signature = b"\x11" * 34736 if copy == "vendored" else b"\x22" * 16752
    return a_program(program.encode() * 64, signature)


def run_the_jobs_step(download, tmp_path, odd_one_out):
    """Runs the jobs step's own script the way the build machine runs a step, in a made-up checkout whose bundle holds a pair that is the vendored one except for odd_one_out (None, "ffmpeg" or "ffprobe"), signed again on the Mac as PyInstaller leaves it (a_made_up). python is a stand-in that writes down what it was asked to do and in which folder. Asked to run a module (pip, pytest), that is all it does; a script it hands to the Python running these tests, so the Mac step's comparison of the two copies runs for real. Returns the exit status, the step's output, python's notes as (FICARY_FFMPEG_FOLDER, arguments) pairs, the checkout, and the folder in the bundle that holds the pair."""
    checkout = tmp_path / "checkout"
    vendored = checkout / "tools" / "vendor" / download.target
    in_the_bundle = checkout / download.bundle / "_internal"
    vendored.mkdir(parents=True)
    in_the_bundle.mkdir(parents=True)
    for name in PROGRAMS:
        (vendored / name).write_bytes(a_made_up(download, f"the vendored {name}\n", "vendored"))
        bundled = f"some other {name}\n" if name == odd_one_out else f"the vendored {name}\n"
        (in_the_bundle / name).write_bytes(a_made_up(download, bundled, "bundled"))
    stand_ins = tmp_path / "stand-ins"
    stand_ins.mkdir()
    notes = tmp_path / "python-was-asked"
    python = stand_ins / "python"
    python.write_text('#!/bin/bash\nprintf \'%s\\t%s\\n\' "${FICARY_FFMPEG_FOLDER-}" "$*" >> "$PYTHON_NOTES"\nif [ "${1-}" != "-m" ]; then\n\texec "$REAL_PYTHON" "$@"\nfi\n', encoding="utf-8")
    python.chmod(0o755)
    runner_temp = tmp_path / "runner-temp"
    runner_temp.mkdir()
    script = tmp_path / "step.sh"
    script.write_text(step_named(build_steps(download), JOBS_STEP, download.workflow)["run"], encoding="utf-8")
    environment = dict(os.environ, PATH=f"{stand_ins}{os.pathsep}{os.environ.get('PATH', '')}", RUNNER_TEMP=str(runner_temp), PYTHON_NOTES=str(notes), REAL_PYTHON=sys.executable)
    environment.pop("FICARY_FFMPEG_FOLDER", None)
    # A step with no shell of its own runs as "bash -e {0}" on GitHub's Linux and Mac machines.
    result = subprocess.run(["bash", "-e", str(script)], cwd=checkout, env=environment, capture_output=True, text=True, timeout=60, check=False)
    asked = []
    if notes.exists():
        for line in notes.read_text(encoding="utf-8").splitlines():
            folder, _, arguments = line.partition("\t")
            asked.append((folder, arguments))
    return result.returncode, result.stdout + result.stderr, asked, checkout, in_the_bundle


@pytest.mark.parametrize("download", DOWNLOADS)
class TestTheVendoredPair:
    def test_the_build_holds_the_pair_to_the_files_in_the_repo(self, download):
        script = step_named(build_steps(download), VERIFY_STEP, download.workflow)["run"]
        assert f'{download.sha256_command} "tools/vendor/{download.target}/$1"' in script, f"{download.workflow} no longer works out the SHA-256 of the files in tools/vendor/{download.target}"
        pinned = dict(re.findall(r"^\s*check (ffmpeg|ffprobe) ([0-9a-f]{64})$", script, flags=re.MULTILINE))
        assert sorted(pinned) == sorted(PROGRAMS), f"{download.workflow} does not pin a SHA-256 for each of the two programs"
        for name in PROGRAMS:
            assert pinned[name] == sha256_of(download.folder / name), f"tools/vendor/{download.target}/{name} is not the file {download.workflow} pins, so the build would stop. {HOW_TO_VENDOR}"

    def test_the_readme_describes_the_same_files(self, download):
        readme = (VENDOR / "README.md").read_text(encoding="utf-8")
        for name in PROGRAMS:
            program = download.folder / name
            assert sha256_of(program) in readme, f"tools/vendor/README.md does not give the SHA-256 of the {download.target} {name} that is in the repo. {HOW_TO_VENDOR}"
            assert f"{program.stat().st_size:,} bytes" in readme, f"tools/vendor/README.md does not give the size of the {download.target} {name} that is in the repo. {HOW_TO_VENDOR}"

    def test_the_pair_is_the_ffmpeg_the_recipe_builds(self, download):
        """Read out of the programs themselves: ffmpeg keeps its version in them for the first line it prints, and the recipe adds "-ficary" to it."""
        version = recipe_setting("FFMPEG_VERSION")
        for name in PROGRAMS:
            assert f"{version}-ficary".encode() in (download.folder / name).read_bytes(), f"tools/ffmpeg/build.sh builds FFmpeg {version}, and tools/vendor/{download.target}/{name} is some other build. Run build-ffmpeg.yml and vendor what it makes. {HOW_TO_VENDOR}"

    def test_the_pair_unpacks_with_the_zlib_the_recipe_builds(self, download):
        """Not a zlib the build machine had lying about, which on Linux could be the system's own: the programs would then ask for a library a Linux without it does not have."""
        version = recipe_setting("ZLIB_VERSION")
        for name in PROGRAMS:
            assert f" inflate {version} Copyright".encode() in (download.folder / name).read_bytes(), f"tools/ffmpeg/build.sh builds zlib {version}, and tools/vendor/{download.target}/{name} unpacks with some other zlib. Run build-ffmpeg.yml and vendor what it makes. {HOW_TO_VENDOR}"

    def test_each_program_is_for_the_machine_the_download_is_for(self, download):
        """An x86_64 program in the Linux download, and an Apple Silicon one, and nothing else, in the Mac download. A Mac runs an Intel program only through Rosetta 2, which a clean Mac does not have, so the wrong one fails every audiobook there with no useful message."""
        for name in PROGRAMS:
            head = (download.folder / name).read_bytes()[:32]
            assert head[:4] == download.magic, f"tools/vendor/{download.target}/{name} is not a program for {download.target}"
            (machine,) = struct.unpack_from(download.machine_format, head, download.machine_offset)
            assert machine == download.machine, f"tools/vendor/{download.target}/{name} is for another kind of processor (machine {machine:#x})"

    def test_each_program_can_be_run_from_a_checkout(self, download):
        """A build's artifact comes as a zip that keeps no file's permission to run, so a pair vendored straight from one is committed unable to run, and PyInstaller bundles it that way."""
        if shutil.which("git") is None:
            pytest.skip("needs git, to read the modes the repository keeps")
        for name in PROGRAMS:
            relative = f"tools/vendor/{download.target}/{name}"
            listed = subprocess.run(["git", "ls-files", "--stage", "--", relative], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
            if listed.returncode != 0:
                pytest.skip("not a git checkout")
            assert listed.stdout.split()[:1] == ["100755"], f"{relative} is not committed as a program that can be run (git ls-files says: {listed.stdout.strip() or 'nothing'}). git add --chmod=+x {relative}"

    def test_each_program_was_built_from_the_recipes_lists_as_they_stand(self, download):
        """Each program holds the configure line it was built with. A name added to one of the recipe's lists, or taken off one, is not in the download until the pair is built again."""
        asked = parts_the_recipe_asks_for()
        for name in PROGRAMS:
            built_with = parts_a_program_was_built_with(download.folder / name)
            assert built_with, f"tools/vendor/{download.target}/{name} does not hold the configure line of an ffmpeg build"
            assert asked == built_with, f"tools/vendor/{download.target}/{name} was not built from the recipe as it now stands in tools/ffmpeg. In the recipe and not in the program: {', '.join(sorted(asked - built_with)) or 'nothing'}. In the program and not in the recipe: {', '.join(sorted(built_with - asked)) or 'nothing'}. Run build-ffmpeg.yml and vendor what it makes. {HOW_TO_VENDOR}"

    def test_the_pair_can_do_what_the_windows_pair_can(self, download):
        """ffmpeg-parts.txt is what the build says went into a pair: the parts asked for and the ones they brought with them. The three pairs are one ffmpeg, so that a book that works in one download works in the others, and all three are built again together."""
        windows = (VENDOR / "ffmpeg-parts.txt").read_text(encoding="utf-8").splitlines()
        this_one = (download.folder / "ffmpeg-parts.txt").read_text(encoding="utf-8").splitlines()
        assert sorted(this_one) == sorted(windows), f"the {download.target} pair was not built with the same parts as the Windows pair. Only in {download.target}: {', '.join(sorted(set(this_one) - set(windows))) or 'nothing'}. Only in Windows: {', '.join(sorted(set(windows) - set(this_one))) or 'nothing'}. {HOW_TO_VENDOR}"

    def test_the_licence_that_goes_out_with_it_is_the_windows_pairs(self, download):
        """The recipe writes the same licence for every pair, naming the FFmpeg, LAME and zlib it built and where their source is. test_windows_build_contents.py holds the Windows copy to the recipe."""
        assert (download.folder / "ffmpeg-LICENSE.txt").read_bytes() == (VENDOR / "ffmpeg-LICENSE.txt").read_bytes(), f"tools/vendor/{download.target}/ffmpeg-LICENSE.txt is not the licence written with the Windows pair, so the two were not built together. {HOW_TO_VENDOR}"


def test_the_linux_pair_asks_only_for_libraries_the_download_never_carries():
    """libc and libm, which every Linux has and PyInstaller never packs. The Linux download runs with the library search path set to its own folder, _internal, and ffmpeg inherits it, so a library the programs ask for is taken from that folder first. PyInstaller packs into it every library a packed program asks for, from the build machine, unless the library is on its own list of system libraries to leave out, as libc and libm are. libmvec, glibc's vector maths, is not on it: a pair that asked for it would run with the build machine's copy, which needs that machine's glibc or a newer one and reads a private part of the computer's own glibc, which glibc is free to change from one release to the next, and no build machine can show the harm. The stock ffmpeg up to 2.21.2 asked for it, and from that download it could not start on glibc 2.38 (tools/vendor/README.md says how that was shown). LAME on Linux is built without -ffast-math so that the pair does not ask for it (tools/ffmpeg/build.sh, LAME_CFLAGS)."""
    assert recipe_setting("LINUX_LIBRARIES_ALLOWED").split() == ["libc.so.6", "libm.so.6"], "tools/ffmpeg/build.sh lets the Linux pair ask for more than libc and libm"
    readelf = shutil.which("readelf")
    if readelf is None:
        pytest.skip("needs readelf, to read which libraries the programs ask for")
    for name in PROGRAMS:
        dynamic = subprocess.run([readelf, "--dynamic", str(LINUX.folder / name)], capture_output=True, text=True, check=True).stdout
        asked_for = sorted(re.findall(r"\(NEEDED\)\s+Shared library: \[([^\]]+)\]", dynamic))
        assert asked_for == ["libc.so.6", "libm.so.6"], f"tools/vendor/linux-x86_64/{name} asks for {', '.join(asked_for)}. {HOW_TO_VENDOR}"


@pytest.mark.parametrize("download", DOWNLOADS)
class TestTheBuildPacksAndChecksIt:
    def test_the_bundle_gets_the_vendored_pair_and_its_licence(self, download):
        command = packing_command(download)
        for flag in (f'--add-binary "tools/vendor/{download.target}/ffmpeg:."', f'--add-binary "tools/vendor/{download.target}/ffprobe:."', f'--add-data "tools/vendor/{download.target}/ffmpeg-LICENSE.txt:."'):
            assert flag in command, f"the PyInstaller command in {download.workflow} has lost {flag}"

    def test_no_ffmpeg_is_fetched_from_anywhere(self, download):
        """The pair in the repo is the only one: no step downloads another, which would be bundled with no pin and no source. The comments may still say where the old ones came from."""
        lines = (WORKFLOWS / download.workflow).read_text(encoding="utf-8").splitlines()
        workflow_itself = "\n".join(line for line in lines if not line.lstrip().startswith("#"))
        for sign_of_a_download in ("BtbN", "osxexperts", "johnvansickle", "evermeet", "ffmpeg_bin"):
            assert sign_of_a_download not in workflow_itself, f"{download.workflow} still fetches an ffmpeg of its own ({sign_of_a_download})"

    def test_the_pair_is_held_to_its_pins_before_it_is_packed(self, download):
        steps = build_steps(download)
        assert place_of(steps, VERIFY_STEP, download.workflow) < place_of(steps, download.pack_step, download.workflow)

    def test_the_bundled_pair_does_ficarys_jobs_before_the_download_is_made(self, download):
        steps = build_steps(download)
        script = step_named(steps, JOBS_STEP, download.workflow)["run"]
        # The programs it tests are the ones PyInstaller put in the bundle, found there, and held to the vendored ones first: what is tested is what ships.
        assert f'find {download.bundle} -name ffmpeg -type f' in script
        assert f'"tools/vendor/{download.target}/$name"' in script
        assert 'FICARY_FFMPEG_FOLDER="$bundled" python -m pytest tests/test_ffmpeg_does_every_job.py' in script
        assert place_of(steps, download.pack_step, download.workflow) < place_of(steps, JOBS_STEP, download.workflow) < place_of(steps, "Package", download.workflow)

    @pytest.mark.skipif(sys.platform == "win32" or shutil.which("bash") is None or shutil.which("cmp") is None, reason="runs the step's own script, which is for bash on Linux and the Mac")
    def test_the_jobs_run_on_the_pair_in_the_bundle(self, download, tmp_path):
        status, output, asked, checkout, in_the_bundle = run_the_jobs_step(download, tmp_path, odd_one_out=None)
        assert status == 0, f"the step in {download.workflow} failed with the vendored pair in the bundle:\n{output}"
        jobs = [(folder, arguments) for folder, arguments in asked if "tests/test_ffmpeg_does_every_job.py" in arguments]
        assert len(jobs) == 1, f"the step in {download.workflow} did not run the jobs once (python was asked: {asked})"
        folder, arguments = jobs[0]
        assert arguments.split() == ["-m", "pytest", "tests/test_ffmpeg_does_every_job.py", "-v"]
        assert folder and (checkout / folder).resolve() == in_the_bundle.resolve(), f"the jobs in {download.workflow} ran on {folder!r}, not on the pair in the bundle"

    @pytest.mark.skipif(sys.platform == "win32" or shutil.which("bash") is None or shutil.which("cmp") is None, reason="runs the step's own script, which is for bash on Linux and the Mac")
    @pytest.mark.parametrize("odd_one_out", PROGRAMS)
    def test_a_bundle_with_another_program_in_it_stops_the_build(self, download, tmp_path, odd_one_out):
        """Before the jobs, so a bundle that is not what was pinned is never tested, called good and packed."""
        status, output, asked, checkout, in_the_bundle = run_the_jobs_step(download, tmp_path, odd_one_out=odd_one_out)
        assert status != 0, f"the step in {download.workflow} went on with another {odd_one_out} in the bundle:\n{output}"
        # Not "pytest" anywhere in what python was asked: pytest's own temporary folders, where the step's scripts are written, have it in their names.
        assert not [arguments for folder, arguments in asked if arguments.startswith("-m pytest")], f"the step in {download.workflow} ran the jobs with another {odd_one_out} in the bundle"


@pytest.mark.parametrize("download", DOWNLOADS)
class TestTheSourceGoesOutWithTheDownload:
    """The pair is under the GPL, which asks that whoever hands out the programs lets their source be had from the same place. Each release puts it beside the downloads: the three source archives and the recipe, packed by build.sh."""

    def test_the_source_is_packed_before_the_download_is_built(self, download):
        jobs = workflow(download.workflow)["jobs"]
        assert "ffmpeg-source" in jobs["build"]["needs"], f"the build in {download.workflow} does not wait for the source to be packed, so a download could be published without it"
        windows = workflow("build-windows.yml")["jobs"]["ffmpeg-source"]
        # Packed the same way as for Windows, on the same machine, the file is the same, byte for byte: the release holds one copy for all three downloads, and each build checks that it is its own.
        assert jobs["ffmpeg-source"] == windows, f"the source job in {download.workflow} is not the Windows build's, so it may pack another file"

    def test_every_build_hands_out_the_source_with_its_artifact(self, download):
        steps = build_steps(download)
        fetch = step_named(steps, SOURCE_FETCH, download.workflow)
        assert "if" not in fetch, "the source is only fetched for a release, so a trial build's artifact goes without it"
        assert str(fetch["uses"]).startswith("actions/download-artifact@")
        assert fetch["with"] == {"name": "ficary-ffmpeg-source", "path": "dist"}
        artifact = step_named(steps, "Upload artifact", download.workflow)
        assert "if" not in artifact
        assert artifact["with"]["path"].split() == [download.package, f"dist/{SOURCE_BUNDLE}"], f"the artifact of {download.workflow} does not carry the source beside the download"
        assert place_of(steps, SOURCE_FETCH, download.workflow) < place_of(steps, "Upload artifact", download.workflow)
        assert place_of(steps, SOURCE_FETCH, download.workflow) < place_of(steps, SOURCE_UPLOAD, download.workflow)

    def test_a_release_publishes_the_source_before_the_download(self, download):
        steps = build_steps(download)
        source = step_named(steps, SOURCE_UPLOAD, download.workflow)
        check = step_named(steps, SOURCE_CHECK, download.workflow)
        upload = step_named(steps, "Upload to release", download.workflow)
        for step in (source, check, upload):
            assert step["if"] == RELEASE_ONLY, f"{step['name']} runs on a condition that is not just a release"
        # The check is what stops the job: a source upload that failed because another build's upload came first is no reason to stop, and one that failed for any other reason leaves the check failing.
        for step in (check, upload):
            assert not step.get("continue-on-error"), f"{step['name']} lets the job go on when it fails"
        for step in (source, upload):
            assert step["with"]["fail_on_unmatched_files"] is True, f"{step['name']} would succeed with its file missing"
        assert source["with"]["files"].split() == [f"dist/{SOURCE_BUNDLE}"]
        assert source["with"].get("overwrite_files") is False, "a rerun of a release deletes the source and uploads it again, with the downloads that need it still up"
        assert upload["with"]["files"].split() == [download.package], "the download step puts up more than the download, so the source no longer goes up first"
        assert shlex.split(check["run"]) == ["python", "tools/check_release_asset.py", "$GITHUB_REPOSITORY", "$GITHUB_REF_NAME", f"dist/{SOURCE_BUNDLE}"]
        assert check["env"] == {"GH_TOKEN": "${{ github.token }}"}, "the check cannot ask GitHub without the workflow's token"
        assert place_of(steps, SOURCE_UPLOAD, download.workflow) < place_of(steps, SOURCE_CHECK, download.workflow) < place_of(steps, "Upload to release", download.workflow)


def test_every_download_puts_up_the_source_the_same_way():
    """The three release builds run at once and put up one file. Each leaves a copy that is already there alone, none stops when its own upload fails, since another build's may have come first, and each stops at the check unless the release holds the source, whole."""
    for name in WORKFLOW_NAMES:
        steps = workflow(name)["jobs"]["build"]["steps"]
        source = step_named(steps, SOURCE_UPLOAD, name)
        check = step_named(steps, SOURCE_CHECK, name)
        assert source.get("continue-on-error") is True, f"in {name}, a source upload that fails because another build's came first stops the build"
        assert source["with"].get("overwrite_files") is False, f"in {name}, the source upload replaces a copy another build put up"
        assert "check_release_asset.py" in check["run"]
        assert steps.index(source) + 1 == steps.index(check), f"in {name}, something comes between the source upload and its check"


class TestTheRebuiltPairs:
    """build-ffmpeg.yml builds the three pairs. Each pair's artifact hands out the programs to anyone who opens the run, so each holds their source too."""

    JOBS = [("build", "windows-x86_64", "ffmpeg-windows-x86_64"), ("build-linux", "linux-x86_64", "ffmpeg-linux-x86_64"), ("build-macos", "macos-arm64", "ffmpeg-macos-arm64")]

    def test_the_source_is_packed_once(self):
        jobs = workflow("build-ffmpeg.yml")["jobs"]
        pack = step_named(jobs["source"]["steps"], "Pack the source of the pairs", "build-ffmpeg.yml")
        assert shlex.split(pack["run"])[:3] == ["bash", "tools/ffmpeg/build.sh", "source"]
        uploads = [step for step in jobs["source"]["steps"] if str(step.get("uses", "")).startswith("actions/upload-artifact@")]
        assert len(uploads) == 1 and uploads[0]["with"]["name"] == "ficary-ffmpeg-source"
        assert uploads[0]["with"]["path"].endswith(f"/{SOURCE_BUNDLE}")
        assert uploads[0]["with"]["path"].startswith("${{ runner.temp }}/source-out/") and shlex.split(pack["run"])[3] == "$RUNNER_TEMP/source-out", "the source is handed on from some other folder than the one it is packed into"

    @pytest.mark.parametrize("job, target, artifact", JOBS)
    def test_each_pair_is_handed_out_with_its_source(self, job, target, artifact):
        steps = workflow("build-ffmpeg.yml")["jobs"][job]["steps"]
        assert workflow("build-ffmpeg.yml")["jobs"][job]["needs"] == "source"
        builds = [step for step in steps if str(step.get("run", "")).startswith("bash tools/ffmpeg/build.sh ")]
        assert len(builds) == 1, f"expected the {job} job to run the recipe once, found {len(builds)}"
        assert shlex.split(builds[0]["run"]) == ["bash", "tools/ffmpeg/build.sh", target, "$RUNNER_TEMP/ffmpeg-out", "$RUNNER_TEMP/ffmpeg-work"]
        fetch = step_named(steps, "Put the source beside the programs", "build-ffmpeg.yml")
        assert fetch["with"] == {"name": "ficary-ffmpeg-source", "path": "${{ runner.temp }}/ffmpeg-out"}
        assert "if" not in fetch and not fetch.get("continue-on-error"), "the pair can be handed out without its source"
        uploads = [step for step in steps if str(step.get("uses", "")).startswith("actions/upload-artifact@") and step["with"]["name"] == artifact]
        assert len(uploads) == 1, f"expected the {job} job to hand out the pair once, found {len(uploads)}"
        assert uploads[0]["with"]["path"].rstrip("/") == "${{ runner.temp }}/ffmpeg-out"
        assert steps.index(builds[0]) < steps.index(fetch) < steps.index(uploads[0]), "the pair is handed out before its source is put beside it"

    @pytest.mark.parametrize("job", ["build-linux", "build-macos"])
    def test_the_linux_and_mac_pairs_do_ficarys_jobs_where_they_are_built(self, job):
        steps = workflow("build-ffmpeg.yml")["jobs"][job]["steps"]
        run = step_named(steps, "Run every job Ficary gives ffmpeg", "build-ffmpeg.yml")
        assert run["env"] == {"FICARY_FFMPEG_FOLDER": "${{ runner.temp }}/ffmpeg-out"}
        assert run["run"].split() == ["python", "-m", "pytest", "tests/test_ffmpeg_does_every_job.py", "-v"]
        builds = [step for step in steps if str(step.get("run", "")).startswith("bash tools/ffmpeg/build.sh ")]
        uploads = [step for step in steps if str(step.get("uses", "")).startswith("actions/upload-artifact@") and "logs" not in step["with"]["name"]]
        assert steps.index(builds[0]) < steps.index(run) < steps.index(uploads[0]), "the pair is handed out before it has done Ficary's jobs"
