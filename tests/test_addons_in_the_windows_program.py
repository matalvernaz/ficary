"""The attribution add-ons (BookNLP, fastcoref) installed beside the Windows program.

Why this file exists: up to 2.21.2 neither add-on ever ran in the Windows download, for three reasons that each hid the next. torch, which both load, imports unittest.mock, and the frozen program holds only the parts of unittest Ficary uses; Python looks for a package's modules only where it found the package, so the embedded Python's full library on sys.path was never asked. On a fresh machine pip could not build fastcoref, which comes only as source, because the embedded Python ignores the PYTHONPATH pip uses to hand a build its tools. Nothing fetched spaCy's English model for fastcoref, which then called spaCy's own download, which inside the program ends the thread with SystemExit, past the fallback that keeps an audiobook going. And with all that fixed, fastcoref still failed: dill, which its datasets library pickles with, copies a module whole unless the module looks installed, and the add-ons' folder beside the program does not. Each was silent: the log said the add-on failed and the builtin parser stood in.

The finder is tested here with a real zip and real imports. The install order and the fallback are tested with pip and the add-ons stood in for: the real ones are hundreds of megabytes, and their trouble shows only inside the Windows program.
"""
from __future__ import annotations

import importlib
import sys
import types
import zipfile

import pytest

from ficary import attribution, neural_env

PACKAGE = "ficary_test_partial_package"


@pytest.fixture
def clean_imports():
    """Whatever a test imports or adds to the import system is taken out again after it."""
    path_before = list(sys.path)
    meta_path_before = list(sys.meta_path)
    yield
    sys.path[:] = path_before
    sys.meta_path[:] = meta_path_before
    for name in list(sys.modules):
        if name == PACKAGE or name.startswith(PACKAGE + "."):
            del sys.modules[name]
    importlib.invalidate_caches()


@pytest.fixture
def partial_package(tmp_path, clean_imports):
    """A package found in one place that lacks modules a library zip elsewhere has, as unittest is in the Windows program.

    Returns the library zip, which is not yet anywhere the import system looks.
    """
    bundle = tmp_path / "bundle"
    (bundle / PACKAGE).mkdir(parents=True)
    (bundle / PACKAGE / "__init__.py").write_text("WHERE = 'bundle'\n", encoding="utf-8")
    (bundle / PACKAGE / "in_both.py").write_text("WHERE = 'bundle'\n", encoding="utf-8")
    sys.path.insert(0, str(bundle))

    library_zip = tmp_path / "py" / "python3xx.zip"
    library_zip.parent.mkdir()
    with zipfile.ZipFile(library_zip, "w") as archive:
        archive.writestr(f"{PACKAGE}/__init__.py", "WHERE = 'zip'\n")
        archive.writestr(f"{PACKAGE}/in_both.py", "WHERE = 'zip'\n")
        archive.writestr(f"{PACKAGE}/only_in_zip.py", "WHERE = 'zip'\n")
        archive.writestr(f"{PACKAGE}/inner/__init__.py", "WHERE = 'zip'\n")
        archive.writestr(f"{PACKAGE}/inner/leaf.py", "WHERE = 'zip'\n")
        # A folder entry of its own, as zip tools write them: without one zipimport does not see the folder at all.
        archive.writestr(f"{PACKAGE}/folder_only/", "")
        archive.writestr(f"{PACKAGE}/folder_only/data.txt", "not a module\n")
    importlib.invalidate_caches()
    return library_zip


def finder_count():
    return sum(isinstance(finder, neural_env.MissingStandardLibraryFinder) for finder in sys.meta_path)


class TestTheFinder:
    def test_the_import_fails_without_it(self, partial_package):
        """What the Windows program did up to 2.21.2, with the library zip on sys.path as activate() put it."""
        sys.path.append(str(partial_package))
        importlib.invalidate_caches()
        with pytest.raises(ModuleNotFoundError):
            importlib.import_module(f"{PACKAGE}.only_in_zip")

    def test_supplies_a_module_the_package_lacks(self, partial_package):
        sys.meta_path.append(neural_env.MissingStandardLibraryFinder(partial_package))
        module = importlib.import_module(f"{PACKAGE}.only_in_zip")
        assert module.WHERE == "zip"
        assert sys.modules[PACKAGE].WHERE == "bundle", "the package itself still comes from the bundle"

    def test_supplies_a_package_inside_one_and_its_modules(self, partial_package):
        """As xml.dom and xml.dom.minidom, for a bundle that holds only some of xml."""
        sys.meta_path.append(neural_env.MissingStandardLibraryFinder(partial_package))
        module = importlib.import_module(f"{PACKAGE}.inner.leaf")
        assert module.WHERE == "zip"

    def test_never_replaces_a_module_the_bundle_has(self, partial_package):
        sys.meta_path.append(neural_env.MissingStandardLibraryFinder(partial_package))
        module = importlib.import_module(f"{PACKAGE}.in_both")
        assert module.WHERE == "bundle"

    def test_leaves_whole_modules_to_the_zip_on_sys_path(self, partial_package):
        finder = neural_env.MissingStandardLibraryFinder(partial_package)
        assert finder.find_spec(PACKAGE) is None

    def test_a_folder_that_is_not_a_package_is_not_supplied(self, partial_package):
        finder = neural_env.MissingStandardLibraryFinder(partial_package)
        assert finder.find_spec(f"{PACKAGE}.folder_only") is None

    def test_a_module_nowhere_is_still_a_failed_import(self, partial_package):
        sys.meta_path.append(neural_env.MissingStandardLibraryFinder(partial_package))
        with pytest.raises(ModuleNotFoundError):
            importlib.import_module(f"{PACKAGE}.nowhere")

    def test_no_zip_is_no_answer_and_no_error(self, tmp_path):
        finder = neural_env.MissingStandardLibraryFinder(tmp_path / "py" / "gone.zip")
        assert finder.find_spec("unittest.ficary_nothing") is None


class TestActivate:
    def point_at(self, monkeypatch, tmp_path, with_zip):
        deps = tmp_path / "deps"
        deps.mkdir()
        py_dir = tmp_path / "py"
        py_dir.mkdir()
        monkeypatch.setattr(neural_env, "DEPS_DIR", deps)
        monkeypatch.setattr(neural_env, "PY_DIR", py_dir)
        monkeypatch.setattr(neural_env.site, "addsitedir", lambda folder: None)
        if with_zip:
            with zipfile.ZipFile(neural_env._embed_stdlib_zip(), "w") as archive:
                archive.writestr("placeholder.py", "")

    def test_puts_the_finder_last(self, tmp_path, monkeypatch, clean_imports):
        self.point_at(monkeypatch, tmp_path, with_zip=True)
        neural_env.activate()
        assert isinstance(sys.meta_path[-1], neural_env.MissingStandardLibraryFinder)
        assert sys.meta_path[-1].library_zip == neural_env._embed_stdlib_zip()

    def test_puts_it_there_once(self, tmp_path, monkeypatch, clean_imports):
        """activate() runs at every start and again after each install."""
        self.point_at(monkeypatch, tmp_path, with_zip=True)
        neural_env.activate()
        neural_env.activate()
        assert finder_count() == 1

    def test_not_without_the_embedded_python(self, tmp_path, monkeypatch, clean_imports):
        self.point_at(monkeypatch, tmp_path, with_zip=False)
        neural_env.activate()
        assert finder_count() == 0


class PipStandIn:
    """neural_env.pip_install, recording what it is asked to install."""

    def __init__(self, fails_on=None):
        self.calls = []
        self.fails_on = fails_on

    def __call__(self, packages, log_callback=None, extra_args=None):
        self.calls.append((list(packages), extra_args))
        return list(packages) != self.fails_on


@pytest.fixture
def in_the_windows_program(monkeypatch):
    """install() as the Windows program runs it, with pip and spaCy's download stood in for."""
    pip = PipStandIn()
    models = []
    monkeypatch.setattr(attribution, "_is_frozen", lambda: True)
    monkeypatch.setattr(neural_env, "is_supported", lambda: True)
    monkeypatch.setattr(neural_env, "pip_install", pip)
    monkeypatch.setattr(neural_env, "activate", lambda: None)
    monkeypatch.setattr(attribution, "_ensure_spacy_model", lambda name, log_callback=None: models.append(name) or True)
    return types.SimpleNamespace(pip=pip, models=models)


class TestInstallingInTheWindowsProgram:
    @pytest.mark.parametrize("backend", ["fastcoref", "booknlp"])
    def test_the_build_tools_go_in_first(self, in_the_windows_program, backend):
        assert attribution.install(backend) is True
        asked = [packages for packages, extra in in_the_windows_program.pip.calls]
        assert asked == [["setuptools", "wheel"], [backend]]

    def test_the_add_on_still_gets_the_cpu_build_of_torch(self, in_the_windows_program):
        attribution.install("fastcoref")
        packages, extra = in_the_windows_program.pip.calls[-1]
        assert packages == ["fastcoref"]
        assert extra == attribution._EXTRA_ARGS["fastcoref"]

    def test_no_add_on_without_its_build_tools(self, in_the_windows_program, monkeypatch):
        pip = PipStandIn(fails_on=["setuptools", "wheel"])
        monkeypatch.setattr(neural_env, "pip_install", pip)
        assert attribution.install("fastcoref") is False
        assert [packages for packages, extra in pip.calls] == [["setuptools", "wheel"]]

    @pytest.mark.parametrize("backend", ["fastcoref", "booknlp"])
    def test_the_spacy_model_comes_with_it(self, in_the_windows_program, backend):
        attribution.install(backend)
        assert in_the_windows_program.models == ["en_core_web_sm"]


def test_fastcoref_gets_the_spacy_model_outside_the_windows_program_too(monkeypatch):
    models = []

    class FinishedPip:
        stdout = iter(())

        def __init__(self, command, **options):
            self.command = command

        def wait(self):
            return 0

    monkeypatch.setattr(attribution, "_is_frozen", lambda: False)
    monkeypatch.setattr(attribution.subprocess, "Popen", FinishedPip)
    monkeypatch.setattr(attribution, "_ensure_spacy_model", lambda name, log_callback=None: models.append(name) or True)
    assert attribution.install("fastcoref") is True
    assert models == ["en_core_web_sm"]


@pytest.mark.parametrize("backend", ["fastcoref", "booknlp"])
def test_installing_again_tries_a_failed_model_download_again(monkeypatch, backend):
    """The model download failed (the network dropped, say) and the person presses Install again in the same session: the download is tried again, not skipped because it was tried once."""
    downloads = []
    model_there = []

    def download(name, log_callback=None):
        downloads.append(name)
        if len(downloads) == 1:
            return False
        model_there.append(name)
        return True

    monkeypatch.setattr(attribution, "_is_frozen", lambda: False)
    monkeypatch.setattr(attribution, "install_command", lambda backend: ["pip", "install", backend])

    class FinishedPip:
        stdout = iter(())

        def __init__(self, command, **options):
            self.command = command

        def wait(self):
            return 0

    monkeypatch.setattr(attribution.subprocess, "Popen", FinishedPip)
    monkeypatch.setattr(attribution, "_spacy_model_checked", set())
    monkeypatch.setattr(attribution, "_spacy_download", download)
    monkeypatch.setattr(attribution, "_spacy_model_available", lambda name: name in model_there)
    said = []
    assert attribution.install(backend, log_callback=said.append) is True
    assert any("could not be downloaded" in line for line in said)
    assert attribution.install(backend, log_callback=said.append) is True
    assert downloads == ["en_core_web_sm", "en_core_web_sm"]
    assert model_there == ["en_core_web_sm"]


def test_a_render_does_not_try_a_failed_model_download_again(monkeypatch):
    """Within one session a render tries the download once, not for every chapter."""
    downloads = []
    monkeypatch.setattr(attribution, "_is_frozen", lambda: False)
    monkeypatch.setattr(attribution, "_spacy_model_checked", set())
    monkeypatch.setattr(attribution, "_spacy_download", lambda name, log_callback=None: downloads.append(name) or False)
    monkeypatch.setattr(attribution, "_spacy_model_available", lambda name: False)
    assert attribution._ensure_spacy_model("en_core_web_sm") is False
    assert attribution._ensure_spacy_model("en_core_web_sm") is False
    assert downloads == ["en_core_web_sm"]


class FastcorefStandIn:
    """The fastcoref package, recording whether its model was made."""

    def __init__(self):
        self.made = 0
        stand_in = self

        class FCoref:
            def __init__(self, device=None):
                stand_in.made += 1

            def predict(self, texts):
                return []

        self.module = types.ModuleType("fastcoref")
        self.module.FCoref = FCoref


@pytest.fixture
def fastcoref(monkeypatch):
    stand_in = FastcorefStandIn()
    monkeypatch.setitem(sys.modules, "fastcoref", stand_in.module)
    monkeypatch.setattr(attribution, "_patch_fastcoref_for_transformers5", lambda: None)
    return stand_in


class TestRunningFastcoref:
    def test_dill_is_told_about_the_add_ons_before_fastcoref_starts(self, fastcoref, monkeypatch):
        made_when_told = []
        monkeypatch.setattr(attribution, "_ensure_spacy_model", lambda name, log_callback=None: True)
        monkeypatch.setattr(attribution, "_let_dill_save_add_ons_by_name", lambda: made_when_told.append(fastcoref.made))
        attribution._refine_with_fastcoref(["a line"], "a line")
        assert made_when_told == [0]

    def test_stops_before_fastcoref_without_the_spacy_model(self, fastcoref, monkeypatch):
        """Made without the model, fastcoref would call spaCy's download itself, and that ends the thread."""
        monkeypatch.setattr(attribution, "_ensure_spacy_model", lambda name, log_callback=None: False)
        with pytest.raises(RuntimeError, match="en_core_web_sm"):
            attribution._refine_with_fastcoref(["a line"], "a line")
        assert fastcoref.made == 0

    def test_goes_on_with_the_spacy_model(self, fastcoref, monkeypatch):
        monkeypatch.setattr(attribution, "_ensure_spacy_model", lambda name, log_callback=None: True)
        assert attribution._refine_with_fastcoref(["a line"], "a line") == ["a line"]
        assert fastcoref.made == 1


class DillStandIn:
    """dill's package and its _dill module, deciding the one way that matters here as dill 0.4.1 does: a module is saved by name only when its file is under sys.prefix (or is an extension, or has site-packages in its path)."""

    def __init__(self, prefix, decides=True):
        self.asked = []
        stand_in = self
        self.inner = types.ModuleType("dill._dill")
        if decides:
            def _is_builtin_module(module):
                stand_in.asked.append(module.__name__)
                return (getattr(module, "__file__", "") or "").startswith(prefix)

            self.inner._is_builtin_module = _is_builtin_module
        self.package = types.ModuleType("dill")
        self.package._dill = self.inner


def a_module(name, where):
    module = types.ModuleType(name)
    module.__file__ = str(where)
    return module


@pytest.fixture
def dill_in_the_windows_program(monkeypatch, tmp_path):
    """The add-ons' folder at tmp_path/neural, the program's own files at tmp_path/_internal, and dill stood in for."""
    stand_in = DillStandIn(prefix=str(tmp_path / "_internal"))
    monkeypatch.setattr(attribution, "_dill_patched", False)
    monkeypatch.setattr(attribution, "_is_frozen", lambda: True)
    monkeypatch.setattr(neural_env, "NEURAL_ROOT", tmp_path / "neural")
    monkeypatch.setitem(sys.modules, "dill", stand_in.package)
    monkeypatch.setitem(sys.modules, "dill._dill", stand_in.inner)
    return stand_in


class TestDill:
    def test_an_add_on_module_was_not_saved_by_name(self, dill_in_the_windows_program, tmp_path):
        """What dill decided before the fix, for fastcoref's own module."""
        module = a_module("fastcoref.modeling", tmp_path / "neural" / "deps" / "fastcoref" / "modeling.py")
        assert dill_in_the_windows_program.inner._is_builtin_module(module) is False

    def test_an_add_on_module_is_saved_by_name(self, dill_in_the_windows_program, tmp_path):
        attribution._let_dill_save_add_ons_by_name()
        module = a_module("fastcoref.modeling", tmp_path / "neural" / "deps" / "fastcoref" / "modeling.py")
        assert dill_in_the_windows_program.inner._is_builtin_module(module) is True

    def test_so_is_one_from_the_embedded_pythons_library(self, dill_in_the_windows_program, tmp_path):
        attribution._let_dill_save_add_ons_by_name()
        module = a_module("unittest.mock", tmp_path / "neural" / "py" / "python312.zip" / "unittest" / "mock.pyc")
        assert dill_in_the_windows_program.inner._is_builtin_module(module) is True

    def test_any_other_module_is_left_to_dill(self, dill_in_the_windows_program, tmp_path):
        attribution._let_dill_save_add_ons_by_name()
        elsewhere = a_module("somewhere_else", tmp_path / "elsewhere" / "somewhere_else.py")
        bundled = a_module("ficary.attribution", tmp_path / "_internal" / "ficary" / "attribution.pyc")
        assert dill_in_the_windows_program.inner._is_builtin_module(elsewhere) is False
        assert dill_in_the_windows_program.inner._is_builtin_module(bundled) is True
        assert dill_in_the_windows_program.asked == ["somewhere_else", "ficary.attribution"]

    def test_a_folder_that_only_starts_like_the_add_ons_is_not_theirs(self, dill_in_the_windows_program, tmp_path):
        attribution._let_dill_save_add_ons_by_name()
        module = a_module("lookalike", tmp_path / "neural-old" / "lookalike.py")
        assert dill_in_the_windows_program.inner._is_builtin_module(module) is False

    def test_only_in_the_windows_program(self, dill_in_the_windows_program, monkeypatch):
        monkeypatch.setattr(attribution, "_is_frozen", lambda: False)
        before = dill_in_the_windows_program.inner._is_builtin_module
        attribution._let_dill_save_add_ons_by_name()
        assert dill_in_the_windows_program.inner._is_builtin_module is before

    def test_once(self, dill_in_the_windows_program):
        attribution._let_dill_save_add_ons_by_name()
        once = dill_in_the_windows_program.inner._is_builtin_module
        attribution._let_dill_save_add_ons_by_name()
        assert dill_in_the_windows_program.inner._is_builtin_module is once

    def test_no_dill_is_no_error(self, dill_in_the_windows_program, monkeypatch):
        monkeypatch.setitem(sys.modules, "dill", None)
        attribution._let_dill_save_add_ons_by_name()

    def test_a_dill_that_decides_another_way_is_left_alone(self, monkeypatch, tmp_path):
        stand_in = DillStandIn(prefix=str(tmp_path), decides=False)
        monkeypatch.setattr(attribution, "_dill_patched", False)
        monkeypatch.setattr(attribution, "_is_frozen", lambda: True)
        monkeypatch.setitem(sys.modules, "dill", stand_in.package)
        monkeypatch.setitem(sys.modules, "dill._dill", stand_in.inner)
        attribution._let_dill_save_add_ons_by_name()
        assert not hasattr(stand_in.inner, "_is_builtin_module")


@pytest.fixture
def no_failures_kept():
    attribution._failed_runs.clear()
    yield
    attribution._failed_runs.clear()


def test_an_add_on_that_calls_sys_exit_falls_back_like_any_failure(monkeypatch, caplog, no_failures_kept):
    """spaCy gives up on a download with sys.exit. The render goes on with the builtin parser's speakers."""
    segments = ["the builtin parser's line"]

    def gives_up(segments, full_text):
        raise SystemExit(1)

    monkeypatch.setattr(attribution, "is_installed", lambda backend: True)
    monkeypatch.setattr(attribution, "_refine_with_fastcoref", gives_up)
    assert attribution.refine_speakers(segments, "the text", backend="fastcoref") is segments
    assert attribution.has_failed("fastcoref")
    assert "falling back to builtin" in caplog.text
