"""Every way Ficary goes out carries its translation template, and each download's build proves its own program can check a language file.

The template (ficary/locale/ficary.pot) is a data file the program reads, so nothing brings it along by itself: not PyInstaller, which follows imports, and not setuptools, which packs Python files. Without it, --make-translation and --check-translation have nothing to compare a language file with.
"""

from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
CHECK_STEP = "Check a translation can be checked with the bundle"

# Each build: its file, how PyInstaller's --add-data separates the two halves there, its program in the bundle, and the step that packs the bundle up.
BUILDS = {
    "build-windows.yml": (";", "dist\\ficary\\ficary.exe", "Create portable zip"),
    "build-linux.yml": (":", "dist/ficary/ficary", "Package"),
    "build-macos.yml": (":", "dist/ficary.app/Contents/MacOS/ficary", "Package"),
}


def steps_of(workflow: str) -> list[dict]:
    """The steps of the job in ``workflow`` that builds the program (another packs ffmpeg's source). The Mac has two such jobs, one for each Mac it can build on, and they share one list of steps."""
    yaml = pytest.importorskip("yaml")
    data = yaml.safe_load((WORKFLOWS / workflow).read_text(encoding="utf-8"))
    builds = [job["steps"] for job in data["jobs"].values() if any("pyinstaller --onedir" in step.get("run", "") for step in job.get("steps", []))]
    assert builds, f"{workflow} has no job that builds the program"
    # A YAML alias is read back as the same object, so a second list written out by hand fails here.
    assert all(steps is builds[0] for steps in builds), f"{workflow} has two copies of the build steps"
    return builds[0]


def place_of(steps: list[dict], name: str) -> int:
    names = [step.get("name") for step in steps]
    assert name in names, f"no step named {name!r}"
    return names.index(name)


@pytest.mark.parametrize("workflow", BUILDS)
def test_each_download_carries_the_locale_folder(workflow):
    separator, program, packing = BUILDS[workflow]
    steps = steps_of(workflow)
    command = next(step["run"] for step in steps if "pyinstaller --onedir" in step.get("run", ""))

    assert f'--add-data "ficary/locale{separator}ficary/locale"' in command


@pytest.mark.parametrize("workflow", BUILDS)
def test_each_build_checks_a_language_file_with_its_own_program_before_packing(workflow):
    separator, program, packing = BUILDS[workflow]
    steps = steps_of(workflow)
    check = steps[place_of(steps, CHECK_STEP)]

    assert f"{program} --check-translation" in check["run"]
    assert 'msgid "&Format:"' in check["run"]
    # A check that hangs (a window that never closes) mustn't hold the build for hours.
    assert check["timeout-minutes"] <= 10
    assert place_of(steps, CHECK_STEP) < place_of(steps, packing)
    assert any("pyinstaller --onedir" in step.get("run", "") for step in steps[: place_of(steps, CHECK_STEP)])


def test_a_pip_install_carries_the_template_and_the_languages():
    # tomllib is in the standard library from 3.11; Ficary still runs on 3.10.
    tomllib = pytest.importorskip("tomllib")
    settings = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    carried = settings["tool"]["setuptools"]["package-data"]["ficary"]

    assert "locale/*.pot" in carried
    assert "locale/*.po" in carried
    assert (REPO_ROOT / "ficary" / "locale" / "ficary.pot").is_file()
