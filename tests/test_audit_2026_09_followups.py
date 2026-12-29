"""Regression tests for defects found while fixing the 2026-09-08 audit.

These are not audit findings. They are the same defect classes the audit
named, found on surfaces it did not cover.
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from ficary import portable, prefs as prefs_mod
from ficary.scraper import FFNScraper, _normalise_chapter_title


# ── Ordinal chapter caches on sites with no stable chapter id ──────

_BODY = '<div class="storytext" id="storytext"><p>{}</p></div>'


def _ffn_page(titles: dict, body: str) -> str:
    options = "".join(
        f'<option value="{n}">{n}. {t}</option>' for n, t in titles.items()
    )
    return (
        '<html><body><div id="profile_top">'
        '<b class="xcontrast_txt">A Story</b>'
        '<a class="xcontrast_txt" href="/u/1/Author">Author</a>'
        '<div class="xcontrast_txt">Summary here.</div>'
        '<span class="xgray xcontrast_txt">Rated: Fiction  T - English - '
        f'Chapters: {len(titles)} - Words: 100 - Published: 1/1/2020</span>'
        '</div>'
        f'<select id="chap_select">{options}</select>'
        + _BODY.format(body) +
        '</body></html>'
    )


@pytest.fixture
def ffn(tmp_path):
    scraper = FFNScraper(cache_dir=tmp_path, delay_range=(0, 0))
    scraper._delay = lambda *a, **k: None
    return scraper


def _run(scraper, titles, bodies, fetched):
    pages = {
        f"https://www.fanfiction.net/s/1/{n}": _ffn_page(titles, bodies[n])
        for n in titles
    }

    def fake_fetch(url, **kw):
        fetched.append(url)
        return pages[url]

    with patch.object(scraper, "_fetch", fake_fetch):
        return scraper.download(1)


def test_an_inserted_ffn_chapter_is_not_served_from_the_old_ordinal(ffn):
    """FFN numbers chapters by position and offers no stable id, so an
    insertion shifts every later chapter. The cached title is the only
    signal that the ordinal now means a different chapter."""
    fetched: list[str] = []
    _run(ffn, {1: "A", 2: "B"}, {1: "body A", 2: "body B"}, fetched)

    fetched.clear()
    story = _run(
        ffn, {1: "A", 2: "INSERTED", 3: "B"},
        {1: "body A", 2: "body INSERTED", 3: "body B"}, fetched,
    )
    assert [c.title for c in story.chapters] == ["A", "INSERTED", "B"]
    assert [c.html for c in story.chapters] == [
        "<p>body A</p>", "<p>body INSERTED</p>", "<p>body B</p>",
    ]


def test_an_unchanged_ffn_story_still_serves_from_cache(ffn):
    """The title guard must not cost a refetch when nothing moved."""
    fetched: list[str] = []
    titles, bodies = {1: "A", 2: "B"}, {1: "body A", 2: "body B"}
    _run(ffn, titles, bodies, fetched)

    fetched.clear()
    _run(ffn, titles, bodies, fetched)
    # Only the metadata page, which doubles as chapter 1.
    assert fetched == ["https://www.fanfiction.net/s/1/1"]


@pytest.mark.parametrize("cached,current", [
    ("Homecoming", "3. Homecoming"),
    ("  Homecoming  ", "homecoming"),
    ("The  Long   Road", "The Long Road"),
])
def test_cosmetic_title_differences_do_not_force_a_refetch(cached, current):
    assert _normalise_chapter_title(cached) == _normalise_chapter_title(current)


def test_a_genuinely_different_title_is_a_cache_miss():
    assert _normalise_chapter_title("Homecoming") != _normalise_chapter_title(
        "Departure",
    )


# ── Command-line runs must see the application's settings ──────────

@pytest.fixture
def portable_root(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        monkeypatch.setattr(portable, "_cached_root", Path(tmp))
        yield Path(tmp)


def test_the_cli_reads_the_settings_the_app_wrote(portable_root):
    portable.settings_file().write_text(
        "library_path=/home/matt/Fanfic\n"
        "cf_solve=1\n"
        "name_template={title} - {author}\n",
        encoding="utf-8",
    )
    prefs = prefs_mod.Prefs()
    assert prefs.get("library_path") == "/home/matt/Fanfic"
    assert prefs.get_bool("cf_solve") is True
    assert prefs.get("name_template") == "{title} - {author}"
    # An unset key still falls back to the shipped default.
    assert prefs.get("html_style") == "modern"


def test_settings_written_from_the_cli_are_readable_again(portable_root):
    prefs = prefs_mod.Prefs()
    prefs.set("ao3_cookie", "session=abc; other=def")
    prefs.set_bool("fichub", False)
    assert prefs.last_save_error == ""

    body = portable.settings_file().read_text(encoding="utf-8")
    assert "fichub=0" in body, "bools must use wx's 1/0 form"

    reread = prefs_mod.Prefs()
    assert reread.get("ao3_cookie") == "session=abc; other=def"
    assert reread.get_bool("fichub") is False


def test_a_missing_settings_file_is_not_an_error(portable_root):
    prefs = prefs_mod.Prefs()
    assert prefs.get("library_path") in (None, "")
    assert prefs.get_bool("cf_solve") is False


# ── Release plumbing ───────────────────────────────────────────────

def test_cli_reports_its_version():
    """A packaged build's smoke test relies on this."""
    import subprocess
    import sys

    from ficary import __version__

    out = subprocess.run(
        [sys.executable, "-m", "ficary", "--version"],
        capture_output=True, text=True, check=True,
    )
    assert __version__ in out.stdout


def test_release_builds_gate_on_the_test_workflow():
    """A tag must not publish an artifact from an untested revision."""
    # PyYAML comes from the ``dev`` extra, which the Tests workflow
    # installs. Import it rather than skipping without it: a release
    # gate that goes quiet when a dependency is missing is no gate.
    import yaml
    from pathlib import Path

    workflows = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    tests = yaml.safe_load((workflows / "tests.yml").read_text())
    # PyYAML parses a bare ``on:`` key as the boolean True.
    triggers = tests.get("on", tests.get(True))
    assert "workflow_call" in triggers, "tests.yml must be callable"

    for name in ("build-linux.yml", "build-macos.yml", "build-windows.yml", "build-docker.yml"):
        data = yaml.safe_load((workflows / name).read_text())
        build = data["jobs"]["build"]
        # One job, or a list of them: build-windows.yml also waits for the
        # job that packs the source of its ffmpeg.
        needs = build.get("needs")
        needs = [needs] if isinstance(needs, str) else list(needs or [])
        assert "test" in needs, f"{name} does not gate on tests"
        assert data["jobs"]["test"]["uses"].endswith("tests.yml")


def test_the_backup_mac_does_not_build_when_the_tests_failed():
    """The backup builds when the job that waits for GitHub's Mac says there is none. That job has to be skipped along with the build, or a failed test would leave it waiting for a build that never comes."""
    import yaml
    from pathlib import Path

    workflow = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "build-macos.yml"
    jobs = yaml.safe_load(workflow.read_text())["jobs"]
    assert jobs["wait-for-mac"]["needs"] == jobs["build"]["needs"]
    assert jobs["build-backup"]["needs"] == "wait-for-mac"
    # A status function such as always() would run it after a skipped or failed job.
    assert jobs["build-backup"]["if"] == "${{ needs.wait-for-mac.outputs.found == 'false' }}"


def test_only_a_version_tag_moves_the_docker_latest_tag():
    """Whatever follows ``latest`` (Watchtower, for one) deploys it, so only a release may move it."""
    import yaml
    from pathlib import Path

    workflow = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "build-docker.yml"
    data = yaml.safe_load(workflow.read_text())

    # A branch push would publish an untagged commit. master is the landing-page mirror, so
    # a trigger on it would ship whatever was mirrored there.
    triggers = data.get("on", data.get(True))
    assert set(triggers) == {"push", "workflow_dispatch"}
    assert triggers["push"] == {"tags": ["v*"]}

    # metadata-action must not add `latest` on its own, and the explicit `latest` and version
    # tags must both wait on the release decision below.
    steps = data["jobs"]["publish"]["steps"]
    meta = next(step for step in steps if step.get("id") == "meta")
    assert "latest=false" in meta["with"]["flavor"]
    gated = "enable=${{ steps.release.outputs.is_release == 'true' }}"
    for line in meta["with"]["tags"].splitlines():
        if "value=latest" in line or "type=semver" in line:
            assert line.endswith(gated), f"not gated on the release decision: {line}"


def test_the_docker_release_decision(tmp_path):
    """Only a pushed vX.Y.Z tag counts; a manual run aimed at a tag or a pre-release tag does not."""
    import os
    import shutil
    import subprocess
    import yaml
    from pathlib import Path

    workflow = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "build-docker.yml"
    steps = yaml.safe_load(workflow.read_text())["jobs"]["publish"]["steps"]
    script = next(step for step in steps if step.get("id") == "release")["run"]
    bash = shutil.which("bash")
    assert bash, "bash is needed to run the workflow's own release check"

    # Run the step exactly as the runner would, and read back what it wrote to GITHUB_OUTPUT.
    def decide(event, ref):
        output = tmp_path / f"output-{event}-{ref.replace('/', '_')}"
        environment = {"PATH": os.environ.get("PATH", ""), "GITHUB_EVENT_NAME": event, "GITHUB_REF": ref, "GITHUB_OUTPUT": str(output)}
        subprocess.run([bash, "-e", "-c", script], env=environment, check=True)
        return output.read_text().strip()

    assert decide("push", "refs/tags/v2.20.8") == "is_release=true"
    assert decide("push", "refs/tags/v10.0.12") == "is_release=true"
    assert decide("workflow_dispatch", "refs/tags/v2.20.8") == "is_release=false"
    assert decide("workflow_dispatch", "refs/heads/reader") == "is_release=false"
    assert decide("push", "refs/tags/v2.21.0-rc1") == "is_release=false"
    assert decide("push", "refs/tags/vtest") == "is_release=false"
    assert decide("push", "refs/tags/v2.20") == "is_release=false"


def test_the_docker_image_takes_torch_from_the_cpu_index():
    """PyPI's torch brings about 3.5 GB of CUDA libraries that no CPU-only server can use."""
    from pathlib import Path

    dockerfile = (Path(__file__).resolve().parents[1] / "docker" / "Dockerfile").read_text()
    assert "--index-url https://download.pytorch.org/whl/cpu torch" in dockerfile
    # The build refuses an image that picked up GPU packages anyway.
    assert "nvidia-" in dockerfile and "triton==" in dockerfile
    # A setuptools without pkg_resources, so the smoke test covers ficary's BookNLP stand-in.
    assert '"setuptools>=82"' in dockerfile


def test_every_docker_build_runs_both_attribution_backends():
    """A backend that imports but fails on its first story must stop the image being tagged."""
    import yaml
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    data = yaml.safe_load((root / ".github" / "workflows" / "build-docker.yml").read_text())
    steps = data["jobs"]["build"]["steps"]
    names = [step.get("name") or step.get("id") or step.get("uses") for step in steps]
    smoke = next(step for step in steps if "smoke_test.py" in step.get("run", ""))
    # It has to run after the image is built and before its digest is handed to publish.
    assert names.index("build") < steps.index(smoke) < names.index("Record the digest")

    script = (root / "docker" / "smoke_test.py").read_text()
    assert '("booknlp", "small")' in script and '("fastcoref", None)' in script
    assert "sys.exit(1)" in script


def test_the_macos_build_bundles_an_arm64_ffmpeg():
    """The bundle is arm64; a translated helper needs Rosetta 2.

    Up to 2.21.2 the build fetched its ffmpeg from a download site, which
    renamed its files with each FFmpeg release. It now bundles the pair in
    tools/vendor/macos-arm64, which test_linux_and_mac_ffmpeg.py holds to
    Apple Silicon byte by byte, and checks it again before bundling it.
    """
    from pathlib import Path

    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github" / "workflows" / "build-macos.yml"
    ).read_text()
    downloads = [
        line for line in workflow.splitlines()
        if "https://" in line and not line.lstrip().startswith("#")
    ]
    assert not any("ffmpeg" in line.lower() or "ffprobe" in line.lower() for line in downloads), (
        "the Mac build fetches an ffmpeg again, which nothing holds to Apple Silicon"
    )
    assert "lipo -archs" in workflow, "the architecture must be verified"


def test_linux_runs_get_wxpython_from_the_shared_script_with_a_token():
    """tools/install_wxpython_linux.sh falls back to wxPython's GitHub release when its extras server, which has been down for hours at a time, does not answer.

    It asks GitHub through gh, which needs GH_TOKEN; without it the fallback
    fails. Both places must give the same version, or a run would test
    another wxPython whenever the extras server was down.
    """
    import re
    import yaml
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    script = (root / "tools" / "install_wxpython_linux.sh").read_text()
    assert re.search(r'^WX_VERSION="\d+\.\d+\.\d+"$', script, flags=re.MULTILINE), "the script no longer pins one wxPython version"
    assert '"wxPython==${WX_VERSION}"' in script, "the extras server is not held to the pinned version"
    assert '"repos/wxWidgets/Phoenix/releases/tags/wxPython-${WX_VERSION}"' in script, "the GitHub fallback is not held to the pinned version"
    workflows = root / ".github" / "workflows"
    for name, job, step_name in (
        ("tests.yml", "test", "Install package with dev deps"),
        ("build-linux.yml", "build", "Install Python dependencies"),
    ):
        steps = yaml.safe_load((workflows / name).read_text())["jobs"][job]["steps"]
        [step] = [step for step in steps if step.get("name") == step_name]
        assert "bash tools/install_wxpython_linux.sh" in step["run"], f"{name} no longer installs wxPython with the shared script"
        assert "extras.wxpython.org" not in step["run"], f"{name} goes to the extras server by itself again"
        assert step.get("env", {}).get("GH_TOKEN") == "${{ github.token }}", f"{name} runs the script without GH_TOKEN, so it can only use the extras server"


def test_a_synthesised_chapter_title_is_not_used_as_a_guard():
    """``"Chapter 2"`` comes from the ordinal, so it always matches the
    cached placeholder and would make the guard silently useless. The
    adapters must pass the site's own title, or nothing."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "ficary"
    sources = [root / "scraper.py"] + sorted((root / "erotica").glob("*.py"))
    for path in sources:
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"expect_title=(\w+)", text):
            name = match.group(1)
            assert name != "ch_title", (
                f"{path.name} guards the chapter cache with a possibly "
                "synthesised title; pass the site's own title instead"
            )


def test_a_cancelled_library_sweep_does_not_report_completion():
    """The counts describe what was reached, not the whole library."""
    import threading
    from types import SimpleNamespace

    from ficary import cli

    lines: list[str] = []
    cancel = threading.Event()
    cancel.set()   # already cancelled: the wait loop exits on its first pass

    # The real job shape, so this exercises the production call path
    # rather than a hand-built stand-in that drifts from it.
    from ficary.jobs import DownloadJob

    args = DownloadJob(dry_run=False, skip_complete=False)
    queue = [
        {"path": f"/tmp/story-{n}.epub", "rel": f"story-{n}.epub",
         "url": f"https://www.fanfiction.net/s/{n}", "local": 1}
        for n in range(3)
    ]
    cli._run_update_queue(
        queue, args, workers=1, skipped_count=0,
        progress=lines.append, cancel_event=cancel,
    )

    joined = "\n".join(lines).lower()
    assert "cancelled" in joined
    assert "update-all complete" not in joined
    assert "not checked" in joined, "say how much of the library was skipped"


def test_a_cancelled_render_is_reported_as_cancelled_not_as_an_error():
    """Pressing Cancel is not a failure, and must not read like one."""
    import sys
    from types import SimpleNamespace
    from unittest.mock import MagicMock, patch

    from ficary import gui as gui_mod, tts

    frame = MagicMock()
    frame._render_cancel = None
    frame._render_cancels = []
    frame._render_cancel_lock = __import__("threading").Lock()
    logged: list[str] = []
    frame._log = logged.append
    frame._resolve_output_dir.return_value = "/tmp/unused"
    # Stop has not been pressed: the real checks, not a MagicMock that
    # answers every question truthily.
    frame._stop_generation = 0
    frame._stop_requested = lambda p: gui_mod.MainFrame._stop_requested(frame, p)
    frame._raise_if_stopped = lambda p: gui_mod.MainFrame._raise_if_stopped(frame, p)

    # The production snapshot type, so this exercises the real call
    # path instead of a stand-in that drifts from it.
    params = gui_mod._DownloadParams(
        fmt="audio", raw_output_dir="/tmp/unused",
        filename_template="{title}", hr_as_stars=False, strip_notes=False,
        llm_strip_notes=False, audio_backend="builtin", speech_rate=0,
    )

    from ficary.models import Chapter, Story

    story = Story(
        1, "A Story", "Author", "", "https://www.fanfiction.net/s/1",
        chapters=[Chapter(1, "One", "<p>text</p>")],
    )

    class _Scraper:
        """A plain double: a MagicMock answers every predicate truthily
        and the download is routed into the author/series branches."""

        site_name = "ffn"

        def download(self, *a, **k):
            return story

        @staticmethod
        def parse_story_id(url_or_id):
            return 1

        @staticmethod
        def is_author_url(url):
            return False

        @staticmethod
        def is_forum_url(url):
            return False

        @staticmethod
        def is_series_url(url):
            return False

        @staticmethod
        def is_bookmarks_url(url):
            return False

    frame._scraper_for.return_value = _Scraper()
    frame._url_opens_picker.return_value = False
    # The real export, so the translation from the audio stack's
    # cancellation to the download path's is actually exercised.
    frame._export_story = lambda *a, **k: gui_mod.MainFrame._export_story(
        frame, *a, **k,
    )

    def cancelled(*a, **k):
        raise tts.AudiobookCancelled("Audiobook render cancelled by user.")

    with patch.object(tts, "generate_audiobook", cancelled), \
         patch("ficary.gui.wx.CallAfter", side_effect=lambda cb, *a, **k: cb(*a, **k)):
        outcome = gui_mod.MainFrame._run_download(
            frame, "https://www.fanfiction.net/s/1", params=params,
        )

    assert outcome.ok is False
    assert outcome.reason == "cancelled"
    joined = "\n".join(logged)
    assert "cancelled" in joined.lower()
    assert "Error:" not in joined


def test_the_audio_stack_is_not_imported_at_application_startup():
    """It costs about a third of a second, and most launches never
    render audio."""
    import subprocess
    import sys

    out = subprocess.run(
        [sys.executable, "-c",
         "import sys, ficary.gui; print('ficary.tts' in sys.modules)"],
        capture_output=True, text=True, check=True,
    )
    assert out.stdout.strip() == "False"
