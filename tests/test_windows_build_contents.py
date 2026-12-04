"""The Windows download's own ffmpeg, and the build steps that pack it and check it.

Why this file exists: the download carries an ffmpeg that Ficary builds itself, and four places have to agree about it: the recipe (tools/ffmpeg), the two programs the recipe made (tools/vendor), the SHA-256 the build holds them to (build-windows.yml), and the note saying what they are (tools/vendor/README.md). The programs are Windows programs and cannot be run where most tests run, so what they are is read out of their bytes: their version, and the configure line they were built with. The build's checks also only protect a release when they run on the right files at the right moment, so their places in the build are held here too.

Whether the two programs can do Ficary's jobs is test_ffmpeg_does_every_job.py's business, not this file's.
"""
from __future__ import annotations

import fnmatch
import hashlib
import importlib.util
import os
import re
import shlex
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "build-windows.yml"
FFMPEG_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "build-ffmpeg.yml"
RECIPE = REPO_ROOT / "tools" / "ffmpeg"
VENDOR = REPO_ROOT / "tools" / "vendor"
PROGRAMS = ("ffmpeg.exe", "ffprobe.exe")
HOW_TO_VENDOR = "A new pair goes in together with its pins and its README entry, in one commit: see tools/vendor/README.md."
# The source of the pair, which build.sh packs and each release carries beside the download, and the step that puts it up.
SOURCE_BUNDLE = "ficary-ffmpeg-source.tar"
SOURCE_UPLOAD = "Upload the source of the bundled ffmpeg to the release"
SOURCE_CHECK = "Check the release carries the source of the bundled ffmpeg"
SOURCE_FETCH = "Fetch the source of the bundled ffmpeg"
RELEASE_ONLY = "startsWith(github.ref, 'refs/tags/')"

# The standard library modules the build names so that they stay in the bundle. Up to 2.21.1 they rode in with wx's tool scripts. Ficary does not import them, but the add-ons installed beside the program (BookNLP, fastcoref) are loaded into it, and they cannot reach a module of a standard library package that the bundle holds only part of. With these named, the bundle holds exactly the standard library modules 2.21.1 held, compared name by name on Windows when wx's unused parts were taken out.
KEPT_WHOLE = {"xml.dom", "xml.etree", "tomllib"}
KEPT_BY_NAME = {"logging.config", "_osx_support", "colorsys", "compileall", "configparser", "filecmp", "fileinput", "plistlib", "pty", "venv"}


def workflow_jobs():
    yaml = pytest.importorskip("yaml")
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return data["jobs"]


def build_steps():
    return workflow_jobs()["build"]["steps"]


def step_named(steps, name, workflow="build-windows.yml"):
    matching = [step for step in steps if step.get("name") == name]
    assert len(matching) == 1, f"expected one step named {name!r} in {workflow}, found {len(matching)}"
    return matching[0]


def place_of(steps, name):
    """How far down the build a step comes."""
    return steps.index(step_named(steps, name))


def packing_command(steps):
    """The PyInstaller command, as one line."""
    script = step_named(steps, "Build executable")["run"]
    return " ".join(script.replace("\\\n", " ").split())


def sha256_of(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def recipe_script():
    return (RECIPE / "build.sh").read_text(encoding="utf-8")


def recipe_setting(name):
    """The value a name is given at the top of build.sh."""
    found = re.findall(rf'^{name}="([^"$]*)"$', recipe_script(), flags=re.MULTILINE)
    assert len(found) == 1, f"expected build.sh to set {name} once, to a plain value, and found {len(found)} such lines"
    return found[0]


def names_in(list_file):
    """The names in one of the recipe's lists, which keep a name to a line and explain themselves in # lines."""
    lines = list_file.read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def parts_the_recipe_asks_for():
    """Every part of ffmpeg the recipe asks for, as "kind name", read from the recipe's own check that they all got in."""
    script = recipe_script()
    checks = re.findall(r"^\s*check_parts_are_in (\w+) (.+)$", script, flags=re.MULTILINE)
    assert checks, "build.sh no longer checks its parts with check_parts_are_in, so this test cannot tell what it asks for"
    asked = set()
    for kind, variables in checks:
        for variable in variables.split():
            assert variable.startswith("$"), f"build.sh checks {variable!r}, which is not one of its lists"
            list_name = variable[1:]
            from_file = re.findall(rf'^{list_name}="\$\(read_list ([\w.-]+)\)"$', script, flags=re.MULTILINE)
            if from_file:
                names = names_in(RECIPE / from_file[0])
            else:
                names = recipe_setting(list_name).split()
            assert names, f"build.sh's {list_name} names nothing"
            for name in names:
                asked.add(f"{kind} {name}")
    return asked


def parts_a_program_was_built_with(program):
    """Every part named on the configure line a program was built with, as "kind name", read out of the program itself: ffmpeg keeps that line in its programs, to print for -buildconf. A list of several names is kept in quotes there, a single name is not."""
    kinds = {part.split()[0] for part in parts_the_recipe_asks_for()}
    built_with = set()
    for kind, names in re.findall(rb"--enable-([a-z0-9]+)='?([a-z0-9_,]+)'?", program.read_bytes()):
        if kind.decode() in kinds:
            for name in names.decode().split(","):
                built_with.add(f"{kind.decode()} {name}")
    return built_with


class TestTheVendoredPair:
    def test_the_build_holds_the_pair_to_the_files_in_the_repo(self):
        verify = step_named(build_steps(), "Verify vendored ffmpeg.exe and ffprobe.exe")
        pinned = dict(re.findall(r"'(ffmpeg\.exe|ffprobe\.exe)'\s*=\s*'([0-9a-f]{64})'", verify["run"]))
        assert sorted(pinned) == sorted(PROGRAMS), "build-windows.yml does not pin a SHA-256 for each of the two programs"
        for name in PROGRAMS:
            assert pinned[name] == sha256_of(VENDOR / name), f"tools/vendor/{name} is not the file build-windows.yml pins, so the build would stop. {HOW_TO_VENDOR}"

    def test_the_readme_describes_the_same_files(self):
        readme = (VENDOR / "README.md").read_text(encoding="utf-8")
        for name in PROGRAMS:
            program = VENDOR / name
            assert sha256_of(program) in readme, f"tools/vendor/README.md does not give the SHA-256 of the {name} that is in the repo. {HOW_TO_VENDOR}"
            assert f"{program.stat().st_size:,} bytes" in readme, f"tools/vendor/README.md does not give the size of the {name} that is in the repo. {HOW_TO_VENDOR}"

    def test_the_pair_is_the_ffmpeg_the_recipe_builds(self):
        """Read out of the programs themselves: ffmpeg keeps its version in them for the first line it prints, and the recipe adds "-ficary" to it."""
        version = recipe_setting("FFMPEG_VERSION")
        own_name = f"{version}-ficary".encode()
        for name in PROGRAMS:
            assert own_name in (VENDOR / name).read_bytes(), f"tools/ffmpeg/build.sh builds FFmpeg {version}, and tools/vendor/{name} is some other build. Run build-ffmpeg.yml and vendor what it makes. {HOW_TO_VENDOR}"

    def test_the_pair_unpacks_with_the_zlib_the_recipe_builds(self):
        """zlib unpacks PNG covers, which come from websites. It leaves its version in every program that unpacks with it, so this is how to tell the recipe's zlib from one a build machine had lying about."""
        version = recipe_setting("ZLIB_VERSION")
        mark = f" inflate {version} Copyright".encode()
        for name in PROGRAMS:
            assert mark in (VENDOR / name).read_bytes(), f"tools/ffmpeg/build.sh builds zlib {version}, and tools/vendor/{name} unpacks with some other zlib. Run build-ffmpeg.yml and vendor what it makes. {HOW_TO_VENDOR}"

    def test_the_licence_that_goes_out_with_it_is_its_own(self):
        """The repository ignores *.txt, which is story text. This file is let through by name in .gitignore; without that line it would be missing from every checkout and the build would have no licence to pack."""
        version = recipe_setting("FFMPEG_VERSION")
        licence = (VENDOR / "ffmpeg-LICENSE.txt").read_text(encoding="utf-8")
        assert f"FFmpeg {version}," in licence.splitlines()[0], f"tools/vendor/ffmpeg-LICENSE.txt was not written by the build of FFmpeg {version}. {HOW_TO_VENDOR}"
        assert "GNU GENERAL PUBLIC LICENSE" in licence, "tools/vendor/ffmpeg-LICENSE.txt has lost the text of the licence"
        # It says where the source of everything inside the programs is: the three archives the recipe builds from.
        archives = (
            f"ffmpeg-{version}.tar.xz",
            f"lame-{recipe_setting('LAME_VERSION')}.tar.gz",
            f"zlib-{recipe_setting('ZLIB_VERSION')}.tar.xz",
        )
        for archive in archives:
            assert archive in licence, f"tools/vendor/ffmpeg-LICENSE.txt does not say where {archive}, which the programs are built from, can be had. {HOW_TO_VENDOR}"
        assert f"{SOURCE_BUNDLE}," in licence, f"tools/vendor/ffmpeg-LICENSE.txt does not say that the source is on the release page as {SOURCE_BUNDLE}. {HOW_TO_VENDOR}"


class TestTheRecipeAndThePairAgree:
    def test_the_lists_the_recipe_reads_are_in_the_repo(self):
        """The same *.txt rule would hide these from a checkout, and build.sh would have nothing to build from."""
        for name in ("audio-decoders.txt", "audio-demuxers.txt", "audio-parsers.txt", "left-out-demuxers.txt"):
            assert names_in(RECIPE / name), f"tools/ffmpeg/{name} names nothing"

    def test_no_file_format_is_both_built_in_and_left_out(self):
        """build.sh stops when ffmpeg has a format that neither list names. A format in both would be built in while its reason for being left out still stood in the other file."""
        built_in = {part.split()[1] for part in parts_the_recipe_asks_for() if part.startswith("demuxer ")}
        left_out = set(names_in(RECIPE / "left-out-demuxers.txt"))
        assert not built_in & left_out, f"these formats are in left-out-demuxers.txt and built in as well: {', '.join(sorted(built_in & left_out))}"

    def test_every_part_the_recipe_asks_for_is_in_the_pair(self):
        """ffmpeg-parts.txt is what the build that made the pair says went into it. A name added to the recipe does nothing for anybody until the pair is built again."""
        built = set((VENDOR / "ffmpeg-parts.txt").read_text(encoding="utf-8").splitlines())
        missing = sorted(parts_the_recipe_asks_for() - built)
        assert not missing, f"the recipe in tools/ffmpeg asks for parts the pair in tools/vendor was built without: {', '.join(missing)}. Run build-ffmpeg.yml and vendor what it makes. {HOW_TO_VENDOR}"

    @pytest.mark.parametrize("name", PROGRAMS)
    def test_each_program_was_built_from_the_recipes_lists_as_they_stand(self, name):
        """ffmpeg-parts.txt is a note beside the pair, and a note can be edited to match a changed recipe. The programs cannot: each holds the configure line it was built with. So the recipe's lists are held to that line, both ways. A name added to a list, or taken off one, is not in the download until the pair is built again."""
        asked = parts_the_recipe_asks_for()
        built_with = parts_a_program_was_built_with(VENDOR / name)
        assert built_with, f"tools/vendor/{name} does not hold the configure line of an ffmpeg build"
        only_asked = ", ".join(sorted(asked - built_with)) or "nothing"
        only_built = ", ".join(sorted(built_with - asked)) or "nothing"
        assert asked == built_with, f"tools/vendor/{name} was not built from the recipe as it now stands in tools/ffmpeg. In the recipe and not in the program: {only_asked}. In the program and not in the recipe: {only_built}. Run build-ffmpeg.yml and vendor what it makes. {HOW_TO_VENDOR}"


class TestTheBuildPacksAndChecksIt:
    def test_the_bundle_gets_the_vendored_pair_and_its_licence(self):
        command = packing_command(build_steps())
        for flag in ('--add-binary "tools/vendor/ffmpeg.exe;."', '--add-binary "tools/vendor/ffprobe.exe;."', '--add-data "tools/vendor/ffmpeg-LICENSE.txt;."'):
            assert flag in command, f"the PyInstaller command in build-windows.yml has lost {flag}"

    def test_the_pair_is_held_to_its_pins_before_it_is_packed(self):
        steps = build_steps()
        assert place_of(steps, "Verify vendored ffmpeg.exe and ffprobe.exe") < place_of(steps, "Build executable")

    def test_the_bundled_pair_does_ficarys_jobs_before_the_zip_is_made(self):
        steps = build_steps()
        name = "Run every job Ficary gives ffmpeg, with the bundled pair"
        script = step_named(steps, name)["run"]
        # The programs it tests are the ones PyInstaller put in the bundle, found there: what is tested is what ships.
        assert "Get-ChildItem -Path dist\\ficary -Recurse -Filter ffmpeg.exe" in script
        assert "$env:FICARY_FFMPEG_FOLDER = $bundled.DirectoryName" in script
        assert "tests/test_ffmpeg_does_every_job.py" in script
        assert place_of(steps, "Build executable") < place_of(steps, name) < place_of(steps, "Create portable zip")

    def test_the_window_is_opened_from_the_zip_before_the_zip_goes_anywhere(self):
        steps = build_steps()
        name = "Check the window opens from the unpacked zip"
        check = step_named(steps, name)
        script = check["run"]
        # The zip itself, unpacked outside the build folder: started in dist\ficary, Ficary would write this machine's settings into what is about to be zipped.
        assert "Expand-Archive -Path dist\\ficary-portable.zip" in script
        assert "$env:RUNNER_TEMP" in script
        assert check["env"]["FICARY_SKIP_UPDATE_CHECK"] == "1", "without this the check asks GitHub about updates, and a build older than the newest release gets a prompt in front of its window"
        # Seeing the window is not enough: a program that shows it and dies just after has not started. The check waits, and passes only if the program is still running.
        assert "Start-Sleep -Seconds 10" in script
        assert "if ($title -and -not $exited) {" in script, "the window check passes a program that ended by itself after showing its window"
        assert place_of(steps, "Create portable zip") < place_of(steps, name) < place_of(steps, "Upload artifact")
        assert place_of(steps, name) < place_of(steps, "Upload to release")

    @pytest.mark.skipif(importlib.util.find_spec("wx") is None or not os.environ.get("DISPLAY"), reason="needs wxPython and a display to make the main window")
    def test_the_title_the_window_check_waits_for_is_the_main_windows(self, wx_app):
        """The check knows the main window by its title. A change to the title in gui.py would leave it waiting two minutes for a window that is already open, and fail the build."""
        script = step_named(build_steps(), "Check the window opens from the unpacked zip")["run"]
        patterns = re.findall(r'-clike "([^"]+)"', script)
        assert len(patterns) == 1, f"expected the window check to match the title once with -clike, found {len(patterns)}"
        from ficary import gui

        frame = gui.MainFrame()
        try:
            title = frame.GetTitle()
        finally:
            frame.Destroy()
        # -clike is PowerShell's case-sensitive wildcard match, which is what fnmatchcase is.
        assert fnmatch.fnmatchcase(title, patterns[0]), f"the main window is titled {title!r}, and the build's window check waits for one matching {patterns[0]!r}"


class TestTheSourceGoesOutWithTheDownload:
    """The pair is under the GPL, which asks that whoever hands out the programs lets their source be had from the same place. Each release puts it beside the zip: the three source archives and the recipe, packed by build.sh."""

    def test_the_source_is_packed_before_the_download_is_built(self):
        jobs = workflow_jobs()
        assert "ffmpeg-source" in jobs["build"]["needs"], "the Windows build no longer waits for the source to be packed, so a download could be published without it"
        steps = jobs["ffmpeg-source"]["steps"]
        assert step_named(steps, "Pack the source of the bundled ffmpeg")["run"].split() == ["bash", "tools/ffmpeg/build.sh", "source", "dist"]
        uploads = [step for step in steps if str(step.get("uses", "")).startswith("actions/upload-artifact@")]
        assert len(uploads) == 1, f"expected the source job to hand on one file, found {len(uploads)} uploads"
        assert uploads[0]["with"]["name"] == "ficary-ffmpeg-source"
        assert uploads[0]["with"]["path"] == f"dist/{SOURCE_BUNDLE}"
        assert f'"$OUTPUT_FOLDER/$folder_name.tar"' in recipe_script() and 'local folder_name="ficary-ffmpeg-source"' in recipe_script(), f"build.sh no longer packs the source as {SOURCE_BUNDLE}, the file the workflow hands on"

    def test_every_build_hands_out_the_source_with_its_artifact(self):
        """Every run's artifact holds the program, and anyone can download it from the run, so the source goes in it beside the zip. A trial build then also shows the source reaching the build job before a release depends on it."""
        steps = build_steps()
        fetch = step_named(steps, SOURCE_FETCH)
        assert "if" not in fetch, "the source is only fetched for a release, so a trial build's artifact goes without it"
        assert str(fetch["uses"]).startswith("actions/download-artifact@")
        assert fetch["with"] == {"name": "ficary-ffmpeg-source", "path": "dist"}
        artifact = step_named(steps, "Upload artifact")
        assert "if" not in artifact
        assert artifact["with"]["path"].split() == ["dist/ficary-portable.zip", f"dist/{SOURCE_BUNDLE}"], "the build's artifact no longer carries the source beside the zip"
        # Fetching fails when the source job's artifact is missing, and stops the job before the zip is handed out without it.
        assert place_of(steps, SOURCE_FETCH) < place_of(steps, "Upload artifact"), "the artifact is uploaded before the source is fetched, so it goes without it"
        assert place_of(steps, SOURCE_FETCH) < place_of(steps, SOURCE_UPLOAD)

    def test_the_rebuilt_pair_is_handed_out_with_its_source(self):
        """build-ffmpeg.yml's artifact holds the two programs, for anyone who opens its run, so their source goes in the same artifact."""
        yaml = pytest.importorskip("yaml")
        steps = yaml.safe_load(FFMPEG_WORKFLOW.read_text(encoding="utf-8"))["jobs"]["build"]["steps"]
        build = step_named(steps, "Build ffmpeg.exe and ffprobe.exe", "build-ffmpeg.yml")
        pack = step_named(steps, "Pack the source beside the programs", "build-ffmpeg.yml")
        uploads = [step for step in steps if str(step.get("uses", "")).startswith("actions/upload-artifact@") and step["with"]["name"] == "ffmpeg-windows-x86_64"]
        assert len(uploads) == 1, f"expected build-ffmpeg.yml to hand out the pair once, found {len(uploads)}"
        built_with = shlex.split(build["run"])
        assert built_with[:3] == ["bash", "tools/ffmpeg/build.sh", "windows-x86_64"]
        # Into the folder the artifact is made from, with the archives the build used.
        assert shlex.split(pack["run"]) == ["bash", "tools/ffmpeg/build.sh", "source", *built_with[3:]], "the source is not packed into the folder the pair is handed out from"
        assert uploads[0]["with"]["path"].rstrip("/") == "${{ runner.temp }}/ffmpeg-out" and built_with[3] == "$RUNNER_TEMP/ffmpeg-out", "the pair is handed out from some other folder than the one it and its source are put in"
        assert "if" not in pack and not pack.get("continue-on-error"), "the pair can be handed out without its source"
        assert steps.index(build) < steps.index(pack) < steps.index(uploads[0]), "the pair is handed out before its source is packed beside it"

    def test_a_release_publishes_the_source_before_the_download(self):
        """One step with both files would upload them at the same time, and the download could go up while the source failed. In steps of their own, a source that is missing or fails to upload stops the job before the download goes up, and so does a release that does not end up holding this build's source."""
        steps = build_steps()
        source = step_named(steps, SOURCE_UPLOAD)
        check = step_named(steps, SOURCE_CHECK)
        download = step_named(steps, "Upload to release")
        for step in (source, check, download):
            assert step["if"] == RELEASE_ONLY, f"{step['name']} runs on a condition that is not just a release, so it could run after the source failed"
            assert not step.get("continue-on-error"), f"{step['name']} lets the job go on when it fails"
        for step in (source, download):
            # Without this the action only warns about a missing file, and the step succeeds.
            assert step["with"]["fail_on_unmatched_files"] is True, f"{step['name']} would succeed with its file missing"
        assert source["with"]["files"].split() == [f"dist/{SOURCE_BUNDLE}"], "the source step no longer puts up the source of the download's ffmpeg"
        assert download["with"]["files"].split() == ["dist/ficary-portable.zip"], "the download step puts up more than the download, so the source no longer goes up first"
        assert place_of(steps, SOURCE_UPLOAD) < place_of(steps, SOURCE_CHECK) < place_of(steps, "Upload to release"), "the download can go up before its source is up and checked"

    def test_a_rerun_of_a_release_leaves_its_source_alone(self):
        """Replacing a file, the release action deletes it and uploads it again. On a rerun of a release that would take the source away while the first run's download is still up, and leave it gone if the new upload failed."""
        source = step_named(build_steps(), SOURCE_UPLOAD)
        assert source["with"].get("overwrite_files") is False, "a rerun of a release deletes the source and uploads it again, with the earlier download still up"

    def test_the_check_asks_github_about_this_builds_source(self):
        """Leaving a copy alone means the upload step succeeds whatever that copy is: a broken upload, or another commit's source. The check is what notices."""
        check = step_named(build_steps(), SOURCE_CHECK)
        assert (REPO_ROOT / "tools" / "check_release_asset.py").is_file(), "the check's script is gone, so a release stops before its download goes up"
        assert check["shell"] == "pwsh", "the check names the repository and tag the way PowerShell reads the environment"
        assert check["run"].split() == ["python", "tools/check_release_asset.py", "$env:GITHUB_REPOSITORY", "$env:GITHUB_REF_NAME", f"dist/{SOURCE_BUNDLE}"]
        assert check["env"] == {"GH_TOKEN": "${{ github.token }}"}, "the check cannot ask GitHub without the workflow's token"


class TestWhatIsLeftOutAndWhatIsKeptIn:
    def test_wx_is_not_collected_whole(self):
        """--collect-all wx put every part of wx Ficary never opens into the download, and numpy, pip and setuptools with them: 30 MB. What Ficary imports comes in by itself."""
        assert "--collect-all wx" not in packing_command(build_steps())

    def test_the_standard_library_modules_add_ons_reach_for_stay_in(self):
        command = packing_command(build_steps())
        whole = set(re.findall(r"--collect-submodules (\S+)", command)) - {"ficary"}
        by_name = {name for name in re.findall(r"--hidden-import (\S+)", command) if name.split(".")[0] in sys.stdlib_module_names}
        assert whole == KEPT_WHOLE, "the standard library packages build-windows.yml keeps whole have changed. If that is meant, say why beside KEPT_WHOLE in this file."
        assert by_name == KEPT_BY_NAME, "the standard library modules build-windows.yml keeps by name have changed. If that is meant, say why beside KEPT_BY_NAME in this file."

    @pytest.mark.parametrize("name", sorted(KEPT_WHOLE | KEPT_BY_NAME))
    def test_each_kept_module_is_a_real_one(self, name):
        """PyInstaller only warns about a name it cannot find, and builds without it."""
        if name == "tomllib" and sys.version_info < (3, 11):
            pytest.skip("tomllib came into the standard library in Python 3.11. The Windows build packs a newer Python than that, but Ficary and its tests still run on 3.10.")
        assert importlib.util.find_spec(name) is not None, f"there is no standard library module named {name}"
